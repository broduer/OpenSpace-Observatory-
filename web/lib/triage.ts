import type { ReviewQueueEntry, ReviewQueuePayload } from "./types";

// Guarded follow-up triage. State stores only status, note and update time.
// Every export copies the pixel verdict from the review queue; triage state
// can never supply or change a pixel verdict or confirmation flag.

export const TRIAGE_STATUSES = [
  "unreviewed",
  "follow_up",
  "needs_data",
  "not_a_candidate",
] as const;

export type TriageStatus = (typeof TRIAGE_STATUSES)[number];

export const TRIAGE_STATUS_LABELS: Record<TriageStatus, string> = {
  unreviewed: "Unreviewed",
  follow_up: "Follow up",
  needs_data: "Needs more data",
  not_a_candidate: "Not a candidate",
};

export const TRIAGE_GUARD_TEXT =
  "Triage tracks follow-up only. Triage never confirms a planet. Pixel verdicts come from the review queue and are never changed here.";
export const TRIAGE_GUARD_SHORT = "not a planet confirmation";
export const TRIAGE_STORAGE_KEY = "oso.review_triage.v1";
export const NOTE_MAX_LENGTH = 1000;
export const ALLOWED_PIXEL_VERDICTS = new Set([
  "on_target", "off_target", "inconclusive", "no_data", "not_checked", "not_applicable",
]);
export const SAFE_CONFIRMATION_STATUSES = new Set([
  "not_a_planet_confirmation", "off_target_not_a_planet_confirmation",
]);
const SAFE_TOKENS = /(?:off_target_)?not_a_planet_confirmation/gi;
const SAFE_NEGATIONS = [
  /\bnot\s+a\s+planet\s+confirmation\b/gi,
  /\bnever\s+a\s+planet\s+confirmation\b/gi,
  /\bno\s+(?:entry|dip|signal|candidate|object|row|star)\b[^.;]*?\bis\s+a\s+planet\s+confirmation\b/gi,
  /\bnever\s+(?:promoted\s+(?:or\s+)?)?(?:shown\s+as\s+)?planet\s+confirmations?\b/gi,
  /\bnot\s+shown\s+as\s+planet\s+confirmations?\b/gi,
  /\bnever\s+confirms?\b/gi,
  /\bnot\s+confirm(?:ed|s)?\b/gi,
  /\bunconfirmed\b/gi,
  /\bnot\s+promoted\b/gi,
  /\bconfirmation\s+guard\b/gi,
  /\bno\s+planet\s+confirmation\b/gi,
  /\b(?:can|could|do|does|did)\s+not\s+confirm\b/gi,
  /\bcannot\s+confirm\b/gi,
];
const POSITIVE_CLAIM =
  /\bconfirm(?:s|ed|ing)?\b|\bconfirmation\b|\bplanet\s+confirmation\b|\bconfirmation\s+of\s+a\s+planet\b|\bconfirmed\s+planet\b|(?:planet|dip|signal|object)[_ -]?(?:confirmed|confirmation)\b|\b(?:confirmed|confirmation)[_ -]?(?:planet|candidate|dip|signal)\b/i;
const FLAG_KEY_RE = /(?:^|_)(?:confirm(?:ed|s|ation)?|promot(?:ed|ion)?)(?:_|$)/i;
const FALSE_ONLY_KEYS = new Set(["planet_confirmation", "promoted", "pixel_planet_confirmation"]);
const TRUTHY_STRINGS = new Set([
  "true", "yes", "1", "confirmed", "promoted", "planet confirmation", "confirmed planet",
]);
const FALSEY_STRINGS = new Set(["", "false", "no", "0", "none", "null"]);
const KEY_RE = /^[A-Za-z0-9][A-Za-z0-9_.-]{0,96}$/;
const SAFE_ID_RE = /^[A-Za-z0-9][A-Za-z0-9_.-]{0,64}$/;
const FORMULA_START = new Set(["=", "+", "-", "@", "\t", "\r", "\n"]);

export function hasConfirmationClaim(text: unknown): boolean {
  if (typeof text !== "string" || !text.trim()) return false;
  let cleaned = text.replace(SAFE_TOKENS, " ");
  for (const pattern of SAFE_NEGATIONS) cleaned = cleaned.replace(pattern, " ");
  return POSITIVE_CLAIM.test(cleaned);
}

function truthyFlag(value: unknown): boolean {
  if (typeof value === "boolean") return value;
  if (typeof value === "number") return value !== 0;
  if (typeof value === "string") {
    const text = value.trim().toLowerCase();
    if (FALSEY_STRINGS.has(text) || SAFE_CONFIRMATION_STATUSES.has(text)) return false;
    if (hasConfirmationClaim(value)) return true;
    return TRUTHY_STRINGS.has(text);
  }
  if (Array.isArray(value)) return value.length > 0;
  if (value && typeof value === "object") return Object.keys(value).length > 0;
  return value != null;
}

export function inspectConfirmationClaims(
  value: unknown,
  where = "$",
  issues: string[] = [],
): string[] {
  if (typeof value === "string") {
    if (hasConfirmationClaim(value)) {
      issues.push(`${where}: positive confirmation claim in ${JSON.stringify(value)}`);
    }
    return issues;
  }
  if (Array.isArray(value)) {
    value.forEach((item, idx) => inspectConfirmationClaims(item, `${where}[${idx}]`, issues));
    return issues;
  }
  if (!value || typeof value !== "object") return issues;
  for (const [key, item] of Object.entries(value as Record<string, unknown>)) {
    const here = `${where}.${key}`;
    const lower = key.toLowerCase();
    if (FALSE_ONLY_KEYS.has(lower)) {
      if (item !== false) issues.push(`${here}: ${key} must be false, found ${JSON.stringify(item)}`);
      continue;
    }
    if (lower === "n_planet_confirmations") {
      if (item !== 0 && item != null) {
        issues.push(`${here}: ${key} must be 0, found ${JSON.stringify(item)}`);
      }
      continue;
    }
    if (lower === "confirmation_status") {
      if (typeof item !== "string" || !SAFE_CONFIRMATION_STATUSES.has(item)) {
        issues.push(`${here}: confirmation_status must be a not-a-planet-confirmation value, found ${JSON.stringify(item)}`);
      }
      continue;
    }
    if ((lower === "verdict" || lower === "pixel_verdict") && typeof item === "string") {
      if (!ALLOWED_PIXEL_VERDICTS.has(item)) {
        issues.push(`${here}: unexpected pixel verdict ${JSON.stringify(item)}`);
      }
      continue;
    }
    if (FLAG_KEY_RE.test(lower)) {
      if (truthyFlag(item)) {
        issues.push(`${here}: truthy confirmation/promotion flag ${key}=${JSON.stringify(item)}`);
      }
      continue;
    }
    inspectConfirmationClaims(item, here, issues);
  }
  return issues;
}


export type TriageEntry = {
  status: TriageStatus;
  note: string;
  updated_at: string | null;
};

export type TriageState = {
  schema_version: 1;
  entries: Record<string, TriageEntry>;
};

export type TriageExportRow = {
  key: string;
  id: string;
  sector: number | null;
  status: TriageStatus;
  note: string;
  updated_at: string | null;
  pixel_verdict: string;
  pixel_status: string | null;
  pixel_tpf_source: string | null;
  pixel_tpf_file: string | null;
  pixel_amplitude_ppm: number | null;
  pixel_amplitude_err_ppm: number | null;
  pixel_amplitude_snr: number | null;
  pixel_offset_px: number | null;
  pixel_offset_err_px: number | null;
  pixel_offset_snr: number | null;
  pixel_planet_confirmation: false;
  promoted: false;
  planet_confirmation: false;
  confirmation_status: "not_a_planet_confirmation";
  guard: string;
};

export type TriageExport = {
  schema_version: 1;
  generated_at: string;
  source_payload: "review_queue.json";
  source_queue_generated_at: string | null;
  planet_confirmation: false;
  guard_text: string;
  counts: Record<string, number> & { n_entries: number; n_planet_confirmations: number };
  entries: TriageExportRow[];
};

function obj(value: unknown): Record<string, unknown> {
  return value && typeof value === "object" && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : {};
}

export function safeTriageKey(value: unknown): string | null {
  const text = String(value ?? "").trim();
  return KEY_RE.test(text) && !hasConfirmationClaim(text) ? text : null;
}

function safeTriageId(value: unknown): string {
  const text = String(value ?? "").trim();
  return SAFE_ID_RE.test(text) && !hasConfirmationClaim(text) ? text : "review-target";
}

function maybeFinite(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

function safeTpfSource(value: unknown): string | null {
  if (value == null) return null;
  const text = String(value).replace(/[^\x20-\x7e]/g, " ").trim().slice(0, 120);
  return text && !hasConfirmationClaim(text) ? text : null;
}

function safeTpfFile(value: unknown): string | null {
  const text = String(value ?? "").trim();
  return text && KEY_RE.test(text) && !hasConfirmationClaim(text) ? text : null;
}

function sanitizeTimestamp(value: unknown): string | null {
  if (value == null) return null;
  const text = String(value).trim().slice(0, 64);
  if (!text || hasConfirmationClaim(text)) return null;
  if (!/^[\x21-\x7e]+$/.test(text)) return null;
  return text;
}

export function sanitizeTriageNote(value: unknown): string {
  if (value == null) return "";
  let text = String(value)
    .replace(/[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f]/g, " ")
    .trim()
    .replace(/[ \t]+/g, " ")
    .replace(/\n{3,}/g, "\n\n");
  if (text.length > NOTE_MAX_LENGTH) text = text.slice(0, NOTE_MAX_LENGTH).trimEnd();
  return hasConfirmationClaim(text) ? "" : text;
}

export function sanitizeTriageStatus(value: unknown): TriageStatus {
  return TRIAGE_STATUSES.includes(value as TriageStatus) ? (value as TriageStatus) : "unreviewed";
}

export function defaultTriageState(): TriageState {
  return { schema_version: 1, entries: {} };
}

export function sanitizeTriageState(raw: unknown): TriageState {
  const state = defaultTriageState();
  const entries = obj(obj(raw).entries);
  for (const [rawKey, rawEntry] of Object.entries(entries)) {
    const key = safeTriageKey(rawKey);
    if (!key || !rawEntry || typeof rawEntry !== "object" || Array.isArray(rawEntry)) continue;
    const entry = rawEntry as Record<string, unknown>;
    state.entries[key] = {
      status: sanitizeTriageStatus(entry.status),
      note: sanitizeTriageNote(entry.note),
      updated_at: sanitizeTimestamp(entry.updated_at),
    };
  }
  return state;
}

function withEntry(state: TriageState, key: string): { next: TriageState; entry: TriageEntry } {
  const next = sanitizeTriageState(state);
  const entry = next.entries[key] ?? { status: "unreviewed" as TriageStatus, note: "", updated_at: null };
  next.entries[key] = entry;
  return { next, entry };
}

export function setTriageStatus(
  state: TriageState,
  key: string,
  status: TriageStatus,
  now: string = new Date().toISOString(),
): TriageState {
  const safeKey = safeTriageKey(key);
  if (!safeKey) throw new Error(`Invalid review queue key: ${String(key)}`);
  if (!TRIAGE_STATUSES.includes(status)) throw new Error(`Unknown triage status: ${String(status)}`);
  const { next, entry } = withEntry(state, safeKey);
  next.entries[safeKey] = {
    status, note: entry.note, updated_at: sanitizeTimestamp(now) ?? new Date().toISOString(),
  };
  return next;
}

export function setTriageNote(
  state: TriageState,
  key: string,
  note: string | null,
  now: string = new Date().toISOString(),
): TriageState {
  const safeKey = safeTriageKey(key);
  if (!safeKey) throw new Error(`Invalid review queue key: ${String(key)}`);
  const { next, entry } = withEntry(state, safeKey);
  next.entries[safeKey] = {
    status: entry.status,
    note: sanitizeTriageNote(note),
    updated_at: sanitizeTimestamp(now) ?? new Date().toISOString(),
  };
  return next;
}

export function buildTriageExport(
  queue: ReviewQueuePayload,
  state: TriageState,
  generatedAt: string = new Date().toISOString(),
): TriageExport {
  const cleanState = sanitizeTriageState(state);
  const entries: TriageExportRow[] = [];
  for (const entry of (queue.entries ?? []) as ReviewQueueEntry[]) {
    const key = safeTriageKey(entry.key);
    if (!key) continue;
    const rawVerdict = String(entry.pixel_check?.verdict ?? "not_checked");
    const verdict = ALLOWED_PIXEL_VERDICTS.has(rawVerdict) ? rawVerdict : "inconclusive";
    const rawStatus = entry.pixel_check?.status;
    let pixelStatus: string | null = null;
    if (rawStatus != null) {
      pixelStatus = String(rawStatus)
        .replace(/[^\x20-\x7e]/g, " ")
        .trim()
        .slice(0, 120);
      if (pixelStatus && hasConfirmationClaim(pixelStatus)) pixelStatus = "guarded";
      if (!pixelStatus) pixelStatus = null;
    }
    const tr = cleanState.entries[key] ?? { status: "unreviewed", note: "", updated_at: null };
    entries.push({
      key,
      id: safeTriageId(entry.id),
      sector: typeof entry.sector === "number" && Number.isFinite(entry.sector) ? entry.sector : null,
      status: tr.status,
      note: tr.note,
      updated_at: tr.updated_at,
      pixel_verdict: verdict,
      pixel_status: pixelStatus,
      pixel_tpf_source: safeTpfSource(entry.pixel_check?.tpf_source),
      pixel_tpf_file: safeTpfFile(entry.pixel_check?.tpf_file),
      pixel_amplitude_ppm: maybeFinite(entry.pixel_check?.amplitude_ppm),
      pixel_amplitude_err_ppm: maybeFinite(entry.pixel_check?.amplitude_err_ppm),
      pixel_amplitude_snr: maybeFinite(entry.pixel_check?.amplitude_snr),
      pixel_offset_px: maybeFinite(entry.pixel_check?.offset_px),
      pixel_offset_err_px: maybeFinite(entry.pixel_check?.offset_err_px),
      pixel_offset_snr: maybeFinite(entry.pixel_check?.offset_snr),
      pixel_planet_confirmation: false,
      promoted: false,
      planet_confirmation: false,
      confirmation_status: "not_a_planet_confirmation",
      guard: TRIAGE_GUARD_SHORT,
    });
  }
  const counts: TriageExport["counts"] = {
    n_entries: entries.length,
    n_planet_confirmations: 0,
    n_unreviewed: entries.filter((e) => e.status === "unreviewed").length,
    n_follow_up: entries.filter((e) => e.status === "follow_up").length,
    n_needs_data: entries.filter((e) => e.status === "needs_data").length,
    n_not_a_candidate: entries.filter((e) => e.status === "not_a_candidate").length,
  };
  return {
    schema_version: 1,
    generated_at: sanitizeTimestamp(generatedAt) ?? new Date().toISOString(),
    source_payload: "review_queue.json",
    source_queue_generated_at: sanitizeTimestamp(queue.generated_at),
    planet_confirmation: false,
    guard_text: TRIAGE_GUARD_TEXT,
    counts,
    entries,
  };
}

export function csvSafe(value: unknown): string {
  if (value == null) return "";
  const text = typeof value === "boolean" ? (value ? "True" : "False") : String(value);
  const stripped = text.replace(/^[ \u00a0]+/, "");
  if (stripped && FORMULA_START.has(stripped[0])) return `'${text}`;
  return text;
}

export const TRIAGE_CSV_FIELDS = [
  "key", "id", "sector", "status", "note", "updated_at", "pixel_verdict",
  "pixel_status", "pixel_tpf_source", "pixel_tpf_file", "pixel_amplitude_ppm",
  "pixel_amplitude_err_ppm", "pixel_amplitude_snr", "pixel_offset_px",
  "pixel_offset_err_px", "pixel_offset_snr", "promoted", "planet_confirmation",
  "confirmation_status", "guard",
] as const;

function csvCell(value: unknown): string {
  const text = value == null ? "" : String(value);
  return /[",\r\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
}

export function triageCsvText(exported: TriageExport): string {
  const lines = [TRIAGE_CSV_FIELDS.join(",")];
  for (const row of exported.entries) {
    lines.push(
      TRIAGE_CSV_FIELDS.map((field) => csvCell(csvSafe(row[field]))).join(","),
    );
  }
  return `${lines.join("\n")}\n`;
}

export function loadTriageState(): TriageState {
  if (typeof window === "undefined") return defaultTriageState();
  try {
    const raw = window.localStorage.getItem(TRIAGE_STORAGE_KEY);
    return raw ? sanitizeTriageState(JSON.parse(raw)) : defaultTriageState();
  } catch {
    return defaultTriageState();
  }
}

export function saveTriageState(state: TriageState): void {
  if (typeof window === "undefined") return;
  try {
    window.localStorage.setItem(TRIAGE_STORAGE_KEY, JSON.stringify(sanitizeTriageState(state)));
  } catch {
    // Storage can be blocked in private modes; the in-memory state still exports.
  }
}
