// Node test for payload schema/version checks. Run with `npm run test:payloads`.
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { PAYLOAD_RULES, checkPayload, checkPayloadText } from "../lib/payloadVersion.ts";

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
check("old secondlook v1 fails with clear message", !oldRes.ok && /schema v1/.test(oldRes.error) && /v2/.test(oldRes.error), oldRes.ok ? "unexpected pass" : oldRes.error);
check("old secondlook error names missing fields", !oldRes.ok && oldRes.missing.includes("extended_validation") && oldRes.missing.includes("common_mode_maps"));

// Explicit old schema_version too.
const oldExplicit = checkPayload("secondlook.json", { ...oldSecondlook, schema_version: 1 });
check("explicit schema_version 1 secondlook fails", !oldExplicit.ok && /schema v1/.test(oldExplicit.error));

// Newer payload must fail clearly, not be read with missing semantics.
const futureViewer = checkPayload("single_event_viewer.json", { ...legacyViewer, schema_version: 99 });
check("newer viewer schema fails clearly", !futureViewer.ok && /newer than this dashboard supports/.test(futureViewer.error));

// Missing required keys in v2 secondlook must fail clearly.
const completeSecondlook = {
  schema_version: 2,
  thresholds_validation: {},
  extended_validation: {},
  unflagged_search: {},
  repeat_checks: [],
  common_mode_maps: [],
  counts: {},
};
check("complete v2 secondlook passes", checkPayload("secondlook.json", completeSecondlook).ok);
const missingCounts = { ...completeSecondlook };
delete missingCounts.counts;
const missingRes = checkPayload("secondlook.json", missingCounts);
check("v2 secondlook missing counts fails clearly", !missingRes.ok && /missing required fields: counts/.test(missingRes.error));

// Wrong-type keys must fail clearly.
const badArrays = { ...completeSecondlook, common_mode_maps: {}, repeat_checks: "none" };
const badArraysRes = checkPayload("secondlook.json", badArrays);
check("v2 secondlook wrong key types fail clearly", !badArraysRes.ok && badArraysRes.missing.includes("repeat_checks[]") && badArraysRes.missing.includes("common_mode_maps[]"));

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
