"""Tests for the cached TPF candidate path, guarded triage, CI integrity and manifest."""

from __future__ import annotations

import contextlib
import csv
import gzip
import hashlib
import io
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

import numpy as np
from astropy.io import fits

from oso import (
    catalog, cli, config, extension, followup, integrity, longsearch, manifest, payloads, pixel,
    pipeline, reviewqueue, secondlook, tess, tpf_cache, triage,
)


def _synthetic_proc(tag=1, n=240):
    """Return one small processed light-curve dict accepted by _save_proc_cache."""
    rng = np.random.default_rng(tag)
    time = 1000.0 + np.arange(n, dtype=float) * (2.0 / 1440.0)
    flux = 1.0 + rng.normal(0.0, 1e-4, n)
    resid = flux - 1.0
    return {
        "time": time, "flux": flux, "flux_err": np.full(n, 1e-4),
        "cent1": rng.normal(0.0, 1e-3, n), "cent2": rng.normal(0.0, 1e-3, n),
        "flat": flux, "trend": np.ones(n), "resid": resid,
        "meta": {"tic": 42, "sector": 5}, "n_clean": n, "n_raw": n,
        "raw_scatter": 1e-4, "flat_scatter": 1e-4,
        "baseline_days": float(time[-1] - time[0]),
    }


def _mp_wait_for_go(ready_path, go_path):
    pathlib.Path(ready_path).write_text(str(os.getpid()), encoding="utf-8")
    deadline = time.time() + 30.0
    while not pathlib.Path(go_path).exists():
        if time.time() > deadline:
            raise TimeoutError("timed out waiting for go file")
        time.sleep(0.005)


def _mp_write_tpf():
    """Subprocess entry: wait at the ready/go barrier, write a TPF, print JSON."""
    args = sys.argv[1:-2]
    target, source = args[0], args[1]
    repeats = int(args[2]) if len(args) > 2 else 1
    ready, go = sys.argv[-2], sys.argv[-1]
    try:
        _mp_wait_for_go(ready, go)
        blob = pathlib.Path(source).read_bytes()
        for _ in range(repeats):
            pixel._write_cached_tpf(pathlib.Path(target), blob)
    except Exception as exc:
        print(json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"}), flush=True)
        raise SystemExit(1)
    print(json.dumps({"ok": True}), flush=True)


def _mp_read_tpf():
    """Subprocess entry: wait at the ready/go barrier, read a TPF, print JSON."""
    args = sys.argv[1:-2]
    target = args[0]
    loops = int(args[1]) if len(args) > 1 else 1
    ready, go = sys.argv[-2], sys.argv[-1]
    try:
        _mp_wait_for_go(ready, go)
        for _ in range(loops):
            data = pixel.read_tpf(pathlib.Path(target))
            if data["n_clean"] <= 0:
                raise ValueError("read returned no clean cadences")
            time.sleep(0.002)
    except Exception as exc:
        print(json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"}), flush=True)
        raise SystemExit(1)
    print(json.dumps({"ok": True}), flush=True)


def _write_synthetic_tpf(
    path, *, depth=0.003, n_days=6.0, t0=2.5, period=100.0, duration=0.2,
    noise_ppm=400.0, drift=0.05, seed=1, ny=13, nx=11,
):
    """Write a small SPOC-like TPF FITS file with a drifting PSF and one transit."""
    rng = np.random.default_rng(seed)
    dt = 2.0 / 1440.0
    t = np.arange(dt, n_days, dt)
    yy, xx = np.mgrid[0:ny, 0:nx]
    cy, cx = ny / 2.0 - 0.5, nx / 2.0 - 0.5
    sig = 1.1
    px = drift * (t - n_days / 2.0) / (n_days / 2.0)
    py = -0.5 * drift * (t - n_days / 2.0) / (n_days / 2.0)
    f0 = 1.0e5

    def gauss(x0, y0):
        return np.exp(-((xx - x0) ** 2 + (yy - y0) ** 2) / (2.0 * sig ** 2))

    flux = np.empty((len(t), ny, nx), dtype=np.float64)
    phase = ((t - t0 + 0.5 * period) % period) - 0.5 * period
    in_tr = (np.abs(phase) <= 0.5 * duration).astype(float)
    for i in range(len(t)):
        img = f0 * gauss(cx + px[i], cy + py[i]) + 50.0
        img = img - depth * f0 * in_tr[i] * gauss(cx + px[i], cy + py[i])
        flux[i] = img
    flux += rng.normal(0.0, noise_ppm * 1e-6 * f0 / 2.0, flux.shape)
    quality = np.zeros(len(t), dtype=np.int32)
    aperture = np.zeros((ny, nx), dtype=np.int32)
    iy, ix = ny // 2, nx // 2
    aperture[iy - 2:iy + 3, ix - 2:ix + 3] = 2
    cols = [
        fits.Column(name="TIME", format="D", array=t),
        fits.Column(name="FLUX", format=f"{ny * nx}E", dim=f"({nx},{ny})", array=flux.astype(np.float32)),
        fits.Column(name="QUALITY", format="J", array=quality),
        fits.Column(name="POS_CORR1", format="E", array=px.astype(np.float32)),
        fits.Column(name="POS_CORR2", format="E", array=py.astype(np.float32)),
    ]
    hdu1 = fits.BinTableHDU.from_columns(cols, name="PIXELS")
    hdu1.header["TIMEDEL"] = 2.0 / 1440.0
    hdu2 = fits.ImageHDU(aperture, name="APERTURE")
    hdu2.header["CDELT1"] = -0.00586
    hdu2.header["CDELT2"] = 0.00586
    fits.HDUList([fits.PrimaryHDU(), hdu1, hdu2]).writeto(path, overwrite=True)


def _queue_fixture():
    event = {
        "id": "OSO-050", "tic": 42, "star_label": "inconsistent_signal",
        "sector": 1, "tc_btjd": 2.5, "duration_hours": 4.8, "t14_days": 0.2,
        "depth_ppm": 3000.0, "snr": 12.0, "classification": "single_transit_candidate",
        "flags": ["new_event"], "diagnostic_only": False,
        "pixel_check": {
            "verdict": "on_target", "status": "ok", "amplitude_ppm": 3000.0,
            "amplitude_err_ppm": 60.0, "amplitude_snr": 50.0,
            "offset_px": 0.05, "offset_err_px": 0.02, "offset_snr": 2.0,
            "tpf_source": "cache",
        },
    }
    payload = {
        "generated_at": "2027-01-02T12:00:00Z",
        "unflagged_search": {
            "new_events": [event],
            "new_long_period_candidates": [],
        },
        "common_mode_maps": [],
    }
    return reviewqueue.build_queue(payload, generated_at="2027-01-02T12:00:00Z")


class TestCachedTpfSingleTransitPath(unittest.TestCase):
    def test_cached_tpf_candidate_end_to_end_through_guard_and_exports(self):
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            raw = root / "raw"
            raw.mkdir()
            fname = "tess2026000000000-s0001-0000000000000042-0001-s_tp.fits"
            _write_synthetic_tpf(raw / fname, depth=0.003, t0=2.5, n_days=6.0, ny=13, nx=11)
            self.assertTrue((raw / fname).is_file())
            event = {
                "id": "OSO-050", "tic": 42, "star_label": "inconsistent_signal",
                "sector": 1, "tc_btjd": 2.5, "duration_hours": 4.8, "t14_days": 0.2,
                "depth_ppm": 3000.0, "snr": 12.0,
                "classification": "single_transit_candidate", "flags": ["new_event"],
                "promoted": True, "planet_confirmation": True,
            }
            unflagged = {
                "new_events": [event],
                "new_long_period_candidates": [],
            }
            with mock.patch.object(pixel, "RAW_DIR", raw), \
                 mock.patch.object(pixel, "http_get", side_effect=RuntimeError("network disabled")):
                self.assertEqual(pixel._local_tpf(42, 1), raw / fname)
                checked = secondlook._attach_new_event_pixel_checks(
                    unflagged, validated=True,
                    checker=lambda rec: pixel.check_single_event(rec, n_controls=80),
                )
            row = checked["new_events"][0]
            pc = row["pixel_check"]
            self.assertEqual(pc["verdict"], "on_target")
            self.assertEqual(pc["tpf_source"], "cache")
            self.assertEqual(pc["tpf_file"], fname)
            self.assertAlmostEqual(pc["amplitude_ppm"], 3000.0, delta=250.0)
            self.assertGreater(pc["amplitude_snr"], 10.0)
            self.assertIs(row["planet_confirmation"], False)
            self.assertIs(row["promoted"], False)
            self.assertEqual(row["confirmation_status"], "not_a_planet_confirmation")
            self.assertIn("not a planet confirmation", pc["note"].lower())
            self.assertIs(pc["planet_confirmation"], False)

            secondlook_payload = {
                "generated_at": "2027-01-02T12:00:00Z",
                "unflagged_search": checked,
                "common_mode_maps": [],
            }
            source = json.dumps(secondlook_payload).encode("utf-8")
            queue = reviewqueue.build_queue(
                secondlook_payload, generated_at="2027-01-02T12:00:00Z",
                source_sha256=hashlib.sha256(source).hexdigest(),
            )
            entry = queue["entries"][0]
            self.assertEqual(entry["pixel_check"]["verdict"], "on_target")
            self.assertEqual(entry["pixel_check"]["tpf_source"], "cache")
            self.assertEqual(entry["pixel_check"]["tpf_file"], fname)
            self.assertIs(entry["planet_confirmation"], False)
            self.assertIs(entry["promoted"], False)
            self.assertIs(entry["pixel_check"]["planet_confirmation"], False)
            self.assertEqual(entry["confirmation_status"], "not_a_planet_confirmation")
            self.assertEqual(queue["counts"]["n_single_transit_candidates_pixel_checked"], 1)
            self.assertEqual(queue["counts"]["n_planet_confirmations"], 0)
            results_dir, web_dir = root / "results", root / "web"
            reviewqueue.write_queue(
                secondlook_payload, results_dir=results_dir, web_data_dir=web_dir,
                generated_at="2027-01-02T12:00:00Z",
                source_sha256=hashlib.sha256(source).hexdigest(),
            )
            self.assertEqual(
                (results_dir / "review_queue.json").read_bytes(),
                (web_dir / "review_queue.json").read_bytes(),
            )
            disk = json.loads((results_dir / "review_queue.json").read_text())
            self.assertEqual(disk["entries"][0]["pixel_check"]["tpf_source"], "cache")
            csv_text = reviewqueue.entries_csv_text(disk)
            csv_row = next(csv.DictReader(io.StringIO(csv_text)))
            self.assertEqual(csv_row["pixel_verdict"], "on_target")
            self.assertEqual(csv_row["planet_confirmation"], "False")
            self.assertEqual(csv_row["promoted"], "False")
            self.assertIn(fname, csv_row["pixel_check_json"])
            self.assertEqual(integrity.scan_export_claims(results_dir, web_dir), [])
            self.assertEqual(integrity._scan_csv_text(csv_text, "review_queue.csv"), [])

    def test_real_spoc_tpf_cached_single_transit_path_offline(self):
        fixtures = pathlib.Path(__file__).resolve().parent / "fixtures" / "tpf"
        provenance = json.loads((fixtures / "provenance.json").read_text())
        fname = provenance["filename"]
        fixture_tpf = fixtures / fname
        self.assertTrue(fixture_tpf.is_file(), fixture_tpf)
        raw = fixture_tpf.read_bytes()
        self.assertEqual(len(raw), provenance["bytes"])
        self.assertEqual(hashlib.sha256(raw).hexdigest(), provenance["sha256"])
        sidecar = pixel.tpf_checksum_path(fixture_tpf)
        self.assertTrue(sidecar.is_file(), sidecar)
        self.assertEqual(sidecar.read_text(encoding="utf-8").split()[0], provenance["sha256"])
        self.assertEqual(provenance["tic"], 78055898)
        self.assertEqual(provenance["sector"], 32)
        self.assertEqual(provenance["cadence_seconds"], 120.0)
        self.assertIn("stpubdata.s3", provenance["source_url"])
        with fits.open(fixture_tpf, memmap=True) as hdul:
            self.assertEqual(int(hdul[0].header["TICID"]), 78055898)
            self.assertEqual(int(hdul[0].header["SECTOR"]), 32)
            self.assertAlmostEqual(float(hdul[1].header["TIMEDEL"]) * 86400.0, 120.0, places=6)
            self.assertEqual(len(hdul[1].data), 18730)
            self.assertEqual(tuple(hdul[1].data["FLUX"].shape[1:]), (11, 11))
        event = {
            "id": "OSO-045", "tic": 78055898, "star_label": "inconsistent_signal",
            "sector": 32, "tc_btjd": 2183.1320734218584,
            "duration_hours": 2.2562557390261357, "t14_days": 0.09401065579275565,
            "depth_ppm": 2443.9805142554283, "snr": 7.012858756310999,
            "classification": "single_transit_candidate", "flags": ["v_shaped_mild"],
            "promoted": True, "planet_confirmation": True,
        }
        unflagged = {"new_events": [event], "new_long_period_candidates": []}
        with mock.patch.object(pixel, "RAW_DIR", fixtures), \
             mock.patch.object(pixel, "http_get", side_effect=RuntimeError("network disabled")):
            self.assertEqual(pixel._local_tpf(78055898, 32), fixture_tpf)
            checked = secondlook._attach_new_event_pixel_checks(unflagged, validated=True)
        row = checked["new_events"][0]
        pc = row["pixel_check"]
        self.assertEqual(pc["verdict"], "on_target")
        self.assertEqual(pc["status"], "ok")
        self.assertEqual(pc["tpf_source"], "cache")
        self.assertEqual(pc["tpf_file"], fname)
        self.assertAlmostEqual(pc["amplitude_ppm"], 3332.83, delta=80.0)
        self.assertAlmostEqual(pc["amplitude_snr"], 3.992, delta=0.15)
        self.assertAlmostEqual(pc["offset_px"], 0.0532, delta=0.02)
        self.assertAlmostEqual(pc["offset_snr"], 0.651, delta=0.1)
        self.assertIs(row["planet_confirmation"], False)
        self.assertIs(row["promoted"], False)
        self.assertEqual(row["confirmation_status"], "not_a_planet_confirmation")
        self.assertIs(pc["planet_confirmation"], False)
        self.assertIn("not a planet confirmation", pc["note"].lower())

        payload = {
            "generated_at": "2027-01-02T12:00:00Z",
            "unflagged_search": checked,
            "common_mode_maps": [],
        }
        source = json.dumps(payload).encode("utf-8")
        queue = reviewqueue.build_queue(
            payload, generated_at="2027-01-02T12:00:00Z",
            source_sha256=hashlib.sha256(source).hexdigest(),
        )
        self.assertEqual(queue["entries"][0]["key"], "OSO-045-32-2183.132")
        entry = queue["entries"][0]
        self.assertEqual(entry["pixel_check"]["verdict"], "on_target")
        self.assertEqual(entry["pixel_check"]["tpf_source"], "cache")
        self.assertEqual(entry["pixel_check"]["tpf_file"], fname)
        self.assertIs(entry["planet_confirmation"], False)
        self.assertIs(entry["promoted"], False)
        self.assertEqual(queue["counts"]["n_single_transit_candidates_pixel_checked"], 1)
        self.assertEqual(queue["counts"]["n_planet_confirmations"], 0)
        exported = triage.build_export(queue, triage.default_state(), generated_at="2027-01-02T12:00:00Z")
        erow = exported["entries"][0]
        self.assertEqual(erow["pixel_verdict"], "on_target")
        self.assertEqual(erow["pixel_status"], "ok")
        self.assertEqual(erow["pixel_tpf_source"], "cache")
        self.assertEqual(erow["pixel_tpf_file"], fname)
        self.assertAlmostEqual(erow["pixel_amplitude_ppm"], 3332.83, delta=80.0)
        self.assertAlmostEqual(erow["pixel_offset_px"], 0.0532, delta=0.02)
        self.assertIs(erow["promoted"], False)
        self.assertIs(erow["planet_confirmation"], False)
        self.assertEqual(exported["counts"]["n_planet_confirmations"], 0)
        self.assertEqual(integrity.find_confirmation_claims(exported), [])
        csv_text = triage.csv_text(exported)
        csv_row = next(csv.DictReader(io.StringIO(csv_text)))
        self.assertEqual(csv_row["pixel_verdict"], "on_target")
        self.assertEqual(csv_row["pixel_tpf_source"], "cache")
        self.assertEqual(csv_row["pixel_tpf_file"], fname)
        self.assertEqual(integrity._scan_csv_text(csv_text, "review_triage.csv"), [])

    def test_corrupt_cached_tpf_fails_safely_without_network_verdict_or_flag(self):
        fixtures = pathlib.Path(__file__).resolve().parent / "fixtures" / "tpf"
        provenance = json.loads((fixtures / "provenance.json").read_text())
        fname = provenance["filename"]
        fixture_tpf = fixtures / fname
        fixture_sidecar = pixel.tpf_checksum_path(fixture_tpf)
        self.assertTrue(fixture_sidecar.is_file(), fixture_sidecar)
        event = {
            "id": "OSO-045", "tic": 78055898, "star_label": "inconsistent_signal",
            "sector": 32, "tc_btjd": 2183.1320734218584,
            "duration_hours": 2.2562557390261357, "t14_days": 0.09401065579275565,
            "depth_ppm": 2443.9805142554283, "snr": 7.012858756310999,
            "classification": "single_transit_candidate", "flags": ["v_shaped_mild"],
            "promoted": True, "planet_confirmation": True,
        }
        cases = ("truncated_header", "bad_checksum")
        for case in cases:
            with self.subTest(case=case), tempfile.TemporaryDirectory() as td:
                root = pathlib.Path(td)
                raw_dir = root / "raw"
                results_dir = root / "results"
                web_dir = root / "web"
                for directory in (raw_dir, results_dir, web_dir):
                    directory.mkdir(parents=True)
                corrupt = raw_dir / fname
                if case == "truncated_header":
                    corrupt.write_bytes(fixture_tpf.read_bytes()[:2000])
                    expected_error = "corrupt or truncated fits header"
                else:
                    shutil.copyfile(fixture_tpf, corrupt)
                    shutil.copyfile(fixture_sidecar, pixel.tpf_checksum_path(corrupt))
                    with open(corrupt, "r+b") as handle:
                        handle.seek(provenance["bytes"] // 2)
                        original = handle.read(1)
                        handle.seek(provenance["bytes"] // 2)
                        handle.write(bytes([original[0] ^ 0x01]))
                    expected_error = "checksum mismatch"
                longsearch = json.dumps({
                    "survey_name": "test", "single_transit_candidates": [event],
                })
                (results_dir / "longsearch.json").write_text(longsearch)
                (web_dir / "longsearch.json").write_text(longsearch)
                sentinel = '{"sentinel": true}\n'
                (results_dir / "single_event_pixel.json").write_text(sentinel)
                with mock.patch.object(pixel, "RAW_DIR", raw_dir), \
                     mock.patch.object(config, "RESULTS_DIR", results_dir), \
                     mock.patch.object(config, "WEB_DATA_DIR", web_dir), \
                     mock.patch.object(pixel, "http_get", side_effect=AssertionError("network fallback")) as http_get:
                    unchecked = secondlook._attach_new_event_pixel_checks(
                        {"new_events": [dict(event)], "new_long_period_candidates": []},
                        validated=True,
                    )
                    row = unchecked["new_events"][0]
                    pc = row["pixel_check"]
                    self.assertEqual(pc["status"], "error")
                    self.assertNotIn("verdict", pc)
                    self.assertIn(expected_error, str(pc["error"]).lower())
                    self.assertIn(fname, str(pc["error"]))
                    self.assertEqual(pc["tpf_source"], "error")
                    self.assertEqual(pc["tpf_file"], fname)
                    self.assertIs(pc["planet_confirmation"], False)
                    self.assertIs(row["planet_confirmation"], False)
                    self.assertIs(row["promoted"], False)
                    self.assertEqual(row["confirmation_status"], "not_a_planet_confirmation")

                    payload = {
                        "generated_at": "2027-01-02T12:00:00Z",
                        "unflagged_search": unchecked,
                        "common_mode_maps": [],
                    }
                    source = json.dumps(payload).encode("utf-8")
                    queue = reviewqueue.build_queue(
                        payload, generated_at="2027-01-02T12:00:00Z",
                        source_sha256=hashlib.sha256(source).hexdigest(),
                    )
                    entry = queue["entries"][0]
                    self.assertEqual(entry["pixel_check"]["verdict"], "not_checked")
                    self.assertEqual(entry["pixel_check"]["status"], "error")
                    self.assertIn(expected_error, str(entry["pixel_check"]["error"]).lower())
                    self.assertEqual(entry["pixel_check"]["tpf_source"], "error")
                    self.assertIs(entry["planet_confirmation"], False)
                    self.assertIs(entry["promoted"], False)
                    self.assertIs(entry["pixel_check"]["planet_confirmation"], False)
                    self.assertEqual(integrity.find_confirmation_claims(queue), [])

                    with self.assertRaises(RuntimeError) as ctx:
                        pixel.run_single_event_pixel_checks(force=True)
                    self.assertIn(expected_error, str(ctx.exception).lower())
                    self.assertEqual(
                        (results_dir / "single_event_pixel.json").read_text(), sentinel,
                    )
                    self.assertFalse((web_dir / "single_event_pixel.json").exists())
                    self.assertEqual(http_get.call_count, 0)

    def test_tpf_without_sidecar_is_backfilled_once_and_passes(self):
        with tempfile.TemporaryDirectory() as td:
            raw = pathlib.Path(td) / "raw"
            raw.mkdir()
            fname = "tess2026000000000-s0001-0000000000000042-0001-s_tp.fits"
            tpf = raw / fname
            _write_synthetic_tpf(tpf, depth=0.003, t0=2.5, n_days=6.0)
            sidecar = pixel.tpf_checksum_path(tpf)
            self.assertFalse(sidecar.exists())
            expected = hashlib.sha256(tpf.read_bytes()).hexdigest()
            with mock.patch.object(pixel, "_sha256_file", wraps=pixel._sha256_file) as sha, \
                 mock.patch.object(pixel, "http_get", side_effect=RuntimeError("network disabled")):
                data = pixel.read_tpf(tpf)
            self.assertGreater(data["n_clean"], 0)
            self.assertEqual(sha.call_count, 1)
            self.assertEqual(sidecar.read_text(encoding="utf-8"), f"{expected}  {fname}\n")
            self.assertEqual(pixel.verify_tpf_checksum(tpf), expected)

            fname2 = "tess2026000000000-s0001-0000000000000043-0001-s_tp.fits"
            tpf2 = raw / fname2
            _write_synthetic_tpf(tpf2, depth=0.003, t0=2.5, n_days=6.0, seed=2)
            sidecar2 = pixel.tpf_checksum_path(tpf2)
            self.assertFalse(sidecar2.exists())
            expected2 = hashlib.sha256(tpf2.read_bytes()).hexdigest()
            with mock.patch.object(pixel, "_sha256_file", wraps=pixel._sha256_file) as sha:
                result = pixel.backfill_tpf_checksums(raw)
            self.assertTrue(result["ok"])
            self.assertEqual(result["checked"], 2)
            self.assertEqual(result["created"], 1)
            self.assertEqual(result["verified"], 1)
            self.assertEqual(result["failed"], 0)
            self.assertEqual(sha.call_count, 2)
            self.assertEqual(sidecar2.read_text(encoding="utf-8"), f"{expected2}  {fname2}\n")
            with mock.patch.object(pixel, "http_get", side_effect=RuntimeError("network disabled")):
                self.assertGreater(pixel.read_tpf(tpf2)["n_clean"], 0)

    def test_tpf_wrong_sidecar_hash_still_fails_without_network(self):
        with tempfile.TemporaryDirectory() as td:
            raw = pathlib.Path(td) / "raw"
            raw.mkdir()
            fname = "tess2026000000000-s0001-0000000000000042-0001-s_tp.fits"
            tpf = raw / fname
            _write_synthetic_tpf(tpf, depth=0.003, t0=2.5, n_days=6.0)
            good = hashlib.sha256(tpf.read_bytes()).hexdigest()
            wrong = ("0" if good[0] != "0" else "1") + good[1:]
            sidecar = pixel.tpf_checksum_path(tpf)
            sidecar.write_text(f"{wrong}  {fname}\n", encoding="utf-8")
            before_bytes = tpf.read_bytes()
            before_sidecar = sidecar.read_text(encoding="utf-8")
            event = {
                "id": "OSO-050", "tic": 42, "sector": 1, "tc_btjd": 2.5,
                "duration_hours": 4.8, "t14_days": 0.2,
            }
            with mock.patch.object(pixel, "RAW_DIR", raw), \
                 mock.patch.object(pixel, "http_get", side_effect=AssertionError("network fallback attempted")) as http_get:
                with self.assertRaises(ValueError) as ctx:
                    pixel.read_tpf(tpf)
                self.assertIn("checksum mismatch", str(ctx.exception).lower())
                checked = pixel.check_single_event(event, n_controls=80)
            self.assertEqual(http_get.call_count, 0)
            self.assertEqual(checked["status"], "error")
            self.assertIn("checksum mismatch", checked["error"].lower())
            self.assertEqual(checked["sectors"][0]["tpf_source"], "error")
            self.assertEqual(sidecar.read_text(encoding="utf-8"), before_sidecar)
            self.assertEqual(tpf.read_bytes(), before_bytes)
            self.assertEqual(sorted(p.name for p in raw.iterdir()), [fname, sidecar.name])

    def test_readonly_cache_does_not_corrupt_and_fails_clearly(self):
        with tempfile.TemporaryDirectory() as td:
            raw = pathlib.Path(td) / "raw"
            raw.mkdir()
            fname = "tess2026000000000-s0001-0000000000000042-0001-s_tp.fits"
            tpf = raw / fname
            _write_synthetic_tpf(tpf, depth=0.003, t0=2.5, n_days=6.0)
            before_bytes = tpf.read_bytes()
            before_names = sorted(p.name for p in raw.iterdir())
            os.chmod(raw, 0o555)
            try:
                result = pixel.backfill_tpf_checksums(raw)
                self.assertFalse(result["ok"])
                self.assertEqual(result["checked"], 1)
                self.assertEqual(result["created"], 0)
                self.assertEqual(result["failed"], 1)
                self.assertIn("not writable", result["errors"][0]["error"].lower())
                with self.assertRaises(ValueError) as ctx:
                    pixel.read_tpf(tpf)
                self.assertIn("not writable", str(ctx.exception).lower())
                self.assertEqual(sorted(p.name for p in raw.iterdir()), before_names)
                self.assertEqual(tpf.read_bytes(), before_bytes)
            finally:
                os.chmod(raw, 0o755)
            self.assertEqual(sorted(p.name for p in raw.iterdir()), before_names)
            self.assertEqual(tpf.read_bytes(), before_bytes)

            result = pixel.backfill_tpf_checksums(raw)
            self.assertTrue(result["ok"])
            self.assertEqual(result["created"], 1)
            sidecar = pixel.tpf_checksum_path(tpf)
            sidecar_before = sidecar.read_bytes()
            os.chmod(raw, 0o555)
            try:
                data = pixel.read_tpf(tpf)
            finally:
                os.chmod(raw, 0o755)
            self.assertGreater(data["n_clean"], 0)
            self.assertEqual(sidecar.read_bytes(), sidecar_before)
            self.assertEqual(tpf.read_bytes(), before_bytes)

    def test_backfill_reports_missing_directory(self):
        with tempfile.TemporaryDirectory() as td:
            missing = pathlib.Path(td) / "missing"
            result = pixel.backfill_tpf_checksums(missing)
            self.assertFalse(result["ok"])
            self.assertEqual(result["checked"], 0)
            self.assertEqual(result["failed"], 1)
            self.assertIn("does not exist", result["errors"][0]["error"].lower())

    def test_concurrent_sidecar_writers_leave_one_valid_sidecar_and_no_temp_files(self):
        with tempfile.TemporaryDirectory() as td:
            raw = pathlib.Path(td) / "raw"
            raw.mkdir()
            fname = "tess2026000000000-s0001-0000000000000042-0001-s_tp.fits"
            tpf = raw / fname
            _write_synthetic_tpf(tpf, depth=0.003, t0=2.5, n_days=6.0)
            expected = hashlib.sha256(tpf.read_bytes()).hexdigest()
            sidecar = pixel.tpf_checksum_path(tpf)
            barrier = threading.Barrier(2)
            temps = []
            lock = threading.Lock()
            original_replace = pathlib.Path.replace

            def synced_replace(self, target):
                if self.name.endswith(".tmp"):
                    with lock:
                        temps.append(self)
                    barrier.wait(timeout=10)
                return original_replace(self, target)

            errors = []
            results = []

            def writer():
                try:
                    results.append(pixel.write_tpf_checksum(tpf))
                except Exception as exc:  # noqa: BLE001 - test records worker failures
                    errors.append(exc)

            with mock.patch.object(pathlib.Path, "replace", synced_replace):
                threads = [threading.Thread(target=writer) for _ in range(2)]
                for thread in threads:
                    thread.start()
                for thread in threads:
                    thread.join(timeout=10)
            self.assertEqual(errors, [])
            self.assertEqual(results, [sidecar, sidecar])
            self.assertEqual(len(temps), 2)
            self.assertEqual(len({str(path) for path in temps}), 2)
            for temp in temps:
                self.assertIn(str(os.getpid()), temp.name)
                self.assertTrue(temp.name.endswith(".tmp"))
                self.assertFalse(temp.exists())
            self.assertEqual(sidecar.read_text(encoding="utf-8"), f"{expected}  {fname}\n")
            self.assertEqual(sorted(p.name for p in raw.iterdir()), [fname, sidecar.name])
            self.assertEqual(list(raw.glob("*.tmp")), [])

    def test_write_cached_tpf_and_backfill_share_one_sidecar_writer(self):
        with tempfile.TemporaryDirectory() as td:
            raw = pathlib.Path(td) / "raw"
            fname = "tess2026000000000-s0001-0000000000000042-0001-s_tp.fits"
            fname2 = "tess2026000000000-s0001-0000000000000043-0001-s_tp.fits"
            tpf = raw / fname
            tpf2 = raw / fname2
            tpf2.parent.mkdir(parents=True)
            blob = b"synthetic binary tpf"
            second = b"second synthetic binary tpf"
            tpf2.write_bytes(second)
            with mock.patch.object(pixel, "_write_sidecar_digest", wraps=pixel._write_sidecar_digest) as writer:
                pixel._write_cached_tpf(tpf, blob)
                result = pixel.backfill_tpf_checksums(raw)
            self.assertEqual(writer.call_count, 2)
            self.assertTrue(result["ok"])
            self.assertEqual(result["created"], 1)
            self.assertEqual(result["verified"], 1)
            self.assertEqual(tpf.read_bytes(), blob)
            self.assertEqual(
                pixel.tpf_checksum_path(tpf).read_text(encoding="utf-8"),
                f"{hashlib.sha256(blob).hexdigest()}  {fname}\n",
            )
            self.assertEqual(
                pixel.tpf_checksum_path(tpf2).read_text(encoding="utf-8"),
                f"{hashlib.sha256(second).hexdigest()}  {fname2}\n",
            )
            self.assertEqual(
                sorted(p.name for p in raw.iterdir()),
                sorted([fname, fname2, f"{fname}.sha256", f"{fname2}.sha256"]),
            )

    def _run_tpf_cli(self, argv):
        out = io.StringIO()
        err = io.StringIO()
        code = 0
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = cli.main(argv)
        except SystemExit as exc:
            code = exc.code if isinstance(exc.code, int) else 1
        return code, out.getvalue(), err.getvalue()

    def test_tpf_checksums_verify_passes_on_good_cache_and_skips_absent(self):
        with tempfile.TemporaryDirectory() as td:
            raw = pathlib.Path(td) / "raw"
            raw.mkdir()
            for tic in (42, 43):
                fname = f"tess2026000000000-s0001-{tic:016d}-0001-s_tp.fits"
                tpf = raw / fname
                _write_synthetic_tpf(tpf, depth=0.003, t0=2.5, n_days=6.0)
                pixel.write_tpf_checksum(tpf)
            sidecars_before = {
                p.name: p.read_bytes() for p in raw.glob("*.sha256")
            }
            code, stdout, stderr = self._run_tpf_cli(
                ["tpf-checksums", "--verify", "--dir", str(raw), "--json"],
            )
            self.assertEqual(code, 0, stderr)
            data = json.loads(stdout)
            self.assertEqual(data["mode"], "verify")
            self.assertTrue(data["ok"])
            self.assertFalse(data["skipped"])
            self.assertEqual(data["checked"], 2)
            self.assertEqual(data["verified"], 2)
            self.assertEqual(data["created"], 0)
            self.assertEqual(data["missing"], 0)
            self.assertEqual(data["failed"], 0)
            self.assertEqual(
                {p.name: p.read_bytes() for p in raw.glob("*.sha256")},
                sidecars_before,
            )
            self.assertEqual(list(raw.glob("*.tmp")), [])

            root = pathlib.Path(__file__).resolve().parents[1]
            system_python = shutil.which("python3")
            if system_python:
                for executable_args in (
                    [system_python, "-m", "oso"],
                    [system_python, "-m", "oso", "-v"],
                ):
                    proc = subprocess.run(
                        [*executable_args, "tpf-checksums", "--verify", "--json", "--dir", str(raw)],
                        cwd=root, capture_output=True, text=True, check=False,
                    )
                    self.assertEqual(proc.returncode, 0, proc.stderr)
                    self.assertTrue(json.loads(proc.stdout)["ok"])

            not_dir = pathlib.Path(td) / "not-a-dir"
            not_dir.write_text("not a directory", encoding="utf-8")
            code, stdout, stderr = self._run_tpf_cli(
                ["tpf-checksums", "--verify", "--dir", str(not_dir), "--json"],
            )
            self.assertEqual(code, 1)
            data = json.loads(stdout)
            self.assertFalse(data["ok"])
            self.assertFalse(data["skipped"])
            self.assertEqual(data["failed"], 1)
            self.assertIn("not a directory", data["errors"][0]["error"].lower())

            missing = pathlib.Path(td) / "absent"
            code, stdout, stderr = self._run_tpf_cli(
                ["tpf-checksums", "--verify", "--dir", str(missing), "--json"],
            )
            self.assertEqual(code, 0, stderr)
            data = json.loads(stdout)
            self.assertTrue(data["ok"])
            self.assertTrue(data["skipped"])
            self.assertEqual(data["checked"], 0)
            self.assertEqual(data["created"], 0)
            self.assertFalse(missing.exists())
            code, stdout, stderr = self._run_tpf_cli(
                ["tpf-checksums", "--verify", "--dir", str(missing)],
            )
            self.assertEqual(code, 0, stderr)
            self.assertIn("skipped", stdout.lower())

    def test_tpf_checksums_verify_fails_wrong_hash_and_missing_sidecar(self):
        with tempfile.TemporaryDirectory() as td:
            raw = pathlib.Path(td) / "raw"
            raw.mkdir()
            names = [f"tess2026000000000-s0001-{tic:016d}-0001-s_tp.fits" for tic in (42, 43)]
            paths = [raw / name for name in names]
            for path in paths:
                _write_synthetic_tpf(path, depth=0.003, t0=2.5, n_days=6.0)
                pixel.write_tpf_checksum(path)
            wrong_content = f"{'0' * 64}  {names[0]}\n"
            paths[0].with_name(paths[0].name + ".sha256").write_text(wrong_content, encoding="utf-8")
            code, stdout, stderr = self._run_tpf_cli(
                ["tpf-checksums", "--verify", "--dir", str(raw), "--json"],
            )
            self.assertEqual(code, 1)
            data = json.loads(stdout)
            self.assertFalse(data["ok"])
            self.assertEqual(data["mode"], "verify")
            self.assertEqual(data["checked"], 2)
            self.assertEqual(data["verified"], 1)
            self.assertEqual(data["failed"], 1)
            self.assertEqual(data["missing"], 0)
            self.assertEqual(data["created"], 0)
            self.assertIn("checksum mismatch", data["errors"][0]["error"].lower())
            self.assertEqual(
                paths[0].with_name(paths[0].name + ".sha256").read_text(encoding="utf-8"),
                wrong_content,
            )

            pixel.write_tpf_checksum(paths[0])
            missing_sidecar = paths[1].with_name(paths[1].name + ".sha256")
            missing_sidecar.unlink()
            code, stdout, stderr = self._run_tpf_cli(
                ["tpf-checksums", "--verify", "--dir", str(raw), "--json"],
            )
            self.assertEqual(code, 1)
            data = json.loads(stdout)
            self.assertFalse(data["ok"])
            self.assertEqual(data["checked"], 2)
            self.assertEqual(data["verified"], 1)
            self.assertEqual(data["missing"], 1)
            self.assertEqual(data["failed"], 1)
            self.assertEqual(data["created"], 0)
            self.assertIn("no checksum sidecar", data["errors"][0]["error"].lower())
            self.assertFalse(missing_sidecar.exists())
            self.assertEqual(
                sorted(p.name for p in raw.iterdir()),
                sorted([names[0], names[1], f"{names[0]}.sha256"]),
            )

    def test_build_prebuild_guard_checks_tpf_cache(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node is not installed")
        root = pathlib.Path(__file__).resolve().parents[1]
        script = root / "web/tests/check-export-claims.mjs"
        with tempfile.TemporaryDirectory() as td:
            work = pathlib.Path(td)
            raw = work / "raw"
            results = work / "results"
            web = work / "web"
            for directory in (raw, results, web):
                directory.mkdir(parents=True)
            fname = "tess2026000000000-s0001-0000000000000042-0001-s_tp.fits"
            tpf = raw / fname
            _write_synthetic_tpf(tpf, depth=0.003, t0=2.5, n_days=6.0)
            sidecar = pixel.tpf_checksum_path(tpf)

            def run_guard(cache_dir):
                return subprocess.run(
                    [
                        node, str(script),
                        "--results-dir", str(results), "--web-dir", str(web),
                        "--tpf-cache-dir", str(cache_dir),
                    ],
                    cwd=root, capture_output=True, text=True, check=False,
                )

            absent = work / "absent"
            skipped = run_guard(absent)
            self.assertEqual(skipped.returncode, 0, skipped.stderr)
            self.assertIn("skipped", skipped.stdout.lower())
            self.assertIn("export claim scan passed", skipped.stdout.lower())

            missing = run_guard(raw)
            self.assertNotEqual(missing.returncode, 0)
            self.assertIn("tpf cache integrity check failed", missing.stderr.lower())
            self.assertIn("no checksum sidecar", missing.stderr.lower())
            self.assertFalse(sidecar.exists())

            pixel.write_tpf_checksum(tpf)
            good = run_guard(raw)
            self.assertEqual(good.returncode, 0, good.stderr)
            self.assertIn("tpf cache integrity check passed", good.stdout.lower())
            self.assertIn("1 cached tpf(s) verified", good.stdout.lower())

            sidecar.write_text(f"{'0' * 64}  {fname}\n", encoding="utf-8")
            wrong = run_guard(raw)
            self.assertNotEqual(wrong.returncode, 0)
            self.assertIn("tpf cache integrity check failed", wrong.stderr.lower())
            self.assertIn("checksum mismatch", wrong.stderr.lower())

    def test_multiprocess_concurrent_tpf_and_sidecar_writes_stay_valid(self):
        workspace = pathlib.Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            raw = root / "raw"
            raw.mkdir()
            source = root / "source.fits"
            source2 = root / "source2.fits"
            _write_synthetic_tpf(source, depth=0.003, t0=2.5, n_days=6.0, seed=5)
            _write_synthetic_tpf(source2, depth=0.002, t0=2.4, n_days=6.0, seed=6)
            blob = source.read_bytes()
            blob2 = source2.read_bytes()
            self.assertNotEqual(blob, blob2)
            fname = "tess2026000000000-s0001-0000000000000042-0001-s_tp.fits"
            target = raw / fname
            sidecar = pixel.tpf_checksum_path(target)

            def collect(processes):
                outputs = []
                try:
                    for process in processes:
                        out, err = process.communicate(timeout=60)
                        outputs.append((process.returncode, out.strip(), err.strip()))
                finally:
                    for process in processes:
                        if process.poll() is None:
                            process.kill()
                            process.wait()
                for returncode, out, err in outputs:
                    parsed = json.loads(out) if out else {}
                    if returncode == 0:
                        self.assertTrue(parsed.get("ok"), (returncode, out, err))
                    else:
                        self.assertIs(parsed.get("ok"), False, (returncode, out, err))
                        self.assertTrue(parsed.get("error") or err, "failed process must report a clear error")
                self.assertEqual([rc for rc, _, _ in outputs], [0] * len(outputs), outputs)

            def run_phase(name, workers):
                go = root / f"go_{name}"
                go.unlink(missing_ok=True)
                processes, readies = [], []
                try:
                    for idx, (entry, args) in enumerate(workers):
                        ready = root / f"ready_{name}_{idx}"
                        ready.unlink(missing_ok=True)
                        code = f"from tests.test_final_round import {entry}; {entry}()"
                        process = subprocess.Popen(
                            [sys.executable, "-c", code, *args, str(ready), str(go)],
                            cwd=workspace, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                        )
                        processes.append(process)
                        readies.append(ready)
                    deadline = time.time() + 30.0
                    while not all(ready.exists() for ready in readies):
                        self.assertFalse(
                            any(process.poll() is not None for process in processes),
                            f"{name} worker exited before the go barrier",
                        )
                        if time.time() > deadline:
                            self.fail(f"{name} workers did not reach the ready barrier")
                        time.sleep(0.01)
                    # All real processes are waiting at the barrier before any writes start.
                    go.write_text("go", encoding="utf-8")
                    collect(processes)
                finally:
                    for process in processes:
                        if process.poll() is None:
                            process.kill()
                            process.wait()

            run_phase("same_blob", [("_mp_write_tpf", [str(target), str(source)]) for _ in range(6)])
            expected = hashlib.sha256(blob).hexdigest()
            self.assertEqual(target.read_bytes(), blob)
            self.assertEqual(sidecar.read_text(encoding="utf-8"), f"{expected}  {fname}\n")
            self.assertEqual(sorted(p.name for p in raw.iterdir()), sorted([fname, sidecar.name]))
            self.assertEqual(list(raw.rglob("*.tmp")), [])
            self.assertEqual(pixel.verify_tpf_checksum(target), expected)
            verified = pixel.verify_tpf_checksums(raw)
            self.assertTrue(verified["ok"])
            self.assertEqual((verified["checked"], verified["verified"], verified["failed"]), (1, 1, 0))
            with mock.patch.object(pixel, "http_get", side_effect=AssertionError("network fallback")):
                data = pixel.read_tpf(target)
            self.assertGreater(data["n_clean"], 0)

            # Two writers with different payloads plus two readers run together.
            # The shared/exclusive directory lock keeps every read and the final
            # TPF plus sidecar pair consistent.
            run_phase(
                "mixed_readers",
                [
                    ("_mp_write_tpf", [str(target), str(source), "3"]),
                    ("_mp_write_tpf", [str(target), str(source2), "3"]),
                    ("_mp_read_tpf", [str(target), "8"]),
                    ("_mp_read_tpf", [str(target), "8"]),
                ],
            )
            final_blob = target.read_bytes()
            self.assertIn(final_blob, (blob, blob2))
            final_expected = hashlib.sha256(final_blob).hexdigest()
            self.assertEqual(sidecar.read_text(encoding="utf-8"), f"{final_expected}  {fname}\n")
            self.assertEqual(sorted(p.name for p in raw.iterdir()), sorted([fname, sidecar.name]))
            self.assertEqual(list(raw.rglob("*.tmp")), [])
            self.assertEqual(pixel.verify_tpf_checksum(target), final_expected)
            with mock.patch.object(pixel, "http_get", side_effect=AssertionError("network fallback")):
                data = pixel.read_tpf(target)
            self.assertGreater(data["n_clean"], 0)

    def test_tpf_read_recovers_from_crash_between_tpf_and_sidecar_rename(self):
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            raw = root / "raw"
            raw.mkdir()
            source = root / "source.fits"
            _write_synthetic_tpf(source, depth=0.003, t0=2.5, n_days=6.0, seed=7)
            blob = source.read_bytes()
            fname = "tess2026000000000-s0001-0000000000000042-0001-s_tp.fits"
            tpf = raw / fname
            with mock.patch.object(
                pixel, "_write_sidecar_digest", side_effect=RuntimeError("simulated crash after TPF rename"),
            ):
                with self.assertRaises(RuntimeError):
                    pixel._write_cached_tpf(tpf, blob)
            self.assertTrue(tpf.is_file())
            self.assertEqual(tpf.read_bytes(), blob)
            sidecar = pixel.tpf_checksum_path(tpf)
            self.assertFalse(sidecar.exists())
            self.assertEqual(sorted(p.name for p in raw.iterdir()), [fname])
            before = pixel.verify_tpf_checksums(raw)
            self.assertFalse(before["ok"])
            self.assertEqual((before["checked"], before["missing"], before["failed"]), (1, 1, 1))
            self.assertIn("no checksum sidecar", before["errors"][0]["error"].lower())
            self.assertFalse(sidecar.exists())
            expected = hashlib.sha256(blob).hexdigest()
            with mock.patch.object(pixel, "http_get", side_effect=RuntimeError("network disabled")), \
                 mock.patch.object(pixel, "_sha256_file", wraps=pixel._sha256_file) as sha:
                data = pixel.read_tpf(tpf)
            self.assertGreater(data["n_clean"], 0)
            self.assertEqual(sha.call_count, 1)
            self.assertEqual(sidecar.read_text(encoding="utf-8"), f"{expected}  {fname}\n")
            after = pixel.verify_tpf_checksums(raw)
            self.assertTrue(after["ok"])
            self.assertEqual((after["checked"], after["verified"], after["missing"], after["failed"]), (1, 1, 0, 0))
            self.assertEqual(sorted(p.name for p in raw.iterdir()), sorted([fname, sidecar.name]))
            self.assertEqual(list(raw.glob("*.tmp")), [])

            # A crash on overwrite removes the old sidecar before the TPF rename,
            # so the next read backfills the new TPF instead of hitting a stale hash.
            source2 = root / "source2.fits"
            _write_synthetic_tpf(source2, depth=0.002, t0=2.4, n_days=6.0, seed=8)
            blob2 = source2.read_bytes()
            self.assertNotEqual(blob2, blob)
            with mock.patch.object(
                pixel, "_write_sidecar_digest", side_effect=RuntimeError("simulated crash on overwrite"),
            ):
                with self.assertRaises(RuntimeError):
                    pixel._write_cached_tpf(tpf, blob2)
            self.assertEqual(tpf.read_bytes(), blob2)
            self.assertFalse(sidecar.exists())
            before_overwrite = pixel.verify_tpf_checksums(raw)
            self.assertFalse(before_overwrite["ok"])
            self.assertEqual(
                (before_overwrite["checked"], before_overwrite["missing"], before_overwrite["failed"]),
                (1, 1, 1),
            )
            self.assertIn("no checksum sidecar", before_overwrite["errors"][0]["error"].lower())
            expected2 = hashlib.sha256(blob2).hexdigest()
            with mock.patch.object(pixel, "http_get", side_effect=RuntimeError("network disabled")):
                data2 = pixel.read_tpf(tpf)
            self.assertGreater(data2["n_clean"], 0)
            self.assertEqual(sidecar.read_text(encoding="utf-8"), f"{expected2}  {fname}\n")
            after_overwrite = pixel.verify_tpf_checksums(raw)
            self.assertTrue(after_overwrite["ok"])
            self.assertEqual(
                (after_overwrite["checked"], after_overwrite["verified"], after_overwrite["missing"], after_overwrite["failed"]),
                (1, 1, 0, 0),
            )
            self.assertEqual(sorted(p.name for p in raw.iterdir()), sorted([fname, sidecar.name]))
            self.assertEqual(list(raw.glob("*.tmp")), [])

    def test_processed_lightcurve_save_and_read_share_sidecar_writer_and_backfill_once(self):
        with tempfile.TemporaryDirectory() as td:
            cache = pathlib.Path(td) / "cache"
            proc_dir = cache / "proc"
            proc = _synthetic_proc(tag=11)
            with mock.patch.object(config, "CACHE_DIR", cache), \
                 mock.patch.object(tpf_cache, "write_sidecar_digest", wraps=tpf_cache.write_sidecar_digest) as writer:
                tess._save_proc_cache(42, 5, proc)
            path = proc_dir / "tic_42_s5.npz"
            sidecar = tpf_cache.proc_checksum_path(path)
            self.assertEqual(writer.call_count, 1)
            self.assertTrue(path.is_file())
            expected = hashlib.sha256(path.read_bytes()).hexdigest()
            self.assertEqual(sidecar.read_text(encoding="utf-8"), f"{expected}  {path.name}\n")
            self.assertEqual(sorted(p.name for p in proc_dir.iterdir()), sorted([path.name, sidecar.name]))
            self.assertEqual(list(proc_dir.glob("*.tmp")), [])
            with mock.patch.object(config, "CACHE_DIR", cache), \
                 mock.patch.object(tpf_cache, "sha256_file", wraps=tpf_cache.sha256_file) as sha:
                loaded = tess._load_proc_cache(42, 5)
            self.assertEqual(loaded["n_clean"], proc["n_clean"])
            self.assertEqual(sha.call_count, 1)
            self.assertEqual(loaded["meta"], {"tic": 42, "sector": 5})

            sidecar.unlink()
            with mock.patch.object(config, "CACHE_DIR", cache), \
                 mock.patch.object(tpf_cache, "sha256_file", wraps=tpf_cache.sha256_file) as sha, \
                 mock.patch.object(tpf_cache, "write_sidecar_digest", wraps=tpf_cache.write_sidecar_digest) as writer:
                recovered = tess._load_proc_cache(42, 5)
                again = tess._load_proc_cache(42, 5)
            self.assertEqual(recovered["n_clean"], proc["n_clean"])
            self.assertEqual(again["n_clean"], proc["n_clean"])
            self.assertEqual(writer.call_count, 1)
            self.assertEqual(sha.call_count, 2)
            self.assertEqual(sidecar.read_text(encoding="utf-8"), f"{expected}  {path.name}\n")
            self.assertEqual(list(proc_dir.glob("*.tmp")), [])

            sidecar.unlink()
            with mock.patch.object(tpf_cache, "write_sidecar_digest", wraps=tpf_cache.write_sidecar_digest) as writer:
                sector = longsearch._load_sector(path)
                sector_again = longsearch._load_sector(path)
            self.assertGreater(len(sector["t"]), 100)
            self.assertGreater(len(sector_again["t"]), 100)
            self.assertEqual(writer.call_count, 1)
            self.assertEqual(sidecar.read_text(encoding="utf-8"), f"{expected}  {path.name}\n")
            result = tpf_cache.verify_proc_checksums(proc_dir)
            self.assertTrue(result["ok"])
            self.assertEqual((result["checked"], result["verified"], result["failed"]), (1, 1, 0))

    def test_processed_lightcurve_sidecar_failure_recovers_on_read(self):
        with tempfile.TemporaryDirectory() as td:
            cache = pathlib.Path(td) / "cache"
            proc_dir = cache / "proc"
            with mock.patch.object(config, "CACHE_DIR", cache), \
                 mock.patch.object(tpf_cache, "write_sidecar_digest", side_effect=RuntimeError("simulated crash after rename")):
                tess._save_proc_cache(43, 6, _synthetic_proc(tag=12))
            path = proc_dir / "tic_43_s6.npz"
            sidecar = tpf_cache.proc_checksum_path(path)
            self.assertTrue(path.is_file())
            self.assertFalse(sidecar.exists())
            self.assertEqual(sorted(p.name for p in proc_dir.iterdir()), [path.name])
            self.assertEqual(list(proc_dir.glob("*.tmp")), [])
            before = tpf_cache.verify_proc_checksums(proc_dir)
            self.assertFalse(before["ok"])
            self.assertEqual((before["checked"], before["missing"], before["failed"]), (1, 1, 1))
            self.assertFalse(sidecar.exists())
            with mock.patch.object(config, "CACHE_DIR", cache), \
                 mock.patch.object(tpf_cache, "sha256_file", wraps=tpf_cache.sha256_file) as sha:
                loaded = tess._load_proc_cache(43, 6)
            self.assertEqual(loaded["n_clean"], 240)
            self.assertEqual(sha.call_count, 1)
            self.assertTrue(sidecar.is_file())
            after = tpf_cache.verify_proc_checksums(proc_dir)
            self.assertTrue(after["ok"])
            self.assertEqual((after["checked"], after["verified"], after["missing"], after["failed"]), (1, 1, 0, 0))

    def test_processed_lightcurve_wrong_hash_fails_without_network_fallback(self):
        with tempfile.TemporaryDirectory() as td:
            cache = pathlib.Path(td) / "cache"
            proc_dir = cache / "proc"
            with mock.patch.object(config, "CACHE_DIR", cache):
                tess._save_proc_cache(44, 7, _synthetic_proc(tag=13))
            path = proc_dir / "tic_44_s7.npz"
            sidecar = tpf_cache.proc_checksum_path(path)
            good = hashlib.sha256(path.read_bytes()).hexdigest()
            wrong = ("0" if good[0] != "0" else "1") + good[1:]
            sidecar.write_text(f"{wrong}  {path.name}\n", encoding="utf-8")
            before_bytes = path.read_bytes()
            before_sidecar = sidecar.read_text(encoding="utf-8")
            product = {
                "sector": 7,
                "filename": "tess2026000000000-s0007-0000000000000044-0001-s_lc.fits",
            }
            with mock.patch.object(config, "CACHE_DIR", cache):
                with self.assertRaises(ValueError) as ctx:
                    tess._load_proc_cache(44, 7)
                self.assertIn("checksum mismatch", str(ctx.exception).lower())
                with self.assertRaises(ValueError) as long_ctx:
                    longsearch._load_sector(path)
                self.assertIn("checksum mismatch", str(long_ctx.exception).lower())
                with mock.patch.object(tess, "list_tid_products", return_value=[product]), \
                     mock.patch.object(tess, "download_lc", side_effect=AssertionError("download fallback attempted")) as download_lc, \
                     mock.patch.object(tess, "http_get", side_effect=AssertionError("network fallback attempted")) as http_get:
                    out = tess.get_tic_lightcurves(44, config.SurveyConfig(), sectors=[7], max_sectors=1)
            self.assertEqual(http_get.call_count, 0)
            self.assertEqual(download_lc.call_count, 0)
            self.assertEqual(out["processed"], [])
            self.assertTrue(any("checksum mismatch" in err.lower() for err in out["errors"]), out["errors"])
            self.assertEqual(sidecar.read_text(encoding="utf-8"), before_sidecar)
            self.assertEqual(path.read_bytes(), before_bytes)

            sidecar.unlink()
            before_names = sorted(p.name for p in proc_dir.iterdir())
            os.chmod(proc_dir, 0o555)
            try:
                with mock.patch.object(config, "CACHE_DIR", cache):
                    with self.assertRaises(ValueError) as ro_ctx:
                        tess._load_proc_cache(44, 7)
                self.assertIn("not writable", str(ro_ctx.exception).lower())
                self.assertFalse(sidecar.exists())
                self.assertEqual(sorted(p.name for p in proc_dir.iterdir()), before_names)
            finally:
                os.chmod(proc_dir, 0o755)
            with mock.patch.object(config, "CACHE_DIR", cache):
                loaded = tess._load_proc_cache(44, 7)
            self.assertEqual(loaded["n_clean"], 240)
            self.assertTrue(sidecar.is_file())

            corrupt = proc_dir / "tic_44_s10.npz"
            corrupt.write_bytes(b"not an npz file")
            tpf_cache.write_proc_checksum(corrupt)
            product10 = {
                "sector": 10,
                "filename": "tess2026000000000-s0010-0000000000000044-0001-s_lc.fits",
            }
            with mock.patch.object(config, "CACHE_DIR", cache):
                with self.assertRaises(ValueError) as unreadable_ctx:
                    tess._load_proc_cache(44, 10)
                self.assertIn("unreadable", str(unreadable_ctx.exception).lower())
                with mock.patch.object(tess, "list_tid_products", return_value=[product10]), \
                     mock.patch.object(tess, "download_lc", side_effect=AssertionError("download fallback attempted")) as download_lc:
                    out10 = tess.get_tic_lightcurves(44, config.SurveyConfig(), sectors=[10], max_sectors=1)
            self.assertEqual(download_lc.call_count, 0)
            self.assertEqual(out10["processed"], [])
            self.assertTrue(any("unreadable" in err.lower() for err in out10["errors"]), out10["errors"])

    def test_checksum_command_verifies_tpf_and_processed_lightcurve_caches(self):
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            raw = root / "raw"
            raw.mkdir()
            fname = "tess2026000000000-s0001-0000000000000042-0001-s_tp.fits"
            tpf = raw / fname
            _write_synthetic_tpf(tpf, depth=0.003, t0=2.5, n_days=6.0)
            pixel.write_tpf_checksum(tpf)
            with mock.patch.object(config, "CACHE_DIR", root):
                tess._save_proc_cache(45, 8, _synthetic_proc(tag=14))
            proc_dir = root / "proc"
            proc_path = proc_dir / "tic_45_s8.npz"
            proc_sidecar = tpf_cache.proc_checksum_path(proc_path)
            absent_defaults = root / "absent-caches"
            default_patches = [
                mock.patch.object(tpf_cache, "DEFAULT_DIR", raw),
                mock.patch.object(tpf_cache, "DEFAULT_PROC_DIR", proc_dir),
                mock.patch.object(tpf_cache, "DEFAULT_CATALOG_DIR", absent_defaults / "catalogs"),
                mock.patch.object(tpf_cache, "DEFAULT_GAIA_NEIGHBORS_DIR", absent_defaults / "gaia_neighbors"),
                mock.patch.object(tpf_cache, "DEFAULT_GAIA_VARIABILITY_DIR", absent_defaults / "gaia_variability"),
                mock.patch.object(tpf_cache, "DEFAULT_EXT_DIR", absent_defaults / "ext"),
                mock.patch.object(tpf_cache, "DEFAULT_EXT_SECTORS_DIR", absent_defaults / "ext" / "sectors"),
                mock.patch.object(tpf_cache, "DEFAULT_SURVEY_DIR", absent_defaults / "survey"),
                mock.patch.object(tpf_cache, "DEFAULT_VET_DIR", absent_defaults / "vet"),
            ]
            with contextlib.ExitStack() as stack:
                for patch in default_patches:
                    stack.enter_context(patch)
                code, stdout, stderr = self._run_tpf_cli(["tpf-checksums", "--verify", "--json"])
                self.assertEqual(code, 0, stderr)
                data = json.loads(stdout)
                self.assertEqual(data["kind"], "all")
                self.assertTrue(data["ok"])
                self.assertFalse(data["skipped"])
                self.assertEqual((data["checked"], data["verified"], data["missing"], data["failed"]), (2, 2, 0, 0))
                self.assertEqual(data["caches"]["tpf"]["checked"], 1)
                self.assertEqual(data["caches"]["tpf"]["verified"], 1)
                self.assertEqual(data["caches"]["proc"]["checked"], 1)
                self.assertEqual(data["caches"]["proc"]["verified"], 1)

                code, stdout, stderr = self._run_tpf_cli(
                    ["tpf-checksums", "--verify", "--json", "--dir", str(proc_dir)],
                )
                self.assertEqual(code, 0, stderr)
                data = json.loads(stdout)
                self.assertEqual(data["kind"], "proc")
                self.assertEqual((data["checked"], data["verified"], data["failed"]), (1, 1, 0))

                proc_sidecar.write_text(f"{'0' * 64}  {proc_path.name}\n", encoding="utf-8")
                code, stdout, stderr = self._run_tpf_cli(["tpf-checksums", "--verify", "--json"])
                self.assertEqual(code, 1)
                data = json.loads(stdout)
                self.assertFalse(data["ok"])
                self.assertTrue(data["caches"]["tpf"]["ok"])
                self.assertEqual(data["caches"]["proc"]["failed"], 1)
                self.assertEqual(data["errors"][0]["cache"], "proc")
                self.assertIn("checksum mismatch", data["errors"][0]["error"].lower())
                self.assertEqual(
                    proc_sidecar.read_text(encoding="utf-8"), f"{'0' * 64}  {proc_path.name}\n",
                )

                proc_sidecar.unlink()
                code, stdout, stderr = self._run_tpf_cli(["tpf-checksums", "--verify", "--json"])
                self.assertEqual(code, 1)
                data = json.loads(stdout)
                self.assertEqual(data["caches"]["proc"]["missing"], 1)
                self.assertFalse(proc_sidecar.exists())

                tpf_cache.write_proc_checksum(proc_path)
                missing = root / "absent"
                with contextlib.ExitStack() as stack:
                    stack.enter_context(mock.patch.object(tpf_cache, "DEFAULT_DIR", missing))
                    stack.enter_context(mock.patch.object(tpf_cache, "DEFAULT_PROC_DIR", missing / "proc"))
                    stack.enter_context(mock.patch.object(tpf_cache, "DEFAULT_CATALOG_DIR", missing / "catalogs"))
                    stack.enter_context(mock.patch.object(tpf_cache, "DEFAULT_GAIA_NEIGHBORS_DIR", missing / "gaia_neighbors"))
                    stack.enter_context(mock.patch.object(tpf_cache, "DEFAULT_GAIA_VARIABILITY_DIR", missing / "gaia_variability"))
                    stack.enter_context(mock.patch.object(tpf_cache, "DEFAULT_EXT_DIR", missing / "ext"))
                    stack.enter_context(mock.patch.object(tpf_cache, "DEFAULT_EXT_SECTORS_DIR", missing / "ext" / "sectors"))
                    stack.enter_context(mock.patch.object(tpf_cache, "DEFAULT_SURVEY_DIR", missing / "survey"))
                    stack.enter_context(mock.patch.object(tpf_cache, "DEFAULT_VET_DIR", missing / "vet"))
                    code, stdout, stderr = self._run_tpf_cli(["tpf-checksums", "--verify", "--json"])
                    self.assertEqual(code, 0, stderr)
                    data = json.loads(stdout)
                    self.assertTrue(data["ok"])
                    self.assertTrue(data["skipped"])
                    self.assertEqual(data["checked"], 0)
                    self.assertFalse(missing.exists())

            root_repo = pathlib.Path(__file__).resolve().parents[1]
            system_python = shutil.which("python3")
            if system_python:
                proc = subprocess.run(
                    [system_python, "-m", "oso", "tpf-checksums", "--verify", "--json", "--dir", str(proc_dir)],
                    cwd=root_repo, capture_output=True, text=True, check=False,
                )
                self.assertEqual(proc.returncode, 0, proc.stderr)
                proc_data = json.loads(proc.stdout)
                self.assertEqual(proc_data["kind"], "proc")
                self.assertEqual((proc_data["checked"], proc_data["verified"]), (1, 1))

    def test_build_prebuild_guard_checks_processed_lightcurve_cache(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node is not installed")
        root = pathlib.Path(__file__).resolve().parents[1]
        script = root / "web/tests/check-export-claims.mjs"
        with tempfile.TemporaryDirectory() as td:
            work = pathlib.Path(td)
            cache = work / "cache"
            results = work / "results"
            web = work / "web"
            for directory in (cache, results, web):
                directory.mkdir(parents=True)
            with mock.patch.object(config, "CACHE_DIR", cache):
                tess._save_proc_cache(46, 9, _synthetic_proc(tag=15))
            proc_dir = cache / "proc"
            path = proc_dir / "tic_46_s9.npz"
            sidecar = tpf_cache.proc_checksum_path(path)

            def run_guard(cache_dir):
                return subprocess.run(
                    [
                        node, str(script),
                        "--results-dir", str(results), "--web-dir", str(web),
                        "--proc-cache-dir", str(cache_dir),
                    ],
                    cwd=root, capture_output=True, text=True, check=False,
                )

            absent = work / "absent"
            skipped = run_guard(absent)
            self.assertEqual(skipped.returncode, 0, skipped.stderr)
            self.assertIn("skipped", skipped.stdout.lower())
            self.assertIn("export claim scan passed", skipped.stdout.lower())

            sidecar.unlink()
            missing = run_guard(proc_dir)
            self.assertNotEqual(missing.returncode, 0)
            self.assertIn("light-curve cache integrity check failed", missing.stderr.lower())
            self.assertIn("no checksum sidecar", missing.stderr.lower())
            self.assertFalse(sidecar.exists())

            tpf_cache.write_proc_checksum(path)
            good = run_guard(proc_dir)
            self.assertEqual(good.returncode, 0, good.stderr)
            self.assertIn("light-curve cache integrity check passed", good.stdout.lower())
            self.assertIn("1 cached light curve(s) verified", good.stdout.lower())

            sidecar.write_text(f"{'0' * 64}  {path.name}\n", encoding="utf-8")
            wrong = run_guard(proc_dir)
            self.assertNotEqual(wrong.returncode, 0)
            self.assertIn("light-curve cache integrity check failed", wrong.stderr.lower())
            self.assertIn("checksum mismatch", wrong.stderr.lower())

    def test_served_single_transit_fixture_is_labeled_guarded_and_scanned(self):
        fixture_path = (
            pathlib.Path(__file__).resolve().parents[1]
            / "web" / "public" / "fixtures" / "single_transit" / "review_queue.json"
        )
        fixture = json.loads(fixture_path.read_text(encoding="utf-8"))
        self.assertIs(fixture["fixture"]["canonical_queue"], False)
        self.assertIsNone(fixture["source_secondlook_sha256"])
        self.assertEqual(fixture["source_payload"], "fixture:canonical_oso045_records")
        root = pathlib.Path(__file__).resolve().parents[1]
        for name, digest in fixture["fixture"]["source_sha256"].items():
            self.assertEqual(
                hashlib.sha256((root / "results" / name).read_bytes()).hexdigest(), digest, name,
            )
        generator = root / "tests" / "fixtures" / "build_single_transit_fixture.py"
        rebuilt = subprocess.run(
            [sys.executable, str(generator), "--check"], capture_output=True, text=True, check=False,
        )
        self.assertEqual(rebuilt.returncode, 0, rebuilt.stderr)
        self.assertEqual(fixture["counts"]["n_entries"], 1)
        self.assertEqual(fixture["counts"]["n_single_transit_candidates"], 1)
        self.assertEqual(fixture["counts"]["n_planet_confirmations"], 0)
        entry = fixture["entries"][0]
        self.assertEqual(entry["key"], "OSO-045-32-2183.132")
        self.assertEqual(entry["tic"], 78055898)
        self.assertEqual(entry["sector"], 32)
        self.assertEqual(entry["pixel_check"]["verdict"], "on_target")
        self.assertEqual(entry["pixel_check"]["tpf_source"], "cache")
        self.assertEqual(
            entry["pixel_check"]["tpf_file"],
            "tess2020324010417-s0032-0000000078055898-0200-s_tp.fits",
        )
        self.assertIs(entry["promoted"], False)
        self.assertIs(entry["planet_confirmation"], False)
        self.assertEqual(integrity.find_confirmation_claims(fixture), [])
        served = integrity.served_fixture_exports()
        self.assertIn(fixture_path.resolve(), [path.resolve() for path in served])
        self.assertEqual(integrity.scan_export_claims(extra_paths=served), [])
        rows = list(csv.DictReader(io.StringIO(reviewqueue.entries_csv_text(fixture))))
        self.assertEqual(rows[0]["pixel_verdict"], "on_target")
        self.assertIn("tess2020324010417-s0032-0000000078055898-0200-s_tp.fits", rows[0]["pixel_check_json"])
        with tempfile.TemporaryDirectory() as td:
            bad = pathlib.Path(td) / "review_queue.json"
            bad.write_text(json.dumps({**fixture, "note": "Planet confirmed"}), encoding="utf-8")
            issues = integrity.scan_export_claims(extra_paths=[bad])
            self.assertTrue(any("positive confirmation claim" in issue for issue in issues), issues)


class TestGuardedTriage(unittest.TestCase):
    def test_each_status_never_changes_pixel_verdict_or_confirmation(self):
        queue = _queue_fixture()
        key = queue["entries"][0]["key"]
        for status in triage.ALLOWED_STATUSES:
            state = triage.set_status(triage.default_state(), key, status)
            exported = triage.build_export(queue, state, generated_at="2027-01-02T12:00:00Z")
            row = exported["entries"][0]
            self.assertEqual(row["status"], status)
            self.assertEqual(row["pixel_verdict"], "on_target")
            self.assertEqual(row["pixel_tpf_source"], "cache")
            self.assertIs(row["promoted"], False)
            self.assertIs(row["planet_confirmation"], False)
            self.assertIs(row["pixel_planet_confirmation"], False)
            self.assertEqual(row["confirmation_status"], "not_a_planet_confirmation")
            self.assertEqual(exported["counts"]["n_planet_confirmations"], 0)
            self.assertEqual(exported["counts"][f"n_{status}"], 1)
            self.assertEqual(integrity.find_confirmation_claims(exported), [])
        with self.assertRaises(ValueError):
            triage.set_status(triage.default_state(), key, "confirmed")

    def test_cleared_note_and_claim_note_and_injected_verdict_ignored(self):
        queue = _queue_fixture()
        key = queue["entries"][0]["key"]
        state = triage.set_note(triage.default_state(), key, "Follow up with imaging", now="t1")
        exported = triage.build_export(queue, state, generated_at="2027-01-02T12:00:00Z")
        self.assertEqual(exported["entries"][0]["note"], "Follow up with imaging")
        state = triage.set_note(state, key, "   ", now="t2")
        exported = triage.build_export(queue, state, generated_at="2027-01-02T12:00:00Z")
        self.assertEqual(exported["entries"][0]["note"], "")
        self.assertEqual(exported["entries"][0]["pixel_verdict"], "on_target")
        for claim in (
            "This is a confirmed planet", "We confirm a planet",
            "This is confirmation of a planet", "No doubt: this is a planet confirmation",
            "No reason to doubt that this is a planet confirmation",
        ):
            claim_state = triage.set_note(triage.default_state(), key, claim)
            self.assertEqual(claim_state["entries"][key]["note"], "", claim)
        self.assertFalse(integrity.text_has_confirmation_claim("not a planet confirmation"))
        self.assertFalse(integrity.text_has_confirmation_claim("Triage never confirms a planet."))
        # Hostile state fields cannot change the pixel verdict or add confirmation flags.
        hostile = {
            "schema_version": 1,
            "entries": {
                key: {
                    "status": "follow_up",
                    "note": "Follow up",
                    "updated_at": "Planet confirmed",
                    "pixel_verdict": "off_target",
                    "pixel_check": {"verdict": "off_target", "planet_confirmation": True},
                    "promoted": True,
                    "planet_confirmation": True,
                },
                "Planet confirmed-key": {"status": "follow_up", "note": "Planet confirmed"},
            },
        }
        clean = triage.sanitize_state(hostile)
        self.assertNotIn("Planet confirmed-key", clean["entries"])
        self.assertIsNone(clean["entries"][key]["updated_at"])
        exported = triage.build_export(queue, hostile, generated_at="2027-01-02T12:00:00Z")
        row = exported["entries"][0]
        self.assertEqual(row["pixel_verdict"], "on_target")
        self.assertIs(row["promoted"], False)
        self.assertIs(row["planet_confirmation"], False)
        self.assertEqual(integrity.find_confirmation_claims(exported), [])
        hostile_queue = {
            "generated_at": "Planet confirmed",
            "entries": [{
                "key": key, "id": "Planet confirmed", "sector": "Planet confirmed",
                "pixel_check": {
                    "verdict": "on_target",
                    "status": "No doubt: this is a planet confirmation",
                    "tpf_source": "Planet confirmed",
                    "tpf_file": "Planet confirmed",
                    "amplitude_ppm": "Planet confirmed",
                },
            }],
        }
        hostile_export = triage.build_export(
            hostile_queue, triage.default_state(), generated_at="2027-01-02T12:00:00Z",
        )
        hostile_row = hostile_export["entries"][0]
        self.assertEqual(hostile_row["id"], "review-target")
        self.assertEqual(hostile_row["pixel_status"], "guarded")
        self.assertIsNone(hostile_row["pixel_tpf_source"])
        self.assertIsNone(hostile_row["pixel_tpf_file"])
        self.assertIsNone(hostile_row["pixel_amplitude_ppm"])
        self.assertIsNone(hostile_row["sector"])
        self.assertIsNone(hostile_export["source_queue_generated_at"])
        self.assertEqual(hostile_row["pixel_verdict"], "on_target")
        self.assertEqual(integrity.find_confirmation_claims(hostile_export), [])

    def test_triage_csv_formula_safe_and_cli_exports_guarded_json_csv(self):
        queue = _queue_fixture()
        key = queue["entries"][0]["key"]
        formula = '=HYPERLINK("http://example.invalid","x")'
        state = triage.set_note(triage.default_state(), key, formula, now="t1")
        exported = triage.build_export(queue, state, generated_at="2027-01-02T12:00:00Z")
        csv_text = triage.csv_text(exported)
        rows = list(csv.DictReader(io.StringIO(csv_text)))
        self.assertEqual(rows[0]["note"], "'" + formula)
        for row in rows:
            for value in row.values():
                self.assertFalse(value[:1] in ("=", "+", "-", "@", "\t", "\r", "\n"),
                                 f"formula-leading cell {value!r}")
        self.assertEqual(integrity._scan_csv_text(csv_text, "review_triage.csv"), [])
        self.assertEqual(triage.csv_safe("-1"), "'-1")
        self.assertEqual(triage.csv_safe(" =2+2"), "' =2+2")
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            queue_path = root / "review_queue.json"
            queue_path.write_text(json.dumps(queue), encoding="utf-8")
            state_path = root / "review_triage.json"
            out_json, out_csv = root / "triage.json", root / "triage.csv"
            with contextlib.redirect_stderr(io.StringIO()), \
                 mock.patch.object(cli.logging, "basicConfig"):
                code = cli.main([
                    "triage", "--queue", str(queue_path), "--state", str(state_path),
                    "--key", key, "--status", "needs_data", "--note", "Check neighbours",
                    "--export-json", str(out_json), "--export-csv", str(out_csv),
                ])
            self.assertEqual(code, 0)
            exported = json.loads(out_json.read_text())
            self.assertEqual(exported["entries"][0]["status"], "needs_data")
            self.assertEqual(exported["entries"][0]["note"], "Check neighbours")
            self.assertEqual(exported["entries"][0]["pixel_verdict"], "on_target")
            self.assertEqual(exported["counts"]["n_planet_confirmations"], 0)
            self.assertEqual(integrity.find_confirmation_claims(exported), [])
            with mock.patch.object(cli.logging, "basicConfig"):
                code = cli.main([
                    "triage", "--queue", str(queue_path), "--state", str(state_path),
                    "--key", key, "--clear-note", "--export-json", str(out_json),
                    "--export-csv", str(out_csv),
                ])
            self.assertEqual(code, 0)
            exported = json.loads(out_json.read_text())
            self.assertEqual(exported["entries"][0]["note"], "")
            self.assertEqual(exported["entries"][0]["status"], "needs_data")
            csv_rows = list(csv.DictReader(io.StringIO(out_csv.read_text())))
            self.assertEqual(csv_rows[0]["note"], "")
            self.assertEqual(csv_rows[0]["pixel_verdict"], "on_target")
            # Status/note updates require --key instead of silently exiting 0.
            with mock.patch.object(cli.logging, "basicConfig"), \
                 self.assertRaises(SystemExit) as missing_key:
                cli.main([
                    "triage", "--queue", str(queue_path), "--state", str(state_path),
                    "--status", "follow_up",
                ])
            self.assertIn("--key is required", str(missing_key.exception))


class TestIntegrityAndManifest(unittest.TestCase):
    def test_canonical_integrity_and_manifest_checks_pass(self):
        report = integrity.run_checks()
        self.assertTrue(report["ok"], report["errors"])
        self.assertEqual(set(report["checks"]), {
            "random_sector_draw", "pointers_and_history", "provenance_manifest", "export_claims",
            "evidence_packets",
        })
        ok, issues, info = manifest.verify_manifest()
        self.assertTrue(ok, issues)
        self.assertEqual(info["n_files"], len(info["files"]))
        self.assertIn("review_queue.json", [row["name"] for row in info["files"]])
        self.assertIn("run_history.json", [row["name"] for row in info["files"]])

    def test_manifest_hash_changes_when_payload_changes_and_missing_file_is_clear(self):
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            results, web = root / "results", root / "web"
            results.mkdir()
            web.mkdir()
            (results / "summary.json").write_text('{"v": 1}', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "longsearch.json"):
                manifest.build_manifest(results, names=["summary.json", "longsearch.json"])
            (results / "longsearch.json").write_text('{"counts": {}}', encoding="utf-8")
            names = ["summary.json", "longsearch.json"]
            first = manifest.write_manifest(results, web, generated_at="2027-01-02T00:00:00Z", names=names)
            self.assertTrue((results / "manifest.json").is_file())
            self.assertTrue((web / "manifest.json").is_file())
            # Default verification enforces the full shared-payload set; a subset alone fails.
            subset_ok, subset_issues, _ = manifest.verify_manifest(results, web)
            self.assertFalse(subset_ok)
            self.assertTrue(any("missing shared payload" in issue for issue in subset_issues))
            ok, issues, _ = manifest.verify_manifest(results, web, names=names)
            self.assertTrue(ok, issues)
            (results / "summary.json").write_text('{"v": 2}', encoding="utf-8")
            second = manifest.build_manifest(results, names=["summary.json", "longsearch.json"])
            self.assertNotEqual(first["bundle_sha256"], second["bundle_sha256"])
            stale, issues, _ = manifest.verify_manifest(results, web, names=names)
            self.assertFalse(stale)
            self.assertTrue(any("summary.json" in issue for issue in issues))
            manifest.write_manifest(results, web, generated_at="2027-01-02T00:01:00Z", names=names)
            ok, issues, _ = manifest.verify_manifest(results, web, names=names)
            self.assertTrue(ok, issues)
            # A malformed or duplicate manifest row fails clearly instead of crashing.
            raw_manifest = json.loads((results / "manifest.json").read_text())
            raw_manifest["files"][0]["bytes"] = "not-a-number"
            bad_text = json.dumps(raw_manifest, indent=1) + "\n"
            (results / "manifest.json").write_text(bad_text, encoding="utf-8")
            (web / "manifest.json").write_text(bad_text, encoding="utf-8")
            bad_ok, bad_issues, _ = manifest.verify_manifest(results, web, names=names)
            self.assertFalse(bad_ok)
            self.assertTrue(any("malformed" in issue for issue in bad_issues), bad_issues)
            raw_manifest = json.loads((results / "manifest.json").read_text())
            raw_manifest["files"][0]["bytes"] = 7
            raw_manifest["files"][1] = dict(raw_manifest["files"][0])
            dup_text = json.dumps(raw_manifest, indent=1) + "\n"
            (results / "manifest.json").write_text(dup_text, encoding="utf-8")
            (web / "manifest.json").write_text(dup_text, encoding="utf-8")
            dup_ok, dup_issues, _ = manifest.verify_manifest(results, web, names=names)
            self.assertFalse(dup_ok)
            self.assertTrue(any("duplicate" in issue for issue in dup_issues), dup_issues)
            manifest.write_manifest(results, web, generated_at="2027-01-02T00:01:00Z", names=names)
            (results / "longsearch.json").unlink()
            missing_ok, missing_issues, _ = manifest.verify_manifest(results, web, names=names)
            self.assertFalse(missing_ok)
            self.assertTrue(any("longsearch.json" in issue for issue in missing_issues))
            with self.assertRaisesRegex(ValueError, "longsearch.json"):
                manifest.build_manifest(results, names=["summary.json", "longsearch.json"])

    def test_pointer_history_both_copies_and_tamper_detection(self):
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            results, web = root / "results", root / "web"
            names = ["summary.json", "run_history.json"]
            payloads.write_pair_atomic(
                results / "summary.json", web / "summary.json", '{"v": 1}',
            )
            raw = (results / "summary.json").read_bytes()
            history = {
                "schema_version": 1,
                "generated_at": "2027-01-02T00:00:00Z",
                "runs": [{
                    "schema_version": 1,
                    "recorded_at": "2027-01-02T00:00:00Z",
                    "ranking": [],
                    "counts": {},
                    "payload_hashes": {
                        "summary.json": {
                            "sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw),
                        },
                    },
                }],
            }
            payloads.write_pair_atomic(
                results / "run_history.json", web / "run_history.json", json.dumps(history),
            )
            self.assertEqual(integrity.check_pointers_and_history(results, web, names), [])
            # Web-only tamper is caught.
            saved = (web / "summary.json").read_bytes()
            (web / "summary.json").write_bytes(saved + b" ")
            bad_web = integrity.check_pointers_and_history(results, web, names)
            self.assertTrue(bad_web)
            self.assertTrue(any("differs" in issue or "differ" in issue for issue in bad_web), bad_web)
            (web / "summary.json").write_bytes(saved)
            self.assertEqual(integrity.check_pointers_and_history(results, web, names), [])
            # A payload change without a new history snapshot is caught.
            payloads.write_pair_atomic(
                results / "summary.json", web / "summary.json", '{"v": 2}',
            )
            stale = integrity.check_pointers_and_history(results, web, names)
            self.assertTrue(any("newest history snapshot" in issue for issue in stale), stale)

    def test_draw_reproduces_and_tampered_draw_fails(self):
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            source = json.loads((config.RESULTS_DIR / "secondlook.json").read_text())
            draw = json.loads(json.dumps(source["extended_validation"]["grid"]["sector_draw"]))
            second = {"generated_at": "2027-01-02T00:00:00Z", "extended_validation": {"grid": {
                "sector_draw": draw,
            }}}
            (root / "secondlook.json").write_text(json.dumps(second), encoding="utf-8")
            history = {"runs": [{"extended_sector_draw": {
                "seed": draw["seed"], "drawn_keys": draw["drawn_keys"],
                "population_sha256": draw["population_sha256"],
                "requested_random_sectors": draw["requested_random_sectors"],
            }}]}
            (root / "run_history.json").write_text(json.dumps(history), encoding="utf-8")
            self.assertEqual(integrity.check_sector_draw(root), [])
            bad = json.loads(json.dumps(second))
            bad["extended_validation"]["grid"]["sector_draw"]["drawn_keys"] = list(reversed(draw["drawn_keys"]))
            (root / "secondlook.json").write_text(json.dumps(bad), encoding="utf-8")
            issues = integrity.check_sector_draw(root)
            self.assertTrue(any("does not reproduce" in issue for issue in issues), issues)
            # History draw mismatch is caught even with a valid secondlook draw.
            (root / "secondlook.json").write_text(json.dumps(second), encoding="utf-8")
            history["runs"][0]["extended_sector_draw"]["seed"] = int(draw["seed"]) + 1
            (root / "run_history.json").write_text(json.dumps(history), encoding="utf-8")
            issues = integrity.check_sector_draw(root)
            self.assertTrue(any("run-history" in issue for issue in issues), issues)

    def test_export_claim_scan_and_node_build_guard(self):
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            results, web = root / "results", root / "web"
            results.mkdir()
            web.mkdir()
            queue = json.loads((config.RESULTS_DIR / "review_queue.json").read_text())
            (results / "review_queue.json").write_text(json.dumps(queue), encoding="utf-8")
            (web / "review_queue.json").write_text(json.dumps(queue), encoding="utf-8")
            self.assertEqual(integrity.scan_export_claims(results, web), [])
            bad = json.loads(json.dumps(queue))
            bad["entries"][0]["pixel_check"]["note"] = "This dip is a confirmed planet."
            (web / "review_queue.json").write_text(json.dumps(bad), encoding="utf-8")
            issues = integrity.scan_export_claims(results, web)
            self.assertTrue(any("confirmed planet" in issue for issue in issues), issues)
            bad = json.loads(json.dumps(queue))
            bad["entries"][0]["planet_confirmation"] = True
            bad["entries"][0]["promoted"] = True
            (web / "review_queue.json").write_text(json.dumps(bad), encoding="utf-8")
            issues = integrity.scan_export_claims(results, web)
            self.assertTrue(any("planet_confirmation" in issue for issue in issues), issues)
            self.assertTrue(any("promoted" in issue for issue in issues), issues)
            # Bypass strings, truthy alias flags and root strings are rejected too.
            for bad_value in (
                "confirmed not_a_planet_confirmation",
                "not_a_planet_confirmation_confirmed_planet",
            ):
                bad = json.loads(json.dumps(queue))
                bad["entries"][0]["confirmation_status"] = bad_value
                (web / "review_queue.json").write_text(json.dumps(bad), encoding="utf-8")
                issues = integrity.scan_export_claims(results, web)
                self.assertTrue(any("confirmation_status" in issue for issue in issues), (bad_value, issues))
            for flag in ({"is_confirmed": True}, {"confirmed": True}, {"planet_confirmed": True}):
                self.assertTrue(integrity.find_confirmation_claims(flag), flag)
            for phrase in (
                "No doubt: this is a planet confirmation",
                "No reason to doubt that this is a planet confirmation",
                "We confirm a planet",
                "This is confirmation of a planet",
            ):
                self.assertTrue(integrity.text_has_confirmation_claim(phrase), phrase)
                self.assertTrue(integrity.find_confirmation_claims(phrase), phrase)
            (web / "review_queue.json").write_text(json.dumps(queue), encoding="utf-8")
            triage_export = triage.build_export(queue, triage.default_state())
            (results / "review_triage.json").write_text(json.dumps(triage_export), encoding="utf-8")
            self.assertEqual(integrity.scan_export_claims(results, web), [])
            (results / "review_triage.csv").write_text(
                "key,note,pixel_verdict\nOSO-1,=1+1,on_target\n", encoding="utf-8",
            )
            issues = integrity.scan_export_claims(results, web)
            self.assertTrue(any("formula character" in issue for issue in issues), issues)
            (results / "review_triage.csv").write_text(
                "key,note,pixel_verdict\nOSO-1,Planet confirmed,on_target\n", encoding="utf-8",
            )
            issues = integrity.scan_export_claims(results, web)
            self.assertTrue(any("positive confirmation claim" in issue for issue in issues), issues)
            (results / "review_triage.csv").unlink()
            node = shutil.which("node")
            if node:
                script = pathlib.Path(__file__).resolve().parents[1] / "web/tests/check-export-claims.mjs"
                ok = subprocess.run(
                    [node, str(script), "--results-dir", str(results), "--web-dir", str(web)],
                    capture_output=True, text=True, check=False,
                )
                self.assertEqual(ok.returncode, 0, ok.stderr)
                for bad, expected in (
                    ({**json.loads(json.dumps(queue)), "entries": [{**queue["entries"][0], "planet_confirmation": True}]},
                     "planet_confirmation"),
                    ({"confirmation_status": "confirmed not_a_planet_confirmation"}, "confirmation_status"),
                    ({"is_confirmed": True}, "is_confirmed"),
                    ({"note": "No doubt: this is a planet confirmation"}, "positive confirmation claim"),
                ):
                    (web / "review_queue.json").write_text(json.dumps(bad), encoding="utf-8")
                    failed = subprocess.run(
                        [node, str(script), "--results-dir", str(results), "--web-dir", str(web)],
                        capture_output=True, text=True, check=False,
                    )
                    self.assertNotEqual(failed.returncode, 0, bad)
                    self.assertIn("Export claim scan failed", failed.stderr)
                    self.assertIn(expected, failed.stderr)

    def test_reviewqueue_csv_formula_safe_for_hostile_labels(self):
        payload = {
            "generated_at": "2027-01-02T12:00:00Z",
            "unflagged_search": {"new_events": [{
                "id": "OSO-077", "tic": 77, "star_label": "=2+2",
                "sector": 108, "tc_btjd": 4300.0, "duration_hours": 2.0,
                "depth_ppm": 500.0, "snr": 7.0,
                "classification": "common_mode_suspect",
                "flags": ["@SUM(A1:A2)"],
                "pixel_check": {"verdict": "not_applicable", "status": "+cmd"},
            }], "new_long_period_candidates": []},
            "common_mode_maps": [],
        }
        queue = reviewqueue.build_queue(payload, generated_at="2027-01-02T12:00:00Z")
        rows = list(csv.DictReader(io.StringIO(reviewqueue.entries_csv_text(queue))))
        self.assertTrue(rows[0]["star_label"].startswith("'="))
        self.assertTrue(rows[0]["pixel_status"].startswith("'+"))
        for row in rows:
            for value in row.values():
                self.assertFalse(value[:1] in ("=", "+", "-", "@", "\t", "\r", "\n"),
                                 f"formula-leading cell {value!r}")


class TestCacheHygieneAndExtendedKinds(unittest.TestCase):
    def _run_cli(self, argv):
        out = io.StringIO()
        err = io.StringIO()
        code = 0
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                 mock.patch.object(cli.logging, "basicConfig"):
                code = cli.main(argv)
        except SystemExit as exc:
            code = exc.code if isinstance(exc.code, int) else 1
        return code, out.getvalue(), err.getvalue()

    def test_cache_clean_removes_only_own_temp_names_and_reports_text_and_json(self):
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            cache = root / "cache"
            nested = cache / "survey" / "S109"
            nested.mkdir(parents=True)
            own = [
                cache / "tic_42.json.12345.abcdef012345.tmp",
                cache / "tic_42.json.sha256.99.fedcba987654.tmp",
                nested / "tic_43.json.7.0123456789ab.tmp",
            ]
            kept = [
                cache / "tic_42.json",
                cache / "tic_42.json.sha256",
                cache / "tic_42.json.tmp",
                cache / "tic_42.json.12345.tmp",
                cache / "tic_42.json.12345.abcdef.tmp",
                cache / "tic_42.json.12345.ZZZZZZZZZZZZ.tmp",
                cache / "tic_42.json.12345.abcdef012345.tmp.bak",
                cache / "similar.keep",
            ]
            for path in [*own, *kept]:
                path.write_text("test", encoding="utf-8")

            code, stdout, stderr = self._run_cli(
                ["cache-clean", "--dir", str(cache), "--json"],
            )
            self.assertEqual(code, 0, stderr)
            data = json.loads(stdout)
            self.assertTrue(data["ok"])
            self.assertEqual(data["count"], 3)
            self.assertEqual(data["removed_count"], 3)
            self.assertEqual(sorted(data["removed"]), sorted(str(path) for path in own))
            self.assertEqual(sorted(p.name for p in cache.iterdir() if p.is_file()),
                             sorted(path.name for path in kept if path.parent == cache))
            self.assertTrue((nested / own[2].name).exists() is False)
            self.assertEqual(sorted(cache.rglob("*.tmp")),
                             sorted(p for p in kept if p.name.endswith(".tmp")))
            for path in kept:
                self.assertTrue(path.exists(), path)
            for path in own:
                self.assertFalse(path.exists(), path)

            # Text mode reports what was removed and the count.
            planted = cache / "tic_44.json.5.aaaaaaaaaaaa.tmp"
            planted.write_text("leftover", encoding="utf-8")
            code, stdout, stderr = self._run_cli(["cache-clean", "--dir", str(cache)])
            self.assertEqual(code, 0, stderr)
            self.assertIn("1 removed", stdout)
            self.assertIn(planted.name, stdout)
            self.assertFalse(planted.exists())

            clean = root / "clean"
            clean.mkdir()
            code, stdout, stderr = self._run_cli(["cache-clean", "--dir", str(clean), "--json"])
            self.assertEqual(code, 0, stderr)
            data = json.loads(stdout)
            self.assertEqual((data["ok"], data["count"], data["removed"]), (True, 0, []))
            code, stdout, stderr = self._run_cli(["cache-clean", "--dir", str(clean)])
            self.assertEqual(code, 0, stderr)
            self.assertIn("0 removed", stdout)

            missing = root / "missing"
            code, stdout, stderr = self._run_cli(["cache-clean", "--dir", str(missing), "--json"])
            self.assertEqual(code, 0, stderr)
            data = json.loads(stdout)
            self.assertEqual((data["ok"], data["count"], data["removed"]), (True, 0, []))
            self.assertIn(str(missing), data["skipped"])
            self.assertFalse(missing.exists())
            code, stdout, stderr = self._run_cli(["cache-clean", "--dir", str(missing)])
            self.assertEqual(code, 0, stderr)
            self.assertIn("0 removed", stdout)
            self.assertFalse(missing.exists())

            # The stdlib-only __main__ shortcut also runs without importing the pipeline.
            system_python = shutil.which("python3")
            if system_python:
                for executable_args in (
                    [system_python, "-m", "oso"],
                    [system_python, "-m", "oso", "-v"],
                ):
                    planted = cache / ("tic_45.json.5." + ("a" * 12) + ".tmp")
                    planted.write_text("leftover", encoding="utf-8")
                    proc = subprocess.run(
                        [*executable_args, "cache-clean", "--dir", str(cache), "--json"],
                        cwd=pathlib.Path(__file__).resolve().parents[1],
                        capture_output=True, text=True, check=False,
                    )
                    self.assertEqual(proc.returncode, 0, proc.stderr)
                    result = json.loads(proc.stdout)
                    self.assertTrue(result["ok"])
                    self.assertIn(str(planted), result["removed"])
                    self.assertFalse(planted.exists())

    def test_cache_write_automatically_sweeps_own_temp_files_in_that_directory_only(self):
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            proc_dir = root / "proc"
            proc_dir.mkdir()
            target = proc_dir / "tic_42_s5.npz"
            own = [
                proc_dir / "tic_42_s5.npz.12345.abcdef012345.tmp",
                proc_dir / "tic_42_s5.npz.sha256.99.fedcba987654.tmp",
            ]
            kept = [
                proc_dir / "tic_42_s5.npz.12345.tmp",
                proc_dir / "tic_42_s5.npz.12345.abcdef.tmp",
                proc_dir / "tic_42_s5.npz.12345.abcdef012345.tmp.bak",
                proc_dir / "tic_42_s5.npz.keep",
            ]
            nested_dir = proc_dir / "nested"
            nested_dir.mkdir()
            nested_temp = nested_dir / "tic_43_s5.npz.7.0123456789ab.tmp"
            for path in [*own, *kept, nested_temp]:
                path.write_text("planted", encoding="utf-8")
            tpf_cache.write_cache_bytes(target, b"new processed cache bytes")
            self.assertEqual(target.read_bytes(), b"new processed cache bytes")
            self.assertTrue(tpf_cache.tpf_checksum_path(target).is_file())
            for path in own:
                self.assertFalse(path.exists(), path)
            for path in [*kept, nested_temp]:
                self.assertTrue(path.exists(), path)
            verified = tpf_cache.scan_proc_checksums(proc_dir, verify_only=True)
            self.assertTrue(verified["ok"])
            self.assertEqual((verified["checked"], verified["verified"]), (1, 1))

    def test_cache_dir_lock_fallback_without_fcntl_or_msvcrt_still_serializes(self):
        with tempfile.TemporaryDirectory() as td:
            directory = pathlib.Path(td)
            with mock.patch.object(tpf_cache, "_fcntl_module", return_value=None), \
                 mock.patch.object(tpf_cache, "_msvcrt_module", return_value=None):
                self.assertEqual(tpf_cache.cache_lock_backend(), "exclusive")
                entered = threading.Event()
                release = threading.Event()
                second_entered = threading.Event()
                order = []
                errors = []

                def first():
                    try:
                        with tpf_cache.cache_dir_lock(directory):
                            order.append("first")
                            entered.set()
                            release.wait(5)
                    except Exception as exc:  # noqa: BLE001 - test records worker failures
                        errors.append(exc)

                def second():
                    try:
                        entered.wait(5)
                        with tpf_cache.cache_dir_lock(directory, shared=True):
                            order.append("second")
                            second_entered.set()
                    except Exception as exc:  # noqa: BLE001 - test records worker failures
                        errors.append(exc)

                t1 = threading.Thread(target=first)
                t2 = threading.Thread(target=second)
                t1.start()
                self.assertTrue(entered.wait(5))
                t2.start()
                time.sleep(0.15)
                self.assertFalse(second_entered.is_set(), "fallback lock did not serialize access")
                release.set()
                t1.join(timeout=5)
                t2.join(timeout=5)
                self.assertEqual(errors, [])
                self.assertEqual(order, ["first", "second"])
                self.assertTrue(second_entered.is_set())
                self.assertFalse((directory / tpf_cache.CACHE_LOCK_NAME).exists())
                tpf_cache.write_cache_bytes(directory / "tic_1.json", b"{}")
                result = tpf_cache.scan_cache_checksums("ext", directory, verify_only=True)
                self.assertTrue(result["ok"], result)
                self.assertEqual((result["checked"], result["verified"]), (1, 1))
                self.assertFalse((directory / tpf_cache.CACHE_LOCK_NAME).exists())

    def test_msvcrt_lock_backend_skips_cleanly_when_not_available(self):
        msvcrt = tpf_cache._msvcrt_module()
        if msvcrt is None:
            self.skipTest("msvcrt byte-range locking is Windows-only")
        with tempfile.TemporaryDirectory() as td:
            directory = pathlib.Path(td)
            with tpf_cache.cache_dir_lock(directory):
                pass
            with tpf_cache.cache_dir_lock(directory, shared=True):
                pass

    def test_extended_cache_kinds_backfill_verify_and_cli_selection(self):
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            cache = root / "cache"
            cat = root / "catalogs"
            for directory in (
                cat,
                cache / "gaia_neighbors",
                cache / "gaia_variability",
                cache / "ext" / "sectors",
                cache / "survey" / "S109",
                cache / "vet",
            ):
                directory.mkdir(parents=True)
            files = {
                "catalog": [
                    cat / "catalog_meta.json",
                    cat / "targets_S109.csv",
                    cat / "toi_snapshot.json.gz",
                ],
                "gaia_neighbors": [
                    cache / "gaia_neighbors" / "ra10.00000_dec20.00000_r40.json",
                ],
                "gaia_variability": [
                    cache / "gaia_variability" / "ra10.00000_dec20.00000.json",
                ],
                "ext": [cache / "ext" / "tic_42.json"],
                "ext_sectors": [cache / "ext" / "sectors" / "tic_42.json"],
                "survey": [cache / "survey" / "S109" / "tic_42.json"],
                "vet": [cache / "vet" / "tic_42.json"],
            }
            for entries in files.values():
                for path in entries:
                    path.write_text("cache payload", encoding="utf-8")
            missing = root / "missing"
            (missing / "raw").mkdir(parents=True)
            (missing / "proc").mkdir(parents=True)
            patches = [
                mock.patch.object(tpf_cache, "DEFAULT_DIR", missing / "raw"),
                mock.patch.object(tpf_cache, "DEFAULT_PROC_DIR", missing / "proc"),
                mock.patch.object(tpf_cache, "DEFAULT_CATALOG_DIR", cat),
                mock.patch.object(tpf_cache, "DEFAULT_GAIA_NEIGHBORS_DIR", cache / "gaia_neighbors"),
                mock.patch.object(tpf_cache, "DEFAULT_GAIA_VARIABILITY_DIR", cache / "gaia_variability"),
                mock.patch.object(tpf_cache, "DEFAULT_EXT_DIR", cache / "ext"),
                mock.patch.object(tpf_cache, "DEFAULT_EXT_SECTORS_DIR", cache / "ext" / "sectors"),
                mock.patch.object(tpf_cache, "DEFAULT_SURVEY_DIR", cache / "survey"),
                mock.patch.object(tpf_cache, "DEFAULT_VET_DIR", cache / "vet"),
            ]
            with contextlib.ExitStack() as stack:
                for patch in patches:
                    stack.enter_context(patch)
                backfilled = tpf_cache.run_checks(kind="all")
                self.assertEqual(backfilled["kind"], "all")
                self.assertTrue(backfilled["ok"], backfilled["errors"])
                self.assertEqual(tuple(backfilled["caches"]), tpf_cache.CACHE_KIND_ORDER)
                self.assertEqual(backfilled["checked"], 9)
                self.assertEqual(backfilled["created"], 9)
                self.assertEqual(backfilled["failed"], 0)
                self.assertFalse(backfilled["caches"]["tpf"]["skipped"])
                self.assertFalse(backfilled["caches"]["proc"]["skipped"])
                self.assertEqual((backfilled["caches"]["tpf"]["checked"],
                                  backfilled["caches"]["proc"]["checked"]), (0, 0))
                for kind, entries in files.items():
                    self.assertEqual(backfilled["caches"][kind]["checked"], len(entries), kind)
                    for path in entries:
                        self.assertTrue(tpf_cache.tpf_checksum_path(path).is_file(), path)

                verified = tpf_cache.run_checks(kind="all", verify_only=True)
                self.assertTrue(verified["ok"], verified["errors"])
                self.assertEqual((verified["checked"], verified["verified"], verified["created"]),
                                 (9, 9, 0))
                self.assertEqual(verified["failed"], 0)

                gaia = tpf_cache.run_checks(kind="gaia", verify_only=True)
                self.assertEqual(gaia["kind"], "gaia")
                self.assertTrue(gaia["ok"])
                self.assertEqual(tuple(gaia["caches"]), ("gaia_neighbors", "gaia_variability"))
                self.assertEqual((gaia["checked"], gaia["verified"]), (2, 2))

            # CLI --kind catalog --dir selects only the catalogue folder.
            meta_sidecar = tpf_cache.tpf_checksum_path(cat / "catalog_meta.json")
            meta_sidecar.unlink()
            code, stdout, stderr = self._run_cli(
                ["tpf-checksums", "--verify", "--kind", "catalog", "--dir", str(cat), "--json"],
            )
            self.assertEqual(code, 1)
            data = json.loads(stdout)
            self.assertFalse(data["ok"])
            self.assertEqual((data["kind"], data["checked"], data["missing"], data["failed"]),
                             ("catalog", 3, 1, 1))
            self.assertFalse(meta_sidecar.exists())
            code, stdout, stderr = self._run_cli(
                ["tpf-checksums", "--kind", "catalog", "--dir", str(cat), "--json"],
            )
            self.assertEqual(code, 0, stderr)
            data = json.loads(stdout)
            self.assertEqual((data["checked"], data["created"], data["verified"], data["failed"]),
                             (3, 1, 2, 0))
            self.assertTrue(meta_sidecar.is_file())
            code, stdout, stderr = self._run_cli(
                ["tpf-checksums", "--verify", "--kind", "catalog", "--dir", str(cat), "--json"],
            )
            self.assertEqual(code, 0, stderr)
            data = json.loads(stdout)
            self.assertEqual((data["checked"], data["verified"], data["created"]), (3, 3, 0))

    def test_catalog_cache_reads_verify_and_writes_use_shared_atomic_writer(self):
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            cat = root / "catalogs"
            cat.mkdir()
            toi = cat / "toi_snapshot.json.gz"
            planets = cat / "planets_snapshot.json.gz"
            meta = cat / "catalog_meta.json"
            toi.write_bytes(gzip.compress(json.dumps([{"toi": 1}]).encode("utf-8")))
            planets.write_bytes(gzip.compress(json.dumps([{"pl_name": "x"}]).encode("utf-8")))
            meta.write_text(json.dumps({"toi_count": 1}), encoding="utf-8")
            with mock.patch.object(catalog, "_TOI_PATH", toi), \
                 mock.patch.object(catalog, "_PLANETS_PATH", planets), \
                 mock.patch.object(catalog, "_META_PATH", meta), \
                 mock.patch.object(config, "ensure_dirs", lambda: None), \
                 mock.patch.object(catalog, "tap_query", side_effect=AssertionError("network fallback attempted")) as tap:
                loaded = catalog.fetch_catalogs()
            self.assertEqual(loaded["toi"], [{"toi": 1}])
            self.assertEqual(loaded["meta"], {"toi_count": 1})
            self.assertEqual(tap.call_count, 0)
            result = tpf_cache.scan_cache_checksums("catalog", cat, verify_only=True)
            self.assertTrue(result["ok"], result)
            self.assertEqual((result["checked"], result["verified"]), (3, 3))
            meta_sidecar = tpf_cache.tpf_checksum_path(meta)
            meta_sidecar.unlink()
            with mock.patch.object(catalog, "_TOI_PATH", toi), \
                 mock.patch.object(catalog, "_PLANETS_PATH", planets), \
                 mock.patch.object(catalog, "_META_PATH", meta), \
                 mock.patch.object(config, "ensure_dirs", lambda: None), \
                 mock.patch.object(catalog, "tap_query", side_effect=AssertionError("network fallback attempted")):
                self.assertEqual(catalog.fetch_catalogs()["meta"], {"toi_count": 1})
            self.assertTrue(meta_sidecar.is_file())
            meta_sidecar.write_text(f"{'0' * 64}  {meta.name}\n", encoding="utf-8")
            before = meta_sidecar.read_text(encoding="utf-8")
            with mock.patch.object(catalog, "_TOI_PATH", toi), \
                 mock.patch.object(catalog, "_PLANETS_PATH", planets), \
                 mock.patch.object(catalog, "_META_PATH", meta), \
                 mock.patch.object(config, "ensure_dirs", lambda: None), \
                 mock.patch.object(catalog, "tap_query", side_effect=AssertionError("network fallback attempted")):
                with self.assertRaises(ValueError) as ctx:
                    catalog.fetch_catalogs()
            self.assertIn("checksum mismatch", str(ctx.exception).lower())
            self.assertEqual(meta_sidecar.read_text(encoding="utf-8"), before)

            # Sector resources download once, verify on read and backfill a missing sidecar.
            sector_cat = root / "sector_catalogs"
            sector_cat.mkdir()
            tl_payload = b"# comment\nTICID,Tmag,RA,Dec\n42,10.5,1.0,2.0\n"
            bulk_payload = (
                b"curl -o tess2026000000000-s0109-0000000000000042-0001-s_lc.fits http://example.invalid/x\n"
            )

            def fake_http(url, **kwargs):
                return bulk_payload if "tesscurl" in url or "archive.stsci.edu" in url else tl_payload

            with mock.patch.object(config, "CATALOG_DIR", sector_cat), \
                 mock.patch.object(config, "ensure_dirs", lambda: None), \
                 mock.patch.object(catalog, "http_get", side_effect=fake_http) as http:
                resources = catalog.ensure_sector_resources(109)
            self.assertEqual(http.call_count, 2)
            self.assertEqual(resources["targets"][0]["tic"], 42)
            self.assertEqual(resources["files"][0]["sector"], 109)
            tl_path = sector_cat / "targets_S109.csv"
            sc_path = sector_cat / "tess_lc_sector_109.csv"
            self.assertTrue(tpf_cache.tpf_checksum_path(tl_path).is_file())
            self.assertTrue(tpf_cache.tpf_checksum_path(sc_path).is_file())
            tpf_cache.tpf_checksum_path(tl_path).unlink()
            with mock.patch.object(config, "CATALOG_DIR", sector_cat), \
                 mock.patch.object(config, "ensure_dirs", lambda: None), \
                 mock.patch.object(catalog, "http_get", side_effect=AssertionError("network used")) as http:
                resources2 = catalog.ensure_sector_resources(109)
            self.assertEqual(http.call_count, 0)
            self.assertEqual(resources2["targets"][0]["tic"], 42)
            self.assertTrue(tpf_cache.tpf_checksum_path(tl_path).is_file())
            sc_sidecar = tpf_cache.tpf_checksum_path(sc_path)
            good = sc_sidecar.read_text(encoding="utf-8")
            sc_sidecar.write_text(f"{'0' * 64}  {sc_path.name}\n", encoding="utf-8")
            with mock.patch.object(config, "CATALOG_DIR", sector_cat), \
                 mock.patch.object(config, "ensure_dirs", lambda: None), \
                 mock.patch.object(catalog, "http_get", side_effect=AssertionError("network used")):
                with self.assertRaises(ValueError) as sc_ctx:
                    catalog.ensure_sector_resources(109)
            self.assertIn("checksum mismatch", str(sc_ctx.exception).lower())
            sc_sidecar.write_text(good, encoding="utf-8")

    def test_gaia_lookup_caches_verify_write_backfill_and_fail_without_network(self):
        with tempfile.TemporaryDirectory() as td:
            cache = pathlib.Path(td) / "cache"
            neighbor_result = {
                "target": {"source_id": 42}, "neighbors": [],
                "crowding_ratio_21": 0.0, "close_neighbor_risk": False,
                "risk_reason": None, "n_sources": 1,
            }
            variability_result = {"classes": [], "eclipsing_binary": False}
            with mock.patch.object(config, "CACHE_DIR", cache), \
                 mock.patch.object(followup, "_gaia_neighbors_vizier", return_value=neighbor_result):
                got = followup.gaia_neighbors_cached(10.0, 20.0)
            self.assertEqual(got["target"]["source_id"], 42)
            neighbor_path = cache / "gaia_neighbors" / "ra10.00000_dec20.00000_r40.json"
            neighbor_sidecar = tpf_cache.tpf_checksum_path(neighbor_path)
            self.assertTrue(neighbor_path.is_file())
            self.assertTrue(neighbor_sidecar.is_file())
            scan = tpf_cache.scan_cache_checksums("gaia_neighbors", cache / "gaia_neighbors", verify_only=True)
            self.assertTrue(scan["ok"], scan)
            self.assertEqual((scan["checked"], scan["verified"]), (1, 1))

            neighbor_sidecar.unlink()
            with mock.patch.object(config, "CACHE_DIR", cache), \
                 mock.patch.object(followup, "_gaia_neighbors_vizier", side_effect=AssertionError("network used")), \
                 mock.patch.object(followup, "gaia_neighbors", side_effect=AssertionError("network used")), \
                 mock.patch.object(followup, "gaia_tap_query", side_effect=AssertionError("network used")):
                got2 = followup.gaia_neighbors_cached(10.0, 20.0)
            self.assertEqual(got2["target"]["source_id"], 42)
            self.assertTrue(neighbor_sidecar.is_file())
            neighbor_sidecar.write_text(f"{'0' * 64}  {neighbor_path.name}\n", encoding="utf-8")
            with mock.patch.object(config, "CACHE_DIR", cache), \
                 mock.patch.object(followup, "_gaia_neighbors_vizier", side_effect=AssertionError("network used")), \
                 mock.patch.object(followup, "gaia_neighbors", side_effect=AssertionError("network used")), \
                 mock.patch.object(followup, "gaia_tap_query", side_effect=AssertionError("network used")):
                with self.assertRaises(ValueError) as ctx:
                    followup.gaia_neighbors_cached(10.0, 20.0)
            self.assertIn("checksum mismatch", str(ctx.exception).lower())

            with mock.patch.object(config, "CACHE_DIR", cache), \
                 mock.patch.object(followup, "_gaia_variability_vizier", return_value=variability_result):
                var = followup.gaia_variability_for_target(10.0, 20.0, gaia_id=42)
            self.assertEqual(var, variability_result)
            var_path = cache / "gaia_variability" / "ra10.00000_dec20.00000.json"
            var_sidecar = tpf_cache.tpf_checksum_path(var_path)
            self.assertTrue(var_path.is_file())
            self.assertTrue(var_sidecar.is_file())
            scan_var = tpf_cache.scan_cache_checksums("gaia_variability", cache / "gaia_variability", verify_only=True)
            self.assertTrue(scan_var["ok"], scan_var)
            self.assertEqual((scan_var["checked"], scan_var["verified"]), (1, 1))
            var_sidecar.unlink()
            with mock.patch.object(config, "CACHE_DIR", cache), \
                 mock.patch.object(followup, "_gaia_variability_vizier", side_effect=AssertionError("network used")):
                self.assertEqual(followup.gaia_variability_for_target(10.0, 20.0, gaia_id=42),
                                 variability_result)
            self.assertTrue(var_sidecar.is_file())
            var_sidecar.write_text(f"{'0' * 64}  {var_path.name}\n", encoding="utf-8")
            with mock.patch.object(config, "CACHE_DIR", cache), \
                 mock.patch.object(followup, "_gaia_variability_vizier", side_effect=AssertionError("network used")):
                with self.assertRaises(ValueError) as var_ctx:
                    followup.gaia_variability_for_target(10.0, 20.0, gaia_id=42)
            self.assertIn("checksum mismatch", str(var_ctx.exception).lower())

    def test_extension_sector_cache_verifies_reads_and_backfills(self):
        with tempfile.TemporaryDirectory() as td:
            cache = pathlib.Path(td) / "cache"
            sectors = cache / "sectors"
            with mock.patch.object(extension, "EXT_CACHE", cache), \
                 mock.patch.object(extension, "EXT_SECTORS_CACHE", sectors), \
                 mock.patch.object(extension.tess, "list_tid_products", return_value=[]) as listing:
                self.assertEqual(extension.discover_extra_sectors(42, config.DEFAULT_CONFIG), [])
            self.assertEqual(listing.call_count, 1)
            path = sectors / "tic_42.json"
            sidecar = tpf_cache.tpf_checksum_path(path)
            self.assertTrue(path.is_file())
            self.assertTrue(sidecar.is_file())
            scan = tpf_cache.scan_cache_checksums("ext_sectors", sectors, verify_only=True)
            self.assertTrue(scan["ok"], scan)
            sidecar.unlink()
            with mock.patch.object(extension, "EXT_CACHE", cache), \
                 mock.patch.object(extension, "EXT_SECTORS_CACHE", sectors), \
                 mock.patch.object(extension.tess, "list_tid_products", side_effect=AssertionError("network used")):
                self.assertEqual(extension.discover_extra_sectors(42, config.DEFAULT_CONFIG), [])
            self.assertTrue(sidecar.is_file())
            sidecar.write_text(f"{'0' * 64}  {path.name}\n", encoding="utf-8")
            with mock.patch.object(extension, "EXT_CACHE", cache), \
                 mock.patch.object(extension, "EXT_SECTORS_CACHE", sectors), \
                 mock.patch.object(extension.tess, "list_tid_products", side_effect=AssertionError("network used")):
                with self.assertRaises(ValueError) as ctx:
                    extension.discover_extra_sectors(42, config.DEFAULT_CONFIG)
            self.assertIn("checksum mismatch", str(ctx.exception).lower())

    def test_survey_vet_and_extension_caches_backfill_and_reject_bad_hash_without_network(self):
        with tempfile.TemporaryDirectory() as td:
            cache = pathlib.Path(td) / "cache"
            survey_dir = cache / "survey" / "S109"
            vet_dir = cache / "vet"
            ext_dir = cache / "ext"
            for directory in (survey_dir, vet_dir, ext_dir):
                directory.mkdir(parents=True)
            survey_path = survey_dir / "tic_42.json"
            vet_path = vet_dir / "tic_43.json"
            ext_path = ext_dir / "tic_44.json"
            survey_path.write_text(json.dumps({"tic": 42, "status": "ok"}), encoding="utf-8")
            vet_path.write_text(json.dumps({"tic": 43, "status": "ok"}), encoding="utf-8")
            ext_path.write_text(
                json.dumps({"tic": 44, "status": "ok", "extension": {"status": "ok"}}),
                encoding="utf-8",
            )
            common_patches = [
                mock.patch.object(pipeline, "SURVEY_CACHE", cache / "survey"),
                mock.patch.object(pipeline, "VET_CACHE", vet_dir),
                mock.patch.object(extension, "EXT_CACHE", ext_dir),
                mock.patch.object(pipeline.tess, "download_lc", side_effect=AssertionError("network used")),
                mock.patch.object(pipeline, "load_sample", side_effect=AssertionError("sample reloaded")),
                mock.patch.object(extension, "load_extended_lightcurve", side_effect=AssertionError("light curve reloaded")),
            ]
            with contextlib.ExitStack() as stack:
                for patch in common_patches:
                    stack.enter_context(patch)
                self.assertEqual(
                    pipeline._survey_one(({"tic": 42}, config.SurveyConfig().as_dict()))["tic"], 42,
                )
                self.assertEqual(
                    pipeline._vet_one({"tic": 43}, config.DEFAULT_CONFIG, None)["tic"], 43,
                )
                self.assertEqual(extension.extend_one({"tic": 44}, config.DEFAULT_CONFIG)["tic"], 44)
                for path in (survey_path, vet_path, ext_path):
                    self.assertTrue(tpf_cache.tpf_checksum_path(path).is_file(), path)
                for path in (survey_path, vet_path, ext_path):
                    tpf_cache.tpf_checksum_path(path).write_text(
                        f"{'0' * 64}  {path.name}\n", encoding="utf-8",
                    )
                for call, expected in (
                    (lambda: pipeline._survey_one(({"tic": 42}, config.SurveyConfig().as_dict())), "survey"),
                    (lambda: pipeline._vet_one({"tic": 43}, config.DEFAULT_CONFIG, None), "vet"),
                    (lambda: extension.extend_one({"tic": 44}, config.DEFAULT_CONFIG), "extension"),
                ):
                    with self.assertRaises(ValueError) as ctx:
                        call()
                    self.assertIn("checksum mismatch", str(ctx.exception).lower(), expected)

    def test_build_prebuild_guard_checks_catalog_and_gaia_caches(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node is not installed")
        root = pathlib.Path(__file__).resolve().parents[1]
        script = root / "web/tests/check-export-claims.mjs"
        with tempfile.TemporaryDirectory() as td:
            work = pathlib.Path(td)
            cat = work / "catalogs"
            neighbors = work / "gaia_neighbors"
            results = work / "results"
            web = work / "web"
            for directory in (cat, neighbors, results, web):
                directory.mkdir(parents=True)
            catalog_file = cat / "catalog_meta.json"
            catalog_file.write_text(json.dumps({"toi_count": 1}), encoding="utf-8")
            neighbor_file = neighbors / "ra10.00000_dec20.00000_r40.json"
            neighbor_file.write_text(json.dumps({"target": {"source_id": 42}}), encoding="utf-8")
            catalog_sidecar = tpf_cache.tpf_checksum_path(catalog_file)
            neighbor_sidecar = tpf_cache.tpf_checksum_path(neighbor_file)

            def run_guard():
                return subprocess.run(
                    [
                        node, str(script),
                        "--results-dir", str(results), "--web-dir", str(web),
                        "--catalog-cache-dir", str(cat),
                        "--gaia-neighbors-cache-dir", str(neighbors),
                    ],
                    cwd=root, capture_output=True, text=True, check=False,
                )

            missing = run_guard()
            self.assertNotEqual(missing.returncode, 0)
            self.assertIn("catalog cache integrity check failed", missing.stderr.lower())
            self.assertIn("gaia-neighbor cache integrity check failed", missing.stderr.lower())
            self.assertIn("no checksum sidecar", missing.stderr.lower())
            self.assertFalse(catalog_sidecar.exists())
            self.assertFalse(neighbor_sidecar.exists())

            tpf_cache.write_checksum(catalog_file)
            self.assertIn("gaia-neighbor", run_guard().stderr.lower())
            tpf_cache.write_checksum(neighbor_file)
            good = run_guard()
            self.assertEqual(good.returncode, 0, good.stderr)
            self.assertIn("catalog cache integrity check passed", good.stdout.lower())
            self.assertIn("1 cached catalog file(s) verified", good.stdout.lower())
            self.assertIn("gaia-neighbor cache integrity check passed", good.stdout.lower())
            self.assertIn("1 cached gaia neighbor lookup(s) verified", good.stdout.lower())

            neighbor_sidecar.write_text(f"{'0' * 64}  {neighbor_file.name}\n", encoding="utf-8")
            wrong = run_guard()
            self.assertNotEqual(wrong.returncode, 0)
            self.assertIn("gaia-neighbor cache integrity check failed", wrong.stderr.lower())
            self.assertIn("checksum mismatch", wrong.stderr.lower())


if __name__ == "__main__":
    unittest.main()
