// Payload schema checks shared by the dashboard and the Node payload test.
// A payload with no schema_version is treated as legacy schema v1. If a
// payload is older than this dashboard supports, newer than it supports, or
// missing required keys, the check returns a clear error and no data, so a
// wrong number is never rendered.

export type PayloadRule = {
  minVersion: number;
  currentVersion: number;
  root: "object" | "array";
  requiredKeys?: string[];
  requiredArrayKeys?: string[];
  requiredObjectKeys?: string[];
};

export type PayloadCheck =
  | { ok: true; data: unknown; version: number; legacy: boolean; note: string | null }
  | { ok: false; error: string; version: number | null; missing: string[] };

export const PAYLOAD_RULES: Record<string, PayloadRule> = {
  "aliassearch.json": {
    minVersion: 1, currentVersion: 1, root: "object",
    requiredKeys: ["counts"], requiredArrayKeys: ["stars"],
  },
  "candidates.json": {
    minVersion: 1, currentVersion: 1, root: "object",
    requiredKeys: ["counts"], requiredArrayKeys: ["candidates"],
  },
  "dossiers.json": {
    minVersion: 1, currentVersion: 1, root: "object",
    requiredKeys: ["counts"], requiredArrayKeys: ["dossiers"],
  },
  "longsearch.json": {
    minVersion: 1, currentVersion: 1, root: "object",
    requiredKeys: ["counts"],
    requiredArrayKeys: ["candidate_ranking", "single_transit_candidates"],
  },
  "manifest.json": {
    minVersion: 1, currentVersion: 1, root: "object",
    requiredKeys: ["generated_at", "bundle_sha256", "bundle_bytes", "n_files"],
    requiredArrayKeys: ["files"],
  },
  "pixel_check.json": {
    minVersion: 1, currentVersion: 1, root: "object",
    requiredKeys: ["thresholds"], requiredArrayKeys: ["candidates"],
  },
  "recent_planets.json": {
    minVersion: 1, currentVersion: 1, root: "object",
    requiredKeys: ["count"], requiredArrayKeys: ["planets"],
  },
  "review_queue.json": {
    minVersion: 1, currentVersion: 1, root: "object",
    requiredKeys: ["counts", "guard_text"], requiredArrayKeys: ["entries"],
  },
  "run_history.json": {
    minVersion: 1, currentVersion: 1, root: "object",
    requiredArrayKeys: ["runs"],
  },
  "secondlook.json": {
    minVersion: 3, currentVersion: 3, root: "object",
    requiredKeys: ["counts"],
    requiredObjectKeys: ["thresholds_validation", "extended_validation", "unflagged_search"],
    requiredArrayKeys: ["repeat_checks", "common_mode_maps"],
  },
  "single_event_pixel.json": {
    minVersion: 1, currentVersion: 1, root: "object",
    requiredKeys: ["counts"], requiredArrayKeys: ["candidates"],
  },
  "single_event_viewer.json": {
    minVersion: 1, currentVersion: 2, root: "object",
    requiredKeys: ["counts"], requiredArrayKeys: ["events"],
  },
  "summary.json": {
    minVersion: 1, currentVersion: 1, root: "object",
    requiredKeys: ["survey", "recent_planets_summary"],
  },
  "targets.json": {
    minVersion: 1, currentVersion: 1, root: "array",
  },
  "validation.json": {
    minVersion: 1, currentVersion: 1, root: "object",
    requiredKeys: ["positive_control", "injection_recovery", "multi_year_injection"],
  },
};

function parseVersion(parsed: unknown): { version: number | null; legacy: boolean; bad: boolean } {
  if (Array.isArray(parsed)) return { version: 1, legacy: true, bad: false };
  if (!parsed || typeof parsed !== "object") {
    return { version: null, legacy: false, bad: false };
  }
  const raw = (parsed as Record<string, unknown>).schema_version;
  if (raw === undefined || raw === null) return { version: 1, legacy: true, bad: false };
  if (typeof raw !== "number" || !Number.isInteger(raw) || raw < 1) {
    return { version: null, legacy: false, bad: true };
  }
  return { version: raw, legacy: false, bad: false };
}

export function checkPayload(name: string, parsed: unknown): PayloadCheck {
  const rule = PAYLOAD_RULES[name];
  if (!rule) return { ok: true, data: parsed, version: 1, legacy: false, note: null };
  const isArray = Array.isArray(parsed);
  if (!isArray && (parsed === null || typeof parsed !== "object")) {
    return {
      ok: false, version: null, missing: [],
      error: `${name} is not valid JSON data (expected a${rule.root === "array" ? "n array" : "n object"}). Re-run the pipeline to regenerate it.`,
    };
  }
  if (rule.root === "array" && !isArray) {
    return {
      ok: false, version: null, missing: [],
      error: `${name} has an unexpected shape (expected an array). Re-run the pipeline to regenerate it.`,
    };
  }
  if (rule.root === "object" && isArray) {
    return {
      ok: false, version: null, missing: [],
      error: `${name} has an unexpected shape (expected an object). Re-run the pipeline to regenerate it.`,
    };
  }
  const info = parseVersion(parsed);
  if (info.bad) {
    return {
      ok: false, version: null, missing: [],
      error: `${name} has an invalid schema_version field. Re-run the pipeline to regenerate it.`,
    };
  }
  const version = info.version as number;
  if (version < rule.minVersion) {
    const missing = [
      ...(rule.requiredKeys ?? []),
      ...(rule.requiredArrayKeys ?? []),
      ...(rule.requiredObjectKeys ?? []),
    ].map((key) => key.replace(/\[\]$|\{\}$/, ""));
    return {
      ok: false, version, missing,
      error:
        `${name} uses schema v${version} (no schema_version means legacy v1), but this dashboard ` +
        `needs schema v${rule.minVersion} or newer. ` +
        `Missing required fields: ${missing.join(", ") || "newer data"}. ` +
        `Re-run the pipeline to regenerate ${name}, or use the dashboard version that matches this payload.`,
    };
  }
  if (version > rule.currentVersion) {
    return {
      ok: false, version, missing: [],
      error:
        `${name} uses schema v${version}, which is newer than this dashboard supports ` +
        `(up to v${rule.currentVersion}). Update the dashboard or use the matching version.`,
    };
  }
  if (rule.root === "object") {
    const obj = parsed as Record<string, unknown>;
    const missing: string[] = [];
    for (const key of rule.requiredKeys ?? []) {
      if (!(key in obj)) missing.push(key);
    }
    for (const key of rule.requiredArrayKeys ?? []) {
      if (!Array.isArray(obj[key])) missing.push(`${key}[]`);
    }
    for (const key of rule.requiredObjectKeys ?? []) {
      const val = obj[key];
      if (!val || typeof val !== "object" || Array.isArray(val)) missing.push(`${key}{}`);
    }
    if (missing.length) {
      return {
        ok: false, version, missing,
        error:
          `${name} (schema v${version}) is missing required fields: ${missing.join(", ")}. ` +
          `This would show missing or wrong numbers, so the dashboard does not load it. ` +
          `Re-run the pipeline to regenerate ${name}.`,
      };
    }
    if (name === "manifest.json") {
      const files = obj.files as unknown[];
      const names: string[] = [];
      let malformed = false;
      for (const rawRow of files) {
        if (!rawRow || typeof rawRow !== "object" || Array.isArray(rawRow)) {
          malformed = true;
          break;
        }
        const row = rawRow as Record<string, unknown>;
        if (
          typeof row.name !== "string" || !row.name.trim()
          || typeof row.sha256 !== "string" || !/^[0-9a-f]{64}$/.test(row.sha256)
          || typeof row.bytes !== "number" || !Number.isInteger(row.bytes) || row.bytes < 0
        ) {
          malformed = true;
          break;
        }
        names.push(row.name);
      }
      const expected = [...MANIFEST_BUNDLE_PAYLOADS].sort();
      const sorted = [...names].sort();
      const setOk = names.length === new Set(names).size
        && sorted.length === expected.length
        && sorted.every((item, index) => item === expected[index]);
      const hashOk = typeof obj.bundle_sha256 === "string" && /^[0-9a-f]{64}$/.test(obj.bundle_sha256);
      const numbersOk = typeof obj.bundle_bytes === "number" && Number.isInteger(obj.bundle_bytes)
        && obj.bundle_bytes >= 0 && typeof obj.n_files === "number" && obj.n_files === files.length;
      if (malformed || !setOk || !hashOk || !numbersOk) {
        return {
          ok: false, version, missing: ["files[]"],
          error:
            `${name} (schema v${version}) has a malformed file list or bundle fields. ` +
            `It must list each shared payload once with a 64-character lowercase SHA-256 and ` +
            `integer byte size. Rebuild it with oso manifest --write.`,
        };
      }
    }
  }
  return { ok: true, data: parsed, version, legacy: info.legacy, note: null };
}

// Shared payloads hashed for run-history consistency checks (excludes the history file itself).
export const HISTORY_HASHED_PAYLOADS = [
  "aliassearch.json",
  "candidates.csv",
  "candidates.json",
  "dossiers.json",
  "longsearch.json",
  "pixel_check.json",
  "recent_planets.json",
  "review_queue.json",
  "secondlook.json",
  "single_event_pixel.json",
  "single_event_viewer.json",
  "summary.json",
  "survey_targets_results.csv",
  "targets.json",
  "validation.json",
];

// All shared dashboard payloads hashed into manifest.json (includes run_history.json).
export const MANIFEST_BUNDLE_PAYLOADS = [
  "aliassearch.json",
  "candidates.csv",
  "candidates.json",
  "dossiers.json",
  "longsearch.json",
  "pixel_check.json",
  "recent_planets.json",
  "review_queue.json",
  "run_history.json",
  "secondlook.json",
  "single_event_pixel.json",
  "single_event_viewer.json",
  "summary.json",
  "survey_targets_results.csv",
  "targets.json",
  "validation.json",
];

export function checkPayloadText(name: string, text: string): PayloadCheck {
  let parsed: unknown;
  try {
    parsed = JSON.parse(text);
  } catch (err) {
    return {
      ok: false, version: null, missing: [],
      error: `${name} is not valid JSON (${err instanceof Error ? err.message : String(err)}). Re-run the pipeline or dashboard build to regenerate it.`,
    };
  }
  return checkPayload(name, parsed);
}
