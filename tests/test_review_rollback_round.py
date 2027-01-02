"""Tests for the guarded review queue, wider extended variants, rollback and changes."""

from __future__ import annotations

import contextlib
import csv
import hashlib
import io
import json
import pathlib
import tempfile
import unittest
from unittest import mock

from oso import changes, cli, config, extended, payloads, reviewqueue, secondlook


def _event(**overrides):
    row = {
        "id": "OSO-101", "tic": 101, "star_label": "inconsistent_signal",
        "sector": 108, "tc_btjd": 4300.0, "duration_hours": 2.4,
        "t14_days": 0.1, "depth_ppm": 520.0, "depth_err_ppm": 80.0,
        "snr": 7.4, "resid_snr": 1.2, "resid_ok": True, "coverage": 0.9,
        "centroid_hard": False, "common_mode": True, "n_coincident": 1,
        "classification": "single_transit_candidate", "flags": ["new_event"],
        "diagnostic_only": False, "promoted": False, "planet_confirmation": False,
    }
    row.update(overrides)
    return row


def _map_for(event, n_coincident=1, matches=True):
    return {
        "key": f"{event['id']}-{event['sector']}-{event['tc_btjd']:.3f}",
        "id": event["id"], "kind": "new_lower_threshold_dip", "tic": event["tic"],
        "sector": event["sector"], "tc_btjd": event["tc_btjd"],
        "depth_ppm": event["depth_ppm"], "snr": event["snr"],
        "n_coincident": n_coincident, "n_stars_mapped": n_coincident,
        "matches_n_coincident": matches, "window_days": 2.4, "min_stars": 3,
        "max_depth_fraction": 0.25, "pool": "unflagged_secondlook_refined_events",
        "summary": "fake cross-star map", "stars": [
            {"id": event["id"], "tic": event["tic"], "sector": event["sector"],
             "tc_btjd": event["tc_btjd"], "offset_hours": 0.0,
             "depth_ppm": event["depth_ppm"], "snr": event["snr"],
             "event_origin": "unflagged_secondlook_refined_event", "is_target": True},
        ],
    }


class TestReviewQueueGuard(unittest.TestCase):
    def test_candidate_runs_through_whole_guard_path_to_json_and_csv(self):
        candidate = _event()
        other = _event(id="OSO-102", tic=102, tc_btjd=4301.0,
                       classification="common_mode_suspect", n_coincident=0)
        unflagged = {
            "new_events": [
                {k: v for k, v in candidate.items() if k not in ("confirmation_status", "pixel_check")},
                {k: v for k, v in other.items() if k not in ("confirmation_status", "pixel_check")},
            ],
            "new_long_period_candidates": [],
            "new_events_truncated": 0,
        }
        calls = []

        def on_target(rec):
            calls.append(rec)
            return {
                "verdict": "on_target", "status": "ok", "amplitude_ppm": 430.0,
                "amplitude_err_ppm": 120.0, "amplitude_snr": 3.6,
                "offset_px": 0.12, "offset_err_px": 0.08, "offset_snr": 0.7,
                "pixel_scale_arcsec": 21.0, "in_transit_used": 22,
                "in_transit_expected": 23, "error": None,
            }

        attached = secondlook._attach_new_event_pixel_checks(
            unflagged, validated=True, checker=on_target
        )
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["id"], "OSO-101")
        self.assertIs(attached["new_events"][0]["promoted"], False)
        self.assertIs(attached["new_events"][0]["planet_confirmation"], False)
        self.assertEqual(attached["new_events"][0]["pixel_check"]["verdict"], "on_target")

        secondlook_like = {
            "schema_version": 3,
            "generated_at": "2027-01-02T12:00:00Z",
            "unflagged_search": attached,
            "common_mode_maps": [_map_for(attached["new_events"][0])],
        }
        queue = reviewqueue.build_queue(
            secondlook_like, source_sha256=hashlib.sha256(b"fake secondlook").hexdigest()
        )
        self.assertIs(queue["planet_confirmation"], False)
        self.assertIn("not a planet confirmation", queue["guard_text"].lower())
        self.assertEqual(queue["counts"]["n_entries"], 2)
        self.assertEqual(queue["counts"]["n_single_transit_candidates"], 1)
        self.assertEqual(queue["counts"]["n_single_transit_candidates_pixel_checked"], 1)
        self.assertEqual(queue["counts"]["n_entries_with_common_mode_map"], 1)
        self.assertEqual(queue["counts"]["n_maps_not_attached"], 1)
        self.assertEqual(queue["counts"]["n_planet_confirmations"], 0)
        by_id = {e["id"]: e for e in queue["entries"]}
        single = by_id["OSO-101"]
        self.assertEqual(single["key"], "OSO-101-108-4300.000")
        self.assertEqual(single["pixel_check"]["verdict"], "on_target")
        self.assertEqual(single["confirmation_status"], "not_a_planet_confirmation")
        self.assertIs(single["promoted"], False)
        self.assertIs(single["planet_confirmation"], False)
        self.assertIs(single["pixel_check"]["planet_confirmation"], False)
        self.assertEqual(single["guard"], "not a planet confirmation")
        self.assertTrue(single["common_mode_map_attached"])
        self.assertIs(single["common_mode_matches_n_coincident"], True)
        self.assertEqual(single["common_mode_star_count"], 1)
        self.assertEqual(single["common_mode_map"]["key"], single["key"])
        self.assertEqual(single["follow_up_status"], "review_queue_only_not_promoted")
        other_entry = by_id["OSO-102"]
        self.assertEqual(other_entry["pixel_check"]["verdict"], "not_applicable")
        self.assertEqual(other_entry["confirmation_status"], "not_a_planet_confirmation")
        self.assertIs(other_entry["planet_confirmation"], False)
        self.assertFalse(other_entry["common_mode_map_attached"])
        self.assertIsNone(other_entry["common_mode_matches_n_coincident"])

        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            results, web = root / "results", root / "web"
            results.mkdir()
            source_sha = hashlib.sha256(b"fake secondlook").hexdigest()
            written = reviewqueue.write_queue(
                secondlook_like, results_dir=results, web_data_dir=web, source_sha256=source_sha
            )
            self.assertEqual(written, queue)
            payloads.verify_shared_payloads(results, web, [reviewqueue.PAYLOAD_NAME])
            rp, wp = results / "review_queue.json", web / "review_queue.json"
            self.assertEqual(rp.read_bytes(), wp.read_bytes())
            disk = json.loads(rp.read_text())
            self.assertEqual(disk["counts"], queue["counts"])
            self.assertEqual(disk["entries"][0]["pixel_check"]["verdict"], "on_target")
            csv_text = reviewqueue.entries_csv_text(disk)
            rows = list(csv.DictReader(io.StringIO(csv_text)))
            self.assertEqual(len(rows), 2)
            csv_single = next(r for r in rows if r["id"] == "OSO-101")
            self.assertEqual(csv_single["pixel_verdict"], "on_target")
            self.assertEqual(csv_single["promoted"], "False")
            self.assertEqual(csv_single["planet_confirmation"], "False")
            self.assertEqual(csv_single["guard"], "not a planet confirmation")
            self.assertEqual(csv_single["confirmation_status"], "not_a_planet_confirmation")
            self.assertEqual(json.loads(csv_single["pixel_check_json"])["planet_confirmation"], False)
            csv_map = json.loads(csv_single["common_mode_map_json"])
            self.assertEqual(csv_map["key"], single["key"])
            self.assertEqual(csv_map["stars"][0]["id"], "OSO-101")
            self.assertIn("not a planet confirmation", csv_text.lower())

    def test_malformed_confirmation_flags_are_forced_false_everywhere(self):
        hostile = _event(
            id="Planet confirmed", star_label="Confirmed planet candidate",
            promoted=True, planet_confirmation=True, confirmation_status="confirmed_planet",
            classification="single_transit_candidate",
            flags=["confirmed_planet", "planet confirmed"],
            pixel_check={
                "verdict": "planet_confirmed", "status": "confirmed",
                "planet_confirmation": True, "note": "Planet confirmed; confirmed as a planet.",
                "amplitude_ppm": "Planet confirmed",
            },
        )
        hostile_map = _map_for(hostile)
        hostile_map.update({
            "summary": "Planet confirmed cross-star map",
            "pool": "confirmed as a planet",
            "stars": [dict(hostile_map["stars"][0], id="Planet confirmed", event_origin="planet confirmed")],
        })
        queue = reviewqueue.build_queue({
            "schema_version": 3, "generated_at": "2027-01-02T12:00:00Z",
            "unflagged_search": {"new_events": [hostile], "new_events_truncated": 3},
            "common_mode_maps": [hostile_map],
        })
        entry = queue["entries"][0]
        self.assertEqual(entry["id"], "review-target")
        self.assertEqual(entry["key"], "review-target-108-4300.000")
        self.assertEqual(entry["star_label"], "follow_up_target")
        self.assertIsNone(entry["pixel_check"]["amplitude_ppm"])
        self.assertIsNotNone(entry["common_mode_map"])
        self.assertNotIn("confirmed", entry["common_mode_map"]["summary"].lower())
        self.assertNotIn("confirmed", entry["common_mode_map"]["pool"].lower())
        self.assertEqual(entry["common_mode_map"]["stars"][0]["id"], "follow-up-target")
        self.assertNotIn("confirmed", entry["common_mode_map"]["stars"][0]["event_origin"].lower())
        self.assertIs(entry["promoted"], False)
        self.assertIs(entry["planet_confirmation"], False)
        self.assertEqual(entry["pixel_check"]["verdict"], "inconclusive")
        self.assertIs(entry["pixel_check"]["planet_confirmation"], False)
        self.assertNotIn("confirmed", entry["pixel_check"]["note"].lower())
        self.assertIn("not a planet confirmation", entry["pixel_check"]["note"].lower())
        self.assertEqual(entry["confirmation_status"], "not_a_planet_confirmation")
        self.assertEqual(entry["guard"], "not a planet confirmation")
        self.assertNotIn("confirmed", json.dumps(entry["flags"]).lower())
        self.assertEqual(queue["counts"]["n_planet_confirmations"], 0)
        self.assertEqual(queue["counts"]["n_entries_truncated_in_source"], 3)
        csv_text = reviewqueue.entries_csv_text(queue)
        row = next(csv.DictReader(io.StringIO(csv_text)))
        self.assertEqual(row["promoted"], "False")
        self.assertEqual(row["planet_confirmation"], "False")
        self.assertEqual(row["pixel_verdict"], "inconclusive")
        positives = (
            "planet is confirmed", "confirmed as a planet", "planet confirmed",
            "confirmed planet candidate", "confirmed as an exoplanet",
        )
        combined = (json.dumps(queue) + "\n" + csv_text).lower()
        for phrase in positives:
            self.assertNotIn(phrase, combined)

    def test_pixel_check_missing_or_exception_keeps_guard(self):
        unflagged = {
            "new_events": [
                _event(id="OSO-201", tic=201, pixel_check=None),
                _event(id="OSO-202", tic=202, classification="common_mode_suspect", pixel_check=None),
            ],
            "new_long_period_candidates": [],
        }
        out = secondlook._attach_new_event_pixel_checks(
            unflagged, validated=True, checker=mock.Mock(side_effect=RuntimeError("no TPF"))
        )
        first, second = out["new_events"]
        self.assertEqual(first["pixel_check"]["verdict"], "no_data")
        self.assertEqual(first["pixel_check"]["status"], "error")
        self.assertIs(first["pixel_check"]["planet_confirmation"], False)
        self.assertEqual(first["confirmation_status"], "not_a_planet_confirmation")
        self.assertEqual(second["pixel_check"]["verdict"], "not_applicable")
        self.assertEqual(second["pixel_check"]["status"], "not_a_single_transit_candidate")
        queue = reviewqueue.build_queue({
            "unflagged_search": out, "common_mode_maps": [],
        })
        for entry in queue["entries"]:
            self.assertIs(entry["promoted"], False)
            self.assertIs(entry["planet_confirmation"], False)
            self.assertEqual(entry["guard"], "not a planet confirmation")
        self.assertEqual(queue["entries"][0]["pixel_check"]["verdict"], "no_data")
        self.assertEqual(queue["counts"]["n_pixel_not_checked"], 0)
        self.assertEqual(queue["counts"]["n_pixel_not_applicable"], 1)
        # A single-transit candidate with no pixel check at all defaulted to not_checked.
        missing = reviewqueue.build_queue({
            "unflagged_search": {"new_events": [_event(id="OSO-203", tic=203)]},
            "common_mode_maps": [],
        })
        self.assertEqual(missing["entries"][0]["pixel_check"]["verdict"], "not_checked")
        self.assertEqual(missing["counts"]["n_pixel_not_checked"], 1)

    def test_reviewqueue_cli_writes_pair_csv_and_history(self):
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            results, web = root / "results", root / "web"
            results.mkdir()
            web.mkdir()
            source = root / "secondlook.json"
            source.write_text(json.dumps({
                "schema_version": 3, "generated_at": "2027-01-02T12:00:00Z",
                "unflagged_search": {
                    "new_events": [{
                        "id": "OSO-301", "tic": 301, "star_label": "inconsistent_signal",
                        "sector": 108, "tc_btjd": 4300.0, "duration_hours": 2.0,
                        "depth_ppm": 520.0, "snr": 7.4, "flags": [],
                        "classification": "single_transit_candidate", "diagnostic_only": True,
                        "pixel_check": {"verdict": "on_target", "status": "ok"},
                    }],
                    "new_events_truncated": 0,
                },
                "common_mode_maps": [],
            }))
            csv_path = root / "queue.csv"
            out = io.StringIO()
            with mock.patch.object(config, "RESULTS_DIR", results), \
                 mock.patch.object(config, "WEB_DATA_DIR", web), \
                 mock.patch.object(cli.logging, "basicConfig"), \
                 contextlib.redirect_stdout(out):
                self.assertEqual(
                    cli.main(["reviewqueue", "--from", str(source), "--csv", str(csv_path)]), 0
                )
            payloads.verify_shared_payloads(results, web, [reviewqueue.PAYLOAD_NAME])
            queue = json.loads((results / "review_queue.json").read_text())
            self.assertEqual(queue["counts"]["n_entries"], 1)
            self.assertEqual(queue["entries"][0]["pixel_check"]["verdict"], "on_target")
            self.assertIs(queue["entries"][0]["planet_confirmation"], False)
            self.assertEqual(queue["source_secondlook_sha256"],
                             hashlib.sha256(source.read_bytes()).hexdigest())
            rows = list(csv.DictReader(io.StringIO(csv_path.read_text())))
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["pixel_verdict"], "on_target")
            self.assertEqual(rows[0]["planet_confirmation"], "False")
            history = changes.load_history(results)
            self.assertIn("review_queue.json", history["runs"][-1]["payload_hashes"])
            self.assertTrue(changes.history_in_sync(results)[0])


class TestChangesAndRollback(unittest.TestCase):
    def _write(self, results, web, name, obj):
        payloads.write_pair_atomic(
            results / name, web / name, json.dumps(obj, indent=1, sort_keys=True)
        )

    def _setup(self, root):
        results, web = root / "results", root / "web"
        results.mkdir()
        web.mkdir()
        self._write(results, web, "summary.json", {"schema_version": 1, "survey": {}, "v": 1})
        self._write(results, web, "longsearch.json", {
            "schema_version": 1, "candidate_ranking": [{"rank": 1, "id": "OSO-001", "score": 80.0}],
            "counts": {"n_candidates": 1},
        })
        self._write(results, web, "validation.json", {"schema_version": 1, "v": 1})
        return results, web

    def test_changes_hashes_and_history_alert(self):
        with tempfile.TemporaryDirectory() as td:
            results, web = self._setup(pathlib.Path(td))
            first = changes.record_run(results_dir=results, web_data_dir=web)
            self.assertEqual(len(first["runs"]), 1)
            ok, issues = changes.history_in_sync(results)
            self.assertTrue(ok, issues)
            # Change one payload without recording a snapshot.
            self._write(results, web, "summary.json", {"schema_version": 1, "survey": {}, "v": 2})
            ok, issues = changes.history_in_sync(results)
            self.assertFalse(ok)
            alert = changes.history_alert(results)
            self.assertFalse(alert["in_sync"])
            self.assertIn("summary.json", alert["changed_payloads"])
            self.assertTrue(any("summary.json" in issue for issue in alert["issues"]))
            text = changes.format_changes(results)
            self.assertIn("OUT OF STEP", text)
            data = changes.changes_data(results)
            self.assertTrue(data["diff"]["hash_changes"])
            # Record the changed state and compare.
            second = changes.record_run(results_dir=results, web_data_dir=web)
            self.assertEqual(len(second["runs"]), 2)
            ok, issues = changes.history_in_sync(results, web)
            self.assertTrue(ok, issues)
            # A tampered dashboard-only copy is detected when both copies are checked.
            web_file = web / "longsearch.json"
            saved_web = web_file.read_bytes()
            web_file.write_bytes(saved_web + b" ")
            ok, issues = changes.history_in_sync(results, web)
            self.assertFalse(ok)
            self.assertTrue(any(issue.startswith("web/longsearch.json:") for issue in issues), issues)
            alert = changes.history_alert(results, web)
            self.assertFalse(alert["in_sync"])
            self.assertIn("web/longsearch.json", alert["changed_payloads"])
            web_file.write_bytes(saved_web)
            self.assertTrue(changes.history_in_sync(results, web)[0])
            ok, issues = changes.history_in_sync(results)
            self.assertTrue(ok, issues)
            text = changes.format_changes(results)
            for name in ("summary.json", "longsearch.json", "validation.json"):
                raw = (results / name).read_bytes()
                sha = hashlib.sha256(raw).hexdigest()
                self.assertIn(f"{name}: sha256={sha} bytes={len(raw)}", text)
            self.assertIn("summary.json: sha256=", text)
            self.assertIn("[changed]", text)
            self.assertIn("[unchanged]", text)
            self.assertIn("History consistency: OK", text)
            self.assertIn("Ranking: +0 -0 moved/rescored 0", text)
            diff = changes.diff_snapshots(second["runs"][0], second["runs"][1])
            changed_names = [r["name"] for r in diff["hash_changes"]]
            self.assertEqual(changed_names, ["summary.json"])
            self.assertEqual(diff["unchanged_hashes"], 2)
            self.assertEqual(len(diff["hash_rows"]), 3)
            # CLI changes --json reports hashes and leaves history untouched.
            before_runs = len(changes.load_history(results)["runs"])
            out = io.StringIO()
            with mock.patch.object(config, "RESULTS_DIR", results), \
                 mock.patch.object(config, "WEB_DATA_DIR", web), \
                 mock.patch.object(cli.logging, "basicConfig"), \
                 contextlib.redirect_stdout(out):
                self.assertEqual(cli.main(["changes", "--json"]), 0)
            payload = json.loads(out.getvalue())
            self.assertTrue(payload["in_sync"])
            self.assertIn("summary.json", payload["current_hashes"])
            self.assertEqual(len(changes.load_history(results)["runs"]), before_runs)
            # CLI changes text includes every payload hash.
            out = io.StringIO()
            with mock.patch.object(config, "RESULTS_DIR", results), \
                 mock.patch.object(config, "WEB_DATA_DIR", web), \
                 mock.patch.object(cli.logging, "basicConfig"), \
                 contextlib.redirect_stdout(out):
                self.assertEqual(cli.main(["changes"]), 0)
            self.assertIn("sha256=", out.getvalue())
            self.assertIn("summary.json", out.getvalue())
            # CLI changes --record verifies pairs and appends a snapshot when bytes changed.
            self._write(results, web, "summary.json", {"schema_version": 1, "survey": {}, "v": 3})
            self.assertFalse(changes.history_in_sync(results)[0])
            out = io.StringIO()
            with mock.patch.object(config, "RESULTS_DIR", results), \
                 mock.patch.object(config, "WEB_DATA_DIR", web), \
                 mock.patch.object(cli.logging, "basicConfig"), \
                 contextlib.redirect_stdout(out):
                self.assertEqual(cli.main(["changes", "--record"]), 0)
            self.assertEqual(len(changes.load_history(results)["runs"]), 3)
            self.assertTrue(changes.history_in_sync(results)[0])
            self.assertIn("History consistency: OK", out.getvalue())

    def test_rollback_moves_pointer_and_appends_history_snapshot(self):
        with tempfile.TemporaryDirectory() as td:
            results, web = self._setup(pathlib.Path(td))
            self._write(results, web, "summary.json", {"schema_version": 1, "survey": {}, "v": 2})
            v2 = payloads.current_pair_version(results / "summary.json")
            v1 = payloads.pair_previous_version(results / "summary.json")
            changes.record_run(results_dir=results, web_data_dir=web)
            self.assertTrue(changes.history_in_sync(results)[0])
            info = changes.rollback_payload("summary.json", results_dir=results, web_data_dir=web)
            self.assertEqual(info["payload"], "summary.json")
            self.assertEqual(info["from_version"], v2)
            self.assertEqual(info["to_version"], v1)
            self.assertEqual(info["history_runs"], 2)
            self.assertEqual(payloads.current_pair_version(results / "summary.json"), v1)
            self.assertEqual(json.loads((results / "summary.json").read_text())["v"], 1)
            self.assertEqual(
                (results / "summary.json").read_bytes(), (web / "summary.json").read_bytes()
            )
            payloads.verify_shared_payloads(results, web, ["summary.json"])
            ok, issues = changes.history_in_sync(results)
            self.assertTrue(ok, issues)
            history = changes.load_history(results)
            self.assertEqual(len(history["runs"]), 2)
            latest_hash = history["runs"][-1]["payload_hashes"]["summary.json"]["sha256"]
            self.assertEqual(latest_hash, hashlib.sha256((results / "summary.json").read_bytes()).hexdigest())
            # CLI rollback also keeps pointer and history in step.
            self._write(results, web, "summary.json", {"schema_version": 1, "survey": {}, "v": 3})
            v3 = payloads.current_pair_version(results / "summary.json")
            changes.record_run(results_dir=results, web_data_dir=web)
            with mock.patch.object(config, "RESULTS_DIR", results), \
                 mock.patch.object(config, "WEB_DATA_DIR", web), \
                 mock.patch.object(cli.logging, "basicConfig"):
                self.assertEqual(cli.main(["rollback", "summary.json"]), 0)
            self.assertEqual(payloads.current_pair_version(results / "summary.json"), v1)
            self.assertTrue(changes.history_in_sync(results)[0])
            history = changes.load_history(results)
            self.assertEqual(len(history["runs"]), 4)
            self.assertEqual(
                history["runs"][-1]["payload_hashes"]["summary.json"]["sha256"],
                hashlib.sha256((results / "summary.json").read_bytes()).hexdigest(),
            )
            self.assertNotEqual(v3, v1)

    def test_rollback_refusals_and_failure_restore(self):
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            results, web = self._setup(root)
            with self.assertRaisesRegex(ValueError, "append-only"):
                changes.rollback_payload("run_history.json", results_dir=results, web_data_dir=web)
            with self.assertRaisesRegex(ValueError, "Unknown shared payload"):
                changes.rollback_payload("not_a_payload.json", results_dir=results, web_data_dir=web)
            self._write(results, web, "summary.json", {"schema_version": 1, "survey": {}, "v": 2})
            xy = payloads.current_pair_version(results / "summary.json")
            changes.record_run(results_dir=results, web_data_dir=web)
            # Out of step history blocks rollback before any pointer switch.
            self._write(results, web, "summary.json", {"schema_version": 1, "survey": {}, "v": 3})
            v3 = payloads.current_pair_version(results / "summary.json")
            with self.assertRaisesRegex(ValueError, "Refusing rollback"):
                changes.rollback_payload("summary.json", results_dir=results, web_data_dir=web)
            self.assertEqual(payloads.current_pair_version(results / "summary.json"), v3)
            self.assertEqual(json.loads((results / "summary.json").read_text())["v"], 3)
            changes.record_run(results_dir=results, web_data_dir=web)
            self.assertTrue(changes.history_in_sync(results)[0])
            # A failure while recording restores the old pointer pair.
            self._write(results, web, "summary.json", {"schema_version": 1, "survey": {}, "v": 4})
            changes.record_run(results_dir=results, web_data_dir=web)
            v4 = payloads.current_pair_version(results / "summary.json")
            real_record = changes.record_run
            calls = {"n": 0}

            def fail_first_record(*args, **kwargs):
                calls["n"] += 1
                if calls["n"] == 1:
                    raise RuntimeError("disk full during history record")
                return real_record(*args, **kwargs)

            with mock.patch.object(changes, "record_run", side_effect=fail_first_record):
                with self.assertRaisesRegex(RuntimeError, "disk full"):
                    changes.rollback_payload("summary.json", results_dir=results, web_data_dir=web)
            self.assertEqual(calls["n"], 2)
            self.assertEqual(payloads.current_pair_version(results / "summary.json"), v4)
            self.assertEqual(json.loads((results / "summary.json").read_text())["v"], 4)
            self.assertEqual(json.loads((web / "summary.json").read_text())["v"], 4)
            self.assertTrue(changes.history_in_sync(results)[0])
            # A failure after the rolled-back snapshot is recorded also restores v4.
            real_sync = changes.history_in_sync
            sync_calls = {"n": 0}

            def fail_post_check(*args, **kwargs):
                sync_calls["n"] += 1
                if sync_calls["n"] == 2:
                    return False, ["simulated post-rollback mismatch"]
                return real_sync(*args, **kwargs)

            with mock.patch.object(changes, "history_in_sync", side_effect=fail_post_check):
                with self.assertRaisesRegex(ValueError, "out of step after rollback"):
                    changes.rollback_payload("summary.json", results_dir=results, web_data_dir=web)
            self.assertEqual(sync_calls["n"], 2)
            self.assertEqual(payloads.current_pair_version(results / "summary.json"), v4)
            self.assertEqual(json.loads((results / "summary.json").read_text())["v"], 4)
            self.assertEqual(json.loads((web / "summary.json").read_text())["v"], 4)
            self.assertTrue(changes.history_in_sync(results)[0])
            latest_hash = changes.load_history(results)["runs"][-1]["payload_hashes"]["summary.json"]["sha256"]
            self.assertEqual(
                latest_hash, hashlib.sha256((results / "summary.json").read_bytes()).hexdigest()
            )
            # No previous pair: second rollback from the oldest version refuses cleanly.
            changes.rollback_payload("summary.json", results_dir=results, web_data_dir=web)
            self.assertEqual(payloads.current_pair_version(results / "summary.json"), v3)
            changes.record_run(results_dir=results, web_data_dir=web)
            # A payload with only one pair version has nothing to roll back to.
            self._write(results, web, "targets.json", [{"id": "OSO-001"}])
            with self.assertRaisesRegex(ValueError, "No previous"):
                changes.rollback_payload("targets.json", results_dir=results, web_data_dir=web)
            self.assertNotEqual(xy, v3)

    def test_extended_sector_draw_is_recorded_and_reproducible_from_history(self):
        population = [
            {"key": "1:10", "sector": 1, "tic": 10, "noise_ppm": 100.0},
            {"key": "2:20", "sector": 2, "tic": 20, "noise_ppm": 200.0},
            {"key": "3:30", "sector": 3, "tic": 30, "noise_ppm": 300.0},
            {"key": "4:40", "sector": 4, "tic": 40, "noise_ppm": 400.0},
            {"key": "5:50", "sector": 5, "tic": 50, "noise_ppm": 500.0},
        ]
        draw = {
            "seed": 42, "algorithm": "test shuffle", "requested_random_sectors": 2,
            "population_size": len(population), "population_sha256": "deadbeef",
            "population": population, "exclude_keys": ["1:10"], "drawn_keys": [],
        }
        draw["drawn_keys"] = extended.redraw_random_keys(draw)
        draw["drawn"] = [r for r in population if r["key"] in set(draw["drawn_keys"])]
        secondlook_payload = {
            "schema_version": 3, "generated_at": "2027-01-02T12:00:00Z",
            "counts": {"n_extended_validation_sectors": 18},
            "extended_validation": {"grid": {
                "n_sectors": 18, "n_pinned_sectors": 10, "n_random_sectors": 8,
                "sector_draw": draw, "positions_fraction": [0.2, 0.4, 0.6, 0.8],
                "durations_hours": [1.92, 2.88, 4.08, 6.0, 7.92, 12.0],
                "depths_ppm": [150.0, 300.0, 600.0, 1200.0, 2400.0],
                "n_injections_per_config": 2160, "variant_names": ["baseline", "det_6.75"],
                "noisy_stress": {
                    "n_sectors": 6, "sector_keys": ["5:50"], "positions_fraction": [0.1],
                    "depths_ppm": [150.0, 300.0, 600.0], "n_injections_per_config": 648,
                },
            }},
        }
        with tempfile.TemporaryDirectory() as td:
            results, web = self._setup(pathlib.Path(td))
            self._write(results, web, "secondlook.json", secondlook_payload)
            history = changes.record_run(results_dir=results, web_data_dir=web)
            snap = history["runs"][-1]
            recorded = snap["extended_sector_draw"]
            self.assertEqual(recorded["seed"], 42)
            self.assertEqual(recorded["drawn_keys"], draw["drawn_keys"])
            self.assertEqual(len(recorded["population"]), 5)
            self.assertEqual(recorded["exclude_keys"], ["1:10"])
            self.assertEqual(recorded["noisy_stress"]["n_sectors"], 6)
            self.assertEqual(extended.redraw_random_keys(recorded), draw["drawn_keys"])
            # The draw also blocks dedupe: changing only the draw records a new snapshot.
            changed_second = json.loads(json.dumps(secondlook_payload))
            changed_second["extended_validation"]["grid"]["sector_draw"]["seed"] = 43
            changed_second["extended_validation"]["grid"]["sector_draw"]["drawn_keys"] = ["2:20", "3:30"]
            changed_second["extended_validation"]["grid"]["sector_draw"]["drawn"] = population[1:3]
            self._write(results, web, "secondlook.json", changed_second)
            history = changes.record_run(results_dir=results, web_data_dir=web)
            self.assertEqual(len(history["runs"]), 2)
            self.assertEqual(history["runs"][-1]["extended_sector_draw"]["seed"], 43)
            self.assertTrue(changes.history_in_sync(results)[0])


class TestRejectedVariantsExtended(unittest.TestCase):
    def test_rejected_variant_that_passes_is_reported_plainly(self):
        fake_grid = {
            "selected": [(5, 1, pathlib.Path("fake1")), (6, 2, pathlib.Path("fake2"))],
            "rows": [
                {"sector": 5, "tic": 1, "key": "5:1", "noise_tier": "quiet", "noise_ppm": 100.0},
                {"sector": 6, "tic": 2, "key": "6:2", "noise_tier": "noisy", "noise_ppm": 900.0},
            ],
            "durations": (0.17,),
            "depths": (300e-6, 600e-6, 1200e-6, 2400e-6),
            "positions": (0.5,),
            "noisy_stress_keys": ["6:2"],
            "noisy_stress_positions": (0.1, 0.5),
            "noisy_stress_depths": (150e-6, 300e-6, 600e-6),
            "sector_draw": {
                "seed": 20270102, "algorithm": "test", "requested_random_sectors": 0,
                "population_size": 2, "population_sha256": "test", "population": [],
                "exclude_keys": [], "drawn_keys": [], "drawn": [],
            },
        }

        class FakePool:
            def __init__(self, *a, **k):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def map(self, fn, args):
                out = []
                for (name, cfg, selected, durations, depths, positions,
                     stress_selected, stress_positions, stress_depths) in args:
                    base = {"baseline": (0, 1, 2, 4), "det_6.75": (0, 2, 2, 4),
                            "pool_3.0": (0, 3, 2, 4), "pool_2.75": (0, 1, 2, 4)}[name]
                    summary, cells = [], []
                    for i, depth in enumerate(depths):
                        rec = base[i]
                        bg = 1 if name == "pool_2.75" and i == 0 else 0
                        sites = 1 if bg else 0
                        summary.append({
                            "depth_ppm": depth * 1e6, "n": 2, "n_recovered": rec,
                            "n_background": bg, "n_background_sites": sites,
                            "n_clean": rec, "rate": rec / 2, "clean_rate": rec / 2,
                        })
                        cells.append({
                            "duration_hours": durations[0] * 24.0, "depth_ppm": depth * 1e6,
                            "n": 2, "n_recovered": rec, "n_background": bg,
                            "n_background_sites": sites, "n_clean": rec,
                            "by_sector": {
                                "5:1": {"n": 1, "n_recovered": 1 if rec >= 1 else 0,
                                        "n_background": 0, "n_background_sites": 0,
                                        "n_clean": 1 if rec >= 1 else 0},
                                "6:2": {"n": 1, "n_recovered": 1 if rec >= 2 else 0,
                                        "n_background": bg, "n_background_sites": sites,
                                        "n_clean": 1 if rec >= 2 else 0},
                            },
                        })
                    stress = None
                    if stress_selected:
                        stress = {
                            "summary": [
                                {"depth_ppm": d * 1e6, "n": 4, "n_recovered": 1,
                                 "n_background": 0, "n_background_sites": 0,
                                 "rate": 0.25, "n_clean": 1, "clean_rate": 0.25}
                                for d in stress_depths
                            ],
                            "n_sectors": len(stress_selected), "sectors": [],
                            "method": "fake stress", "positions_fraction": list(stress_positions),
                            "durations_hours": [round(durations[0] * 24.0, 2)],
                            "depths_ppm": [float(d) * 1e6 for d in stress_depths],
                            "n_injections": 12, "runtime_s": 0.0,
                        }
                    full = {"summary": summary, "cells": cells, "n_sectors": 2, "method": "fake"}
                    slim = {"summary": summary, "n_sectors": 2, "method": "fake",
                            "runtime_s": 0.0, "noisy_stress": stress}
                    out.append((name, cfg, full, slim))
                return out

        base_cfg = {"pool_snr": 3.5, "detection_snr": 6.75}
        selected_cfg = {"pool_snr": 3.5, "detection_snr": 6.75}
        variants = [
            {"name": "det_6.75", "config": selected_cfg, "decision": "accepted",
             "reason": "pinned accepted", "gain": 1},
            {"name": "pool_3.0", "config": {"pool_snr": 3.0, "detection_snr": 6.75},
             "decision": "rejected", "reason": "pinned background", "gain": 2},
            {"name": "pool_2.75", "config": {"pool_snr": 2.75, "detection_snr": 6.75},
             "decision": "rejected", "reason": "pinned background", "gain": 3},
        ]
        with mock.patch.object(extended, "ProcessPoolExecutor", FakePool):
            result = extended.run_extended_validation(
                base_cfg, "det_6.75", selected_cfg, grid=fake_grid, variants=variants
            )
            only_selected = extended.run_extended_validation(
                base_cfg, "det_6.75", selected_cfg, grid=fake_grid, variants=variants[:1]
            )
        self.assertTrue(result["accepted"])
        self.assertEqual(result["selected"], "det_6.75")
        self.assertEqual(result["grid"]["n_variants_tested"], 4)
        self.assertEqual(result["grid"]["n_sectors"], 2)
        self.assertEqual(result["grid"]["noisy_stress"]["n_sectors"], 1)
        self.assertEqual(result["grid"]["noisy_stress"]["positions_fraction"], [0.1, 0.5])
        self.assertEqual(result["variant"]["noisy_stress"]["n_sectors"], 1)
        self.assertEqual(result["rejected_variants_passing_extended"], ["pool_3.0"])
        self.assertIn("pool_3.0", result["rejected_variant_note"])
        self.assertIn("stay rejected", result["rejected_variant_note"])
        rejected = {v["name"]: v for v in result["rejected_variants"]}
        self.assertEqual(set(rejected), {"pool_3.0", "pool_2.75"})
        self.assertTrue(rejected["pool_3.0"]["passed_extended"])
        self.assertEqual(rejected["pool_3.0"]["pinned_decision"], "rejected")
        self.assertFalse(rejected["pool_2.75"]["passed_extended"])
        self.assertIn("background", rejected["pool_2.75"]["reason"])
        self.assertEqual(len(result["variants"]), 3)
        # With no rejected variants, the report says so plainly.
        self.assertEqual(only_selected["rejected_variants"], [])
        self.assertEqual(only_selected["rejected_variants_passing_extended"], [])
        self.assertIn("No variant rejected", only_selected["rejected_variant_note"])
        self.assertTrue(only_selected["accepted"])


if __name__ == "__main__":
    unittest.main()
