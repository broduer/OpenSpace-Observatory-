import type {
  ReviewQueueEntry,
  ReviewQueuePayload,
  ReviewQueuePixelCheck,
  SecondLookCommonModeMap,
  SecondLookCommonModeStar,
} from "./types";
import { ALLOWED_PIXEL_VERDICTS, hasConfirmationClaim } from "./triage";

export { ALLOWED_PIXEL_VERDICTS };

export const FALLBACK_GUARD =
  "Not a planet confirmation. Every entry is a follow-up target only; promoted is false and planet_confirmation is false.";

export type ReviewQueueFixture = {
  id: string;
  href: string;
  label: string;
  entryKey: string;
};

// Only named, repo-served fixtures can replace the canonical review queue.
// A query string can never point the page at an arbitrary URL.
export const REVIEW_QUEUE_FIXTURES: Record<string, ReviewQueueFixture> = {
  "single-transit": {
    id: "single-transit",
    href: "/fixtures/single_transit/review_queue.json",
    label: "Served fixture: real OSO-045 Sector 32 single-transit data",
    entryKey: "OSO-045-32-2183.132",
  },
};

export function resolveReviewQueueFixture(raw: unknown): ReviewQueueFixture | null {
  if (typeof raw !== "string") return null;
  return Object.prototype.hasOwnProperty.call(REVIEW_QUEUE_FIXTURES, raw)
    ? REVIEW_QUEUE_FIXTURES[raw]
    : null;
}

const SAFE_ID = /^[A-Za-z0-9][A-Za-z0-9_.-]{0,64}$/;

function obj(value: unknown): Record<string, unknown> {
  return value && typeof value === "object" && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : {};
}

function hasClaim(value: unknown): boolean {
  return hasConfirmationClaim(value);
}

function safeText(value: unknown, fallback: string): string {
  const text = String(value ?? "").trim();
  return !text || hasClaim(text) ? fallback : text;
}

function safeId(value: unknown, fallback = "review-target"): string {
  const text = String(value ?? "").trim();
  return SAFE_ID.test(text) && !hasClaim(text) ? text : fallback;
}

function safeNum(value: unknown, fallback: number): number {
  if (typeof value === "number" && Number.isFinite(value)) return value;
  if (typeof value === "string" && value.trim() !== "") {
    const out = Number(value);
    if (Number.isFinite(out)) return out;
  }
  return fallback;
}

function maybeNum(value: unknown): number | null {
  if (value == null) return null;
  if (typeof value === "number" && Number.isFinite(value)) return value;
  if (typeof value === "string" && value.trim() !== "") {
    const out = Number(value);
    if (Number.isFinite(out)) return out;
  }
  return null;
}

function safeBool(value: unknown, fallback: boolean): boolean {
  return typeof value === "boolean" ? value : fallback;
}

function maybeBool(value: unknown): boolean | null {
  return typeof value === "boolean" ? value : null;
}

function sanitizePixelCheck(rawValue: unknown): ReviewQueuePixelCheck {
  const raw = obj(rawValue);
  const verdict = ALLOWED_PIXEL_VERDICTS.has(String(raw.verdict)) ? String(raw.verdict) : "inconclusive";
  const rawNote = String(raw.note ?? "").trim();
  let note = !rawNote || hasClaim(rawNote) ? "Not a planet confirmation." : rawNote;
  if (!note.toLowerCase().includes("not a planet confirmation")) {
    note = `${note} Not a planet confirmation.`;
  }
  const px: ReviewQueuePixelCheck = {
    verdict,
    status: raw.status ? safeText(raw.status, "guarded") : null,
    note,
    planet_confirmation: false,
  };
  for (const key of [
    "amplitude_ppm", "amplitude_err_ppm", "amplitude_snr",
    "offset_px", "offset_err_px", "offset_snr", "pixel_scale_arcsec",
  ] as const) {
    if (key in raw) px[key] = maybeNum(raw[key]);
  }
  for (const key of ["in_transit_used", "in_transit_expected"] as const) {
    if (key in raw) {
      const value = maybeNum(raw[key]);
      px[key] = value == null ? null : Math.trunc(value);
    }
  }
  if ("tpf_source" in raw) {
    const source = safeText(raw.tpf_source, "guarded");
    px.tpf_source = ["cache", "download", "error"].includes(source) ? source : "guarded";
  }
  if ("tpf_file" in raw) {
    const tpfFile = String(raw.tpf_file ?? "").trim();
    px.tpf_file = SAFE_ID.test(tpfFile) && !hasClaim(tpfFile) ? tpfFile : null;
  }
  if ("error" in raw) {
    const error = String(raw.error ?? "").trim();
    px.error = error && !hasClaim(error) ? error : null;
  }
  return px;
}

function sanitizeStar(rawValue: unknown): SecondLookCommonModeStar | null {
  if (!rawValue || typeof rawValue !== "object" || Array.isArray(rawValue)) return null;
  const raw = rawValue as Record<string, unknown>;
  return {
    id: safeId(raw.id, "follow-up-target"),
    tic: maybeNum(raw.tic) == null ? null : Math.trunc(maybeNum(raw.tic) as number),
    sector: Math.trunc(safeNum(raw.sector, -1)),
    tc_btjd: safeNum(raw.tc_btjd, 0),
    offset_hours: safeNum(raw.offset_hours, 0),
    depth_ppm: safeNum(raw.depth_ppm, 0),
    snr: safeNum(raw.snr, 0),
    event_origin: safeText(raw.event_origin, "event"),
    is_target: safeBool(raw.is_target, false),
  };
}

function sanitizeMap(rawValue: unknown): SecondLookCommonModeMap | null {
  if (!rawValue || typeof rawValue !== "object" || Array.isArray(rawValue)) return null;
  const raw = rawValue as Record<string, unknown>;
  const mapId = safeId(raw.id);
  const sector = Math.trunc(safeNum(raw.sector, -1));
  const tc = safeNum(raw.tc_btjd, 0);
  const stars = (Array.isArray(raw.stars) ? raw.stars : [])
    .map(sanitizeStar)
    .filter((star): star is SecondLookCommonModeStar => star !== null);
  return {
    key: safeId(raw.key, `${mapId}-${sector}-${tc.toFixed(3)}`),
    id: mapId,
    kind: safeText(raw.kind, "follow_up_target"),
    tic: maybeNum(raw.tic) == null ? null : Math.trunc(maybeNum(raw.tic) as number),
    sector,
    tc_btjd: tc,
    depth_ppm: safeNum(raw.depth_ppm, 0),
    snr: safeNum(raw.snr, 0),
    n_coincident: Math.trunc(safeNum(raw.n_coincident, 0)),
    n_stars_mapped: Math.trunc(safeNum(raw.n_stars_mapped, stars.length)),
    matches_n_coincident: safeBool(raw.matches_n_coincident, false),
    window_days: safeNum(raw.window_days, 0),
    min_stars: Math.trunc(safeNum(raw.min_stars, 0)),
    max_depth_fraction: safeNum(raw.max_depth_fraction, 0),
    pool: safeText(raw.pool, "event_pool"),
    summary: safeText(raw.summary, "Cross-star common-mode map; follow-up target only."),
    stars,
  };
}

function sanitizeEntry(rawValue: unknown): ReviewQueueEntry | null {
  if (!rawValue || typeof rawValue !== "object" || Array.isArray(rawValue)) return null;
  const entry = rawValue as Record<string, unknown>;
  const classificationRaw = safeText(entry.classification, "follow_up_target");
  const classification = ["confirmed", "confirmed_planet", "planet_confirmed"].includes(classificationRaw)
    ? "follow_up_target"
    : classificationRaw;
  const px = sanitizePixelCheck(entry.pixel_check);
  const verdict = px.verdict;
  const id = safeId(entry.id);
  const sector = Math.trunc(safeNum(entry.sector, -1));
  const tc = safeNum(entry.tc_btjd, 0);
  const key = safeId(entry.key, `${id}-${sector}-${tc.toFixed(3)}`);
  const map = sanitizeMap(entry.common_mode_map);
  const mapKey = map ? map.key : null;
  const flags = (Array.isArray(entry.flags) ? entry.flags : [])
    .map((flag) => safeText(flag, "guarded"));
  return {
    key,
    id,
    tic: maybeNum(entry.tic) == null ? null : Math.trunc(maybeNum(entry.tic) as number),
    star_label: entry.star_label ? safeText(entry.star_label, "follow_up_target") : null,
    sector,
    tc_btjd: tc,
    duration_hours: safeNum(entry.duration_hours, 0),
    t14_days: maybeNum(entry.t14_days),
    depth_ppm: safeNum(entry.depth_ppm, 0),
    depth_err_ppm: maybeNum(entry.depth_err_ppm),
    snr: safeNum(entry.snr, 0),
    resid_snr: maybeNum(entry.resid_snr),
    resid_ok: maybeBool(entry.resid_ok),
    coverage: maybeNum(entry.coverage),
    centroid_hard: maybeBool(entry.centroid_hard),
    common_mode: maybeBool(entry.common_mode),
    n_coincident: maybeNum(entry.n_coincident) == null ? null : Math.trunc(maybeNum(entry.n_coincident) as number),
    flags,
    classification,
    diagnostic_only: safeBool(entry.diagnostic_only, false),
    promoted: false,
    planet_confirmation: false,
    confirmation_status: classification === "single_transit_candidate" && verdict === "off_target"
      ? "off_target_not_a_planet_confirmation"
      : "not_a_planet_confirmation",
    pixel_check: px,
    common_mode_map: map,
    common_mode_map_key: mapKey,
    common_mode_map_attached: Boolean(map),
    common_mode_star_count: map ? map.stars.length : 0,
    common_mode_matches_n_coincident: map ? map.matches_n_coincident : null,
    follow_up_status: "review_queue_only_not_promoted",
    guard: "not a planet confirmation",
  };
}

// Defense in depth: even if a malformed queue reaches the browser, no entry is
// rendered as a confirmation. Real payloads are already guarded by the Python
// exporter and the row schema check.
export function sanitizeQueue(raw: ReviewQueuePayload): ReviewQueuePayload {
  const entries: ReviewQueueEntry[] = (Array.isArray(raw.entries) ? raw.entries : [])
    .map(sanitizeEntry)
    .filter((entry): entry is ReviewQueueEntry => entry !== null);
  const single = entries.filter((e) => e.classification === "single_transit_candidate");
  const withMap = entries.filter((e) => Boolean(e.common_mode_map));
  const counts = {
    ...raw.counts,
    n_entries: entries.length,
    n_single_transit_candidates: single.length,
    n_single_transit_candidates_pixel_checked: single.filter(
      (e) => e.pixel_check.verdict !== "not_applicable" && e.pixel_check.verdict !== "not_checked",
    ).length,
    n_pixel_checked: entries.filter(
      (e) => e.pixel_check.verdict !== "not_applicable" && e.pixel_check.verdict !== "not_checked",
    ).length,
    n_pixel_not_applicable: entries.filter((e) => e.pixel_check.verdict === "not_applicable").length,
    n_pixel_not_checked: entries.filter((e) => e.pixel_check.verdict === "not_checked").length,
    n_entries_with_common_mode_map: withMap.length,
    n_maps_not_attached: entries.length - withMap.length,
    n_common_mode_map_mismatches: entries.filter((e) => e.common_mode_matches_n_coincident === false).length,
    n_planet_confirmations: 0,
  };
  const guard_text = raw.guard_text && !hasClaim(raw.guard_text) ? raw.guard_text : FALLBACK_GUARD;
  return {
    ...raw,
    entries,
    counts,
    guard_text,
    planet_confirmation: false,
    source_generated_at: raw.source_generated_at ? safeText(raw.source_generated_at, "") : raw.source_generated_at,
  };
}
