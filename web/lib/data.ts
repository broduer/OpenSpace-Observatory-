import fs from "node:fs";
import path from "node:path";
import { PAYLOAD_RULES, checkPayload } from "./payloadVersion";
import type {
  AliasSearchPayload,
  Candidate,
  CandidatePayload,
  CandidateSlim,
  DossierPayload,
  LongSearchPayload,
  MapTarget,
  PixelCandidate,
  PixelCheckPayload,
  RecentPlanetsPayload,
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
const payloadErrors: PayloadHealthError[] = [];
const checkedNames = new Set<string>();
const cache = new Map<string, unknown>();

function loadValidatedPayload(name: string): unknown | null {
  if (checkedNames.has(name)) {
    return cache.has(`payload:${name}`) ? cache.get(`payload:${name}`) : null;
  }
  checkedNames.add(name);
  try {
    const raw = fs.readFileSync(dataPath(name), "utf8");
    let parsed: unknown;
    try {
      parsed = JSON.parse(raw);
    } catch (err) {
      payloadErrors.push({
        name,
        error: `${name} is not valid JSON (${err instanceof Error ? err.message : String(err)}). Re-run the pipeline or rebuild the dashboard.`,
      });
      cache.set(`payload:${name}`, null);
      return null;
    }
    const check = checkPayload(name, parsed);
    if (!check.ok) {
      payloadErrors.push({ name, error: check.error });
      console.error(`[payload] ${check.error}`);
      cache.set(`payload:${name}`, null);
      return null;
    }
    cache.set(`payload:${name}`, check.data);
    return check.data;
  } catch {
    payloadErrors.push({
      name,
      error: `${name} is missing or cannot be read from public/data. Run the pipeline to generate it.`,
    });
    cache.set(`payload:${name}`, null);
    return null;
  }
}

function readJson<T>(name: string): T | null {
  return loadValidatedPayload(name) as T | null;
}

// Validated payloads are cached once per server process under `payload:<name>`.
// Restart the dev server (or rebuild) after a pipeline run.

export function getPayloadHealth(): { errors: PayloadHealthError[]; checked: string[] } {
  for (const name of Object.keys(PAYLOAD_RULES)) loadValidatedPayload(name);
  return { errors: [...payloadErrors], checked: Object.keys(PAYLOAD_RULES) };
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

export function getPixelCandidate(id: string): PixelCandidate | null {
  const payload = getPixelCheck();
  if (!payload) return null;
  return payload.candidates.find((c) => c.id.toLowerCase() === id.toLowerCase()) ?? null;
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
