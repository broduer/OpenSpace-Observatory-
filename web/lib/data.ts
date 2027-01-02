import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { HISTORY_HASHED_PAYLOADS, MANIFEST_BUNDLE_PAYLOADS, PAYLOAD_RULES, checkPayload } from "./payloadVersion";
import { comparePayloadHashes } from "./historyAlert";
import { importEvidencePacket, type EvidencePacket } from "./evidence";
import type {
  AliasSearchPayload,
  Candidate,
  CandidatePayload,
  CandidateSlim,
  DossierPayload,
  LongSearchPayload,
  ManifestFile,
  ManifestPayload,
  MapTarget,
  PixelCandidate,
  PixelCheckPayload,
  RecentPlanetsPayload,
  ReviewQueuePayload,
  RunHistoryPayload,
  SecondLookPayload,
  SingleEventPixelPayload,
  SingleEventViewerPayload,
  Summary,
  ValidationPayload,
} from "./types";

function dataPath(name: string): string {
  return path.join(process.cwd(), "public", "data", name);
}

export type PayloadHealthError = { name: string; error: string };
const payloadErrors = new Map<string, PayloadHealthError>();
const cache = new Map<string, { stamp: string; data: unknown; error?: PayloadHealthError }>();

function loadValidatedPayload(name: string): unknown | null {
  const file = dataPath(name);
  let stamp: string;
  try {
    const stat = fs.statSync(file);
    stamp = `${stat.mtimeMs}:${stat.size}`;
  } catch {
    cache.delete(name);
    payloadErrors.set(name, {
      name,
      error: `${name} is missing or cannot be read from public/data. Run the pipeline to generate it.`,
    });
    return null;
  }
  const hit = cache.get(name);
  if (hit && hit.stamp === stamp) {
    if (hit.error) payloadErrors.set(name, hit.error);
    else payloadErrors.delete(name);
    return hit.data;
  }
  try {
    const raw = fs.readFileSync(file, "utf8");
    let parsed: unknown;
    try {
      parsed = JSON.parse(raw);
    } catch (err) {
      const error = {
        name,
        error: `${name} is not valid JSON (${err instanceof Error ? err.message : String(err)}). Re-run the pipeline or rebuild the dashboard.`,
      };
      payloadErrors.set(name, error);
      cache.set(name, { stamp, data: null, error });
      return null;
    }
    const check = checkPayload(name, parsed);
    if (!check.ok) {
      const error = { name, error: check.error };
      payloadErrors.set(name, error);
      console.error(`[payload] ${check.error}`);
      cache.set(name, { stamp, data: null, error });
      return null;
    }
    payloadErrors.delete(name);
    cache.set(name, { stamp, data: check.data });
    return check.data;
  } catch {
    const error = {
      name,
      error: `${name} is missing or cannot be read from public/data. Run the pipeline to generate it.`,
    };
    payloadErrors.set(name, error);
    cache.set(name, { stamp, data: null, error });
    return null;
  }
}

function readJson<T>(name: string): T | null {
  return loadValidatedPayload(name) as T | null;
}

// Validated payloads are cached by file mtime and size, so a force-dynamic
// request sees a pipeline run without a server restart; changes invalidate.

export function getPayloadHealth(): { errors: PayloadHealthError[]; checked: string[] } {
  const names = Object.keys(PAYLOAD_RULES);
  for (const name of names) loadValidatedPayload(name);
  return {
    errors: names.map((name) => payloadErrors.get(name)).filter((e): e is PayloadHealthError => Boolean(e)),
    checked: names,
  };
}

export function getSummary(): Summary | null {
  return readJson<Summary>("summary.json");
}

export function getCandidatePayload(): CandidatePayload | null {
  return readJson<CandidatePayload>("candidates.json");
}

export function getRecentPlanets(): RecentPlanetsPayload | null {
  return readJson<RecentPlanetsPayload>("recent_planets.json");
}

export function getTargets(): MapTarget[] {
  return readJson<MapTarget[]>("targets.json") ?? [];
}

export function getValidation(): ValidationPayload | null {
  return readJson<ValidationPayload>("validation.json");
}

export function getPixelCheck(): PixelCheckPayload | null {
  return readJson<PixelCheckPayload>("pixel_check.json");
}

export function getSingleEventPixel(): SingleEventPixelPayload | null {
  return readJson<SingleEventPixelPayload>("single_event_pixel.json");
}

export function getLongSearch(): LongSearchPayload | null {
  return readJson<LongSearchPayload>("longsearch.json");
}

export function getSingleEventViewer(): SingleEventViewerPayload | null {
  return readJson<SingleEventViewerPayload>("single_event_viewer.json");
}

export function getSecondLook(): SecondLookPayload | null {
  return readJson<SecondLookPayload>("secondlook.json");
}

export function getAliasSearch(): AliasSearchPayload | null {
  return readJson<AliasSearchPayload>("aliassearch.json");
}

export function getDossiers(): DossierPayload | null {
  return readJson<DossierPayload>("dossiers.json");
}

export function getRunHistory(): RunHistoryPayload | null {
  return readJson<RunHistoryPayload>("run_history.json");
}

export function getReviewQueue(): ReviewQueuePayload | null {
  return readJson<ReviewQueuePayload>("review_queue.json");
}

export function getManifest(): ManifestPayload | null {
  return readJson<ManifestPayload>("manifest.json");
}

export type ManifestCheck = {
  manifest: ManifestPayload | null;
  actual_bundle_sha256: string | null;
  matches: boolean;
  issues: string[];
};

function bundleHash(entries: ManifestFile[]): string {
  // Codepoint sort matches Python's sorted() so both sides produce one hash.
  const rows = [...entries].sort((a, b) => (a.name < b.name ? -1 : a.name > b.name ? 1 : 0));
  const text = rows.map((row) => `${row.name}\0${row.sha256}\0${row.bytes}\n`).join("");
  return crypto.createHash("sha256").update(text, "utf8").digest("hex");
}

export type HistoryAlert = {
  in_sync: boolean;
  issues: string[];
  changed_payloads: string[];
  latest_recorded_at: string | null;
};

const hashCache = new Map<string, { mtimeMs: number; size: number; sha256: string }>();

function visiblePayloadHashes(): Record<string, { sha256: string; bytes: number }> {
  const out: Record<string, { sha256: string; bytes: number }> = {};
  for (const name of HISTORY_HASHED_PAYLOADS) {
    const full = dataPath(name);
    try {
      const stat = fs.statSync(full);
      if (!stat.isFile()) continue;
      let cached = hashCache.get(full);
      if (!cached || cached.mtimeMs !== stat.mtimeMs || cached.size !== stat.size) {
        const raw = fs.readFileSync(full);
        cached = {
          mtimeMs: stat.mtimeMs,
          size: raw.length,
          sha256: crypto.createHash("sha256").update(raw).digest("hex"),
        };
        hashCache.set(full, cached);
      }
      out[name] = { sha256: cached.sha256, bytes: cached.size };
    } catch {
      // A missing payload is reported by the payload health check, not here.
    }
  }
  return out;
}

// Compare the visible dashboard payload bytes with the newest recorded history
// snapshot. Re-read run_history.json and stat each payload on every call so a
// payload changed on disk without a new snapshot raises the dashboard alert
// without a server restart. Hashes are cached by mtime and size.
export function getManifestCheck(): ManifestCheck {
  const manifest = getManifest();
  if (!manifest) {
    return {
      manifest: null,
      actual_bundle_sha256: null,
      matches: false,
      issues: ["manifest.json is missing or failed the payload check"],
    };
  }
  const issues: string[] = [];
  const actualEntries: ManifestFile[] = [];
  for (const name of [...MANIFEST_BUNDLE_PAYLOADS].sort()) {
    const full = dataPath(name);
    try {
      const stat = fs.statSync(full);
      if (!stat.isFile()) {
        issues.push(`${name}: missing from public/data`);
        continue;
      }
      let cached = hashCache.get(full);
      if (!cached || cached.mtimeMs !== stat.mtimeMs || cached.size !== stat.size) {
        const raw = fs.readFileSync(full);
        cached = {
          mtimeMs: stat.mtimeMs,
          size: raw.length,
          sha256: crypto.createHash("sha256").update(raw).digest("hex"),
        };
        hashCache.set(full, cached);
      }
      actualEntries.push({ name, sha256: cached.sha256, bytes: cached.size });
    } catch {
      issues.push(`${name}: missing from public/data`);
    }
  }
  const actualHash = actualEntries.length ? bundleHash(actualEntries) : null;
  const listed = new Map<string, ManifestFile>();
  const rawFiles: unknown[] = Array.isArray(manifest.files) ? manifest.files : [];
  for (const rawRow of rawFiles) {
    if (
      !rawRow || typeof rawRow !== "object" || Array.isArray(rawRow)
      || typeof (rawRow as ManifestFile).name !== "string"
      || typeof (rawRow as ManifestFile).sha256 !== "string"
      || typeof (rawRow as ManifestFile).bytes !== "number"
      || !Number.isFinite((rawRow as ManifestFile).bytes)
    ) {
      issues.push("manifest.json has a malformed files entry");
      continue;
    }
    const row = rawRow as ManifestFile;
    if (listed.has(row.name)) {
      issues.push(`${row.name}: duplicate entry in manifest.json`);
      continue;
    }
    listed.set(row.name, row);
  }
  for (const row of actualEntries) {
    const old = listed.get(row.name);
    if (!old) {
      issues.push(`${row.name}: not listed in manifest.json`);
    } else if (old.sha256 !== row.sha256 || old.bytes !== row.bytes) {
      issues.push(`${row.name}: on-disk hash differs from manifest.json`);
    }
  }
  for (const name of listed.keys()) {
    if (!MANIFEST_BUNDLE_PAYLOADS.includes(name)) {
      issues.push(`${name}: unexpected extra file in manifest.json`);
    }
  }
  if (manifest.bundle_sha256 !== actualHash) {
    issues.push("bundle sha256 in manifest.json differs from the visible payloads");
  }
  if (manifest.n_files !== actualEntries.length) {
    issues.push(`manifest.json lists ${manifest.n_files} files but ${actualEntries.length} are visible`);
  }
  const actualBytes = actualEntries.reduce((sum, row) => sum + row.bytes, 0);
  if (manifest.bundle_bytes !== actualBytes) {
    issues.push(`manifest.json records ${manifest.bundle_bytes} bytes but visible payloads total ${actualBytes}`);
  }
  return {
    manifest,
    actual_bundle_sha256: actualHash,
    matches: issues.length === 0,
    issues,
  };
}

export function getHistoryAlert(): HistoryAlert {
  let history: RunHistoryPayload | null = null;
  try {
    const parsed = JSON.parse(fs.readFileSync(dataPath("run_history.json"), "utf8"));
    const check = checkPayload("run_history.json", parsed);
    if (check.ok) history = check.data as RunHistoryPayload;
  } catch {
    history = null;
  }
  const current = visiblePayloadHashes();
  if (!history) {
    return {
      in_sync: false,
      issues: ["run_history.json is missing or invalid, so no history snapshot matches the visible payloads"],
      changed_payloads: Object.keys(current).sort(),
      latest_recorded_at: null,
    };
  }
  const runs = history.runs ?? [];
  const latest = runs.length ? runs[runs.length - 1] : null;
  const comparison = comparePayloadHashes(latest?.payload_hashes, current, Boolean(latest));
  return {
    ...comparison,
    latest_recorded_at: latest?.recorded_at ?? null,
  };
}

export function getPixelCandidate(id: string): PixelCandidate | null {
  const payload = getPixelCheck();
  if (!payload) return null;
  return payload.candidates.find((c) => c.id.toLowerCase() === id.toLowerCase()) ?? null;
}

export function getEvidencePacket(id: string): EvidencePacket | null {
  const normalized = id.trim().toUpperCase();
  if (!/^OSO-[0-9]{3}$/.test(normalized)) return null;
  let raw: string;
  try {
    raw = fs.readFileSync(dataPath(`evidence/${normalized}.json`), "utf8");
  } catch {
    return null;
  }
  try {
    const packet = importEvidencePacket(raw);
    return packet.candidate.id.toUpperCase() === normalized ? packet : null;
  } catch {
    return null;
  }
}

export function getCandidate(id: string): Candidate | null {
  const payload = getCandidatePayload();
  if (!payload) return null;
  return payload.candidates.find((c) => c.id.toLowerCase() === id.toLowerCase()) ?? null;
}

export function getCandidateIds(): string[] {
  const payload = getCandidatePayload();
  if (!payload) return [];
  return payload.candidates.map((c) => c.id);
}

export function slimCandidate(c: Candidate): CandidateSlim {
  const flags = c.flags ?? [];
  return {
    id: c.id,
    tic: c.tic,
    label: c.label,
    confidence: c.confidence,
    reason: c.reason,
    flags,
    signal: c.signal,
    planet_if_on_target: c.planet_if_on_target,
    stellar: c.stellar,
    flag_count: flags.length,
    hard_flag_count: flags.filter((f) => f.severity === "hard").length,
    warning_flag_count: flags.filter((f) => f.severity === "warning").length,
    ingress_frac: c.shape?.ingress_frac ?? null,
    centroid_sigma: c.centroid?.significance ?? null,
    secondary_snr_half: c.secondary?.snr_half ?? null,
    odd_even_sigma: c.signal?.odd_even_sigma ?? null,
    ls_period: c.ls?.period ?? null,
    ls_amplitude_ppm: c.ls?.amplitude_ppm ?? null,
    n_sectors: (c.sectors_used ?? []).length,
    baseline_years: c.baseline_days ? c.baseline_days / 365.25 : null,
    extended_status: c.extension?.status ?? null,
  };
}
