// Node test for payload schema/version checks. Run with `npm run test:payloads`.
import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { HISTORY_HASHED_PAYLOADS, PAYLOAD_RULES, checkPayload, checkPayloadText } from "../lib/payloadVersion.ts";
import { comparePayloadHashes } from "../lib/historyAlert.ts";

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
