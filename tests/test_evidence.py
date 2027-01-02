"""Tests for per-candidate evidence packets, strict schema, validator and CLI."""

from __future__ import annotations

import copy
import json
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

from oso import config, evidence


def _load(path: pathlib.Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _canonical_packet(candidate_id: str) -> dict:
    return _load(config.RESULTS_DIR / "evidence" / f"{candidate_id}.json")


class TestEvidenceSchemaAndValidator(unittest.TestCase):
    def test_schema_copies_are_identical(self):
        docs = (config.ROOT / "docs" / "evidence_packet.schema.json").read_text(encoding="utf-8")
        web = (config.ROOT / "web" / "lib" / "evidence_packet.schema.json").read_text(encoding="utf-8")
        public = (config.WEB_DATA_DIR / "evidence_packet.schema.json").read_text(encoding="utf-8")
        self.assertEqual(docs, web)
        self.assertEqual(docs, public)
        schema = json.loads(docs)
        self.assertIs(schema["additionalProperties"], False)
        self.assertEqual(schema["properties"]["planet_confirmation"], {"const": False})
        for block in ("candidate", "inputs", "light_curve_summary", "pixel_check", "validation",
                      "triage", "archive_comparison"):
            node = schema["$defs"][block]
            self.assertIs(node["additionalProperties"], False, block)

    def test_complete_packet_passes_and_roundtrip_preserves_every_value(self):
        packet = _canonical_packet("OSO-001")
        self.assertEqual(evidence.validate_packet(packet), [])
        check = evidence.check_packet(packet)
        self.assertTrue(check["ok"])
        text = evidence.export_packet(packet)
        reimported = evidence.import_packet(text)
        self.assertEqual(reimported, packet)
        self.assertEqual(json.dumps(reimported, sort_keys=True), json.dumps(packet, sort_keys=True))
        reimported["candidate"]["id"] = "OSO-999"
        self.assertEqual(packet["candidate"]["id"], "OSO-001")
        # A second export of the re-imported packet is identical text.
        self.assertEqual(evidence.export_packet(packet), text)

    def test_missing_required_field_fails(self):
        packet = _canonical_packet("OSO-001")
        for block in ("candidate", "inputs", "light_curve_summary", "pixel_check", "validation",
                      "triage", "archive_comparison", "missing"):
            broken = copy.deepcopy(packet)
            broken.pop(block)
            errors = evidence.validate_packet(broken)
            self.assertTrue(any(f"missing required field '{block}'" in error for error in errors), errors)
        nested = copy.deepcopy(packet)
        nested["candidate"].pop("tic")
        errors = evidence.validate_packet(nested)
        self.assertTrue(any(error.startswith("$.candidate") and "missing required field 'tic'" in error
                            for error in errors), errors)
        with self.assertRaisesRegex(ValueError, "invalid evidence packet"):
            evidence.export_packet(nested)
        with self.assertRaisesRegex(ValueError, "invalid evidence packet"):
            evidence.import_packet(json.dumps(nested))

    def test_unknown_field_is_rejected(self):
        packet = _canonical_packet("OSO-001")
        root_extra = copy.deepcopy(packet)
        root_extra["extra_field"] = True
        errors = evidence.validate_packet(root_extra)
        self.assertIn("$: unknown field 'extra_field'", errors)
        for block in ("candidate", "inputs", "light_curve_summary", "pixel_check", "validation",
                      "triage", "archive_comparison"):
            nested = copy.deepcopy(packet)
            nested[block]["extra_field"] = True
            errors = evidence.validate_packet(nested)
            self.assertIn(f"$.{block}: unknown field 'extra_field'", errors, block)
        nested_candidate = copy.deepcopy(packet)
        nested_candidate["candidate"]["flags"][0]["extra_field"] = 1
        self.assertTrue(any("unknown field 'extra_field'" in error
                            for error in evidence.validate_packet(nested_candidate)))
        with self.assertRaisesRegex(ValueError, "unknown field 'extra_field'"):
            evidence.import_packet(json.dumps(root_extra))
        with self.assertRaisesRegex(ValueError, "unknown field 'extra_field'"):
            evidence.export_packet(nested)

    def test_type_and_constant_mistakes_fail(self):
        packet = _canonical_packet("OSO-001")
        truthy = copy.deepcopy(packet)
        truthy["planet_confirmation"] = True
        self.assertTrue(any("expected constant False" in error for error in evidence.validate_packet(truthy)))
        wrong_type = copy.deepcopy(packet)
        wrong_type["candidate"]["tic"] = "123"
        self.assertTrue(any("expected integer" in error for error in evidence.validate_packet(wrong_type)))
        wrong_version = copy.deepcopy(packet)
        wrong_version["schema_version"] = 2
        self.assertTrue(any("expected constant 1" in error for error in evidence.validate_packet(wrong_version)))
        bad_commit = copy.deepcopy(packet)
        bad_commit["inputs"]["commit"] = ""
        self.assertTrue(any("string is shorter than" in error
                            for error in evidence.validate_packet(bad_commit)))
        integral = copy.deepcopy(packet)
        integral["candidate"]["tic"] = 1.0
        self.assertEqual(evidence.validate_packet(integral), [])
        not_finite = copy.deepcopy(packet)
        not_finite["candidate"]["survey_snr"] = float("nan")
        self.assertTrue(any("expected number" in error
                            for error in evidence.validate_packet(not_finite)))

    def test_import_rejects_malformed_json(self):
        with self.assertRaisesRegex(ValueError, "not valid JSON"):
            evidence.import_packet("{not json")


class TestEvidencePackets(unittest.TestCase):
    def test_all_canonical_packets_valid_and_copies_match(self):
        self.assertEqual(evidence.verify_packets(), [])
        candidates = _load(config.RESULTS_DIR / "candidates.json")["candidates"]
        expected_ids = [row["id"] for row in candidates]
        results_files = sorted((config.RESULTS_DIR / "evidence").glob("*.json"))
        web_files = sorted((config.WEB_DATA_DIR / "evidence").glob("*.json"))
        self.assertEqual([path.stem for path in results_files], expected_ids)
        self.assertEqual([path.stem for path in web_files], expected_ids)
        for candidate_id in expected_ids:
            rp = config.RESULTS_DIR / "evidence" / f"{candidate_id}.json"
            wp = config.WEB_DATA_DIR / "evidence" / f"{candidate_id}.json"
            self.assertEqual(rp.read_bytes(), wp.read_bytes(), candidate_id)
            packet = _load(rp)
            self.assertEqual(evidence.validate_packet(packet), [], candidate_id)
            self.assertIs(packet["planet_confirmation"], False)
            self.assertEqual(packet["packet_type"], "candidate_evidence_packet")
            self.assertEqual(packet["schema_version"], 1)
            self.assertIn("not a planet confirmation", packet["not_confirmed_note"])
            self.assertNotIn("confirmation_status", packet)
            self.assertEqual(packet["candidate"]["id"], candidate_id)

    def test_stored_values_are_reported_without_recomputation(self):
        candidates = {row["id"]: row for row in _load(config.RESULTS_DIR / "candidates.json")["candidates"]}
        pixel_payload = _load(config.RESULTS_DIR / "pixel_check.json")
        single_payload = _load(config.RESULTS_DIR / "single_event_pixel.json")
        pixel = {row["id"]: row for row in pixel_payload["candidates"]}
        single = {row["id"]: row for row in single_payload["candidates"]}
        packet = _canonical_packet("OSO-001")
        stored = candidates["OSO-001"]
        self.assertEqual(packet["candidate"]["label"], stored["label"])
        self.assertEqual(packet["candidate"]["confidence"], stored["confidence"])
        self.assertEqual(packet["candidate"]["status"], stored["status"])
        self.assertEqual(packet["candidate"]["reason"], stored["reason"])
        self.assertEqual(packet["validation"]["status"], stored["status"])
        self.assertEqual(packet["validation"]["label"], stored["label"])
        self.assertEqual(packet["validation"]["reason"], stored["reason"])
        self.assertEqual(packet["validation"]["reasons"][0], stored["reason"])
        self.assertEqual(packet["light_curve_summary"]["signal"]["snr"], stored["signal"]["snr"])
        self.assertEqual(packet["light_curve_summary"]["signal"]["depth_ppm"], stored["signal"]["depth_ppm"])
        self.assertEqual(packet["light_curve_summary"]["shape"]["t14_days"], stored["shape"]["t14"])
        expected_pixel = pixel["OSO-001"]
        self.assertEqual(packet["pixel_check"]["status"], "recorded")
        self.assertEqual(packet["pixel_check"]["source_payload"], "pixel_check.json")
        self.assertEqual(packet["pixel_check"]["verdict"], expected_pixel["verdict"])
        self.assertEqual(packet["pixel_check"]["thresholds"], pixel_payload["thresholds"])
        for key, value in expected_pixel["thresholds"].items():
            self.assertEqual(packet["pixel_check"]["thresholds"][key], value)
        self.assertEqual(packet["pixel_check"]["amplitude_ppm"], expected_pixel["amplitude_ppm"])
        self.assertEqual(packet["pixel_check"]["offset_px"], expected_pixel["offset_px"])
        self.assertEqual(
            [(row["sector"], row["tpf_file"], row["tpf_source"]) for row in packet["pixel_check"]["sectors"]],
            [(row["sector"], row["tpf_file"], row["tpf_source"]) for row in expected_pixel["sectors"]],
        )
        for sector in packet["pixel_check"]["sectors"]:
            sidecar = config.CACHE_DIR / "pixel" / "raw" / f"{sector['tpf_file']}.sha256"
            digest = sidecar.read_text(encoding="utf-8").split()[0]
            self.assertEqual(sector["tpf_checksum"]["status"], "recorded")
            self.assertEqual(sector["tpf_checksum"]["sha256"], digest)
            self.assertEqual(sector["tpf_checksum"]["sidecar_file"], sidecar.name)

        single_packet = _canonical_packet("OSO-045")
        expected_single = single["OSO-045"]
        self.assertEqual(single_packet["pixel_check"]["thresholds"], single_payload["thresholds"])
        self.assertEqual(single_packet["pixel_check"]["status"], "recorded")
        self.assertEqual(single_packet["pixel_check"]["source_payload"], "single_event_pixel.json")
        self.assertEqual(single_packet["pixel_check"]["verdict"], "on_target")
        self.assertEqual(single_packet["pixel_check"]["check_status"], expected_single["status"])
        self.assertEqual(single_packet["pixel_check"]["amplitude_ppm"], expected_single["amplitude_ppm"])
        self.assertEqual(single_packet["pixel_check"]["offset_px"], expected_single["offset_px"])
        sector = single_packet["pixel_check"]["sectors"][0]
        self.assertEqual(sector["sector"], 32)
        self.assertEqual(sector["tpf_file"], expected_single["sectors"][0]["tpf_file"])
        self.assertEqual(sector["tpf_source"], "cache")
        self.assertEqual(
            sector["tpf_checksum"]["sha256"],
            "0c762519d64508459d021b65428bfadf2ebd70edb13b8579ca8497249cdb1607",
        )
        self.assertEqual(single_packet["validation"]["label"], candidates["OSO-045"]["label"])

    def test_missing_sections_are_marked_missing_not_invented(self):
        packet = _canonical_packet("OSO-010")
        self.assertEqual(packet["pixel_check"]["status"], "missing")
        self.assertIsNone(packet["pixel_check"]["verdict"])
        self.assertEqual(packet["pixel_check"]["sectors"], [])
        self.assertEqual(packet["pixel_check"]["flags"], [])
        self.assertIn("pixel_check", packet["missing"])
        self.assertEqual(packet["triage"]["status"], "not_applicable")
        self.assertIn(packet["triage"]["status"], {"recorded", "missing", "not_applicable"})
        self.assertNotIn("confirmation_status", packet)
        # Inputs record real light-curve file names and every unresolved sector.
        candidates = {row["id"]: row for row in _load(config.RESULTS_DIR / "candidates.json")["candidates"]}
        used = set(candidates["OSO-010"]["sectors_used"])
        unresolved = packet["inputs"]["file_names"]["unresolved_light_curve_sectors"]
        self.assertEqual(sorted(set(unresolved) | {row["sector"] for row in packet["inputs"]["file_names"]["light_curves"]}), sorted(used))
        self.assertEqual(packet["inputs"]["sector"]["used"], sorted(used))
        for sector in unresolved:
            self.assertIn(f"inputs.file_names.light_curves.sector_{sector}", packet["missing"])

    def test_inputs_record_survey_files_cadence_and_commit(self):
        packet = _canonical_packet("OSO-001")
        self.assertEqual(packet["inputs"]["cadence"]["light_curve_seconds"], 120)
        self.assertEqual(packet["inputs"]["cadence"]["pixel_seconds"], 120)
        self.assertRegex(packet["inputs"]["commit"], r"^[0-9a-f]{40}$")
        self.assertEqual(packet["inputs"]["sector"]["primary"], 109)
        self.assertEqual(packet["inputs"]["sector"]["companion"], 108)
        rows = {}
        with (config.RESULTS_DIR / "survey_targets.csv").open(encoding="utf-8", newline="") as handle:
            import csv
            for row in csv.DictReader(handle):
                rows[int(row["tic"])] = row
        stored_row = rows[packet["candidate"]["tic"]]
        files = {row["sector"]: row["filename"] for row in packet["inputs"]["file_names"]["light_curves"]}
        self.assertEqual(files[109], stored_row["filename_s109"])
        self.assertEqual(files[108], stored_row["filename_s108"])
        self.assertEqual(packet["inputs"]["target"]["tic"], packet["candidate"]["tic"])
        self.assertIsNotNone(packet["inputs"]["target"]["ra_deg"])
        self.assertIsNotNone(packet["inputs"]["target"]["dec_deg"])

    def test_triage_recorded_missing_and_not_applicable(self):
        candidate_id = "OSO-001"
        queue_for_candidate = {
            "entries": [{"key": "OSO-001-109-1500.0", "id": candidate_id, "sector": 109}],
        }
        missing = evidence.build_triage(
            candidate_id, queue_for_candidate, {}, triage_state_exists=False,
        )
        self.assertEqual(missing["status"], "missing")
        self.assertIsNone(missing["entries"][0]["status"])
        self.assertEqual(missing["missing"], ["triage.OSO-001-109-1500.0"])

        state = {
            "entries": {
                "OSO-001-109-1500.0": {
                    "status": "follow_up",
                    "note": "Check nearby star and longer baseline.",
                    "updated_at": "2027-01-02T00:00:00Z",
                    "pixel_verdict": "invented",
                    "planet_confirmation": True,
                },
            },
        }
        recorded = evidence.build_triage(
            candidate_id, queue_for_candidate, state, triage_state_exists=True,
        )
        self.assertEqual(recorded["status"], "recorded")
        self.assertEqual(recorded["entries"], [{
            "key": "OSO-001-109-1500.0",
            "status": "follow_up",
            "note": "Check nearby star and longer baseline.",
            "updated_at": "2027-01-02T00:00:00Z",
        }])
        self.assertEqual(recorded["missing"], [])

        claim_note = {
            "entries": {
                "OSO-001-109-1500.0": {
                    "status": "follow_up",
                    "note": "This is a confirmed planet.",
                    "updated_at": "Planet confirmed",
                },
            },
        }
        sanitized = evidence.build_triage(
            candidate_id, queue_for_candidate, claim_note, triage_state_exists=True,
        )
        self.assertEqual(sanitized["status"], "recorded")
        self.assertEqual(sanitized["entries"][0]["note"], "")
        self.assertIsNone(sanitized["entries"][0]["updated_at"])
        self.assertEqual(sanitized["entries"][0]["status"], "follow_up")

        real_queue = _load(config.RESULTS_DIR / "review_queue.json")
        not_applicable = evidence.build_triage("OSO-001", real_queue, {}, triage_state_exists=False)
        self.assertEqual(not_applicable["status"], "not_applicable")
        self.assertEqual(not_applicable["entries"], [])

    def test_build_all_packets_writes_temp_copies_and_checks_tamper(self):
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            results = root / "results"
            web = root / "web_data"
            results.mkdir()
            for name in ("candidates.json", "survey_targets.csv", "pixel_check.json", "single_event_pixel.json"):
                shutil.copy2(config.RESULTS_DIR / name, results / name)
            report = evidence.build_all_packets(
                results, web, config.CACHE_DIR / "pixel" / "raw",
                commit="abcdef1234567", generated_at="2027-01-02T00:00:00Z", write=True,
            )
            self.assertEqual(report["count"], 163)
            self.assertEqual(report["commit"], "abcdef1234567")
            self.assertEqual(evidence.verify_packets(results, web), [])
            packet = _load(results / "evidence" / "OSO-001.json")
            self.assertEqual(packet["inputs"]["commit"], "abcdef1234567")
            self.assertEqual(packet["generated_at"], "2027-01-02T00:00:00Z")
            self.assertEqual(packet["pixel_check"]["status"], "recorded")
            self.assertTrue((web / "evidence_packet.schema.json").is_file())
            self.assertEqual((web / "evidence_packet.schema.json").read_bytes(),
                             (config.ROOT / "docs" / "evidence_packet.schema.json").read_bytes())
            # Tampering with a web copy is detected.
            target = web / "evidence" / "OSO-001.json"
            target.write_text(target.read_text(encoding="utf-8") + "\n", encoding="utf-8")
            issues = evidence.verify_packets(results, web)
            self.assertTrue(any("results and web copies differ" in issue for issue in issues), issues)
            # A missing packet is detected.
            target.unlink()
            issues = evidence.verify_packets(results, web)
            self.assertTrue(any("missing from web/public/data/evidence" in issue for issue in issues), issues)

    def test_stdlib_cli_check_works_without_scientific_packages(self):
        system_python = shutil.which("python3", path="/usr/local/bin:/usr/bin:/bin")
        self.assertIsNotNone(system_python)
        result = subprocess.run(
            [system_python, "-m", "oso", "evidence", "--check", "--json"],
            cwd=str(config.ROOT), capture_output=True, text=True, timeout=120,
        )
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        payload = json.loads(result.stdout)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["errors"], [])

    def test_build_evidence_packet_never_changes_stored_thresholds_or_verdict(self):
        candidates = {row["id"]: row for row in _load(config.RESULTS_DIR / "candidates.json")["candidates"]}
        pixel_payload = _load(config.RESULTS_DIR / "pixel_check.json")
        pixel = {row["id"]: row for row in pixel_payload["candidates"]}
        packet = evidence.build_evidence_packet(
            candidates["OSO-001"],
            pixel_candidate=pixel["OSO-001"], pixel_source="pixel_check.json",
            survey_row=None, pixel_dir=config.CACHE_DIR / "pixel" / "raw",
            commit="abc1234", queue=None, triage_state=None, triage_state_exists=False,
            generated_at="2027-01-02T00:00:00Z", pixel_thresholds=pixel_payload["thresholds"],
        )
        self.assertEqual(evidence.validate_packet(packet), [])
        self.assertEqual(packet["pixel_check"]["thresholds"], pixel_payload["thresholds"])
        self.assertEqual(packet["pixel_check"]["verdict"], pixel["OSO-001"]["verdict"])
        self.assertEqual(packet["pixel_check"]["flags"], [
            {**flag, "sector": flag.get("sector")} for flag in pixel["OSO-001"].get("flags", [])
        ])
        self.assertIs(packet["planet_confirmation"], False)
        self.assertNotIn("confirmed", json.dumps(packet.get("pixel_check", {}).get("verdict")))
        self.assertIn("inputs.file_names.light_curves", packet["missing"])


if __name__ == "__main__":
    unittest.main()
