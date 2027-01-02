import fs from "node:fs";
import path from "node:path";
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
  SecondLookPayload,
  SingleEventPixelPayload,
  SingleEventViewerPayload,
  Summary,
  ValidationPayload,
} from "./types";

function dataPath(name: string): string {
  return path.join(process.cwd(), "public", "data", name);
}

function readJson<T>(name: string): T | null {
  try {
    const raw = fs.readFileSync(dataPath(name), "utf8");
    return JSON.parse(raw) as T;
  } catch {
    return null;
  }
}

// The payloads are read once per server process. Restart the dev server (or
// rebuild) after running the report stage again.
const cache = new Map<string, unknown>();

function cached<T>(name: string, loader: () => T): T {
  if (!cache.has(name)) cache.set(name, loader());
  return cache.get(name) as T;
}

export function getSummary(): Summary | null {
  return cached("summary", () => readJson<Summary>("summary.json"));
}

export function getCandidatePayload(): CandidatePayload | null {
  return cached("candidates", () => readJson<CandidatePayload>("candidates.json"));
}

export function getRecentPlanets(): RecentPlanetsPayload | null {
  return cached("recent_planets", () => readJson<RecentPlanetsPayload>("recent_planets.json"));
}

export function getTargets(): MapTarget[] {
  return cached("targets", () => readJson<MapTarget[]>("targets.json") ?? []);
}

export function getValidation(): ValidationPayload | null {
  return cached("validation", () => readJson<ValidationPayload>("validation.json"));
}

export function getPixelCheck(): PixelCheckPayload | null {
  return cached("pixel_check", () => readJson<PixelCheckPayload>("pixel_check.json"));
}

export function getSingleEventPixel(): SingleEventPixelPayload | null {
  return cached("single_event_pixel", () => readJson<SingleEventPixelPayload>("single_event_pixel.json"));
}

export function getLongSearch(): LongSearchPayload | null {
  return cached("longsearch", () => readJson<LongSearchPayload>("longsearch.json"));
}

export function getSingleEventViewer(): SingleEventViewerPayload | null {
  return cached("single_event_viewer", () => readJson<SingleEventViewerPayload>("single_event_viewer.json"));
}

export function getSecondLook(): SecondLookPayload | null {
  return cached("secondlook", () => readJson<SecondLookPayload>("secondlook.json"));
}

export function getAliasSearch(): AliasSearchPayload | null {
  return cached("aliassearch", () => readJson<AliasSearchPayload>("aliassearch.json"));
}

export function getDossiers(): DossierPayload | null {
  return cached("dossiers", () => readJson<DossierPayload>("dossiers.json"));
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
