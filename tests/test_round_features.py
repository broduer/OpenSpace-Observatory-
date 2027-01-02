"""Tests for versioned pair-pointer writes, common-mode maps, extended validation,
new-candidate pixel guards, run history and data-integrity assets."""

from __future__ import annotations

import hashlib
import json
import os
import pathlib
import tempfile
import unittest
from unittest import mock

import numpy as np

from oso import changes, commonmode, config, extended, longsearch, payloads, secondlook, tess, transit


class TestPairPointerWrites(unittest.TestCase):
    def test_canonical_shared_payloads_use_versioned_pair_layout(self):
        payloads.verify_shared_payloads()
        for name in payloads.SHARED_PAYLOAD_NAMES:
            rp, wp = config.RESULTS_DIR / name, config.WEB_DATA_DIR / name
            if not rp.exists() and not wp.exists():
                continue
            self.assertTrue(rp.exists() and wp.exists(), f"missing shared copy for {name}")
            self.assertEqual(rp.read_bytes(), wp.read_bytes(), f"shared copies differ for {name}")
            self.assertTrue(rp.is_symlink(), f"{name} canonical copy is not a pair symlink")
            self.assertTrue(wp.is_symlink(), f"{name} dashboard copy is not a pair symlink")
            r_target = os.readlink(rp)
            w_target = os.readlink(wp)
            for target in (r_target, w_target):
                self.assertIn(".payload_pairs", target)
                self.assertIn(f"{name}/current/", target)
                self.assertFalse(os.path.isabs(target), "pair symlink targets must be relative")
            version = payloads.current_pair_version(rp)
            self.assertIsNotNone(version, f"{name} has no current pair version")
            pair_root = config.RESULTS_DIR / ".payload_pairs" / name
            meta = json.loads((pair_root / version / "pair.json").read_text())
            raw = rp.read_bytes()
            self.assertEqual(meta["sha256"], hashlib.sha256(raw).hexdigest())
            self.assertEqual(meta["bytes"], len(raw))
            self.assertEqual((pair_root / version / "results" / name).read_bytes(), raw)
            self.assertEqual((pair_root / version / "web" / name).read_bytes(), raw)

    def test_kill_between_copies_and_pointer_switch_leave_old_pair(self):
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            results_dir, web_dir = root / "results", root / "web"
            results_dir.mkdir()
            rp, wp = results_dir / "shared.json", web_dir / "shared.json"
            payloads.write_pair_atomic(rp, wp, json.dumps({"version": 1}))
            old_version = payloads.current_pair_version(rp)
            real_replace = payloads.os.replace
            state = {"calls": 0}

            def kill_on_second_copy(src, dst):
                state["calls"] += 1
                if state["calls"] == 2:
                    raise KeyboardInterrupt("simulated hard kill between pair copies")
                return real_replace(src, dst)

            # Hard kill after the canonical copy enters the new version folder,
            # before the dashboard copy and before the pointer switch.
            with mock.patch.object(payloads.os, "replace", side_effect=kill_on_second_copy):
                with self.assertRaises(KeyboardInterrupt):
                    payloads.write_pair_atomic(rp, wp, json.dumps({"version": 2}))
            self.assertEqual(state["calls"], 2)
            self.assertEqual(json.loads(rp.read_text()), {"version": 1})
            self.assertEqual(json.loads(wp.read_text()), {"version": 1})
            self.assertEqual(rp.read_bytes(), wp.read_bytes())
            self.assertEqual(payloads.current_pair_version(rp), old_version)
            payloads.verify_shared_payloads(results_dir, web_dir, ["shared.json"])
            # No visible temp files in the shared directories.
            self.assertEqual([p.name for p in results_dir.iterdir() if p.name.endswith(".tmp")], [])
            self.assertEqual([p.name for p in web_dir.iterdir() if p.name.endswith(".tmp")], [])
            # The next complete write prunes the orphan partial version.
            payloads.write_pair_atomic(rp, wp, json.dumps({"version": 3}))
            self.assertEqual(json.loads(rp.read_text()), {"version": 3})
            self.assertEqual(json.loads(wp.read_text()), {"version": 3})
            payloads.verify_shared_payloads(results_dir, web_dir, ["shared.json"])
            versions = [
                p.name for p in (results_dir / ".payload_pairs" / "shared.json").iterdir()
                if p.is_dir() and not p.is_symlink() and not p.name.startswith(".")
            ]
            self.assertEqual(len(versions), 2)

            # Hard kill at the pointer switch: both copies stay on the old pair.
            rp2, wp2 = results_dir / "pointer.json", web_dir / "pointer.json"
            payloads.write_pair_atomic(rp2, wp2, json.dumps({"version": 10}))
            old_v2 = payloads.current_pair_version(rp2)
            state["calls"] = 0

            def kill_at_pointer(src, dst):
                state["calls"] += 1
                if pathlib.Path(dst).name == "current":
                    raise KeyboardInterrupt("simulated hard kill at pointer switch")
                return real_replace(src, dst)

            with mock.patch.object(payloads.os, "replace", side_effect=kill_at_pointer):
                with self.assertRaises(KeyboardInterrupt):
                    payloads.write_pair_atomic(rp2, wp2, json.dumps({"version": 11}))
            self.assertEqual(json.loads(rp2.read_text()), {"version": 10})
            self.assertEqual(json.loads(wp2.read_text()), {"version": 10})
            self.assertEqual(payloads.current_pair_version(rp2), old_v2)
            payloads.verify_shared_payloads(results_dir, web_dir, ["pointer.json"])

    def test_rollback_restores_previous_complete_pair(self):
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            results_dir, web_dir = root / "results", root / "web"
            results_dir.mkdir()
            rp, wp = results_dir / "rollback.json", web_dir / "rollback.json"
            payloads.write_pair_atomic(rp, wp, json.dumps({"version": 1}))
            v1 = payloads.current_pair_version(rp)
            payloads.write_pair_atomic(rp, wp, json.dumps({"version": 2}))
            v2 = payloads.current_pair_version(rp)
            self.assertNotEqual(v1, v2)
            self.assertEqual(payloads.pair_previous_version(rp), v1)
            self.assertEqual(json.loads(rp.read_text()), {"version": 2})
            self.assertEqual(json.loads(wp.read_text()), {"version": 2})
            restored = payloads.rollback_pair(rp, wp)
            self.assertEqual(restored, v1)
            self.assertEqual(payloads.current_pair_version(rp), v1)
            self.assertEqual(json.loads(rp.read_text()), {"version": 1})
            self.assertEqual(json.loads(wp.read_text()), {"version": 1})
            self.assertEqual(rp.read_bytes(), wp.read_bytes())
            payloads.verify_shared_payloads(results_dir, web_dir, ["rollback.json"])
            # No earlier version exists after rolling back to the first one.
            with self.assertRaises(ValueError):
                payloads.rollback_pair(rp, wp)

    def test_legacy_migration_and_mismatch_repair(self):
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            results_dir, web_dir = root / "results", root / "web"
            results_dir.mkdir()
            web_dir.mkdir()
            # Equal old bytes: adopt as legacy version without a duplicate copy.
            same_rp, same_wp = results_dir / "same.json", web_dir / "same.json"
            same_rp.write_text(json.dumps({"version": 1}))
            same_wp.write_text(json.dumps({"version": 1}))
            payloads.write_pair_atomic(same_rp, same_wp, json.dumps({"version": 1}))
            self.assertTrue(same_rp.is_symlink() and same_wp.is_symlink())
            same_versions = [
                p.name for p in (results_dir / ".payload_pairs" / "same.json").iterdir()
                if p.is_dir() and not p.is_symlink() and not p.name.startswith(".")
            ]
            self.assertEqual(len(same_versions), 1)
            self.assertTrue(same_versions[0].startswith("legacy-"))
            self.assertEqual(json.loads(same_rp.read_text()), {"version": 1})
            payloads.verify_shared_payloads(results_dir, web_dir, ["same.json"])

            # Old regular files with different bytes and a new write: the old
            # canonical bytes are kept as legacy, both links show the new pair.
            rp, wp = results_dir / "legacy.json", web_dir / "legacy.json"
            old_canonical = json.dumps({"version": 1, "source": "canonical"})
            rp.write_text(old_canonical)
            wp.write_text(json.dumps({"version": 1, "source": "stale-web"}))
            payloads.write_pair_atomic(rp, wp, json.dumps({"version": 2}))
            self.assertTrue(rp.is_symlink() and wp.is_symlink())
            self.assertEqual(json.loads(rp.read_text()), {"version": 2})
            self.assertEqual(json.loads(wp.read_text()), {"version": 2})
            version = payloads.current_pair_version(rp)
            meta = json.loads((results_dir / ".payload_pairs" / "legacy.json" / version / "pair.json").read_text())
            self.assertTrue(str(meta["previous"]).startswith("legacy-"))
            legacy_copy = results_dir / ".payload_pairs" / "legacy.json" / meta["previous"] / "results" / "legacy.json"
            self.assertEqual(legacy_copy.read_text(), old_canonical)
            self.assertEqual(payloads.rollback_pair(rp, wp), meta["previous"])
            self.assertEqual(rp.read_text(), old_canonical)
            self.assertEqual(wp.read_text(), old_canonical)
            payloads.verify_shared_payloads(results_dir, web_dir, ["legacy.json"])

            # Tampering with the dashboard link is detected and repaired.
            payloads.write_pair_atomic(rp, wp, json.dumps({"version": 3}))
            wp.unlink()
            wp.write_text(json.dumps({"version": 99}))
            self.assertTrue(payloads.shared_payload_mismatches(results_dir, web_dir, ["legacy.json"]))
            with self.assertRaises(ValueError):
                payloads.verify_shared_payloads(results_dir, web_dir, ["legacy.json"])
            self.assertTrue(payloads.sync_pair(rp, wp))
            payloads.verify_shared_payloads(results_dir, web_dir, ["legacy.json"])
            self.assertFalse(payloads.sync_pair(rp, wp))
            # A dangling visible symlink (broken current pointer) is a failure, not skipped.
            pair_root = results_dir / ".payload_pairs" / "legacy.json"
            saved_pointer = pair_root / "current.saved"
            os.rename(pair_root / "current", saved_pointer)
            self.assertTrue(rp.is_symlink() and not rp.exists())
            mismatches = payloads.shared_payload_mismatches(results_dir, web_dir, ["legacy.json"])
            self.assertTrue(mismatches and "broken" in " ".join(mismatches).lower(), mismatches)
            with self.assertRaises(ValueError):
                payloads.verify_shared_payloads(results_dir, web_dir, ["legacy.json"])
            os.rename(saved_pointer, pair_root / "current")
            payloads.verify_shared_payloads(results_dir, web_dir, ["legacy.json"])
            # CRLF CSV bytes survive write and sync_pair repair exactly.
            crlf_rp, crlf_wp = results_dir / "crlf.csv", web_dir / "crlf.csv"
            crlf = "a,b\r\n1,2\r\n3,4\r\n".encode("utf-8")
            payloads.write_pair_atomic(crlf_rp, crlf_wp, crlf.decode("utf-8"))
            self.assertEqual(crlf_rp.read_bytes(), crlf)
            self.assertEqual(crlf_wp.read_bytes(), crlf)
            crlf_wp.unlink()
            crlf_wp.write_bytes(b"stale\n")
            self.assertTrue(payloads.sync_pair(crlf_rp, crlf_wp))
            self.assertEqual(crlf_rp.read_bytes(), crlf)
            self.assertEqual(crlf_wp.read_bytes(), crlf)
            payloads.verify_shared_payloads(results_dir, web_dir, ["crlf.csv"])
            # Invalid JSON changes nothing.
            before = rp.read_bytes()
            with self.assertRaises(ValueError):
                payloads.write_pair_atomic(rp, wp, '{"broken": ')
            self.assertEqual(rp.read_bytes(), before)
            self.assertEqual(wp.read_bytes(), before)

    def test_longsearch_payload_writer_kill_between_copies_keeps_pair(self):
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            results_dir, web_dir = root / "results", root / "web"
            results_dir.mkdir()
            long_payload = json.loads((config.RESULTS_DIR / "longsearch.json").read_text())
            expected = longsearch._payload_guard_snapshot(long_payload)
            with mock.patch.object(config, "RESULTS_DIR", results_dir), \
                 mock.patch.object(config, "WEB_DATA_DIR", web_dir):
                longsearch._write_payload(long_payload, expected=expected)
                before = (results_dir / "longsearch.json").read_text()
                self.assertEqual(before, (web_dir / "longsearch.json").read_text())
                real_replace = payloads.os.replace
                state = {"calls": 0}

                def kill_second(src, dst):
                    state["calls"] += 1
                    if state["calls"] == 2:
                        raise KeyboardInterrupt("simulated hard kill")
                    return real_replace(src, dst)

                with mock.patch.object(payloads.os, "replace", side_effect=kill_second):
                    with self.assertRaises(KeyboardInterrupt):
                        longsearch._write_payload(long_payload, expected=expected)
                self.assertEqual((results_dir / "longsearch.json").read_text(), before)
                self.assertEqual((web_dir / "longsearch.json").read_text(), before)
                payloads.verify_shared_payloads(results_dir, web_dir, ["longsearch.json"])


class TestSecondLookRound(unittest.TestCase):
    @staticmethod
    def _write_sector(proc_dir, tic, sector, tc=2003.4, depth=0.0, seed=31):
        rng = np.random.default_rng(seed)
        start, n_days = 2000.0, 27.0
        t = start + np.arange(0.0, n_days, 2.0 / 1440.0)
        keep = rng.random(len(t)) < 0.92
        t = t[keep & ~((t > start + 13.0) & (t < start + 14.2))]
        slow = 0.0015 * np.sin(2 * np.pi * (t - start) / 7.3)
        signal = transit._trapezoid(t - tc, 0.0, depth, 0.17, 0.75, 0.0, 0.0)
        flux = 1.0 + slow + signal + rng.normal(0.0, 250e-6, len(t))
        flat, _ = tess.flatten(t, flux, 0.75)
        np.savez_compressed(
            pathlib.Path(proc_dir) / f"tic_{tic}_s{sector}.npz",
            time=t, flux=flux, flux_err=np.full_like(t, 1e-4),
            cent1=rng.normal(0.0, 0.001, len(t)), cent2=rng.normal(0.0, 0.001, len(t)),
            flat=flux, trend=flux, resid=flat - 1.0, meta="{}", n_clean=len(t), n_raw=len(t),
            raw_scatter=2e-4, flat_scatter=2e-4, baseline_days=1.0,
        )

    def test_injection_recovery_accepts_custom_grid_and_per_sector(self):
        with tempfile.TemporaryDirectory() as td:
            proc_dir = pathlib.Path(td)
            self._write_sector(proc_dir, 602, 5, depth=0.0012)
            path = proc_dir / "tic_602_s5.npz"
            with mock.patch.object(longsearch, "PROC_DIR", proc_dir), \
                 mock.patch.object(longsearch, "_scan_sector", return_value=[]):
                default = longsearch._injection_recovery(
                    include_attenuation=False, selected=[(5, 602, path)],
                    durations=(0.17,), depths=(2400e-6,), positions=(0.5,),
                )
                per_sector = longsearch._injection_recovery(
                    include_attenuation=False, selected=[(5, 602, path)],
                    durations=(0.17, 0.25), depths=(150e-6, 2400e-6), positions=(0.5,),
                    per_sector=True,
                )
        self.assertNotIn("by_sector", default["cells"][0])
        self.assertEqual(len(default["cells"]), 1)
        self.assertEqual(len(per_sector["cells"]), 4)
        for cell in per_sector["cells"]:
            self.assertIn("5:602", cell["by_sector"])
            row = cell["by_sector"]["5:602"]
            self.assertEqual(row["n"], cell["n"])
            self.assertEqual(row["n_recovered"], cell["n_recovered"])
            self.assertEqual(row["n_background"], cell["n_background"])
            self.assertEqual(row["n_background_sites"], cell["n_background_sites"])
            self.assertEqual(row["n_clean"], cell["n_clean"])
        self.assertEqual(
            sorted({round(c["depth_ppm"]) for c in per_sector["cells"]}), [150, 2400]
        )
        self.assertEqual(
            sorted({round(c["duration_hours"], 2) for c in per_sector["cells"]}), [4.08, 6.0]
        )

    def test_extended_grid_and_run_accept_reject_fallback(self):
        grid = extended.extended_grid()
        self.assertEqual(len(grid["selected"]), 18)
        self.assertEqual(len(grid["rows"]), 18)
        self.assertEqual([round(d * 24, 2) for d in grid["durations"]], [1.92, 2.88, 4.08, 6.0, 7.92, 12.0])
        self.assertEqual([round(d * 1e6) for d in grid["depths"]], [150, 300, 600, 1200, 2400])
        self.assertEqual(len(grid["positions"]), 4)
        self.assertEqual(
            len(grid["selected"]) * len(grid["positions"]) * len(grid["durations"]) * len(grid["depths"]),
            2160,
        )
        tiers = {r["noise_tier"] for r in grid["rows"]}
        self.assertEqual(tiers, {"quiet", "medium", "noisy"})
        self.assertTrue(all(r["noise_ppm"] and r["noise_ppm"] > 0 for r in grid["rows"]))
        pinned = [r for r in grid["rows"] if r.get("source") == "pinned"]
        random_rows = [r for r in grid["rows"] if r.get("source") == "random"]
        self.assertEqual((len(pinned), len(random_rows)), (10, 8))
        draw = grid["sector_draw"]
        self.assertEqual(draw["seed"], extended.EXTENDED_RANDOM_SEED)
        self.assertEqual(draw["population_size"], len(draw["population"]))
        self.assertEqual(len(draw["drawn_keys"]), 8)
        self.assertFalse(set(draw["drawn_keys"]) & set(draw["exclude_keys"]))
        # The recorded draw reproduces the same row set on its own.
        self.assertEqual(extended.redraw_random_keys(draw), draw["drawn_keys"])
        self.assertEqual(extended.redraw_random_keys(draw), draw["drawn_keys"])
        grid_again = extended.extended_grid()
        self.assertEqual(grid_again["sector_draw"]["drawn_keys"], draw["drawn_keys"])
        noisy_keys = [r["key"] for r in grid["rows"] if r["noise_tier"] == "noisy"]
        self.assertEqual(len(noisy_keys), 6)
        self.assertEqual(grid["noisy_stress_keys"], noisy_keys)
        self.assertEqual(len(grid["noisy_stress_positions"]), 6)
        self.assertEqual([round(d * 1e6) for d in grid["noisy_stress_depths"]], [150, 300, 600])

        fake_grid = {
            "selected": [(5, 1, pathlib.Path("fake")), (6, 2, pathlib.Path("fake"))],
            "rows": [
                {"sector": 5, "tic": 1, "key": "5:1", "noise_tier": "quiet", "noise_ppm": 300.0},
                {"sector": 6, "tic": 2, "key": "6:2", "noise_tier": "noisy", "noise_ppm": 1500.0},
            ],
            "durations": (0.17, 0.25),
            "depths": (300e-6, 600e-6, 1200e-6, 2400e-6),
            "positions": (0.5,),
        }

        class FakePool:
            mode = "accept"

            def __init__(self, *a, **k):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def map(self, fn, args):
                args = list(args)
                if FakePool.mode == "error":
                    raise RuntimeError("extended pool down")
                out = []
                for (name, cfg, selected, durations, depths, positions,
                     stress_selected, stress_positions, stress_depths) in args:
                    FakePool.seen_args = args
                    variant = name != "baseline"
                    summary = []
                    cells = []
                    for depth in depths:
                        rec = 2
                        bg = 0
                        if variant and round(depth * 1e6) == 600:
                            rec = 4
                        if variant and FakePool.mode == "reject" and round(depth * 1e6) == 300:
                            bg = 1
                        summary.append({
                            "depth_ppm": depth * 1e6, "n": 4, "n_recovered": rec,
                            "n_background": bg, "n_background_sites": 1,
                            "rate": rec / 4, "n_clean": rec, "clean_rate": rec / 4,
                        })
                        for duration in durations:
                            cells.append({
                                "duration_hours": duration * 24.0, "depth_ppm": depth * 1e6,
                                "n": 2, "n_recovered": 1, "n_background": 0,
                                "n_background_sites": 1, "n_clean": 1,
                                "by_sector": {
                                    "5:1": {"n": 1, "n_recovered": 1, "n_background": 0,
                                            "n_background_sites": 0, "n_clean": 1},
                                    "6:2": {"n": 1, "n_recovered": 0, "n_background": 0,
                                            "n_background_sites": 1, "n_clean": 0},
                                },
                            })
                    stress = None
                    if stress_selected:
                        stress_summary = []
                        for depth in stress_depths:
                            rec = 1 if variant and round(depth * 1e6) == 300 else 0
                            stress_summary.append({
                                "depth_ppm": depth * 1e6, "n": 12, "n_recovered": rec,
                                "n_background": 0, "n_background_sites": 1,
                                "rate": rec / 12, "n_clean": rec, "clean_rate": rec / 12,
                            })
                        stress = {
                            "summary": stress_summary, "n_sectors": len(stress_selected),
                            "sectors": [], "method": "fake stress",
                            "positions_fraction": list(stress_positions),
                            "durations_hours": [round(float(d) * 24.0, 2) for d in durations],
                            "depths_ppm": [float(d) * 1e6 for d in stress_depths],
                            "n_injections": sum(r["n"] for r in stress_summary), "runtime_s": 0.0,
                        }
                    full = {"summary": summary, "cells": cells, "n_sectors": 2, "method": "fake",
                            "noisy_stress": stress}
                    slim = {"summary": summary, "n_sectors": 2, "method": "fake",
                            "noisy_stress": stress}
                    out.append((name, cfg, full, slim))
                return out

        base_cfg = {"pool_snr": 3.5, "detection_snr": 6.75}
        with mock.patch.object(extended, "ProcessPoolExecutor", FakePool):
            FakePool.mode = "accept"
            ok = extended.run_extended_validation(base_cfg, "det_6.75", base_cfg, grid=fake_grid)
            FakePool.mode = "reject"
            rejected = extended.run_extended_validation(base_cfg, "det_6.75", base_cfg, grid=fake_grid)
            FakePool.mode = "error"
            failed = extended.run_extended_validation(base_cfg, "det_6.75", base_cfg, grid=fake_grid)
        self.assertTrue(ok["accepted"])
        self.assertEqual(ok["comparison"]["decision"], "accepted")
        self.assertEqual(ok["comparison"]["gain"], 2)
        self.assertEqual({r["tier"] for r in ok["variant"]["by_noise_tier"]}, {"quiet", "noisy"})
        self.assertEqual(len(ok["variant"]["by_duration"]), 2)
        self.assertFalse(rejected["accepted"])
        self.assertIn("background", rejected["comparison"]["reason"])
        self.assertEqual(ok["grid"]["noisy_stress"]["n_sectors"], 1)
        self.assertEqual(ok["grid"]["noisy_stress"]["positions_fraction"], list(extended.NOISY_STRESS_POSITIONS))
        self.assertEqual(ok["grid"]["noisy_stress"]["depths_ppm"], [150.0, 300.0, 600.0])
        self.assertEqual(ok["variant"]["noisy_stress"]["n_sectors"], 1)
        self.assertEqual(ok["variant"]["noisy_stress"]["depths_ppm"], [150.0, 300.0, 600.0])
        self.assertEqual(ok["baseline"]["noisy_stress"]["n_sectors"], 1)
        # Stress args pass only noisy-sector rows, at 6 positions and 3 depths.
        self.assertTrue(all(len(a[6]) == 1 and len(a[7]) == 6 and len(a[8]) == 3
                            for a in FakePool.seen_args))
        self.assertFalse(failed["accepted"])
        self.assertIn("extended pool down", failed["error"])
        skipped = extended.run_extended_validation(base_cfg, None, None, grid=fake_grid)
        self.assertFalse(skipped["accepted"])
        self.assertEqual(skipped["comparison"]["decision"], "skipped")

    def test_common_mode_maps_unit(self):
        events_by_id = {
            "OSO-001": [{"sector": 108, "tc": 4300.0, "depth": 500e-6, "snr": 8.0}],
            "OSO-002": [{"sector": 108, "tc": 4300.1, "depth": 520e-6, "snr": 7.0}],
            "OSO-003": [{"sector": 108, "tc": 4299.9, "depth": 480e-6, "snr": 6.5}],
            "OSO-004": [{"sector": 108, "tc": 4300.2, "depth": 490e-6, "snr": 6.0}],
            "OSO-005": [{"sector": 108, "tc": 4300.05, "depth": 500e-6, "snr": 20.0}],  # known star
            "OSO-006": [{"sector": 108, "tc": 4300.05, "depth": 0.05, "snr": 50.0}],  # too deep
            "OSO-007": [{"sector": 108, "tc": 4305.0, "depth": 500e-6, "snr": 8.0}],  # outside window
            "OSO-008": [{"sector": 109, "tc": 4300.05, "depth": 500e-6, "snr": 8.0}],  # other sector
        }
        records = {oid: {"tic": idx, "label": "known_object" if oid == "OSO-005" else "inconsistent_signal"}
                   for idx, oid in enumerate(events_by_id, start=1)}
        target = {"id": "OSO-001", "tic": 1, "sector": 108, "tc": 4300.0,
                  "depth": 500e-6, "snr": 8.0, "n_coincident": 4}
        maps = commonmode.unflagged_maps(events_by_id, records, [target])
        self.assertEqual(len(maps), 1)
        m = maps[0]
        self.assertTrue(m["matches_n_coincident"])
        self.assertEqual(m["n_stars_mapped"], 4)
        ids = {s["id"] for s in m["stars"]}
        self.assertEqual(ids, {"OSO-001", "OSO-002", "OSO-003", "OSO-004"})
        self.assertTrue(next(s for s in m["stars"] if s["id"] == "OSO-001")["is_target"])
        self.assertEqual(m["pool"], "unflagged_secondlook_refined_events")
        # Target star is added even when its own event is missing from the pool.
        maps2 = commonmode.unflagged_maps(
            {k: v for k, v in events_by_id.items() if k != "OSO-001"}, records, [target]
        )
        self.assertEqual({s["id"] for s in maps2[0]["stars"]}, {"OSO-001", "OSO-002", "OSO-003", "OSO-004"})
        # Canonical pool excludes known stars and out-of-window events.
        canonical = [
            {"id": "OSO-010", "tic": 10, "sector": 108, "tc_btjd": 4305.05, "depth_ppm": 1700.0, "snr": 8.0, "star_label": "inconsistent_signal"},
            {"id": "OSO-011", "tic": 11, "sector": 108, "tc_btjd": 4305.10, "depth_ppm": 900.0, "snr": 6.0, "star_label": "inconsistent_signal"},
            {"id": "OSO-012", "tic": 12, "sector": 108, "tc_btjd": 4305.00, "depth_ppm": 900.0, "snr": 6.0, "star_label": "known_object"},
            {"id": "OSO-013", "tic": 13, "sector": 108, "tc_btjd": 4305.00, "depth_ppm": 25000.0, "snr": 30.0, "star_label": "inconsistent_signal"},
        ]
        cm = commonmode.canonical_map(
            "OSO-273", 99, {"sector": 108, "tc_btjd": 4305.05, "depth_ppm": 1708.0, "snr": 18.5, "n_coincident": 3},
            canonical,
        )
        self.assertTrue(cm["matches_n_coincident"])
        self.assertEqual({s["id"] for s in cm["stars"]}, {"OSO-273", "OSO-010", "OSO-011"})
        self.assertEqual(cm["pool"], "canonical_reported_events")

    def test_new_event_pixel_guard_always_shows_verdict_and_never_confirms(self):
        unflagged = {
            "new_events": [
                {"id": "OSO-001", "tic": 1, "star_label": "inconsistent_signal", "sector": 108,
                 "tc_btjd": 4300.0, "duration_hours": 2.0, "t14_days": 2.0 / 24.0,
                 "classification": "single_transit_candidate", "promoted": True},
                {"id": "OSO-002", "tic": 2, "star_label": "inconsistent_signal", "sector": 108,
                 "tc_btjd": 4301.0, "duration_hours": 2.0, "t14_days": 2.0 / 24.0,
                 "classification": "common_mode_suspect", "promoted": True},
            ],
            "new_long_period_candidates": [
                {"id": "OSO-003", "period_days": 20.0, "classification": "long_period_candidate", "promoted": True},
            ],
        }
        calls = []

        def off_target(rec):
            calls.append(rec)
            return {"verdict": "off_target", "status": "ok", "amplitude_ppm": 3200.0,
                    "amplitude_snr": 8.0, "offset_px": 2.5, "offset_snr": 9.0}

        out = secondlook._attach_new_event_pixel_checks(unflagged, validated=True, checker=off_target)
        self.assertEqual(len(calls), 1)
        self.assertEqual(out["n_new_single_dips_pixel_checked"], 1)
        first, second = out["new_events"]
        self.assertIs(first["planet_confirmation"], False)
        self.assertIs(first["promoted"], False)
        self.assertEqual(first["confirmation_status"], "off_target_not_a_planet_confirmation")
        self.assertEqual(first["pixel_check"]["verdict"], "off_target")
        self.assertIs(first["pixel_check"]["planet_confirmation"], False)
        self.assertIs(second["planet_confirmation"], False)
        self.assertEqual(second["confirmation_status"], "not_a_planet_confirmation")
        self.assertEqual(second["pixel_check"]["verdict"], "not_applicable")
        self.assertIn("not_a_single_transit_candidate", second["pixel_check"]["status"])
        self.assertIs(second["pixel_check"]["planet_confirmation"], False)
        pair = out["new_long_period_candidates"][0]
        self.assertIs(pair["planet_confirmation"], False)
        self.assertIs(pair["pixel_check"]["planet_confirmation"], False)
        self.assertEqual(pair["pixel_check"]["verdict"], "not_applicable")
        # An on-target verdict still never becomes a confirmation.
        unflagged["new_events"][0].pop("pixel_check", None)
        on_target = secondlook._attach_new_event_pixel_checks(
            unflagged, validated=False, checker=lambda rec: {"verdict": "on_target", "status": "ok", "offset_px": 0.1, "offset_snr": 0.5}
        )
        ev = on_target["new_events"][0]
        self.assertIs(ev["planet_confirmation"], False)
        self.assertTrue(ev["diagnostic_only"])
        self.assertEqual(ev["confirmation_status"], "not_a_planet_confirmation")
        self.assertEqual(ev["pixel_check"]["verdict"], "on_target")
        # A checker exception is recorded as an error state with no raw
        # verdict, never as a confirmation.
        exploded = secondlook._attach_new_event_pixel_checks(
            unflagged, validated=True, checker=mock.Mock(side_effect=RuntimeError("no TPF"))
        )
        ev2 = exploded["new_events"][0]
        self.assertNotIn("verdict", ev2["pixel_check"])
        self.assertEqual(ev2["pixel_check"]["status"], "error")
        self.assertIs(ev2["planet_confirmation"], False)
        positive = ("planet is confirmed", "confirmed as a planet", "planet confirmed",
                    "confirmed planet candidate", "confirmed as an exoplanet")
        text = json.dumps(unflagged).lower()
        for phrase in positive:
            self.assertNotIn(phrase, text)


class TestRunHistoryAndAssets(unittest.TestCase):
    def test_run_history_dedupes_diffs_and_truncates(self):
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            results, web = root / "results", root / "web"
            results.mkdir()
            web.mkdir()
            (results / "summary.json").write_text(json.dumps({"schema_version": 1, "survey": {}, "a": 1}))
            long = {"schema_version": 1, "candidate_ranking": [{"rank": 1, "id": "OSO-001", "score": 80.0}],
                    "counts": {"n_candidates": 1}}
            (results / "longsearch.json").write_text(json.dumps(long))
            (results / "run_history.json").write_text(json.dumps({"schema_version": 1, "runs": []}))
            with mock.patch.object(config, "RESULTS_DIR", results), \
                 mock.patch.object(config, "WEB_DATA_DIR", web), \
                 mock.patch.object(changes, "MAX_RUNS", 3):
                snap = changes.build_snapshot(results, web)
                self.assertNotIn("run_history.json", snap["payload_hashes"])
                self.assertIn("longsearch.json", snap["payload_hashes"])
                self.assertEqual(snap["ranking"][0]["id"], "OSO-001")
                self.assertEqual(snap["counts"]["longsearch.n_candidates"], 1)
                h1 = changes.record_run(force=True)
                self.assertEqual(len(h1["runs"]), 1)
                self.assertEqual((results / "run_history.json").read_bytes(),
                                 (web / "run_history.json").read_bytes())
                h_same = changes.record_run()
                self.assertEqual(len(h_same["runs"]), 1)
                long["counts"]["n_candidates"] = 2
                long["candidate_ranking"][0]["score"] = 85.0
                (results / "longsearch.json").write_text(json.dumps(long))
                h2 = changes.record_run()
                self.assertEqual(len(h2["runs"]), 2)
                self.assertEqual(h2["runs"][-1]["counts"]["longsearch.n_candidates"], 2)
                self.assertEqual(h2["runs"][-1]["ranking"][0]["score"], 85.0)
                self.assertNotEqual(
                    h2["runs"][-1]["payload_hashes"]["longsearch.json"]["sha256"],
                    h2["runs"][-2]["payload_hashes"]["longsearch.json"]["sha256"],
                )
                self.assertEqual(
                    h2["runs"][-1]["payload_hashes"]["summary.json"]["sha256"],
                    h2["runs"][-2]["payload_hashes"]["summary.json"]["sha256"],
                )
                for i in range(4):
                    long["counts"]["n_candidates"] = 3 + i
                    (results / "longsearch.json").write_text(json.dumps(long))
                    h = changes.record_run()
                self.assertEqual(len(h["runs"]), 3)
                self.assertEqual(h["runs"][-1]["counts"]["longsearch.n_candidates"], 6)
                payloads.verify_shared_payloads(results, web, ["run_history.json"])
            empty = root / "empty"
            empty.mkdir()
            with mock.patch.object(config, "RESULTS_DIR", empty), \
                 mock.patch.object(config, "WEB_DATA_DIR", empty):
                self.assertIsNone(changes.record_run())

    def test_canonical_run_history_has_a_real_diff(self):
        history = json.loads((config.RESULTS_DIR / "run_history.json").read_text())
        self.assertEqual((config.RESULTS_DIR / "run_history.json").read_bytes(),
                         (config.WEB_DATA_DIR / "run_history.json").read_bytes())
        self.assertGreaterEqual(len(history["runs"]), 2)
        runs = history["runs"]
        self.assertLessEqual(len(runs), changes.MAX_RUNS)
        # Snapshot 1 was recorded before the extended secondlook payload; snapshot 2
        # changed secondlook counts and hash. Check that real pair exists in history.
        secondlook_changes = [
            i for i in range(1, len(runs))
            if runs[i]["payload_hashes"].get("secondlook.json", {}).get("sha256")
            != runs[i - 1]["payload_hashes"].get("secondlook.json", {}).get("sha256")
        ]
        self.assertTrue(secondlook_changes, "run history has no secondlook payload change")
        idx = secondlook_changes[-1]
        after = runs[idx]["counts"]
        self.assertEqual(after.get("secondlook.n_common_mode_maps"), 12)
        self.assertEqual(after.get("secondlook.n_extended_validation_sectors"), 18)
        self.assertEqual(after.get("secondlook.n_extended_validation_variants_tested"), 6)
        self.assertEqual(after.get("secondlook.n_extended_noisy_stress_sectors"), 6)
        self.assertEqual(runs[idx]["ranking"], runs[idx - 1]["ranking"])
        self.assertIn("review_queue.json", runs[idx]["payload_hashes"])
        self.assertIn("review_queue.json", runs[idx - 1]["payload_hashes"])
        secondlook = json.loads((config.RESULTS_DIR / "secondlook.json").read_text())
        draw = runs[idx]["extended_sector_draw"]
        source_draw = secondlook["extended_validation"]["grid"]["sector_draw"]
        self.assertEqual(draw["seed"], extended.EXTENDED_RANDOM_SEED)
        self.assertEqual(draw["drawn_keys"], source_draw["drawn_keys"])
        self.assertEqual(extended.redraw_random_keys(draw), draw["drawn_keys"])
        self.assertEqual(draw["drawn_keys"], [r["key"] for r in draw["drawn"]])
        self.assertEqual({r["key"] for r in draw["population"]},
                         {r["key"] for r in source_draw["population"]})
        self.assertEqual(draw["population_sha256"], source_draw["population_sha256"])
        self.assertEqual(draw["n_random_sectors"], 8)
        self.assertTrue(changes.history_in_sync(config.RESULTS_DIR)[0])
        self.assertEqual(runs[-1]["payload_hashes"]["review_queue.json"]["sha256"],
                         hashlib.sha256((config.RESULTS_DIR / "review_queue.json").read_bytes()).hexdigest())

    def test_docs_browser_ci_and_payload_assets(self):
        root = pathlib.Path(__file__).resolve().parents[1]
        docs = " ".join((root / "docs/METHODS.md").read_text().split())
        readme = " ".join((root / "README.md").read_text().split())
        methods_page = " ".join((root / "web/app/methods/page.tsx").read_text().split())
        for phrase in (
            "versioned pair folder", "current` pointer", "rollback_pair", "hard kill",
            "cross-star common-mode map", "extended validation", "18 real cached sectors",
            "schema_version", "payload-error-banner", "run history", "what changed",
            "failure screenshot", "could not be tested", "review_queue.json", "oso rollback",
            "oso changes", "history alert", "random-sector draw", "noisy-tier stress",
            "rejected variant", "not a planet confirmation", "cached tpf", "triage",
            "oso triage", "oso integrity", "oso manifest --write", "provenance manifest",
            "bundle_sha256", "formula", "csv_safe", "missing file", "manifest.json",
            "python3 -m oso.integrity", "check-export-claims.mjs", "localstorage",
            "unsigned",
        ):
            self.assertIn(phrase.lower(), docs.lower(), f"docs/METHODS.md missing: {phrase}")
        for phrase in (
            "versioned pair folder", "cross-star common-mode map", "extended validation",
            "run history", "failure screenshot", "what changed", "schema",
            "What could not be tested", "review queue", "oso rollback", "oso changes",
            "history alert", "random-sector draw", "not a planet confirmation",
            "cached tpf", "triage", "oso triage", "oso integrity", "oso manifest --write",
            "provenance manifest", "bundle_sha256", "formula", "csv_safe", "missing file",
            "manifest.json", "python3 -m oso.integrity", "check-export-claims.mjs",
            "localstorage", "unsigned",
        ):
            self.assertIn(phrase.lower(), readme.lower(), f"README.md missing: {phrase}")
        for phrase in (
            "versioned pair folder", "common-mode map", "extended validation",
            "run history", "payload-error-banner", "could not test", "review queue",
            "rollback", "history alert", "not a planet confirmation",
        ):
            self.assertIn(phrase.lower(), methods_page.lower(), f"methods page missing: {phrase}")
        package = json.loads((root / "web/package.json").read_text())
        self.assertEqual(package["scripts"]["test:payloads"], "node tests/payload-version.mjs")
        self.assertEqual(package["scripts"]["test:integrity"], "node tests/check-export-claims.mjs")
        self.assertIn("tests/check-export-claims.mjs", package["scripts"]["prebuild"])
        for new_file in (
            "oso/manifest.py", "oso/triage.py", "oso/integrity.py", "web/lib/triage.ts",
            "web/tests/check-export-claims.mjs", "tests/test_final_round.py",
            "results/manifest.json", "web/public/data/manifest.json",
        ):
            self.assertTrue((root / new_file).exists(), f"missing {new_file}")
        self.assertTrue((root / "web/tests/helpers.mjs").exists())
        self.assertTrue((root / "web/lib/payloadVersion.ts").exists())
        self.assertTrue((root / "web/app/changes/page.tsx").exists())
        self.assertTrue((root / "web/app/review/page.tsx").exists())
        self.assertTrue((root / "web/app/review/[key]/page.tsx").exists())
        self.assertTrue((root / "web/components/ReviewQueueClient.tsx").exists())
        self.assertTrue((root / "web/components/CommonModeMap.tsx").exists())
        self.assertTrue((root / "web/lib/historyAlert.ts").exists())
        helper = (root / "web/tests/helpers.mjs").read_text()
        self.assertIn("captureFailureScreenshot", helper)
        self.assertIn("fullPage: true", helper)
        for test_file in ("web/tests/ranking-phone.mjs", "web/tests/viewer.mjs"):
            text = (root / test_file).read_text()
            self.assertIn("withFailureScreenshot", text)
            self.assertIn("./helpers.mjs", text)
        self.assertIn("/changes", (root / "web/tests/ranking-phone.mjs").read_text())
        workflow = (root / ".github/workflows/browser-test.yml").read_text()
        for phrase in ("npm run test:payloads", "npm run test:integrity",
                       "python3 -m oso.integrity", "working-directory: .",
                       "actions/upload-artifact@v4", "if: failure()",
                       "web/test-results/", "SCREENSHOT_DIR: test-results",
                       "Show Next.js server log on failure", "node-version: 24"):
            self.assertIn(phrase, workflow)
        self.assertIn("web/test-results/", (root / ".gitignore").read_text())
        layout = (root / "web/app/layout.tsx").read_text()
        self.assertIn("payload-error-banner", layout)
        self.assertIn('role="alert"', layout)
        self.assertIn("history-alert", layout)
        self.assertIn("getHistoryAlert", layout)
        data_ts = (root / "web/lib/data.ts").read_text()
        self.assertIn("checkPayload", data_ts)
        self.assertIn("getPayloadHealth", data_ts)
        self.assertIn("getHistoryAlert", data_ts)
        self.assertIn("getReviewQueue", data_ts)
        self.assertIn("getManifest", data_ts)
        self.assertIn("getManifestCheck", data_ts)
        self.assertIn("comparePayloadHashes", data_ts)
        payload_ts = (root / "web/lib/payloadVersion.ts").read_text()
        self.assertIn("review_queue.json", payload_ts)
        self.assertIn("manifest.json", payload_ts)
        self.assertIn("MANIFEST_BUNDLE_PAYLOADS", payload_ts)
        self.assertIn("HISTORY_HASHED_PAYLOADS", payload_ts)
        self.assertIn("minVersion: 3", payload_ts)
        self.assertTrue((root / "web/lib/reviewQueue.ts").exists())
        review_tsx = (root / "web/components/ReviewQueueClient.tsx").read_text() \
            + (root / "web/lib/reviewQueue.ts").read_text()
        for phrase in ("review-guard", "review-pixel-verdict", "review-pixel-panel",
                       "review-promoted", "review-planet-confirmation", "review-common-mode-map",
                       "not a planet confirmation", "planet_confirmation: false",
                       "review-triage-panel", "triage-status-select", "triage-note-save",
                       "triage-note-clear", "triage-export-json", "triage-export-csv",
                       "triage-guard", "saveTriageState"):
            self.assertIn(phrase, review_tsx)
        triage_ts = (root / "web/lib/triage.ts").read_text()
        for phrase in ("unreviewed", "follow_up", "needs_data", "not_a_candidate",
                       "promoted: false", "planet_confirmation: false",
                       "not_a_planet_confirmation", "localStorage"):
            self.assertIn(phrase, triage_ts)
        manifest_py = (root / "oso/manifest.py").read_text()
        for phrase in ("bundle_sha256", "manifest.json", "missing shared payload",
                       "verify_manifest", "write_manifest"):
            self.assertIn(phrase, manifest_py)
        integrity_py = (root / "oso/integrity.py").read_text()
        for phrase in ("check_sector_draw", "check_pointers_and_history",
                       "check_manifest", "scan_export_claims", "formula character"):
            self.assertIn(phrase, integrity_py)
        triage_py = (root / "oso/triage.py").read_text()
        for phrase in ("ALLOWED_STATUSES", "sanitize_state", "build_export",
                       "csv_safe", "not_a_planet_confirmation", "planet_confirmation"):
            self.assertIn(phrase, triage_py)
        header_tsx = (root / "web/components/SiteHeader.tsx").read_text()
        self.assertIn('href: "/review"', header_tsx)
        second_tsx = (root / "web/components/SecondLook.tsx").read_text()
        for phrase in ("secondlook-common-mode-maps", "secondlook-extended-validation",
                       "secondlook-pixel-", "not a planet confirmation", "Pixel verdict",
                       "secondlook-rejected-passing", "secondlook-sector-draw", "secondlook-noisy-stress"):
            self.assertIn(phrase, second_tsx)
        changes_tsx = (root / "web/app/changes/page.tsx").read_text()
        for phrase in ("changes-ranking", "changes-counts", "changes-hashes", "payload_hashes",
                       "provenance-manifest", "manifest-status", "manifest-bundle-hash",
                       "manifest-files"):
            self.assertIn(phrase, changes_tsx)
        footer_tsx = (root / "web/components/SiteFooter.tsx").read_text()
        self.assertIn("footer-manifest-hash", footer_tsx)
        self.assertIn("getManifest", footer_tsx)
        next_config = (root / "web/next.config.ts").read_text()
        self.assertIn("turbopack", next_config)
        self.assertIn("root", next_config)
        phone_test_text = (root / "web/tests/ranking-phone.mjs").read_text()
        for phrase in ("common-mode-map-", "secondlook-extended-validation", "secondlook-pixel-",
                       "review-guard", "review-pixel-verdict", "review-promoted",
                       "review-planet-confirmation", "review-common-mode-map",
                       "review-triage-panel", "triage-status-select", "triage-note-save",
                       "triage-note-clear", "triage-export-json", "triage-export-csv",
                       "manifest-bundle-hash", "provenance-manifest", "footer-manifest-hash"):
            self.assertIn(phrase, phone_test_text)


if __name__ == "__main__":
    unittest.main()
