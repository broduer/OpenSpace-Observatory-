import schemaJson from "./evidence_packet.schema.json" with { type: "json" };
import type {
  Candidate,
  LongSearchPayload,
  ReviewQueuePayload,
  SecondLookPayload,
  SingleEventPixelPayload,
} from "./types";

export type EvidenceSchema = Record<string, unknown>;
export const EVIDENCE_SCHEMA = schemaJson as EvidenceSchema;

export type EvidenceTpfChecksum = {
  status: "recorded" | "missing";
  algorithm: "sha256";
  sha256: string | null;
  sidecar_file: string | null;
};

export type EvidenceInputs = {
  target: { id: string; tic: number; ra_deg: number | null; dec_deg: number | null };
  sector: { primary: number; companion: number; used: number[]; pixel_checked: number[] };
  cadence: { light_curve_seconds: number; pixel_seconds: number; source: string };
  file_names: {
    light_curves: Array<{ sector: number; filename: string; source: string }>;
    tpfs: Array<{
      sector: number;
      filename: string | null;
      source: string | null;
      checksum: EvidenceTpfChecksum;
    }>;
    unresolved_light_curve_sectors: number[];
  };
  commit: string;
  missing: string[];
};

export type EvidenceFlag = { code: string; severity: string; detail: string };
export type EvidencePixelFlag = {
  code: string;
  severity: string;
  sector: number | null;
  detail: string | null;
};

export type EvidenceCandidateBlock = {
  id: string;
  tic: number;
  label: string | null;
  confidence: string | null;
  status: string | null;
  reason: string | null;
  survey_snr: number | null;
  survey_reason: string | null;
  flags: EvidenceFlag[];
};

export type EvidenceLightCurveSummary = {
  status: "recorded" | "partial" | "missing";
  signal: Record<string, number | null>;
  shape: Record<string, number | null>;
  secondary: Record<string, number | null>;
  centroid: Record<string, number | null>;
  keplerian: Record<string, number | null>;
  ls: Record<string, number | null>;
  baseline_days: number | null;
  n_points: number | null;
  per_sector: Array<{
    sector: number;
    n_clean: number | null;
    raw_scatter_ppm: number | null;
    flat_scatter_ppm: number | null;
    baseline_days: number | null;
  }>;
  data_sources: string[];
  missing: string[];
};

export type EvidencePixelCheck = {
  status: "recorded" | "missing";
  source_payload: string | null;
  verdict: string | null;
  check_status: string | null;
  label: string | null;
  confidence: string | null;
  amplitude_ppm: number | null;
  amplitude_err_ppm: number | null;
  amplitude_snr: number | null;
  offset_px: number | null;
  offset_err_px: number | null;
  offset_arcsec: number | null;
  offset_snr: number | null;
  n_sectors: number | null;
  n_sectors_used: number | null;
  n_transits: number | null;
  quality_policy: string | null;
  flags: EvidencePixelFlag[];
  thresholds: Record<string, number | null>;
  sectors: Array<{
    sector: number;
    tpf_file: string | null;
    tpf_source: string | null;
    tpf_checksum: EvidenceTpfChecksum;
  }>;
  missing: string[];
};

export type EvidenceValidation = {
  stage: string;
  stage_source: string;
  status: string | null;
  label: string | null;
  confidence: string | null;
  reason: string | null;
  reasons: string[];
  flags: EvidenceFlag[];
  survey_snr: number | null;
  survey_reason: string | null;
  missing: string[];
};

export type EvidenceTriage = {
  status: "recorded" | "missing" | "not_applicable";
  why: string;
  entries: Array<{
    key: string;
    status: string | null;
    note: string | null;
    updated_at: string | null;
  }>;
  missing: string[];
};

export type EvidenceArchiveComparison = {
  status: "recorded" | "partial" | "missing";
  nasa_exoplanet_archive: {
    status: "recorded" | "missing";
    is_toi_host: boolean | null;
    is_planet_host: boolean | null;
    toi_target_count: number | null;
    planet_target_count: number | null;
    toi_coordinate_match_count: number | null;
    planet_coordinate_match_count: number | null;
    toi_matches: Array<{
      toi: string | null;
      tfopwg_disp: string | null;
      pl_orbper: number | null;
    }>;
    planet_matches: Array<{ pl_name: string | null; disc_year: number | null }>;
  };
  vsx: {
    status: "recorded" | "missing";
    n_matches: number | null;
    matches: Array<{
      name: string | null;
      type: string | null;
      period_days: number | null;
      max_mag: number | null;
      min_mag: number | null;
      separation_arcsec: number | null;
    }>;
  };
  asassn: {
    status: "recorded" | "missing";
    n_matches: number | null;
    matches: Array<{
      name: string | null;
      type: string | null;
      period_days: number | null;
      amplitude_mag: number | null;
      vmag: number | null;
      tic: number | null;
      tic_match: boolean | null;
      separation_arcsec: number | null;
    }>;
  };
  gaia_neighbors: {
    status: "recorded" | "missing";
    n_sources: number | null;
    crowding_ratio_21: number | null;
    close_neighbor_risk: boolean | null;
    risk_reason: string | null;
    target: {
      source_id: number | null;
      ruwe: number | null;
      g_mag: number | null;
      separation_arcsec: number | null;
    };
    neighbors: Array<{
      source_id: number | null;
      ruwe: number | null;
      g_mag: number | null;
      delta_g: number | null;
      separation_arcsec: number | null;
    }>;
  };
  exofop: {
    status: "recorded" | "missing";
    url: string | null;
    ok: boolean | null;
    tois: number | null;
    ctois: number | null;
    planets: number | null;
    stellar_companions: number | null;
    has_any: boolean | null;
    error: string | null;
  };
  missing: string[];
};

export type EvidencePacket = {
  schema_version: 1;
  packet_type: "candidate_evidence_packet";
  generated_at: string;
  planet_confirmation: false;
  not_confirmed_note: string;
  candidate: EvidenceCandidateBlock;
  inputs: EvidenceInputs;
  light_curve_summary: EvidenceLightCurveSummary;
  pixel_check: EvidencePixelCheck;
  validation: EvidenceValidation;
  triage: EvidenceTriage;
  archive_comparison: EvidenceArchiveComparison;
  missing: string[];
};

type SchemaNode = Record<string, unknown>;

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isFiniteNumber(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value);
}

function resolveRef(ref: string, root: SchemaNode): SchemaNode {
  if (!ref.startsWith("#/")) throw new Error(`unsupported schema reference: ${ref}`);
  let node: unknown = root;
  for (const rawPart of ref.slice(2).split("/")) {
    const part = rawPart.replace(/~1/g, "/").replace(/~0/g, "~");
    if (!isRecord(node)) throw new Error(`schema reference does not resolve to an object: ${ref}`);
    node = node[part];
  }
  if (!isRecord(node)) throw new Error(`schema reference does not resolve to an object: ${ref}`);
  return node;
}

function matchesType(value: unknown, expected: string): boolean {
  if (expected === "object") return isRecord(value);
  if (expected === "array") return Array.isArray(value);
  if (expected === "string") return typeof value === "string";
  if (expected === "boolean") return typeof value === "boolean";
  if (expected === "null") return value === null;
  if (expected === "integer") return typeof value === "number" && Number.isInteger(value);
  if (expected === "number") return isFiniteNumber(value);
  throw new Error(`unsupported schema type: ${expected}`);
}

function matchesConst(value: unknown, expected: unknown): boolean {
  return Object.is(value, expected);
}

function validateNode(
  value: unknown,
  schema: SchemaNode,
  path: string,
  root: SchemaNode,
  errors: string[],
): void {
  if (typeof schema.$ref === "string") {
    validateNode(value, resolveRef(schema.$ref, root), path, root, errors);
    return;
  }
  if ("const" in schema && !matchesConst(value, schema.const)) {
    errors.push(`${path}: expected constant ${JSON.stringify(schema.const)}, got ${JSON.stringify(value)}`);
    return;
  }
  if (Array.isArray(schema.enum)) {
    if (!schema.enum.some((item) => matchesConst(value, item))) {
      errors.push(`${path}: value ${JSON.stringify(value)} is not one of ${JSON.stringify(schema.enum)}`);
      return;
    }
  }
  if (schema.type !== undefined) {
    const expectedTypes = Array.isArray(schema.type) ? schema.type : [schema.type];
    if (!expectedTypes.some((item) => typeof item === "string" && matchesType(value, item))) {
      errors.push(`${path}: expected ${expectedTypes.join(", ")}, got ${value === null ? "null" : Array.isArray(value) ? "array" : typeof value}`);
      return;
    }
  }
  if (isRecord(value)) {
    const required = Array.isArray(schema.required) ? schema.required : [];
    for (const key of required) {
      if (typeof key === "string" && !(key in value)) {
        errors.push(`${path}: missing required field '${key}'`);
      }
    }
    const properties = isRecord(schema.properties) ? schema.properties : {};
    const additional = schema.additionalProperties === undefined ? true : schema.additionalProperties;
    for (const [key, item] of Object.entries(value)) {
      const childPath = `${path}.${key}`;
      const propertySchema = properties[key];
      if (isRecord(propertySchema)) {
        validateNode(item, propertySchema, childPath, root, errors);
      } else if (additional === false) {
        errors.push(`${path}: unknown field '${key}'`);
      } else if (isRecord(additional)) {
        validateNode(item, additional, childPath, root, errors);
      }
    }
  }
  if (Array.isArray(value)) {
    if (isRecord(schema.items)) {
      value.forEach((item, index) => validateNode(item, schema.items as SchemaNode, `${path}[${index}]`, root, errors));
    }
    if (isFiniteNumber(schema.minItems) && value.length < schema.minItems) {
      errors.push(`${path}: expected at least ${schema.minItems} item(s)`);
    }
  }
  if (typeof value === "string") {
    if (isFiniteNumber(schema.minLength) && value.length < schema.minLength) {
      errors.push(`${path}: string is shorter than ${schema.minLength} character(s)`);
    }
    if (isFiniteNumber(schema.maxLength) && value.length > schema.maxLength) {
      errors.push(`${path}: string is longer than ${schema.maxLength} character(s)`);
    }
    if (typeof schema.pattern === "string" && !new RegExp(schema.pattern).test(value)) {
      errors.push(`${path}: string does not match pattern ${JSON.stringify(schema.pattern)}`);
    }
  }
  if (isFiniteNumber(value)) {
    if (isFiniteNumber(schema.minimum) && value < schema.minimum) {
      errors.push(`${path}: value ${value} is below minimum ${schema.minimum}`);
    }
    if (isFiniteNumber(schema.maximum) && value > schema.maximum) {
      errors.push(`${path}: value ${value} is above maximum ${schema.maximum}`);
    }
  }
}

export function validateEvidencePacket(
  value: unknown,
  schema: SchemaNode = EVIDENCE_SCHEMA,
): string[] {
  const errors: string[] = [];
  validateNode(value, schema, "$", schema, errors);
  return errors;
}

export function checkEvidencePacket(
  value: unknown,
  schema: SchemaNode = EVIDENCE_SCHEMA,
): { ok: true; packet: EvidencePacket } | { ok: false; errors: string[] } {
  const errors = validateEvidencePacket(value, schema);
  if (errors.length) return { ok: false, errors };
  return { ok: true, packet: value as EvidencePacket };
}

export function exportEvidencePacket(
  packet: EvidencePacket,
  schema: SchemaNode = EVIDENCE_SCHEMA,
): string {
  const errors = validateEvidencePacket(packet, schema);
  if (errors.length) throw new Error(`invalid evidence packet: ${errors.join("; ")}`);
  return `${JSON.stringify(packet, null, 1)}\n`;
}

export function importEvidencePacket(
  text: string,
  schema: SchemaNode = EVIDENCE_SCHEMA,
): EvidencePacket {
  let parsed: unknown;
  try {
    parsed = JSON.parse(text);
  } catch (err) {
    throw new Error(`evidence packet is not valid JSON: ${err instanceof Error ? err.message : String(err)}`);
  }
  const errors = validateEvidencePacket(parsed, schema);
  if (errors.length) throw new Error(`invalid evidence packet: ${errors.join("; ")}`);
  return JSON.parse(JSON.stringify(parsed)) as EvidencePacket;
}

// ---------------------------------------------------------------------------
// "What would qualify" view model. Every number and label comes from stored payloads.
// ---------------------------------------------------------------------------

export const WHAT_WOULD_QUALIFY_RULE =
  "A dip enters the canonical single-transit queue only if it is a real new lower-threshold dip in secondlook.json that passes validation and is classified single_transit_candidate, so review_queue.json contains it.";
export const WHAT_WOULD_QUALIFY_NOT_PROMISE =
  "This is a description of the documented rule, not a promise that any current candidate qualifies or will qualify.";
export const WHAT_WOULD_QUALIFY_SOURCE =
  "Stored records: secondlook.json, review_queue.json, longsearch.json and single_event_pixel.json.";

export type WhatWouldQualifyRow = {
  id: string;
  sector: number | null;
  classification: string;
  rank: number | null;
  pixelVerdict: string | null;
  evidenceAvailable: boolean;
  inQueue: boolean;
  queueClassification: string | null;
  newDipClassification: string | null;
  shortfall: string;
};

export type WhatWouldQualifyView = {
  ruleText: string;
  notPromise: string;
  sourceNote: string;
  queueEntries: number;
  queueSingleTransit: number;
  newDips: number;
  newSingleDips: number;
  newDipClassifications: Array<{ classification: string; count: number }>;
  queueClassifications: Array<{ classification: string; count: number }>;
  rows: WhatWouldQualifyRow[];
  thisCandidate: {
    id: string;
    label: string;
    inQueue: boolean;
    queueClassification: string | null;
    newDipClassification: string | null;
    shortfall: string;
  } | null;
};

export type WhatWouldQualifyInput = {
  longsearch: LongSearchPayload | null | undefined;
  secondlook: SecondLookPayload | null | undefined;
  reviewQueue: ReviewQueuePayload | null | undefined;
  singleEventPixel?: SingleEventPixelPayload | null | undefined;
  candidates?: Candidate[] | null;
  candidateId?: string | null;
  availableEvidenceIds?: string[] | null;
};

type CountMap = Array<{ classification: string; count: number }>;

function storedCountMap(raw: unknown): CountMap | null {
  if (!isRecord(raw)) return null;
  const rows: CountMap = [];
  for (const [classification, value] of Object.entries(raw)) {
    if (!isFiniteNumber(value)) return null;
    rows.push({ classification, count: value });
  }
  rows.sort((a, b) => a.classification.localeCompare(b.classification));
  return rows;
}

function storedCount(raw: unknown): number | null {
  return isFiniteNumber(raw) ? raw : null;
}

function rowShortfall(
  id: string,
  sector: number | null,
  classification: string,
  pixelVerdict: string | null,
  queueEntry: Record<string, unknown> | undefined,
  newDip: Record<string, unknown> | undefined,
): string {
  if (queueEntry) {
    const queueClass = typeof queueEntry.classification === "string" ? queueEntry.classification : "missing";
    if (queueClass === "single_transit_candidate") {
      return `Stored in review_queue.json with classification single_transit_candidate (sector ${String(queueEntry.sector ?? "missing")}).`;
    }
    return `Stored in review_queue.json with classification ${queueClass}, not single_transit_candidate.`;
  }
  if (newDip) {
    const dipClass = typeof newDip.classification === "string" ? newDip.classification : "missing";
    if (dipClass === "single_transit_candidate") {
      return `Stored in secondlook.json new_events with classification single_transit_candidate, but not in review_queue.json.`;
    }
    return `Stored in secondlook.json new_events with classification ${dipClass}, not single_transit_candidate, and not in review_queue.json.`;
  }
  const pixel = pixelVerdict ? `; stored single_event_pixel.json verdict ${pixelVerdict}` : "";
  return `Longsearch classification ${classification} for sector ${sector ?? "missing"}${pixel}; not a new lower-threshold dip in secondlook.json new_events and not in review_queue.json.`;
}

export function buildWhatWouldQualify(input: WhatWouldQualifyInput): WhatWouldQualifyView | null {
  const { longsearch, secondlook, reviewQueue } = input;
  if (!longsearch || !isRecord(longsearch) || !Array.isArray(longsearch.single_transit_candidates)) return null;
  if (!secondlook || !isRecord(secondlook) || !isRecord(secondlook.unflagged_search)) return null;
  if (!reviewQueue || !isRecord(reviewQueue) || !isRecord(reviewQueue.counts) || !Array.isArray(reviewQueue.entries)) return null;
  const us = secondlook.unflagged_search as unknown as Record<string, unknown>;
  if (!Array.isArray(us.new_events)) return null;
  const newDipClassifications = storedCountMap(us.new_events_by_classification);
  if (newDipClassifications === null) return null;
  const queueEntries = storedCount(reviewQueue.counts.n_entries);
  const queueSingleTransit = storedCount(reviewQueue.counts.n_single_transit_candidates);
  const newDips = storedCount(us.n_new_events_vs_canonical);
  const newSingleDips = storedCount(us.n_new_single_transit_candidates);
  if (queueEntries === null || queueSingleTransit === null || newDips === null || newSingleDips === null) return null;

  const rawRanked = longsearch.single_transit_candidates as unknown[];
  const ranked: Array<{ id: string; sector: number | null; classification: string; rank: number | null }> = [];
  for (const raw of rawRanked) {
    if (!isRecord(raw)) return null;
    if (typeof raw.id !== "string" || typeof raw.classification !== "string") return null;
    if (raw.sector !== null && raw.sector !== undefined && !isFiniteNumber(raw.sector)) return null;
    if (raw.rank !== null && raw.rank !== undefined && !isFiniteNumber(raw.rank)) return null;
    ranked.push({
      id: raw.id,
      sector: isFiniteNumber(raw.sector) ? raw.sector : null,
      classification: raw.classification,
      rank: isFiniteNumber(raw.rank) ? raw.rank : null,
    });
  }

  const queueEntryRecords: Record<string, unknown>[] = [];
  const queueByClassification = new Map<string, number>();
  for (const raw of reviewQueue.entries as unknown[]) {
    if (!isRecord(raw)) return null;
    if (typeof raw.id !== "string" || typeof raw.classification !== "string") return null;
    queueEntryRecords.push(raw);
    queueByClassification.set(raw.classification, (queueByClassification.get(raw.classification) ?? 0) + 1);
  }
  const queueClassifications: CountMap = Array.from(queueByClassification.entries())
    .map(([classification, count]) => ({ classification, count }))
    .sort((a, b) => a.classification.localeCompare(b.classification));

  const newDipRecords: Record<string, unknown>[] = [];
  for (const raw of us.new_events as unknown[]) {
    if (!isRecord(raw)) return null;
    if (typeof raw.id !== "string" || typeof raw.classification !== "string") return null;
    newDipRecords.push(raw);
  }

  const availableEvidence = new Set(
    Array.isArray(input.availableEvidenceIds)
      ? input.availableEvidenceIds.filter((item): item is string => typeof item === "string")
      : [],
  );

  const pixelById = new Map<string, string>();
  const pixelCandidates = input.singleEventPixel?.candidates;
  if (Array.isArray(pixelCandidates)) {
    for (const raw of pixelCandidates) {
      if (isRecord(raw) && typeof raw.id === "string" && typeof raw.verdict === "string") {
        pixelById.set(raw.id, raw.verdict);
      }
    }
  }

  const findQueueEntry = (id: string, sector: number | null) =>
    queueEntryRecords.find((entry) =>
      entry.id === id && (sector === null || entry.sector === sector || !isFiniteNumber(entry.sector))
    );
  const findNewDip = (id: string, sector: number | null) =>
    newDipRecords.find((event) =>
      event.id === id && (sector === null || event.sector === sector || !isFiniteNumber(event.sector))
    );

  const rows: WhatWouldQualifyRow[] = ranked.map((item) => {
    const queueEntry = findQueueEntry(item.id, item.sector);
    const newDip = findNewDip(item.id, item.sector);
    const pixelVerdict = pixelById.get(item.id) ?? null;
    return {
      id: item.id,
      sector: item.sector,
      classification: item.classification,
      rank: item.rank,
      pixelVerdict,
      evidenceAvailable: availableEvidence.has(item.id),
      inQueue: Boolean(queueEntry),
      queueClassification: queueEntry && typeof queueEntry.classification === "string" ? queueEntry.classification : null,
      newDipClassification: newDip && typeof newDip.classification === "string" ? newDip.classification : null,
      shortfall: rowShortfall(item.id, item.sector, item.classification, pixelVerdict, queueEntry, newDip),
    };
  });

  let thisCandidate: WhatWouldQualifyView["thisCandidate"] = null;
  if (input.candidateId) {
    const candidate = (input.candidates ?? []).find(
      (item) => item.id.toLowerCase() === input.candidateId!.toLowerCase(),
    );
    if (candidate && typeof candidate.id === "string" && typeof candidate.label === "string") {
      const queueEntry = findQueueEntry(candidate.id, null);
      const newDip = findNewDip(candidate.id, null);
      const queueClassification = queueEntry && typeof queueEntry.classification === "string" ? queueEntry.classification : null;
      const newDipClassification = newDip && typeof newDip.classification === "string" ? newDip.classification : null;
      let shortfall: string;
      if (queueEntry) {
        shortfall = queueClassification === "single_transit_candidate"
          ? "Stored in review_queue.json with classification single_transit_candidate."
          : `Stored in review_queue.json with classification ${queueClassification ?? "missing"}, not single_transit_candidate.`;
      } else if (newDip) {
        shortfall = newDipClassification === "single_transit_candidate"
          ? "Stored in secondlook.json new_events with classification single_transit_candidate, but not in review_queue.json."
          : `Stored in secondlook.json new_events with classification ${newDipClassification ?? "missing"}, not single_transit_candidate, and not in review_queue.json.`;
      } else {
        shortfall = `Stored candidate label ${candidate.label}; no review_queue.json entry and no secondlook.json new_events entry for this candidate id.`;
      }
      thisCandidate = {
        id: candidate.id,
        label: candidate.label,
        inQueue: Boolean(queueEntry),
        queueClassification,
        newDipClassification,
        shortfall,
      };
    }
  }

  return {
    ruleText: WHAT_WOULD_QUALIFY_RULE,
    notPromise: WHAT_WOULD_QUALIFY_NOT_PROMISE,
    sourceNote: WHAT_WOULD_QUALIFY_SOURCE,
    queueEntries,
    queueSingleTransit,
    newDips,
    newSingleDips,
    newDipClassifications,
    queueClassifications,
    rows,
    thisCandidate,
  };
}
