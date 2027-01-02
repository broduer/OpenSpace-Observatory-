// Fails the build when a review/triage export carries a positive planet
// confirmation claim, a truthy confirmation flag, a bad pixel verdict, or a
// CSV cell that starts with a spreadsheet formula character. Also verifies
// every cache sidecar (TPF, processed light curves, catalogues, Gaia lookups,
// extension, survey and vet) when the cache directory exists.
//
// Usage: node tests/check-export-claims.mjs [--results-dir DIR] [--web-dir DIR]
//        [--tpf-cache-dir DIR] [--proc-cache-dir DIR] [--catalog-cache-dir DIR]
//        [--gaia-neighbors-cache-dir DIR] [--gaia-variability-cache-dir DIR]
//        [--ext-cache-dir DIR] [--ext-sectors-cache-dir DIR]
//        [--survey-cache-dir DIR] [--vet-cache-dir DIR]

import { spawnSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { hasConfirmationClaim, inspectConfirmationClaims } from "../lib/triage.ts";

export { hasConfirmationClaim };

const FORMULA_CHARS = new Set(["=", "+", "-", "@", "\t", "\r", "\n"]);

function inspectObject(value, where, issues) {
  inspectConfirmationClaims(value, where, issues);
}

export function inspectCsv(text, label, issues) {
  const rows = [];
  let row = [];
  let cell = "";
  let quoted = false;
  for (let i = 0; i < text.length; i += 1) {
    const ch = text[i];
    if (quoted) {
      if (ch === '"') {
        if (text[i + 1] === '"') {
          cell += '"';
          i += 1;
        } else {
          quoted = false;
        }
      } else {
        cell += ch;
      }
    } else if (ch === '"') {
      quoted = true;
    } else if (ch === ",") {
      row.push(cell);
      cell = "";
    } else if (ch === "\n" || ch === "\r") {
      if (ch === "\r" && text[i + 1] === "\n") i += 1;
      row.push(cell);
      rows.push(row);
      row = [];
      cell = "";
    } else {
      cell += ch;
    }
  }
  if (cell.length || row.length) {
    row.push(cell);
    rows.push(row);
  }
  rows.forEach((cols, rowIdx) => {
    cols.forEach((value, colIdx) => {
      const spot = `${label} row ${rowIdx + 1} column ${colIdx + 1}`;
      if (rowIdx > 0) {
        const stripped = value.replace(/^[ \u00a0]+/, "");
        let parsed = null;
        if (stripped.startsWith("{") || stripped.startsWith("[")) {
          try {
            parsed = JSON.parse(value);
          } catch {
            parsed = null;
          }
        }
        if (parsed !== null) {
          inspectObject(parsed, spot, issues);
        } else if (hasConfirmationClaim(value)) {
          issues.push(`${spot}: positive confirmation claim in ${JSON.stringify(value)}`);
        }
      }
      const trimmed = value.replace(/^[ \u00a0]+/, "");
      if (trimmed && FORMULA_CHARS.has(trimmed[0])) {
        issues.push(`${spot}: cell starts with a spreadsheet formula character: ${JSON.stringify(value)}`);
      }
    });
  });
}

const EXPORT_NAME_RE = /^review_(?:queue|triage).*\.(?:json|csv)$/;

function exportFiles(dir, recursive = false) {
  if (!dir || !fs.existsSync(dir)) return [];
  const out = [];
  for (const name of fs.readdirSync(dir).sort()) {
    const full = path.join(dir, name);
    const stat = fs.statSync(full);
    if (stat.isDirectory()) {
      if (recursive) out.push(...exportFiles(full, true));
    } else if (stat.isFile() && EXPORT_NAME_RE.test(name)) {
      out.push(full);
    }
  }
  return out;
}

export function scanExportClaims({ resultsDir, webDir, fixturesDir = null }) {
  const seen = new Set();
  const issues = [];
  for (const file of [
    ...exportFiles(resultsDir),
    ...exportFiles(webDir),
    ...exportFiles(fixturesDir, true),
  ]) {
    const real = fs.realpathSync(file);
    const key = `${file}:${real}`;
    if (seen.has(key)) continue;
    seen.add(key);
    const text = fs.readFileSync(file, "utf8");
    if (file.endsWith(".json")) {
      let parsed;
      try {
        parsed = JSON.parse(text);
      } catch (err) {
        issues.push(`${file}: invalid JSON: ${err.message}`);
        continue;
      }
      inspectObject(parsed, file, issues);
    } else {
      inspectCsv(text, file, issues);
    }
  }
  return issues;
}

export function findTpfPython(root, env = process.env) {
  if (env.OSO_PYTHON) return env.OSO_PYTHON;
  const venv = path.join(root, ".venv", "bin", "python");
  return fs.existsSync(venv) ? venv : "python3";
}

const CACHE_META = {
  tpf: {
    display: "TPF cache", unit: "cached TPF(s)",
    dir: (repoRoot) => path.join(repoRoot, "data", "cache", "pixel", "raw"),
  },
  proc: {
    display: "Light-curve cache", unit: "cached light curve(s)",
    dir: (repoRoot) => path.join(repoRoot, "data", "cache", "proc"),
  },
  catalog: {
    display: "Catalog cache", unit: "cached catalog file(s)",
    dir: (repoRoot) => path.join(repoRoot, "data", "catalogs"),
  },
  gaia_neighbors: {
    display: "Gaia-neighbor cache", unit: "cached Gaia neighbor lookup(s)",
    dir: (repoRoot) => path.join(repoRoot, "data", "cache", "gaia_neighbors"),
  },
  gaia_variability: {
    display: "Gaia-variability cache", unit: "cached Gaia variability lookup(s)",
    dir: (repoRoot) => path.join(repoRoot, "data", "cache", "gaia_variability"),
  },
  ext: {
    display: "Extension cache", unit: "cached extension file(s)",
    dir: (repoRoot) => path.join(repoRoot, "data", "cache", "ext"),
  },
  ext_sectors: {
    display: "Extension-sector cache", unit: "cached sector-list file(s)",
    dir: (repoRoot) => path.join(repoRoot, "data", "cache", "ext", "sectors"),
  },
  survey: {
    display: "Survey cache", unit: "cached survey file(s)",
    dir: (repoRoot) => path.join(repoRoot, "data", "cache", "survey"),
  },
  vet: {
    display: "Vet cache", unit: "cached vet file(s)",
    dir: (repoRoot) => path.join(repoRoot, "data", "cache", "vet"),
  },
};

const CACHE_KINDS = Object.keys(CACHE_META);
const CACHE_DIR_FLAGS = Object.fromEntries(
  CACHE_KINDS.map((kind) => [`--${kind.replaceAll("_", "-")}-cache-dir`, kind]),
);

function cacheMeta(kind) {
  if (!Object.hasOwn(CACHE_META, kind)) throw new Error(`unknown cache kind: ${kind}`);
  return CACHE_META[kind];
}

function skippedCache(kind, dir) {
  const meta = cacheMeta(kind);
  return {
    ok: true,
    skipped: true,
    kind,
    directory: dir,
    message: `${meta.display} integrity check skipped: cache directory absent (${dir}).`,
  };
}

function failedCache(kind, dir, details, exitCode = null) {
  const meta = cacheMeta(kind);
  const result = {
    ok: false,
    skipped: false,
    kind,
    directory: dir,
    message: `${meta.display} integrity check failed: ${details}`,
  };
  if (exitCode !== null) result.exitCode = exitCode;
  return result;
}

function errorDetails(payload, fallback, limit = 5) {
  if (payload?.errors?.length) {
    const errors = payload.errors;
    const shown = errors
      .slice(0, limit)
      .map((e) => `${e.cache ? `${e.cache} ` : ""}${e.file}: ${e.error}`)
      .join("; ");
    return errors.length > limit ? `${shown}; ... and ${errors.length - limit} more` : shown;
  }
  return fallback;
}

function resultFromPayload(kind, dir, payload, fallback) {
  const meta = cacheMeta(kind);
  if (!payload || typeof payload !== "object") return failedCache(kind, dir, fallback);
  if (payload.skipped) return skippedCache(kind, dir);
  if (payload.ok !== true) return failedCache(kind, dir, errorDetails(payload, fallback));
  return {
    ok: true,
    skipped: false,
    kind,
    directory: dir,
    checked: payload.checked,
    verified: payload.verified,
    message: `${meta.display} integrity check passed: ${payload.checked} ${meta.unit} verified.`,
  };
}

export function checkCacheDirectory({ root, kind = "tpf", cacheDir = null, env = process.env } = {}) {
  const repoRoot = path.resolve(root || path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../.."));
  const meta = cacheMeta(kind);
  const dir = cacheDir ? path.resolve(cacheDir) : meta.dir(repoRoot);
  if (!fs.existsSync(dir)) return skippedCache(kind, dir);
  const python = findTpfPython(repoRoot, env);
  const res = spawnSync(python, [
    "-m", "oso", "tpf-checksums", "--verify", "--json", "--kind", kind, "--dir", dir,
  ], {
    cwd: repoRoot,
    encoding: "utf8",
    env,
  });
  if (res.error) {
    return failedCache(kind, dir, `failed to run (${python}): ${res.error.message}`);
  }
  let payload = null;
  try {
    payload = JSON.parse((res.stdout || "").trim());
  } catch {
    payload = null;
  }
  const fallback = (res.stderr || res.stdout || "").trim() || `exit code ${res.status}`;
  if (res.status !== 0 || !payload || payload.ok !== true) {
    const result = failedCache(kind, dir, errorDetails(payload, fallback), res.status);
    return result;
  }
  const single = payload.caches?.[kind] ?? payload;
  return resultFromPayload(kind, dir, single, fallback);
}

export function checkTpfCache({ root, cacheDir = null, env = process.env } = {}) {
  return checkCacheDirectory({ root, kind: "tpf", cacheDir, env });
}

export function checkProcCache({ root, cacheDir = null, env = process.env } = {}) {
  return checkCacheDirectory({ root, kind: "proc", cacheDir, env });
}

export function checkCaches({
  root,
  tpfCacheDir = null,
  procCacheDir = null,
  catalogCacheDir = null,
  gaiaNeighborsCacheDir = null,
  gaiaVariabilityCacheDir = null,
  extCacheDir = null,
  extSectorsCacheDir = null,
  surveyCacheDir = null,
  vetCacheDir = null,
  cacheDirs = null,
  env = process.env,
} = {}) {
  const repoRoot = path.resolve(root || path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../.."));
  const custom = {
    tpf: tpfCacheDir,
    proc: procCacheDir,
    catalog: catalogCacheDir,
    gaia_neighbors: gaiaNeighborsCacheDir,
    gaia_variability: gaiaVariabilityCacheDir,
    ext: extCacheDir,
    ext_sectors: extSectorsCacheDir,
    survey: surveyCacheDir,
    vet: vetCacheDir,
  };
  if (cacheDirs) {
    for (const kind of CACHE_KINDS) {
      if (custom[kind] === null && cacheDirs[kind]) custom[kind] = cacheDirs[kind];
    }
  }
  if (CACHE_KINDS.some((kind) => custom[kind] !== null)) {
    const results = [];
    for (const kind of CACHE_KINDS) {
      if (custom[kind] !== null) {
        results.push(checkCacheDirectory({ root: repoRoot, kind, cacheDir: custom[kind], env }));
      }
    }
    return results;
  }
  const entries = CACHE_KINDS.map((kind) => {
    const dir = cacheMeta(kind).dir(repoRoot);
    return [kind, dir, fs.existsSync(dir)];
  });
  if (entries.every(([, , exists]) => !exists)) {
    return entries.map(([kind, dir]) => skippedCache(kind, dir));
  }
  const python = findTpfPython(repoRoot, env);
  const res = spawnSync(python, ["-m", "oso", "tpf-checksums", "--verify", "--json"], {
    cwd: repoRoot,
    encoding: "utf8",
    env,
  });
  let payload = null;
  try {
    payload = JSON.parse((res.stdout || "").trim());
  } catch {
    payload = null;
  }
  const fallback = res.error
    ? `failed to run (${python}): ${res.error.message}`
    : ((res.stderr || res.stdout || "").trim() || `exit code ${res.status}`);
  return entries.map(([kind, dir, exists]) => {
    if (!exists) return skippedCache(kind, dir);
    if (!payload || !payload.caches) return failedCache(kind, dir, errorDetails(payload, fallback), res.status);
    return resultFromPayload(kind, dir, payload.caches[kind], fallback);
  });
}

const isMain = process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url);
if (isMain) {
  const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
  let resultsDir = path.join(root, "results");
  let webDir = path.join(root, "web", "public", "data");
  let fixturesDir = path.join(root, "web", "public", "fixtures");
  const cacheDirs = {};
  const args = process.argv.slice(2);
  for (let i = 0; i < args.length; i += 1) {
    if (args[i] === "--results-dir" && args[i + 1]) resultsDir = path.resolve(args[++i]);
    else if (args[i] === "--web-dir" && args[i + 1]) webDir = path.resolve(args[++i]);
    else if (args[i] === "--fixtures-dir" && args[i + 1]) fixturesDir = path.resolve(args[++i]);
    else if (Object.hasOwn(CACHE_DIR_FLAGS, args[i]) && args[i + 1]) {
      cacheDirs[CACHE_DIR_FLAGS[args[i]]] = path.resolve(args[++i]);
    }
  }
  const issues = scanExportClaims({ resultsDir, webDir, fixturesDir });
  const cacheResults = checkCaches({ root, cacheDirs });
  const cacheOk = cacheResults.every((result) => result.ok);
  if (issues.length) {
    console.error("Export claim scan failed:");
    for (const issue of issues) console.error(`  - ${issue}`);
  }
  for (const result of cacheResults) {
    if (!result.ok) console.error(result.message);
  }
  if (issues.length || !cacheOk) process.exit(1);
  for (const result of cacheResults) console.log(result.message);
  console.log("Export claim scan passed: no confirmation claims or formula-leading CSV cells in review/triage exports or served fixtures.");
}
