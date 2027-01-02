// Node test for payload schema/version checks. Run with `npm run test:payloads`.
import assert from "node:assert";
import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { HISTORY_HASHED_PAYLOADS, MANIFEST_BUNDLE_PAYLOADS, PAYLOAD_RULES, checkPayload, checkPayloadText } from "../lib/payloadVersion.ts";
import { comparePayloadHashes } from "../lib/historyAlert.ts";
import {
  buildWhatWouldQualify, exportEvidencePacket, importEvidencePacket, validateEvidencePacket,
  WHAT_WOULD_QUALIFY_NOT_PROMISE, WHAT_WOULD_QUALIFY_RULE,
} from "../lib/evidence.ts";
import {
  TRIAGE_STATUSES, buildTriageExport, csvSafe, defaultTriageState, hasConfirmationClaim,
  inspectConfirmationClaims, sanitizeTriageNote, sanitizeTriageState,
  setTriageNote, setTriageStatus, triageCsvText,
} from "../lib/triage.ts";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const dataDir = path.join(root, "public", "data");
let failures = 0;
function check(name, condition, detail = "") {
  if (condition) {
    console.log(`PASS ${name}`);
  } else {
    failures += 1;
    console.error(`FAIL ${name}${detail ? `: ${detail}` : ""}`);
  }
}

// Every current canonical payload for a known rule must pass.
for (const file of Object.keys(PAYLOAD_RULES)) {
  const full = path.join(dataDir, file);
  if (!fs.existsSync(full)) {
    check(`current ${file} exists`, false, "missing from public/data");
    continue;
  }
  try {
    const parsed = JSON.parse(fs.readFileSync(full, "utf8"));
    const res = checkPayload(file, parsed);
    check(`current ${file} passes schema check`, res.ok, res.ok ? "" : res.error);
  } catch (err) {
    check(`current ${file} parses`, false, String(err));
  }
}

// Legacy non-versioned payloads that keep their required keys still load.
const legacyViewer = {
  generated_at: "2026-01-01T00:00:00Z",
  survey_name: "test",
  method: "test",
  not_confirmed_note: "not a confirmation",
  counts: { n_ranked_single_transits: 0, n_viewers: 0, n_with_pixel_check: 0 },
  events: [],
};
const legacyViewerRes = checkPayload("single_event_viewer.json", legacyViewer);
check("legacy viewer (no schema_version) loads", legacyViewerRes.ok && legacyViewerRes.legacy && legacyViewerRes.version === 1);

const legacyLong = {
  counts: { n_candidates: 0 },
  candidate_ranking: [],
  single_transit_candidates: [],
};
const legacyLongRes = checkPayload("longsearch.json", legacyLong);
check("legacy longsearch (v1 shape) loads", legacyLongRes.ok && legacyLongRes.legacy);

// Older secondlook (schema v1, no extended_validation) must fail clearly, not show wrong numbers.
const oldSecondlook = {
  generated_at: "2026-01-01T00:00:00Z",
  survey_name: "test",
  method: "test",
  planet_confirmation: false,
  not_confirmed_note: "not a confirmation",
  thresholds_validation: {},
  repeat_checks: [],
  unflagged_search: {},
  counts: { n_repeat_targets_checked: 2 },
};
const oldRes = checkPayload("secondlook.json", oldSecondlook);
check("old secondlook v1 fails with clear message", !oldRes.ok && /schema v1/.test(oldRes.error) && /v3/.test(oldRes.error), oldRes.ok ? "unexpected pass" : oldRes.error);
check("old secondlook error names missing fields", !oldRes.ok && oldRes.missing.includes("extended_validation") && oldRes.missing.includes("common_mode_maps"));

// Explicit old schema_version too.
const oldExplicit = checkPayload("secondlook.json", { ...oldSecondlook, schema_version: 1 });
check("explicit schema_version 1 secondlook fails", !oldExplicit.ok && /schema v1/.test(oldExplicit.error));

// Newer payload must fail clearly, not be read with missing semantics.
const futureViewer = checkPayload("single_event_viewer.json", { ...legacyViewer, schema_version: 99 });
check("newer viewer schema fails clearly", !futureViewer.ok && /newer than this dashboard supports/.test(futureViewer.error));

// Older v2 secondlook (no wider extended grid) must fail clearly, not show stale numbers.
const v2Secondlook = {
  schema_version: 2,
  thresholds_validation: {},
  extended_validation: {},
  unflagged_search: {},
  repeat_checks: [],
  common_mode_maps: [],
  counts: {},
};
const v2Res = checkPayload("secondlook.json", v2Secondlook);
check("secondlook v2 fails with clear message", !v2Res.ok && /schema v2/.test(v2Res.error) && /v3/.test(v2Res.error), v2Res.ok ? "unexpected pass" : v2Res.error);

// Missing required keys in v3 secondlook must fail clearly.
const completeSecondlook = { ...v2Secondlook, schema_version: 3 };
check("complete v3 secondlook passes", checkPayload("secondlook.json", completeSecondlook).ok);
const missingCounts = { ...completeSecondlook };
delete missingCounts.counts;
const missingRes = checkPayload("secondlook.json", missingCounts);
check("v3 secondlook missing counts fails clearly", !missingRes.ok && /missing required fields: counts/.test(missingRes.error));

// Wrong-type keys must fail clearly.
const badArrays = { ...completeSecondlook, common_mode_maps: {}, repeat_checks: "none" };
const badArraysRes = checkPayload("secondlook.json", badArrays);
check("v3 secondlook wrong key types fail clearly", !badArraysRes.ok && badArraysRes.missing.includes("repeat_checks[]") && badArraysRes.missing.includes("common_mode_maps[]"));

// Review queue schema checks.
const goodQueue = {
  schema_version: 1,
  counts: { n_planet_confirmations: 0 },
  guard_text: "This queue is not a planet confirmation.",
  entries: [],
};
check("review_queue v1 passes", checkPayload("review_queue.json", goodQueue).ok);
const badQueue = { ...goodQueue, entries: {} };
delete badQueue.guard_text;
const badQueueRes = checkPayload("review_queue.json", badQueue);
check("review_queue missing guard and entries array fails clearly", !badQueueRes.ok && badQueueRes.missing.includes("guard_text") && badQueueRes.missing.includes("entries[]"));
const oldQueue = checkPayload("review_queue.json", { ...goodQueue, schema_version: 0 });
check("review_queue invalid schema_version fails", !oldQueue.ok && /invalid schema_version/.test(oldQueue.error));

// History alert: a payload hash change without a new snapshot must trigger.
check("history-hashed payload list includes review_queue.json", HISTORY_HASHED_PAYLOADS.includes("review_queue.json"));
check("history-hashed payload list excludes run_history.json", !HISTORY_HASHED_PAYLOADS.includes("run_history.json"));
const same = comparePayloadHashes(
  { "secondlook.json": { sha256: "aaa", bytes: 10 }, "review_queue.json": { sha256: "bbb", bytes: 20 } },
  { "secondlook.json": { sha256: "aaa", bytes: 10 }, "review_queue.json": { sha256: "bbb", bytes: 20 } },
);
check("matching payload hashes are in sync", same.in_sync && same.changed_payloads.length === 0);
const changed = comparePayloadHashes(
  { "secondlook.json": { sha256: "aaa", bytes: 10 }, "review_queue.json": { sha256: "bbb", bytes: 20 } },
  { "secondlook.json": { sha256: "ddd", bytes: 11 }, "review_queue.json": { sha256: "bbb", bytes: 20 } },
);
check("changed payload hash without snapshot triggers alert",
  !changed.in_sync && changed.changed_payloads.length === 1 && changed.changed_payloads[0] === "secondlook.json"
  && changed.issues[0].includes("secondlook.json") && changed.issues[0].includes("ddd"));
const noSnapshot = comparePayloadHashes(null, { "summary.json": { sha256: "ccc", bytes: 5 } }, false);
check("missing snapshot triggers alert for visible payloads",
  !noSnapshot.in_sync && noSnapshot.changed_payloads.includes("summary.json"));
const missingOnDisk = comparePayloadHashes(
  { "targets.json": { sha256: "eee", bytes: 7 } }, {},
);
check("missing on-disk payload triggers alert", !missingOnDisk.in_sync && missingOnDisk.changed_payloads.includes("targets.json"));

// Canonical dashboard copies must match the newest run-history snapshot.
const canonicalHistory = JSON.parse(fs.readFileSync(path.join(dataDir, "run_history.json"), "utf8"));
const latestSnapshot = canonicalHistory.runs?.[canonicalHistory.runs.length - 1];
const currentHashes = {};
for (const name of HISTORY_HASHED_PAYLOADS) {
  const full = path.join(dataDir, name);
  if (!fs.existsSync(full)) continue;
  const raw = fs.readFileSync(full);
  currentHashes[name] = { sha256: crypto.createHash("sha256").update(raw).digest("hex"), bytes: raw.length };
}
const canonicalCompare = comparePayloadHashes(latestSnapshot?.payload_hashes, currentHashes, Boolean(latestSnapshot));
check("canonical dashboard payloads match latest run-history snapshot", canonicalCompare.in_sync,
  canonicalCompare.issues.join("; "));
check("canonical latest snapshot includes review_queue.json",
  Boolean(latestSnapshot?.payload_hashes?.["review_queue.json"]?.sha256));

// Provenance manifest: canonical bundle hash recomputes from visible payloads.
const canonicalManifest = JSON.parse(fs.readFileSync(path.join(dataDir, "manifest.json"), "utf8"));
const manifestEntries = [];
for (const name of [...MANIFEST_BUNDLE_PAYLOADS].sort()) {
  const raw = fs.readFileSync(path.join(dataDir, name));
  manifestEntries.push({
    name,
    sha256: crypto.createHash("sha256").update(raw).digest("hex"),
    bytes: raw.length,
  });
}
const computedBundle = crypto.createHash("sha256").update(
  manifestEntries.map((row) => `${row.name}\0${row.sha256}\0${row.bytes}\n`).join(""), "utf8",
).digest("hex");
check("canonical manifest bundle hash matches visible payloads",
  canonicalManifest.bundle_sha256 === computedBundle,
  `${canonicalManifest.bundle_sha256} vs ${computedBundle}`);
check("canonical manifest lists every shared payload with matching hash",
  canonicalManifest.files.length === manifestEntries.length && manifestEntries.every((row) => {
    const listed = canonicalManifest.files.find((item) => item.name === row.name);
    return listed && listed.sha256 === row.sha256 && listed.bytes === row.bytes;
  }));
const badManifest = { ...canonicalManifest, bundle_sha256: "not-a-hash" };
delete badManifest.files;
const badManifestRes = checkPayload("manifest.json", badManifest);
check("manifest missing files fails clearly",
  !badManifestRes.ok && badManifestRes.missing.includes("files[]"));
const shortManifest = { ...canonicalManifest, files: canonicalManifest.files.slice(0, 2) };
check("manifest subset fails the full-bundle schema check", !checkPayload("manifest.json", shortManifest).ok);
const malformedManifest = {
  ...canonicalManifest,
  files: [{ ...canonicalManifest.files[0], bytes: "not-a-number" }, ...canonicalManifest.files.slice(1)],
};
check("manifest malformed file row fails clearly", !checkPayload("manifest.json", malformedManifest).ok);
const duplicateManifest = {
  ...canonicalManifest,
  files: [canonicalManifest.files[0], ...canonicalManifest.files.slice(0, -1)],
};
check("manifest duplicate file row fails clearly", !checkPayload("manifest.json", duplicateManifest).ok);

// Served real single-transit fixture: schema, guard, TPF fields and exports.
const servedFixture = JSON.parse(
  fs.readFileSync(path.join(root, "public", "fixtures", "single_transit", "review_queue.json"), "utf8"),
);
const servedFixtureCheck = checkPayload("review_queue.json", servedFixture);
check("served single-transit fixture passes review_queue schema", servedFixtureCheck.ok,
  servedFixtureCheck.ok ? "" : servedFixtureCheck.error);
const servedFixtureEntry = servedFixture.entries?.[0] ?? {};
check("served single-transit fixture is labeled non-canonical and guarded",
  servedFixture.fixture?.canonical_queue === false
  && servedFixture.planet_confirmation === false
  && servedFixture.counts?.n_planet_confirmations === 0
  && servedFixtureEntry.key === "OSO-045-32-2183.132"
  && servedFixtureEntry.pixel_check?.verdict === "on_target"
  && servedFixtureEntry.pixel_check?.tpf_source === "cache"
  && servedFixtureEntry.pixel_check?.tpf_file === "tess2020324010417-s0032-0000000078055898-0200-s_tp.fits"
  && inspectConfirmationClaims(servedFixture).length === 0);
const servedFixtureExport = buildTriageExport(servedFixture, defaultTriageState(), "2027-01-02T12:00:00Z");
const servedExportRow = servedFixtureExport.entries[0] ?? {};
check("served fixture triage export carries the real pixel check",
  servedExportRow.pixel_verdict === "on_target"
  && servedExportRow.pixel_status === "ok"
  && servedExportRow.pixel_tpf_source === "cache"
  && servedExportRow.pixel_tpf_file === "tess2020324010417-s0032-0000000078055898-0200-s_tp.fits"
  && Math.abs((servedExportRow.pixel_amplitude_ppm ?? 0) - 3332.8296440547806) < 1e-6
  && Math.abs((servedExportRow.pixel_offset_px ?? 0) - 0.05321480895054191) < 1e-6
  && servedExportRow.promoted === false
  && servedExportRow.planet_confirmation === false
  && inspectConfirmationClaims(servedFixtureExport).length === 0);
const servedFixtureCsv = triageCsvText(servedFixtureExport);
check("served fixture triage CSV carries TPF fields and no claim",
  servedFixtureCsv.includes("pixel_tpf_source") && servedFixtureCsv.includes("pixel_tpf_file")
  && servedFixtureCsv.includes(",cache,tess2020324010417-s0032-0000000078055898-0200-s_tp.fits,")
  && !hasConfirmationClaim(servedFixtureCsv.split("\n")[1] ?? ""));

// Guarded triage state and export: every status, cleared note, immutable pixel verdict.
const triageQueue = {
  schema_version: 1, generated_at: "2027-01-02T12:00:00Z", planet_confirmation: false,
  not_confirmed_note: "not a planet confirmation", guard_text: "not a planet confirmation",
  method: "test",
  counts: {
    n_entries: 1, n_single_transit_candidates: 1, n_single_transit_candidates_pixel_checked: 1,
    n_pixel_checked: 1, n_pixel_not_applicable: 0, n_pixel_not_checked: 0,
    n_entries_with_common_mode_map: 0, n_common_mode_map_mismatches: 0, n_maps_not_attached: 1,
    n_entries_truncated_in_source: 0, n_planet_confirmations: 0,
  },
  entries: [{
    key: "OSO-900-1-2.500", id: "OSO-900", tic: 900, star_label: "inconsistent_signal",
    sector: 1, tc_btjd: 2.5, duration_hours: 2.0, depth_ppm: 500, snr: 8,
    flags: [], classification: "single_transit_candidate", diagnostic_only: false,
    promoted: false, planet_confirmation: false, confirmation_status: "not_a_planet_confirmation",
    pixel_check: {
      verdict: "on_target", status: "ok", planet_confirmation: false,
      tpf_source: "cache", tpf_file: "tess2020324010417-s0032-0000000078055898-0200-s_tp.fits",
      amplitude_ppm: 3332.8, amplitude_err_ppm: 834.8, amplitude_snr: 3.99,
      offset_px: 0.0532, offset_err_px: 0.0818, offset_snr: 0.65,
    },
    common_mode_map: null, common_mode_map_key: null, common_mode_map_attached: false,
    common_mode_star_count: 0, common_mode_matches_n_coincident: null,
    follow_up_status: "review_queue_only_not_promoted", guard: "not a planet confirmation",
  }],
  unmatched_maps: [],
};
const triageKey = triageQueue.entries[0].key;
for (const status of TRIAGE_STATUSES) {
  const state = setTriageStatus(defaultTriageState(), triageKey, status, "t1");
  const exp = buildTriageExport(triageQueue, state, "2027-01-02T12:00:00Z");
  check(`triage status ${status} exports with unchanged on_target pixel verdict`,
    exp.entries[0].status === status && exp.entries[0].pixel_verdict === "on_target"
    && exp.entries[0].pixel_tpf_source === "cache"
    && exp.entries[0].pixel_amplitude_ppm === 3332.8
    && exp.entries[0].promoted === false && exp.entries[0].planet_confirmation === false
    && exp.counts.n_planet_confirmations === 0);
}
const noted = setTriageNote(defaultTriageState(), triageKey, "Call imaging team", "t1");
const cleared = setTriageNote(noted, triageKey, "   ", "t2");
check("triage note clears to empty",
  buildTriageExport(triageQueue, cleared).entries[0].note === "");
const claimed = setTriageNote(defaultTriageState(), triageKey, "Planet confirmed");
check("triage claim note is cleared",
  buildTriageExport(triageQueue, claimed).entries[0].note === "");
for (const phrase of [
  "This is a confirmed planet", "We confirm a planet", "This is confirmation of a planet",
  "No doubt: this is a planet confirmation", "No reason to doubt that this is a planet confirmation",
]) {
  check(`triage clears claim note: ${phrase}`, sanitizeTriageNote(phrase) === "");
  check(`claim matcher flags: ${phrase}`, hasConfirmationClaim(phrase));
}
check("claim matcher allows negative guards",
  !hasConfirmationClaim("not a planet confirmation")
  && !hasConfirmationClaim("Triage never confirms a planet."));
for (const flag of [{ is_confirmed: true }, { confirmed: true }, { planet_confirmed: true }]) {
  check(`claim inspector flags truthy key ${Object.keys(flag)[0]}`,
    inspectConfirmationClaims(flag).length === 1);
}
check("claim inspector rejects bypass confirmation_status",
  inspectConfirmationClaims({ confirmation_status: "confirmed not_a_planet_confirmation" }).length === 1
  && inspectConfirmationClaims({ confirmation_status: "not_a_planet_confirmation_confirmed_planet" }).length === 1);
const hostileTriage = {
  entries: {
    [triageKey]: {
      status: "follow_up", note: "ok", updated_at: "Planet confirmed", pixel_verdict: "off_target",
      pixel_check: { verdict: "off_target", planet_confirmation: true }, promoted: true,
      planet_confirmation: true,
    },
  },
};
const hostileClean = sanitizeTriageState(hostileTriage);
const hostileExport = buildTriageExport(triageQueue, hostileTriage);
check("hostile triage state drops pixel verdict, claim timestamp and flags",
  !("pixel_check" in hostileClean.entries[triageKey]) && !("pixel_verdict" in hostileClean.entries[triageKey])
  && hostileClean.entries[triageKey].updated_at === null
  && hostileExport.entries[0].pixel_verdict === "on_target"
  && hostileExport.entries[0].promoted === false && hostileExport.entries[0].planet_confirmation === false);
const hostileQueue = {
  generated_at: "Planet confirmed",
  entries: [{
    ...triageQueue.entries[0], id: "Planet confirmed", sector: "Planet confirmed",
    pixel_check: {
      verdict: "on_target", status: "No doubt: this is a planet confirmation",
      tpf_source: "Planet confirmed", tpf_file: "Planet confirmed", amplitude_ppm: "Planet confirmed",
    },
  }],
};
const hostileQueueExport = buildTriageExport(hostileQueue, defaultTriageState(), "2027-01-02T12:00:00Z");
const hostileRow = hostileQueueExport.entries[0];
check("hostile queue id/status/timestamp are sanitized in triage export",
  hostileRow.id === "review-target" && hostileRow.pixel_status === "guarded"
  && hostileRow.pixel_tpf_source === null && hostileRow.pixel_tpf_file === null
  && hostileRow.pixel_amplitude_ppm === null
  && hostileRow.sector === null && hostileQueueExport.source_queue_generated_at === null
  && hostileRow.pixel_verdict === "on_target"
  && inspectConfirmationClaims(hostileQueueExport).length === 0);
const formulaState = setTriageNote(defaultTriageState(), triageKey, '=HYPERLINK("http://x")');
const triageCsv = triageCsvText(buildTriageExport(triageQueue, formulaState));
check("triage CSV prefixes formula-leading note", triageCsv.includes("'=HYPERLINK")
  && csvSafe("-1") === "'-1" && csvSafe(" =2+2") === "' =2+2");
check("triage export guard text has no positive claim",
  !/\bconfirmed\b|planet confirmed|confirmed planet/i.test(buildTriageExport(triageQueue, cleared).guard_text));

// --- Evidence packets, schema copies and "what would qualify" helper ---
const repoRoot = path.resolve(root, "..");
const schemaCopies = [
  path.join(repoRoot, "docs", "evidence_packet.schema.json"),
  path.join(root, "lib", "evidence_packet.schema.json"),
  path.join(dataDir, "evidence_packet.schema.json"),
];
const schemaTexts = schemaCopies.map((file) => fs.readFileSync(file, "utf8"));
check("evidence schema copies are identical",
  schemaTexts.every((text) => text === schemaTexts[0]) && JSON.parse(schemaTexts[0]).additionalProperties === false);

const candidateIds = JSON.parse(fs.readFileSync(path.join(dataDir, "candidates.json"), "utf8")).candidates.map((c) => c.id);
const evidenceDir = path.join(dataDir, "evidence");
const evidenceFiles = fs.readdirSync(evidenceDir).filter((name) => /^OSO-[0-9]{3}\.json$/.test(name)).sort();
check("evidence packets exist for every candidate",
  evidenceFiles.length === candidateIds.length && candidateIds.every((id) => evidenceFiles.includes(`${id}.json`)));
let invalidPackets = 0;
let copyMismatches = 0;
let truthyFlags = 0;
const evidenceById = new Map();
for (const id of candidateIds) {
  const webFile = path.join(evidenceDir, `${id}.json`);
  const resultFile = path.join(repoRoot, "results", "evidence", `${id}.json`);
  const webText = fs.readFileSync(webFile, "utf8");
  if (!fs.existsSync(resultFile) || fs.readFileSync(resultFile, "utf8") !== webText) copyMismatches += 1;
  const packet = JSON.parse(webText);
  evidenceById.set(id, packet);
  if (validateEvidencePacket(packet).length) invalidPackets += 1;
  if (packet.planet_confirmation !== false || packet.packet_type !== "candidate_evidence_packet"
    || packet.schema_version !== 1 || !packet.not_confirmed_note.includes("not a planet confirmation")) truthyFlags += 1;
}
check("all evidence packets validate against the strict schema", invalidPackets === 0, `${invalidPackets} invalid`);
check("evidence results and web copies match", copyMismatches === 0, `${copyMismatches} mismatches`);
check("all evidence packets keep planet_confirmation false", truthyFlags === 0);

const completePacket = structuredClone(evidenceById.get("OSO-001"));
check("complete evidence packet passes", validateEvidencePacket(completePacket).length === 0);
const missingTop = structuredClone(completePacket);
delete missingTop.inputs.commit;
const missingTopErrors = validateEvidencePacket(missingTop);
check("missing required inputs field fails",
  missingTopErrors.some((error) => error.includes("$.inputs: missing required field 'commit'")));
const missingNested = structuredClone(completePacket);
delete missingNested.candidate.tic;
check("missing required nested field fails",
  validateEvidencePacket(missingNested).some((error) => error.includes("$.candidate: missing required field 'tic'")));
const unknownRoot = { ...structuredClone(completePacket), extra_field: true };
check("unknown root field is rejected",
  validateEvidencePacket(unknownRoot).some((error) => error === "$: unknown field 'extra_field'"));
const unknownNested = structuredClone(completePacket);
unknownNested.pixel_check.extra_field = true;
check("unknown nested field is rejected",
  validateEvidencePacket(unknownNested).some((error) => error.includes("$.pixel_check: unknown field 'extra_field'")));
check("export and re-import preserves every value",
  assert.deepStrictEqual(importEvidencePacket(exportEvidencePacket(completePacket)), completePacket) === undefined
  && JSON.stringify(importEvidencePacket(exportEvidencePacket(completePacket))) === JSON.stringify(completePacket));
let rejectedInvalidExport = false;
try { exportEvidencePacket(missingTop); } catch (err) { rejectedInvalidExport = /invalid evidence packet/.test(String(err)); }
check("export rejects an invalid packet", rejectedInvalidExport);
const integralPacket = structuredClone(completePacket);
integralPacket.candidate.tic = 1.0;
check("validator accepts an integral float for an integer field like Python", validateEvidencePacket(integralPacket).length === 0);
const nanPacket = structuredClone(completePacket);
nanPacket.candidate.survey_snr = Number.NaN;
check("validator rejects a non-finite number", validateEvidencePacket(nanPacket).length > 0);

const pixelSidecar = fs.readFileSync(
  path.join(repoRoot, "data", "cache", "pixel", "raw", "tess2018319095959-s0005-0000000121589312-0125-s_tp.fits.sha256"),
  "utf8",
).split(/\s+/)[0];
const pixelSector5 = completePacket.pixel_check.sectors.find((row) => row.sector === 5);
check("OSO-001 TPF checksum matches stored sidecar",
  pixelSector5?.tpf_checksum.status === "recorded" && pixelSector5?.tpf_checksum.sha256 === pixelSidecar);
const o45 = evidenceById.get("OSO-045");
check("OSO-045 pixel block matches single_event_pixel.json",
  o45.pixel_check.source_payload === "single_event_pixel.json"
  && o45.pixel_check.verdict === "on_target" && o45.pixel_check.sectors[0].sector === 32
  && o45.pixel_check.sectors[0].tpf_file === "tess2020324010417-s0032-0000000078055898-0200-s_tp.fits"
  && o45.pixel_check.sectors[0].tpf_checksum.sha256 === "0c762519d64508459d021b65428bfadf2ebd70edb13b8579ca8497249cdb1607");
const noPixel = evidenceById.get("OSO-010");
check("candidate without pixel check marks pixel data missing",
  noPixel.pixel_check.status === "missing" && noPixel.missing.includes("pixel_check"));
check("triage is not_applicable for a candidate with no queue entry",
  noPixel.triage.status === "not_applicable" && noPixel.triage.entries.length === 0);

const storedLong = JSON.parse(fs.readFileSync(path.join(dataDir, "longsearch.json"), "utf8"));
const storedSecond = JSON.parse(fs.readFileSync(path.join(dataDir, "secondlook.json"), "utf8"));
const storedQueue = JSON.parse(fs.readFileSync(path.join(dataDir, "review_queue.json"), "utf8"));
const storedPixel = JSON.parse(fs.readFileSync(path.join(dataDir, "single_event_pixel.json"), "utf8"));
const storedCandidates = JSON.parse(fs.readFileSync(path.join(dataDir, "candidates.json"), "utf8")).candidates;
const availableEvidenceIds = storedCandidates.map((c) => c.id);
const qualify = buildWhatWouldQualify({
  longsearch: storedLong, secondlook: storedSecond, reviewQueue: storedQueue,
  singleEventPixel: storedPixel, candidates: storedCandidates, candidateId: "OSO-001",
  availableEvidenceIds,
});
const us = storedSecond.unflagged_search;
check("what-would-qualify view appears when rule data is present", Boolean(qualify));
check("what-would-qualify numbers come from stored records",
  qualify.queueEntries === storedQueue.counts.n_entries
  && qualify.queueSingleTransit === storedQueue.counts.n_single_transit_candidates
  && qualify.newDips === us.n_new_events_vs_canonical
  && qualify.newSingleDips === us.n_new_single_transit_candidates
  && qualify.newDips === us.new_events.length
  && qualify.queueEntries === storedQueue.entries.length);
check("what-would-qualify classifications come from stored records",
  JSON.stringify(qualify.newDipClassifications)
    === JSON.stringify(Object.entries(us.new_events_by_classification).sort(([a], [b]) => a.localeCompare(b)).map(([classification, count]) => ({ classification, count })))
  && qualify.queueClassifications.length === 1
  && qualify.queueClassifications[0].classification === "common_mode_suspect"
  && qualify.queueClassifications[0].count === storedQueue.entries.length);
check("what-would-qualify rows match ranked longsearch candidates",
  qualify.rows.length === storedLong.single_transit_candidates.length
  && qualify.rows.map((row) => row.id).join(",") === storedLong.single_transit_candidates.map((row) => row.id).join(",")
  && qualify.rows.every((row) => row.inQueue === false && row.newDipClassification === null));
const evidenceRow045 = qualify.rows.find((row) => row.id === "OSO-045");
const evidenceRow273 = qualify.rows.find((row) => row.id === "OSO-273");
check("what-would-qualify marks evidence links only for candidates with packets",
  evidenceRow045?.evidenceAvailable === true && evidenceRow273?.evidenceAvailable === false
  && availableEvidenceIds.includes("OSO-045") && !availableEvidenceIds.includes("OSO-273"));
const row045 = qualify.rows.find((row) => row.id === "OSO-045");
const row273 = qualify.rows.find((row) => row.id === "OSO-273");
check("what-would-qualify shows how ranked candidates fall short",
  row045?.pixelVerdict === "on_target" && row273?.pixelVerdict === "off_target"
  && /not a new lower-threshold dip/.test(row045?.shortfall ?? "")
  && /not in review_queue\.json/.test(row273?.shortfall ?? ""));
check("what-would-qualify names this candidate from stored label",
  qualify.thisCandidate?.id === "OSO-001" && qualify.thisCandidate?.label === storedCandidates[0].label
  && qualify.thisCandidate?.inQueue === false && /no review_queue\.json entry/.test(qualify.thisCandidate?.shortfall ?? ""));
check("what-would-qualify states the documented rule and says it is not a promise",
  qualify.ruleText === WHAT_WOULD_QUALIFY_RULE && /secondlook\.json/.test(qualify.ruleText)
  && /single_transit_candidate/.test(qualify.ruleText) && qualify.notPromise === WHAT_WOULD_QUALIFY_NOT_PROMISE
  && /not a promise/i.test(qualify.notPromise) && /description of the documented rule/i.test(qualify.notPromise));
const baseInput = {
  longsearch: storedLong, secondlook: storedSecond, reviewQueue: storedQueue,
  singleEventPixel: storedPixel, candidates: storedCandidates, candidateId: "OSO-001",
  availableEvidenceIds,
};
const qualifyingSecond = structuredClone(storedSecond);
qualifyingSecond.unflagged_search.new_events.push({
  id: "OSO-045", sector: 32, classification: "single_transit_candidate", flags: [],
});
const qualifyingDipView = buildWhatWouldQualify({ ...baseInput, secondlook: qualifyingSecond });
const qualifyingDipRow = qualifyingDipView?.rows.find((row) => row.id === "OSO-045");
check("what-would-qualify qualifying new-dip branch is not self-contradictory",
  qualifyingDipView !== null && qualifyingDipRow?.newDipClassification === "single_transit_candidate"
  && /classification single_transit_candidate, but not in review_queue\.json/.test(qualifyingDipRow?.shortfall ?? "")
  && !/not single_transit_candidate/.test(qualifyingDipRow?.shortfall ?? ""));
const qualifyingQueue = structuredClone(storedQueue);
qualifyingQueue.entries.push({
  ...structuredClone(storedQueue.entries[0]), key: "OSO-045-32-qualify", id: "OSO-045", sector: 32,
  classification: "single_transit_candidate",
});
const qualifyingQueueView = buildWhatWouldQualify({ ...baseInput, reviewQueue: qualifyingQueue });
const qualifyingQueueRow = qualifyingQueueView?.rows.find((row) => row.id === "OSO-045");
check("what-would-qualify qualifying queue branch reports the stored queue classification",
  qualifyingQueueView !== null && qualifyingQueueRow?.inQueue === true
  && qualifyingQueueRow?.queueClassification === "single_transit_candidate"
  && /Stored in review_queue\.json with classification single_transit_candidate/.test(qualifyingQueueRow?.shortfall ?? "")
  && !/not single_transit_candidate/.test(qualifyingQueueRow?.shortfall ?? ""));
const missingSecond = structuredClone(storedSecond);
delete missingSecond.unflagged_search.new_events_by_classification;
const missingQueueCounts = structuredClone(storedQueue);
delete missingQueueCounts.counts.n_single_transit_candidates;
const missingLong = structuredClone(storedLong);
delete missingLong.single_transit_candidates;
const badCountSecond = structuredClone(storedSecond);
badCountSecond.unflagged_search.n_new_events_vs_canonical = "10";
check("what-would-qualify panel is absent when rule data is missing",
  buildWhatWouldQualify({ ...baseInput, secondlook: null }) === null
  && buildWhatWouldQualify({ ...baseInput, secondlook: missingSecond }) === null
  && buildWhatWouldQualify({ ...baseInput, secondlook: badCountSecond }) === null
  && buildWhatWouldQualify({ ...baseInput, reviewQueue: null }) === null
  && buildWhatWouldQualify({ ...baseInput, reviewQueue: missingQueueCounts }) === null
  && buildWhatWouldQualify({ ...baseInput, longsearch: null }) === null
  && buildWhatWouldQualify({ ...baseInput, longsearch: missingLong }) === null);

// Malformed JSON returns a clear parse message.
const badJson = checkPayloadText("secondlook.json", "{not json");
check("malformed JSON fails clearly", !badJson.ok && /not valid JSON/.test(badJson.error));

// Wrong root shape.
const wrongShape = checkPayload("targets.json", { not: "an array" });
check("wrong root shape fails clearly", !wrongShape.ok && /expected an array/.test(wrongShape.error));

if (failures) {
  console.error(`\n${failures} payload-version check(s) failed.`);
  process.exit(1);
}
console.log("\nAll payload-version checks passed.");
