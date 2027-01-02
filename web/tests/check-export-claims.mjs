// Fails the build when a review/triage export carries a positive planet
// confirmation claim, a truthy confirmation flag, a bad pixel verdict, or a
// CSV cell that starts with a spreadsheet formula character. Also verifies
// every cached TPF sidecar when the cache directory exists.
//
// Usage: node tests/check-export-claims.mjs [--results-dir DIR] [--web-dir DIR]
//        [--tpf-cache-dir DIR]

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

export function checkTpfCache({ root, cacheDir = null, env = process.env } = {}) {
  const repoRoot = path.resolve(root || path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../.."));
  const dir = cacheDir ? path.resolve(cacheDir) : path.join(repoRoot, "data", "cache", "pixel", "raw");
  if (!fs.existsSync(dir)) {
    return {
      ok: true,
      skipped: true,
      directory: dir,
      message: `TPF cache integrity check skipped: cache directory absent (${dir}).`,
    };
  }
  const python = findTpfPython(repoRoot, env);
  const res = spawnSync(python, ["-m", "oso", "tpf-checksums", "--verify", "--json", "--dir", dir], {
    cwd: repoRoot,
    encoding: "utf8",
    env,
  });
  if (res.error) {
    return {
      ok: false,
      skipped: false,
      directory: dir,
      message: `TPF cache integrity check failed to run (${python}): ${res.error.message}`,
    };
  }
  let payload = null;
  try {
    payload = JSON.parse((res.stdout || "").trim());
  } catch {
    payload = null;
  }
  if (res.status !== 0 || !payload || payload.ok !== true) {
    const details = payload?.errors?.length
      ? payload.errors.map((e) => `${e.file}: ${e.error}`).join("; ")
      : (res.stderr || res.stdout || "").trim() || `exit code ${res.status}`;
    return {
      ok: false,
      skipped: false,
      directory: dir,
      message: `TPF cache integrity check failed: ${details}`,
      exitCode: res.status,
    };
  }
  if (payload.skipped) {
    return {
      ok: true,
      skipped: true,
      directory: dir,
      message: `TPF cache integrity check skipped: cache directory absent (${dir}).`,
    };
  }
  return {
    ok: true,
    skipped: false,
    directory: dir,
    checked: payload.checked,
    verified: payload.verified,
    message: `TPF cache integrity check passed: ${payload.checked} cached TPF(s) verified.`,
  };
}

const isMain = process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url);
if (isMain) {
  const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
  let resultsDir = path.join(root, "results");
  let webDir = path.join(root, "web", "public", "data");
  let fixturesDir = path.join(root, "web", "public", "fixtures");
  let tpfCacheDir = null;
  const args = process.argv.slice(2);
  for (let i = 0; i < args.length; i += 1) {
    if (args[i] === "--results-dir" && args[i + 1]) resultsDir = path.resolve(args[++i]);
    else if (args[i] === "--web-dir" && args[i + 1]) webDir = path.resolve(args[++i]);
    else if (args[i] === "--fixtures-dir" && args[i + 1]) fixturesDir = path.resolve(args[++i]);
    else if (args[i] === "--tpf-cache-dir" && args[i + 1]) tpfCacheDir = path.resolve(args[++i]);
  }
  const issues = scanExportClaims({ resultsDir, webDir, fixturesDir });
  const cacheResult = checkTpfCache({ root, cacheDir: tpfCacheDir });
  if (issues.length) {
    console.error("Export claim scan failed:");
    for (const issue of issues) console.error(`  - ${issue}`);
  }
  if (!cacheResult.ok) console.error(cacheResult.message);
  if (issues.length || !cacheResult.ok) process.exit(1);
  console.log(cacheResult.message);
  console.log("Export claim scan passed: no confirmation claims or formula-leading CSV cells in review/triage exports or served fixtures.");
}
