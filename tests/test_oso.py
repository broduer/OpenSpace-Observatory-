"""Fast unit tests for the OSO science core (no network access required)."""

from __future__ import annotations

import csv
import hashlib
import json
import math
import pathlib
import tempfile
import types
import unittest
from collections import Counter
from unittest import mock

import numpy as np
import astropy.units as u
from astropy.io import fits
from astropy.time import Time

from oso import aliassearch, changes, classify, cli, commonmode, config, dossiers, eventviewer, extended, extension, followup, longsearch, payloads, pixel, report, secondlook, tess, transit, validate
from oso import transit as transit_mod
from oso.utils import angular_separation_arcsec, robust_sigma, weighted_mean


def _synthetic_lc(period=3.7, depth=0.0015, duration=0.10, n_days=27.0, sigma=500e-6, seed=3,
                  secondary_depth=0.0, flat_frac=0.75, trend_amp=0.002):
    rng = np.random.default_rng(seed)
    t = np.arange(0.0, n_days, 2.0 / 1440.0)
    t = t[rng.random(len(t)) < 0.85]
    slow = trend_amp * np.sin(2 * np.pi * t / 5.3)
    t0 = 1.1 + period * 0.37
    phase = ((t - t0 + 0.5 * period) % period) - 0.5 * period
    signal = transit._trapezoid(phase, 0.0, depth, duration, flat_frac, 0.0, 0.0)
    if secondary_depth > 0:
        phase2 = ((t - t0) % period) - 0.5 * period
        signal = signal + transit._trapezoid(phase2, 0.0, secondary_depth, duration, flat_frac, 0.0, 0.0)
    flux = 1.0 + slow + signal + rng.normal(0.0, sigma, len(t))
    return t, flux, t0


class TestUtils(unittest.TestCase):
    def test_angular_separation(self):
        sep = angular_separation_arcsec(0.0, 0.0, 1.0, 0.0)[0]
        self.assertAlmostEqual(sep, 3600.0, places=3)
        sep2 = angular_separation_arcsec(10.0, 20.0, 10.0, 20.0)[0]
        self.assertAlmostEqual(sep2, 0.0, places=6)

    def test_weighted_mean_and_sigma(self):
        m, e = weighted_mean([1.0, 3.0], [1.0, 1.0])
        self.assertAlmostEqual(m, 2.0)
        self.assertAlmostEqual(e, math.sqrt(0.5))
        self.assertAlmostEqual(robust_sigma(np.array([1.0, 1.0, 1.0, 1.0])), 0.0)

    def test_config_roundtrip(self):
        cfg = config.SurveyConfig()
        cfg2 = config.SurveyConfig(**cfg.as_dict())
        self.assertEqual(cfg, cfg2)


class TestTess(unittest.TestCase):
    def test_s3_url(self):
        fname = "tess2026277215959-s0109-0000000000595279-0311-s_lc.fits"
        url = tess.s3_url_for(fname)
        self.assertIn("/tess/public/tid/s0109/0000/0000/0059/5279/", url)
        self.assertTrue(url.endswith(fname))
        with self.assertRaises(ValueError):
            tess.s3_url_for("not-a-tess-file.fits")

    def test_flatten_removes_slow_trend_and_keeps_transit(self):
        t, flux, t0 = _synthetic_lc(period=3.7, depth=0.0015, duration=0.10, trend_amp=0.003)
        flat, trend = tess.flatten(t, flux, window_days=0.75)
        raw_slow_sigma = robust_sigma(0.003 * np.sin(2 * np.pi * t / 5.3))
        self.assertLess(robust_sigma(flat - 1.0), 0.7 * raw_slow_sigma + 500e-6)
        phase = ((t - t0 + 0.5 * 3.7) % 3.7) - 0.5 * 3.7
        in_tr = np.abs(phase) < 0.03
        self.assertLess(float(np.median(flat[in_tr])), 0.9990)

    def test_clean_lc_handles_bad_quality(self):
        t = np.arange(0, 1.0, 2.0 / 1440.0)
        flux = np.full_like(t, 100.0)
        err = np.full_like(t, 0.1)
        quality = np.zeros_like(t, dtype=int)
        quality[:50] = 128
        lc = {"time": t, "flux": flux, "flux_err": err, "quality": quality,
              "cent1": np.zeros_like(t), "cent2": np.zeros_like(t), "meta": {}, "n_raw": len(t)}
        cleaned = tess.clean_lc(lc, min_clean_points=100)
        self.assertIsNotNone(cleaned)
        self.assertEqual(cleaned["n_clean"], len(t) - 50)
        self.assertAlmostEqual(float(np.median(cleaned["flux"])), 1.0)


class TestTransit(unittest.TestCase):
    def test_bls_recovers_injected_planet(self):
        t, flux, t0 = _synthetic_lc()
        flat, _ = tess.flatten(t, flux)
        res = transit.find_bls_peaks(t, flat, 0.5, 13.0, (0.03, 0.06, 0.10, 0.15, 0.22),
                                     frequency_factor=2.0, oversample=5, min_power=6.0,
                                     max_peaks=3, refine_top=1)
        self.assertTrue(res["peaks"])
        top = res["peaks"][0]
        self.assertAlmostEqual(top.period, 3.7, delta=3.7 * 0.01)
        self.assertGreater(top.depth_snr, 10.0)

        vet = transit.vet_transit_signal(
            t, flat, top.period, top.t0, top.duration, top.depth,
            stellar={"radius": 1.0, "logg": 4.4},
            cent1=np.zeros_like(t), cent2=np.zeros_like(t),
        )
        ev = vet["events"]
        self.assertGreaterEqual(ev["n_transits"], 4)
        self.assertGreater(ev["mean_depth"], 0.0008)
        self.assertLess(ev["mean_depth"], 0.0022)
        self.assertLess(ev.get("odd_even_sigma", 0.0), 3.5)
        shape = vet["shape"]
        self.assertIsNotNone(shape)
        self.assertLess(shape["ingress_frac"], 0.38)
        self.assertGreater(shape["depth"], 0.0008)
        sec = vet["secondary"]
        self.assertLess(sec["snr_half"], 3.5)

    def test_eb_indicators(self):
        t, flux, t0 = _synthetic_lc(period=2.5, depth=0.02, duration=0.16, sigma=400e-6,
                                    secondary_depth=0.008, flat_frac=0.1, trend_amp=0.0)
        flat, _ = tess.flatten(t, flux)
        res = transit.find_bls_peaks(t, flat, 0.5, 13.0, (0.03, 0.09, 0.16, 0.25),
                                     frequency_factor=2.0, oversample=5, min_power=6.0, max_peaks=2)
        pk = res["peaks"][0]
        vet = transit.vet_transit_signal(t, flat, pk.period, pk.t0, pk.duration, pk.depth)
        self.assertGreater(vet["events"]["mean_depth"], 0.01)
        self.assertGreater(vet["secondary"]["snr_half"], 5.0)
        self.assertGreater(vet["shape"]["ingress_frac"], 0.38)

    def test_implied_radius(self):
        rp = classify.implied_radius(0.01, 1.0)  # 1% depth around a solar-radius star
        self.assertAlmostEqual(rp["radius_rearth"], 10.9076, places=2)
        self.assertAlmostEqual(rp["radius_rjup"], 0.973, places=2)
        self.assertIsNone(classify.implied_radius(0.01, None)["radius_rearth"])

    def test_keplerian_duration_accepts_tess_stellar_keys(self):
        # The pipeline stores the stellar radius as radius_rsun; the expected
        # duration must be computed from it (a 3.7 d orbit around the Sun lasts ~3.2 h).
        kp = transit.keplerian_duration(3.7, {"radius_rsun": 1.0, "logg": 4.44})
        self.assertIsNotNone(kp)
        self.assertAlmostEqual(kp["expected_t14_days"] * 24.0, 3.18, delta=0.15)
        self.assertIsNone(transit.keplerian_duration(3.7, {"logg": 4.44}))


def _known_empty(**over):
    base = {
        "target": {"is_toi_host": False, "is_planet_host": False, "toi": [], "planets": []},
        "coordinate_matches": {"toi": [], "planets": []},
        "vsx": [], "asassn": [], "gaia_neighbors": {}, "exofop": {"ok": True, "tois": 0, "ctois": 0, "planets": 0, "has_any": False},
    }
    base.update(over)
    return base


def _fake_planet_inputs(**over):
    events = {
        "n_transits": 4, "n_odd": 2, "n_even": 2, "mean_depth": 0.001, "mean_depth_err": 3e-5,
        "odd_depth": 0.00102, "even_depth": 0.00098, "odd_even_sigma": 0.9, "odd_even_fraction": 0.04,
        "depth_chi2_red": 1.1,
        "per_sector": {"108": {"n_transits": 2, "depth": 0.00098, "depth_err": 4e-5},
                       "109": {"n_transits": 2, "depth": 0.00102, "depth_err": 4e-5}},
    }
    vet = {
        "events": events,
        "secondary": {"phase": 0.6, "depth": 0.00005, "depth_err": 4e-5, "snr": 1.2,
                      "depth_half": 0.00004, "err_half": 4e-5, "snr_half": 1.0},
        "shape": {"ok": True, "depth": 0.00102, "t14": 0.1, "t23": 0.07, "flat_frac": 0.7,
                  "ingress_frac": 0.15, "rchi2": 1.0},
        "centroid": {"dx": 0.001, "dy": 0.001, "significance": 1.2},
        "keplerian": {"expected_t14_days": 0.1, "duration_ratio": 1.0},
    }
    peak = {"period": 3.7, "t0": 10.0, "duration": 0.1, "depth": 0.0008, "depth_snr": 12.0, "power": 12.0}
    stellar = {"radius_rsun": 1.0, "logg": 4.4, "teff": 5700, "tmag": 9.0, "ra": 70.0, "dec": -25.0}
    known = _known_empty()
    for k, v in over.items():
        if k == "events":
            events.update(v)
        elif k == "vet":
            vet.update(v)
        elif k == "peak":
            peak.update(v)
        elif k == "known":
            known = v
        elif k == "secondary":
            vet["secondary"] = v
        elif k == "shape":
            vet["shape"] = v
        elif k == "centroid":
            vet["centroid"] = v
    return stellar, peak, vet, known


class TestClassification(unittest.TestCase):
    def setUp(self):
        self.cfg = config.SurveyConfig()

    def _classify(self, stellar, peak, vet, known, sectors=(108, 109), gaia_var=None):
        return classify.classify_candidate(1, stellar, peak, vet, known, gaia_var, list(sectors), self.cfg)

    def test_clean_signal_is_strong_planet_candidate(self):
        cls = self._classify(*_fake_planet_inputs())
        self.assertEqual(cls["label"], "planet_candidate")
        self.assertEqual(cls["confidence"], "strong")
        self.assertFalse(any(f["severity"] == "hard" for f in cls["flags"]))

    def test_secondary_eclipse_is_eb(self):
        args = _fake_planet_inputs()
        args[2]["secondary"].update({"depth_half": 0.0004, "snr_half": 8.0})
        cls = self._classify(*args)
        self.assertEqual(cls["label"], "eclipsing_binary_candidate")

    def test_odd_even_is_eb(self):
        args = _fake_planet_inputs(events={"odd_even_sigma": 6.0, "odd_even_fraction": 0.5})
        cls = self._classify(*args)
        self.assertEqual(cls["label"], "eclipsing_binary_candidate")

    def test_deep_signal_is_eb(self):
        args = _fake_planet_inputs(events={"mean_depth": 0.05})
        args[2]["shape"].update({"depth": 0.05, "ingress_frac": 0.2})
        cls = self._classify(*args)
        self.assertEqual(cls["label"], "eclipsing_binary_candidate")

    def test_centroid_shift_is_blend(self):
        args = _fake_planet_inputs(centroid={"dx": 0.08, "dy": 0.04, "significance": 7.0})
        cls = self._classify(*args)
        self.assertEqual(cls["label"], "blend_candidate")

    def test_not_transit_shaped_is_inconsistent(self):
        args = _fake_planet_inputs(shape={"ok": True, "depth": 0.00005, "t14": 0.3, "t23": 0.05,
                                          "flat_frac": 0.15, "ingress_frac": 0.42, "rchi2": 1.0})
        cls = self._classify(*args)
        self.assertEqual(cls["label"], "inconsistent_signal")

    def test_known_toi(self):
        known = _known_empty(target={"is_toi_host": True, "is_planet_host": False,
                                     "toi": [{"toi": "123.01", "tfopwg_disp": "PC"}], "planets": []})
        cls = self._classify(*_fake_planet_inputs(known=known))
        self.assertEqual(cls["label"], "known_object")

    def test_exofop_ctoi_is_reported_not_new(self):
        known = _known_empty(exofop={"ok": True, "tois": 0, "ctois": 1, "planets": 0, "has_any": True})
        cls = self._classify(*_fake_planet_inputs(known=known))
        self.assertEqual(cls["label"], "reported_candidate")

    def test_known_vsx_variable(self):
        known = _known_empty(vsx=[{"name": "V1", "type": "ROT", "period_days": 3.0, "separation_arcsec": 1.0}])
        cls = self._classify(*_fake_planet_inputs(known=known))
        self.assertEqual(cls["label"], "known_object")

    def test_duration_anomaly_is_warning_only(self):
        args = _fake_planet_inputs()
        args[2]["keplerian"] = {"expected_t14_days": 0.02, "duration_ratio": 5.0}
        cls = self._classify(*args)
        self.assertEqual(cls["label"], "planet_candidate")
        self.assertEqual(cls["confidence"], "strong")
        self.assertTrue(any(f["code"] == "duration_anomaly" and f["severity"] == "warning" for f in cls["flags"]))

    def test_offphase_8sigma_secondary_is_eb(self):
        sec = {"phase": 0.53, "depth": 0.0018, "depth_err": 0.00012, "snr": 15.0,
               "depth_half": -0.0002, "err_half": 0.00013, "snr_half": -1.4}
        cls = self._classify(*_fake_planet_inputs(secondary=sec))
        self.assertEqual(cls["label"], "eclipsing_binary_candidate")
        self.assertTrue(any(f["code"] == "secondary_eclipse_offphase" and f["severity"] == "hard" for f in cls["flags"]))

    def test_offphase_dip_warning_blocks_moderate(self):
        sec = {"phase": 0.6, "depth": 0.0003, "depth_err": 4.6e-5, "snr": 6.5,
               "depth_half": 0.00002, "err_half": 4e-5, "snr_half": 0.5}
        cls = self._classify(*_fake_planet_inputs(secondary=sec))
        self.assertEqual(cls["label"], "planet_candidate")
        self.assertEqual(cls["confidence"], "low")
        self.assertTrue(any(f["code"] == "secondary_eclipse_scan" and f["severity"] == "warning" for f in cls["flags"]))

    def test_phase_curve_modulation_blocks_moderate(self):
        mod = {"ratio_to_depth": 0.4, "snr": 20.0, "half_range_ppm": 400.0}
        cls = self._classify(*_fake_planet_inputs(vet={"modulation": mod}))
        self.assertEqual(cls["label"], "planet_candidate")
        self.assertEqual(cls["confidence"], "low")
        self.assertTrue(any(f["code"] == "phase_curve_modulation" and f["severity"] == "warning"
                            for f in cls["flags"]))
        # A small modulation (well below 25% of the transit depth) is not flagged.
        mod = {"ratio_to_depth": 0.08, "snr": 20.0, "half_range_ppm": 80.0}
        cls = self._classify(*_fake_planet_inputs(vet={"modulation": mod}))
        self.assertEqual(cls["confidence"], "strong")

    def test_depth_scatter_guard_uses_fractional_rms(self):
        # A large chi2 with tiny fractional RMS is only a warning (long baselines).
        args = _fake_planet_inputs(events={"depth_chi2_red": 7.0, "depth_rms_fraction": 0.05})
        cls = self._classify(*args)
        self.assertTrue(any(f["code"] == "depth_scatter" and f["severity"] == "warning" for f in cls["flags"]))
        self.assertFalse(any(f["code"] == "inconsistent_transit_depths" for f in cls["flags"]))
        # A large chi2 with large fractional RMS is hard inconsistency.
        args = _fake_planet_inputs(events={"depth_chi2_red": 7.0, "depth_rms_fraction": 0.5})
        cls = self._classify(*args)
        self.assertEqual(cls["label"], "inconsistent_signal")
        # The depth-scatter warning blocks 'moderate' for planet candidates.
        args = _fake_planet_inputs(events={"depth_chi2_red": 3.4, "depth_rms_fraction": 0.1})
        cls = self._classify(*args)
        self.assertEqual(cls["label"], "planet_candidate")
        self.assertEqual(cls["confidence"], "low")

    def test_eb_confidence_capped_when_depths_inconsistent(self):
        # Deep primary + phase-0.5 secondary would be a strong binary, but the
        # epoch depths scatter strongly, so confidence must be capped at low.
        args = _fake_planet_inputs(
            events={"n_transits": 4, "n_odd": 2, "n_even": 2, "mean_depth": 0.05,
                    "mean_depth_err": 3e-5, "odd_depth": 0.05, "even_depth": 0.05,
                    "odd_even_sigma": 0.9, "odd_even_fraction": 0.04,
                    "depth_chi2_red": 30.0, "depth_rms_fraction": 0.6},
            secondary={"phase": 0.5, "depth": 0.005, "depth_err": 2e-4, "snr": 25.0,
                       "depth_half": 0.005, "err_half": 2e-4, "snr_half": 25.0},
            peak={"depth_snr": 20.0})
        cls = self._classify(*args)
        self.assertEqual(cls["label"], "eclipsing_binary_candidate")
        self.assertEqual(cls["confidence"], "low")
        self.assertIn("capped at low because the signal's depth or shape", cls["reason"])

    def test_odd_even_with_incoherent_sectors_is_warning_not_eb(self):
        args = _fake_planet_inputs(events={
            "depth_chi2_red": 20.0, "depth_rms_fraction": 0.8,
            "odd_even_sigma": 8.0, "odd_even_fraction": 0.6,
            "per_sector": {"108": {"n_transits": 2, "depth": 0.001, "depth_err": 1e-5},
                           "109": {"n_transits": 2, "depth": 0.0002, "depth_err": 1e-5}},
        })
        cls = self._classify(*args)
        self.assertEqual(cls["label"], "inconsistent_signal")
        self.assertTrue(any(f["code"] == "odd_even_mismatch" and f["severity"] == "warning"
                            for f in cls["flags"]))
        self.assertTrue(any(f["code"] == "sector_inconsistent" and f["severity"] == "hard"
                            for f in cls["flags"]))

    def test_two_transits_cannot_be_moderate(self):
        args = _fake_planet_inputs(events={"n_transits": 2, "n_odd": 1, "n_even": 1, "depth_chi2_red": None})
        cls = self._classify(*args)
        self.assertEqual(cls["label"], "planet_candidate")
        self.assertEqual(cls["confidence"], "low")
        self.assertTrue(any(f["code"] == "two_transits" and f["severity"] == "warning" for f in cls["flags"]))

    def test_single_transit_v_shaped_event_is_low_eb(self):
        args = _fake_planet_inputs(events={"n_transits": 1, "n_odd": 1, "n_even": 0, "depth_chi2_red": None,
                                            "odd_even_sigma": None, "odd_even_fraction": None,
                                            "mean_depth": 0.005, "odd_depth": 0.005, "even_depth": 0.005},
                                   peak={"depth_snr": 30.0})
        args[2]["shape"].update({"depth": 0.005, "t23": 0.02, "flat_frac": 0.3, "ingress_frac": 0.65})
        cls = self._classify(*args)
        self.assertEqual(cls["label"], "eclipsing_binary_candidate")
        self.assertEqual(cls["confidence"], "low")
        self.assertIn("capped at low", cls["reason"])

    def test_single_transit_eb_capped_at_low_despite_two_reasons(self):
        args = _fake_planet_inputs(events={"n_transits": 1, "n_odd": 1, "n_even": 0, "depth_chi2_red": None,
                                            "odd_even_sigma": None, "odd_even_fraction": None,
                                            "mean_depth": 0.005, "odd_depth": 0.005, "even_depth": 0.005},
                                   peak={"depth_snr": 30.0})
        args[2]["secondary"].update({"depth_half": 0.0004, "snr_half": 8.0})
        args[2]["shape"].update({"depth": 0.005, "t23": 0.02, "flat_frac": 0.3, "ingress_frac": 0.65})
        cls = self._classify(*args)
        self.assertEqual(cls["label"], "eclipsing_binary_candidate")
        self.assertEqual(cls["confidence"], "low")

    def test_single_transit_plain_dip_is_weak_not_below_threshold(self):
        args = _fake_planet_inputs(events={"n_transits": 1, "n_odd": 1, "n_even": 0, "depth_chi2_red": None,
                                            "odd_even_sigma": None, "odd_even_fraction": None})
        cls = self._classify(*args)
        self.assertEqual(cls["label"], "weak_signal")
        self.assertEqual(cls["confidence"], "none")
        self.assertIn("Only 1 transit", cls["reason"])
        self.assertNotIn("does not reach", cls["reason"])

    def test_small_offset_high_sigma_centroid_is_warning_only(self):
        cls = self._classify(*_fake_planet_inputs(centroid={"dx": 0.006, "dy": 0.0, "significance": 8.0}))
        self.assertEqual(cls["label"], "planet_candidate")
        self.assertEqual(cls["confidence"], "low")
        self.assertTrue(any(f["code"] == "centroid_high_sigma" and f["severity"] == "warning" for f in cls["flags"]))

    def test_variable_candidate_classification(self):
        ls = {"period": 2.3, "power": 0.5, "fap": 1e-12, "amplitude_ppm": 5000.0}
        v = classify.classify_variability(1, ls, _known_empty(), None, self.cfg)
        self.assertIsNotNone(v)
        self.assertEqual(v["label"], "variable_candidate")
        self.assertFalse(any(f["code"] == "period_at_boundary" for f in v["flags"]))
        known = _known_empty(vsx=[{"name": "V2", "type": "ROT", "separation_arcsec": 1.0}])
        self.assertIsNone(classify.classify_variability(1, ls, known, None, self.cfg))

    def test_variable_at_search_limit_warns(self):
        ls = {"period": 13.0, "power": 0.76, "fap": 1e-20, "amplitude_ppm": 2800.0, "pmax": 13.0}
        v = classify.classify_variability(1, ls, _known_empty(), None, self.cfg)
        self.assertIsNotNone(v)
        self.assertTrue(any(f["code"] == "period_at_boundary" and f["severity"] == "warning" for f in v["flags"]))

    def test_vizier_tsv_parser(self):
        text = (
            "# comment\n\n"
            "OID\tName\tRAJ2000\tDEJ2000\tType\tPeriod\n"
            " \t \tdeg\tdeg\t \td\n"
            "--------\t----\t---------\t---------\t----\t---------\n"
            "   18050\tRR Lyr\t291.36630\t 42.78436\tRRAB\t0.566775\n"
        )
        rows = followup.parse_vizier_tsv(text)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["Name"], "RR Lyr")
        self.assertAlmostEqual(float(rows[0]["Period"]), 0.566775)

    def test_vizier_tsv_parser_skips_unit_token_rows(self):
        # Gaia tables from VizieR start the unit row with "deg", not a blank.
        text = (
            "RA_ICRS\tDE_ICRS\tSource\tGmag\n"
            "deg\tdeg\t \tmag\n"
            "---------\t---------\t-----\t-----\n"
            "071.710662\t-26.308893\t4881312524695567200\t14.5\n"
        )
        rows = followup.parse_vizier_tsv(text)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["Source"], "4881312524695567200")


class TestExtension(unittest.TestCase):
    def test_secondary_scan_does_not_overlap_primary(self):
        rng = np.random.default_rng(5)
        t = np.arange(0.0, 120.0, 2.0 / 1440.0)
        period, t0, duration, depth = 1.0, 0.5, 0.15, 0.002
        ph = ((t - t0 + 0.5 * period) % period) - 0.5 * period
        flux = 1.0 - depth * (np.abs(ph) <= 0.5 * duration) + rng.normal(0, 2e-4, len(t))
        sec = transit.secondary_eclipse(t, flux, period, t0, duration)
        # An overlapping secondary box would re-measure the primary transit itself.
        self.assertLess(sec["snr"], 4.0)
        self.assertIsNotNone(sec["depth_half"])
        self.assertLess(abs(sec["depth_half"]) / depth, 0.2)

    def test_candidate_periods_from_record(self):
        old = {"signal": {"period_days": 5.0, "t0": 10.0, "duration_hours": 2.4},
               "alternates": [{"period_days": 2.5}, {"period_days": 10.2}],
               "bls": {"peaks": [{"period": 5.01, "duration": 0.1}, {"period": 7.7, "duration": 0.12}]}}
        cands = extension.candidate_periods_from_record(old)
        self.assertEqual(cands[0]["source"], "primary")
        self.assertTrue(cands[0]["is_primary_base"])
        ps = [c["period"] for c in cands]
        self.assertTrue(any(abs(p - 10.0) < 1e-9 for p in ps))  # 2x primary
        self.assertFalse(any(abs(p - 5.01) < 1e-6 for p in ps))  # deduped against 5.0
        self.assertTrue(any(abs(p - 7.7) < 1e-9 for p in ps))
        self.assertEqual(extension.candidate_periods_from_record({"signal": {}}), [])

    def test_refine_ephemeris_recovers_period_on_long_baseline(self):
        rng = np.random.default_rng(11)
        t = np.arange(0.0, 500.0, 10.0 / 1440.0)
        p_true, dur, depth, t0 = 3.2145, 0.08, 0.002, 1.3
        ph = ((t - t0 + 0.5 * p_true) % p_true) - 0.5 * p_true
        flux = 1.0 - depth * (np.abs(ph) <= 0.5 * dur) + rng.normal(0.0, 4e-4, len(t))
        res = extension.refine_ephemeris(t, flux, 4e-4, p_true * 1.0008, dur)
        self.assertIsNotNone(res)
        self.assertAlmostEqual(res["period"], p_true, delta=3e-5)
        self.assertAlmostEqual(res["duration"], dur, delta=0.03)
        self.assertGreater(res["depth_snr"], 20.0)
        self.assertGreater(res["n_periods_tested"], 10)
        # A period longer than half the baseline cannot be refined.
        self.assertIsNone(extension.refine_ephemeris(t, flux, 4e-4, 600.0, dur))

    def test_choose_primary_requires_two_detected_epochs(self):
        def cand(depth_snr, ndet, bls_snr=10.0, primary=False):
            return {"peak": {"depth_snr": bls_snr}, "is_primary_base": primary,
                    "summary": {"n_detections": ndet, "mean_depth": 0.001, "mean_depth_err": 3e-5,
                                "depth_snr": depth_snr}}
        # The strongest BLS peak with only one detected epoch must not be chosen.
        chosen, mode = extension._choose_primary([cand(3.0, 1, 20.0, True), cand(9.0, 3, 9.0)])
        self.assertEqual(mode, "periodic_signal")
        self.assertEqual(chosen["peak"]["depth_snr"], 9.0)
        # Ranking uses the mean event-depth significance, not the raw BLS SNR:
        # a period that predicts empty epochs gets a diluted mean depth.
        chosen, mode = extension._choose_primary([cand(6.5, 3, 10.5, True), cand(10.0, 5, 10.2)])
        self.assertEqual(chosen["peak"]["depth_snr"], 10.2)
        # With no periodic signal the refined old primary is tested instead.
        chosen, mode = extension._choose_primary([cand(3.0, 1, 8.0, True), cand(2.0, 0, 6.0)])
        self.assertEqual(mode, "no_periodic_signal")
        self.assertTrue(chosen["is_primary_base"])

    def test_folded_modulation_measures_out_of_transit_variation(self):
        rng = np.random.default_rng(7)
        t = np.arange(0.0, 60.0, 2.0 / 1440.0)
        period, t0, duration, depth = 2.0, 0.4, 0.1, 0.001
        ph = ((t - t0 + 0.5 * period) % period) - 0.5 * period
        transit = -depth * (np.abs(ph) <= 0.5 * duration)
        flat = 1.0 + transit + rng.normal(0.0, 2e-4, len(t))
        mod = transit_mod.folded_modulation(t, flat, period, t0, duration, depth)
        self.assertIsNotNone(mod)
        self.assertLess(mod["ratio_to_depth"], 0.25)
        # A smooth out-of-transit cosine at the same period is detected.
        wave = 1.0 + 0.0006 * np.cos(2 * np.pi * (t - t0) / period) + transit + rng.normal(0.0, 2e-4, len(t))
        mod2 = transit_mod.folded_modulation(t, wave, period, t0, duration, depth)
        self.assertIsNotNone(mod2)
        self.assertGreater(mod2["ratio_to_depth"], 0.25)
        self.assertGreater(mod2["snr"], 5.0)


class TestCoherenceAndBackup(unittest.TestCase):
    def test_coherence_helper_demotes_eb_with_no_independent_reason(self):
        flags = [
            {"code": "odd_even_mismatch", "severity": "hard", "detail": "odd/even depth difference"},
            {"code": "phase_curve_modulation", "severity": "warning", "detail": "modulated"},
        ]
        label, conf, reason = classify.coherence_postprocess(
            flags, "eclipsing_binary_candidate", "strong", "old reason", 10)
        self.assertEqual(label, "inconsistent_signal")
        self.assertEqual(conf, "low")
        self.assertIn("not independent", reason)
        self.assertNotIn("indicators: .", reason)
        self.assertEqual(flags[0]["severity"], "warning")

    def test_unchanged_record_applies_eb_cap_and_odd_even_downgrade(self):
        old = {
            "tic": 1, "label": "eclipsing_binary_candidate", "confidence": "strong",
            "reason": "Eclipsing-binary indicators: V-shaped eclipse; odd/even depth mismatch.",
            "flags": [
                {"code": "v_shaped", "severity": "hard", "detail": "V-shaped"},
                {"code": "odd_even_mismatch", "severity": "hard", "detail": "odd/even"},
                {"code": "inconsistent_transit_depths", "severity": "hard", "detail": "scatter"},
                {"code": "sector_inconsistent", "severity": "hard", "detail": "sectors"},
            ],
            "signal": {"n_transits": 8, "snr": 100.0},
        }
        rec = extension._unchanged_record(old, {"status": "no_extra_sectors"})
        self.assertEqual(rec["label"], "eclipsing_binary_candidate")
        self.assertEqual(rec["confidence"], "low")
        self.assertEqual(rec["reason"], "Eclipsing-binary indicators: V-shaped eclipse. "
                         "Confidence is capped at low because the signal's depth or shape is not "
                         "consistent across epochs or sectors.")
        severities = {f["code"]: f["severity"] for f in rec["flags"]}
        self.assertEqual(severities["odd_even_mismatch"], "warning")
        self.assertEqual(old["confidence"], "strong")  # input not mutated

    def test_extend_refuses_extended_raw_as_54d_backup(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = pathlib.Path(td)
            raw = tmp / "vetted_raw.json"
            raw.write_text(json.dumps([{"tic": 1, "status": "ok", "extension": {"status": "ok"}}]))
            with mock.patch.object(extension, "EXT_BASE_PATH", tmp / "vetted_54d.json"), \
                 mock.patch.object(extension, "EXT_RAW_PATH", raw):
                with self.assertRaises(FileNotFoundError):
                    extension.extend_followup(config.DEFAULT_CONFIG, force=True)


EXPECTED_CSV_COLUMNS = [
    "id", "label", "confidence", "tic", "ra_deg", "dec_deg", "tmag", "teff_k", "logg", "radius_rsun",
    "period_days", "t0_btjd", "duration_hours", "depth_ppm", "bls_depth_ppm", "snr", "n_transits",
    "odd_even_sigma", "secondary_snr_half", "ingress_frac", "centroid_sigma",
    "radius_rearth_if_on_target", "radius_rjup_if_on_target", "sectors", "n_sectors", "n_extra_sectors",
    "baseline_days", "baseline_years", "extended_status", "initial_period_days", "refined_period_days",
    "initial_transits", "extended_transits", "exofop_tois", "exofop_ctois", "flag_codes", "reason",
]


def _extension_block(status, *, extra_sectors=(), expected=(), failed=(), initial_label=None,
                     initial_period=5.0, initial_transits=10, refined=None, new_transits=None,
                     candidates=None):
    block = {
        "status": status,
        "extra_sectors": list(extra_sectors),
        "extra_sectors_expected": list(expected),
        "extra_failed": list(failed),
        "n_extra_sectors": len(extra_sectors),
        "n_extra_sectors_expected": len(expected),
        "initial": {
            "label": initial_label,
            "period_days": initial_period,
            "n_transits": initial_transits,
        },
    }
    if refined is not None:
        block["refined"] = refined
    if new_transits is not None:
        block["new_transits"] = new_transits
    if candidates is not None:
        block["candidates_evaluated"] = candidates
    return block


def _report_record(tic, candidate_id, label, confidence, *, extension=None, baseline_days=54.0,
                   sectors_used=None, period_days=5.0, n_transits=10, flags=None):
    return {
        "id": candidate_id, "tic": tic, "status": "ok",
        "label": label, "confidence": confidence, "reason": "Fixture reason.",
        "flags": list(flags or []),
        "stellar": {"ra": 70.1, "dec": -25.2, "tmag": 9.5, "teff": 5700.0, "logg": 4.4,
                    "radius_rsun": 1.0},
        "signal": {
            "period_days": period_days, "t0": 10.0, "duration_hours": 2.5,
            "depth_ppm": 1200.0, "bls_depth_ppm": 1100.0, "snr": 12.5,
            "n_transits": n_transits, "odd_even_sigma": 0.8,
        },
        "shape": {"ingress_frac": 0.15},
        "secondary": {"snr_half": 0.9},
        "centroid": {"significance": 1.1},
        "planet_if_on_target": {"radius_rearth": 1.2, "radius_rjup": 0.11},
        "known": {"exofop": {"tois": 0, "ctois": 0}},
        "sectors_used": list(sectors_used or [108, 109]),
        "baseline_days": baseline_days,
        "extension": extension or {},
    }


def _report_fixture():
    """Two ok extensions, one not-covered, one no-candidate and one no-extra-sector star."""
    vetted = [
        _report_record(
            1001, "OSO-001", "planet_candidate", "strong",
            baseline_days=2900.0, sectors_used=[5, 6, 27, 108, 109], period_days=5.0, n_transits=10,
            extension=_extension_block(
                "ok", extra_sectors=[5, 6, 27], expected=[5, 6, 27, 40],
                failed=[{"sector": 40, "error": "timeout", "stage": "download"}],
                initial_label="planet_candidate", initial_period=5.0, initial_transits=10,
                refined={"period_days": 5.01, "period_change_fraction": 0.002, "n_transits": 18},
                new_transits=8,
                candidates=[{"source": "primary", "chosen": True},
                            {"source": "2x primary", "chosen": False}],
            ),
        ),
        _report_record(
            1002, "OSO-002", "eclipsing_binary_candidate", "strong",
            baseline_days=2500.0, sectors_used=[22, 108, 109], period_days=3.0, n_transits=12,
            flags=[{"code": "secondary_eclipse_offphase", "severity": "hard", "detail": "secondary"},
                   {"code": "odd_even_mismatch", "severity": "hard", "detail": "odd/even"}],
            extension=_extension_block(
                "ok", extra_sectors=[22], expected=[22],
                initial_label="planet_candidate", initial_period=3.0, initial_transits=12,
                refined={"period_days": 2.999, "period_change_fraction": -0.0003, "n_transits": 9},
                new_transits=-3, candidates=[{"source": "primary", "chosen": True}],
            ),
        ),
        _report_record(
            1003, "OSO-003", "planet_candidate", "moderate",
            baseline_days=100.0, sectors_used=[31, 32, 108, 109], period_days=4.0, n_transits=4,
            extension=_extension_block(
                "not_covered", extra_sectors=[31, 32], expected=[31, 32, 44],
                failed=[{"sector": 44, "error": "too few cadences", "stage": "cleaning"}],
                initial_label="planet_candidate", initial_period=4.0, initial_transits=4,
                candidates=[{"source": "primary", "chosen": True},
                            {"source": "2x primary", "chosen": False},
                            {"source": "alternate 1", "chosen": False}],
            ),
        ),
        _report_record(
            1004, "OSO-004", "weak_signal", "none",
            baseline_days=400.0, sectors_used=[60, 108, 109], period_days=6.0, n_transits=2,
            extension=_extension_block(
                "no_transit_candidate", extra_sectors=[60], expected=[60],
                initial_label="weak_signal", initial_period=6.0, initial_transits=2, candidates=[],
            ),
        ),
        _report_record(
            1005, "OSO-005", "known_object", "none",
            baseline_days=54.0, sectors_used=[108, 109], period_days=2.0, n_transits=8,
            extension=_extension_block(
                "no_extra_sectors",
                failed=[{"sector": None, "error": "listing failed", "stage": "survey sectors"}],
                initial_label="known_object", initial_period=2.0, initial_transits=8,
            ),
        ),
        {"status": "error", "tic": 1006, "extension": {"status": "error"}},
    ]
    records = [
        {"status": "ok", "tic": 1001, "ra": 70.1, "dec": -25.2, "n_clean": 4000, "flat_scatter_ppm": 300.0,
         "bls": {"peaks": [{"period": 5.0, "depth_snr": 12.5, "depth": 0.0011}]},
         "ls": {"period": 3.0, "power": 0.2, "amplitude_ppm": 500.0},
         "stellar": {"tmag": 9.5, "teff": 5700.0, "logg": 4.4, "radius_rsun": 1.0}},
        {"status": "ok", "tic": 1002}, {"status": "ok", "tic": 1003}, {"status": "ok", "tic": 1004},
        {"status": "error", "tic": 1005, "error": "no usable light curves"},
    ]
    return vetted, records


def _not_covered_loaded():
    stitched = {
        "time": np.arange(0.0, 100.0, 1.0),
        "flux": np.ones(100),
        "sector": np.full(100, 27, dtype=int),
        "resid": np.linspace(-1e-4, 1e-4, 100),
        "sectors": [27, 108, 109],
        "n_points": 100,
        "baseline_days": 700.0,
        "per_sector": {"27": {"n_points": 100}},
        "cent1": np.zeros(100),
        "cent2": np.zeros(100),
    }
    return {
        "stitched": stitched,
        "base_sectors": [108, 109],
        "extra_expected": [27],
        "extra_used": [27],
        "failed": [],
    }


def _not_covered_evaluate(time, flux, sector, base, sigma):
    """One covered transit and no individually detected epoch -> not covered."""
    return {
        "peak": {"period": base["period"] + 0.0003, "t0": 10.0, "duration": 0.1,
                 "depth": 0.001, "depth_snr": 8.0},
        "summary": {"n_transits": 1, "n_detections": 0, "mean_depth": 0.001,
                    "mean_depth_err": 3e-5, "depth_snr": 3.0},
        "source": base["source"],
        "is_primary_base": base["is_primary_base"],
        "base_period_days": base["period"],
        "base_duration_hours": base["duration_hours"],
    }


class TestReportExport(unittest.TestCase):
    def _run_report(self, td):
        root = pathlib.Path(td)
        results = root / "results"
        web_data = root / "web_data"
        results.mkdir()
        web_data.mkdir(parents=True)
        vetted, records = _report_fixture()
        cats = {"toi": [], "planets": [], "meta": {"generated_at": "2026-12-28T00:00:00Z"}}
        with mock.patch.object(config, "RESULTS_DIR", results), \
             mock.patch.object(config, "WEB_DATA_DIR", web_data), \
             mock.patch.object(config, "ensure_dirs", lambda: None):
            summary = report.write_report(
                config.SurveyConfig(), {"n_selected": 4}, records, {"n_ok": 4}, vetted, None, cats,
            )
        return summary, results, web_data

    def test_extension_summary_block_counts_and_aggregates(self):
        with tempfile.TemporaryDirectory() as td:
            summary, results, web_data = self._run_report(td)
            ext = summary["survey"]["followup"]["extension"]
            self.assertEqual(ext["survey_sectors"], [108, 109])
            self.assertEqual(ext["extra_sector_range"], [1, 107])
            self.assertEqual(ext["n_targets"], 5)
            self.assertEqual(ext["n_with_extra_sectors"], 4)
            self.assertEqual(ext["n_without_extra_sectors"], 1)
            self.assertEqual(ext["n_extra_light_curves"], 7)
            self.assertEqual(ext["n_extra_light_curves_expected"], 9)
            self.assertEqual(ext["n_extra_light_curves_failed"], 2)
            self.assertEqual(ext["status_counts"], {
                "ok": 2, "not_covered": 1, "no_transit_candidate": 1, "no_extra_sectors": 1,
            })
            self.assertEqual(ext["n_revetted_extended"], 2)
            self.assertEqual(ext["n_not_covered"], 1)
            self.assertEqual(ext["n_no_transit_candidate"], 1)
            self.assertEqual(ext["n_targets_more_transits"], 1)
            self.assertEqual(ext["n_targets_fewer_transits"], 1)
            self.assertEqual(ext["n_new_transits"], 8)
            self.assertEqual(ext["n_lost_transits"], 3)
            self.assertEqual(ext["n_net_transits"], 5)
            self.assertEqual(ext["n_ephemerides_refined"], 2)
            self.assertEqual(ext["n_candidates_checked"], 6)
            self.assertEqual(ext["n_periods_changed"], 1)
            self.assertEqual(ext["n_labels_changed"], 1)
            self.assertEqual(ext["label_changes"], [{
                "id": "OSO-002", "tic": 1002, "from": "planet_candidate",
                "to": "eclipsing_binary_candidate", "confidence": "strong",
            }])
            self.assertEqual(ext["extra_sectors"], [5, 6, 22, 27, 31, 32, 60])
            self.assertEqual(ext["all_sectors"], [5, 6, 22, 27, 31, 32, 60, 108, 109])
            self.assertEqual(ext["median_baseline_years"], 1.1)
            self.assertEqual(ext["max_baseline_years"], 7.94)
            self.assertEqual(ext["n_targets_multi_year"], 3)
            self.assertEqual(ext["total_light_curves"], 17)
            for path in (results / "summary.json", web_data / "summary.json"):
                on_disk = json.loads(path.read_text())
                self.assertEqual(on_disk["survey"]["followup"]["extension"], ext)

    def test_candidate_csv_columns_and_extension_rows(self):
        with tempfile.TemporaryDirectory() as td:
            _, results, web_data = self._run_report(td)
            for path in (results / "candidates.csv", web_data / "candidates.csv"):
                rows = {}
                with path.open(newline="") as fh:
                    reader = csv.DictReader(fh)
                    self.assertEqual(reader.fieldnames, EXPECTED_CSV_COLUMNS)
                    for row in reader:
                        self.assertNotIn(None, row)  # no extra unnamed columns
                        rows[row["id"]] = row
                self.assertEqual(set(rows), {"OSO-001", "OSO-002", "OSO-003", "OSO-004", "OSO-005"})
                a = rows["OSO-001"]
                self.assertEqual(a["sectors"], "5,6,27,108,109")
                self.assertEqual(a["n_sectors"], "5")
                self.assertEqual(a["n_extra_sectors"], "3")
                self.assertEqual(a["extended_status"], "ok")
                self.assertEqual(a["initial_period_days"], "5.0")
                self.assertEqual(a["refined_period_days"], "5.01")
                self.assertEqual(a["initial_transits"], "10")
                self.assertEqual(a["extended_transits"], "18")
                self.assertAlmostEqual(float(a["baseline_years"]), 2900.0 / 365.25, places=3)
                b = rows["OSO-002"]
                self.assertEqual(b["extended_status"], "ok")
                self.assertEqual(b["n_extra_sectors"], "1")
                self.assertEqual(b["refined_period_days"], "2.999")
                self.assertEqual(b["extended_transits"], "9")
                self.assertEqual(b["flag_codes"], "secondary_eclipse_offphase;odd_even_mismatch")
                c = rows["OSO-003"]
                self.assertEqual(c["extended_status"], "not_covered")
                self.assertEqual(c["n_extra_sectors"], "2")
                self.assertEqual(c["initial_period_days"], "4.0")
                self.assertEqual(c["refined_period_days"], "")
                self.assertEqual(c["initial_transits"], "4")
                self.assertEqual(c["extended_transits"], "")
                self.assertEqual(rows["OSO-004"]["extended_status"], "no_transit_candidate")
                self.assertEqual(rows["OSO-004"]["refined_period_days"], "")
                self.assertEqual(rows["OSO-005"]["extended_status"], "no_extra_sectors")
                self.assertEqual(rows["OSO-005"]["n_extra_sectors"], "0")
                self.assertEqual(rows["OSO-005"]["extended_transits"], "")

    def test_candidate_row_without_extension_keeps_columns(self):
        row = report._candidate_row(_report_record(
            2001, "OSO-901", "weak_signal", "none", period_days=7.0, n_transits=1,
        ))
        self.assertEqual(list(row), EXPECTED_CSV_COLUMNS)
        self.assertEqual(row["id"], "OSO-901")
        self.assertIsNone(row["n_extra_sectors"])
        self.assertIsNone(row["extended_status"])
        self.assertIsNone(row["initial_period_days"])
        self.assertIsNone(row["refined_period_days"])
        self.assertIsNone(row["initial_transits"])
        self.assertIsNone(row["extended_transits"])


class TestExtendPath(unittest.TestCase):
    def test_cli_extend_passes_options_to_extend_followup(self):
        with mock.patch.object(cli.logging, "basicConfig"), \
             mock.patch.object(cli.changes, "record_run"), \
             mock.patch.object(cli.extension, "extend_followup") as run:
            self.assertEqual(cli.main(["extend", "--limit", "3", "--workers", "2", "--force"]), 0)
        run.assert_called_once_with(config.DEFAULT_CONFIG, limit=3, force=True, workers=2)

    def test_cli_extend_defaults(self):
        with mock.patch.object(cli.logging, "basicConfig"), \
             mock.patch.object(cli.changes, "record_run"), \
             mock.patch.object(cli.extension, "extend_followup") as run:
            self.assertEqual(cli.main(["extend"]), 0)
        run.assert_called_once_with(config.DEFAULT_CONFIG, limit=None, force=False, workers=None)

    def test_cli_extend_writes_not_covered_result_from_real_branch(self):
        # End to end through argv -> cmd_extend -> extend_followup -> extend_one:
        # only the light-curve load and candidate evaluation are stubbed.
        base_record = _report_record(42, "OSO-001", "planet_candidate", "moderate",
                                     period_days=5.0, n_transits=6)
        with tempfile.TemporaryDirectory() as td:
            tmp = pathlib.Path(td)
            base_path = tmp / "vetted_54d.json"
            raw_path = tmp / "vetted_raw.json"
            cache = tmp / "cache"
            base_path.write_text(json.dumps([base_record, {"status": "error", "tic": 43}]))
            with mock.patch.object(cli.logging, "basicConfig"), \
                 mock.patch.object(cli.changes, "record_run"), \
                 mock.patch.object(extension, "EXT_BASE_PATH", base_path), \
                 mock.patch.object(extension, "EXT_RAW_PATH", raw_path), \
                 mock.patch.object(extension, "EXT_CACHE", cache), \
                 mock.patch.object(extension, "EXT_SECTORS_CACHE", cache / "sectors"), \
                 mock.patch.object(extension, "load_extended_lightcurve", return_value=_not_covered_loaded()), \
                 mock.patch.object(extension, "_evaluate_candidate", side_effect=_not_covered_evaluate) as evaluate, \
                 mock.patch.object(config, "ensure_dirs", lambda: None):
                self.assertEqual(cli.main(["extend", "--force"]), 0)
            self.assertEqual(evaluate.call_count, 2)
            written = json.loads(raw_path.read_text())
            cached = json.loads((cache / "tic_42.json").read_text())
        self.assertEqual(len(written), 1)
        rec = written[0]
        self.assertEqual(rec["id"], "OSO-001")
        self.assertEqual(rec["tic"], 42)
        self.assertEqual(rec["label"], "planet_candidate")
        self.assertEqual(rec["confidence"], "moderate")
        self.assertEqual(rec["signal"]["period_days"], 5.0)
        ext = rec["extension"]
        self.assertEqual(ext["status"], "not_covered")
        self.assertIn("no usable data at the predicted transit times", ext["note"])
        self.assertEqual(ext["initial"]["label"], "planet_candidate")
        self.assertEqual(ext["initial"]["period_days"], 5.0)
        self.assertEqual([c["source"] for c in ext["candidates_evaluated"]], ["primary", "2x primary"])
        self.assertEqual([c["chosen"] for c in ext["candidates_evaluated"]], [True, False])
        self.assertAlmostEqual(ext["candidates_evaluated"][0]["period_days"], 5.0003, places=6)
        self.assertEqual(cached["extension"]["status"], "not_covered")
        self.assertTrue(cached["extension"]["candidates_evaluated"][0]["chosen"])

    def test_extend_one_not_covered_keeps_54d_result(self):
        old = _report_record(77, "OSO-077", "planet_candidate", "moderate",
                             period_days=5.0, n_transits=6)
        with tempfile.TemporaryDirectory() as td:
            cache = pathlib.Path(td)
            with mock.patch.object(extension, "EXT_CACHE", cache), \
                 mock.patch.object(extension, "load_extended_lightcurve", return_value=_not_covered_loaded()), \
                 mock.patch.object(extension, "_evaluate_candidate", side_effect=_not_covered_evaluate) as evaluate:
                rec = extension.extend_one(old, config.DEFAULT_CONFIG, force=True)
            cached = json.loads((cache / "tic_77.json").read_text())
        self.assertEqual(evaluate.call_count, 2)
        self.assertEqual(rec["label"], "planet_candidate")
        self.assertEqual(rec["confidence"], "moderate")
        self.assertEqual(rec["signal"]["period_days"], 5.0)
        self.assertEqual(rec["signal"]["n_transits"], 6)
        self.assertEqual(rec["sectors_used"], [27, 108, 109])
        self.assertEqual(rec["baseline_days"], 700.0)
        self.assertNotIn("id", rec)
        ext = rec["extension"]
        self.assertEqual(ext["status"], "not_covered")
        self.assertIn("no usable data at the predicted transit times", ext["note"])
        self.assertEqual(ext["extra_sectors"], [27])
        self.assertEqual(ext["n_extra_sectors"], 1)
        self.assertEqual(ext["n_extra_sectors_expected"], 1)
        self.assertEqual(ext["n_sectors"], 3)
        self.assertAlmostEqual(ext["baseline_years_extended"], 700.0 / 365.25)
        evaluated = ext["candidates_evaluated"]
        self.assertEqual([c["source"] for c in evaluated], ["primary", "2x primary"])
        self.assertEqual([c["chosen"] for c in evaluated], [True, False])
        self.assertAlmostEqual(evaluated[0]["period_days"], 5.0003, places=6)
        self.assertEqual(evaluated[0]["base_period_days"], 5.0)
        self.assertEqual(evaluated[0]["n_transits"], 1)
        self.assertEqual(evaluated[0]["n_detections"], 0)
        self.assertAlmostEqual(evaluated[0]["depth_ppm"], 1000.0)
        self.assertAlmostEqual(evaluated[0]["bls_snr"], 8.0)
        self.assertAlmostEqual(evaluated[0]["duration_hours"], 2.4)
        self.assertEqual(cached["extension"]["status"], "not_covered")
        self.assertTrue(cached["extension"]["candidates_evaluated"][0]["chosen"])


def _write_synthetic_tpf(path, *, depth=0.003, neighbor=None, neighbor_flux=0.1, n_days=6.0,
                         t0=2.5, period=100.0, duration=0.2, noise_ppm=400.0, drift=0.05,
                         gap=None, seed=1, ny=11, nx=11):
    """Write a small SPOC-like TPF with a drifting PSF, a transit and optional gaps."""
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
        if neighbor is not None:
            img = img + neighbor_flux * f0 * gauss(cx + neighbor[0] + px[i], cy + neighbor[1] + py[i])
            img = img - depth * neighbor_flux * f0 * in_tr[i] * gauss(
                cx + neighbor[0] + px[i], cy + neighbor[1] + py[i],
            )
        else:
            img = img - depth * f0 * in_tr[i] * gauss(cx + px[i], cy + py[i])
        flux[i] = img
    flux += rng.normal(0.0, noise_ppm * 1e-6 * f0 / 2.0, flux.shape)
    quality = np.zeros(len(t), dtype=np.int32)
    if gap is not None:
        in_gap = (t >= gap[0]) & (t <= gap[1])
        flux[in_gap] = 0.0
        quality[in_gap] = 32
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


class TestPixelCheck(unittest.TestCase):
    def test_tpf_url_listing_and_local_cache(self):
        fname = "tess2018319095959-s0005-0000000121589312-0125-s_tp.fits"
        url = pixel.tpf_s3_url(fname)
        self.assertTrue(url.endswith(fname))
        self.assertIn("/tess/public/tid/s0005/0000/0001/2158/9312/", url)
        with self.assertRaises(ValueError):
            pixel.tpf_s3_url("tess2018319095959-s0005-0000000121589312-0125-s_lc.fits")
        prefix = "tess/public/tid/s0005/0000/0001/2158/9312/"
        xml = ("<ListBucketResult>"
               f"<Contents><Key>{prefix}{fname}</Key></Contents>"
               f"<Contents><Key>{prefix}tess2018319095959-s0005-0000000121589312-0125-s_lc.fits</Key></Contents>"
               f"<Contents><Key>{prefix}tess2018319095959-s0005-0000000121589312-0125-s_tp.fits.gz</Key></Contents>"
               "</ListBucketResult>")
        with mock.patch.object(pixel, "http_get", return_value=xml.encode()) as get:
            products = pixel.list_tpf_products(121589312, 5)
        self.assertEqual([p["filename"] for p in products], [fname])
        self.assertIn("prefix=", get.call_args[0][0])
        with tempfile.TemporaryDirectory() as td:
            raw = pathlib.Path(td)
            (raw / fname).write_bytes(b"")
            with mock.patch.object(pixel, "RAW_DIR", raw), mock.patch.object(pixel, "http_get") as get:
                path = pixel.fetch_tpf(121589312, 5)
            self.assertEqual(path.name, fname)
            get.assert_not_called()

    def test_read_tpf_filters_quality_and_uses_optimal_aperture(self):
        with tempfile.TemporaryDirectory() as td:
            path = pathlib.Path(td) / "tess2026000000000-s0001-0000000000000042-0001-s_tp.fits"
            _write_synthetic_tpf(path, n_days=1.0, t0=0.5, gap=(0.2, 0.3), ny=13, nx=11)
            tpf = pixel.read_tpf(path)
            self.assertEqual(tpf["aperture"].shape, (13, 11))
            self.assertEqual(int(tpf["aperture"].sum()), 25)
            self.assertEqual(tpf["flux"].shape[1:], (13, 11))
            self.assertFalse(np.any((tpf["time"] >= 0.2) & (tpf["time"] <= 0.3)))
            self.assertLess(tpf["n_clean"], 720)
            self.assertAlmostEqual(tpf["pixel_scale_arcsec"], 0.00586 * 3600.0, places=3)
            self.assertAlmostEqual(tpf["timedel_s"], 120.0, places=6)

    def test_synthetic_on_target_recovers_depth_and_position(self):
        with tempfile.TemporaryDirectory() as td:
            path = pathlib.Path(td) / "on.fits"
            _write_synthetic_tpf(path, depth=0.003, t0=2.5, n_days=6.0, ny=13, nx=11)
            tpf = pixel.read_tpf(path)
            sec = pixel.measure_sector(
                tpf, period=100.0, t0=2.5, duration=0.2, sector=1,
                n_controls=100, rng=np.random.default_rng(1),
            )
            self.assertEqual(sec["status"], "ok")
            self.assertEqual(sec["calibration"], "control_epochs")
            self.assertEqual(sec["n_transits"], 1)
            self.assertEqual(sec["n_controls"], 100)
            self.assertAlmostEqual(sec["amplitude_ppm"], 3000.0, delta=120.0)
            self.assertGreater(sec["amplitude_snr"], 20.0)
            self.assertLess(sec["offset_px"], 0.15)
            comb = pixel.combine_sector_results([sec])
            self.assertEqual(comb["verdict"], "on_target")
            self.assertFalse(any(f["code"] == "partial_transit_coverage" for f in comb["flags"]))

    def test_synthetic_off_target_is_flagged(self):
        with tempfile.TemporaryDirectory() as td:
            path = pathlib.Path(td) / "off.fits"
            _write_synthetic_tpf(
                path, depth=0.05, neighbor=(2.5, 0.0), neighbor_flux=0.1, t0=2.5, n_days=6.0,
            )
            tpf = pixel.read_tpf(path)
            sec = pixel.measure_sector(
                tpf, period=100.0, t0=2.5, duration=0.2, sector=1,
                n_controls=100, rng=np.random.default_rng(2),
            )
            self.assertEqual(sec["status"], "ok")
            # The first-order gradient fit over-estimates offsets near a pixel,
            # but the direction and the >1 px off-target flag are clear.
            self.assertGreater(sec["dx_px"], 1.5)
            self.assertLess(abs(sec["dy_px"]), 0.5)
            comb = pixel.combine_sector_results([sec])
            self.assertEqual(comb["verdict"], "off_target")
            self.assertTrue(any(f["code"] == "off_target_dimming" for f in comb["flags"]))

    def test_single_epoch_measure_sector_uses_one_epoch(self):
        with tempfile.TemporaryDirectory() as td:
            path = pathlib.Path(td) / "single.fits"
            _write_synthetic_tpf(path, depth=0.003, t0=2.5, n_days=6.0, ny=13, nx=11)
            tpf = pixel.read_tpf(path)
            sec = pixel.measure_sector(
                tpf, None, 2.5, 0.2, sector=1, n_controls=100,
                rng=np.random.default_rng(5),
            )
            self.assertEqual(sec["status"], "ok")
            self.assertEqual(sec["calibration"], "control_epochs")
            self.assertEqual(sec["n_predicted_transits"], 1)
            self.assertEqual(sec["n_transits"], 1)
            self.assertEqual(sec["transits"][0]["epoch"], 0)
            self.assertAlmostEqual(sec["transits"][0]["tc"], 2.5, places=9)
            self.assertAlmostEqual(sec["amplitude_ppm"], 3000.0, delta=120.0)
            self.assertGreater(sec["amplitude_snr"], 20.0)
            self.assertLess(sec["offset_px"], 0.15)
            comb = pixel.combine_sector_results([sec])
            self.assertEqual(comb["verdict"], "on_target")
            not_cov = pixel.measure_sector(
                tpf, None, 50.0, 0.2, sector=2, n_controls=20,
            )
            self.assertEqual(not_cov["status"], "not_covered")
            self.assertEqual(not_cov["n_predicted_transits"], 0)
            self.assertIn("event epoch", not_cov["note"])

    def test_check_single_event_uses_cached_tpf_without_network(self):
        with tempfile.TemporaryDirectory() as td:
            raw = pathlib.Path(td) / "raw"
            raw.mkdir()
            fname = "tess2026000000000-s0001-0000000000000042-0001-s_tp.fits"
            _write_synthetic_tpf(raw / fname, depth=0.003, t0=2.5, n_days=6.0)
            rec = {"id": "OSO-050", "tic": 42, "star_label": "inconsistent_signal",
                   "sector": 1, "tc_btjd": 2.5, "duration_hours": 4.8, "t14_days": 0.2}
            with mock.patch.object(pixel, "RAW_DIR", raw), \
                 mock.patch.object(pixel, "http_get", side_effect=RuntimeError("network disabled")):
                out = pixel.check_single_event(rec, n_controls=60)
            self.assertEqual(out["status"], "ok")
            self.assertEqual(out["verdict"], "on_target")
            self.assertTrue(out["single_event"])
            self.assertEqual(out["sectors_used"], [1])
            self.assertEqual(out["n_transits"], 1)
            self.assertEqual(len(out["sectors"]), 1)
            self.assertEqual(out["sectors"][0]["tpf_source"], "cache")
            self.assertEqual(out["sectors"][0]["tpf_file"], fname)
            self.assertAlmostEqual(out["amplitude_ppm"], 3000.0, delta=150.0)
            bad = pixel.check_single_event({"id": "OSO-999", "tic": 42})
            self.assertEqual(bad["status"], "error")
            self.assertEqual(bad["verdict"], "no_data")
            empty_raw = pathlib.Path(td) / "empty"
            empty_raw.mkdir()
            with mock.patch.object(pixel, "RAW_DIR", empty_raw), \
                 mock.patch.object(pixel, "http_get", side_effect=RuntimeError("network disabled")):
                unavailable = pixel.check_single_event(rec, n_controls=20)
            self.assertEqual(unavailable["status"], "error")
            self.assertEqual(unavailable["verdict"], "no_data")
            self.assertEqual(unavailable["sectors"][0]["tpf_source"], "error")
            self.assertEqual(len(unavailable["sector_errors"]), 1)
            self.assertIn("no SPOC 2-minute target pixel file", unavailable["sector_errors"][0]["error"])

    def test_single_event_pixel_payload_and_cli(self):
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            results, web, raw = root / "results", root / "web", root / "raw"
            for d in (results, web, raw):
                d.mkdir(parents=True)
            fname = "tess2026000000000-s0001-0000000000000042-0001-s_tp.fits"
            _write_synthetic_tpf(raw / fname, depth=0.003, t0=2.5, n_days=6.0)
            long_fixture = json.dumps({
                "survey_name": "test",
                "single_transit_candidates": [
                    {"id": "OSO-050", "tic": 42, "star_label": "inconsistent_signal",
                     "sector": 1, "tc_btjd": 2.5, "duration_hours": 4.8, "t14_days": 0.2},
                ],
            })
            (results / "longsearch.json").write_text(long_fixture)
            (web / "longsearch.json").write_text(long_fixture)
            with mock.patch.object(pixel, "RAW_DIR", raw), \
                 mock.patch.object(config, "RESULTS_DIR", results), \
                 mock.patch.object(config, "WEB_DATA_DIR", web), \
                 mock.patch.object(pixel, "http_get", side_effect=AssertionError("network used")), \
                 mock.patch.object(cli.logging, "basicConfig"):
                self.assertEqual(cli.main(["pixel-event", "--id", "OSO-050"]), 0)
                with self.assertRaises(SystemExit) as ctx:
                    cli.main(["pixel-event", "--id", "OSO-999"])
                self.assertIn("no matching single-transit candidates", str(ctx.exception))
            path = results / "single_event_pixel.json"
            payload = json.loads(path.read_text())
            self.assertEqual((web / "single_event_pixel.json").read_text(), path.read_text())
            self.assertEqual(payload["method"], pixel.SINGLE_EVENT_METHOD)
            self.assertEqual(payload["quality_policy"], pixel.QUALITY_POLICY)
            self.assertEqual(payload["counts"], {
                "checked": 1, "on_target": 1, "off_target": 0, "inconclusive": 0, "no_data": 0,
            })
            self.assertEqual(payload["cache"]["tpfs_from_cache"], 1)
            self.assertEqual(payload["cache"]["tpfs_downloaded"], 0)
            cand = payload["candidates"][0]
            self.assertEqual((cand["id"], cand["sector"], cand["status"]), ("OSO-050", 1, "ok"))
            self.assertEqual(cand["verdict"], "on_target")
            self.assertTrue(cand["single_event"])
            self.assertEqual(cand["sectors_used"], [1])
            self.assertEqual(cand["sectors"][0]["tpf_source"], "cache")
            self.assertEqual(cand["sectors"][0]["tpf_file"], fname)
            self.assertEqual(cand["in_transit"]["used"], cand["sectors"][0]["in_transit_used"])
            self.assertAlmostEqual(cand["amplitude_ppm"], 3000.0, delta=150.0)

            # Merging keeps earlier candidates; --force replaces the file.
            ls = json.loads((results / "longsearch.json").read_text())
            ls["single_transit_candidates"].append({
                "id": "OSO-051", "tic": 42, "star_label": "inconsistent_signal",
                "sector": 1, "tc_btjd": 2.5, "duration_hours": 4.8, "t14_days": 0.2,
            })
            (results / "longsearch.json").write_text(json.dumps(ls))
            (web / "longsearch.json").write_text(json.dumps(ls))
            with mock.patch.object(pixel, "RAW_DIR", raw), \
                 mock.patch.object(config, "RESULTS_DIR", results), \
                 mock.patch.object(config, "WEB_DATA_DIR", web), \
                 mock.patch.object(pixel, "http_get", side_effect=AssertionError("network used")), \
                 mock.patch.object(cli.logging, "basicConfig"):
                self.assertEqual(cli.main(["pixel-event", "--id", "OSO-051"]), 0)
                merged = json.loads(path.read_text())
                self.assertEqual([c["id"] for c in merged["candidates"]], ["OSO-050", "OSO-051"])
                self.assertEqual(cli.main(["pixel-event", "--id", "OSO-051", "--force"]), 0)
                forced = json.loads(path.read_text())
                self.assertEqual([c["id"] for c in forced["candidates"]], ["OSO-051"])
                self.assertEqual((web / "single_event_pixel.json").read_text(), path.read_text())

            with tempfile.TemporaryDirectory() as empty_td:
                with mock.patch.object(config, "RESULTS_DIR", pathlib.Path(empty_td)):
                    with self.assertRaises(FileNotFoundError):
                        pixel.run_single_event_pixel_checks()

    def test_synthetic_null_is_inconclusive(self):
        with tempfile.TemporaryDirectory() as td:
            path = pathlib.Path(td) / "null.fits"
            _write_synthetic_tpf(path, depth=0.0, t0=2.5, n_days=6.0)
            tpf = pixel.read_tpf(path)
            sec = pixel.measure_sector(
                tpf, period=100.0, t0=2.5, duration=0.2, sector=1,
                n_controls=100, rng=np.random.default_rng(4),
            )
            self.assertEqual(sec["status"], "ok")
            self.assertLess(abs(sec["amplitude_snr"]), 3.0)
            comb = pixel.combine_sector_results([sec])
            self.assertEqual(comb["verdict"], "inconclusive")
            self.assertTrue(any(f["code"] == "low_pixel_snr" for f in comb["flags"]))

    def test_gap_and_uncovered_sectors(self):
        with tempfile.TemporaryDirectory() as td:
            path = pathlib.Path(td) / "gap.fits"
            _write_synthetic_tpf(path, depth=0.003, t0=2.5, n_days=6.0, gap=(2.5, 2.75))
            tpf = pixel.read_tpf(path)
            sec = pixel.measure_sector(
                tpf, period=100.0, t0=2.5, duration=0.2, sector=1,
                n_controls=100, rng=np.random.default_rng(3),
            )
            self.assertEqual(sec["status"], "ok")
            self.assertTrue(sec["partial_coverage"])
            self.assertLess(sec["min_in_transit_coverage"], 0.7)
            self.assertGreater(sec["amplitude_ppm"], 2000.0)
            tr = sec["transits"][0]
            self.assertEqual(
                tr["n_in_expected"],
                tr["n_in_used"] + tr["n_in_missing"] + tr["n_in_manual_exclude"]
                + tr["n_in_other_quality"] + tr["n_in_no_pointing"] + tr["n_in_invalid_flux"],
            )
            self.assertEqual(sec["in_transit_expected"], tr["n_in_expected"])
            self.assertEqual(sec["in_transit_used"], tr["n_in_used"])
            self.assertEqual(sec["in_transit_missing"], tr["n_in_missing"])
            self.assertGreater(sec["in_transit_missing"], 0)
            self.assertEqual(sec["in_transit_manual_exclude"], 0)
            self.assertEqual(sec["quality_policy"], pixel.QUALITY_POLICY)
            comb = pixel.combine_sector_results([sec])
            self.assertTrue(any(f["code"] == "partial_transit_coverage" for f in comb["flags"]))
            self.assertEqual(comb["quality_policy"], pixel.QUALITY_POLICY)
            self.assertEqual(comb["in_transit"]["expected"], sec["in_transit_expected"])
            self.assertEqual(comb["in_transit"]["used"], sec["in_transit_used"])
            self.assertEqual(comb["in_transit"]["missing_data_gap"], sec["in_transit_missing"])
            self.assertAlmostEqual(
                comb["in_transit"]["coverage"],
                comb["in_transit"]["used"] / comb["in_transit"]["expected"], places=9,
            )
            self.assertEqual(comb["verdict"], "on_target")
            not_cov = pixel.measure_sector(
                tpf, period=100.0, t0=50.0, duration=0.2, sector=2, n_controls=20,
            )
            self.assertEqual(not_cov["status"], "not_covered")
            self.assertEqual(not_cov["n_transits"], 0)
            path2 = pathlib.Path(td) / "gap2.fits"
            _write_synthetic_tpf(path2, depth=0.003, t0=2.5, n_days=6.0, gap=(2.3, 2.7))
            tpf2 = pixel.read_tpf(path2)
            no_data = pixel.measure_sector(
                tpf2, period=100.0, t0=2.5, duration=0.2, sector=3, n_controls=20,
            )
            self.assertEqual(no_data["status"], "no_data")
            self.assertIn("gaps", no_data["note"])

    def test_manual_exclude_cadences_are_counted_not_used(self):
        with tempfile.TemporaryDirectory() as td:
            path = pathlib.Path(td) / "manual.fits"
            _write_synthetic_tpf(path, depth=0.003, t0=2.5, n_days=6.0)
            base_clean = pixel.read_tpf(path)["n_clean"]
            # Flag three in-transit cadences as manual exclude (quality bit 8,
            # value 128) and drop their pointing corrections, as SPOC does for
            # anomaly rows. They must be counted, never fitted.
            with fits.open(path, mode="update") as hdul:
                data = hdul[1].data
                in_tr = np.where(np.abs(data["TIME"] - 2.5) <= 0.04)[0]
                bad = in_tr[:3]
                self.assertEqual(len(bad), 3)
                data["QUALITY"][bad] = 128
                data["POS_CORR1"][bad] = np.nan
                data["POS_CORR2"][bad] = np.nan
                hdul.flush()
            # The test rewrote its synthetic TPF on purpose, so refresh its sidecar.
            pixel.write_tpf_checksum(path)
            tpf = pixel.read_tpf(path)
            self.assertEqual(tpf["n_clean"], base_clean - 3)
            sec = pixel.measure_sector(
                tpf, period=100.0, t0=2.5, duration=0.2, sector=1,
                n_controls=120, rng=np.random.default_rng(7),
            )
            self.assertEqual(sec["status"], "ok")
            tr = sec["transits"][0]
            self.assertEqual(tr["n_in_manual_exclude"], 3)
            self.assertEqual(tr["n_in_no_pointing"], 0)
            self.assertEqual(tr["n_in_other_quality"], 0)
            self.assertEqual(tr["n_in_used"], tr["n_in_expected"] - 3 - tr["n_in_missing"])
            self.assertEqual(
                tr["n_in_expected"],
                tr["n_in_used"] + tr["n_in_missing"] + tr["n_in_manual_exclude"]
                + tr["n_in_other_quality"] + tr["n_in_no_pointing"] + tr["n_in_invalid_flux"],
            )
            self.assertEqual(sec["in_transit_manual_exclude"], 3)
            self.assertEqual(sec["in_transit_used"], tr["n_in_used"])
            self.assertEqual(sec["in_transit_expected"], tr["n_in_expected"])
            self.assertEqual(sec["quality_policy"], pixel.QUALITY_POLICY)
            self.assertAlmostEqual(sec["amplitude_ppm"], 3000.0, delta=200.0)
            comb = pixel.combine_sector_results([sec])
            self.assertEqual(comb["in_transit"]["manual_exclude"], 3)
            self.assertEqual(comb["in_transit"]["no_pointing"], 0)
            self.assertEqual(comb["in_transit"]["used"], tr["n_in_used"])

    def test_epoch_window_is_clipped_for_short_periods(self):
        t = np.arange(0.0, 2.0, 2.0 / 1440.0)
        self.assertAlmostEqual(pixel._baseline_half_width(0.24, 0.8), 0.4, places=9)
        self.assertAlmostEqual(pixel._baseline_half_width(0.24, 100.0), 0.48, places=9)
        lo, hi = pixel._epoch_window(t, 1.0, 0.24, 0.8)
        self.assertLessEqual(t[hi - 1] - 1.0, 0.4 + 1e-6)
        self.assertGreaterEqual(t[lo] - 1.0, -0.4 - 1e-6)
        self.assertGreater(t[hi - 1] - 1.0, 0.39)

    def test_transit_scatter_calibration_for_many_transits(self):
        with tempfile.TemporaryDirectory() as td:
            path = pathlib.Path(td) / "multi.fits"
            _write_synthetic_tpf(path, depth=0.003, t0=0.6, period=1.5, n_days=8.0, duration=0.2)
            tpf = pixel.read_tpf(path)
            sec = pixel.measure_sector(tpf, period=1.5, t0=0.6, duration=0.2, sector=1, n_controls=20)
            self.assertEqual(sec["status"], "ok")
            self.assertEqual(sec["calibration"], "transit_scatter")
            self.assertEqual(sec["n_controls"], 0)
            self.assertGreaterEqual(sec["n_transits"], 4)
            self.assertAlmostEqual(sec["amplitude_ppm"], 3000.0, delta=200.0)
            self.assertGreater(sec["amplitude_snr"], 10.0)
            comb = pixel.combine_sector_results([sec])
            self.assertEqual(comb["verdict"], "on_target")

    def test_check_candidate_uses_cached_tpf_without_network(self):
        with tempfile.TemporaryDirectory() as td:
            raw = pathlib.Path(td) / "raw"
            raw.mkdir()
            fname = "tess2026000000000-s0001-0000000000000042-0001-s_tp.fits"
            _write_synthetic_tpf(raw / fname, depth=0.003, t0=2.5, n_days=6.0)
            rec = {"id": "OSO-001", "tic": 42, "label": "planet_candidate", "status": "ok",
                   "sectors_used": [1, 2],
                   "signal": {"period_days": 100.0, "t0": 2.5, "duration_hours": 4.8}}
            with mock.patch.object(pixel, "RAW_DIR", raw), \
                 mock.patch.object(pixel, "http_get", side_effect=RuntimeError("network disabled")):
                out = pixel.check_candidate(rec, n_controls=60)
            self.assertEqual([s["status"] for s in out["sectors"]], ["ok", "error"])
            s1, s2 = out["sectors"]
            self.assertEqual(s1["tpf_source"], "cache")
            self.assertEqual(s1["tpf_file"], fname)
            self.assertEqual(s2["tpf_source"], "error")
            self.assertIsNone(s2["tpf_file"])
            self.assertEqual(out["sector_errors"][0]["sector"], 2)
            self.assertIn("no SPOC 2-minute target pixel file", out["sector_errors"][0]["error"])
            self.assertEqual(out["status"], "ok")
            self.assertEqual(out["verdict"], "on_target")
            self.assertAlmostEqual(out["amplitude_ppm"], 3000.0, delta=150.0)

    def test_pixel_check_caches_tpfs_and_reruns_without_network(self):
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            results = root / "results"
            web = root / "web_data"
            raw = root / "pixel" / "raw"
            src = root / "source"
            for d in (results, web, src):
                d.mkdir(parents=True)
            fname = "tess2026000000000-s0001-0000000000000042-0001-s_tp.fits"
            _write_synthetic_tpf(src / fname, depth=0.003, t0=2.5, n_days=6.0)
            blob = (src / fname).read_bytes()
            key = ("tess/public/tid/s0001/0000/0000/0000/0042/" + fname)
            listing = f"<ListBucketResult><Contents><Key>{key}</Key></Contents></ListBucketResult>".encode()
            calls = []

            def fake_get(url, **kwargs):
                calls.append(url)
                return listing if "list-type=2" in url else blob

            candidates = {"survey_name": "test", "candidates": [
                {"id": "OSO-001", "tic": 42, "label": "planet_candidate", "status": "ok",
                 "confidence": "strong", "sectors_used": [1],
                 "signal": {"period_days": 100.0, "t0": 2.5, "duration_hours": 4.8}},
            ]}
            (results / "candidates.json").write_text(json.dumps(candidates))
            with mock.patch.object(pixel, "RAW_DIR", raw), \
                 mock.patch.object(config, "RESULTS_DIR", results), \
                 mock.patch.object(config, "WEB_DATA_DIR", web), \
                 mock.patch.object(pixel, "http_get", side_effect=fake_get):
                first = pixel.run_pixel_checks(force=True, n_controls=60)
            self.assertTrue((raw / fname).exists())
            self.assertEqual(len(calls), 2)
            self.assertEqual(first["cache"]["tpf_dir"], str(raw))
            self.assertEqual(first["cache"]["tpfs_from_cache"], 0)
            self.assertEqual(first["cache"]["tpfs_downloaded"], 1)
            self.assertEqual(first["cache"]["tpfs_unavailable"], 0)
            self.assertEqual(first["cache"]["tpfs_cached_total"], 1)
            sec1 = first["candidates"][0]["sectors"][0]
            self.assertEqual(sec1["tpf_source"], "download")
            self.assertEqual(sec1["tpf_file"], fname)

            # Second run: no network at all. The cached file is reused and the
            # numbers are identical.
            with mock.patch.object(pixel, "RAW_DIR", raw), \
                 mock.patch.object(config, "RESULTS_DIR", results), \
                 mock.patch.object(config, "WEB_DATA_DIR", web), \
                 mock.patch.object(pixel, "http_get", side_effect=AssertionError("network used")):
                second = pixel.run_pixel_checks(force=True, n_controls=60)
            self.assertEqual(second["cache"]["tpfs_from_cache"], 1)
            self.assertEqual(second["cache"]["tpfs_downloaded"], 0)
            self.assertEqual(second["cache"]["tpfs_unavailable"], 0)
            self.assertEqual(second["cache"]["tpfs_cached_total"], 1)
            sec2 = second["candidates"][0]["sectors"][0]
            self.assertEqual(sec2["tpf_source"], "cache")
            self.assertEqual(sec2["tpf_file"], fname)
            self.assertEqual(sec2["amplitude_ppm"], sec1["amplitude_ppm"])
            self.assertEqual(second["candidates"][0]["verdict"], "on_target")

    def _mk_sector(self, sector, amp, err, dx=0.0, dy=0.0, dxerr=0.1, dyerr=0.1, n=1,
                   partial=False, partial_cov=0.5):
        tr = {"epoch": 1, "tc": 1.0, "n_in": 60, "n_out": 200,
              "in_transit_coverage": partial_cov if partial else 1.0,
              "amplitude_ppm": amp, "aperture_depth_ppm": amp, "dx_px": dx, "dy_px": dy}
        return {"sector": sector, "status": "ok", "n_transits": n, "transits": [tr] * n,
                "amplitude_ppm": amp, "amplitude_err_ppm": err,
                "dx_px": dx, "dx_err_px": dxerr, "dy_px": dy, "dy_err_px": dyerr,
                "pixel_scale_arcsec": 21.0, "partial_coverage": partial,
                "n_partial_transits": n if partial else 0}

    def test_combine_sector_results_rules(self):
        c = pixel.combine_sector_results([
            self._mk_sector(5, 1000.0, 100.0),
            self._mk_sector(108, 1040.0, 100.0, dx=0.1),
        ])
        self.assertEqual(c["verdict"], "on_target")
        self.assertAlmostEqual(c["amplitude_ppm"], 1020.0, places=6)
        self.assertAlmostEqual(c["amplitude_err_ppm"], math.sqrt(5000.0), places=6)
        self.assertEqual(c["excluded_sectors"], [])

        c2 = pixel.combine_sector_results([self._mk_sector(5, 2000.0, 100.0, dx=2.0, dxerr=0.1)])
        self.assertEqual(c2["verdict"], "off_target")
        self.assertAlmostEqual(c2["offset_px"], 2.0, places=6)
        self.assertTrue(any(f["code"] == "off_target_dimming" for f in c2["flags"]))

        c3 = pixel.combine_sector_results([
            self._mk_sector(5, 1000.0, 100.0), self._mk_sector(6, 300.0, 100.0),
        ])
        self.assertEqual(c3["verdict"], "inconclusive")
        self.assertAlmostEqual(c3["amplitude_err_ppm"], math.sqrt(5000.0) * math.sqrt(24.5), places=3)
        self.assertTrue(any(f["code"] == "low_pixel_snr" for f in c3["flags"]))

        c4 = pixel.combine_sector_results([
            self._mk_sector(5, 1000.0, 100.0), self._mk_sector(6, 1100.0, 100.0),
            self._mk_sector(7, 9000.0, 1000.0),
        ])
        self.assertEqual(c4["excluded_sectors"], [7])
        self.assertAlmostEqual(c4["amplitude_ppm"], 1050.0, places=6)
        self.assertEqual(c4["n_sectors"], 2)
        self.assertIn("sector_outlier_excluded", [f["code"] for f in c4["flags"]])

        c5 = pixel.combine_sector_results([
            self._mk_sector(5, 1500.0, 100.0, n=4, partial=True, partial_cov=0.4),
        ])
        detail = [f["detail"] for f in c5["flags"] if f["code"] == "partial_transit_coverage"]
        self.assertEqual(len(detail), 1)
        self.assertIn("4 of 4 transits", detail[0])

        c6 = pixel.combine_sector_results([{"sector": 5, "status": "not_covered", "transits": []}])
        self.assertEqual(c6["verdict"], "no_data")
        self.assertEqual(c6["n_sectors_not_covered"], 1)
        self.assertTrue(any(f["code"] == "no_pixel_data" for f in c6["flags"]))

    def test_cli_pixel_exports_and_merges_results(self):
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            results = root / "results"
            web = root / "web_data"
            raw = root / "raw"
            results.mkdir()
            web.mkdir()
            raw.mkdir()
            _write_synthetic_tpf(
                raw / "tess2026000000000-s0001-0000000000000042-0001-s_tp.fits",
                depth=0.003, t0=2.5, n_days=6.0, ny=13, nx=11,
            )
            candidates = {
                "survey_name": "test",
                "candidates": [
                    {"id": "OSO-001", "tic": 42, "label": "planet_candidate", "status": "ok",
                     "confidence": "strong", "sectors_used": [1],
                     "signal": {"period_days": 100.0, "t0": 2.5, "duration_hours": 4.8}},
                    {"id": "OSO-002", "tic": 43, "label": "eclipsing_binary_candidate", "status": "ok",
                     "confidence": "strong", "sectors_used": [1],
                     "signal": {"period_days": 100.0, "t0": 2.5, "duration_hours": 4.8}},
                ],
            }
            (results / "candidates.json").write_text(json.dumps(candidates))
            (web / "candidates.json").write_text(json.dumps(candidates))
            (results / "pixel_check.json").write_text(json.dumps({
                "candidates": [{"id": "OSO-900", "verdict": "inconclusive"}],
            }))
            (web / "pixel_check.json").write_text((results / "pixel_check.json").read_text())
            with mock.patch.object(pixel, "RAW_DIR", raw), \
                 mock.patch.object(config, "RESULTS_DIR", results), \
                 mock.patch.object(config, "WEB_DATA_DIR", web), \
                 mock.patch.object(cli.logging, "basicConfig"):
                self.assertEqual(cli.main(["pixel", "--id", "OSO-001"]), 0)
            payload = json.loads((results / "pixel_check.json").read_text())
            self.assertEqual([c["id"] for c in payload["candidates"]], ["OSO-001", "OSO-900"])
            self.assertEqual(payload["counts"]["checked"], 2)
            self.assertEqual(payload["counts"]["on_target"], 1)
            cand = next(c for c in payload["candidates"] if c["id"] == "OSO-001")
            self.assertEqual(cand["verdict"], "on_target")
            self.assertEqual(cand["sectors_used"], [1])
            self.assertAlmostEqual(cand["amplitude_ppm"], 3000.0, delta=150.0)
            self.assertEqual(payload["quality_policy"], pixel.QUALITY_POLICY)
            self.assertEqual(cand["sectors"][0]["tpf_source"], "cache")
            self.assertEqual(cand["sectors"][0]["tpf_file"],
                             "tess2026000000000-s0001-0000000000000042-0001-s_tp.fits")
            self.assertEqual(payload["cache"]["tpfs_from_cache"], 1)
            self.assertEqual(payload["cache"]["tpfs_downloaded"], 0)
            self.assertEqual(payload["cache"]["tpfs_unavailable"], 0)
            self.assertEqual(payload["cache"]["tpfs_cached_total"], 1)
            self.assertEqual((web / "pixel_check.json").read_text(),
                             (results / "pixel_check.json").read_text())
            with mock.patch.object(pixel, "RAW_DIR", raw), \
                 mock.patch.object(config, "RESULTS_DIR", results), \
                 mock.patch.object(config, "WEB_DATA_DIR", web), \
                 mock.patch.object(cli.logging, "basicConfig"):
                self.assertEqual(cli.main(["pixel", "--id", "OSO-001", "--force"]), 0)
                with self.assertRaises(SystemExit) as ctx:
                    cli.main(["pixel", "--id", "OSO-999"])
                self.assertIn("no matching planet candidates", str(ctx.exception))
            payload2 = json.loads((results / "pixel_check.json").read_text())
            self.assertEqual([c["id"] for c in payload2["candidates"]], ["OSO-001"])


class TestPixelWebData(unittest.TestCase):
    """Repo-level checks that the dashboard pixel-check payload is current and complete."""

    @classmethod
    def setUpClass(cls):
        cls.results = json.loads((config.RESULTS_DIR / "pixel_check.json").read_text())
        cls.web = json.loads((config.WEB_DATA_DIR / "pixel_check.json").read_text())
        cls.candidates = json.loads((config.RESULTS_DIR / "candidates.json").read_text())

    def test_web_pixel_payload_matches_results_and_candidates(self):
        self.assertEqual(self.results, self.web)
        planet_ids = sorted(
            c["id"] for c in self.candidates["candidates"]
            if c.get("label") == "planet_candidate" and c.get("status") == "ok"
        )
        self.assertEqual([c["id"] for c in self.web["candidates"]], planet_ids)
        self.assertEqual(self.web["counts"]["checked"], len(planet_ids))
        self.assertEqual(
            sum(self.web["counts"][k] for k in ("on_target", "off_target", "inconclusive", "no_data")),
            len(planet_ids),
        )
        self.assertEqual(self.web["quality_policy"], pixel.QUALITY_POLICY)
        for entry in self.web["candidates"]:
            with self.subTest(candidate=entry["id"]):
                self.assertIn(entry["verdict"], {"on_target", "off_target", "inconclusive", "no_data"})
                for key in ("amplitude_ppm", "amplitude_err_ppm", "amplitude_snr",
                            "offset_px", "offset_err_px", "offset_arcsec", "offset_err_arcsec"):
                    self.assertIsInstance(entry[key], float)
                    self.assertTrue(math.isfinite(entry[key]))
                self.assertGreater(entry["amplitude_err_ppm"], 0)
                self.assertGreaterEqual(len(entry["sectors"]), 1)
                self.assertEqual(entry["quality_policy"], pixel.QUALITY_POLICY)
                it = entry["in_transit"]
                self.assertEqual(
                    it["used"] + it["missing_data_gap"] + it["manual_exclude"]
                    + it["other_quality"] + it["no_pointing"] + it["invalid_flux"],
                    it["expected"],
                )
                self.assertAlmostEqual(it["coverage"], it["used"] / it["expected"], places=9)
                for sec in entry["sectors"]:
                    if sec["status"] != "ok":
                        continue
                    self.assertIn(sec["tpf_source"], ("cache", "download"))
                    self.assertTrue(sec["tpf_file"].endswith("-s_tp.fits"))
                    self.assertEqual(
                        sec["in_transit_used"] + sec["in_transit_missing"]
                        + sec["in_transit_manual_exclude"] + sec["in_transit_other_quality"]
                        + sec["in_transit_no_pointing"] + sec["in_transit_invalid_flux"],
                        sec["in_transit_expected"],
                    )

    def test_oso001_gap_accounting(self):
        entry = next(c for c in self.web["candidates"] if c["id"] == "OSO-001")
        it = entry["in_transit"]
        self.assertEqual(
            (it["expected"], it["used"], it["missing_data_gap"], it["manual_exclude"]),
            (396, 273, 76, 47),
        )
        self.assertEqual((it["other_quality"], it["no_pointing"], it["invalid_flux"]), (0, 0, 0))
        self.assertAlmostEqual(it["coverage"], 273 / 396, places=9)
        by_sec = {s["sector"]: s for s in entry["sectors"]}
        self.assertEqual(
            (by_sec[5]["in_transit_expected"], by_sec[5]["in_transit_used"],
             by_sec[5]["in_transit_missing"], by_sec[5]["in_transit_manual_exclude"]),
            (132, 132, 0, 0),
        )
        self.assertEqual(
            (by_sec[108]["in_transit_expected"], by_sec[108]["in_transit_used"],
             by_sec[108]["in_transit_missing"], by_sec[108]["in_transit_manual_exclude"]),
            (132, 68, 55, 9),
        )
        self.assertEqual(
            (by_sec[109]["in_transit_expected"], by_sec[109]["in_transit_used"],
             by_sec[109]["in_transit_missing"], by_sec[109]["in_transit_manual_exclude"]),
            (132, 73, 21, 38),
        )

    def test_cache_block_reports_cached_tpfs(self):
        cache = self.web["cache"]
        self.assertEqual(cache["tpf_dir"], "data/cache/pixel/raw")
        self.assertEqual(cache["tpfs_downloaded"], 0)
        self.assertEqual(cache["tpfs_from_cache"], cache["tpfs_cached_total"])
        self.assertEqual(cache["tpfs_unavailable"], 0)
        self.assertGreaterEqual(cache["tpfs_cached_total"], 28)


class TestSingleEventPixelWebData(unittest.TestCase):
    """Repo-level checks that both single-event pixel checks are current."""

    @classmethod
    def setUpClass(cls):
        cls.results = json.loads((config.RESULTS_DIR / "single_event_pixel.json").read_text())
        cls.web = json.loads((config.WEB_DATA_DIR / "single_event_pixel.json").read_text())
        cls.longsearch = json.loads((config.RESULTS_DIR / "longsearch.json").read_text())
        cls.candidate = next(c for c in cls.web["candidates"] if c["id"] == "OSO-045")
        cls.candidate273 = next(c for c in cls.web["candidates"] if c["id"] == "OSO-273")

    def test_web_payload_matches_results_and_schema(self):
        p = self.web
        self.assertEqual(self.results, self.web)
        self.assertEqual(p["method"], pixel.SINGLE_EVENT_METHOD)
        self.assertEqual(p["quality_policy"], pixel.QUALITY_POLICY)
        self.assertEqual(p["counts"], {
            "checked": 2, "on_target": 1, "off_target": 1, "inconclusive": 0, "no_data": 0,
        })
        self.assertEqual(p["thresholds"]["detection_snr_min"], pixel.DETECTION_SNR_MIN)
        self.assertEqual(p["cache"]["tpf_dir"], "data/cache/pixel/raw")
        self.assertEqual(p["cache"]["tpfs_from_cache"] + p["cache"]["tpfs_downloaded"], 2)
        self.assertGreaterEqual(p["cache"]["tpfs_cached_total"], 35)
        self.assertEqual(sorted(c["id"] for c in p["candidates"]), ["OSO-045", "OSO-273"])
        c = self.candidate
        self.assertTrue(c["single_event"])
        self.assertEqual((c["tic"], c["sector"], c["status"]), (78055898, 32, "ok"))
        self.assertEqual(c["star_label"], "inconsistent_signal")
        self.assertEqual(c["sectors_used"], [32])
        self.assertEqual(c["n_sectors"], 1)
        self.assertEqual(c["n_sectors_used"], 1)
        self.assertEqual(c["n_transits"], 1)
        self.assertEqual(c["sector_errors"], [])
        self.assertNotIn("planet_confirmed", c)
        event = next(s for s in self.longsearch["single_transit_candidates"] if s["id"] == "OSO-045")
        self.assertAlmostEqual(c["tc_btjd"], event["tc_btjd"], places=9)
        self.assertAlmostEqual(c["duration_hours"], event["duration_hours"], places=9)
        self.assertAlmostEqual(c["tc_btjd"], 2183.132, delta=0.01)
        self.assertAlmostEqual(c["duration_hours"], 2.256, delta=0.03)

    def test_oso045_sector32_pixel_result(self):
        c = self.candidate
        self.assertEqual(c["verdict"], "on_target")
        self.assertAlmostEqual(c["amplitude_ppm"], 3332.83, delta=2.0)
        self.assertAlmostEqual(c["amplitude_err_ppm"], 834.83, delta=2.0)
        self.assertAlmostEqual(c["amplitude_snr"], 3.992, delta=0.02)
        self.assertGreaterEqual(c["amplitude_snr"], pixel.DETECTION_SNR_MIN)
        self.assertAlmostEqual(c["offset_px"], 0.0532, delta=0.003)
        self.assertAlmostEqual(c["offset_err_px"], 0.0818, delta=0.003)
        self.assertAlmostEqual(c["offset_snr"], 0.651, delta=0.02)
        self.assertEqual(c["flags"], [])
        self.assertAlmostEqual(c["offset_arcsec"], 1.084, delta=0.02)
        self.assertEqual(len(c["sectors"]), 1)
        sec = c["sectors"][0]
        self.assertEqual((sec["sector"], sec["status"], sec["calibration"]), (32, "ok", "control_epochs"))
        self.assertEqual((sec["n_transits"], sec["n_predicted_transits"], sec["n_controls"]), (1, 1, 400))
        self.assertEqual(sec["tpf_file"],
                         "tess2020324010417-s0032-0000000078055898-0200-s_tp.fits")
        self.assertIn(sec["tpf_source"], ("cache", "download"))
        self.assertAlmostEqual(sec["formal_amplitude_err_ppm"], 354.97, delta=0.5)
        self.assertLess(sec["formal_amplitude_err_ppm"], c["amplitude_err_ppm"])
        self.assertAlmostEqual(sec["aperture_depth_ppm"], 3580.45, delta=1.0)
        self.assertAlmostEqual(sec["pixel_scale_arcsec"], 20.364, delta=0.01)
        it = c["in_transit"]
        self.assertEqual(
            (it["expected"], it["used"], it["missing_data_gap"], it["manual_exclude"], it["other_quality"]),
            (61, 61, 0, 0, 0),
        )
        self.assertEqual((it["no_pointing"], it["invalid_flux"]), (0, 0))
        self.assertAlmostEqual(it["coverage"], 1.0, places=9)
        self.assertEqual(
            it["used"] + it["missing_data_gap"] + it["manual_exclude"]
            + it["other_quality"] + it["no_pointing"] + it["invalid_flux"],
            it["expected"],
        )

    def test_oso273_sector108_pixel_result_is_off_target(self):
        c = self.candidate273
        self.assertTrue(c["single_event"])
        self.assertEqual((c["tic"], c["sector"], c["status"], c["verdict"]),
                         (143205487, 108, "ok", "off_target"))
        self.assertEqual(c["star_label"], "unflagged_survey")
        event = next(s for s in self.longsearch["single_transit_candidates"] if s["id"] == "OSO-273")
        self.assertAlmostEqual(c["tc_btjd"], event["tc_btjd"], places=9)
        self.assertAlmostEqual(c["duration_hours"], event["duration_hours"], places=9)
        self.assertAlmostEqual(c["amplitude_ppm"], 3100.11, delta=3.0)
        self.assertAlmostEqual(c["amplitude_err_ppm"], 328.02, delta=3.0)
        self.assertAlmostEqual(c["amplitude_snr"], 9.45, delta=0.03)
        self.assertGreaterEqual(c["offset_px"], 1.0)
        self.assertAlmostEqual(c["offset_px"], 3.685, delta=0.01)
        self.assertAlmostEqual(c["offset_err_px"], 0.3617, delta=0.01)
        self.assertAlmostEqual(c["offset_snr"], 10.19, delta=0.03)
        self.assertAlmostEqual(c["offset_arcsec"], 74.64, delta=0.2)
        self.assertIn("off_target_dimming", [f["code"] for f in c["flags"]])
        self.assertEqual(c["sectors_used"], [108])
        sec = c["sectors"][0]
        self.assertEqual((sec["sector"], sec["calibration"], sec["n_controls"]),
                         (108, "control_epochs", 400))
        self.assertEqual(sec["tpf_file"],
                         "tess2026250081459-s0108-0000000143205487-0310-s_tp.fits")
        self.assertAlmostEqual(sec["formal_amplitude_err_ppm"], 283.28, delta=0.5)
        it = c["in_transit"]
        self.assertEqual(
            (it["expected"], it["used"], it["missing_data_gap"], it["manual_exclude"], it["other_quality"]),
            (62, 61, 1, 0, 0),
        )
        self.assertEqual((it["no_pointing"], it["invalid_flux"]), (0, 0))
        self.assertAlmostEqual(it["coverage"], 61 / 62, places=9)
        self.assertEqual(
            it["used"] + it["missing_data_gap"] + it["manual_exclude"]
            + it["other_quality"] + it["no_pointing"] + it["invalid_flux"],
            it["expected"],
        )


class TestLongSearch(unittest.TestCase):
    """Unit tests for the single-transit and long-period search."""

    def _sector_arrays(self, tc, start=1000.0, n_days=27.0, duration=0.15, depth=0.0012,
                       sigma=250e-6, flat_frac=0.75, trend_amp=0.002, seed=1):
        rng = np.random.default_rng(seed)
        t = start + np.arange(0.0, n_days, 2.0 / 1440.0)
        keep = rng.random(len(t)) < 0.92
        t = t[keep & ~((t > start + 13.0) & (t < start + 14.2))]
        slow = (trend_amp * np.sin(2 * np.pi * (t - start) / 7.3)
                + 0.0008 * np.cos(2 * np.pi * (t - start) / 2.9))
        signal = transit._trapezoid(t - tc, 0.0, depth, duration, flat_frac, 0.0, 0.0)
        flux = 1.0 + slow + signal + rng.normal(0.0, sigma, len(t))
        flat, _ = tess.flatten(t, flux, 0.75)
        c1 = rng.normal(0.0, 0.001, len(t))
        c2 = rng.normal(0.0, 0.001, len(t))
        return t, flux, flat - 1.0, c1, c2

    def _write_sector(self, proc_dir, tic, sector, arrays):
        t, flux, resid, c1, c2 = arrays
        path = pathlib.Path(proc_dir) / f"tic_{tic}_s{sector}.npz"
        np.savez_compressed(
            path, time=t, flux=flux, flux_err=np.full_like(t, 1e-4), cent1=c1, cent2=c2,
            flat=flux, trend=flux, resid=resid, meta="{}", n_clean=len(t), n_raw=len(t),
            raw_scatter=2e-4, flat_scatter=2e-4, baseline_days=1.0,
        )
        return path

    def _record(self, oid="OSO-900", tic=4242, label="weak_signal", **overrides):
        rec = {
            "id": oid, "tic": tic, "label": label, "confidence": "low",
            "stellar": {"radius_rsun": 1.0, "teff_k": 5800.0},
            "signal": {"period_days": 13.0, "t0": 1000.0, "duration_hours": 3.6},
            "extension": {}, "bls": {},
        }
        rec.update(overrides)
        return rec

    def _event(self, **overrides):
        ev = {
            "sector": 5, "tc": 1000.25, "t14": 0.25, "depth": 0.001, "depth_err": 4e-5,
            "snr": 25.0, "resid_depth": 0.0008, "resid_depth_err": 4e-5, "resid_snr": 10.0,
            "resid_ratio": 0.8, "centroid": None, "common_mode": False, "n_coincident": 1,
            "ephemeris_match": None, "ingress_frac": 0.2, "half_ratio": 0.9,
            "flat_frac": 0.6, "rchi2": 1.0,
        }
        ev.update(overrides)
        return ev

    def test_detrend_long_keeps_long_dip_and_removes_slow_trend(self):
        rng = np.random.default_rng(2)
        t = np.arange(0.0, 20.0, 2.0 / 1440.0)
        tc, duration, depth = 10.2, 0.45, 0.001
        slow = 0.003 * np.sin(2 * np.pi * t / 6.1) + 0.001 * np.cos(2 * np.pi * t / 2.7)
        dip = transit._trapezoid(t - tc, 0.0, depth, duration, 0.75, 0.0, 0.0)
        flux = 1.0 + slow + dip + rng.normal(0.0, 200e-6, len(t))
        tt, y = longsearch.detrend_long(t, flux)
        self.assertTrue(np.all(np.isfinite(y)))
        self.assertTrue(np.all(np.diff(tt) > 0))
        meas = transit.local_depth(tt, 1.0 + y, tc, duration, in_frac=0.45, out_in=0.65,
                                   out_out=2.0, min_in=8, min_out=16)
        self.assertIsNotNone(meas)
        self.assertGreater(meas["depth"], 0.6 * depth)
        self.assertLess(meas["depth"], 1.25 * depth)
        self.assertLess(robust_sigma(y[np.abs(tt - tc) > 1.0]), 0.0007)

    def test_refine_event_rejects_gap_and_edge(self):
        rng = np.random.default_rng(5)
        t = 100.0 + np.arange(0.0, 2.0, 2.0 / 1440.0)
        tc = 101.0
        base = rng.normal(0.0, 200e-6, len(t))
        y = base + transit._trapezoid(t - tc, 0.0, 0.001, 0.15, 0.75, 0.0, 0.0)
        ev = longsearch._refine_event(t, y, y.copy(), None, None, tc, 0.15, 5)
        self.assertIsNotNone(ev)
        self.assertAlmostEqual(ev["tc"], tc, delta=0.02)
        self.assertAlmostEqual(ev["t14"], 0.15, delta=0.04)
        self.assertAlmostEqual(ev["depth"], 0.001, delta=3e-4)
        self.assertGreaterEqual(ev["coverage"], longsearch.MIN_COVERAGE)
        self.assertIsNone(ev["centroid"])
        keep = np.abs(t - tc) > 0.12
        self.assertIsNone(longsearch._refine_event(t[keep], y[keep], y[keep], None, None, tc, 0.15, 5))
        tc_edge = t[0] + 0.02
        y_edge = base + transit._trapezoid(t - tc_edge, 0.0, 0.001, 0.15, 0.75, 0.0, 0.0)
        self.assertIsNone(longsearch._refine_event(t, y_edge, y_edge, None, None, tc_edge, 0.15, 5))

    def test_refine_duration_search_recovers_long_dip(self):
        rng = np.random.default_rng(9)
        t = 100.0 + np.arange(0.0, 2.0, 2.0 / 1440.0)
        tc, duration, depth = 101.0, 0.50, 0.0012
        base = rng.normal(0.0, 150e-6, len(t))
        y = base + transit._trapezoid(t - tc, 0.0, depth, duration, 0.75, 0.0, 0.0)
        ev = longsearch._refine_duration_search(t, y, y.copy(), None, None, tc, 5)
        self.assertIsNotNone(ev)
        self.assertAlmostEqual(ev["tc"], tc, delta=0.03)
        self.assertAlmostEqual(ev["t14"], duration, delta=0.08)
        self.assertAlmostEqual(ev["depth"], depth, delta=3e-4)
        self.assertGreaterEqual(ev["snr"], longsearch.DETECTION_SNR)

    def test_background_consistent_flags_preexisting_dip(self):
        rng = np.random.default_rng(12)
        t = 100.0 + np.arange(0.0, 2.0, 2.0 / 1440.0)
        tc, t14 = 101.0, 0.25
        y_flat = rng.normal(0.0, 100e-6, len(t))
        ev = {"tc": tc, "t14": t14, "depth": 0.0015}
        self.assertFalse(longsearch._background_consistent(t, y_flat, ev))
        y_bg = y_flat - np.where(np.abs(t - tc) <= 0.5 * t14, 0.0012, 0.0)
        self.assertTrue(longsearch._background_consistent(t, y_bg, ev))
        self.assertFalse(longsearch._background_consistent(
            t, y_bg, {"tc": tc, "t14": t14, "depth": 0.010}))

    def test_classify_event_rules(self):
        rec = self._record()
        ev = self._event()
        longsearch._classify_event(rec, ev)
        self.assertEqual(ev["classification"], "single_transit_candidate")
        self.assertTrue(ev["planet_like"])
        self.assertAlmostEqual(ev["implied_radius_rjup"], 0.308, delta=0.02)
        self.assertEqual(ev["flags"], [])
        ev = self._event(resid_depth=-0.0002, resid_snr=-3.0, resid_ratio=-0.2)
        longsearch._classify_event(rec, ev)
        self.assertEqual(ev["classification"], "trend_suspect")
        self.assertFalse(ev["resid_ok"])
        self.assertIn("resid_veto", ev["flags"])
        ev = self._event(t14=0.40, resid_depth=0.0004, resid_snr=1.0, resid_ratio=0.4)
        longsearch._classify_event(rec, ev)
        self.assertEqual(ev["classification"], "trend_suspect")
        ev = self._event(t14=0.40, resid_depth=0.0004, resid_snr=2.5, resid_ratio=0.4)
        longsearch._classify_event(rec, ev)
        self.assertEqual(ev["classification"], "single_transit_candidate")
        ev = self._event(common_mode=True, n_coincident=4)
        longsearch._classify_event(rec, ev)
        self.assertEqual(ev["classification"], "common_mode_suspect")
        self.assertIn("common_mode", ev["flags"])
        ev = self._event(centroid={"significance": 20.0, "offset_px": 0.05, "offset_arcsec": 1.0})
        longsearch._classify_event(rec, ev)
        self.assertEqual(ev["classification"], "blend_or_off_target")
        self.assertIn("centroid_off_target", ev["flags"])
        ev = self._event(centroid={"significance": 20.0, "offset_px": 0.005, "offset_arcsec": 0.1})
        longsearch._classify_event(rec, ev)
        self.assertEqual(ev["classification"], "single_transit_candidate")
        self.assertIn("centroid_high_sigma", ev["flags"])
        ev = self._event()
        longsearch._classify_event(self._record(label="known_object"), ev)
        self.assertEqual(ev["classification"], "known_star_dip")
        self.assertIn("known_star", ev["flags"])
        for kwargs in ({"depth": 0.03}, {"ingress_frac": 0.5, "depth": 0.004},
                       {"t14": 0.50}, {"half_ratio": 0.3}):
            ev = self._event(**kwargs)
            longsearch._classify_event(self._record(label="eclipsing_binary_candidate"), ev)
            self.assertEqual(ev["classification"], "eclipsing_or_variable_dip", kwargs)
        ev = self._event(ephemeris_match={"kind": "secondary", "source": "signal"})
        longsearch._classify_event(rec, ev)
        self.assertEqual(ev["classification"], "existing_signal")
        self.assertIn("ephemeris_secondary", ev["flags"])

    def test_common_mode_flag_uses_distinct_non_known_stars(self):
        events = {
            "A": [self._event(sector=5, tc=100.0, snr=10.0, depth=0.001)],
            "B": [self._event(sector=5, tc=100.2, snr=10.0, depth=0.001)],
            "C": [self._event(sector=5, tc=100.4, snr=10.0, depth=0.001)],
            "D": [self._event(sector=5, tc=105.0, snr=10.0, depth=0.001)],
            "E": [self._event(sector=5, tc=100.1, snr=10.0, depth=0.001)],
        }
        records = {k: self._record(oid=f"OSO-{i}", tic=1000 + i) for i, k in enumerate(events)}
        records["E"]["label"] = "known_object"
        longsearch._flag_common_mode(events, records)
        for key in ("A", "B", "C"):
            self.assertEqual(events[key][0]["n_coincident"], 3, key)
            self.assertTrue(events[key][0]["common_mode"], key)
        self.assertEqual(events["D"][0]["n_coincident"], 1)
        self.assertFalse(events["D"][0]["common_mode"])
        self.assertEqual(events["E"][0]["n_coincident"], 1)
        self.assertFalse(events["E"][0]["common_mode"])
        # Two events on the same star count once, deep dips stay out of the pool,
        # and low-SNR events are not counted at all.
        events2 = {
            "A": [self._event(sector=5, tc=100.0), self._event(sector=5, tc=100.1)],
            "B": [self._event(sector=5, tc=100.2)],
            "C": [self._event(sector=5, tc=100.3)],
            "D": [self._event(sector=5, tc=100.05, depth=0.03)],
            "E": [self._event(sector=5, tc=100.15, snr=4.8)],
        }
        records2 = {k: self._record(oid=f"OSO-{i}", tic=2000 + i) for i, k in enumerate(events2)}
        longsearch._flag_common_mode(events2, records2)
        self.assertEqual(events2["A"][0]["n_coincident"], 3)
        self.assertTrue(events2["A"][0]["common_mode"])
        self.assertEqual(events2["D"][0]["n_coincident"], 1)
        self.assertFalse(events2["D"][0]["common_mode"])
        self.assertEqual(events2["E"][0]["n_coincident"], 0)
        self.assertFalse(events2["E"][0]["common_mode"])

    def test_ephemeris_match_primary_secondary_extension_and_bls(self):
        rec = self._record(signal={"period_days": 10.0, "t0": 1000.0, "duration_hours": 4.8})
        m = longsearch._match_ephemeris(rec, 1030.0, 0.2)
        self.assertEqual((m["kind"], m["source"]), ("primary", "signal"))
        m = longsearch._match_ephemeris(rec, 1035.0, 0.2)
        self.assertEqual((m["kind"], m["source"]), ("secondary", "signal"))
        self.assertAlmostEqual(m["phase_fraction"], -0.5, places=6)
        self.assertIsNone(longsearch._match_ephemeris(rec, 1032.0, 0.2))
        rec2 = self._record(
            signal={"period_days": 15.0, "t0": 1000.0, "duration_hours": 2.0},
            extension={"refined": {"period_days": 12.0, "t0": 1001.0, "duration_hours": 3.0},
                       "candidates_evaluated": [
                           {"period_days": 7.3, "t0": 1002.0, "duration_hours": 3.6}]},
            bls={"peaks": [{"period": 23.0, "t0": 1010.0, "duration": 0.25}]},
        )
        m = longsearch._match_ephemeris(rec2, 1002.0 + 40 * 7.3, 0.2)
        self.assertEqual((m["kind"], m["source"]), ("primary", "extension_candidate_1"))
        m = longsearch._match_ephemeris(rec2, 1010.0 + 23.0 * 4, 0.2)
        self.assertEqual((m["kind"], m["source"]), ("primary", "bls_peak_1"))
        m = longsearch._match_ephemeris(rec2, 1001.0 + 12.0 * 50, 0.2)
        self.assertEqual(m["source"], "extension_refined")
        self.assertGreaterEqual(len(longsearch._full_ephemerides(rec2)), 4)

    def test_long_period_pairing_supported_alias_refuted_and_pair_only(self):
        rec = self._record(signal={})
        segs, events = [], []
        for k, start in enumerate((1000.0, 1030.0, 1060.0)):
            tc = start + 10.0
            t, flux = self._sector_arrays(tc, start=start, seed=10 + k)[:2]
            tt, y = longsearch.detrend_long(t, flux)
            segs.append({"sector": k + 1, "t": tt, "y": y})
            events.append({
                "sector": k + 1, "tc": tc, "t14": 0.15, "depth": 0.0012,
                "depth_err": 3.5e-5, "snr": 30.0, "resid_ok": True, "common_mode": False,
                "centroid_hard": False, "ingress_frac": 0.125, "half_ratio": 0.9,
                "ephemeris_match": None, "planet_like": True,
            })
        cands = longsearch._search_long_periods(rec, events, segs)
        self.assertEqual(len(cands), 1)
        cand = cands[0]
        self.assertAlmostEqual(cand["period_days"], 30.0, delta=0.4)
        self.assertEqual(cand["status"], "supported")
        self.assertEqual(cand["classification"], "long_period_candidate")
        self.assertTrue(cand["planet_like"])
        self.assertGreaterEqual(cand["n_detected_extra"], 1)
        self.assertEqual(cand["n_missed_extra"], 0)
        self.assertIn("supported_by_extra_epochs", cand["flags"])
        self.assertIn("both_events_planet_like", cand["flags"])

        # Sectors 1 and 3 have a dip; sector 2 is flat. P = 30 d predicts a dip
        # in sector 2 that is not there, so the 30-day alias is refuted. P = 60 d
        # predicts no extra covered epoch, so it survives as pair_only.
        t2, flux2 = self._sector_arrays(1040.0, start=1030.0, depth=0.0, seed=11)[:2]
        tt2, y2 = longsearch.detrend_long(t2, flux2)
        segs_flat = [segs[0], {"sector": 2, "t": tt2, "y": y2}, segs[2]]
        pair_err = math.hypot(events[0]["depth_err"], events[2]["depth_err"])
        alias30 = longsearch._eval_alias(events[0], events[2], 2, 30.0, segs_flat, 0.0012, pair_err)
        self.assertEqual(alias30["status"], "refuted")
        self.assertEqual(alias30["n_covered_extra"], 1)
        self.assertEqual(alias30["n_missed_extra"], 1)
        self.assertEqual(alias30["n_detected_extra"], 0)
        only = longsearch._search_long_periods(rec, [events[0], events[2]], segs_flat)
        self.assertEqual(len(only), 1)
        self.assertAlmostEqual(only[0]["period_days"], 60.0, delta=0.6)
        self.assertEqual(only[0]["status"], "pair_only")
        self.assertIn("pair_only", only[0]["flags"])
        self.assertEqual(only[0]["n_covered_extra"], 0)
        self.assertEqual(only[0]["n_missed_extra"], 0)
        self.assertEqual(only[0]["classification"], "long_period_candidate")
        self.assertNotIn("aliases_tested", only[0])
        self.assertEqual(only[0]["n_alias_periods"], len(only[0]["alias_periods"]))
        # events already predicted by an existing ephemeris are never paired
        matched = dict(events[0], ephemeris_match={"kind": "primary", "source": "signal"})
        self.assertEqual(longsearch._search_long_periods(rec, [matched, events[2]], segs_flat), [])
        self.assertFalse(longsearch._pair_duration_ok(events[0], dict(events[2], t14=0.4)))

    def test_cli_longsearch_exports_cache_force_and_limit_isolation(self):
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            results_dir, web_dir, proc_dir = root / "results", root / "web", root / "proc"
            for d in (results_dir, web_dir, proc_dir):
                d.mkdir()
            tic, tc = 777, 1003.4
            arrays = self._sector_arrays(tc, start=1000.0, seed=4)
            self._write_sector(proc_dir, tic, 5, arrays)
            rec = self._record(oid="OSO-910", tic=tic, signal={})
            (results_dir / "vetted_raw.json").write_text(json.dumps([rec]))
            stub_validation = {
                "method": "stub", "n_sectors": 0, "sectors": [], "positions_fraction": [],
                "durations_hours": [], "depths_ppm": [], "cells": [], "summary": [],
                "runtime_s": 0.0,
            }
            with mock.patch.object(config, "RESULTS_DIR", results_dir), \
                 mock.patch.object(config, "WEB_DATA_DIR", web_dir), \
                 mock.patch.object(longsearch, "PROC_DIR", proc_dir):
                # A limited debug run writes only its own file and leaves the
                # canonical results and web copy untouched.
                self.assertEqual(cli.main(["longsearch", "--limit", "1", "--skip-validation"]), 0)
                path = results_dir / "longsearch.json"
                limit_path = results_dir / "longsearch.limit1.json"
                self.assertTrue(limit_path.exists())
                self.assertFalse(path.exists())
                self.assertFalse((web_dir / "longsearch.json").exists())
                limited = json.loads(limit_path.read_text())
                self.assertEqual(limited["scope"]["n_stars"], 1)
                self.assertIsNone(limited["validation"])

                # Full run writes both canonical copies.
                self.assertEqual(cli.main(["longsearch", "--skip-validation"]), 0)
                self.assertTrue(path.exists())
                payload = json.loads(path.read_text())
                self.assertEqual(json.loads((web_dir / "longsearch.json").read_text()), payload)
                self.assertIsNone(payload["validation"])
                self.assertEqual(payload["scope"]["n_stars"], 1)
                self.assertEqual(payload["scope"]["n_sectors_searched"], 1)
                self.assertEqual(payload["counts"]["n_events_snr_ge_7"], len(payload["events"]))
                singles = payload["single_transit_candidates"]
                self.assertTrue(any(abs(s["tc_btjd"] - tc) < 0.05
                                    and s["classification"] == "single_transit_candidate" for s in singles))
                self.assertTrue(any(s["planet_like"] for s in singles))
                self.assertEqual(payload["counts"]["n_single_transit_candidates"], len(singles))

                # Without --force a cached payload is reused when it satisfies the request.
                with mock.patch.object(longsearch, "_search_star", side_effect=AssertionError("cache miss")):
                    self.assertEqual(cli.main(["longsearch", "--skip-validation"]), 0)
                # A cached payload without validation must NOT be reused when validation is requested.
                with mock.patch.object(longsearch, "_search_star", side_effect=AssertionError("cache miss")):
                    with self.assertRaises(AssertionError):
                        longsearch.run_longsearch(validate=True)
                with mock.patch.object(longsearch, "_injection_recovery", return_value=stub_validation), \
                     mock.patch.object(longsearch, "_sensitivity_pass", return_value={"selected": "baseline", "variants": []}):
                    refreshed = longsearch.run_longsearch(validate=True)
                self.assertIsNotNone(refreshed["validation"])
                self.assertEqual(refreshed["validation"]["injection_recovery"]["method"], "stub")
                self.assertEqual(json.loads(path.read_text())["validation"]["injection_recovery"]["method"], "stub")

                # --force recomputes the search even without validation.
                with mock.patch.object(longsearch, "_search_star", wraps=longsearch._search_star) as spy:
                    self.assertEqual(
                        cli.main(["longsearch", "--force", "--skip-validation"]), 0)
                self.assertEqual(spy.call_count, 1)
                self.assertIsNone(json.loads(path.read_text())["validation"])

    def test_event_centroid_measures_shift(self):
        rng = np.random.default_rng(7)
        t = 100.0 + np.arange(0.0, 2.0, 2.0 / 1440.0)
        tc, t14 = 101.0, 0.15
        c1 = rng.normal(0.0, 0.001, len(t))
        c2 = rng.normal(0.0, 0.001, len(t))
        out = longsearch._event_centroid(t, c1, c2, tc, t14)
        self.assertIsNotNone(out)
        self.assertLess(out["offset_px"], 0.005)
        in_tr = np.abs(t - tc) <= 0.5 * t14
        x1, x2 = c1.copy(), c2.copy()
        x1[in_tr] += 0.05
        x2[in_tr] += 0.02
        out = longsearch._event_centroid(t, x1, x2, tc, t14)
        self.assertIsNotNone(out)
        self.assertAlmostEqual(out["dx"], 0.05, delta=0.005)
        self.assertAlmostEqual(out["dy"], 0.02, delta=0.005)
        self.assertGreater(out["significance"], 20.0)
        self.assertAlmostEqual(out["offset_px"], math.hypot(out["dx"], out["dy"]), places=9)
        self.assertAlmostEqual(out["offset_arcsec"], out["offset_px"] * longsearch.TESS_PIXEL_ARCSEC, places=9)
        self.assertIsNone(longsearch._event_centroid(t, None, c2, tc, t14))
        self.assertIsNone(longsearch._event_centroid(t, c1, c2, float(t[-1]) + 5.0, t14))

    def test_injection_recovery_on_patched_fixture(self):
        with tempfile.TemporaryDirectory() as td:
            proc_dir = pathlib.Path(td)
            self._write_sector(proc_dir, 501, 5, self._sector_arrays(1010.0, start=1000.0, depth=0.0012, seed=21))
            self._write_sector(proc_dir, 502, 6, self._sector_arrays(2010.0, start=2000.0, depth=0.0012, seed=22))
            with mock.patch.object(longsearch, "PROC_DIR", proc_dir), \
                 mock.patch.object(longsearch, "INJECTION_DURATIONS", (0.17,)), \
                 mock.patch.object(longsearch, "INJECTION_DEPTHS", (2400e-6, 300e-6)), \
                 mock.patch.object(longsearch, "INJECTION_POSITIONS", (0.5,)):
                inj = longsearch._injection_recovery()
        self.assertEqual(inj["n_sectors"], 2)
        self.assertEqual(len(inj["cells"]), 2)
        by_depth = {round(c["depth_ppm"]): c for c in inj["cells"]}
        for cell in inj["cells"]:
            self.assertEqual(cell["n"], 2)
            self.assertGreaterEqual(cell["recovery_rate"], 0.0)
            self.assertLessEqual(cell["recovery_rate"], 1.0)
            self.assertLessEqual(cell["n_clean"], cell["n_recovered"])
            self.assertLessEqual(cell["n_recovered"], cell["n_peak"])
            self.assertGreaterEqual(cell["n_background"], 0)
            self.assertLessEqual(cell["n_recovered"] + cell["n_background"], cell["n_peak"])
            self.assertEqual(cell["recovery_rate"], cell["n_recovered"] / cell["n"])
        self.assertEqual(by_depth[2400]["n_recovered"], 2)
        self.assertEqual(by_depth[2400]["n_clean"], 2)
        self.assertEqual(by_depth[2400]["n_background"], 0)
        self.assertAlmostEqual(by_depth[2400]["median_depth_fraction"], 1.0, delta=0.25)
        self.assertLessEqual(by_depth[300]["n_recovered"], by_depth[2400]["n_recovered"])
        self.assertEqual(len(inj["summary"]), 2)
        self.assertEqual([row["depth_ppm"] for row in inj["summary"]], [2400.0, 300.0])
        self.assertTrue(all("n_background" in row for row in inj["summary"]))
        self.assertIn("1 valid sampled-time position", inj["method"])
        self.assertIn("background coincidence", inj["method"])
        self.assertIn("every duration", inj["method"])
        att = inj["attenuation_check"]
        self.assertEqual(att["windows_days"], [1.8, 2.4, 3.0])
        self.assertEqual([r["window_days"] for r in att["rows"]], [1.8, 2.4, 3.0])
        for row in att["rows"]:
            self.assertEqual(row["n"], 6)
            self.assertLessEqual(row["n_peak"], row["n"])
            self.assertGreaterEqual(row["n_peak"], 0)


class TestAliasSearch(unittest.TestCase):
    """Unit tests for the global period-alias and harmonic search."""

    def _write_sector(self, proc_dir, tic, sector, t, flux, resid=None):
        path = pathlib.Path(proc_dir) / f"tic_{tic}_s{sector}.npz"
        if resid is None:
            resid = flux - 1.0
        np.savez_compressed(
            path, time=t, flux=flux, flux_err=np.full_like(t, 1e-4), cent1=np.zeros_like(t),
            cent2=np.zeros_like(t), flat=flux, trend=flux, resid=resid, meta="{}",
            n_clean=len(t), n_raw=len(t), raw_scatter=2e-4, flat_scatter=2e-4,
            baseline_days=float(t[-1] - t[0]),
        )
        return path

    def _transit_sector(self, start, period=10.0, t0=1502.0, depth=0.0015, duration=0.15,
                        sigma=250e-6, n_days=27.0, seed=1):
        rng = np.random.default_rng(seed)
        t = start + np.arange(0.0, n_days, 2.0 / 1440.0)
        phase = ((t - t0 + 0.5 * period) % period) - 0.5 * period
        dip = transit._trapezoid(phase, 0.0, depth, duration, 0.75, 0.0, 0.0)
        noise = rng.normal(0.0, sigma, len(t))
        return t, 1.0 + dip + noise, dip + noise

    def _inconsistent_record(self, tic, p0=5.0, t0=1502.0, oid="OSO-901"):
        return {
            "id": oid, "tic": tic, "label": "inconsistent_signal", "confidence": "low",
            "status": "ok", "stellar": {"radius_rsun": 1.0, "teff_k": 5800.0},
            "signal": {
                "period_days": p0, "t0": t0, "duration_hours": 3.6, "depth_ppm": 1500.0,
                "depth_err_ppm": 100.0, "snr": 15.0, "n_transits": 18, "depth_chi2_red": 50.0,
            },
            "flags": [
                {"code": "inconsistent_transit_depths", "severity": "hard", "detail": "stub"},
                {"code": "sector_inconsistent", "severity": "hard", "detail": "stub"},
                {"code": "odd_even_mismatch", "severity": "warning", "detail": "stub"},
            ],
            "ls": None, "bls": {"peaks": []}, "extension": {},
        }

    def _binned_dips(self, period, t0, duration, depth, extras=(), sigma=200e-6, seed=5):
        starts = ((1000.0, 27.0), (1050.0, 27.0), (1100.0, 27.0))
        rng = np.random.default_rng(seed)
        times = [start + np.arange(0.0, n_days, aliassearch.BIN_WIDTH_DAYS) for start, n_days in starts]
        t = np.concatenate(times)
        sec = np.concatenate([np.full(len(x), 100 + i, dtype=int) for i, x in enumerate(times)])
        y = rng.normal(0.0, sigma, len(t))
        k_min = int(math.floor((t[0] - t0) / period)) - 1
        k_max = int(math.ceil((t[-1] - t0) / period)) + 1
        for phase, extra_depth in ((0.0, depth),) + tuple(extras):
            for k in range(k_min, k_max + 1):
                tc = t0 + (k + phase) * period
                mask = np.abs(t - tc) < 1.2 * duration
                if np.any(mask):
                    y[mask] += transit._trapezoid(t[mask] - tc, 0.0, extra_depth, duration, 0.75, 0.0, 0.0)
        return t, y, sec

    def _summary(self, **overrides):
        sm = {
            "n_transits": 6, "n_detections": 5, "mean_depth": 0.0012, "mean_depth_err": 5e-5,
            "depth_snr": 24.0, "depth_chi2_red": 1.2, "depth_rms_fraction": 0.08,
            "odd_even_sigma": 1.0, "odd_even_fraction": 0.05,
            "per_sector": {"5": {"depth": 0.0012, "depth_err": 6e-5},
                           "6": {"depth": 0.00118, "depth_err": 6e-5}},
        }
        sm.update(overrides)
        return sm

    def test_alias_family_ratios_window_aliases_and_filters(self):
        fam = aliassearch.alias_family(0.1, [{"period_days": 4.0, "source": "signal"}], 100.0)
        by_period = {round(item["period_days"], 6): item for item in fam}
        self.assertEqual(len(by_period), len(fam), "family must not contain duplicates")
        self.assertEqual(by_period[4.0]["relation"], "base")
        self.assertEqual(by_period[8.0]["relation"], "harmonic_2x")
        self.assertEqual(by_period[12.0]["relation"], "harmonic_3x")
        self.assertEqual(by_period[16.0]["relation"], "harmonic_4x")
        self.assertEqual(by_period[2.0]["relation"], "subharmonic_2")
        self.assertEqual(by_period[6.0]["relation"], "ratio_3_2")
        self.assertEqual(by_period[round(4.0 / 3.0, 6)]["relation"], "subharmonic_3")
        self.assertEqual(by_period[1.0]["relation"], "subharmonic_4")
        self.assertEqual(by_period[round(8.0 / 3.0, 6)]["relation"], "ratio_2_3")
        alias_1d = by_period[round(1.0 / (0.25 + 2.0), 6)]
        self.assertEqual(alias_1d["relation"], "window_alias_1d_x2_plus")
        self.assertAlmostEqual(alias_1d["period_days"], 1.0 / 2.25, places=9)
        alias_year = by_period[round(1.0 / (0.25 + 2.0 / 365.25), 6)]
        self.assertEqual(alias_year["relation"], "window_alias_365.25d_x2_plus")
        self.assertEqual(alias_year["source"], "signal")
        alias_13d = by_period[round(1.0 / abs(0.25 - 1.0 / 13.7), 6)]
        self.assertEqual(alias_13d["relation"], "window_alias_13.7d_x1_minus")
        for item in fam:
            self.assertGreaterEqual(item["period_days"], 0.2)
            self.assertLessEqual(item["period_days"], 100.0 / 2.05)
        ordered = sorted(item["period_days"] for item in fam)
        for a, b in zip(ordered, ordered[1:]):
            self.assertGreaterEqual((b - a) / a, aliassearch.FAMILY_DEDUP_FRACTION - 1e-12)
        # Period floor: a 0.25-day base is below max(0.2, 1.3 * 0.2) = 0.26 days.
        short = aliassearch.alias_family(0.2, [{"period_days": 0.25, "source": "x"}], 100.0)
        self.assertGreaterEqual(min(item["period_days"] for item in short), 0.26 - 1e-12)
        self.assertLessEqual(max(item["period_days"] for item in short), 100.0 / 2.05)
        # Period ceiling: baseline / 2.05 keeps short periods and drops long ones.
        small = aliassearch.alias_family(0.1, [{"period_days": 4.0, "source": "signal"}], 10.0)
        periods = [item["period_days"] for item in small]
        self.assertIn(4.0, periods)
        self.assertIn(2.0, periods)
        self.assertNotIn(8.0, periods)
        self.assertLessEqual(max(periods), 10.0 / 2.05 + 1e-12)
        self.assertEqual(aliassearch.alias_family(0.1, [{"period_days": -1.0}, {"period_days": 0.0},
                                                         {"period_days": float("nan")}, {"source": "x"}], 100.0), [])

    def test_bases_for_deduplicates_ls_and_limits_bls_peaks(self):
        rec = {
            "signal": {"period_days": 4.0}, "ls": {"period": 4.001},
            "bls": {"peaks": [{"period": p} for p in (8.0, 12.0, 16.0, 20.0, 24.0, 28.0)]},
        }
        bases = aliassearch._bases_for(rec, {"period_days": 4.0})
        self.assertEqual([b["source"] for b in bases],
                         ["signal", "bls_peak_1", "bls_peak_2", "bls_peak_3", "bls_peak_4", "bls_peak_5"])
        self.assertEqual([b["period_days"] for b in bases], [4.0, 8.0, 12.0, 16.0, 20.0, 24.0])
        self.assertEqual(len(aliassearch._bases_for({}, {})), 0)

    def test_relation_to_signal_names(self):
        self.assertEqual(aliassearch._relation_to_signal(1.0), "same_period")
        self.assertEqual(aliassearch._relation_to_signal(0.998), "same_period")
        self.assertEqual(aliassearch._relation_to_signal(0.5), "half_period_alias")
        self.assertEqual(aliassearch._relation_to_signal(2.0), "harmonic_2x")
        self.assertEqual(aliassearch._relation_to_signal(2.995), "harmonic_3x")
        self.assertEqual(aliassearch._relation_to_signal(3.233), "unrelated")
        self.assertEqual(aliassearch._relation_to_signal(4.537), "unrelated")
        self.assertEqual(aliassearch._relation_to_signal(2.834), "unrelated")
        self.assertEqual(aliassearch._relation_to_signal(0.25), "unrelated")
        self.assertEqual(aliassearch._relation_to_signal(None), "unknown")
        self.assertEqual(aliassearch._relation_to_signal(float("nan")), "unknown")

    def test_variability_assessment_accepts_coherent_sinusoid_and_rejects_noise(self):
        period = 2.5
        rng = np.random.default_rng(21)
        parts_t, parts_f, parts_s = [], [], []
        for sec, start in ((5, 1000.0), (6, 1400.0), (7, 1800.0)):
            t = start + np.arange(0.0, 27.0, 2.0 / 1440.0)
            flux = (1.0 + 0.004 * np.sin(2 * np.pi * t / period + 0.4)
                    + 0.0008 * np.cos(4 * np.pi * t / period) + rng.normal(0.0, 300e-6, len(t)))
            parts_t.append(t)
            parts_f.append(flux)
            parts_s.append(np.full(len(t), sec, dtype=int))
        t = np.concatenate(parts_t)
        flux = np.concatenate(parts_f)
        sec = np.concatenate(parts_s)
        var = aliassearch._variability_assessment(
            {"id": "OSO-X", "signal": {"period_days": 5.0}}, t, flux, sec, float(t[-1] - t[0]))
        self.assertTrue(var["passed"], var["fail_reasons"])
        self.assertAlmostEqual(var["period_days"], period, delta=0.01)
        self.assertAlmostEqual(var["ls_peak_period_days"], period, delta=0.03)
        self.assertGreater(var["power_at_period"], 0.5)
        self.assertAlmostEqual(var["amplitude_ppm"], 4000.0, delta=700.0)
        self.assertAlmostEqual(var["global_amplitude_ppm"], 4000.0, delta=600.0)
        self.assertGreater(var["variation_explained"], 0.90)
        self.assertLess(var["phase_scatter_deg"], 12.0)
        self.assertEqual((var["n_sectors"], var["n_sectors_with_amplitude"]), (3, 3))
        self.assertEqual(var["needed_sectors_with_amplitude"], 2)
        self.assertEqual(var["relation_to_signal"], "harmonic_2x")
        self.assertAlmostEqual(var["p0_ratio"], 2.0, delta=0.02)
        self.assertEqual(var["fail_reasons"], [])
        self.assertTrue(all(var["checks"].values()))
        self.assertEqual(len(var["ls_peaks"]), 3)
        self.assertEqual(len(var["sector_amplitudes_ppm"]), 3)

        rng = np.random.default_rng(22)
        parts_f = []
        for start in (1000.0, 1400.0, 1800.0):
            t_sec = start + np.arange(0.0, 27.0, 2.0 / 1440.0)
            parts_f.append(1.0 + rng.normal(0.0, 1000e-6, len(t_sec)))
        noise = aliassearch._variability_assessment(
            {"id": "OSO-Y", "signal": {"period_days": 5.0}}, t, np.concatenate(parts_f), sec,
            float(t[-1] - t[0]))
        self.assertFalse(noise["passed"])
        self.assertTrue({"ls_power", "amplitude", "variation_explained"}.issubset(set(noise["fail_reasons"])))
        self.assertEqual(noise["fail_reasons"], [k for k, ok in noise["checks"].items() if not ok])
        self.assertEqual(noise["n_sectors"], 3)

        # A signal whose phase flips in one sector fails only the coherence cut:
        # the two in-phase sectors carry the periodogram, and the anti-phase
        # sector (25% amplitude) pushes the phase scatter above 45 degrees.
        rng = np.random.default_rng(24)
        parts_f = []
        for i, start in enumerate((1000.0, 1400.0, 1800.0)):
            t_sec = start + np.arange(0.0, 27.0, 2.0 / 1440.0)
            sign, scale = (1.0, 1.0) if i < 2 else (-1.0, 0.25)
            parts_f.append(1.0 + sign * scale * 0.004 * np.sin(2 * np.pi * t_sec / period + 0.4)
                           + rng.normal(0.0, 300e-6, len(t_sec)))
        anti = aliassearch._variability_assessment(
            {"id": "OSO-Z", "signal": {"period_days": 5.0}}, t, np.concatenate(parts_f), sec,
            float(t[-1] - t[0]))
        self.assertFalse(anti["passed"])
        self.assertEqual(anti["fail_reasons"], ["phase_scatter"])
        self.assertGreater(anti["phase_scatter_deg"], 45.0)

    def test_harmonic_metrics_two_sector_phase_coherence(self):
        rng = np.random.default_rng(23)
        period = 1.7
        n = 5000
        t = np.concatenate([np.linspace(1000.0, 1020.0, n), np.linspace(1100.0, 1120.0, n)])
        sec = np.concatenate([np.full(n, 5, dtype=int), np.full(n, 6, dtype=int)])
        w = 2 * np.pi / period
        y1 = 0.002 * np.cos(w * t[:n]) + 0.0005 * np.cos(2 * w * t[:n]) + rng.normal(0.0, 200e-6, n)
        y2 = 0.001 * np.cos(w * t[n:]) + rng.normal(0.0, 200e-6, n)
        m = aliassearch._harmonic_metrics(t, 1.0 + np.concatenate([y1, y2]), sec, period)
        self.assertEqual(m["n_sectors"], 2)
        self.assertEqual(m["n_sectors_with_amplitude"], 2)
        self.assertAlmostEqual(m["sector_amplitudes_ppm"][0], 2000.0, delta=180.0)
        self.assertAlmostEqual(m["sector_amplitudes_ppm"][1], 1000.0, delta=150.0)
        self.assertAlmostEqual(m["amplitude_ppm"], 1500.0, delta=200.0)
        self.assertAlmostEqual(m["global_amplitude_ppm"], 1500.0, delta=250.0)
        self.assertGreater(m["variation_explained"], 0.90)
        self.assertLess(m["phase_scatter_deg"], 5.0)
        self.assertGreater(m["raw_sigma_ppm"], 1000.0)
        self.assertGreater(m["median_sector_rms_before_ppm"], m["median_sector_rms_after_ppm"])
        # Opposite phase in the second sector raises the phase scatter.
        y2_opp = 0.001 * np.cos(w * t[n:] + np.pi) + rng.normal(0.0, 200e-6, n)
        m_opp = aliassearch._harmonic_metrics(t, 1.0 + np.concatenate([y1, y2_opp]), sec, period)
        self.assertGreater(m_opp["phase_scatter_deg"], 60.0)
        self.assertAlmostEqual(m_opp["amplitude_ppm"], 1500.0, delta=220.0)

    def test_consistency_rules(self):
        ok = aliassearch._consistency(self._summary(), 0.15, 4.0)
        self.assertTrue(ok["consistent"], ok["reasons"])
        self.assertEqual(ok["reasons"], [])
        self.assertAlmostEqual(ok["detection_fraction"], 5 / 6, places=9)
        self.assertTrue(all(ok["checks"].values()))
        self.assertLess(ok["sector_diff"]["sigma"], 1.0)
        # Depth scatter needs both a large chi2 and a large fractional RMS.
        self.assertIn("depth_scatter", aliassearch._consistency(
            self._summary(depth_chi2_red=9.0, depth_rms_fraction=0.4), 0.15, 4.0)["reasons"])
        self.assertNotIn("depth_scatter", aliassearch._consistency(
            self._summary(depth_chi2_red=9.0, depth_rms_fraction=0.1), 0.15, 4.0)["reasons"])
        # Odd/even mismatch needs both sigma and fractional difference.
        self.assertIn("odd_even_mismatch", aliassearch._consistency(
            self._summary(odd_even_sigma=5.0, odd_even_fraction=0.2), 0.15, 4.0)["reasons"])
        self.assertNotIn("odd_even_mismatch", aliassearch._consistency(
            self._summary(odd_even_sigma=5.0, odd_even_fraction=0.1), 0.15, 4.0)["reasons"])
        # Sector inconsistency needs > 3 sigma and > 30% difference.
        bad_sector = self._summary(per_sector={"5": {"depth": 0.0020, "depth_err": 5e-5},
                                              "6": {"depth": 0.0010, "depth_err": 5e-5}})
        res = aliassearch._consistency(bad_sector, 0.15, 4.0)
        self.assertIn("sector_inconsistent", res["reasons"])
        self.assertGreater(res["sector_diff"]["sigma"], 3.0)
        self.assertGreater(res["sector_diff"]["fraction"], 0.3)
        near_sector = self._summary(per_sector={"5": {"depth": 0.0012, "depth_err": 6e-5},
                                             "6": {"depth": 0.0011, "depth_err": 6e-5}})
        self.assertNotIn("sector_inconsistent", aliassearch._consistency(near_sector, 0.15, 4.0)["reasons"])
        # Epoch counts and detection fraction.
        res = aliassearch._consistency(self._summary(n_transits=10, n_detections=2), 0.15, 4.0)
        self.assertIn("fewer_than_3_detected_epochs", res["reasons"])
        self.assertIn("detection_fraction_low", res["reasons"])
        res = aliassearch._consistency(self._summary(n_transits=10, n_detections=3), 0.15, 4.0)
        self.assertNotIn("detection_fraction_low", res["reasons"])
        res = aliassearch._consistency(self._summary(n_transits=2, n_detections=2), 0.15, 4.0)
        self.assertIn("fewer_than_3_covered_epochs", res["reasons"])
        # Depth SNR uses depth/error and requires a positive depth.
        self.assertIn("depth_snr_low", aliassearch._consistency(
            self._summary(mean_depth=0.0001, mean_depth_err=5e-5, depth_snr=2.0), 0.15, 4.0)["reasons"])
        self.assertIn("depth_snr_low", aliassearch._consistency(
            self._summary(mean_depth=-0.001, depth_snr=-20.0), 0.15, 4.0)["reasons"])
        # Duration must not exceed 45% of the period.
        self.assertIn("duration_too_wide", aliassearch._consistency(self._summary(), 0.5, 1.0)["reasons"])
        self.assertNotIn("duration_too_wide", aliassearch._consistency(self._summary(), 0.45, 1.0)["reasons"])
        # Undefined odd/even values arrive as NaN and must be reported as None.
        nan_res = aliassearch._consistency(
            self._summary(odd_even_sigma=float("nan"), odd_even_fraction=float("nan")), 0.15, 4.0)
        self.assertIsNone(nan_res["odd_even_sigma"])
        self.assertIsNone(nan_res["odd_even_fraction"])
        self.assertNotIn("odd_even_mismatch", nan_res["reasons"])

    def test_off_phase_checks_primary_secondary_off_phase_and_ratio_gate(self):
        period, t0, duration, depth = 4.0, 1000.0, 0.15, 0.002
        t, y, sec = self._binned_dips(period, t0, duration, depth, seed=6)
        clean = aliassearch._off_phase_checks(t, y, sec, period, t0, duration, depth)
        self.assertIsNone(clean["secondary"])
        self.assertIsNone(clean["off_phase_dip"])
        self.assertGreater(clean["n_phases_scanned"], 10)
        self.assertLess((clean["best_non_half_phase"] or {}).get("depth_snr", 0.0), 5.0)
        # A 30% deep dip at phase 0.5 is recorded as a secondary eclipse, not an off-phase dip.
        t, y, sec = self._binned_dips(period, t0, duration, depth, extras=((0.5, 0.0006),), seed=6)
        secondary = aliassearch._off_phase_checks(t, y, sec, period, t0, duration, depth)
        self.assertIsNotNone(secondary["secondary"])
        self.assertEqual(secondary["secondary"]["phase"], 0.5)
        self.assertAlmostEqual(secondary["secondary"]["depth_ppm"], 600.0, delta=120.0)
        self.assertAlmostEqual(secondary["secondary"]["depth_ratio"], 0.3, delta=0.08)
        self.assertGreaterEqual(secondary["secondary"]["depth_snr"], 5.0)
        self.assertIsNone(secondary["off_phase_dip"])
        # A dip at phase 0.3 rejects the ephemeris as an off-phase dip.
        t, y, sec = self._binned_dips(period, t0, duration, depth, extras=((0.3, 0.0008),), seed=6)
        off = aliassearch._off_phase_checks(t, y, sec, period, t0, duration, depth)
        self.assertIsNotNone(off["off_phase_dip"])
        self.assertAlmostEqual(off["off_phase_dip"]["phase"], 0.3, delta=0.05)
        self.assertGreaterEqual(off["off_phase_dip"]["depth_ratio"], 0.15)
        self.assertGreaterEqual(off["off_phase_dip"]["depth_snr"], 5.0)
        self.assertIsNone(off["secondary"])
        # A significant but shallow dip (< 15% of the primary) is not an off-phase rejection.
        t, y, sec = self._binned_dips(period, t0, duration, 0.004, extras=((0.3, 0.0005),),
                                      sigma=80e-6, seed=7)
        shallow = aliassearch._off_phase_checks(t, y, sec, period, t0, duration, 0.004)
        self.assertIsNone(shallow["off_phase_dip"])
        self.assertIsNotNone(shallow["best_non_half_phase"])
        self.assertGreaterEqual(shallow["best_non_half_phase"]["depth_snr"], 5.0)
        self.assertLess(shallow["best_non_half_phase"]["depth_ppm"] / 4000.0, 0.15)
        # Phases outside the old 0.10-0.90 grid are scanned: at a 3% duty cycle
        # a deep dip at phase 0.08 or 0.92 is 2.5+ durations from the primary.
        for extra_phase in (0.08, 0.92):
            t, y, sec = self._binned_dips(10.0, 1000.0, 0.3, 0.002,
                                          extras=((extra_phase, 0.001),), seed=8)
            early = aliassearch._off_phase_checks(t, y, sec, 10.0, 1000.0, 0.3, 0.002)
            self.assertFalse(early["unverifiable"])
            self.assertIsNotNone(early["off_phase_dip"])
            self.assertAlmostEqual(early["off_phase_dip"]["phase"], extra_phase, delta=0.02)
            self.assertGreaterEqual(early["off_phase_dip"]["depth_ratio"], 0.15)
            self.assertGreaterEqual(early["off_phase_dip"]["depth_snr"], 5.0)
        # At 0.25 P neither an independent off-phase box nor a clean phase-0.5
        # secondary exists: the check must refuse to certify the candidate.
        t, y, sec = self._binned_dips(4.0, 1000.0, 1.0, 0.002, seed=6)
        wide = aliassearch._off_phase_checks(t, y, sec, 4.0, 1000.0, 1.0, 0.002)
        self.assertTrue(wide["unverifiable"])
        self.assertFalse(wide["secondary_checked"])
        self.assertEqual(wide["n_phases_scanned"], 0)
        self.assertIsNone(wide["secondary"])
        self.assertIsNone(wide["off_phase_dip"])
        # At 0.19 P no non-half phase remains, but the phase-0.5 secondary is
        # still measured and checked.
        t, y, sec = self._binned_dips(4.0, 1000.0, 0.76, 0.002, extras=((0.5, 0.001),), seed=6)
        narrow = aliassearch._off_phase_checks(t, y, sec, 4.0, 1000.0, 0.76, 0.002)
        self.assertFalse(narrow["unverifiable"])
        self.assertTrue(narrow["secondary_checked"])
        self.assertEqual(narrow["n_phases_scanned"], 0)
        self.assertIsNotNone(narrow["secondary"])
        self.assertEqual(narrow["secondary"]["phase"], 0.5)

    def test_capture_fraction_primary_secondary_and_unaligned(self):
        detections = [{"tc": 1000.0 + 10.0 * k} for k in range(1, 5)]
        cap = aliassearch._capture_fraction(detections, 10.0, 1000.0, 0.1, 0.1)
        self.assertEqual((cap["n_detected"], cap["n_captured"]), (4, 4))
        self.assertAlmostEqual(cap["fraction"], 1.0)
        self.assertAlmostEqual(cap["tolerance_days"], 0.075)
        secondary = [{"tc": 1005.0 + 10.0 * k} for k in range(4)]
        cap = aliassearch._capture_fraction(secondary, 10.0, 1000.0, 0.1, 0.1)
        self.assertEqual(cap["fraction"], 1.0)
        mixed = [{"tc": tc} for tc in (1000.0, 1010.0, 1012.5, 1013.8)]
        cap = aliassearch._capture_fraction(mixed, 10.0, 1000.0, 0.1, 0.1)
        self.assertEqual((cap["n_detected"], cap["n_captured"]), (4, 2))
        self.assertAlmostEqual(cap["fraction"], 0.5)
        wide = aliassearch._capture_fraction([{"tc": 1020.2}], 10.0, 1000.0, 0.05, 0.5)
        self.assertAlmostEqual(wide["tolerance_days"], 0.25)
        self.assertEqual(wide["fraction"], 1.0)
        self.assertIsNone(aliassearch._capture_fraction([], 10.0, 1000.0, 0.1, 0.1))

    def test_cli_aliassearch_resolves_harmonic_alias_reuses_cache_and_isolates_limit(self):
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            results_dir, web_dir, proc_dir = root / "results", root / "web", root / "proc"
            for d in (results_dir, web_dir, proc_dir):
                d.mkdir()
            tic = 999001
            for i, (sector, start) in enumerate(((5, 1500.0), (6, 1550.0), (7, 1600.0))):
                t, flux, resid = self._transit_sector(start, seed=11 + i)
                self._write_sector(proc_dir, tic, sector, t, flux, resid)
            rec = self._inconsistent_record(tic)
            (results_dir / "vetted_raw.json").write_text(json.dumps([rec]))
            with mock.patch.object(config, "RESULTS_DIR", results_dir), \
                 mock.patch.object(config, "WEB_DATA_DIR", web_dir), \
                 mock.patch.object(longsearch, "PROC_DIR", proc_dir):
                # A limited run writes only its own file.
                self.assertEqual(cli.main(["aliassearch", "--limit", "1"]), 0)
                limit_path = results_dir / "aliassearch.limit1.json"
                self.assertTrue(limit_path.exists())
                self.assertFalse((results_dir / "aliassearch.json").exists())
                self.assertFalse((web_dir / "aliassearch.json").exists())
                limited = json.loads(limit_path.read_text())
                self.assertEqual(limited["scope"]["n_stars"], 1)
                self.assertEqual(limited["stars"][0]["outcome"], "resolved_period")

                # Full run writes both canonical copies and resolves the 2x alias.
                self.assertEqual(cli.main(["aliassearch"]), 0)
                path = results_dir / "aliassearch.json"
                self.assertTrue(path.exists())
                payload = json.loads(path.read_text())
                self.assertEqual(json.loads((web_dir / "aliassearch.json").read_text()), payload)
                counts, scope = payload["counts"], payload["scope"]
                self.assertEqual(payload["method"], aliassearch.METHOD)
                self.assertEqual((scope["n_stars"], scope["n_sectors_searched"]), (1, 3))
                self.assertEqual(scope["sectors"], [5, 6, 7])
                self.assertAlmostEqual(scope["baseline_max_days"], 127.0, delta=0.05)
                self.assertEqual(scope["n_cadences"], sum(s["n_points"] for s in payload["stars"]))
                self.assertEqual(counts["n_resolved_period"], 1)
                self.assertEqual(counts["n_resolved_variability"], 0)
                self.assertEqual(counts["n_unresolved"], 0)
                self.assertEqual(counts["resolved_period_ids"], ["OSO-901"])
                self.assertGreaterEqual(counts["n_candidates_tested"], 20)
                self.assertGreaterEqual(counts["n_original_ephemeris_candidates"], 1)
                for reason in ("depth_scatter", "odd_even_mismatch", "matches_original_ephemeris"):
                    self.assertIn(reason, counts["candidate_rejection_counts"])
                star = payload["stars"][0]
                self.assertEqual(star["outcome"], "resolved_period")
                self.assertEqual(star["label_unchanged"], "inconsistent_signal")
                self.assertEqual(star["signal"]["hard_flags"],
                                 ["inconsistent_transit_depths", "sector_inconsistent"])
                self.assertFalse(star["variability"]["passed"])
                self.assertIn("ls_power", star["variability"]["fail_reasons"])
                self.assertEqual(star["unresolved_reasons"], [])
                res = star["resolution"]
                self.assertEqual(res["type"], "consistent_ephemeris")
                self.assertAlmostEqual(res["period_days"], 10.0, delta=0.02)
                self.assertAlmostEqual(res["input_period_days"], 10.0, places=9)
                self.assertEqual((res["source"], res["relation"]), ("signal", "harmonic_2x"))
                self.assertAlmostEqual(res["p0_ratio"], 0.5, delta=0.002)
                self.assertEqual(res["relation_to_signal"], "half_period_alias")
                self.assertGreaterEqual(res["depth_snr"], 7.0)
                self.assertGreaterEqual(res["n_transits"], 3)
                self.assertGreaterEqual(res["n_detections"], 3)
                self.assertGreaterEqual(res["original_capture"]["fraction"], 0.8)
                self.assertIsNone(res["secondary_eclipse"])
                self.assertIn("not a confirmed planet", res["note"])
                self.assertGreaterEqual(star["period_search"]["n_passed"], 1)
                self.assertEqual(star["period_search"]["n_passed"],
                                 len(star["period_search"]["resolved_ephemerides"]))
                self.assertIsNotNone(star["period_search"]["best_failed"])
                self.assertIn("diagnostic stage", " ".join(payload["notes"]))
                self.assertIn("no candidate is a confirmed planet", " ".join(payload["notes"]))

                # Without --force the cached payload is reused.
                with mock.patch.object(aliassearch, "_analyze_target", side_effect=AssertionError("cache miss")):
                    self.assertEqual(cli.main(["aliassearch"]), 0)
                # A missing or stale web copy is restored from the cached results without re-analysis.
                web_copy = web_dir / "aliassearch.json"
                web_copy.write_text("{}")
                with mock.patch.object(aliassearch, "_analyze_target", side_effect=AssertionError("cache miss")):
                    self.assertEqual(cli.main(["aliassearch"]), 0)
                self.assertEqual(json.loads(web_copy.read_text()), payload)
                # A cache with different star IDs or settings is not reused.
                wrong_ids = dict(payload)
                wrong_ids["stars"] = [dict(payload["stars"][0], id="OSO-999")]
                path.write_text(json.dumps(wrong_ids))
                with mock.patch.object(aliassearch, "_analyze_target", wraps=aliassearch._analyze_target) as spy:
                    refreshed = aliassearch.run_aliassearch()
                self.assertEqual(spy.call_count, 1)
                self.assertEqual(refreshed["stars"][0]["id"], "OSO-901")
                wrong_settings = dict(payload, settings=dict(payload["settings"], var_min_power=0.99))
                path.write_text(json.dumps(wrong_settings))
                with mock.patch.object(aliassearch, "_analyze_target", wraps=aliassearch._analyze_target) as spy:
                    refreshed = aliassearch.run_aliassearch()
                self.assertEqual(spy.call_count, 1)
                self.assertEqual(refreshed["settings"], aliassearch._settings())
                # A stale cache (wrong star count) is not reused.
                stale = dict(payload)
                stale["counts"] = dict(counts, n_stars=99)
                path.write_text(json.dumps(stale))
                with mock.patch.object(aliassearch, "_analyze_target", wraps=aliassearch._analyze_target) as spy:
                    refreshed = aliassearch.run_aliassearch()
                self.assertEqual(spy.call_count, 1)
                self.assertEqual(refreshed["counts"]["n_stars"], 1)
                # --force recomputes the search even when a valid cache exists.
                with mock.patch.object(aliassearch, "_analyze_target", wraps=aliassearch._analyze_target) as spy:
                    self.assertEqual(cli.main(["aliassearch", "--force"]), 0)
                self.assertEqual(spy.call_count, 1)


class TestLongSearchWebData(unittest.TestCase):
    """Repo-level checks that the dashboard long-search payload is current and complete."""

    @classmethod
    def setUpClass(cls):
        cls.results = json.loads((config.RESULTS_DIR / "longsearch.json").read_text())
        cls.web = json.loads((config.WEB_DATA_DIR / "longsearch.json").read_text())
        cls.payload = cls.web

    def test_web_payload_matches_results_and_counts(self):
        p = self.payload
        self.assertEqual(self.results, self.web)
        self.assertEqual(p["method"], longsearch.METHOD)
        counts, scope = p["counts"], p["scope"]
        events, singles, pairs = p["events"], p["single_transit_candidates"], p["long_period_candidates"]
        self.assertEqual(scope["n_stars"], 356)
        self.assertEqual(scope["n_stars_with_sectors"], 356)
        self.assertEqual(scope["n_flagged_stars"], 163)
        self.assertEqual(scope["n_unflagged_stars"], 193)
        self.assertEqual(scope["n_sectors_searched"], 1185)
        self.assertEqual(scope["n_cadences"], 17769285)
        self.assertEqual(counts["n_flagged_stars"], 163)
        self.assertEqual(counts["n_unflagged_stars"], 193)
        self.assertEqual(p["score_uncertainty_method"], longsearch.SCORE_RANGE_NOTE)
        self.assertIsNotNone(p["validation"]["sensitivity_pass"])
        self.assertEqual(p["validation"]["sensitivity_pass"]["selected"], "baseline")
        for r in p["candidate_ranking"]:
            self.assertLessEqual(r["score_low"], r["score"])
            self.assertLessEqual(r["score"], r["score_high"])
            self.assertTrue(r["rank_factors"] is not None)
        self.assertEqual(counts["n_stars"], scope["n_stars"])
        self.assertEqual(counts["n_sectors_searched"], scope["n_sectors_searched"])
        self.assertEqual(counts["n_events_snr_ge_7"], len(events))
        self.assertEqual(counts["n_single_transit_candidates"], len(singles))
        self.assertEqual(counts["n_planet_like_candidates"], sum(1 for s in singles if s["planet_like"]))
        self.assertEqual(counts["n_long_period_candidates"], len(pairs))
        self.assertEqual(counts["n_new_long_period_candidates"], len(p["new_long_period_candidates"]))
        self.assertEqual(sum(counts["events_by_classification"].values()), len(events))
        self.assertEqual(sum(counts["long_period_by_classification"].values()), len(pairs))
        self.assertEqual(counts["n_events_matched_existing_ephemeris"],
                         sum(1 for e in events if e["ephemeris_match"] is not None))
        self.assertEqual(counts["n_events_common_mode"], counts["events_by_classification"].get("common_mode_suspect", 0))
        self.assertEqual(counts["n_events_trend_suspect"], counts["events_by_classification"].get("trend_suspect", 0))
        self.assertEqual(p["settings"]["window_days"], longsearch.WINDOW_DAYS)
        self.assertEqual(p["settings"]["detection_snr"], longsearch.DETECTION_SNR)
        self.assertEqual(p["settings"]["long_period_min_days"], longsearch.LONG_PERIOD_MIN_DAYS)
        self.assertEqual(p["settings"]["pool_snr"], longsearch.POOL_SNR)
        self.assertTrue(any(s["id"] == "OSO-045" for s in singles))
        self.assertFalse(any(s["id"] == "OSO-050" for s in singles))

    def test_events_follow_classification_rules(self):
        p = self.payload
        for e in p["events"]:
            with self.subTest(id=e["id"], sector=e["sector"], tc=e["tc_btjd"]):
                self.assertIn(e["classification"], longsearch.CLASSIFICATIONS)
                self.assertGreaterEqual(e["snr"], longsearch.DETECTION_SNR)
                self.assertGreater(e["depth_ppm"], 0)
                self.assertGreater(e["depth_err_ppm"], 0)
                self.assertGreater(e["duration_hours"], 0)
                self.assertLessEqual(e["t14_days"], longsearch.MAX_T14_DAYS + 1e-6)
                for key in ("tc_btjd", "depth_ppm", "resid_ratio", "implied_radius_rjup",
                            "coverage", "half_ratio", "ingress_frac"):
                    self.assertTrue(math.isfinite(e[key]), key)
                if e["classification"] == "existing_signal":
                    self.assertIsNotNone(e["ephemeris_match"])
                else:
                    self.assertIsNone(e["ephemeris_match"])
                if e["classification"] == "common_mode_suspect":
                    self.assertGreaterEqual(e["n_coincident"], longsearch.COINCIDENCE_MIN_STARS)
                    self.assertLess(e["depth_ppm"], longsearch.COINCIDENCE_MAX_DEPTH * 1e6)
                if e["classification"] == "single_transit_candidate":
                    self.assertNotIn(e["star_label"], ("known_object", "eclipsing_binary_candidate"))
                    self.assertLess(e["n_coincident"], longsearch.COINCIDENCE_MIN_STARS)
                    self.assertNotIn("resid_veto", e["flags"])
                    self.assertNotIn("centroid_off_target", e["flags"])
                self.assertNotIn("planet_confirmed", e)

    def test_single_and_long_period_candidates_are_honest(self):
        p = self.payload
        for s in p["single_transit_candidates"]:
            with self.subTest(id=s["id"]):
                self.assertEqual(s["classification"], "single_transit_candidate")
                self.assertIsNone(s["ephemeris_match"])
                self.assertNotIn(s["star_label"], ("known_object", "eclipsing_binary_candidate"))
                self.assertLess(s["n_coincident"], longsearch.COINCIDENCE_MIN_STARS)
                self.assertNotIn("common_mode", s["flags"])
                self.assertNotIn("ephemeris_primary", s["flags"])
                self.assertNotIn("ephemeris_secondary", s["flags"])
                self.assertIsNotNone(s["resid_snr"])
                self.assertGreater(s["resid_snr"], 0)
        candidates = [s for s in p["single_transit_candidates"] if s["id"] == "OSO-045"]
        self.assertEqual(len(candidates), 1)
        oso045 = candidates[0]
        self.assertEqual((oso045["sector"], oso045["star_label"]), (32, "inconsistent_signal"))
        self.assertAlmostEqual(oso045["tc_btjd"], 2183.132, delta=0.01)
        self.assertAlmostEqual(oso045["duration_hours"], 2.256, delta=0.05)
        self.assertAlmostEqual(oso045["depth_ppm"], 2444.0, delta=10.0)
        self.assertAlmostEqual(oso045["snr"], 7.01, delta=0.05)
        self.assertAlmostEqual(oso045["resid_snr"], 7.28, delta=0.05)
        self.assertEqual(oso045["flags"], ["v_shaped_mild"])
        self.assertTrue(oso045["planet_like"])
        self.assertLess(oso045["implied_radius_rjup"], 2.5)
        oso050_events = [e for e in p["events"] if e["id"] == "OSO-050" and e["sector"] == 5
                         and abs(e["tc_btjd"] - 1444.065) < 0.05]
        self.assertEqual(len(oso050_events), 1)
        self.assertEqual(oso050_events[0]["classification"], "common_mode_suspect")
        self.assertGreaterEqual(oso050_events[0]["n_coincident"], longsearch.COINCIDENCE_MIN_STARS)
        new_pairs = [c for c in p["long_period_candidates"] if c["classification"] == "long_period_candidate"]
        self.assertEqual(p["new_long_period_candidates"], new_pairs)
        self.assertEqual(new_pairs, [])
        self.assertEqual(sorted(c["id"] for c in p["long_period_candidates"]), ["OSO-118", "OSO-122"])
        self.assertTrue(all(c["classification"] == "known_star_long_period_pair"
                            for c in p["long_period_candidates"]))
        for c in p["long_period_candidates"]:
            with self.subTest(id=c["id"], period=c["period_days"]):
                self.assertIn(c["classification"], longsearch.PAIR_CLASSIFICATIONS)
                self.assertIn(c["status"], ("supported", "pair_only"))
                self.assertGreaterEqual(c["period_days"], longsearch.LONG_PERIOD_MIN_DAYS - 1e-9)
                self.assertEqual(len(c["defining_events"]), 2)
                for ev in c["defining_events"]:
                    self.assertFalse(ev["ephemeris_matched"])
                if c["status"] == "pair_only":
                    self.assertEqual(c["n_detected_extra"], 0)
                    self.assertEqual(c["n_missed_extra"], 0)
                    self.assertIn("pair_only", c["flags"])
                else:
                    self.assertGreaterEqual(c["n_detected_extra"], 1)
                    self.assertEqual(c["n_missed_extra"], 0)
                if c["classification"] == "long_period_candidate":
                    self.assertTrue(c["planet_like"])

    def test_summary_caveat_matches_single_transit_search(self):
        summary = json.loads((config.RESULTS_DIR / "summary.json").read_text())
        web_summary = json.loads((config.WEB_DATA_DIR / "summary.json").read_text())
        self.assertEqual(summary["caveats"], web_summary["caveats"])
        caveats = " ".join(summary["caveats"])
        self.assertNotIn("single-transit search were not used", caveats)
        self.assertIn("dedicated single-transit search", caveats)
        self.assertIn("all 356 survey stars", caveats)
        self.assertIn("193 unflagged with Sectors 108-109 downloaded", caveats)
        self.assertIn("1.6% at 300 ppm", caveats)
        self.assertIn("13.3% at 600 ppm", caveats)
        self.assertIn("44.1% at 1200 ppm", caveats)
        self.assertIn("58.3% at 2400 ppm", caveats)
        self.assertIn("25 coincident background events excluded", caveats)
        self.assertIn("53 background sites counted before detection cuts", caveats)

    def test_validation_blocks_are_internally_consistent(self):
        p = self.payload
        val = p["validation"]
        self.assertIsNotNone(val)
        inj = val["injection_recovery"]
        self.assertEqual(inj["n_sectors"], len(inj["sectors"]))
        self.assertEqual(inj["n_sectors"], 10)
        self.assertEqual(len(inj["cells"]), len(inj["durations_hours"]) * len(inj["depths_ppm"]))
        n_pos = len(inj["positions_fraction"])
        for cell in inj["cells"]:
            self.assertEqual(cell["n"], inj["n_sectors"] * n_pos)
            self.assertLessEqual(cell["n_recovered"], cell["n_peak"])
            self.assertLessEqual(cell["n_clean"], cell["n_recovered"])
            self.assertGreaterEqual(cell["n_background"], 0)
            self.assertLessEqual(cell["n_recovered"] + cell["n_background"], cell["n_peak"])
            self.assertAlmostEqual(cell["recovery_rate"], cell["n_recovered"] / cell["n"], places=9)
            self.assertAlmostEqual(cell["clean_rate"], cell["n_clean"] / cell["n"], places=9)
        self.assertEqual(len(inj["summary"]), len(inj["depths_ppm"]))
        for row, depth in zip(inj["summary"], inj["depths_ppm"]):
            rows = [c for c in inj["cells"] if abs(c["depth_ppm"] - depth) < 1e-6]
            self.assertAlmostEqual(row["depth_ppm"], depth)
            self.assertEqual(row["n"], sum(c["n"] for c in rows))
            self.assertEqual(row["n_recovered"], sum(c["n_recovered"] for c in rows))
            self.assertEqual(row["n_clean"], sum(c["n_clean"] for c in rows))
            self.assertEqual(row["n_background"], sum(c["n_background"] for c in rows))
        self.assertGreater(sum(c["n_background"] for c in inj["cells"]), 0)
        self.assertIn("background coincidence", inj["method"])
        self.assertIn("every duration", inj["method"])
        by_depth = {row["depth_ppm"]: row for row in inj["summary"]}
        self.assertEqual([by_depth[d]["n_recovered"] for d in (300.0, 600.0, 1200.0, 2400.0)],
                         [2, 16, 53, 70])
        self.assertEqual([by_depth[d]["n_background"] for d in (300.0, 600.0, 1200.0, 2400.0)],
                         [5, 7, 6, 7])
        self.assertEqual([by_depth[d]["n_background_sites"] for d in (300.0, 600.0, 1200.0, 2400.0)],
                         [15, 14, 13, 11])
        self.assertEqual(sum(row["n_background_sites"] for row in inj["summary"]), 53)
        att = inj["attenuation_check"]
        self.assertEqual(att["duration_hours"], 12.0)
        self.assertEqual(att["depths_ppm"], [600.0, 1200.0, 2400.0])
        self.assertEqual(att["windows_days"], [1.8, 2.4, 3.0])
        self.assertEqual([r["window_days"] for r in att["rows"]], [1.8, 2.4, 3.0])
        for row in att["rows"]:
            self.assertEqual(row["n"], 90)
            self.assertLessEqual(row["n_peak"], row["n"])
            self.assertGreaterEqual(row["n_peak"], 0)
            self.assertIsNotNone(row["median_depth_fraction"])
            self.assertGreater(row["median_depth_fraction"], 0)
        self.assertIn("1.8 days", att["method"])
        eph = val["existing_ephemeris"]
        counts = p["counts"]
        self.assertEqual(eph["n_events_snr_ge_7"], counts["n_events_snr_ge_7"])
        self.assertEqual(eph["n_events_matched"], counts["n_events_matched_existing_ephemeris"])
        self.assertEqual(sum(eph["by_source"].values()), eph["n_events_matched"])
        self.assertEqual(
            eph["n_events_matched"] + counts["n_events_common_mode"] + counts["n_events_trend_suspect"]
            + counts["n_events_blend_or_off_target"] + counts["n_events_known_star_dip"]
            + counts["n_events_eclipsing_or_variable_dip"] + counts["n_single_transit_candidates"],
            eph["n_events_snr_ge_7"],
        )
        sysctl = val["systematics_control"]
        self.assertEqual(sysctl["n_refined_events"], counts["n_refined_events"])
        self.assertEqual(sysctl["n_pool_events_snr_ge_5"], counts["n_pool_events_snr_ge_5"])
        self.assertEqual(sysctl["n_common_mode_flagged_snr_ge_7"], counts["n_events_common_mode"])
        self.assertEqual(sysctl["n_trend_vetoed_snr_ge_7"], counts["n_events_trend_suspect"])


def _pixel_tpf(tic=901001, t_start=0.0, n_days=20.0, noise=0.002, seed=0):
    """Compact synthetic TPF with a central Gaussian PSF and 2-minute cadence."""
    rng = np.random.default_rng(seed + int(tic))
    t = t_start + np.arange(0.0, n_days, 2.0 / 1440.0)
    ny, nx = 13, 11
    yy, xx = np.indices((ny, nx))
    cy, cx = 5.3, 4.7
    psf = np.exp(-(((yy - cy) ** 2 + (xx - cx) ** 2) / (2.0 * 1.1 ** 2)))
    base = 0.05 + 3.0 * psf
    flux = base[None, :, :] + rng.normal(0.0, noise, (len(t), ny, nx))
    aperture = np.zeros((ny, nx), dtype=bool)
    aperture[4:7, 3:6] = True
    zeros = np.zeros(len(t), dtype=float)
    return {
        "time": t, "flux": flux, "flux_err": np.full_like(flux, noise),
        "pos1": zeros, "pos2": zeros, "aperture": aperture, "pixel_scale_arcsec": 21.0,
        "timedel_s": 120.0,
    }


def _multi_year_proc(sector, t_start, n_days=20.0, sigma=2e-4, seed=0):
    rng = np.random.default_rng(seed + sector)
    t = t_start + np.arange(0.0, n_days, 2.0 / 1440.0)
    t = t[rng.random(len(t)) < 0.92]
    slow = 2.5e-4 * np.sin(2 * np.pi * (t - t_start) / 6.3) + 1.0e-4 * ((t - t_start) / n_days - 0.5)
    flux = 1.0 + slow + rng.normal(0.0, sigma, len(t))
    flat, trend = tess.flatten(t, flux, 0.75)
    n = len(t)
    return {
        "time": t, "flux": flux, "flux_err": np.full(n, sigma),
        "cent1": 1000.0 + rng.normal(0.0, 0.004, n), "cent2": -500.0 + rng.normal(0.0, 0.004, n),
        "flat": flat, "trend": trend, "resid": flat - 1.0,
        "meta": {"sector": sector}, "n_clean": n, "n_raw": n,
        "raw_scatter": float(robust_sigma(flux - np.median(flux))),
        "flat_scatter": float(robust_sigma(flat - 1.0)),
        "baseline_days": float(t[-1] - t[0]),
    }


class TestValidationMultiYear(unittest.TestCase):
    """Unit tests for multi-year injection validation and false-positive channels."""

    def test_injection_profile_and_channels(self):
        t = np.arange(0.0, 40.0, 0.001)
        period, t0, duration, depth = 10.0, 3.0, 0.2, 0.001
        i_primary = int(np.argmin(np.abs(t - t0)))
        i_secondary = int(np.argmin(np.abs(t - (t0 + 0.5 * period))))
        i_next = int(np.argmin(np.abs(t - (t0 + period))))
        i_quiet = int(np.argmin(np.abs(t - (t0 + 2.3))))

        flat = validate._periodic_injection(t, period, t0, depth, duration)
        self.assertAlmostEqual(flat[i_primary], -depth, places=12)
        self.assertAlmostEqual(flat[i_secondary], 0.0, places=12)
        self.assertAlmostEqual(flat[i_next], -depth, places=12)
        self.assertAlmostEqual(flat[i_quiet], 0.0, places=12)

        secondary = validate._periodic_injection(
            t, period, t0, depth, duration, secondary_depth=0.30 * depth, secondary_phase=0.5)
        self.assertAlmostEqual(secondary[i_primary], -depth, places=12)
        self.assertAlmostEqual(secondary[i_secondary], -0.30 * depth, places=12)

        odd_even = validate._periodic_injection(t, period, t0, depth, duration, odd_even_scale=0.55)
        self.assertAlmostEqual(odd_even[i_primary], -depth, places=12)
        self.assertAlmostEqual(odd_even[i_next], -0.55 * depth, places=12)

        v_shape = validate._trapezoid_dip(np.array([0.0, 0.02, 0.049, 0.06]), 0.1, 0.02)
        flat_shape = validate._trapezoid_dip(np.array([0.0, 0.02, 0.049, 0.06]), 0.1, 0.75)
        self.assertAlmostEqual(v_shape[0], 1.0)
        self.assertAlmostEqual(flat_shape[1], 1.0)
        self.assertLess(v_shape[1], 0.7)
        self.assertGreater(v_shape[1], 0.5)
        self.assertAlmostEqual(v_shape[3], 0.0)

    def test_duration_law_and_transit_coverage(self):
        self.assertAlmostEqual(validate._multi_year_duration_days(3.7, 1.0), 0.10, places=9)
        self.assertGreater(validate._multi_year_duration_days(29.7, 1.8), 0.10)
        self.assertLessEqual(validate._multi_year_duration_days(1000.0, 10.0), validate.MULTI_YEAR_DURATION_MAX_DAYS)
        self.assertGreaterEqual(validate._multi_year_duration_days(0.1, 0.1), validate.MULTI_YEAR_DURATION_MIN_DAYS)

        cadence = 2.0 / 1440.0
        dense = np.arange(0.0, 30.0, cadence)
        n_full, cover, n_total = validate._coverage_score(dense, 10.0, 15.0, 0.2, cadence)
        self.assertEqual((n_full, n_total), (3, 3))
        self.assertAlmostEqual(cover, 3.0, delta=0.05)
        edge_full, _, edge_total = validate._coverage_score(dense, 10.0, 0.05, 0.2, cadence)
        self.assertEqual(edge_full, 2)
        self.assertEqual(edge_total, 4)

        t = np.concatenate([
            np.arange(0.0, 25.0, cadence), np.arange(700.0, 725.0, cadence),
            np.arange(2100.0, 2125.0, cadence),
        ])
        t0, full, total = validate._choose_transit_epoch(t, 14.2, 0.2)
        events = transit.measure_events(t, np.ones_like(t), 14.2, t0, 0.2)
        self.assertGreaterEqual(full, 2)
        self.assertGreaterEqual(total, full)
        self.assertGreaterEqual(len(events), full)
        self.assertLessEqual(len(events), total)
        self.assertGreater(float(t0), 0.0)
        self.assertLess(float(t0), 14.2)

    def test_pixel_psf_models_and_difference_image_moments(self):
        yy, xx = np.indices((13, 11))
        oot = 0.05 + 5.0 * np.exp(-(((yy - 5.3) ** 2 + (xx - 4.7) ** 2) / (2.0 * 1.1 ** 2)))
        aperture = np.zeros((13, 11), dtype=bool)
        aperture[4:7, 3:6] = True
        target, neighbour, target_yx, f0 = validate._pixel_psf_models(oot, aperture, offset_px=3.0)
        self.assertAlmostEqual(float(target[aperture].sum()), 1.0, places=9)
        self.assertAlmostEqual(float(neighbour[aperture].sum()), 1.0, places=9)
        self.assertAlmostEqual(target_yx[0], 5.3, delta=0.05)
        self.assertAlmostEqual(target_yx[1], 4.7, delta=0.05)
        self.assertGreater(f0, 0.0)
        self.assertGreater(float((neighbour * xx).sum() / neighbour.sum()), float((target * xx).sum() / target.sum()))
        self.assertGreater(float((neighbour * yy).sum() / neighbour.sum()), float((target * yy).sum() / target.sum()))

        stacked = np.zeros((7, 7), dtype=float)
        stacked[2, 4] = 1.0
        var = np.full((7, 7), 1.0e-4)
        aperture = np.zeros((7, 7), dtype=bool)
        aperture[2, 4] = True
        region = np.ones((7, 7), dtype=bool)
        region[[0, -1], :] = False
        region[:, [0, -1]] = False
        off = validate._difference_image_moments(stacked, var, aperture, region, (2.0, 2.0))
        self.assertEqual(off["verdict"], "off_target")
        self.assertAlmostEqual(off["offset_px"], 2.0, places=9)
        self.assertGreater(off["depth_snr"], 3.0)
        self.assertGreater(off["offset_snr"], 3.0)
        on = validate._difference_image_moments(stacked, var, aperture, region, (2.0, 4.0))
        self.assertEqual(on["verdict"], "on_target")
        self.assertAlmostEqual(on["offset_px"], 0.0, places=9)
        weak = validate._difference_image_moments(stacked * 1e-4, var, aperture, region, (2.0, 2.0))
        self.assertEqual(weak["verdict"], "inconclusive")

    def test_pixel_difference_image_off_target_and_on_target(self):
        tpf = _pixel_tpf(tic=901001)
        oot = np.median(tpf["flux"], axis=0)
        target, neighbour, target_yx, f0 = validate._pixel_psf_models(oot, tpf["aperture"])
        period, t0, duration, depth = 3.0, 1.4, 0.10, 0.012
        signal = validate._periodic_injection(tpf["time"], period, t0, depth, duration, flat_frac=0.75)
        off_flux = tpf["flux"] + signal[:, None, None] * (f0 * neighbour)[None, :, :]
        off = validate._measure_pixel_difference_image(
            {**tpf, "flux": off_flux}, period, t0, duration, target_yx=target_yx, sector=108)
        self.assertEqual(off["status"], "ok")
        self.assertEqual(off["verdict"], "off_target")
        self.assertGreaterEqual(off["depth_snr"], 3.0)
        self.assertGreaterEqual(off["offset_px"], 1.0)
        self.assertGreaterEqual(off["offset_snr"], 3.0)
        self.assertAlmostEqual(off["depth_ppm"], 12000.0, delta=2000.0)
        on_flux = tpf["flux"] + signal[:, None, None] * (f0 * target)[None, :, :]
        on = validate._measure_pixel_difference_image(
            {**tpf, "flux": on_flux}, period, t0, duration, target_yx=target_yx, sector=108)
        self.assertEqual(on["verdict"], "on_target")
        self.assertLess(on["offset_px"], 1.0)

    def test_pixel_channel_summary_and_controls(self):
        cases = [
            {"injected_depth_ppm": 3000.0, "period_bin": "3-5 d", "n_transits": 2,
             "pixel_recovered": True, "centroid_recovered": False, "verdict": "off_target"},
            {"injected_depth_ppm": 3000.0, "period_bin": "5-10 d", "n_transits": 5,
             "pixel_recovered": False, "centroid_recovered": False, "verdict": "inconclusive"},
            {"injected_depth_ppm": 6000.0, "period_bin": "10-20 d", "n_transits": 12,
             "pixel_recovered": True, "centroid_recovered": True, "verdict": "off_target"},
        ]
        summary = validate._summarize_pixel_check(cases)
        overall = summary["overall"]
        self.assertEqual((overall["n"], overall["pixel_recovered"], overall["centroid_recovered"]), (3, 2, 1))
        self.assertAlmostEqual(overall["pixel_rate"], 2.0 / 3.0)
        self.assertAlmostEqual(overall["centroid_rate"], 1.0 / 3.0)
        self.assertEqual(overall["both_recovered"], 1)
        self.assertEqual(overall["pixel_only_recovered"], 1)
        self.assertEqual(overall["label_counts"], {"inconclusive": 1, "off_target": 2})
        for key in ("by_depth", "by_period", "by_transits"):
            self.assertEqual(sum(r["n"] for r in summary[key]), 3, key)
            for row in summary[key]:
                if row["n"]:
                    self.assertAlmostEqual(row["pixel_rate"], row["pixel_recovered"] / row["n"])
                    self.assertAlmostEqual(row["centroid_rate"], row["centroid_recovered"] / row["n"])
                else:
                    self.assertIsNone(row["pixel_rate"])
                    self.assertIsNone(row["centroid_rate"])
        depth_rows = {r["depth_ppm"]: r for r in summary["by_depth"]}
        self.assertEqual((depth_rows[3000.0]["n"], depth_rows[3000.0]["pixel_recovered"]), (2, 1))
        self.assertEqual((depth_rows[6000.0]["n"], depth_rows[6000.0]["centroid_recovered"]), (1, 1))

        controls = [
            {"injected_depth_ppm": 300.0, "off_target_flag": False, "detected": True,
             "depth_snr": 5.0, "offset_px": 0.2, "verdict": "on_target"},
            {"injected_depth_ppm": 600.0, "off_target_flag": False, "detected": True,
             "depth_snr": 12.0, "offset_px": 0.1, "verdict": "on_target"},
        ]
        ctrl = validate._summarize_pixel_controls(controls, (300.0, 600.0, 1200.0))
        self.assertEqual(ctrl["overall"]["n"], 2)
        self.assertEqual(ctrl["overall"]["off_target_flags"], 0)
        self.assertAlmostEqual(ctrl["overall"]["off_target_rate"], 0.0)
        self.assertEqual(ctrl["overall"]["detected"], 2)
        self.assertEqual(ctrl["overall"]["depth_snr_min"], 5.0)
        self.assertEqual(ctrl["overall"]["offset_px_max"], 0.2)
        self.assertEqual([r["n"] for r in ctrl["by_depth"]], [1, 1, 0])

    def test_run_blend_pixel_check_with_mock_tpf_and_unavailable(self):
        tpf = _pixel_tpf(tic=901001)
        blend_cases = [{
            "star_id": "OSO-901", "tic": 901001, "period_bin": "3-5 d",
            "injected_period_days": 3.0, "injected_t0": 1.4, "injected_duration_hours": 2.4,
            "injected_depth_ppm": 12000.0, "label": "blend_candidate", "recovered": True, "rejected": True,
        }]
        planet_cases = [{
            "star_id": "OSO-901", "tic": 901001, "period_bin": "3-5 d",
            "injected_period_days": 3.0, "injected_t0": 1.4, "injected_duration_hours": 2.4,
            "injected_depth_ppm": 1200.0, "label": "planet_candidate", "recovered": True, "rejected": False,
        }]
        stars = [{"id": "OSO-901", "tic": 901001}]
        with mock.patch.object(validate, "_load_blend_pixel_tpf",
                               return_value=(tpf, pathlib.Path("synthetic-s0108-s_tp.fits"))):
            out = validate._run_blend_pixel_check(stars, blend_cases, planet_cases)
        self.assertEqual(out["status"], "ok")
        self.assertEqual(out["sector"], validate.MULTI_YEAR_BLEND_PIXEL_SECTOR)
        self.assertEqual(out["n_cases"], 1)
        self.assertEqual(out["stars"][0]["tpf"], "synthetic-s0108-s_tp.fits")
        case = out["cases"][0]
        self.assertTrue(case["pixel_recovered"])
        self.assertEqual(case["verdict"], "off_target")
        self.assertTrue(case["centroid_recovered"])
        self.assertEqual(case["centroid_label"], "blend_candidate")
        self.assertAlmostEqual(case["neighbor_offset_px"], 3.0)
        self.assertEqual(case["neighbor_direction"], [0.8, 0.6])
        summary = out["summary"]["overall"]
        self.assertEqual((summary["n"], summary["pixel_recovered"], summary["centroid_recovered"]), (1, 1, 1))
        self.assertEqual(summary["both_recovered"], 1)
        self.assertEqual(out["controls"]["overall"]["n"], 1)
        self.assertEqual(out["controls"]["overall"]["off_target_flags"], 0)
        self.assertTrue(out["controls"]["overall"]["detected"] >= 1)
        real = out["real_neighbor_check"]
        self.assertEqual(real["status"], "ok")
        self.assertEqual(real["flux_ratio"], validate.MULTI_YEAR_REAL_NEIGHBOR_FLUX_RATIO)
        self.assertEqual(real["n_cases"], 1)
        self.assertEqual(real["cases"][0]["neighbor_flux_ratio"], 2.0)
        self.assertAlmostEqual(real["cases"][0]["neighbor_in_transit_dimming_fraction"],
                               12000e-6 * 3.0 / 2.0, places=9)
        self.assertAlmostEqual(real["cases"][0]["neighbor_aperture_depth_fraction"],
                               12000e-6, places=12)
        self.assertTrue(real["cases"][0]["pixel_recovered"])
        self.assertEqual(real["controls"]["overall"]["n"], 1)
        self.assertEqual(real["controls"]["overall"]["off_target_flags"], 0)
        self.assertIn(real["controls"]["overall"]["detected"], (0, 1))
        self.assertIn("own out-of-transit flux", real["method"])
        self.assertIn("shifted target PSF, not a measured neighbour PSF", real["method"])
        self.assertIn("Pixel-level difference-image channel", out["method"])
        self.assertIn("unshifted target PSF", out["method"])
        json.dumps(out, default=str)
        with mock.patch.object(validate, "_load_blend_pixel_tpf", side_effect=RuntimeError("no TPF")):
            missing = validate._run_blend_pixel_check(stars, blend_cases, planet_cases)
        self.assertEqual(missing["status"], "unavailable")
        self.assertEqual(missing["n_cases"], 0)
        self.assertEqual(missing["cases"], [])
        self.assertEqual(missing["summary"]["overall"]["n"], 0)
        self.assertIsNone(missing["summary"]["overall"]["pixel_rate"])
        self.assertEqual(missing["controls"]["overall"]["n"], 0)
        self.assertEqual(missing["real_neighbor_check"]["status"], "unavailable")
        self.assertEqual(missing["real_neighbor_check"]["n_cases"], 0)
        self.assertEqual(len(missing["errors"]), 1)
        self.assertIn("OSO-901", missing["errors"][0])
        partial_cases = blend_cases + [{**blend_cases[0], "star_id": "OSO-999", "tic": 999999}]
        with mock.patch.object(validate, "_load_blend_pixel_tpf",
                               return_value=(tpf, pathlib.Path("synthetic-s0108-s_tp.fits"))):
            partial = validate._run_blend_pixel_check(stars, partial_cases, planet_cases)
        self.assertEqual(partial["status"], "partial")
        self.assertEqual(partial["n_cases"], 1)
        self.assertEqual(len(partial["cases"]), 1)

    def test_blind_discovery_selects_top_power_peak_and_refines_it_once(self):
        peaks = [
            types.SimpleNamespace(period=14.2, duration=0.2, t0=1.0, depth=0.001, depth_snr=80.0, power=10.0),
            types.SimpleNamespace(period=7.1, duration=0.15, t0=2.0, depth=0.0006, depth_snr=20.0, power=40.0),
        ]
        refine_calls = []

        def fake_refine(t, f, sigma, period, duration):
            refine_calls.append((period, duration))
            return {"period": period * 1.001, "t0": 2.0, "duration": duration,
                    "depth": 0.0006, "depth_snr": 20.0, "power": 40.0, "n_periods_tested": 9}

        star = {"id": "OSO-901", "tic": 901001, "baseline_years": 6.0, "sectors": [108, 109, 1, 2]}
        procs = [{"meta": {"sector": 108}}, {"meta": {"sector": 109}}]
        ephem = {"period_bin": "5-10 d", "period_days": 7.1, "t0": 2.0, "duration_days": 0.15}
        fake_inject = {
            "time": np.arange(20.0), "flux": np.ones(20),
            "sector": np.array([108] * 10 + [109] * 10),
        }
        fake_bls = lambda *a, **k: {"peaks": peaks, "n_periods": 123}
        with mock.patch.object(validate, "_inject_multi_year", return_value=fake_inject), \
             mock.patch.object(validate.transit, "find_bls_peaks", fake_bls), \
             mock.patch.object(validate.extension, "refine_ephemeris", side_effect=fake_refine):
            case = validate._run_multi_year_blind_case(star, procs, ephem, 600.0, config.DEFAULT_CONFIG)
        self.assertEqual(refine_calls, [(7.1, 0.15)])
        self.assertEqual(case["n_refined_candidates"], 1)
        self.assertAlmostEqual(case["blind_initial_period_days"], 7.1)
        self.assertAlmostEqual(case["blind_refined_period_days"], 7.1071)
        self.assertAlmostEqual(case["period_rel_error"], 0.001, places=6)
        self.assertTrue(case["period_within_2pct"])
        self.assertTrue(case["blind_period_recovered"])
        self.assertEqual(case["search_sectors"], [108, 109])
        self.assertEqual(case["blind_depth_ppm"], 600.0)
        # No peaks means no selected period and no recovery.
        with mock.patch.object(validate, "_inject_multi_year", return_value=fake_inject), \
             mock.patch.object(validate.transit, "find_bls_peaks", lambda *a, **k: {"peaks": [], "n_periods": 0}):
            empty = validate._run_multi_year_blind_case(star, procs, ephem, 600.0, config.DEFAULT_CONFIG)
        self.assertIsNone(empty["blind_refined_period_days"])
        self.assertFalse(empty["period_within_2pct"])
        self.assertFalse(empty["blind_period_recovered"])

    def test_blind_summary_accepts_known_ephemeris_case_fields(self):
        rows = [
            {"period_bin": "3-5 d", "blind_period_recovered": True, "period_within_2pct": True,
             "period_rel_error": 0.001, "known_ephemeris_recovered": True},
            {"period_bin": "3-5 d", "blind_period_recovered": True, "period_within_2pct": True,
             "period_rel_error": 0.004, "known_recovered": False},
            {"period_bin": "5-10 d", "blind_period_recovered": False, "period_within_2pct": False,
             "period_rel_error": 0.1, "known_recovered": True},
        ]
        summary = validate._summarize_blind_discovery(rows)
        overall = summary["overall"]
        self.assertEqual(overall["n"], 3)
        self.assertEqual(overall["blind_period_recovered"], 2)
        self.assertEqual(overall["period_within_2pct"], 2)
        self.assertEqual(overall["known_ephemeris_recovered"], 2)
        self.assertEqual(overall["both_recovered"], 1)
        self.assertEqual(overall["blind_only_recovered"], 1)
        self.assertEqual(overall["known_only_recovered"], 1)
        self.assertAlmostEqual(overall["max_period_rel_error"], 0.1)
        self.assertEqual([r["period_bin"] for r in summary["by_period"]],
                         list(validate.MULTI_YEAR_BLIND_PERIOD_BINS))
        self.assertEqual([r["n"] for r in summary["by_period"]], [2, 1, 0])
        self.assertIsNone(summary["by_period"][2]["blind_period_rate"])

    def test_pixel_noisy_injection_is_seeded_and_scales_with_signal(self):
        psf = np.zeros((3, 3))
        psf[1, 1] = 0.7
        psf[1, 2] = 0.3
        base = np.ones((4, 3, 3))
        signal = np.full(4, -0.001)
        a = validate._pixel_noisy_injection(base, signal, 200000.0, psf, 120.0, np.random.default_rng(7))
        b = validate._pixel_noisy_injection(base, signal, 200000.0, psf, 120.0, np.random.default_rng(7))
        np.testing.assert_allclose(a, b)
        self.assertEqual(a.shape, base.shape)
        # Pixels outside the PSF get the deterministic component only, no noise.
        np.testing.assert_allclose(a[:, 0, :], base[:, 0, :])
        np.testing.assert_allclose(a[:, 2, :], base[:, 2, :])
        # An in-PSF pixel gets the component plus shot noise of the expected scale.
        np.testing.assert_allclose(a[:, 1, 2] - base[:, 1, 2], -60.0, rtol=0.0, atol=3.0 * np.sqrt(60.0 / 120.0))
        # Zero signal adds nothing.
        zero = validate._pixel_noisy_injection(base, np.zeros(4), 200000.0, psf, 120.0, np.random.default_rng(1))
        np.testing.assert_allclose(zero, base)
        # Empirical noise at the main pixel follows sigma = sqrt(|component| / timedel_s).
        draws = np.array([
            validate._pixel_noisy_injection(base[:1], signal[:1], 200000.0, psf, 120.0,
                                            np.random.default_rng(i))[0, 1, 1] - (1.0 - 0.001 * 200000.0 * 0.7)
            for i in range(400)
        ])
        self.assertAlmostEqual(float(np.mean(draws)), 0.0, delta=0.15)
        expected_sigma = float(np.sqrt(abs(-0.001 * 200000.0 * 0.7) / 120.0))
        self.assertAlmostEqual(float(np.std(draws)), expected_sigma, delta=0.15)

    def test_pixel_neighbor_source_injection_has_steady_flux_and_shot_noise(self):
        psf = np.zeros((3, 3))
        psf[1, 1] = 0.7
        psf[1, 2] = 0.3
        base = np.ones((4, 3, 3))
        signal_frac = np.array([0.0, 0.0, -0.001, 0.0])
        a = validate._pixel_neighbor_source_injection(
            base, signal_frac, 200000.0, psf, 2.0, 120.0, np.random.default_rng(11))
        b = validate._pixel_neighbor_source_injection(
            base, signal_frac, 200000.0, psf, 2.0, 120.0, np.random.default_rng(11))
        np.testing.assert_allclose(a, b)
        self.assertEqual(a.shape, base.shape)
        # Out-of-transit source flux is always present: ratio 2 x 0.7 x 200000 e-/s.
        self.assertGreater(a[0, 1, 1] - base[0, 1, 1], 250000.0)
        self.assertGreater(a[0, 1, 2] - base[0, 1, 2], 100000.0)
        self.assertGreater(a[3, 1, 1] - base[3, 1, 1], 250000.0)
        # In-transit fractional dimming reduces the source component.
        self.assertLess(a[2, 1, 1], a[0, 1, 1] - 100.0)
        # Pixels outside the PSF get no source flux or noise.
        np.testing.assert_allclose(a[:, 0, :], base[:, 0, :])
        np.testing.assert_allclose(a[:, 2, :], base[:, 2, :])
        # Empirical noise follows sigma = sqrt(|component| / timedel_s).
        draws = np.array([
            validate._pixel_neighbor_source_injection(
                base[:1], signal_frac[:1], 200000.0, psf, 2.0, 120.0,
                np.random.default_rng(i))[0, 1, 1]
            for i in range(600)
        ])
        expected_mean = 1.0 + 2.0 * 200000.0 * 0.7
        expected_sigma = float(np.sqrt(expected_mean / 120.0))
        self.assertAlmostEqual(float(np.mean(draws)), expected_mean, delta=30.0)
        self.assertAlmostEqual(float(np.std(draws)), expected_sigma, delta=30.0)
        # On-target control model uses flux ratio 1 and unshifted target PSF.
        c1 = validate._pixel_neighbor_source_injection(
            base, np.zeros(4), 200000.0, psf, 1.0, 120.0, np.random.default_rng(3))
        self.assertGreater(c1[0, 1, 1] - base[0, 1, 1], 130000.0)
        # Compensated dimming keeps the total aperture fractional dip at the label depth.
        for ratio in (2.0, 1.0):
            depth = 0.006
            frac = validate._real_neighbor_dimming_fraction(depth, ratio)
            self.assertAlmostEqual(frac, depth * (1.0 + ratio) / ratio, places=15)
            target = np.zeros((2, 3, 3))
            target[0] = 200000.0 * psf
            target[1] = 200000.0 * psf
            f_inj = validate._pixel_neighbor_source_injection(
                target, np.array([-frac, 0.0]), 200000.0, psf, ratio, 1e30,
                np.random.default_rng(5))
            out_of_transit = float(f_inj[1].sum())
            in_transit = float(f_inj[0].sum())
            self.assertAlmostEqual((out_of_transit - in_transit) / out_of_transit, depth, places=9)
        with self.assertRaises(ValueError):
            validate._real_neighbor_dimming_fraction(0.006, 0.0)

    def test_bin_flux_curve_global_blind_case_and_summary(self):
        t = np.arange(0.0, 2.0, 1.0 / 1440.0)
        y = np.ones_like(t)
        tb, yb = validate._bin_flux_curve(t, y, 30.0)
        self.assertEqual(len(tb), 96)
        np.testing.assert_allclose(tb[:3], np.array([14.5, 44.5, 74.5]) / 1440.0)
        np.testing.assert_allclose(yb, 1.0)
        peaks = [
            types.SimpleNamespace(period=28.3, duration=0.15, t0=1.0, depth=0.0006, depth_snr=20.0, power=22.0),
            types.SimpleNamespace(period=14.2, duration=0.15, t0=1.0, depth=0.0006, depth_snr=10.0, power=11.0),
        ]
        refine_calls = []

        def fake_refine(tt, ff, sigma, period, duration):
            refine_calls.append((period, duration))
            return {"period": period * 1.0001, "t0": 1.0, "duration": duration,
                    "depth": 0.0006, "depth_snr": 22.0, "power": 22.0}

        fake_inject = {
            "time": np.arange(0.0, 4.0, 1.0 / 720.0), "resid": np.zeros(2880),
            "sector": np.array([108] * 1440 + [109] * 1440),
        }
        fake_bls = lambda *a, **k: {"peaks": peaks, "n_periods": 544910, "baseline_days": 4.0,
                                      "runtime_s": 16.0}
        star = {"id": "OSO-901", "tic": 901001, "baseline_years": 6.0, "sectors": [108, 109]}
        ephem = {"period_bin": "20-40 d", "period_days": 28.3, "t0": 1.0, "duration_days": 0.15}
        with mock.patch.object(validate, "_inject_multi_year", return_value=fake_inject), \
             mock.patch.object(validate.transit, "find_bls_peaks", fake_bls), \
             mock.patch.object(validate.extension, "refine_ephemeris", side_effect=fake_refine):
            case = validate._run_global_blind_case(star, [{"meta": {"sector": 108}}], ephem, 600.0,
                                                   config.DEFAULT_CONFIG)
        self.assertEqual(refine_calls, [(28.3, 0.15)])
        self.assertEqual(case["search_n_periods"], 544910)
        self.assertEqual(case["search_n_points"], 192)
        self.assertEqual(case["search_n_points_full"], 2880)
        self.assertTrue(case["period_within_2pct"])
        self.assertTrue(case["blind_period_recovered"])
        self.assertEqual(case["selected_from"], "refined")
        self.assertAlmostEqual(case["blind_refined_period_days"], 28.3 * 1.0001, places=3)
        summary = validate._summarize_global_blind(
            [case],
            [{"star_id": "OSO-901", "period_bin": "20-40 d", "blind_period_recovered": True}],
        )
        self.assertEqual(summary["overall"]["n"], 1)
        self.assertEqual(summary["overall"]["recovered"], 1)
        self.assertEqual([r["period_bin"] for r in summary["by_period"]],
                         [pb["key"] for pb in validate.MULTI_YEAR_PERIOD_BINS])
        self.assertEqual(summary["by_period"][3]["recovered"], 1)
        comp = summary["comparison_3_20"]
        self.assertEqual((comp["n"], comp["previous_n"], comp["same_cases"]), (0, 1, False))
        method = validate._global_blind_method(config.DEFAULT_CONFIG, [case], 1)
        self.assertIn("0.5-40 d", method)
        self.assertIn("including 20-40 d", method)
        self.assertIn("544,910 trial periods per case", method)
        self.assertIn("about 100x coarser", method)
        self.assertIn("30-minute bins", method)
        self.assertIn("single 0.15-day duration", method)
        self.assertIn("104 million", method)

    def test_null_period_search_thresholds_and_grids(self):
        rows = validate._null_threshold_rows([6.4, 6.5, 7.0, 9.9, 10.0])
        self.assertEqual([r["threshold"] for r in rows], list(validate.MULTI_YEAR_NULL_THRESHOLDS))
        self.assertEqual([r["n_above"] for r in rows], [4, 3, 2, 2, 1])
        self.assertAlmostEqual(rows[0]["rate"], 4.0 / 5.0)
        self.assertEqual(validate._null_threshold_rows([])[0]["rate"], None)

        peak = types.SimpleNamespace(period=7.1, t0=1.0, duration=0.15, depth=1e-3,
                                     depth_snr=7.8, power=7.8)
        bls_calls = []

        def fake_bls(*a, **k):
            bls_calls.append(k)
            return {"peaks": [peak], "n_periods": 1000, "runtime_s": 0.1}

        proc = {"time": np.arange(100.0), "flat": np.ones(100), "baseline_days": 20.0,
                "flat_scatter": 1e-4}
        record = {"id": "OSO-901", "tic": 901001, "label": "weak_signal", "sectors_used": [1, 2]}
        with mock.patch.object(validate.tess, "_load_proc_cache", return_value=proc), \
             mock.patch.object(validate.transit, "find_bls_peaks", fake_bls):
            survey = validate._run_null_survey_grid(config.DEFAULT_CONFIG, [record])
        self.assertEqual(bls_calls[-1].get("refine_top"), 1)
        self.assertEqual(survey["status"], "ok")
        self.assertEqual((survey["n_curves"], survey["n_stars"], survey["n_sectors"]), (2, 1, 2))
        self.assertEqual(survey["grid"]["total_trial_periods"], 2000)
        self.assertEqual(survey["thresholds"][2]["n_above"], 2)
        self.assertAlmostEqual(survey["thresholds"][2]["rate"], 1.0)
        self.assertIn("top peak locally refined", survey["method"])
        self.assertIn("not the full 356-star survey", survey["method"])
        self.assertIn("roughly 25 minutes", survey["method"])
        self.assertIn("~10-minute stage cap", survey["method"])
        self.assertIn("real weak astrophysical signals", survey["method"])

        star = {"id": "OSO-901", "tic": 901001, "label": "weak_signal", "sectors": [1, 2]}
        procs = [{"meta": {"sector": 1}}, {"meta": {"sector": 2}}]
        st_time = np.arange(0.0, 2.0, 1.0 / 720.0)
        fake_stitched = {"time": st_time, "resid": np.zeros(len(st_time)),
                         "baseline_days": 2190.0}
        with mock.patch.object(validate.tess, "stitch_sectors", return_value=fake_stitched), \
             mock.patch.object(validate.transit, "find_bls_peaks", fake_bls):
            glob = validate._run_null_global_grid(config.DEFAULT_CONFIG, [star], {"OSO-901": (star, procs)})
        self.assertEqual(bls_calls[-1].get("refine_top"), 0)
        self.assertEqual(glob["status"], "ok")
        self.assertEqual(glob["n_curves"], 1)
        self.assertEqual(glob["grid"]["total_trial_periods"], 1000)
        self.assertEqual(glob["thresholds"][2]["n_above"], 1)
        self.assertIn("only the 1 quiet multi-year curves from the multi-year star selection", glob["method"])
        with mock.patch.object(validate.tess, "_load_proc_cache", return_value=proc), \
             mock.patch.object(validate.tess, "stitch_sectors", return_value=fake_stitched), \
             mock.patch.object(validate.transit, "find_bls_peaks", fake_bls):
            combined = validate._run_null_period_search(
                config.DEFAULT_CONFIG, [record], [star], {"OSO-901": (star, procs)})
        self.assertEqual(combined["thresholds"], list(validate.MULTI_YEAR_NULL_THRESHOLDS))
        self.assertEqual(combined["survey_grid"]["n_curves"], 2)
        self.assertEqual(combined["global_multi_year_grid"]["n_curves"], 1)
        self.assertIn("cannot separate real weak astrophysical", combined["method"])
        self.assertIn("top-peak local refinement", combined["method"])
        self.assertIn("roughly 25 minutes", combined["method"])
        empty = validate._empty_null_period_search(config.DEFAULT_CONFIG)
        self.assertEqual(empty["survey_grid"]["status"], "unavailable")
        self.assertEqual(empty["global_multi_year_grid"]["status"], "unavailable")

    def test_pixel_offset_and_null_calibration_helpers(self):
        cases = [
            {"offset_px": 3.0, "offset_err_px": 0.1, "offset_snr": 30.0},
            {"offset_px": 2.8, "offset_err_px": 0.05, "offset_snr": 56.0},
            {"offset_px": None, "offset_err_px": None, "offset_snr": None},
        ]
        stats = validate._pixel_offset_calibration(cases, 3.0)
        self.assertEqual(stats["n"], 3)
        self.assertEqual(stats["nominal_offset_px"], 3.0)
        self.assertAlmostEqual(stats["offset_px_median"], 2.9)
        self.assertAlmostEqual(stats["offset_bias_px"], -0.1)
        self.assertAlmostEqual(stats["offset_err_px_median"], 0.075)
        self.assertAlmostEqual(stats["offset_snr_median"], 43.0)
        self.assertEqual(stats["pull_within_2sigma"], 1)
        self.assertAlmostEqual(stats["pull_within_2sigma_rate"], 0.5)
        self.assertAlmostEqual(stats["pull_median"], -2.0)
        empty = validate._pixel_offset_calibration([], 0.0)
        self.assertEqual(empty["n"], 0)
        self.assertIsNone(empty["offset_px_median"])
        null_cases = [
            {"depth_snr": -1.0, "offset_px": 0.5, "offset_snr": 1.0, "verdict": "inconclusive", "detected": False},
            {"depth_snr": 3.2, "offset_px": 1.4, "offset_snr": 3.5, "verdict": "off_target", "detected": True},
            {"depth_snr": 1.2, "offset_px": 0.2, "offset_snr": 0.5, "verdict": "on_target", "detected": False},
            {"depth_snr": 0.0, "offset_px": None, "offset_snr": None, "verdict": "inconclusive", "detected": False},
        ]
        null = validate._summarize_pixel_null(null_cases)
        self.assertEqual(null["n"], 4)
        self.assertEqual(null["off_target_flags"], 1)
        self.assertAlmostEqual(null["off_target_rate"], 0.25)
        self.assertEqual(null["detected"], 1)
        self.assertEqual(null["abs_depth_snr_ge_3"], 1)
        self.assertEqual(null["depth_snr_min"], -1.0)
        self.assertEqual(null["depth_snr_max"], 3.2)
        self.assertEqual(null["verdict_counts"], {"inconclusive": 2, "off_target": 1, "on_target": 1})

    def test_binary_diagnostic_replay_rules_and_controls(self):
        binary_cases = [
            {"binary_subtype": "odd_even", "label": "planet_candidate", "odd_even_sigma": 4.0,
             "odd_even_fraction": 0.2, "ingress_frac": 0.1, "injected_depth_ppm": 3000.0},
            {"binary_subtype": "odd_even", "label": "eclipsing_binary_candidate", "odd_even_sigma": 4.0,
             "odd_even_fraction": 0.2, "ingress_frac": 0.1, "injected_depth_ppm": 6000.0},
            {"binary_subtype": "odd_even", "label": "eclipsing_binary_candidate", "odd_even_sigma": 2.0,
             "odd_even_fraction": 0.2, "ingress_frac": 0.1, "injected_depth_ppm": 12000.0},
            {"binary_subtype": "v_shape", "label": "planet_candidate", "odd_even_sigma": 1.0,
             "odd_even_fraction": 0.05, "ingress_frac": 0.4, "injected_depth_ppm": 3000.0},
            {"binary_subtype": "v_shape", "label": "eclipsing_binary_candidate", "odd_even_sigma": 1.0,
             "odd_even_fraction": 0.05, "ingress_frac": 0.2, "injected_depth_ppm": 12000.0},
            {"binary_subtype": "secondary_eclipse", "label": "eclipsing_binary_candidate", "odd_even_sigma": 1.0,
             "odd_even_fraction": 0.05, "ingress_frac": 0.1, "injected_depth_ppm": 3000.0},
        ]
        planet_cases = [
            {"label": "planet_candidate", "odd_even_sigma": 1.0, "odd_even_fraction": 0.05,
             "ingress_frac": 0.1, "injected_depth_ppm": 6000.0},
            {"label": "planet_candidate", "odd_even_sigma": 1.0, "odd_even_fraction": 0.05,
             "ingress_frac": 0.1, "injected_depth_ppm": 12000.0},
        ]
        before = json.dumps([binary_cases, planet_cases], sort_keys=True)
        diag = validate._binary_diagnostic_pass(binary_cases, planet_cases, config.DEFAULT_CONFIG)
        self.assertEqual(json.dumps([binary_cases, planet_cases], sort_keys=True), before)
        self.assertTrue(diag["rules_unchanged"])
        self.assertIn("post-hoc", diag["method"])
        oe = diag["odd_even"]
        self.assertEqual((oe["n"], oe["current_recovered"], oe["diagnostic_flagged"]), (3, 2, 2))
        self.assertEqual((oe["current_missed"], oe["caught_of_current_misses"], oe["extra_over_current"]), (1, 1, 1))
        self.assertEqual(oe["controls"]["other_binary_n"], 3)
        self.assertEqual(oe["controls"]["other_binary_flags"], 0)
        self.assertEqual(oe["controls"]["planet_n"], 2)
        self.assertEqual(oe["controls"]["planet_flags"], 0)
        self.assertEqual(oe["controls"]["total_n"], 5)
        self.assertEqual(oe["controls"]["total_flags"], 0)
        v = diag["v_shape"]
        self.assertEqual((v["n"], v["current_recovered"], v["diagnostic_flagged"]), (2, 1, 1))
        self.assertEqual((v["current_missed"], v["caught_of_current_misses"], v["extra_over_current"]), (1, 1, 1))
        self.assertEqual(v["controls"]["other_binary_n"], 4)
        self.assertEqual(v["controls"]["other_binary_flags"], 0)
        self.assertEqual(v["controls"]["total_n"], 6)
        self.assertEqual(v["controls"]["total_flags"], 0)

    def test_method_text_uses_constants_and_ephemerides(self):
        ephems = [{"period_bin": "10-20 d", "period_days": 12.0, "n_transits_covered": 7},
                  {"period_bin": "10-20 d", "period_days": 14.0, "n_transits_covered": 9}]
        bins = ({"key": "10-20 d", "lo": 10.0, "hi": 20.0, "center": 14.2},)
        with mock.patch.object(validate, "MULTI_YEAR_PERIOD_BINS", bins), \
             mock.patch.object(validate, "MULTI_YEAR_PLANET_DEPTHS_PPM", (111.0, 222.0)), \
             mock.patch.object(validate, "MULTI_YEAR_BINARY_DEPTHS_PPM", (3333.0,)), \
             mock.patch.object(validate, "MULTI_YEAR_BLEND_DEPTHS_PPM", (4444.0,)), \
             mock.patch.object(validate, "MULTI_YEAR_ODD_EVEN_SCALE", 0.6):
            base, planet, binary, blend = validate._multi_year_methods(config.DEFAULT_CONFIG, ephems)
            empty_base, empty_planet, _, _ = validate._multi_year_methods(config.DEFAULT_CONFIG, [])
        self.assertIn("known injected ephemeris", base)
        self.assertIn("Full period discovery is not rerun for the 256 known-ephemeris cases", base)
        self.assertIn("separate blind subset (600 ppm, 3-20 d bins) runs 54-day BLS plus multi-year local refinement", base)
        self.assertIn("16-case coarse global multi-year grid", base)
        self.assertIn("includes the 20-40 d bin", base)
        self.assertIn("A full-resolution factor-2 multi-year grid is not run", base)
        self.assertNotIn("extended-baseline period refinement is not tested", base)
        self.assertIn("111 and 222 ppm", planet)
        self.assertIn("periods 12.0-14.0 d", planet)
        self.assertIn("7-9 covered transits", planet)
        self.assertIn(">= 7.5", planet)
        self.assertIn("10-20 d", empty_planet)
        self.assertIn("period bins 10-20 d", empty_planet)
        self.assertNotIn("periods 12.0-14.0 d", empty_planet)
        self.assertIn("3333 ppm", binary)
        self.assertIn("100%/60%", binary)
        self.assertIn("4444 ppm", blend)
        self.assertIn("depth x 3 pixels", blend)
        self.assertIn("63 arcsec", blend)
        self.assertIn("pixel_check block", blend)
        self.assertEqual(base, empty_base)

    def test_rate_summary_slices_are_complete(self):
        cases = [
            {"injected_depth_ppm": 300.0, "period_bin": "3-5 d", "n_transits": 3, "label": "planet_candidate",
             "recovered": True, "detected": True, "rejected": False},
            {"injected_depth_ppm": 300.0, "period_bin": "3-5 d", "n_transits": 0, "label": "weak_signal",
             "recovered": False, "detected": False, "rejected": True},
            {"injected_depth_ppm": 600.0, "period_bin": "5-10 d", "n_transits": 8, "label": "weak_signal",
             "recovered": False, "detected": False, "rejected": True},
            {"injected_depth_ppm": 600.0, "period_bin": "10-20 d", "n_transits": 15, "label": "inconsistent_signal",
             "recovered": False, "detected": True, "rejected": True},
            {"injected_depth_ppm": 1200.0, "period_bin": "20-40 d", "n_transits": 25, "label": "planet_candidate",
             "recovered": True, "detected": True, "rejected": False},
        ]
        summary = validate._summarize_multi_year_cases(cases, (300.0, 600.0, 1200.0))
        overall = summary["overall"]
        self.assertEqual(overall["n"], 5)
        self.assertEqual(overall["recovered"], 2)
        self.assertAlmostEqual(overall["rate"], 0.4)
        self.assertEqual(overall["detected"], 3)
        self.assertAlmostEqual(overall["detection_rate"], 0.6)
        self.assertEqual(overall["rejected"], 3)
        self.assertAlmostEqual(overall["rejection_rate"], 0.6)
        self.assertEqual(overall["not_planet_candidate"], 3)
        self.assertAlmostEqual(overall["not_planet_candidate_rate"], 0.6)
        self.assertEqual(overall["label_counts"], {"inconsistent_signal": 1, "planet_candidate": 2, "weak_signal": 2})
        for key in ("by_depth", "by_period", "by_transits"):
            rows = summary[key]
            self.assertEqual(sum(r["n"] for r in rows), overall["n"])
            for row in rows:
                self.assertEqual(row["recovered"] + (row["n"] - row["recovered"]), row["n"])
                if row["n"]:
                    self.assertAlmostEqual(row["rate"], row["recovered"] / row["n"])
                    self.assertEqual(row["not_planet_candidate"], row["rejected"])
                    self.assertAlmostEqual(row["not_planet_candidate_rate"], row["rejection_rate"])
                else:
                    self.assertIsNone(row["rate"])
                self.assertEqual(sum(row["label_counts"].values()), row["n"])
        self.assertEqual([r["n"] for r in summary["by_depth"]], [2, 2, 1])
        self.assertEqual([r["n"] for r in summary["by_period"]], [2, 1, 1, 1])
        self.assertEqual([r["n"] for r in summary["by_transits"]], [2, 1, 1, 1])
        self.assertEqual([r["transits_bin"] for r in summary["by_transits"]], ["1-4", "5-9", "10-19", "20+"])
        self.assertEqual(validate._transit_bin_key(0), "1-4")
        self.assertNotIn("by_subtype", summary)
        empty = validate._rate_row([], depth_ppm=300.0)
        self.assertEqual(empty["n"], 0)
        self.assertIsNone(empty["rate"])
        self.assertIsNone(empty["not_planet_candidate_rate"])

    def test_select_stars_prefers_quiet_weak_signals(self):
        with tempfile.TemporaryDirectory() as td:
            cache = pathlib.Path(td) / "cache"
            raw = pathlib.Path(td) / "vetted_raw.json"
            records = []
            for oid, tic, label, sectors, scatter, status in (
                ("OSO-1", 101, "weak_signal", [1, 2, 3, 4], 180.0, "ok"),
                ("OSO-2", 102, "weak_signal", [5, 6, 7, 8], 320.0, "ok"),
                ("OSO-3", 103, "weak_signal", [1, 2, 3], 100.0, "ok"),
                ("OSO-4", 104, "weak_signal", [1, 2, 3, 4], 90.0, "not_covered"),
                ("OSO-5", 105, "variable_candidate", [1, 2, 3, 4], 150.0, "ok"),
                ("OSO-6", 106, "weak_signal", [1, 2, 3, 4], 110.0, "ok"),
            ):
                for sector in (sectors if status == "ok" else [1, 2, 3, 4]):
                    path = cache / "proc" / f"tic_{tic}_s{sector}.npz"
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(b"x")
                records.append({
                    "id": oid, "tic": tic, "label": label, "sectors_used": sectors,
                    "baseline_days": 2200.0, "stellar": {"radius_rsun": 1.1},
                    "per_sector_lightcurves": [{"flat_scatter_ppm": scatter}] * len(sectors),
                    "extension": {"status": status},
                })
            raw.write_text(json.dumps(records))
            with mock.patch.object(config, "CACHE_DIR", cache), mock.patch.object(validate, "VETTED_RAW_PATH", raw):
                picked = validate._select_multi_year_stars(records, n_stars=3)
                self.assertEqual([s["id"] for s in picked], ["OSO-6", "OSO-1", "OSO-2"])
                self.assertEqual(picked[0]["sectors"], [1, 2, 3, 4])
                self.assertAlmostEqual(picked[0]["baseline_years"], 2200.0 / 365.25, places=9)
                self.assertEqual([s["id"] for s in validate._select_multi_year_stars(records, n_stars=1)], ["OSO-6"])

    def test_multi_year_injection_smoke_with_synthetic_caches(self):
        with tempfile.TemporaryDirectory() as td:
            cache = pathlib.Path(td) / "cache"
            raw = pathlib.Path(td) / "vetted_raw.json"
            sectors = [1, 2, 3, 4]
            starts = [0.0, 700.0, 2150.0, 2170.0]
            with mock.patch.object(config, "CACHE_DIR", cache):
                for sector, start in zip(sectors, starts):
                    tess._save_proc_cache(901001, sector, _multi_year_proc(sector, start))
            records = [{
                "id": "OSO-901", "tic": 901001, "label": "weak_signal", "sectors_used": sectors,
                "baseline_days": 2190.0, "stellar": {"radius_rsun": 1.1, "teff": 5700.0, "logg": 4.4,
                                                           "mass_msun": 1.0, "tmag": 9.5},
                "per_sector_lightcurves": [{"flat_scatter_ppm": 200.0}] * 4,
                "extension": {"status": "ok"},
            }]
            raw.write_text(json.dumps(records))
            period_bins = ({"key": "10-20 d", "lo": 10.0, "hi": 20.0, "center": 14.2},)

            def fake_blind(star, procs, ephem, depth, cfg):
                return {
                    "star_id": star["id"], "tic": int(star["tic"]), "period_bin": ephem["period_bin"],
                    "injected_depth_ppm": float(depth), "injected_period_days": float(ephem["period_days"]),
                    "baseline_years": float(star.get("baseline_years") or 0.0),
                    "n_sectors": len(star.get("sectors") or []),
                    "search_sectors": [108, 109], "search_n_periods": 0, "bls_peaks": [],
                    "blind_initial_period_days": float(ephem["period_days"]),
                    "blind_refined_period_days": float(ephem["period_days"]),
                    "blind_snr": 20.0, "blind_refined": True, "n_refined_candidates": 1,
                    "period_rel_error": 0.0, "period_within_2pct": True,
                    "blind_period_recovered": True, "runtime_s": 0.0,
                }

            def fake_global(star, procs, ephem, depth, cfg):
                return {
                    "star_id": star["id"], "tic": int(star["tic"]), "period_bin": ephem["period_bin"],
                    "injected_depth_ppm": float(depth), "injected_period_days": float(ephem["period_days"]),
                    "search_n_periods": 1234, "search_n_points": 50, "search_n_points_full": 100,
                    "blind_initial_period_days": float(ephem["period_days"]),
                    "blind_refined_period_days": float(ephem["period_days"]),
                    "blind_snr": 20.0, "period_rel_error": 0.0, "period_within_2pct": True,
                    "blind_period_recovered": True, "selected_from": "refined", "runtime_s": 0.0,
                }

            def fake_null(cfg, records, stars, loaded_curves):
                grid = {"status": "ok", "n_curves": 0, "n_stars": 0, "thresholds": [],
                        "grid": {"total_trial_periods": 0}, "cases": [], "errors": [], "runtime_s": 0.0}
                return {"method": "stub null search", "thresholds": list(validate.MULTI_YEAR_NULL_THRESHOLDS),
                        "survey_grid": dict(grid), "global_multi_year_grid": dict(grid), "runtime_s": 0.0}

            with mock.patch.object(config, "CACHE_DIR", cache), \
                 mock.patch.object(validate, "VETTED_RAW_PATH", raw), \
                 mock.patch.object(validate, "_run_multi_year_blind_case", side_effect=fake_blind), \
                 mock.patch.object(validate, "_run_global_blind_case", side_effect=fake_global), \
                 mock.patch.object(validate, "_run_null_period_search", side_effect=fake_null), \
                 mock.patch.object(validate, "MULTI_YEAR_PERIOD_BINS", period_bins), \
                 mock.patch.object(validate, "MULTI_YEAR_PLANET_DEPTHS_PPM", (600.0,)), \
                 mock.patch.object(validate, "MULTI_YEAR_BINARY_DEPTHS_PPM", (12000.0,)), \
                 mock.patch.object(validate, "MULTI_YEAR_BLEND_DEPTHS_PPM", (12000.0,)), \
                 mock.patch.object(validate, "MULTI_YEAR_BINARY_SUBTYPES", ("secondary_eclipse", "v_shape")), \
                 mock.patch.object(
                     validate, "_load_blend_pixel_tpf",
                     side_effect=lambda star, sector: (
                         _pixel_tpf(tic=int(star["tic"])), pathlib.Path("synthetic-s0108-s_tp.fits")
                     ),
                 ):
                result = validate._multi_year_injection(config.DEFAULT_CONFIG, n_stars=1)

            self.assertEqual(len(result["stars"]), 1)
            self.assertEqual(result["stars"][0]["id"], "OSO-901")
            self.assertEqual(len(result["ephemerides"]), 1)
            ephem = result["ephemerides"][0]
            self.assertEqual(ephem["period_bin"], "10-20 d")
            self.assertAlmostEqual(ephem["period_days"], 14.2 * 0.95, places=9)
            self.assertGreaterEqual(ephem["n_transits_full"], 1)
            self.assertGreaterEqual(ephem["n_transits_covered"], 2)
            self.assertGreaterEqual(ephem["n_transits_covered"], ephem["n_transits_full"])

            planet = result["planet"]
            self.assertEqual(len(planet["cases"]), 1)
            pc = planet["cases"][0]
            self.assertEqual((pc["injection"], pc["injected_depth_ppm"], pc["period_bin"]), ("planet", 600.0, "10-20 d"))
            self.assertEqual(pc["label"], "planet_candidate")
            self.assertTrue(pc["recovered"])
            self.assertTrue(pc["detected"])
            self.assertFalse(pc["rejected"])
            self.assertGreaterEqual(pc["event_depth_snr"], 7.5)
            self.assertGreaterEqual(pc["n_detections"], 2)
            self.assertEqual(planet["summary"]["overall"]["n"], 1)
            self.assertEqual([len(planet["summary"]["by_transits"]), sum(r["n"] for r in planet["summary"]["by_transits"])], [4, 1])
            empty_rows = [r for r in planet["summary"]["by_transits"] if r["n"] == 0]
            self.assertTrue(empty_rows)
            for row in empty_rows:
                self.assertIsNone(row["rate"])
                self.assertEqual(row["label_counts"], {})

            binary = result["binary"]
            self.assertEqual(len(binary["cases"]), 2)
            self.assertEqual({c["binary_subtype"] for c in binary["cases"]}, {"secondary_eclipse", "v_shape"})
            self.assertEqual([r["subtype"] for r in binary["summary"]["by_subtype"]], ["secondary_eclipse", "v_shape"])
            self.assertEqual(sum(r["n"] for r in binary["summary"]["by_subtype"]), 2)
            sec = next(c for c in binary["cases"] if c["binary_subtype"] == "secondary_eclipse")
            self.assertEqual(sec["binary_secondary_ratio"], validate.MULTI_YEAR_SECONDARY_RATIO)
            self.assertIsNone(sec["injected_centroid_shift_px"])
            for case in binary["cases"]:
                self.assertEqual(case["label"], "eclipsing_binary_candidate")
                self.assertEqual(case["recovered"], case["label"] == "eclipsing_binary_candidate")
                self.assertTrue(case["recovered"])
                self.assertEqual(case["rejected"], case["label"] != "planet_candidate")
                self.assertEqual(case["n_sectors"], 4)

            blend = result["blend"]
            self.assertEqual(len(blend["cases"]), 1)
            bc = blend["cases"][0]
            self.assertEqual(bc["label"], "blend_candidate")
            self.assertTrue(bc["recovered"])
            self.assertTrue(bc["rejected"])
            self.assertAlmostEqual(bc["injected_centroid_shift_px"], 12000e-6 * 3.0, places=6)
            self.assertGreater(bc["centroid_offset_px"], 0.02)
            self.assertEqual(bc["neighbor_offset_px"], 3.0)
            self.assertEqual(blend["summary"]["overall"]["not_planet_candidate"], 1)
            self.assertAlmostEqual(blend["summary"]["overall"]["not_planet_candidate_rate"], 1.0)
            pixel_check = blend["pixel_check"]
            self.assertEqual(pixel_check["status"], "ok")
            self.assertEqual(pixel_check["n_cases"], 1)
            self.assertEqual(len(pixel_check["cases"]), 1)
            self.assertTrue(pixel_check["cases"][0]["pixel_recovered"])
            self.assertTrue(pixel_check["cases"][0]["centroid_recovered"])
            self.assertEqual(pixel_check["cases"][0]["verdict"], "off_target")
            self.assertEqual(pixel_check["stars"][0]["tpf"], "synthetic-s0108-s_tp.fits")
            self.assertEqual(pixel_check["summary"]["overall"]["pixel_recovered"], 1)
            self.assertEqual(pixel_check["summary"]["overall"]["centroid_recovered"], 1)
            self.assertEqual(pixel_check["summary"]["overall"]["both_recovered"], 1)
            self.assertEqual(pixel_check["controls"]["overall"]["n"], 1)
            self.assertEqual(pixel_check["controls"]["overall"]["off_target_flags"], 0)
            self.assertEqual(pixel_check["controls"]["overall"]["detected"], 1)
            noisy = pixel_check["noisy_check"]
            self.assertEqual(noisy["status"], "ok")
            self.assertEqual(noisy["seed"], validate.MULTI_YEAR_PIXEL_NOISE_SEED)
            self.assertEqual(noisy["n_cases"], 1)
            self.assertEqual(noisy["summary"]["overall"]["n"], 1)
            self.assertTrue(noisy["cases"][0]["pixel_recovered"])
            self.assertEqual(noisy["cases"][0]["timedel_s"], 120.0)
            self.assertEqual(noisy["controls"]["overall"]["n"], 1)
            self.assertEqual(noisy["controls"]["overall"]["off_target_flags"], 0)
            cal = pixel_check["calibration"]
            self.assertEqual(cal["offset_nominal_px"], 3.0)
            self.assertEqual(cal["offset_snr"]["off_target_idealized"]["n"], 1)
            self.assertEqual(cal["offset_snr"]["off_target_noisy"]["n"], 1)
            self.assertEqual(cal["offset_snr"]["on_target_idealized"]["n"], 1)
            self.assertEqual(cal["offset_snr"]["on_target_noisy"]["n"], 1)
            self.assertEqual(cal["null"]["n"], 1)
            self.assertEqual(cal["null"]["off_target_flags"], 0)
            self.assertIn("they do not measure a period-search false-alarm rate", cal["caveat"])
            self.assertIn("the separate full-grid null period-search block does", cal["caveat"])
            real = pixel_check["real_neighbor_check"]
            self.assertEqual(real["status"], "ok")
            self.assertEqual(real["flux_ratio"], validate.MULTI_YEAR_REAL_NEIGHBOR_FLUX_RATIO)
            self.assertEqual(real["n_cases"], 1)
            self.assertEqual(real["summary"]["overall"]["n"], 1)
            self.assertTrue(real["cases"][0]["pixel_recovered"])
            self.assertAlmostEqual(real["cases"][0]["neighbor_in_transit_dimming_fraction"],
                                   12000e-6 * 3.0 / 2.0, places=9)
            self.assertAlmostEqual(real["cases"][0]["neighbor_aperture_depth_fraction"],
                                   12000e-6, places=12)
            self.assertEqual(real["controls"]["overall"]["n"], 1)
            self.assertEqual(real["controls"]["overall"]["off_target_flags"], 0)
            self.assertIn(real["controls"]["overall"]["detected"], (0, 1))
            blind = result["blind_discovery"]
            self.assertEqual(blind["n_cases"], 1)
            self.assertEqual(blind["n_expected"], 1)
            self.assertEqual(blind["summary"]["overall"]["n"], 1)
            self.assertEqual(blind["summary"]["overall"]["known_ephemeris_recovered"], 1)
            self.assertTrue(blind["cases"][0]["known_ephemeris_recovered"])
            glob = result["global_blind"]
            self.assertEqual(glob["status"], "ok")
            self.assertEqual((glob["n_cases"], glob["n_expected"]), (1, 1))
            self.assertEqual(glob["grid"]["total_trial_periods"], 1234)
            self.assertEqual(glob["summary"]["overall"]["recovered"], 1)
            self.assertEqual(glob["summary"]["comparison_3_20"]["previous_recovered"], 1)
            self.assertTrue(glob["summary"]["comparison_3_20"]["same_cases"])
            self.assertIn("including 20-40 d", glob["method"])
            null_search = result["null_period_search"]
            self.assertEqual(null_search["survey_grid"]["status"], "ok")
            self.assertEqual(null_search["thresholds"], list(validate.MULTI_YEAR_NULL_THRESHOLDS))
            self.assertTrue(result["binary_diagnostics"]["rules_unchanged"])
            self.assertEqual(result["binary_diagnostics"]["odd_even"]["controls"]["planet_n"], 1)
            self.assertEqual(result["binary_diagnostics"]["v_shape"]["n"], 1)
            for kind in ("planet", "binary", "blend"):
                summary = result[kind]["summary"]
                overall = summary["overall"]
                for key in ("by_depth", "by_period", "by_transits"):
                    self.assertEqual(sum(r["n"] for r in summary[key]), overall["n"])
                self.assertEqual(sum(overall["label_counts"].values()), overall["n"])
            json.dumps(result, default=str)

    def test_run_validation_requires_all_three_stages_in_cache(self):
        with tempfile.TemporaryDirectory() as td:
            val_path = pathlib.Path(td) / "validation.json"
            val_path.write_text(json.dumps({
                "positive_control": {"summary": {"total": 1}, "cases": [{"tic": 1}]},
                "injection_recovery": {"summary": [], "cases": [{"tic": 1}]},
            }))
            calls = {"pc": 0, "inj": 0, "my": 0}

            def fake_pc(cfg):
                calls["pc"] += 1
                return {"summary": {"total": 1, "recovered": 1}, "cases": [{"tic": 1}]}

            def fake_inj(cfg):
                calls["inj"] += 1
                return {"summary": [], "cases": [{"tic": 1}]}

            def fake_my(cfg):
                calls["my"] += 1
                block = {"summary": {}, "cases": [{"tic": 1}]}
                pixel_check = {"status": "ok", "cases": [{"star_id": "OSO-901"}],
                               "noisy_check": {"status": "ok", "cases": []},
                               "real_neighbor_check": {"status": "ok", "cases": []},
                               "calibration": {"offset_snr": {}, "null": {"cases": []}}}
                blend = {**block, "pixel_check": pixel_check}
                return {"method": "stub", "stars": [], "ephemerides": [],
                        "planet": block, "binary": block, "blend": blend,
                        "blind_discovery": {"status": "ok", "cases": []},
                        "global_blind": {"status": "ok", "cases": []},
                        "null_period_search": {"status": "ok", "survey_grid": {},
                                               "global_multi_year_grid": {}},
                        "binary_diagnostics": {"rules_unchanged": True,
                                                "odd_even": {"n": 0}, "v_shape": {"n": 0}}}

            web_dir = pathlib.Path(td) / "web"
            with mock.patch.object(validate, "VALIDATION_PATH", val_path), \
                 mock.patch.object(config, "WEB_DATA_DIR", web_dir), \
                 mock.patch.object(validate, "_positive_control", fake_pc), \
                 mock.patch.object(validate, "_injection_recovery", fake_inj), \
                 mock.patch.object(validate, "_multi_year_injection", fake_my):
                first = validate.run_validation(config.DEFAULT_CONFIG, force=False)
                self.assertEqual(calls, {"pc": 1, "inj": 1, "my": 1})
                self.assertIn("multi_year_injection", first)
                self.assertTrue(val_path.exists())
                self.assertEqual((web_dir / "validation.json").read_bytes(), val_path.read_bytes())
                second = validate.run_validation(config.DEFAULT_CONFIG, force=False)
                self.assertEqual(calls, {"pc": 1, "inj": 1, "my": 1})
                self.assertEqual(second["multi_year_injection"], first["multi_year_injection"])
                # A stale dashboard copy is restored from the cached canonical file.
                (web_dir / "validation.json").write_text("{}")
                validate.run_validation(config.DEFAULT_CONFIG, force=False)
                self.assertEqual((web_dir / "validation.json").read_text(), val_path.read_text())
                for missing in ("noisy_check", "real_neighbor_check", "calibration",
                                "blind_discovery", "global_blind", "null_period_search",
                                "binary_diagnostics"):
                    stale = json.loads(val_path.read_text())
                    stale_my = stale["multi_year_injection"]
                    if missing in ("noisy_check", "real_neighbor_check", "calibration"):
                        del stale_my["blend"]["pixel_check"][missing]
                    else:
                        del stale_my[missing]
                    val_path.write_text(json.dumps(stale))
                    before = dict(calls)
                    validate.run_validation(config.DEFAULT_CONFIG, force=False)
                    self.assertEqual(calls, {k: v + 1 for k, v in before.items()}, missing)
                before = dict(calls)
                validate.run_validation(config.DEFAULT_CONFIG, force=True)
                self.assertEqual(calls, {k: v + 1 for k, v in before.items()})


class TestValidationWebData(unittest.TestCase):
    """Repo-level checks on the published multi-year validation payload."""

    @classmethod
    def setUpClass(cls):
        cls.val = json.loads((config.RESULTS_DIR / "validation.json").read_text())
        cls.web_val = json.loads((config.WEB_DATA_DIR / "validation.json").read_text())
        cls.summary = json.loads((config.RESULTS_DIR / "summary.json").read_text())
        cls.web_summary = json.loads((config.WEB_DATA_DIR / "summary.json").read_text())
        cls.my = cls.val["multi_year_injection"]

    def test_validation_payload_is_published_and_copied(self):
        self.assertEqual(self.val, self.web_val)
        self.assertEqual(self.summary["validation"]["multi_year_injection"],
                         self.web_summary["validation"]["multi_year_injection"])
        self.assertEqual(self.summary["validation"]["positive_control"]["total"], 5)
        self.assertEqual(self.summary["validation"]["positive_control"]["recovered"], 4)
        self.assertEqual(self.summary["validation"]["injection_recovery"][0]["depth_ppm"], 300.0)
        self.assertIn("multi_year_injection", self.summary["validation"])
        notes = " ".join(self.val["notes"])
        self.assertIn("Multi-year injection tests inject known ephemerides", notes)
        self.assertIn("a 12-case blind subset at 600 ppm in the 3-20 d bins reruns period discovery", notes)
        self.assertIn("a separate 16-case coarse global multi-year BLS grid covers 0.5-40 d including 20-40 d", notes)
        self.assertIn("a full-resolution factor-2 multi-year grid is not run", notes)
        self.assertIn("A full-grid null period-search calibration runs the real search on unmodified weak-signal single-sector curves", notes)
        self.assertIn("pixel-level difference-image channel on a 64-case single-sector TPF subset", notes)
        self.assertIn("a real-neighbour source repeat with its own out-of-transit flux and shot noise", notes)
        self.assertIn("synthetic shot-noise repeat", notes)
        self.assertIn("offset-SNR/null calibration", notes)
        self.assertIn("Binary diagnostics replay alternate odd/even and V-shape conditions", notes)
        self.assertIn("candidate pixel screen and Gaia-neighbour checks are separate", notes)
        method = self.my["method"]
        self.assertIn("known injected ephemeris", method)
        self.assertIn("Full period discovery is not rerun for the 256 known-ephemeris cases", method)
        self.assertIn("separate blind subset (600 ppm, 3-20 d bins) runs 54-day BLS plus multi-year local refinement", method)
        self.assertIn("16-case coarse global multi-year grid", method)
        self.assertIn("includes the 20-40 d bin", method)
        self.assertIn("A full-resolution factor-2 multi-year grid is not run", method)
        self.assertNotIn("extended-baseline period refinement is not tested", method)
        self.assertIn("300, 600 and 1200 ppm", self.my["planet"]["method"])
        self.assertIn("3000, 6000 and 12000 ppm", self.my["binary"]["method"])
        self.assertIn("3000, 6000, 12000 and 24000 ppm", self.my["blend"]["method"])
        self.assertIn("pixel_check block", self.my["blend"]["method"])

    def test_stars_and_ephemerides_cover_multi_year_baseline(self):
        stars = self.my["stars"]
        self.assertEqual({s["id"] for s in stars}, {"OSO-153", "OSO-157", "OSO-159", "OSO-160"})
        self.assertEqual(len(stars), 4)
        for star in stars:
            self.assertGreaterEqual(len(star["sectors"]), 4)
            self.assertGreaterEqual(star["baseline_years"], 5.5)
            self.assertEqual(star["n_sectors"], len(star["sectors"]))
            self.assertGreater(star["radius_rsun"], 0.0)
        ephems = self.my["ephemerides"]
        self.assertEqual(len(ephems), 16)
        self.assertEqual({e["period_bin"] for e in ephems}, {"3-5 d", "5-10 d", "10-20 d", "20-40 d"})
        for ephem in ephems:
            self.assertGreaterEqual(ephem["n_transits_full"], 4)
            self.assertGreaterEqual(ephem["n_transits_covered"], ephem["n_transits_full"])
            self.assertGreater(ephem["duration_hours"], 1.0)

    def test_recovery_rates_match_cases_and_slices(self):
        expected = {
            "planet": (48, validate.MULTI_YEAR_PLANET_DEPTHS_PPM, None),
            "binary": (144, validate.MULTI_YEAR_BINARY_DEPTHS_PPM, validate.MULTI_YEAR_BINARY_SUBTYPES),
            "blend": (64, validate.MULTI_YEAR_BLEND_DEPTHS_PPM, None),
        }
        for kind, (n_expected, depths, subtypes) in expected.items():
            with self.subTest(kind=kind):
                block = self.my[kind]
                cases = block["cases"]
                self.assertEqual(len(cases), n_expected)
                self.assertIn("method", block)
                summary = block["summary"]
                self.assertEqual(summary, validate._summarize_multi_year_cases(cases, depths, subtypes))

                def manual(rows):
                    return {
                        "n": len(rows),
                        "recovered": sum(1 for c in rows if c["recovered"]),
                        "detected": sum(1 for c in rows if c["detected"]),
                        "rejected": sum(1 for c in rows if c["rejected"]),
                    }

                def check_row(row, rows):
                    expected = manual(rows)
                    for field, value in expected.items():
                        self.assertEqual(row[field], value, field)
                    self.assertEqual(row["not_planet_candidate"], expected["rejected"])
                    self.assertAlmostEqual(row["rate"], expected["recovered"] / expected["n"], places=12)
                    self.assertAlmostEqual(row["detection_rate"], expected["detected"] / expected["n"], places=12)
                    self.assertAlmostEqual(row["rejection_rate"], expected["rejected"] / expected["n"], places=12)
                    self.assertAlmostEqual(row["not_planet_candidate_rate"], expected["rejected"] / expected["n"], places=12)
                    self.assertEqual(sum(row["label_counts"].values()), expected["n"])

                check_row(summary["overall"], cases)
                for row in summary["by_depth"]:
                    check_row(row, [c for c in cases if c["injected_depth_ppm"] == row["depth_ppm"]])
                for row in summary["by_period"]:
                    check_row(row, [c for c in cases if c["period_bin"] == row["period_bin"]])
                for row in summary["by_transits"]:
                    check_row(row, [c for c in cases if validate._transit_bin_key(int(c["n_transits"])) == row["transits_bin"]])
                if subtypes:
                    for row in summary["by_subtype"]:
                        check_row(row, [c for c in cases if c["binary_subtype"] == row["subtype"]])
                overall = summary["overall"]
                self.assertEqual(overall["n"], n_expected)
                self.assertGreater(overall["recovered"], 0)
                self.assertLess(overall["recovered"], n_expected)
                self.assertGreater(overall["rejected"], 0)
                self.assertGreater(overall["detected"], 0)
                for key in ("by_depth", "by_period", "by_transits"):
                    rows = summary[key]
                    self.assertEqual(sum(r["n"] for r in rows), n_expected)
                    self.assertTrue(all(r["n"] > 0 for r in rows), key)
                    for row in rows:
                        self.assertIsNotNone(row["rate"])
                        self.assertGreaterEqual(row["rate"], 0.0)
                        self.assertLessEqual(row["rate"], 1.0)
                        self.assertEqual(sum(row["label_counts"].values()), row["n"])
                self.assertEqual([r["depth_ppm"] for r in summary["by_depth"]], list(depths))
                self.assertEqual([r["period_bin"] for r in summary["by_period"]], ["3-5 d", "5-10 d", "10-20 d", "20-40 d"])
                self.assertEqual([r["transits_bin"] for r in summary["by_transits"]], ["1-4", "5-9", "10-19", "20+"])
                if subtypes:
                    self.assertEqual([r["subtype"] for r in summary["by_subtype"]], list(subtypes))
                    self.assertEqual(sum(r["n"] for r in summary["by_subtype"]), n_expected)
                else:
                    self.assertNotIn("by_subtype", summary)
                for case in cases:
                    self.assertEqual(case["injection"], kind)
                    expected_label = {"planet": "planet_candidate", "binary": "eclipsing_binary_candidate",
                                      "blend": "blend_candidate"}[kind]
                    self.assertEqual(case["recovered"], case["label"] == expected_label)
                    self.assertEqual(case["rejected"], case["label"] != "planet_candidate")
                    self.assertEqual(case["detected"], case["event_depth_snr"] >= 7.5 and case["n_detections"] >= 2)
                    self.assertIsInstance(case["hard_flags"], list)
                    self.assertGreaterEqual(case["n_sectors"], 4)
                    if kind == "blend":
                        self.assertAlmostEqual(case["injected_centroid_shift_px"],
                                               case["injected_depth_ppm"] * 1e-6 * 3.0, places=5)
                        self.assertEqual(case["neighbor_offset_px"], 3.0)
                    else:
                        self.assertIsNone(case["injected_centroid_shift_px"])
                    if kind == "binary":
                        self.assertIn(case["binary_subtype"], subtypes)
                        self.assertIn(case["label"], ("eclipsing_binary_candidate", "inconsistent_signal", "planet_candidate"))
        planet = self.my["planet"]["summary"]["overall"]
        binary = self.my["binary"]["summary"]["overall"]
        blend = self.my["blend"]["summary"]["overall"]
        self.assertAlmostEqual(planet["rate"], planet["recovered"] / 48, places=12)
        self.assertAlmostEqual(binary["rejection_rate"], binary["rejected"] / 144, places=12)
        self.assertAlmostEqual(blend["rate"], blend["recovered"] / 64, places=12)
        self.assertGreater(planet["detection_rate"], planet["rate"])
        self.assertEqual(binary["detection_rate"], 1.0)
        self.assertEqual(blend["detection_rate"], 1.0)
        self.assertEqual(planet["label_counts"].get("planet_candidate"), planet["recovered"])
        self.assertEqual(binary["label_counts"].get("eclipsing_binary_candidate"), binary["recovered"])
        self.assertEqual(blend["label_counts"].get("blend_candidate"), blend["recovered"])
        self.assertEqual(planet["not_planet_candidate"], planet["rejected"])
        self.assertAlmostEqual(binary["not_planet_candidate_rate"], binary["rejection_rate"], places=12)
        self.assertAlmostEqual(blend["not_planet_candidate_rate"], blend["rejection_rate"], places=12)
        sub = {r["subtype"]: r for r in self.my["binary"]["summary"]["by_subtype"]}
        self.assertEqual((sub["secondary_eclipse"]["recovered"], sub["secondary_eclipse"]["n"]), (48, 48))
        self.assertEqual((sub["odd_even"]["recovered"], sub["odd_even"]["label_counts"].get("inconsistent_signal", 0)), (31, 17))
        self.assertEqual((sub["v_shape"]["recovered"], sub["v_shape"]["label_counts"].get("planet_candidate", 0)), (22, 26))
        blend_depth = {r["depth_ppm"]: r for r in self.my["blend"]["summary"]["by_depth"]}
        for depth in (3000.0, 6000.0):
            self.assertEqual(blend_depth[depth]["label_counts"], {"planet_candidate": 16})
            self.assertEqual(blend_depth[depth]["rejected"], 0)
        self.assertEqual(blend_depth[12000.0]["label_counts"], {"blend_candidate": 16})
        self.assertEqual(blend_depth[24000.0]["label_counts"],
                         {"blend_candidate": 14, "eclipsing_binary_candidate": 2})

    def test_blend_pixel_channel_reports_both_rates(self):
        blend = self.my["blend"]
        old = blend["summary"]["overall"]
        self.assertEqual((old["recovered"], old["n"]), (30, 64))
        self.assertAlmostEqual(old["rate"], 30.0 / 64.0, places=12)
        pixel = blend["pixel_check"]
        self.assertEqual(pixel["status"], "ok")
        self.assertEqual(pixel["sector"], validate.MULTI_YEAR_BLEND_PIXEL_SECTOR)
        self.assertEqual(pixel["n_cases"], 64)
        self.assertEqual(len(pixel["cases"]), 64)
        self.assertEqual(len(pixel["stars"]), 4)
        for star in pixel["stars"]:
            self.assertEqual(star["sector"], 108)
            self.assertTrue(str(star["tpf"]).endswith("-s_tp.fits"))
            self.assertGreater(star["n_points"], 1000)
        self.assertIn("Pixel-level difference-image channel", pixel["method"])
        self.assertIn("shifted by 3 px along (0.8, 0.6)", pixel["method"])
        self.assertIn("no extra neighbour photon noise", pixel["method"])
        self.assertIn("unshifted target PSF", pixel["method"])
        self.assertIn("single-sector subset is separate from the candidate pixel screen", pixel["method"])

        original = {
            (c["star_id"], c["period_bin"], c["injected_depth_ppm"]): c for c in blend["cases"]
        }
        seen = set()
        for case in pixel["cases"]:
            key = (case["star_id"], case["period_bin"], case["injected_depth_ppm"])
            self.assertIn(key, original)
            seen.add(key)
            src = original[key]
            self.assertEqual(case["centroid_label"], src["label"])
            self.assertEqual(case["centroid_recovered"], src["recovered"])
            self.assertEqual(case["centroid_rejected"], src["rejected"])
            self.assertEqual(case["pixel_recovered"], case["verdict"] == "off_target")
            self.assertEqual(case["neighbor_offset_px"], 3.0)
            self.assertEqual(case["neighbor_direction"], [0.8, 0.6])
            self.assertEqual(case["sector"], 108)
            self.assertEqual(case["status"], "ok")
            self.assertGreaterEqual(case["n_transits"], 1)
            self.assertGreaterEqual(case["depth_snr"], 3.0)
            self.assertGreaterEqual(case["offset_px"], 1.0)
            self.assertGreaterEqual(case["offset_snr"], 3.0)
            self.assertAlmostEqual(case["depth_ppm"], src["injected_depth_ppm"], delta=1500.0)
        self.assertEqual(len(seen), 64)

        summary = pixel["summary"]
        self.assertEqual(summary, validate._summarize_pixel_check(pixel["cases"]))
        overall = summary["overall"]
        self.assertEqual(overall["n"], 64)
        self.assertEqual(overall["pixel_recovered"], 64)
        self.assertAlmostEqual(overall["pixel_rate"], 1.0)
        self.assertEqual(overall["centroid_recovered"], 30)
        self.assertAlmostEqual(overall["centroid_rate"], 30.0 / 64.0, places=12)
        self.assertEqual(overall["both_recovered"], 30)
        self.assertEqual(overall["pixel_only_recovered"], 34)
        self.assertEqual(overall["label_counts"], {"off_target": 64})
        self.assertEqual([r["depth_ppm"] for r in summary["by_depth"]],
                         [3000.0, 6000.0, 12000.0, 24000.0])
        for row in summary["by_depth"]:
            self.assertEqual(row["n"], 16)
            self.assertEqual(row["pixel_recovered"], 16)
            self.assertEqual(row["label_counts"], {"off_target": 16})
        self.assertEqual([r["centroid_recovered"] for r in summary["by_depth"]], [0, 0, 16, 14])
        for key in ("by_depth", "by_period", "by_transits"):
            self.assertEqual(sum(r["n"] for r in summary[key]), 64, key)
            for row in summary[key]:
                if row["n"]:
                    self.assertAlmostEqual(row["pixel_rate"], row["pixel_recovered"] / row["n"], places=12)
                    self.assertAlmostEqual(row["centroid_rate"], row["centroid_recovered"] / row["n"], places=12)
                else:
                    self.assertIsNone(row["pixel_rate"])
                    self.assertIsNone(row["centroid_rate"])
        self.assertEqual([r["period_bin"] for r in summary["by_period"]],
                         ["3-5 d", "5-10 d", "10-20 d", "20-40 d"])
        self.assertEqual([r["transits_bin"] for r in summary["by_transits"]],
                         ["1-4", "5-9", "10-19", "20+"])
        self.assertEqual([r["n"] for r in summary["by_transits"]], [48, 16, 0, 0])

        controls = pixel["controls"]
        self.assertEqual(controls["overall"]["n"], 48)
        self.assertEqual(controls["overall"]["off_target_flags"], 0)
        self.assertAlmostEqual(controls["overall"]["off_target_rate"], 0.0)
        self.assertEqual(controls["overall"]["detected"], 48)
        self.assertEqual(controls["overall"]["detection_rate"], 1.0)
        self.assertEqual(controls["overall"]["label_counts"], {"on_target": 48})
        self.assertLess(controls["overall"]["offset_px_max"], 1.0)
        self.assertGreater(controls["overall"]["depth_snr_min"], 3.0)
        self.assertEqual([r["depth_ppm"] for r in controls["by_depth"]], [300.0, 600.0, 1200.0])
        for row in controls["by_depth"]:
            self.assertEqual(row["n"], 16)
            self.assertEqual(row["off_target_flags"], 0)
            self.assertEqual(row["detected"], 16)
        self.assertIn("On-target controls", controls["method"])

    def test_blind_discovery_subset_reports_period_and_known_rates(self):
        blind = self.my["blind_discovery"]
        self.assertEqual(blind["status"], "ok")
        self.assertEqual((blind["n_cases"], blind["n_expected"], blind["n_stars"]), (12, 12, 4))
        self.assertEqual(blind["depths_ppm"], [600.0])
        self.assertEqual(blind["period_bins"], ["3-5 d", "5-10 d", "10-20 d"])
        self.assertEqual(blind["excluded_period_bins"], ["20-40 d"])
        overall = blind["summary"]["overall"]
        self.assertEqual((overall["n"], overall["blind_period_recovered"], overall["period_within_2pct"]), (12, 12, 12))
        self.assertAlmostEqual(overall["blind_period_rate"], 1.0)
        self.assertEqual(overall["known_ephemeris_recovered"], 11)
        self.assertAlmostEqual(overall["known_ephemeris_rate"], 11.0 / 12.0, places=12)
        self.assertEqual((overall["both_recovered"], overall["blind_only_recovered"], overall["known_only_recovered"]), (11, 1, 0))
        self.assertLessEqual(overall["max_period_rel_error"], 0.02)
        self.assertEqual([r["period_bin"] for r in blind["summary"]["by_period"]],
                         ["3-5 d", "5-10 d", "10-20 d"])
        self.assertEqual([r["blind_period_recovered"] for r in blind["summary"]["by_period"]], [4, 4, 4])
        self.assertEqual([r["known_ephemeris_recovered"] for r in blind["summary"]["by_period"]], [4, 3, 4])
        self.assertEqual(len(blind["cases"]), 12)
        self.assertEqual(len({(c["star_id"], c["period_bin"]) for c in blind["cases"]}), 12)
        for case in blind["cases"]:
            self.assertEqual(case["injected_depth_ppm"], 600.0)
            self.assertTrue(case["blind_period_recovered"])
            self.assertTrue(case["period_within_2pct"])
            self.assertLessEqual(case["period_rel_error"], 0.02)
            self.assertGreaterEqual(case["blind_snr"], 7.5)
            self.assertIn("known_ephemeris_recovered", case)
            self.assertEqual(case["search_sectors"], [108, 109])
        misses = [c for c in blind["cases"] if not c["known_ephemeris_recovered"]]
        self.assertEqual([(c["star_id"], c["period_bin"]) for c in misses], [("OSO-153", "5-10 d")])
        self.assertIn("top BLS peak (ranked by BLS power)", blind["method"])
        self.assertIn("within 2% of the injected period at depth SNR >= 7.5", blind["method"])

    def test_real_neighbor_pixel_repeat_has_own_flux_and_shot_noise(self):
        pixel = self.my["blend"]["pixel_check"]
        real = pixel["real_neighbor_check"]
        self.assertEqual(real["status"], "ok")
        self.assertEqual(real["flux_ratio"], 2.0)
        self.assertEqual(real["seed_offsets"], {"blend": 200000, "controls": 300000})
        self.assertEqual((real["sector"], real["n_cases"]), (108, 64))
        self.assertEqual(len(real["cases"]), 64)
        original = {
            (c["star_id"], c["period_bin"], c["injected_depth_ppm"]): c
            for c in self.my["blend"]["cases"]
        }
        seen = set()
        for idx, case in enumerate(real["cases"]):
            key = (case["star_id"], case["period_bin"], case["injected_depth_ppm"])
            self.assertIn(key, original)
            seen.add(key)
            src = original[key]
            self.assertEqual(case["centroid_label"], src["label"])
            self.assertEqual(case["centroid_recovered"], src["recovered"])
            self.assertEqual(case["centroid_rejected"], src["rejected"])
            self.assertEqual(case["neighbor_flux_ratio"], 2.0)
            self.assertAlmostEqual(case["neighbor_in_transit_dimming_fraction"],
                                   float(case["injected_depth_ppm"]) * 1e-6 * 3.0 / 2.0, places=12)
            self.assertAlmostEqual(case["neighbor_aperture_depth_fraction"],
                                   float(case["injected_depth_ppm"]) * 1e-6, places=12)
            self.assertEqual(case["noise_seed"], 20261230 + 200000 + idx)
            self.assertAlmostEqual(case["timedel_s"], 120.0, places=3)
            self.assertEqual(case["pixel_recovered"], case["verdict"] == "off_target")
            self.assertEqual(case["sector"], 108)
        self.assertEqual(len(seen), 64)
        self.assertEqual(real["summary"], validate._summarize_pixel_check(real["cases"]))
        overall = real["summary"]["overall"]
        self.assertEqual((overall["n"], overall["pixel_recovered"], overall["centroid_recovered"]), (64, 64, 30))
        self.assertAlmostEqual(overall["pixel_rate"], 1.0)
        self.assertEqual([r["pixel_recovered"] for r in real["summary"]["by_depth"]], [16, 16, 16, 16])
        for label in validate.MULTI_YEAR_BLEND_DEPTHS_PPM:
            measured = [float(c["depth_ppm"]) for c in real["cases"]
                        if abs(float(c["injected_depth_ppm"]) - label) < 1e-9 and c.get("depth_ppm") is not None]
            self.assertEqual(len(measured), 16)
            self.assertAlmostEqual(float(np.mean(measured)) / label, 1.0, delta=0.10)
        controls = real["controls"]["overall"]
        self.assertEqual((controls["n"], controls["off_target_flags"], controls["detected"]), (48, 0, 48))
        self.assertAlmostEqual(controls["off_target_rate"], 0.0)
        self.assertAlmostEqual(controls["detection_rate"], 1.0)
        self.assertAlmostEqual(controls["offset_px_max"], 0.256, places=6)
        self.assertAlmostEqual(controls["depth_snr_min"], 9.2, places=6)
        self.assertEqual(real["cases"][0]["noise_seed"], 20261230 + 200000)
        self.assertIn("own out-of-transit flux", real["method"])
        self.assertIn("independent Gaussian shot noise", real["method"])
        self.assertIn("injected depth times (1 + flux ratio) / flux ratio", real["method"])
        self.assertIn("total aperture fractional dip equals the injected depth", real["method"])
        self.assertIn("shifted target PSF, not a measured neighbour PSF", real["method"])
        self.assertIn("flux ratio is assumed", real["method"])
        self.assertIn("formal errors still ignore pixel covariance", real["method"])
        self.assertGreater(real["runtime_s"], 0.0)

    def test_full_global_multi_year_blind_subset(self):
        block = self.my["global_blind"]
        self.assertEqual(block["status"], "ok")
        self.assertEqual((block["n_cases"], block["n_expected"], block["n_stars"]), (16, 16, 4))
        self.assertEqual(block["depths_ppm"], [600.0])
        self.assertEqual(block["period_bins"], ["3-5 d", "5-10 d", "10-20 d", "20-40 d"])
        self.assertEqual(block["excluded_period_bins"], [])
        grid = block["grid"]
        self.assertEqual((grid["pmin_days"], grid["pmax_days"], grid["bin_minutes"]),
                         (0.5, 40.0, 30.0))
        self.assertEqual(grid["durations_days"], [0.15])
        self.assertEqual((grid["frequency_factor"], grid["oversample"]), (200.0, 5))
        self.assertEqual(len(block["cases"]), 16)
        self.assertEqual(len({(c["star_id"], c["period_bin"]) for c in block["cases"]}), 16)
        trials = [c["search_n_periods"] for c in block["cases"]]
        self.assertTrue(all(t > 100000 for t in trials))
        self.assertEqual(grid["trial_periods_per_case_min"], min(trials))
        self.assertEqual(grid["trial_periods_per_case_max"], max(trials))
        self.assertEqual(grid["total_trial_periods"], sum(trials))
        for case in block["cases"]:
            self.assertEqual(case["injected_depth_ppm"], 600.0)
            self.assertIn(case["period_bin"], block["period_bins"])
            self.assertGreater(case["search_n_points"], 1000)
            self.assertGreater(case["search_n_points_full"], case["search_n_points"])
            if case["blind_period_recovered"]:
                self.assertLessEqual(case["period_rel_error"], 0.02)
            if case["period_rel_error"] is not None:
                self.assertEqual(case["period_within_2pct"], case["period_rel_error"] <= 0.02)
            self.assertEqual(case["blind_period_recovered"],
                             bool(case["period_within_2pct"] and (case["blind_snr"] or 0.0) >= 7.5))
        summary = validate._summarize_global_blind(block["cases"], self.my["blind_discovery"]["cases"])
        self.assertEqual(summary, block["summary"])
        overall = summary["overall"]
        self.assertEqual(overall["n"], 16)
        self.assertEqual(overall["recovered"], 16)
        self.assertAlmostEqual(overall["rate"], 1.0)
        self.assertAlmostEqual(overall["max_period_rel_error"], 0.001297, places=6)
        self.assertAlmostEqual(grid["trial_periods_per_case_min"], 294812)
        self.assertAlmostEqual(grid["trial_periods_per_case_max"], 566859)
        self.assertEqual(grid["total_trial_periods"], 7805964)
        self.assertEqual([r["period_bin"] for r in summary["by_period"]], block["period_bins"])
        self.assertEqual([r["n"] for r in summary["by_period"]], [4, 4, 4, 4])
        row2040 = summary["by_period"][3]
        self.assertEqual(row2040["n"], 4)
        self.assertEqual(row2040["recovered"], 4)
        self.assertEqual([r["recovered"] for r in summary["by_period"]], [4, 4, 4, 4])
        comp = summary["comparison_3_20"]
        self.assertEqual((comp["n"], comp["previous_n"], comp["previous_recovered"]), (12, 12, 12))
        self.assertTrue(comp["same_cases"])
        self.assertEqual(comp["recovered"], sum(1 for c in block["cases"]
                                                if c["period_bin"] != "20-40 d" and c["blind_period_recovered"]))
        self.assertIn("0.5-40 d", block["method"])
        self.assertIn("including 20-40 d", block["method"])
        self.assertIn("30-minute bins", block["method"])
        self.assertIn("single 0.15-day duration", block["method"])
        self.assertIn("frequency factor 200", block["method"])
        self.assertIn("104 million", block["method"])
        self.assertIn("labels are not rerun", block["method"])
        self.assertGreater(block["runtime_s"], 0.0)

    def test_full_grid_null_period_search_calibration(self):
        block = self.my["null_period_search"]
        self.assertEqual(block["thresholds"], [6.5, 7.0, 7.5, 8.0, 10.0])
        survey = block["survey_grid"]
        self.assertEqual(survey["status"], "ok")
        self.assertEqual((survey["n_curves"], survey["n_expected"], survey["n_stars"]), (48, 48, 11))
        self.assertEqual(survey["errors"], [])
        self.assertEqual(len(survey["cases"]), 48)
        self.assertEqual(len({(c["star_id"], c["sector"]) for c in survey["cases"]}), 48)
        self.assertTrue(all(c["label"] == "weak_signal" for c in survey["cases"]))
        grid = survey["grid"]
        self.assertEqual((grid["pmin_days"], grid["pmax_days"]), (0.5, 13.0))
        self.assertEqual(len(grid["durations_days"]), 8)
        self.assertEqual((grid["frequency_factor"], grid["oversample"]), (2.0, 5))
        trials = [c["search_n_periods"] for c in survey["cases"]]
        self.assertEqual(grid["n_periods_min"], min(trials))
        self.assertEqual(grid["n_periods_max"], max(trials))
        self.assertEqual(grid["total_trial_periods"], sum(trials))
        snrs = [c["top_depth_snr"] for c in survey["cases"]]
        self.assertTrue(all(s is not None for s in snrs))
        self.assertAlmostEqual(survey["top_snr_min"], min(snrs), places=9)
        self.assertAlmostEqual(survey["top_snr_max"], max(snrs), places=9)
        for row in survey["thresholds"]:
            above = sum(1 for s in snrs if s >= row["threshold"])
            self.assertEqual(row["n"], 48)
            self.assertEqual(row["n_above"], above)
            self.assertAlmostEqual(row["rate"], above / 48.0, places=12)
        self.assertIn("unmodified single-sector curves", survey["method"])
        self.assertIn("not the full 356-star survey", survey["method"])
        self.assertIn("real weak astrophysical signals", survey["method"])

        glob = block["global_multi_year_grid"]
        self.assertEqual(glob["status"], "ok")
        self.assertEqual((glob["n_curves"], glob["n_stars"]), (4, 4))
        self.assertEqual(len(glob["cases"]), 4)
        self.assertEqual(len({c["star_id"] for c in glob["cases"]}), 4)
        self.assertEqual(glob["errors"], [])
        ggrid = glob["grid"]
        self.assertEqual((ggrid["pmin_days"], ggrid["pmax_days"], ggrid["bin_minutes"]),
                         (0.5, 40.0, 30.0))
        self.assertEqual(ggrid["durations_days"], [0.15])
        self.assertEqual((ggrid["frequency_factor"], ggrid["oversample"]), (200.0, 5))
        gsnrs = [c["top_depth_snr"] for c in glob["cases"]]
        self.assertEqual(ggrid["total_trial_periods"], sum(c["search_n_periods"] for c in glob["cases"]))
        for row in glob["thresholds"]:
            above = sum(1 for s in gsnrs if s >= row["threshold"])
            self.assertEqual(row["n"], 4)
            self.assertEqual(row["n_above"], above)
            self.assertAlmostEqual(row["rate"], above / 4.0, places=12)
        self.assertEqual([r["n_above"] for r in survey["thresholds"]], [20, 17, 11, 8, 5])
        self.assertAlmostEqual(survey["top_snr_min"], 4.56, places=2)
        self.assertAlmostEqual(survey["top_snr_median"], 6.125, places=2)
        self.assertAlmostEqual(survey["top_snr_max"], 13.8, places=2)
        self.assertEqual(survey["grid"]["total_trial_periods"], 1205720)
        self.assertEqual((survey["grid"]["n_periods_min"], survey["grid"]["n_periods_max"]), (15058, 105499))
        self.assertEqual((glob["n_curves"], glob["n_stars"]), (4, 4))
        self.assertEqual(ggrid["total_trial_periods"], 1951491)
        self.assertEqual([r["n_above"] for r in glob["thresholds"]], [2, 1, 1, 1, 0])
        self.assertAlmostEqual(glob["top_snr_median"], 6.3, places=2)
        self.assertAlmostEqual(glob["top_snr_max"], 8.52, places=2)
        self.assertIn("the 4 quiet multi-year curves from the multi-year star selection", glob["method"])
        self.assertIn("factor-200", glob["method"])
        self.assertIn("Full-grid null period-search false-alarm calibration", block["method"])
        self.assertIn("cannot separate real weak astrophysical", block["method"])
        self.assertIn("top peak locally refined", survey["method"])
        self.assertIn("roughly 25 minutes", survey["method"])
        self.assertIn("top-peak local refinement", block["method"])
        self.assertIn("roughly 25 minutes", block["method"])
        self.assertGreater(block["runtime_s"], 0.0)

    def test_noisy_pixel_repeat_and_offset_null_calibration(self):
        pixel = self.my["blend"]["pixel_check"]
        ideal = pixel["summary"]["overall"]
        self.assertEqual((ideal["n"], ideal["pixel_recovered"], ideal["centroid_recovered"]), (64, 64, 30))
        noisy = pixel["noisy_check"]
        self.assertEqual(noisy["status"], "ok")
        self.assertEqual((noisy["sector"], noisy["n_cases"], noisy["seed"]),
                         (108, 64, validate.MULTI_YEAR_PIXEL_NOISE_SEED))
        self.assertEqual(noisy["seed"], 20261230)
        self.assertEqual(len(noisy["cases"]), 64)
        self.assertEqual([c["noise_seed"] for c in noisy["cases"]],
                         [20261230 + i for i in range(64)])
        for case in noisy["cases"]:
            self.assertAlmostEqual(case["timedel_s"], 120.0, places=3)
            self.assertEqual(case["sector"], 108)
        no = noisy["summary"]["overall"]
        self.assertEqual((no["n"], no["pixel_recovered"], no["centroid_recovered"], no["both_recovered"]), (64, 64, 30, 30))
        self.assertAlmostEqual(no["pixel_rate"], 1.0)
        self.assertEqual([r["n"] for r in noisy["summary"]["by_depth"]], [16, 16, 16, 16])
        self.assertEqual([r["pixel_recovered"] for r in noisy["summary"]["by_depth"]], [16, 16, 16, 16])
        nc = noisy["controls"]["overall"]
        self.assertEqual((nc["n"], nc["off_target_flags"], nc["detected"]), (48, 0, 48))
        self.assertAlmostEqual(nc["off_target_rate"], 0.0)
        self.assertAlmostEqual(nc["detection_rate"], 1.0)
        self.assertAlmostEqual(nc["offset_px_max"], 0.413, places=6)
        self.assertAlmostEqual(nc["depth_snr_min"], 5.3, places=6)
        self.assertIn("sigma_rate = sqrt(|signal x F_target x PSF| / timedel_s)", noisy["method"])
        self.assertIn("neighbour is still a shifted target PSF, not a real neighbour star", noisy["method"])

        cal = pixel["calibration"]
        self.assertEqual(cal["offset_nominal_px"], 3.0)
        off_i = cal["offset_snr"]["off_target_idealized"]
        off_n = cal["offset_snr"]["off_target_noisy"]
        on_i = cal["offset_snr"]["on_target_idealized"]
        on_n = cal["offset_snr"]["on_target_noisy"]
        self.assertEqual((off_i["n"], off_n["n"], on_i["n"], on_n["n"]), (64, 64, 48, 48))
        self.assertAlmostEqual(off_i["offset_px_median"], 2.8565, places=6)
        self.assertAlmostEqual(off_i["offset_bias_px"], -0.1435, places=6)
        self.assertAlmostEqual(off_i["offset_err_px_median"], 0.003, places=6)
        self.assertAlmostEqual(off_i["offset_snr_median"], 867.0, places=6)
        self.assertAlmostEqual(off_i["offset_snr_min"], 109.5, places=6)
        self.assertAlmostEqual(off_i["offset_snr_max"], 3663.7, places=6)
        self.assertAlmostEqual(off_i["pull_median"], -44.0, places=6)
        self.assertEqual((off_i["pull_within_2sigma"], off_i["pull_within_2sigma_rate"]), (0, 0.0))
        self.assertAlmostEqual(off_n["offset_px_median"], 2.8565, places=6)
        self.assertAlmostEqual(off_n["offset_snr_median"], 867.1, places=6)
        self.assertEqual((off_n["pull_within_2sigma"], off_n["pull_within_2sigma_rate"]), (0, 0.0))
        self.assertAlmostEqual(on_i["offset_px_median"], 0.129, places=6)
        self.assertAlmostEqual(on_i["offset_px_max"], 0.413, places=6)
        self.assertAlmostEqual(on_i["offset_err_px_median"], 0.0565, places=6)
        self.assertAlmostEqual(on_i["offset_snr_median"], 2.05, places=6)
        self.assertAlmostEqual(on_i["offset_snr_max"], 5.2, places=6)
        self.assertEqual((on_i["pull_within_2sigma"], on_i["pull_within_2sigma_rate"]), (23, 23.0 / 48.0))
        self.assertAlmostEqual(on_n["offset_px_median"], 0.1295, places=6)
        self.assertAlmostEqual(on_n["offset_snr_median"], 2.1, places=6)
        self.assertEqual((on_n["pull_within_2sigma"], on_n["pull_within_2sigma_rate"]), (23, 23.0 / 48.0))
        self.assertIn("ignores pixel covariance", cal["method"])
        self.assertIn("do not confirm any candidate", cal["caveat"])
        self.assertIn("they do not measure a period-search false-alarm rate", cal["caveat"])
        self.assertIn("the separate full-grid null period-search block does", cal["caveat"])
        null = cal["null"]
        self.assertEqual((null["n"], null["off_target_flags"], null["abs_depth_snr_ge_3"]), (16, 0, 0))
        self.assertEqual(null["detected"], 0)
        self.assertEqual((null["depth_snr_min"], null["depth_snr_median"], null["depth_snr_max"]), (-2.5, -0.2, 1.2))
        self.assertEqual((null["offset_snr_median"], null["offset_snr_max"]), (1.2, 2.6))
        self.assertEqual(null["verdict_counts"], {"inconclusive": 16})
        self.assertEqual(len(null["cases"]), 16)

    def test_binary_diagnostic_replay_numbers_and_controls(self):
        diag = self.my["binary_diagnostics"]
        self.assertTrue(diag["rules_unchanged"])
        self.assertIn("post-hoc", diag["method"])
        self.assertIn("not adopted classifiers", diag["method"])
        self.assertIn("do not prove low false-flag rates on real variable stars", diag["method"])
        oe = diag["odd_even"]
        self.assertEqual(oe["condition"], "odd_even_sigma > 3.5 and odd_even_fraction > 0.15")
        self.assertEqual((oe["n"], oe["current_recovered"], oe["current_missed"], oe["diagnostic_flagged"]), (48, 31, 17, 48))
        self.assertEqual((oe["extra_over_current"], oe["caught_of_current_misses"]), (17, 17))
        self.assertAlmostEqual(oe["current_rate"], 31.0 / 48.0, places=12)
        self.assertAlmostEqual(oe["diagnostic_rate"], 1.0)
        self.assertEqual(oe["by_depth"], [
            {"depth_ppm": 3000.0, "n": 16, "current_recovered": 10, "diagnostic_flagged": 16},
            {"depth_ppm": 6000.0, "n": 16, "current_recovered": 10, "diagnostic_flagged": 16},
            {"depth_ppm": 12000.0, "n": 16, "current_recovered": 11, "diagnostic_flagged": 16},
        ])
        self.assertEqual(oe["controls"], {
            "other_binary_subtypes": ["secondary_eclipse", "v_shape"],
            "other_binary_n": 96, "other_binary_flags": 0,
            "planet_n": 48, "planet_flags": 0, "total_n": 144, "total_flags": 0,
        })
        v = diag["v_shape"]
        self.assertEqual(v["condition"], "ingress_frac > 0.38")
        self.assertEqual((v["n"], v["current_recovered"], v["current_missed"], v["diagnostic_flagged"]), (48, 22, 26, 48))
        self.assertEqual((v["extra_over_current"], v["caught_of_current_misses"]), (26, 26))
        self.assertAlmostEqual(v["current_rate"], 22.0 / 48.0, places=12)
        self.assertAlmostEqual(v["diagnostic_rate"], 1.0)
        self.assertEqual(v["by_depth"], [
            {"depth_ppm": 3000.0, "n": 16, "current_recovered": 0, "diagnostic_flagged": 16},
            {"depth_ppm": 6000.0, "n": 16, "current_recovered": 6, "diagnostic_flagged": 16},
            {"depth_ppm": 12000.0, "n": 16, "current_recovered": 16, "diagnostic_flagged": 16},
        ])
        self.assertEqual(v["controls"], {
            "other_binary_subtypes": ["secondary_eclipse", "odd_even"],
            "other_binary_n": 96, "other_binary_flags": 0,
            "planet_n": 48, "planet_flags": 0, "total_n": 144, "total_flags": 0,
        })

    def test_summary_and_methods_describe_multi_year_validation(self):
        compact = self.summary["validation"]["multi_year_injection"]
        self.assertEqual(len(compact["stars"]), 4)
        for kind in ("planet", "binary", "blend"):
            self.assertEqual(compact[kind]["summary"], self.my[kind]["summary"])
            self.assertIn("method", compact[kind])
        compact_pixel = compact["blend"]["pixel_check"]
        full_pixel = self.my["blend"]["pixel_check"]
        self.assertEqual(compact_pixel["summary"], full_pixel["summary"])
        self.assertEqual(compact_pixel["controls"], full_pixel["controls"])
        self.assertEqual(compact_pixel["n_cases"], 64)
        self.assertNotIn("cases", compact_pixel)
        self.assertEqual(compact_pixel["noisy_check"]["summary"], full_pixel["noisy_check"]["summary"])
        self.assertEqual(compact_pixel["noisy_check"]["controls"], full_pixel["noisy_check"]["controls"])
        self.assertEqual(compact_pixel["noisy_check"]["seed"], full_pixel["noisy_check"]["seed"])
        self.assertNotIn("cases", compact_pixel["noisy_check"])
        compact_real = compact_pixel["real_neighbor_check"]
        full_real = full_pixel["real_neighbor_check"]
        self.assertEqual(compact_real["summary"], full_real["summary"])
        self.assertEqual(compact_real["controls"], full_real["controls"])
        self.assertEqual(compact_real["flux_ratio"], full_real["flux_ratio"])
        self.assertEqual(compact_real["seed_offsets"], full_real["seed_offsets"])
        self.assertNotIn("cases", compact_real)
        self.assertEqual(compact_pixel["calibration"]["offset_snr"], full_pixel["calibration"]["offset_snr"])
        self.assertEqual(compact_pixel["calibration"]["caveat"], full_pixel["calibration"]["caveat"])
        self.assertNotIn("cases", compact_pixel["calibration"]["null"])
        self.assertEqual(compact_pixel["calibration"]["null"]["n"], 16)
        self.assertEqual(compact["blind_discovery"]["summary"], self.my["blind_discovery"]["summary"])
        self.assertEqual(compact["blind_discovery"]["n_cases"], 12)
        self.assertNotIn("cases", compact["blind_discovery"])
        compact_global = compact["global_blind"]
        full_global = self.my["global_blind"]
        self.assertEqual(compact_global["summary"], full_global["summary"])
        self.assertEqual(compact_global["grid"], full_global["grid"])
        self.assertEqual(compact_global["n_cases"], 16)
        self.assertNotIn("cases", compact_global)
        compact_null = compact["null_period_search"]
        full_null = self.my["null_period_search"]
        for grid_key in ("survey_grid", "global_multi_year_grid"):
            for field in ("grid", "thresholds", "top_snr_min", "top_snr_median", "top_snr_max",
                          "n_curves", "n_stars", "runtime_s"):
                self.assertEqual(compact_null[grid_key][field], full_null[grid_key][field])
        self.assertEqual(compact_null["survey_grid"]["thresholds"], full_null["survey_grid"]["thresholds"])
        self.assertEqual(compact_null["global_multi_year_grid"]["thresholds"], full_null["global_multi_year_grid"]["thresholds"])
        self.assertNotIn("cases", compact_null["survey_grid"])
        self.assertNotIn("cases", compact_null["global_multi_year_grid"])
        self.assertEqual(compact["binary_diagnostics"], self.my["binary_diagnostics"])
        methods = " ".join(self.summary["methods"])
        self.assertIn("Multi-year injection-recovery uses four quiet weak-signal stars", methods)
        self.assertIn("eclipsing-binary false positives at 3000, 6000 and 12000 ppm", methods)
        self.assertIn("blend false positives at 3000, 6000, 12000 and 24000 ppm", methods)
        self.assertIn("known injected ephemeris", methods)
        self.assertIn("the main 256-case block does not rerun period discovery", methods)
        self.assertIn("observed depth x 3 px", methods)
        self.assertIn("pixel-level difference-image channel on real TPF pixels", methods)
        self.assertIn("64/64 (100.0% truncated) off-target", methods)
        self.assertIn("30/64 (46.8% truncated)", methods)
        self.assertIn("flagged 0/48 on-target planet controls off-target", methods)
        self.assertIn("no extra neighbour photon noise", methods)
        self.assertIn("A separate blind period-discovery subset (12 cases at 600 ppm in bins 3-5 d, 5-10 d, 10-20 d; 4 stars)", methods)
        self.assertIn("12/12 (100.0% truncated) recover the injected period within 2%", methods)
        self.assertIn("known-ephemeris label recovery 11/12 (91.6% truncated)", methods)
        self.assertIn("A noisy repeat adds independent Gaussian shot noise", methods)
        self.assertIn("A real-neighbour repeat adds a continuous source PSF at 2 x the target aperture flux", methods)
        self.assertIn("own out-of-transit flux and shot noise", methods)
        self.assertIn("The neighbour PSF is still a shifted target PSF and the flux ratio is assumed", methods)
        self.assertIn("A separate full multi-year global blind BLS subset covers all four period bins including 20-40 d", methods)
        self.assertIn("A separate full-grid null period-search calibration runs the real BLS search on unmodified curves", methods)
        self.assertIn("base seed 20261230 with per-case offsets", methods)
        self.assertIn("64/64 (100.0% truncated) off-target, with noisy on-target controls flagged off-target 0/48 and detected 48/48 (100.0% truncated)", methods)
        self.assertIn("Offset-SNR calibration against nominal 3 px", methods)
        self.assertIn("2.8565 px (bias -0.1435 px; formal offset error median 0.003 px)", methods)
        self.assertIn("offset SNR median 867.0 but pull within 2 sigma 0/64 (0.0% truncated)", methods)
        self.assertIn("Null calibration (no injection, 16 fixed ephemerides)", methods)
        self.assertIn("0/16 flagged off-target (0.0% truncated)", methods)
        self.assertIn("Binary diagnostic replay (flags and labels unchanged)", methods)
        self.assertIn("odd/even 31/48 (64.5% truncated) -> 48/48 (100.0% truncated)", methods)
        self.assertIn("V-shape 22/48 (45.8% truncated) -> 48/48 (100.0% truncated)", methods)
        self.assertIn("0/144 controls flagged", methods)
        caveats = " ".join(self.summary["caveats"])
        self.assertIn("Multi-year injection tests inject known ephemerides", caveats)
        self.assertIn("the main 256-case block does not rerun period discovery", caveats)
        self.assertIn("Blind period discovery on a 12-case subset at 600 ppm", caveats)
        self.assertIn("12/12 (100.0% truncated)", caveats)
        self.assertIn("known-ephemeris label recovery 11/12 (91.6% truncated)", caveats)
        self.assertIn("A noisy repeat adds independent Gaussian shot noise", caveats)
        self.assertIn("base seed 20261230 with per-case offsets", caveats)
        self.assertIn("64/64 (100.0% truncated) off-target", caveats)
        self.assertIn("bias -0.1435 px", caveats)
        self.assertIn("pull within 2 sigma 0/64 (0.0% truncated)", caveats)
        self.assertIn("Null calibration (no injection, 16 fixed ephemerides) flags 0/16 off-target", caveats)
        self.assertIn("is separate from the full-grid period-search calibration", caveats)
        self.assertIn("A real-neighbour repeat adds a continuous source PSF at 2 x the target aperture flux", caveats)
        self.assertIn("A coarse full multi-year global blind BLS grid covers 0.5-40 d including 20-40 d", caveats)
        self.assertIn("Full-grid null period-search calibration (no injection) gives false-alarm rates", caveats)
        self.assertIn("this is not the full 356-star survey", caveats)
        self.assertIn("cannot be separated from algorithmic false alarms", caveats)
        self.assertIn("Binary diagnostic replay (labels and rules unchanged)", caveats)
        self.assertIn("odd/even flags 48/48 (100.0% truncated) vs 31/48 current", caveats)
        self.assertIn("V-shape flags 48/48 (100.0% truncated) vs 22/48 current", caveats)
        self.assertIn("not adopted classifiers or confirmation rules", caveats)
        self.assertIn("do not prove low false-flag rates on real variable stars", caveats)
        self.assertIn("0.02 px", caveats)
        self.assertIn("3000-6000 ppm", caveats)
        self.assertIn("0.009-0.018 px", caveats)
        self.assertIn("64/64 off-target", caveats)
        self.assertIn("0/48 on-target planet controls", caveats)
        self.assertIn("synthetic-neighbour test", caveats)
        self.assertIn("Odd/even and V-shape binary recovery is low", caveats)
        self.assertIn("31/48 (64.5%, truncated)", caveats)
        self.assertIn("22/48 (45.8%)", caveats)
        self.assertIn("dedicated single-transit search", caveats)
        self.assertIn("all 356 survey stars", caveats)
        self.assertIn("193 unflagged with Sectors 108-109 downloaded", caveats)
        self.assertIn("1.6% at 300 ppm", caveats)
        self.assertIn("13.3% at 600 ppm", caveats)
        self.assertIn("44.1% at 1200 ppm", caveats)
        self.assertIn("58.3% at 2400 ppm", caveats)
        self.assertIn("25 coincident background events excluded", caveats)
        self.assertIn("53 background sites counted before detection cuts", caveats)

    def test_dashboard_copy_states_known_ephemeris_and_shows_false_positive_rates(self):
        root = pathlib.Path(__file__).resolve().parents[1]
        comp = " ".join((root / "web/components/MultiYearValidation.tsx").read_text().split())
        home = " ".join((root / "web/app/page.tsx").read_text().split())
        methods_page = " ".join((root / "web/app/methods/page.tsx").read_text().split())
        self.assertIn("known injected ephemeris", comp)
        self.assertIn("All 256 main multi-year cases are vetted and classified at the known injected ephemeris", comp)
        self.assertIn("12-case subset (600 ppm, 3-20 d bins) checks blind period discovery", comp)
        self.assertNotIn("extended-baseline period refinement is not tested here", comp)
        self.assertIn("Not planet", comp)
        self.assertIn("Final labels:", comp)
        self.assertIn("not-labelled-planet and detected rates", comp)
        self.assertNotIn("Period refinement and blind discovery are covered by the single-sector test", comp)
        self.assertIn("known injected ephemeris", home)
        self.assertIn("12-case blind subset at 600 ppm in 3-20 d tests period discovery", home)
        self.assertIn("not-labelled-planet rate, the detected rate and the final label counts", home)
        self.assertIn("pixel-level difference-image rate on real TPF pixels sits next to the old centroid rate", home)
        self.assertIn("noisy shot-noise repeat, a real-neighbour source repeat with its own out-of-transit flux and shot noise", home)
        self.assertIn("16-case coarse full multi-year global BLS grid covers 0.5-40 d including 20-40 d", home)
        self.assertIn("full-grid null period search runs the real search on 48 unmodified weak-signal survey curves", home)
        self.assertIn("Binary diagnostics replay alternate odd/even and V-shape conditions", home)
        self.assertIn("A 12-case subset (600 ppm, 3-20 d bins) searches blindly", methods_page)
        self.assertIn("16-case coarse full multi-year global BLS grid covers 0.5-40 d including the 20-40 d bin", methods_page)
        self.assertIn("full-resolution factor-2 multi-year global BLS grid is not run", methods_page)
        self.assertIn("repeats it with injected-component shot noise and with a continuous real-neighbour source", methods_page)
        self.assertIn("Full multi-year global blind BLS (0.5-40 d)", comp)
        self.assertIn("Full-grid null period search", comp)
        self.assertIn("Idealized, noisy and real-neighbour repeats (same cases)", comp)
        self.assertIn("Real-neighbour repeat", comp)
        self.assertIn("factor-200 grid is about 100x coarser", comp)
        self.assertIn("own out-of-transit flux", comp)
        self.assertIn("Binary diagnostics replay alternate odd/even and V-shape conditions", methods_page)
        self.assertIn("final label counts", methods_page)
        self.assertIn("pixel-level difference-image channel on a 64-case single-sector TPF subset", methods_page)
        self.assertIn("The centroid rate is kept for comparison", methods_page)
        self.assertIn("Pixel-level difference-image channel (same cases)", comp)
        self.assertIn("Pixel difference image", comp)
        self.assertIn("On-target planet controls:", comp)
        self.assertIn("Idealized, noisy and real-neighbour repeats (same cases)", comp)
        self.assertIn("Offset-SNR and null calibration", comp)
        self.assertIn("Binary diagnostic replay (rules unchanged)", comp)
        self.assertIn("Blind period discovery subset", comp)
        self.assertIn("Percentages are truncated, never rounded up", comp)
        self.assertIn("Math.floor(rate * 100)", comp)
        self.assertNotIn("Math.round(rate * 100)", comp)
        self.assertIn("Pixel subset status", comp)
        self.assertIn("Rates cover only the cases with a loaded TPF", comp)
        self.assertIn("Rates are not available", comp)

    def test_multi_year_tables_fit_phone_width(self):
        root = pathlib.Path(__file__).resolve().parents[1]
        raw = (root / "web/components/MultiYearValidation.tsx").read_text()
        comp = " ".join(raw.split())
        self.assertNotIn("min-w-[330px]", raw)
        self.assertNotIn("overflow-x-auto", raw)
        self.assertIn("w-full border-collapse text-left text-[10px] sm:text-xs", comp)
        self.assertIn("hidden px-1 py-1.5 text-right font-semibold sm:table-cell", comp)
        self.assertIn("block text-[10px] text-mist-500 sm:inline", comp)
        self.assertIn("min-w-0 rounded-xl border hairline", comp)
        methods_raw = (root / "web/app/methods/page.tsx").read_text()
        limits_start = methods_raw.index('id="limits"')
        limits_end = methods_raw.index("Classification rules", limits_start)
        limits = " ".join(methods_raw[limits_start:limits_end].split())
        self.assertIn("grid gap-4 lg:grid-cols-3", limits)
        self.assertIn("panel min-w-0 rounded-2xl p-5", limits)

    def test_validation_rates_are_truncated_not_rounded_up(self):
        root = pathlib.Path(__file__).resolve().parents[1]
        docs = " ".join((root / "docs/METHODS.md").read_text().split())
        readme = " ".join((root / "README.md").read_text().split())
        for bad in ("89.6%", "81.3%", "93.8%", "64.6%", "54.2%", "66.7%", "30/64 (46.9%)",
                    "43.8–50.0%", "88.9%", "77.8%", "11/120 (9.2%)", "56/120 (46.7%)",
                    "9.2% at 600 ppm", "46.7% at 2400 ppm", "9.2%", "46.7%", "91.7%", "91.6%)",
                    "13.4%", "40.9%", "55.9%", "1.7% at 300 ppm"):
            self.assertNotIn(bad, docs)
            self.assertNotIn(bad, readme)
        self.assertIn("Percentages in this section are truncated, never rounded up", docs)
        self.assertIn("43/48 (89.5%) recovered", docs)
        self.assertIn("30/64 (46.8%) recovered", docs)
        self.assertIn("31/48 (64.5%", docs)
        self.assertIn("2/120 (1.6%)", docs)
        self.assertIn("16/120 (13.3%)", docs)
        self.assertIn("53/120 (44.1%)", docs)
        self.assertIn("70/120 (58.3%)", docs)
        self.assertIn("12/12 (100.0%) recovered within 2%", docs)
        self.assertIn("known-ephemeris label recovery 11/12 (91.6%,", docs)
        self.assertIn("pull within 2σ 0/64 (0.0%)", docs)
        self.assertIn("pull within 2σ 23/48 (47.9%, truncated)", docs)
        self.assertIn("43/48 (89.5%) labelled planet candidate", readme)
        self.assertIn("30/64 (46.8%) labelled blend", readme)
        self.assertIn("2 / 120 (1.6%)", readme)
        self.assertIn("16 / 120 (13.3%)", readme)
        self.assertIn("53 / 120 (44.1%)", readme)
        self.assertIn("70 / 120 (58.3%)", readme)
        self.assertIn("12/12 (100.0%) recovered within 2%", readme)
        self.assertIn("known-ephemeris label recovery 11/12 (91.6%, truncated)", readme)
        self.assertIn("Noisy repeat 64/64 (100.0%) off-target", readme)
        self.assertIn("pull within 2σ 0/64 (0.0%)", readme)
        self.assertIn("Percentages on validation rates are truncated, never rounded up", readme)
        methods_raw = (root / "web/app/methods/page.tsx").read_text()
        home_raw = (root / "web/app/page.tsx").read_text()
        self.assertNotIn("Math.round(row.rate", methods_raw)
        self.assertNotIn("Math.round((row.rate", methods_raw)
        self.assertNotIn("Math.round((row.rate", home_raw)
        self.assertNotIn("row.rate * 100).toFixed", home_raw)
        self.assertIn("function floorPct(", methods_raw)
        self.assertIn("function floorPct(", home_raw)
        self.assertIn("floorPct(row.rate, 1)", home_raw)
        self.assertIn("Math.floor(rate * 100 * scale)", methods_raw)

    def test_methods_and_docs_state_limits_plainly(self):
        root = pathlib.Path(__file__).resolve().parents[1]
        docs = " ".join((root / "docs/METHODS.md").read_text().split())
        methods_page = " ".join((root / "web/app/methods/page.tsx").read_text().split())
        home = " ".join((root / "web/app/page.tsx").read_text().split())
        self.assertIn("## 9. Limits at a glance", (root / "docs/METHODS.md").read_text())
        self.assertIn('id="limits"', methods_page)
        self.assertIn('href="#limits"', methods_page)
        for text, name in ((docs, "docs"), (methods_page, "methods page")):
            self.assertIn("Limits at a glance", text, name)
            self.assertIn("Shallow blends (3000-6000 ppm)", text, name)
            self.assertIn("0.02 px centroid threshold", text, name)
            self.assertIn("odd/even and v-shape recovery is low", text.lower(), name)
            self.assertIn("known ephemeris, not period discovery", text.lower(), name)
            self.assertIn("12/12 (100.0%)", text, name)
            self.assertIn("11/12 (91.6%, truncated)", text, name)
            self.assertIn("full multi-year global BLS", text, name)
            self.assertIn("synthetic-neighbour test", text, name)
        self.assertIn("0/32", docs)
        self.assertIn("64/64", docs)
        self.assertIn("0/16 off-target", docs)
        self.assertIn("bias −0.1435 px", docs)
        self.assertIn("pull within 2σ 0/64", docs)
        self.assertIn("31/48 (64.5%, truncated)", docs)
        self.assertIn("22/48 (45.8%)", docs)
        self.assertIn("0/16 at 3000 ppm and 6/16 at 6000 ppm", docs)
        self.assertIn("48/48 vs 22/48 current", docs)
        self.assertIn("0/144 injected controls", docs)
        self.assertIn("not adopted classifiers or confirmation rules", docs)
        self.assertIn("the noisy shot-noise repeat also gives 64/64", docs)
        self.assertIn("0/48 on-target controls flagged off-target and 48/48 detected", docs)
        self.assertIn("shallow blends (3000-6000 ppm) fall below the 0.02 px centroid threshold", home)
        self.assertIn("odd/even and V-shape recovery is low", home)
        self.assertIn("main multi-year cases use a known ephemeris", home)
        self.assertIn("12-case blind subset", home)
        self.assertIn("Binary diagnostics replay alternate odd/even and V-shape conditions", home)
        self.assertIn('href="/methods#limits"', home)
        self.assertIn("Limits at a glance", home)


class TestDossiers(unittest.TestCase):
    """Unit tests for the planet-candidate follow-up dossiers."""

    FIXED_START = "2026-12-30T00:00:00Z"

    def _planet_record(self, tic=999001, oid="OSO-901", period=17.0, t0=1449.9, **overrides):
        rec = {
            "id": oid, "tic": tic, "label": "planet_candidate", "confidence": "strong",
            "status": "ok", "ra": 69.5, "dec": -22.9,
            "stellar": {"ra": 69.5, "dec": -22.9, "tmag": 9.2, "teff": 6117.0,
                        "logg": 4.345, "radius_rsun": 1.195},
            "signal": {"period_days": period, "t0": t0, "duration_hours": 4.896,
                       "depth_ppm": 724.0, "depth_err_ppm": 73.0, "snr": 10.6,
                       "n_transits": 3, "odd_even_sigma": 2.38},
            "planet_if_on_target": {"radius_rearth": 3.51, "radius_rjup": 0.313},
            "centroid": {"dx": 0.0, "dy": -0.001, "significance": 3.7},
            "secondary": {"snr_half": -0.03},
            "sectors_used": [5, 108, 109], "baseline_days": 2907.2,
            "flags": [{"code": "high_ruwe", "severity": "warning", "detail": "stub"}],
            "known": {
                "gaia_neighbors": {
                    "target": {"source_id": 123, "ruwe": 3.3, "parallax_mas": 8.0},
                    "neighbors": [], "crowding_ratio_21": 0.0, "close_neighbor_risk": False,
                },
                "vsx": [], "asassn": [],
            },
            "extension": {"refined": {"period_days": period, "t0": t0,
                                       "duration_hours": 4.896, "n_transits": 3}},
        }
        rec.update(overrides)
        return rec

    def test_star_mass_and_rv_amplitudes(self):
        mass = dossiers.star_mass_msun(4.34522009, 1.19544005)
        self.assertAlmostEqual(mass, 1.155, delta=0.02)
        self.assertAlmostEqual(dossiers.star_mass_msun(4.4377, 1.0), 1.0, delta=0.01)
        self.assertIsNone(dossiers.star_mass_msun(None, 1.0))
        self.assertIsNone(dossiers.star_mass_msun(4.4, 0.0))
        self.assertIsNone(dossiers.star_mass_msun(9.0, 1.0))
        amps = dossiers.rv_amplitudes(365.25, 1.0)
        self.assertAlmostEqual(amps["k_ms_1_mjup"], 28.43, delta=0.02)
        self.assertAlmostEqual(amps["k_ms_10_mearth"], 28.4329 * 10.0 / 317.83, delta=0.01)
        self.assertAlmostEqual(amps["k_ms_1_mearth"] * 10.0, amps["k_ms_10_mearth"], places=9)
        self.assertGreater(dossiers.rv_amplitudes(0.5418, 1.03)["k_ms_1_mjup"], 200.0)
        self.assertEqual(dossiers.rv_amplitudes(10.0, None),
                         {"k_ms_1_mearth": None, "k_ms_10_mearth": None, "k_ms_1_mjup": None})
        expected = math.ceil(2.0 * (5.0 * 1.5 / 2.0) ** 2)
        self.assertEqual(dossiers.rv_epochs(2.0), expected)
        self.assertEqual(dossiers.rv_epochs(25.0), 1)
        self.assertIsNone(dossiers.rv_epochs(0.0))
        self.assertIsNone(dossiers.rv_epochs(None))

    def test_compute_visibility_criteria_and_listing(self):
        period, t0 = 17.09323352177489, 1449.9243481006383
        vis = dossiers.compute_visibility(69.5059, -22.9216, period, t0, 4.896,
                                          start_utc=self.FIXED_START)
        self.assertEqual(vis["n_predicted_in_window"], 22)
        self.assertGreaterEqual(vis["n_observable_in_window"], 1)
        self.assertLessEqual(vis["n_observable_in_window"], vis["n_predicted_in_window"])
        self.assertLessEqual(len(vis["next_observable"]), dossiers.MAX_TRANSITS_LISTED)
        self.assertGreaterEqual(len(vis["next_observable"]), 1)
        self.assertEqual(len(vis["next_observable"]),
                         min(vis["n_observable_in_window"], dossiers.MAX_TRANSITS_LISTED))
        self.assertEqual(len(vis["sites"]), len(dossiers.SITES))
        times = [t["mid_utc"] for t in vis["next_observable"]]
        self.assertEqual(times, sorted(times))
        first = vis["next_observable"][0]
        self.assertEqual(first["epoch"], 173)
        self.assertTrue(first["mid_utc"].startswith("2027-01-01T13:16"))
        self.assertEqual(first["best_site_id"], "siding_spring")
        self.assertEqual(vis["best_site"]["id"], "siding_spring")
        self.assertEqual(vis["next_transit"]["epoch"], 173)
        self.assertTrue(vis["next_transit"]["observable"])
        # The listed transit time must match t0 + epoch * P and lie inside the window.
        expected = Time(t0 + 2457000.0, format="jd", scale="tdb") + (first["epoch"] * period) * u.day
        self.assertLess(abs(Time(first["mid_utc"]).jd - expected.utc.jd) * 86400.0, 1.5)
        for tr in vis["next_observable"]:
            self.assertGreater(tr["n_sites"], 0)
            self.assertEqual(tr["n_sites"], len(tr["sites"]))
            self.assertEqual(tr["best_altitude_deg"], tr["sites"][0]["altitude_deg"])
            self.assertLessEqual(tr["start_utc"], tr["mid_utc"])
            self.assertLessEqual(tr["mid_utc"], tr["end_utc"])
            self.assertGreaterEqual(tr["mid_utc"], self.FIXED_START)
            self.assertLess(tr["mid_utc"], "2027-12-30T00:00:00Z")
            for site in tr["sites"]:
                self.assertGreaterEqual(site["altitude_deg"], dossiers.MIN_TARGET_ALTITUDE_DEG)
                self.assertLessEqual(site["sun_altitude_deg"], dossiers.MAX_SUN_ALTITUDE_DEG)
                self.assertGreaterEqual(site["airmass"], 1.0)
        for row in vis["sites"]:
            self.assertGreaterEqual(row["n_observable"], 0)
            self.assertLessEqual(row["n_observable"], vis["n_predicted_in_window"])
            if row["n_observable"]:
                self.assertIsNotNone(row["next_observable_utc"])
                self.assertGreaterEqual(row["max_altitude_deg"], dossiers.MIN_TARGET_ALTITUDE_DEG)
            else:
                self.assertIsNone(row["next_observable_utc"])
            self.assertGreaterEqual(row["next_observable_utc"] or self.FIXED_START, self.FIXED_START)
        self.assertEqual(vis["n_sites_observable"], sum(1 for s in vis["sites"] if s["n_observable"] > 0))
        # A short window with no predicted transit returns empty lists.
        none = dossiers.compute_visibility(69.5, -22.9, 17.0932, 1449.924, 4.9,
                                           start_utc="2027-01-05T00:00:00Z", window_days=2.0)
        self.assertEqual(none["n_predicted_in_window"], 0)
        self.assertEqual(none["n_observable_in_window"], 0)
        self.assertEqual(none["next_observable"], [])
        self.assertIsNone(none["next_transit"])
        self.assertIsNone(none["best_site"])
        # A short period lists at most max_listed observable transits.
        many = dossiers.compute_visibility(69.5, -22.9, 0.7, 1449.9, 2.0,
                                           start_utc=self.FIXED_START, window_days=30.0, max_listed=3)
        self.assertGreater(many["n_predicted_in_window"], 40)
        self.assertEqual(len(many["next_observable"]), 3)
        # Invalid inputs raise clear errors.
        with self.assertRaises(ValueError):
            dossiers.compute_visibility(None, -20.0, 10.0, 1400.0, 3.0)
        with self.assertRaises(ValueError):
            dossiers.compute_visibility(10.0, -20.0, 0.0, 1400.0, 3.0)
        with self.assertRaises(ValueError):
            dossiers.compute_visibility(10.0, -20.0, 10.0, 1400.0, 3.0, start_utc="not-a-date")

    def test_imaging_and_build_dossier_notes(self):
        rec = self._planet_record()
        px = {"verdict": "inconclusive", "amplitude_ppm": 600.0, "amplitude_err_ppm": 400.0,
              "flags": [{"code": "low_pixel_snr"}]}
        d = dossiers.build_dossier(rec, px, start_utc=self.FIXED_START)
        self.assertTrue(d["not_confirmed"])
        self.assertEqual((d["id"], d["tic"], d["label"]), ("OSO-901", 999001, "planet_candidate"))
        self.assertAlmostEqual(d["stellar_mass_msun"], 1.155, delta=0.02)
        self.assertEqual(d["radius_rearth"], 3.51)
        self.assertGreater(d["rv"]["k_ms_10_mearth"], 0)
        self.assertEqual(d["rv"]["n_epochs_5sigma"],
                         math.ceil(2.0 * (5.0 * 1.5 / d["rv"]["k_ms_10_mearth"]) ** 2))
        self.assertIn("1.5 m/s per-epoch precision", d["rv"]["needed"])
        self.assertIn("10 M⊕", d["rv"]["needed"])
        self.assertIn("5σ", d["rv"]["needed"])
        self.assertIn("high-resolution", d["imaging"]["needed"].lower())
        self.assertIn("Gaia RUWE is 3.30", d["imaging"]["needed"])
        self.assertIn("inconclusive", d["imaging"]["needed"])
        self.assertIn("high_ruwe", d["imaging"]["findings"])
        self.assertIn("pixel_check_inconclusive", d["imaging"]["findings"])
        self.assertEqual(d["signal_quality"]["pixel_verdict"], "inconclusive")
        self.assertEqual(d["ephemeris"]["n_transits_observed"], 3)
        self.assertEqual(len(d["transits"]["next_observable"]), dossiers.MAX_TRANSITS_LISTED)
        # Neighbour and VSX details appear in the imaging work text.
        rec2 = self._planet_record(oid="OSO-902")
        rec2["flags"] = []
        rec2["known"] = {
            "gaia_neighbors": {
                "target": {"source_id": 1, "ruwe": 1.0, "parallax_mas": 10.0},
                "neighbors": [
                    {"source_id": 2, "separation_arcsec": 8.0, "g_mag": 14.0, "delta_g": 2.5},
                    {"source_id": 3, "separation_arcsec": 30.0, "g_mag": 19.0, "delta_g": 8.0},
                ],
                "crowding_ratio_21": 0.1, "close_neighbor_risk": False,
            },
            "vsx": [{"name": "Gaia DR3 2", "type": "ROT", "period_days": 0.79,
                     "separation_arcsec": 11.0}],
            "asassn": [],
        }
        d2 = dossiers.build_dossier(rec2, {"verdict": "on_target"}, start_utc=self.FIXED_START)
        self.assertEqual(d2["imaging"]["n_neighbors_within_pixel"], 1)
        self.assertFalse(d2["imaging"]["high_ruwe"])
        self.assertIn("bright_neighbor_inside_pixel", d2["imaging"]["findings"])
        self.assertIn("vsx_neighbor_inside_pixel", d2["imaging"]["findings"])
        self.assertIn("8.0 arcsec", d2["imaging"]["needed"])
        self.assertIn("0.7900 d", d2["imaging"]["needed"])
        self.assertIn("on the target", d2["imaging"]["needed"])
        self.assertEqual(d2["distance_pc"], 100.0)
        # Missing mass gives honest text and no crash.
        rec3 = self._planet_record(oid="OSO-903")
        rec3["stellar"] = {"ra": 69.5, "dec": -22.9, "logg": None, "radius_rsun": None}
        d3 = dossiers.build_dossier(rec3, None, start_utc=self.FIXED_START)
        self.assertIsNone(d3["rv"]["stellar_mass_msun"])
        self.assertIsNone(d3["rv"]["n_epochs_5sigma"])
        self.assertIn("could not be derived", d3["rv"]["needed"])
        self.assertIsNone(d3["signal_quality"]["pixel_verdict"])
        # A missing refined duration falls back to the signal duration.
        fallback = self._planet_record(oid="OSO-905")
        fallback["extension"]["refined"]["duration_hours"] = None
        d4 = dossiers.build_dossier(fallback, None, start_utc=self.FIXED_START)
        self.assertEqual(d4["ephemeris"]["duration_hours"], 4.896)
        # Missing ephemeris raises a clear error.
        bad = self._planet_record(oid="OSO-904")
        bad["signal"] = {"period_days": None, "t0": None}
        with self.assertRaises(ValueError):
            dossiers.build_dossier(bad, None, start_utc=self.FIXED_START)

    def test_cli_dossier_limit_and_canonical_copies(self):
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            results_dir, web_dir = root / "results", root / "web"
            results_dir.mkdir()
            web_dir.mkdir()
            recs = [self._planet_record(tic=999001, oid="OSO-901"),
                    self._planet_record(tic=999002, oid="OSO-902", period=20.0, t0=1450.0)]
            (results_dir / "vetted_raw.json").write_text(json.dumps(recs))
            (results_dir / "pixel_check.json").write_text(json.dumps(
                {"candidates": [{"id": "OSO-901", "verdict": "on_target"}]}))
            (web_dir / "pixel_check.json").write_text((results_dir / "pixel_check.json").read_text())
            with mock.patch.object(config, "RESULTS_DIR", results_dir), \
                 mock.patch.object(config, "WEB_DATA_DIR", web_dir):
                # A limited run writes only its own file.
                self.assertEqual(cli.main(["dossier", "--limit", "1", "--start", self.FIXED_START]), 0)
                limit_path = results_dir / "dossiers.limit1.json"
                self.assertTrue(limit_path.exists())
                self.assertFalse((results_dir / "dossiers.json").exists())
                self.assertFalse((web_dir / "dossiers.json").exists())
                limited = json.loads(limit_path.read_text())
                self.assertEqual(limited["counts"]["n_candidates"], 1)
                self.assertEqual(limited["dossiers"][0]["id"], "OSO-901")
                # Full run writes both canonical copies.
                self.assertEqual(cli.main(["dossier", "--start", self.FIXED_START]), 0)
                path = results_dir / "dossiers.json"
                payload = json.loads(path.read_text())
                self.assertEqual(json.loads((web_dir / "dossiers.json").read_text()), payload)
                self.assertEqual(payload["planning"]["start_utc"], self.FIXED_START)
                self.assertEqual(payload["planning"]["end_utc"], "2027-12-30T00:00:00Z")
                self.assertEqual(payload["counts"]["n_candidates"], 2)
                self.assertEqual([d["id"] for d in payload["dossiers"]], ["OSO-901", "OSO-902"])
                self.assertEqual(len(payload["sites"]), 9)
                self.assertEqual(payload["method"], dossiers.METHOD)
                self.assertEqual(payload["settings"], dossiers._settings())
                self.assertIn("no candidate is a confirmed planet", " ".join(payload["notes"]))
                self.assertEqual(payload["dossiers"][0]["signal_quality"]["pixel_verdict"], "on_target")
                # An invalid start time or missing input exits cleanly.
                with self.assertRaises(SystemExit) as ctx:
                    cli.main(["dossier", "--start", "bad-date"])
                self.assertIn("Invalid UTC start time", str(ctx.exception))
                (results_dir / "vetted_raw.json").unlink()
                with self.assertRaises(SystemExit) as ctx:
                    cli.main(["dossier"])
                self.assertIn("No vetted results found", str(ctx.exception))


class TestAliasSearchWebData(unittest.TestCase):
    """Repo-level checks that the dashboard alias-search payload is current and complete."""

    @classmethod
    def setUpClass(cls):
        cls.results = json.loads((config.RESULTS_DIR / "aliassearch.json").read_text())
        cls.web = json.loads((config.WEB_DATA_DIR / "aliassearch.json").read_text())
        cls.payload = cls.web

    def test_web_payload_matches_results_and_counts(self):
        p = self.payload
        self.assertEqual(self.results, self.web)
        self.assertEqual(p["method"], aliassearch.METHOD)
        counts, scope, stars = p["counts"], p["scope"], p["stars"]
        self.assertEqual(len(stars), 29)
        self.assertEqual(scope["n_stars"], 29)
        self.assertEqual(counts["n_stars"], 29)
        self.assertEqual(scope["target_label"], "inconsistent_signal")
        self.assertEqual(scope["n_sectors_searched"], sum(s["n_sectors"] for s in stars))
        self.assertEqual(counts["n_sectors_searched"], scope["n_sectors_searched"])
        self.assertEqual(scope["n_sectors_searched"], 147)
        self.assertEqual(scope["n_cadences"], sum(s["n_points"] for s in stars))
        self.assertEqual(counts["n_cadences"], scope["n_cadences"])
        self.assertEqual(scope["n_cadences"], 2256953)
        self.assertEqual(scope["sectors"], sorted({sec for s in stars for sec in s["sectors"]}))
        self.assertEqual(scope["sectors"], [4, 5, 6, 7, 8, 31, 32, 33, 34, 61, 87, 88, 98, 106, 107, 108, 109])
        self.assertLess(scope["baseline_min_days"], scope["baseline_max_days"])
        self.assertGreaterEqual(scope["baseline_max_years"], 7.9)
        self.assertGreater(scope["search_runtime_s"], 0)
        self.assertEqual(counts["n_candidates_tested"], sum(s["period_search"]["n_candidates"] for s in stars))
        self.assertEqual(counts["n_candidates_tested"], 3458)
        self.assertEqual(counts["n_original_ephemeris_candidates"],
                         sum(s["period_search"]["n_original_ephemeris"] for s in stars))
        self.assertEqual(counts["n_resolved_period"], len(counts["resolved_period_ids"]))
        self.assertEqual(counts["n_resolved_variability"], len(counts["resolved_variability_ids"]))
        self.assertEqual(counts["n_unresolved"], len(counts["unresolved_ids"]))
        self.assertEqual(counts["n_resolved_total"],
                         counts["n_resolved_period"] + counts["n_resolved_variability"])
        self.assertEqual(counts["n_resolved_total"] + counts["n_unresolved"], len(stars))
        self.assertEqual(counts["n_stars_with_consistent_period"], counts["n_resolved_period"])
        self.assertEqual(counts["n_resolved_period"], 0)
        self.assertEqual(counts["resolved_period_ids"], [])
        self.assertEqual(counts["n_resolved_variability"], 12)
        self.assertEqual(counts["n_unresolved"], 17)
        self.assertEqual(
            sorted(counts["resolved_period_ids"] + counts["resolved_variability_ids"] + counts["unresolved_ids"]),
            sorted(s["id"] for s in stars),
        )
        self.assertEqual(set(counts["resolved_variability_ids"]), {
            "OSO-039", "OSO-040", "OSO-043", "OSO-044", "OSO-045", "OSO-049",
            "OSO-051", "OSO-055", "OSO-058", "OSO-060", "OSO-061", "OSO-062",
        })
        self.assertEqual(set(counts["unresolved_ids"]), {
            "OSO-041", "OSO-042", "OSO-046", "OSO-047", "OSO-048", "OSO-050", "OSO-052", "OSO-053",
            "OSO-054", "OSO-056", "OSO-057", "OSO-059", "OSO-063", "OSO-064", "OSO-065", "OSO-066",
            "OSO-067",
        })
        self.assertEqual(counts["outcome_counts"], {"resolved_variability": 12, "unresolved": 17})
        self.assertEqual(counts["resolution_by_type"], {"stellar_variability": 12})
        self.assertEqual(counts["variability_relation_counts"], {
            "half_period_alias": 4, "harmonic_2x": 2, "harmonic_3x": 2, "same_period": 5, "unrelated": 16,
        })
        aggregate = Counter()
        for s in stars:
            for reason, number in s["period_search"]["rejection_counts"].items():
                aggregate[reason] += number
        self.assertEqual(dict(aggregate), counts["candidate_rejection_counts"])
        self.assertGreaterEqual(counts["candidate_rejection_counts"]["off_phase_dips"], 1)
        self.assertGreaterEqual(counts["candidate_rejection_counts"]["original_dips_unexplained"], 1)
        self.assertGreaterEqual(counts["candidate_rejection_counts"]["matches_original_ephemeris"], 1)

        settings = p["settings"]
        self.assertEqual(settings["target_label"], "inconsistent_signal")
        self.assertEqual(settings["bin_minutes"], aliassearch.BIN_MINUTES)
        self.assertEqual(settings["var_bin_minutes"], aliassearch.VAR_BIN_MINUTES)
        self.assertEqual(settings["ls_pmin_days"], aliassearch.LS_PMIN_DAYS)
        self.assertEqual(settings["ls_pmax_days"], aliassearch.LS_PMAX_DAYS)
        self.assertEqual(settings["harmonics"], aliassearch.HARMONICS)
        self.assertEqual(settings["window_alias_periods_days"], list(aliassearch.WINDOW_ALIAS_PERIODS_DAYS))
        self.assertEqual(settings["min_depth_snr"], aliassearch.MIN_DEPTH_SNR)
        self.assertEqual(settings["min_detected_fraction"], aliassearch.MIN_DETECTED_FRACTION)
        self.assertEqual(settings["off_phase_min_snr"], aliassearch.OFF_PHASE_MIN_SNR)
        self.assertEqual(settings["original_capture_min_fraction"], aliassearch.ORIGINAL_CAPTURE_MIN_FRACTION)
        self.assertIn("harmonic_2x", settings["ratios"])
        notes = " ".join(p["notes"])
        self.assertIn("diagnostic stage", notes)
        self.assertIn("no candidate is a confirmed planet", notes)
        self.assertIn("OSO-045", notes)
        self.assertIn("coherent variability at 4.02 days", notes)

    def test_star_records_follow_outcome_rules(self):
        p = self.payload
        for s in p["stars"]:
            with self.subTest(id=s["id"]):
                self.assertEqual(s["label_unchanged"], "inconsistent_signal")
                self.assertIn(s["outcome"], ("resolved_period", "resolved_variability", "unresolved"))
                self.assertEqual(s["n_sectors"], len(s["sectors"]))
                self.assertGreater(s["baseline_days"], 50.0)
                self.assertGreater(s["n_points"], 10000)
                self.assertGreater(s["signal"]["period_days"], 0.0)
                self.assertTrue(s["signal"]["hard_flags"])
                self.assertGreaterEqual(len(s["signal"]["flags"]), len(s["signal"]["hard_flags"]))
                v = s["variability"]
                self.assertEqual(v["fail_reasons"], [k for k, ok in v["checks"].items() if not ok])
                self.assertEqual(v["passed"], len(v["fail_reasons"]) == 0)
                self.assertEqual(v["relation_to_signal"], aliassearch._relation_to_signal(v["p0_ratio"]))
                self.assertAlmostEqual(v["p0_ratio"], s["signal"]["period_days"] / v["period_days"], places=6)
                self.assertLessEqual(v["n_sectors_with_amplitude"], v["n_sectors"])
                needed = max(2, math.ceil(aliassearch.VAR_MIN_SECTOR_FRACTION * v["n_sectors"]))
                self.assertEqual(v["needed_sectors_with_amplitude"], needed)
                if v["passed"]:
                    self.assertGreaterEqual(v["power_at_period"], aliassearch.VAR_MIN_POWER)
                    self.assertGreaterEqual(v["amplitude_ppm"], aliassearch.VAR_MIN_AMPLITUDE_PPM)
                    self.assertGreaterEqual(v["variation_explained"], aliassearch.VAR_MIN_EXPLAINED)
                    self.assertLessEqual(v["phase_scatter_deg"], aliassearch.VAR_MAX_PHASE_SCATTER_DEG)
                    self.assertGreaterEqual(v["n_sectors_with_amplitude"], needed)
                else:
                    self.assertTrue(v["fail_reasons"])
                ps = s["period_search"]
                self.assertGreater(ps["n_bases"], 0)
                self.assertGreaterEqual(ps["n_candidates"], ps["n_original_ephemeris"])
                self.assertEqual(ps["n_passed"], len(ps["resolved_ephemerides"]))
                self.assertTrue(ps["rejection_counts"])
                self.assertGreaterEqual(sum(ps["rejection_counts"].values()),
                                        ps["n_candidates"] - ps["n_passed"])
                for cand in ps["resolved_ephemerides"]:
                    self.assertTrue(cand["passed"])
                    self.assertFalse(cand["original_ephemeris"])
                    self.assertEqual(cand["reasons"], [])
                    self.assertIsNone(cand["off_phase_dip"])
                    self.assertGreaterEqual(cand["n_transits"], aliassearch.MIN_COVERED_EPOCHS)
                    self.assertGreaterEqual(cand["n_detections"], aliassearch.MIN_DETECTED_EPOCHS)
                    self.assertGreaterEqual(cand["detection_fraction"], aliassearch.MIN_DETECTED_FRACTION)
                    self.assertGreaterEqual(cand["depth_snr"], aliassearch.MIN_DEPTH_SNR)
                    self.assertGreater(cand["mean_depth_ppm"], 0)
                    if cand["original_capture"] is not None:
                        self.assertGreaterEqual(cand["original_capture"]["fraction"],
                                                aliassearch.ORIGINAL_CAPTURE_MIN_FRACTION)
                best_failed = ps["best_failed"]
                if best_failed is not None:
                    self.assertFalse(best_failed["passed"])
                    self.assertTrue(best_failed["reasons"])
                    self.assertIsNotNone(best_failed["period_days"])
                if s["outcome"] == "resolved_variability":
                    self.assertEqual(ps["n_passed"], 0)
                    self.assertTrue(v["passed"])
                    res = s["resolution"]
                    self.assertEqual(res["type"], "stellar_variability")
                    self.assertEqual(res["period_days"], v["period_days"])
                    self.assertEqual(res["relation_to_signal"], v["relation_to_signal"])
                    self.assertIn("Not a planet", res["note"])
                    self.assertEqual(s["unresolved_reasons"], [])
                elif s["outcome"] == "unresolved":
                    self.assertIsNone(s["resolution"])
                    self.assertEqual(ps["n_passed"], 0)
                    self.assertFalse(v["passed"])
                    self.assertEqual(s["unresolved_reasons"],
                                     ["no_consistent_alias_or_harmonic_period"] + v["fail_reasons"])
                else:
                    self.assertGreaterEqual(ps["n_passed"], 1)
                    res = s["resolution"]
                    self.assertEqual(res["type"], "consistent_ephemeris")
                    self.assertEqual(res["source"], ps["resolved_ephemerides"][0]["source"])
                    self.assertEqual(res["period_days"], ps["resolved_ephemerides"][0]["period_days"])
                    self.assertEqual(res["relation_to_signal"],
                                     aliassearch._relation_to_signal(res["p0_ratio"]))
                    self.assertIn("not a confirmed planet", res["note"])
                    self.assertEqual(s["unresolved_reasons"], [])

    def test_oso045_resolved_as_coherent_variability(self):
        stars = {s["id"]: s for s in self.payload["stars"]}
        s = stars["OSO-045"]
        self.assertEqual(s["tic"], 78055898)
        self.assertEqual(s["label_unchanged"], "inconsistent_signal")
        self.assertEqual(s["outcome"], "resolved_variability")
        self.assertEqual(s["sectors"], [5, 6, 32, 107, 108, 109])
        self.assertAlmostEqual(s["baseline_days"], 2907.3, delta=1.0)
        self.assertAlmostEqual(s["signal"]["period_days"], 12.9936, delta=0.001)
        self.assertEqual(set(s["signal"]["hard_flags"]),
                         {"inconsistent_transit_depths", "sector_inconsistent"})
        self.assertGreaterEqual(s["signal"]["depth_chi2_red"], 100.0)
        v = s["variability"]
        self.assertAlmostEqual(v["period_days"], 4.0194, delta=0.005)
        self.assertAlmostEqual(v["ls_peak_period_days"], 4.0194, delta=0.01)
        self.assertEqual(v["relation_to_signal"], "unrelated")
        self.assertAlmostEqual(v["p0_ratio"], 3.2328, delta=0.01)
        self.assertGreaterEqual(v["power_at_period"], 0.60)
        self.assertLessEqual(v["power_at_period"], 0.70)
        self.assertAlmostEqual(v["amplitude_ppm"], 34021.0, delta=1500.0)
        self.assertAlmostEqual(v["global_amplitude_ppm"], 29739.0, delta=1500.0)
        self.assertGreaterEqual(v["variation_explained"], 0.90)
        self.assertLessEqual(v["phase_scatter_deg"], 20.0)
        self.assertEqual((v["n_sectors_with_amplitude"], v["n_sectors"]), (5, 6))
        self.assertTrue(v["passed"])
        self.assertEqual(v["fail_reasons"], [])
        self.assertTrue(all(v["checks"].values()))
        self.assertGreater(v["raw_sigma_ppm"], 20000.0)
        self.assertLess(v["median_sector_rms_after_ppm"], 0.25 * v["median_sector_rms_before_ppm"])
        res = s["resolution"]
        self.assertEqual(res["type"], "stellar_variability")
        self.assertEqual(res["period_days"], v["period_days"])
        self.assertEqual(res["relation_to_signal"], "unrelated")
        self.assertIn("stored transit-like ephemeris is not supported", res["note"])
        self.assertIn("Not a planet", res["note"])
        ps = s["period_search"]
        self.assertEqual(ps["n_passed"], 0)
        self.assertGreaterEqual(ps["n_candidates"], 100)
        self.assertGreaterEqual(ps["n_original_ephemeris"], 1)
        self.assertIn("depth_scatter", ps["rejection_counts"])
        self.assertIn("sector_inconsistent", ps["rejection_counts"])
        self.assertIn("OSO-045", self.payload["counts"]["resolved_variability_ids"])

    def test_summary_caveats_document_alias_search(self):
        summary = json.loads((config.RESULTS_DIR / "summary.json").read_text())
        web_summary = json.loads((config.WEB_DATA_DIR / "summary.json").read_text())
        self.assertEqual(summary["caveats"], web_summary["caveats"])
        self.assertEqual(summary["methods"], web_summary["methods"])
        caveats = " ".join(summary["caveats"])
        self.assertIn("global period-alias and harmonic search", caveats)
        self.assertIn("147 sectors", caveats)
        self.assertIn("3,458", caveats)
        self.assertIn("12 are resolved as coherent periodic stellar variability", caveats)
        self.assertIn("OSO-045 / TIC 78055898 at 4.02 days", caveats)
        self.assertIn("17 remain unresolved", caveats)
        self.assertNotIn("their true periods remain unresolved", caveats)
        methods = " ".join(summary["methods"])
        self.assertIn("Alias search (diagnostic)", methods)
        self.assertIn("3,458", methods)


class TestDossiersWebData(unittest.TestCase):
    """Repo-level checks that the dashboard follow-up dossier payload is current and complete."""

    @classmethod
    def setUpClass(cls):
        cls.results = json.loads((config.RESULTS_DIR / "dossiers.json").read_text())
        cls.web = json.loads((config.WEB_DATA_DIR / "dossiers.json").read_text())
        cls.payload = cls.web

    def test_web_payload_matches_results_and_counts(self):
        p = self.payload
        self.assertEqual(self.results, self.web)
        self.assertEqual(p["method"], dossiers.METHOD)
        self.assertEqual(p["planning"]["start_utc"], "2026-12-30T00:00:00Z")
        self.assertEqual(p["planning"]["end_utc"], "2027-12-30T00:00:00Z")
        self.assertEqual(p["planning"]["window_days"], dossiers.PLANNING_WINDOW_DAYS)
        self.assertEqual(p["settings"], dossiers._settings())
        self.assertEqual([s["id"] for s in p["sites"]], [s["id"] for s in dossiers.SITES])
        self.assertEqual(len(p["sites"]), 9)
        ds = p["dossiers"]
        self.assertEqual([d["id"] for d in ds],
                         ["OSO-001", "OSO-002", "OSO-003", "OSO-004", "OSO-005", "OSO-006"])
        self.assertEqual({d["id"]: d["tic"] for d in ds}, {
            "OSO-001": 121589312, "OSO-002": 33552799, "OSO-003": 24399433,
            "OSO-004": 441507299, "OSO-005": 441128616, "OSO-006": 24623618,
        })
        counts = p["counts"]
        self.assertEqual(counts["n_candidates"], 6)
        self.assertEqual(counts["n_transits_predicted_in_window"],
                         sum(d["transits"]["n_predicted_in_window"] for d in ds))
        self.assertEqual(counts["n_transits_observable_in_window"],
                         sum(d["transits"]["n_observable_in_window"] for d in ds))
        # Counts of observable transits depend on the astropy/IERS version near the altitude cuts,
        # so check realistic bounds and invariants rather than one brittle number.
        self.assertGreaterEqual(counts["n_transits_predicted_in_window"], 1200)
        self.assertGreater(counts["n_transits_observable_in_window"], 0)
        self.assertLess(counts["n_transits_observable_in_window"],
                        counts["n_transits_predicted_in_window"])
        self.assertEqual(counts["n_candidates_with_observable_transit"], 6)
        self.assertEqual(counts["n_candidates_with_high_ruwe"], 3)
        self.assertEqual(counts["n_candidates_with_neighbor_within_pixel"], 4)
        self.assertEqual(counts["n_candidates_with_pixel_warning"], 4)
        for d in ds:
            with self.subTest(id=d["id"]):
                self.assertEqual(d["label"], "planet_candidate")
                self.assertTrue(d["not_confirmed"])
                self.assertGreater(d["ephemeris"]["period_days"], 0.0)
                self.assertGreater(d["ephemeris"]["depth_ppm"], 0.0)
                self.assertTrue(d["ephemeris"]["sectors"])
                self.assertGreater(d["ephemeris"]["n_transits_observed"], 0)
                tr = d["transits"]
                self.assertGreater(tr["n_observable_in_window"], 0)
                self.assertLessEqual(len(tr["next_observable"]), dossiers.MAX_TRANSITS_LISTED)
                self.assertEqual(len(tr["next_observable"]),
                                 min(tr["n_observable_in_window"], dossiers.MAX_TRANSITS_LISTED))
                self.assertEqual(len(tr["sites"]), len(dossiers.SITES))
                self.assertGreaterEqual(sum(s["n_observable"] for s in tr["sites"]),
                                        tr["n_observable_in_window"])
                times = [t["mid_utc"] for t in tr["next_observable"]]
                self.assertEqual(times, sorted(times))
                for t in tr["next_observable"]:
                    self.assertGreaterEqual(t["mid_utc"], p["planning"]["start_utc"])
                    self.assertLess(t["mid_utc"], p["planning"]["end_utc"])
                    self.assertGreaterEqual(t["n_sites"], 1)
                    self.assertEqual(t["n_sites"], len(t["sites"]))
                    self.assertEqual(t["best_altitude_deg"], t["sites"][0]["altitude_deg"])
                    for site in t["sites"]:
                        self.assertGreaterEqual(site["altitude_deg"], dossiers.MIN_TARGET_ALTITUDE_DEG)
                        self.assertLessEqual(site["sun_altitude_deg"], dossiers.MAX_SUN_ALTITUDE_DEG)
                        self.assertGreaterEqual(site["airmass"], 1.0)
                for row in tr["sites"]:
                    self.assertLessEqual(row["n_observable"], tr["n_predicted_in_window"])
                    self.assertEqual(row["next_observable_utc"] is None, row["n_observable"] == 0)
                rv = d["rv"]
                mass = dossiers.star_mass_msun(d["logg"], d["radius_rsun"])
                self.assertAlmostEqual(rv["stellar_mass_msun"], round(mass, 2), places=2)
                amps = dossiers.rv_amplitudes(d["ephemeris"]["period_days"], mass)
                self.assertAlmostEqual(rv["k_ms_10_mearth"], round(amps["k_ms_10_mearth"], 3), places=3)
                self.assertAlmostEqual(rv["k_ms_1_mjup"], round(amps["k_ms_1_mjup"], 2), places=2)
                self.assertEqual(rv["n_epochs_5sigma"], dossiers.rv_epochs(rv["k_ms_10_mearth"]))
                self.assertGreaterEqual(rv["recommended_epochs"], 12)
                self.assertIn("1.5 m/s per-epoch precision", rv["needed"])
                self.assertIn("10 M⊕", rv["needed"])
                self.assertIn("spectrograph", rv["needed"])
                im = d["imaging"]
                self.assertEqual(im["n_neighbors_within_pixel"],
                                 sum(1 for n in im["neighbors"] if n["inside_tess_pixel"]))
                self.assertGreaterEqual(im["benchmark_contrast_mag"], 5)
                self.assertIn("TESS aperture", im["needed"])
                self.assertIn("arcsec", im["needed"])
                self.assertIn("pixel-level check", im["needed"])
                self.assertEqual(d["signal_quality"]["ruwe"], im["ruwe"])

    def test_key_candidates_imaging_rv_and_visibility(self):
        by = {d["id"]: d for d in self.payload["dossiers"]}
        o1 = by["OSO-001"]
        self.assertAlmostEqual(o1["ephemeris"]["period_days"], 17.0932, delta=0.001)
        self.assertEqual(o1["rv"]["stellar_mass_msun"], 1.15)
        self.assertAlmostEqual(o1["rv"]["k_ms_10_mearth"], 2.255, delta=0.01)
        self.assertEqual(o1["rv"]["n_epochs_5sigma"], 23)
        self.assertEqual(o1["rv"]["recommended_epochs"], 46)
        self.assertAlmostEqual(o1["imaging"]["ruwe"], 3.3, delta=0.01)
        self.assertTrue(o1["imaging"]["high_ruwe"])
        self.assertEqual(o1["imaging"]["n_neighbors_within_pixel"], 0)
        self.assertIn("high_ruwe", o1["imaging"]["findings"])
        self.assertEqual(o1["signal_quality"]["pixel_verdict"], "inconclusive")
        self.assertEqual(o1["transits"]["n_predicted_in_window"], 22)
        self.assertGreaterEqual(o1["transits"]["n_observable_in_window"], 1)
        self.assertLessEqual(o1["transits"]["n_observable_in_window"], 22)
        first = o1["transits"]["next_observable"][0]
        self.assertTrue(first["mid_utc"].startswith("2027-01-01T13:16"))
        self.assertEqual(first["best_site_id"], "siding_spring")
        self.assertAlmostEqual(first["best_altitude_deg"], 70.9, delta=1.0)
        o2 = by["OSO-002"]
        self.assertIn("bright_neighbor_inside_pixel", o2["imaging"]["findings"])
        self.assertIn("vsx_neighbor_inside_pixel", o2["imaging"]["findings"])
        self.assertIn("0.7867 d", o2["imaging"]["needed"])
        self.assertIn("11.5 arcsec", o2["imaging"]["needed"])
        o3 = by["OSO-003"]
        self.assertEqual(o3["signal_quality"]["pixel_verdict"], "on_target")
        self.assertEqual(o3["rv"]["n_epochs_5sigma"], 2)
        self.assertEqual(o3["transits"]["n_predicted_in_window"], 674)
        o4 = by["OSO-004"]
        self.assertAlmostEqual(o4["imaging"]["ruwe"], 8.396, delta=0.01)
        self.assertIn("high_ruwe", o4["imaging"]["findings"])
        self.assertIn("centroid_warning", o4["imaging"]["findings"])
        self.assertAlmostEqual(o4["rv"]["k_ms_10_mearth"], 1.517, delta=0.01)
        self.assertEqual(o4["rv"]["n_epochs_5sigma"], 49)
        o5 = by["OSO-005"]
        self.assertFalse(o5["transits"]["next_transit"]["observable"])
        self.assertIsNone(o5["transits"]["next_transit"]["best_site"])
        self.assertGreater(len(o5["transits"]["next_observable"]), 0)
        self.assertTrue(o5["transits"]["next_observable"][0]["mid_utc"].startswith("2027-02-21T19:13"))
        o6 = by["OSO-006"]
        self.assertIn("bright_neighbor_inside_pixel", o6["imaging"]["findings"])
        self.assertIn("vsx_neighbor_inside_pixel", o6["imaging"]["findings"])
        self.assertGreater(o6["imaging"]["crowding_ratio_21"], 0.08)
        self.assertIn("14.9 arcsec", o6["imaging"]["needed"])
        self.assertIn("15.1 arcsec", o6["imaging"]["needed"])
        self.assertEqual(o6["signal_quality"]["pixel_verdict"], "inconclusive")

    def test_notes_are_honest_about_limits(self):
        notes = " ".join(self.payload["notes"])
        for phrase in (
            "planning aids", "No observations are taken or scheduled",
            "no candidate is a confirmed planet", "assume a constant period",
            "ignores weather, moonlight", "about 10-20% uncertainty", "benchmarks, not guarantees",
        ):
            self.assertIn(phrase, notes)
        for d in self.payload["dossiers"]:
            self.assertEqual(d["label"], "planet_candidate")
            self.assertTrue(d["not_confirmed"])
            self.assertNotIn("confirmed planet", d["rv"]["needed"].lower())
            self.assertNotIn("confirmed planet", d["imaging"]["needed"].lower())


class TestDataIntegrity(unittest.TestCase):
    """Checks for injected-signal detection, background counting and reload determinism."""

    @staticmethod
    def _arrays(tc, depth, sigma=250e-6, seed=31):
        rng = np.random.default_rng(seed)
        start, n_days = 2000.0, 27.0
        t = start + np.arange(0.0, n_days, 2.0 / 1440.0)
        keep = rng.random(len(t)) < 0.92
        t = t[keep & ~((t > start + 13.0) & (t < start + 14.2))]
        slow = 0.0015 * np.sin(2 * np.pi * (t - start) / 7.3)
        signal = transit._trapezoid(t - tc, 0.0, depth, 0.17, 0.75, 0.0, 0.0)
        flux = 1.0 + slow + signal + rng.normal(0.0, sigma, len(t))
        flat, _ = tess.flatten(t, flux, 0.75)
        c1 = rng.normal(0.0, 0.001, len(t))
        c2 = rng.normal(0.0, 0.001, len(t))
        return t, flux, flat - 1.0, c1, c2

    @staticmethod
    def _write(proc_dir, tic, sector, arrays):
        t, flux, resid, c1, c2 = arrays
        path = pathlib.Path(proc_dir) / f"tic_{tic}_s{sector}.npz"
        np.savez_compressed(
            path,
            time=t, flux=flux, flux_err=np.full_like(t, 1e-4), cent1=c1, cent2=c2,
            flat=flux, trend=flux, resid=resid, meta="{}", n_clean=len(t), n_raw=len(t),
            raw_scatter=2e-4, flat_scatter=2e-4, baseline_days=1.0,
        )
        # A test overwrite bypasses _save_proc_cache, so drop the old sidecar.
        path.with_name(path.name + ".sha256").unlink(missing_ok=True)

    def test_strong_injection_and_background_gate_probes_pass(self):
        with tempfile.TemporaryDirectory() as td:
            proc_dir = pathlib.Path(td)
            self._write(proc_dir, 601, 5, self._arrays(2003.4, 0.0))
            with mock.patch.object(longsearch, "PROC_DIR", proc_dir), \
                 mock.patch.object(longsearch, "INJECTION_DURATIONS", (0.17,)), \
                 mock.patch.object(longsearch, "INJECTION_POSITIONS", (0.5,)):
                out = longsearch._data_integrity_checks()
        self.assertTrue(out["strong_injection_probe"]["passed"])
        self.assertEqual(out["strong_injection_probe"]["n_found"], 1)
        self.assertEqual(out["strong_injection_probe"]["n_probes"], 1)
        detail = out["strong_injection_probe"]["details"][0]
        self.assertIn(detail["classification"],
                      ("single_transit_candidate", "known_star_dip", "eclipsing_or_variable_dip"))
        self.assertTrue(detail["resid_ok"])
        self.assertTrue(out["background_gate_probe"]["passed"])
        self.assertTrue(out["passed"])
        self.assertIn("covers only", out["passed_scope"].lower())

    def test_background_site_count_is_not_zeroed_by_empty_scan(self):
        """Even if the peak filter drops every event, background sites still count."""
        with tempfile.TemporaryDirectory() as td:
            proc_dir = pathlib.Path(td)
            self._write(proc_dir, 602, 5, self._arrays(2003.4, 0.0))
            with mock.patch.object(longsearch, "PROC_DIR", proc_dir), \
                 mock.patch.object(longsearch, "INJECTION_POSITIONS", (0.5,)):
                data = longsearch._load_sector(proc_dir / "tic_602_s5.npz")
                breaks = np.where(np.diff(data["t"]) > longsearch.GAP_DAYS)[0] + 1
                longest = max(np.split(np.arange(len(data["t"])), breaks), key=len)
                tcs = longsearch._injection_positions_for(data["t"], longest, 0.17)
            self.assertTrue(tcs)
            # Put a real 2400 ppm dip in the baseline at the injection time.
            self._write(proc_dir, 602, 5, self._arrays(tcs[0], 2400e-6))
            with mock.patch.object(longsearch, "PROC_DIR", proc_dir), \
                 mock.patch.object(longsearch, "INJECTION_DURATIONS", (0.17,)), \
                 mock.patch.object(longsearch, "INJECTION_DEPTHS", (2400e-6,)), \
                 mock.patch.object(longsearch, "INJECTION_POSITIONS", (0.5,)), \
                 mock.patch.object(longsearch, "_scan_sector", return_value=[]):
                inj = longsearch._injection_recovery()
        cell = inj["cells"][0]
        self.assertEqual(cell["n_peak"], 0)
        self.assertEqual(cell["n_recovered"], 0)
        self.assertEqual(cell["n_background"], 0)
        self.assertGreaterEqual(cell["n_background_sites"], 1)
        self.assertEqual(inj["summary"][0]["n_background_sites"], cell["n_background_sites"])

    def test_dashboard_and_methods_show_ranking_risk_and_integrity(self):
        root = pathlib.Path(__file__).resolve().parents[1]
        home = " ".join((root / "web/app/page.tsx").read_text().split())
        methods = " ".join((root / "web/app/methods/page.tsx").read_text().split())
        docs = " ".join((root / "docs/METHODS.md").read_text().split())
        for phrase in ("Candidate ranking", "Why it is still a candidate",
                       "Main reason it could be wrong", "Multi-sector check",
                       "false-alarm probability", "candidate_ranking.map",
                       "trial P ="):
            self.assertIn(phrase, home)
        for phrase in ("Multi-sector combining and candidate ranking", "Data integrity pass",
                       "Could not test:", "background_gate_probe", "strong injection"):
            self.assertIn(phrase, methods)
        for phrase in ("Multi-sector combining and candidate ranking", "Data integrity pass",
                       "What could not be tested", "n_background_sites", "No detection cut was relaxed"):
            self.assertIn(phrase, docs)

    def test_payload_reload_is_stable_and_every_candidate_is_ranked(self):
        results_path = config.RESULTS_DIR / "longsearch.json"
        web_path = config.WEB_DATA_DIR / "longsearch.json"
        self.assertEqual(results_path.read_bytes(), web_path.read_bytes())
        raw = results_path.read_text()
        p = json.loads(raw)
        reloaded = json.loads(json.dumps(p))
        self.assertEqual(p, reloaded)
        self.assertEqual(raw.rstrip("\n"), json.dumps(p, indent=1))
        reserialized = json.dumps(reloaded, indent=1)
        self.assertEqual(raw.rstrip("\n"), reserialized)
        self.assertEqual(json.loads(reserialized), p)
        ranking = p["candidate_ranking"]
        singles = p["single_transit_candidates"]
        pairs = p["long_period_candidates"]
        # Recomputing the ranking from the candidate fields must give the stored result.
        recomputed = longsearch._rank_candidates(
            json.loads(json.dumps(singles)), json.loads(json.dumps(pairs)))
        self.assertEqual(recomputed, ranking)
        self.assertEqual(p["counts"]["n_ranked_candidates"], len(ranking))
        self.assertEqual(len(ranking), len(singles) + len(pairs))
        self.assertEqual([r["rank"] for r in ranking], list(range(1, len(ranking) + 1)))
        self.assertEqual([r["score"] for r in ranking], sorted((r["score"] for r in ranking), reverse=True))
        for r in ranking:
            self.assertFalse(any(f.startswith("classification ") for f in r["rank_factors"]))
        ids = {(r["kind"], r["id"], r["sector"], r["period_days"]) for r in ranking}
        self.assertEqual(len(ids), len(ranking))
        for s in singles:
            self.assertIn(s["rank"], [r["rank"] for r in ranking])
            self.assertTrue(s["survives_reason"].strip())
            self.assertTrue(s["main_risk"].strip())
            self.assertIsNotNone(s["multi_sector"])
            ms = s["multi_sector"]
            self.assertEqual(ms["n_sectors_searched"], len(ms["sectors_searched"]))
            self.assertIn("false-alarm", ms["false_alarm_effect"])
            expected_support = ("supported" if ms["n_matching_other_sectors"] else
                                "single_sector_missing_data" if ms.get("n_missing_sectors") else "single_sector")
            self.assertEqual(ms["multi_sector_support"], expected_support)
            self.assertEqual(ms["n_missing_sectors"], len(ms.get("missing_sectors") or []))
            self.assertEqual(ms["n_existing_signal_matches"],
                             len(ms.get("existing_signal_matches") or []))
            self.assertGreaterEqual(ms["n_existing_signal_sectors"], 0)
            self.assertEqual(ms["n_rejected_matches"], len(ms.get("rejected_matches") or []))
        for c in pairs:
            self.assertIn(c["rank"], [r["rank"] for r in ranking])
            self.assertTrue(c["survives_reason"].strip())
            self.assertTrue(c["main_risk"].strip())
            ms = c["multi_sector"]
            self.assertEqual(ms["n_consistent_sectors"],
                             len(set(ms["defining_sectors"]) | set(ms["extra_detected_sectors"])))
            self.assertIn("independent sectors", ms["false_alarm_effect"])
        for r in ranking:
            self.assertTrue(r["survives_reason"].strip())
            self.assertTrue(r["main_risk"].strip())
        val = p["validation"]
        integ = val["data_integrity"]
        self.assertTrue(integ["passed"])
        self.assertTrue(integ["strong_injection_probe"]["passed"])
        self.assertEqual(integ["strong_injection_probe"]["n_found"],
                         integ["strong_injection_probe"]["n_probes"])
        self.assertTrue(all(d.get("classification") for d in integ["strong_injection_probe"]["details"]))
        self.assertTrue(all(d.get("resid_ok") for d in integ["strong_injection_probe"]["details"]))
        self.assertTrue(integ["background_gate_probe"]["passed"])
        self.assertIn("covers only", integ["passed_scope"].lower())
        self.assertTrue(integ["not_tested"])
        inj = val["injection_recovery"]
        self.assertGreater(inj["summary"][0]["n_background_sites"], 0)
        for cell in inj["cells"]:
            self.assertGreaterEqual(cell["n_background_sites"], 0)
            self.assertGreaterEqual(cell["n_recovered"] + cell["n_background"], 0)

    def test_sensitivity_rule_rejects_background_rise_and_recovery_loss(self):
        def rows(rec, bg, sites):
            return [
                {"depth_ppm": d, "n": 120, "n_recovered": rec[i], "n_background": bg[i],
                 "n_background_sites": sites[i], "n_clean": rec[i]}
                for i, d in enumerate((300.0, 600.0, 1200.0, 2400.0))
            ]
        base = rows([2, 16, 53, 70], [5, 7, 6, 7], [15, 14, 13, 11])
        better = rows([3, 18, 55, 72], [5, 7, 6, 7], [15, 14, 13, 11])
        decision, reason = longsearch._sensitivity_decision(base, better)
        self.assertEqual(decision, "accepted")
        self.assertIn("300, 600, 1200", reason)
        bg_rise = rows([3, 18, 55, 72], [5, 8, 6, 7], [15, 14, 13, 11])
        decision, reason = longsearch._sensitivity_decision(base, bg_rise)
        self.assertEqual(decision, "rejected")
        self.assertIn("background count rose", reason)
        site_rise = rows([3, 18, 55, 72], [5, 7, 6, 7], [15, 15, 13, 11])
        decision, reason = longsearch._sensitivity_decision(base, site_rise)
        self.assertEqual(decision, "rejected")
        self.assertIn("background sites rose", reason)
        rec_loss = rows([3, 18, 52, 72], [5, 7, 6, 7], [15, 14, 13, 11])
        decision, reason = longsearch._sensitivity_decision(base, rec_loss)
        self.assertEqual(decision, "rejected")
        self.assertIn("recovery fell", reason)
        no_gain = rows([2, 16, 53, 70], [5, 7, 6, 7], [15, 14, 13, 11])
        self.assertEqual(longsearch._sensitivity_decision(base, no_gain)[0], "rejected")

    def test_sensitivity_payload_keeps_baseline_when_no_variant_passes(self):
        val = json.loads((config.RESULTS_DIR / "longsearch.json").read_text())["validation"]
        sens = val.get("sensitivity_pass")
        self.assertIsNotNone(sens)
        self.assertEqual(sens["selected"], "baseline")
        self.assertIsNone(sens["error"])
        self.assertEqual([round(r["depth_ppm"]) for r in sens["baseline"]], [300, 600, 1200, 2400])
        self.assertEqual(sens["grid"]["n_sectors"], 10)
        self.assertEqual(len(sens["variants"]), 5)
        for variant in sens["variants"]:
            self.assertEqual(variant["decision"], "rejected")
            self.assertTrue(variant["reason"])
            self.assertEqual(len(variant["summary"]), 4)
        self.assertIn("background", sens["method"])
        inj = val["injection_recovery"]
        self.assertEqual([int(r["n_recovered"]) for r in sens["baseline"]],
                         [int(r["n_recovered"]) for r in inj["summary"]])
        self.assertEqual(json.loads((config.RESULTS_DIR / "longsearch.json").read_text())["score_uncertainty_method"],
                         longsearch.SCORE_RANGE_NOTE)

    def test_multi_sector_deduplicates_same_event_and_reports_missing(self):
        ev = {
            "sector": 5, "tc": 2000.0, "t14": 0.2, "depth": 0.0012, "depth_err": 4e-5,
            "snr": 10.0, "flags": [], "resid_ok": True, "common_mode": False, "centroid_hard": False,
            "ephemeris_match": None, "classification": "single_transit_candidate",
        }
        match = dict(ev, sector=6, tc=2030.0)
        ranges = {5: (1000.0, 1027.0), 6: (1030.0, 1057.0)}
        out = longsearch._multi_sector_check_single(
            ev, [ev, match, dict(match), dict(ev, t14=0.25)], ranges)
        self.assertEqual(out["n_matching_other_sectors"], 1)
        self.assertEqual(out["matching_sectors"], [6])
        self.assertEqual(len(out["other_sector_matches"]), 1)
        self.assertEqual(out["other_sector_matches"][0]["sector"], 6)
        self.assertEqual(out["multi_sector_support"], "supported")

        missing = longsearch._multi_sector_check_single(ev, [], {5: (1000.0, 1027.0)},
                                                       missing_sectors=[6, 7])
        self.assertEqual(missing["missing_sectors"], [6, 7])
        self.assertEqual(missing["n_missing_sectors"], 2)
        self.assertEqual(missing["multi_sector_support"], "single_sector_missing_data")
        self.assertIn("reported as missing", missing["false_alarm_effect"])
        self.assertIn("not counted as no support", missing["false_alarm_effect"])
        both = longsearch._multi_sector_check_single(ev, [match], ranges, missing_sectors=[7, 6])
        self.assertEqual(both["missing_sectors"], [7])
        self.assertEqual(both["n_matching_other_sectors"], 1)
        self.assertIn("Sector(s) 7", both["false_alarm_effect"])
        flagged = {"id": "OSO-045", "tic": 1, "sectors_used": [108, 109],
                   "extension": {"extra_sectors_expected": [5, 6, 32]}}
        self.assertEqual(longsearch._expected_sectors(flagged), [5, 6, 32, 108, 109])
        self.assertEqual(longsearch._expected_sectors({"sectors_used": [5],
                                                      "sectors_expected": [5, 6]}), [5, 6])
        flagged_missing = longsearch._multi_sector_check_single(
            ev, [], {5: (1000.0, 1027.0)}, missing_sectors=[6, 32])
        self.assertEqual(flagged_missing["missing_sectors"], [6, 32])
        self.assertEqual(flagged_missing["multi_sector_support"], "single_sector_missing_data")
        self.assertIn("reported as missing", flagged_missing["false_alarm_effect"])
        pair = longsearch._multi_sector_check_pair(
            {"defining_events": [{"sector": 5}, {"sector": 6}], "extra_epochs": []}, ranges,
            missing_sectors=[7],
        )
        self.assertEqual(pair["missing_sectors"], [7])
        self.assertIn("reported as missing", pair["false_alarm_effect"])

    def test_score_range_and_fingerprint_match_every_candidate(self):
        p = json.loads((config.RESULTS_DIR / "longsearch.json").read_text())
        self.assertEqual(len(p["candidate_ranking"]),
                         len(p["single_transit_candidates"]) + len(p["long_period_candidates"]))
        for s in p["single_transit_candidates"]:
            self.assertLessEqual(s["explain_away_score_low"], s["explain_away_score"])
            self.assertLessEqual(s["explain_away_score"], s["explain_away_score_high"])
            self.assertGreaterEqual(s["explain_away_score_low"], 0.0)
            self.assertLessEqual(s["explain_away_score_high"], 100.0)
            self.assertEqual(s["evidence_fingerprint"],
                             longsearch._evidence_fingerprint("single_transit", s))
        for c in p["long_period_candidates"]:
            self.assertLessEqual(c["explain_away_score_low"], c["explain_away_score"])
            self.assertLessEqual(c["explain_away_score"], c["explain_away_score_high"])
            self.assertEqual(c["evidence_fingerprint"],
                             longsearch._evidence_fingerprint("long_period", c))
        for r in p["candidate_ranking"]:
            self.assertLessEqual(r["score_low"], r["score"])
            self.assertLessEqual(r["score"], r["score_high"])
            self.assertTrue(r.get("evidence_fingerprint"))
        by_id = {r["id"]: r for r in p["candidate_ranking"] if r["kind"] == "single_transit"}
        self.assertNotEqual(by_id["OSO-045"]["score_low"], by_id["OSO-045"]["score_high"])

    def test_payload_write_guard_rejects_drop_and_evidence_change(self):
        cand = {
            "id": "OSO-045", "tic": 78055898, "sector": 32, "tc_btjd": 2183.132,
            "t14_days": 0.094, "duration_hours": 2.256, "depth_ppm": 2444.0,
            "depth_err_ppm": 348.0, "snr": 7.01, "resid_snr": 7.28, "resid_ratio": 0.8,
            "resid_depth_ppm": 2590.0, "implied_radius_rjup": 0.55, "n_other_clean_events": 0,
            "flags": ["v_shaped_mild"], "classification": "single_transit_candidate",
            "planet_like": True, "centroid": {"significance": 0.65, "offset_px": 0.053},
            "multi_sector": {"n_matching_other_sectors": 0, "missing_sectors": [],
                             "n_missing_sectors": 0},
            "coverage": 0.9, "half_ratio": 0.8, "ingress_frac": 0.3, "flat_frac": 0.5,
            "n_coincident": 1,
        }
        ranking = longsearch._rank_candidates([cand], [])
        events = [{"id": "OSO-045", "sector": 32, "classification": "single_transit_candidate",
                   "depth_ppm": 2444.0, "snr": 7.01}]
        counts = {
            "n_ranked_candidates": 1, "n_single_transit_candidates": 1,
            "n_long_period_candidates": 0, "n_events_snr_ge_7": 1,
            "n_raw_peaks": 10, "events_by_classification": {"single_transit_candidate": 1},
        }
        payload = {"candidate_ranking": ranking, "single_transit_candidates": [cand],
                   "long_period_candidates": [], "events": events, "counts": counts}
        expected = longsearch._payload_guard_snapshot(payload)
        longsearch._verify_payload_integrity(payload, expected=expected)
        for label, bad in (
            ("drop", {**payload, "candidate_ranking": []}),
            ("drop_candidate", {**payload, "single_transit_candidates": []}),
            ("evidence_depth", {**payload, "single_transit_candidates": [dict(cand, depth_ppm=3000.0)]}),
            ("evidence_resid", {**payload, "single_transit_candidates": [dict(cand, resid_depth_ppm=1.0)]}),
            ("evidence_radius", {**payload, "single_transit_candidates": [dict(cand, implied_radius_rjup=1.0)]}),
            ("evidence_other_events", {**payload, "single_transit_candidates": [dict(cand, n_other_clean_events=2)]}),
            ("score", {**payload, "candidate_ranking": [dict(ranking[0], score=99.0)]}),
            ("fingerprint", {**payload, "single_transit_candidates": [dict(cand, evidence_fingerprint="0" * 16)]}),
            ("events_empty", {**payload, "events": []}),
            ("counts_mismatch", {**payload, "counts": {**counts, "n_ranked_candidates": 2}}),
            ("events_changed_self_consistent", {**payload, "events": [{**events[0], "snr": 99.0}]}),
            ("counts_changed_self_consistent", {**payload, "counts": {**counts, "n_raw_peaks": 11}}),
        ):
            with self.subTest(case=label):
                with self.assertRaises(ValueError):
                    longsearch._verify_payload_integrity(bad, expected=expected)
        clean_drop = {
            "candidate_ranking": [], "single_transit_candidates": [], "long_period_candidates": [],
            "events": [], "counts": {**counts, "n_ranked_candidates": 0,
                                      "n_single_transit_candidates": 0,
                                      "n_events_snr_ge_7": 0, "events_by_classification": {}},
        }
        with self.assertRaises(ValueError):
            longsearch._verify_payload_integrity(clean_drop, expected=expected)
        with tempfile.TemporaryDirectory() as td:
            results_dir, web_dir = pathlib.Path(td) / "results", pathlib.Path(td) / "web"
            results_dir.mkdir()
            with mock.patch.object(config, "RESULTS_DIR", results_dir), \
                 mock.patch.object(config, "WEB_DATA_DIR", web_dir):
                longsearch._write_payload(payload, expected=expected)
                path = results_dir / "longsearch.json"
                web_path = web_dir / "longsearch.json"
                before = path.read_text()
                web_before = web_path.read_text()
                self.assertEqual(json.loads(before), payload)
                self.assertEqual(web_before, before)
                for label, bad in (("drop_ranking", {**payload, "candidate_ranking": []}),
                                   ("drop_last_both", clean_drop),
                                   ("evidence", {**payload, "single_transit_candidates": [dict(cand, depth_ppm=3000.0)]}),
                                   ("events", {**payload, "events": [{**events[0], "snr": 99.0}]})):
                    with self.subTest(write_case=label):
                        with self.assertRaises(ValueError):
                            longsearch._write_payload(bad, expected=expected)
                        self.assertEqual(path.read_text(), before)
                        self.assertEqual(web_path.read_text(), web_before)

    def test_event_viewer_payload_contains_curve_pixel_and_follow_up_plan(self):
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            results_dir, web_dir, proc_dir = root / "results", root / "web", root / "proc"
            results_dir.mkdir()
            proc_dir.mkdir()
            self._write(proc_dir, 601, 5, self._arrays(2003.4, 0.0012))
            cand = {
                "id": "OSO-045", "tic": 601, "star_label": "inconsistent_signal",
                "sector": 5, "tc_btjd": 2003.4, "t14_days": 0.17, "duration_hours": 4.08,
                "depth_ppm": 1200.0, "depth_err_ppm": 100.0, "snr": 12.0, "resid_snr": 8.0,
                "implied_radius_rjup": 0.5, "planet_like": True,
                "classification": "single_transit_candidate", "flags": [],
                "multi_sector": {"sectors_searched": [5], "n_sectors_searched": 1,
                                 "n_other_sectors": 0, "n_matching_other_sectors": 0,
                                 "missing_sectors": [], "n_missing_sectors": 0,
                                 "multi_sector_support": "single_sector",
                                 "false_alarm_effect": "This star has only one searched sector."},
                "coverage": 0.9, "half_ratio": 0.8, "ingress_frac": 0.2, "flat_frac": 0.6,
                "n_coincident": 1,
            }
            ranking = longsearch._rank_candidates([cand], [])
            long_payload = {
                "survey_name": "test", "score_uncertainty_method": longsearch.SCORE_RANGE_NOTE,
                "candidate_ranking": ranking, "single_transit_candidates": [cand],
                "long_period_candidates": [],
            }
            (results_dir / "longsearch.json").write_text(json.dumps(long_payload))
            pixel_payload = {
                "candidates": [{
                    "id": "OSO-045", "tic": 601, "sector": 5, "verdict": "on_target",
                    "amplitude_ppm": 1500.0, "amplitude_err_ppm": 400.0, "amplitude_snr": 3.8,
                    "offset_px": 0.05, "offset_err_px": 0.08, "offset_arcsec": 1.0,
                    "offset_snr": 0.6, "pixel_scale_arcsec": 21.0,
                    "sectors": [{"n_controls": 200, "formal_amplitude_err_ppm": 200.0,
                                 "in_transit_used": 50, "in_transit_expected": 50,
                                 "tpf_file": "tpf.fits", "tpf_source": "cache"}],
                }],
            }
            pixel_path = results_dir / "single_event_pixel.json"
            pixel_path.write_text(json.dumps(pixel_payload))
            with mock.patch.object(config, "RESULTS_DIR", results_dir), \
                 mock.patch.object(config, "WEB_DATA_DIR", web_dir), \
                 mock.patch.object(longsearch, "PROC_DIR", proc_dir):
                payload = eventviewer.run_event_viewer(force=True)
                cached = eventviewer.run_event_viewer(force=False)
                self.assertEqual(cached["generated_at"], payload["generated_at"])
                self.assertEqual(payload["input_signature"],
                                 eventviewer._viewer_input_signature(long_payload, pixel_payload))
                pixel_payload["candidates"][0]["verdict"] = "off_target"
                pixel_path.write_text(json.dumps(pixel_payload))
                rebuilt = eventviewer.run_event_viewer(force=False)
                self.assertNotEqual(rebuilt["input_signature"], payload["input_signature"])
                self.assertEqual(rebuilt["events"][0]["pixel_check"]["verdict"], "off_target")
                self.assertEqual(rebuilt["events"][0]["follow_up_plan"]["radial_velocity"]["priority"],
                                 "hold until imaging rules out the off-target source")
            self.assertEqual(payload["counts"]["n_viewers"], 1)
            self.assertEqual(payload["counts"]["n_with_pixel_check"], 1)
            ev = payload["events"][0]
            self.assertEqual(ev["id"], "OSO-045")
            self.assertEqual(ev["sector"], 5)
            self.assertEqual(ev["follow_up_plan"]["priority_order"],
                             ["pixel_centroid", "radial_velocity"])
            self.assertIn("pixel-centroid", ev["follow_up_plan"]["order_note"].lower())
            self.assertTrue(ev["follow_up_plan"]["pixel_centroid"]["priority"])
            self.assertTrue(ev["follow_up_plan"]["radial_velocity"]["priority"])
            self.assertEqual(ev["pixel_check"]["verdict"], "on_target")
            lc = ev["light_curve"]
            self.assertGreater(len(lc["t_btjd"]), 100)
            self.assertEqual(len(lc["t_btjd"]), len(lc["detrended_ppm"]))
            self.assertEqual(len(lc["t_btjd"]), len(lc["residual_ppm"]))
            self.assertLess(min(lc["detrended_ppm"]), -300.0)
            self.assertIn("t14_days", ev)
            self.assertEqual((results_dir / "single_event_viewer.json").read_text(),
                             (web_dir / "single_event_viewer.json").read_text())
            self.assertEqual(json.loads((results_dir / "single_event_viewer.json").read_text()), rebuilt)
            self.assertEqual(rebuilt["events"][0]["pixel_check"]["verdict"], "off_target")

    def test_repo_event_viewer_payload_matches_results_and_candidates(self):
        results = json.loads((config.RESULTS_DIR / "single_event_viewer.json").read_text())
        web = json.loads((config.WEB_DATA_DIR / "single_event_viewer.json").read_text())
        long_p = json.loads((config.RESULTS_DIR / "longsearch.json").read_text())
        self.assertEqual(results, web)
        self.assertEqual(results["counts"]["n_viewers"], len(results["events"]))
        self.assertIn("input_signature", results)
        self.assertEqual(results["input_signature"]["candidates"][0]["evidence_fingerprint"],
                         next(c["evidence_fingerprint"] for c in long_p["single_transit_candidates"]
                              if c["id"] == results["input_signature"]["candidates"][0]["id"]))
        ranked_single = [r for r in long_p["candidate_ranking"] if r["kind"] == "single_transit"]
        self.assertEqual(results["counts"]["n_ranked_single_transits"], len(ranked_single))
        self.assertEqual(results["counts"]["n_viewers"], len(ranked_single))
        self.assertTrue(any(e["id"] == "OSO-045" and e["sector"] == 32 for e in results["events"]))
        for ev in results["events"]:
            self.assertEqual(ev["follow_up_plan"]["priority_order"],
                             ["pixel_centroid", "radial_velocity"])
            self.assertIsNotNone(ev["pixel_check"])
            self.assertTrue(ev["pixel_check"]["verdict"])
            self.assertGreater(len(ev["light_curve"]["t_btjd"]), 100)
            self.assertIsNotNone(ev["score_low"])
            self.assertIsNotNone(ev["score_high"])
        oso045 = next(e for e in results["events"] if e["id"] == "OSO-045" and e["sector"] == 32)
        self.assertEqual(oso045["pixel_check"]["verdict"], "on_target")
        self.assertEqual(oso045["follow_up_plan"]["pixel_centroid"]["priority"], "high")
        self.assertIn("pixel-centroid", oso045["follow_up_plan"]["order_note"].lower())
        self.assertLessEqual(oso045["score"], oso045["score_high"])
        self.assertGreaterEqual(oso045["score"], oso045["score_low"])
        o273 = next(e for e in results["events"] if e["id"] == "OSO-273" and e["sector"] == 108)
        self.assertEqual(o273["pixel_check"]["verdict"], "off_target")
        self.assertTrue(o273["follow_up_plan"]["pixel_centroid"]["priority"].startswith("low"))
        self.assertTrue(o273["follow_up_plan"]["radial_velocity"]["priority"].startswith("hold"))
        self.assertIn("off target", o273["follow_up_plan"]["order_note"].lower())
        self.assertGreater(len(o273["light_curve"]["t_btjd"]), 100)


    def test_search_config_changes_output_and_runs_through_search(self):
        base = longsearch._normalise_search_config()
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            results_dir, web_dir, proc_dir = root / "results", root / "web", root / "proc"
            for d in (results_dir, web_dir, proc_dir):
                d.mkdir()
            self._write(proc_dir, 701, 5, self._arrays(2003.4, 0.0018, seed=11))
            rec = {"id": "OSO-911", "tic": 701, "label": "unflagged_survey", "stellar": {"radius_rsun": 1.0}}
            with mock.patch.object(longsearch, "PROC_DIR", proc_dir):
                base_evs = longsearch._search_star(rec, search_config=base)[0]
                win_evs = longsearch._search_star(rec, search_config={**base, "window_days": 2.4})[0]
                ap_evs = longsearch._search_star(
                    rec, search_config={**base, "aperture": {**base["aperture"], "in_frac": 0.35}}
                )[0]
            self.assertTrue(base_evs)
            self.assertNotEqual(json.dumps(base_evs, sort_keys=True), json.dumps(win_evs, sort_keys=True))
            self.assertNotEqual(json.dumps(base_evs, sort_keys=True), json.dumps(ap_evs, sort_keys=True))

            # run_longsearch stores and uses an explicit config in a limited run.
            (results_dir / "vetted_raw.json").write_text(json.dumps([{
                "id": "OSO-911", "tic": 701, "ra": 1.0, "dec": 2.0, "status": "ok",
                "label": "unflagged_survey", "sectors_used": [5], "sectors_expected": [5],
                "unflagged_survey": True, "stellar": {"radius_rsun": 1.0}, "signal": None,
                "bls": None, "extension": None,
            }]))
            with mock.patch.object(config, "RESULTS_DIR", results_dir), \
                 mock.patch.object(config, "WEB_DATA_DIR", web_dir), \
                 mock.patch.object(longsearch, "PROC_DIR", proc_dir):
                limited = longsearch.run_longsearch(limit=1, validate=False)
                self.assertEqual(limited["settings"]["search_config"]["window_days"], base["window_days"])
                variant_cfg = {**base, "window_days": 2.4}
                limited_v = longsearch.run_longsearch(limit=1, validate=False, search_config=variant_cfg)
                self.assertEqual(limited_v["settings"]["search_config"]["window_days"], 2.4)
                self.assertNotEqual(json.dumps(limited["events"], sort_keys=True),
                                    json.dumps(limited_v["events"], sort_keys=True))
                # A sensitivity result selected before the scan drives the active search config.
                captured = {}

                def spy(record, search_config=None):
                    captured["config"] = longsearch._normalise_search_config(search_config)
                    return original_search(record, search_config=search_config)

                original_search = longsearch._search_star
                sens_stub = {"selected": "window_2.4", "selected_config": variant_cfg,
                             "variants": [], "baseline": [], "error": None}
                inj_stub = {"method": "stub", "summary": [], "cells": [], "n_sectors": 0,
                            "sectors": [], "positions_fraction": [], "durations_hours": [],
                            "depths_ppm": [], "runtime_s": 0.0}
                (results_dir / "longsearch.limit1.json").unlink()
                with mock.patch.object(longsearch, "_search_star", side_effect=spy), \
                     mock.patch.object(longsearch, "_sensitivity_pass", return_value=sens_stub), \
                     mock.patch.object(longsearch, "_injection_recovery", return_value=inj_stub), \
                     mock.patch.object(longsearch, "_data_integrity_checks", return_value={"passed": True}):
                    selected_payload = longsearch.run_longsearch(limit=1, validate=True)
                self.assertEqual(captured["config"]["window_days"], 2.4)
                self.assertEqual(selected_payload["settings"]["search_config"]["window_days"], 2.4)
                self.assertEqual(selected_payload["validation"]["search_config_used"]["window_days"], 2.4)

    def test_lower_threshold_selection_and_repeat_check(self):
        def rows(rec):
            return [{"depth_ppm": d, "n": 120, "n_recovered": r, "n_background": 5,
                     "n_background_sites": 15, "n_clean": r}
                    for d, r in zip((300.0, 600.0, 1200.0, 2400.0), rec)]
        accepted = {"name": "det_6.75", "decision": "accepted", "summary": rows((2, 17, 54, 70))}
        rejected_bigger = {"name": "pool_2.75", "decision": "rejected", "summary": rows((3, 20, 58, 75))}
        self.assertEqual(secondlook._select_validated_variant([rejected_bigger, accepted])["name"], "det_6.75")
        self.assertIsNone(secondlook._select_validated_variant([rejected_bigger]))
        self.assertIn("det_6.75", [name for name, _ in secondlook._threshold_variants(longsearch._default_search_config())])
        p = json.loads((config.RESULTS_DIR / "longsearch.json").read_text())
        singles = {s["id"]: s for s in p["single_transit_candidates"]}
        for target in ("OSO-273", "OSO-045"):
            rep = secondlook._repeat_check(singles[target], longsearch._default_search_config(),
                                           coincidence_events=p["events"])
            self.assertEqual(rep["n_repeat_candidates"], 0)
            self.assertIn("No dip in Sectors 108 and 109 passes the detection cut", rep["interpretation"])
            for ev in rep["events"]:
                if ev["similar_to_primary"]:
                    self.assertTrue(ev["common_mode"])
                    self.assertFalse(ev["repeat_candidate"])

    def test_secondlook_payload_and_validation_rule(self):
        path = config.RESULTS_DIR / "secondlook.json"
        web_path = config.WEB_DATA_DIR / "secondlook.json"
        self.assertTrue(path.exists())
        self.assertEqual(path.read_bytes(), web_path.read_bytes())
        p = json.loads(path.read_text())
        self.assertIn("secondlook.json", payloads.SHARED_PAYLOAD_NAMES)
        self.assertEqual(p["schema_version"], 3)
        self.assertFalse(p["planet_confirmation"])
        self.assertIn("planet confirmation", p["not_confirmed_note"].lower())
        self.assertIn("none is a planet confirmation", p["not_confirmed_note"].lower())
        val = p["thresholds_validation"]
        self.assertEqual(val["grid"]["n_sectors"], 10)
        self.assertIn("det_6.75", val["accepted"])
        self.assertEqual(val["selected"], "det_6.75")
        self.assertEqual(val["selected_config"]["detection_snr"], 6.75)
        self.assertEqual(val["selected_config"]["pool_snr"], 3.5)
        self.assertIsNone(val["error"])
        by_name = {v["name"]: v for v in val["variants"]}
        for name, v in by_name.items():
            self.assertEqual(len(v["summary"]), 4)
            if name == "det_6.75":
                self.assertEqual(v["decision"], "accepted")
                self.assertEqual([int(r["n_recovered"]) for r in v["summary"]], [2, 17, 54, 70])
                self.assertEqual([int(r["n_background"]) for r in v["summary"]], [5, 7, 6, 7])
                self.assertEqual([int(r["n_background_sites"]) for r in v["summary"]], [15, 14, 13, 11])
            else:
                self.assertEqual(v["decision"], "rejected")
                self.assertIn("background", v["reason"])
        unflagged = p["unflagged_search"]
        self.assertEqual(unflagged["status"], "validated_lower_threshold_not_promoted")
        self.assertTrue(unflagged["validation_passed"])
        self.assertFalse(unflagged["promoted"])
        self.assertFalse(unflagged["diagnostic_only"])
        self.assertEqual(unflagged["n_stars"], 193)
        self.assertEqual(unflagged["n_sectors_searched"], 386)
        self.assertEqual(unflagged["config"]["detection_snr"], 6.75)
        self.assertEqual(unflagged["n_new_events_vs_canonical"], len(unflagged["new_events"]) + unflagged["new_events_truncated"])
        for ev in unflagged["new_events"]:
            self.assertTrue(ev["diagnostic_only"] is False)
            self.assertTrue(ev["promoted"] is False)
            self.assertIs(ev["planet_confirmation"], False)
            self.assertEqual(ev["confirmation_status"], "not_a_planet_confirmation")
            self.assertNotEqual(ev["classification"], "confirmed")
            self.assertIsInstance(ev["pixel_check"], dict)
            self.assertTrue(ev["pixel_check"].get("verdict"))
            self.assertIs(ev["pixel_check"].get("planet_confirmation"), False)
        for pair in unflagged["new_long_period_candidates"]:
            self.assertIs(pair["planet_confirmation"], False)
            self.assertIs(pair["pixel_check"]["planet_confirmation"], False)
        ext = p["extended_validation"]
        self.assertTrue(ext["accepted"])
        self.assertEqual(ext["selected"], "det_6.75")
        self.assertIsNone(ext["error"])
        self.assertEqual(ext["grid"]["n_sectors"], 18)
        self.assertEqual(ext["grid"]["n_pinned_sectors"], 10)
        self.assertEqual(ext["grid"]["n_random_sectors"], 8)
        self.assertEqual(len(ext["grid"]["positions_fraction"]), 4)
        self.assertEqual(ext["grid"]["durations_hours"], [1.92, 2.88, 4.08, 6.0, 7.92, 12.0])
        self.assertEqual(ext["grid"]["depths_ppm"], [150.0, 300.0, 600.0, 1200.0, 2400.0])
        self.assertEqual(ext["grid"]["n_injections_per_config"], 2160)
        self.assertEqual(ext["grid"]["n_variants_tested"], 6)
        draw = ext["grid"]["sector_draw"]
        self.assertEqual(draw["seed"], extended.EXTENDED_RANDOM_SEED)
        self.assertEqual(len(draw["drawn_keys"]), 8)
        self.assertGreater(len(draw["population"]), 8)
        self.assertEqual(len({r["key"] for r in draw["population"]}), len(draw["population"]))
        self.assertFalse(set(draw["exclude_keys"]) & set(draw["drawn_keys"]))
        self.assertEqual(extended.redraw_random_keys(draw), draw["drawn_keys"])
        self.assertEqual({r["key"] for r in ext["grid"]["sectors"]
                          if r["source"] == "random"}, set(draw["drawn_keys"]))
        stress = ext["grid"]["noisy_stress"]
        self.assertEqual(stress["n_sectors"], 6)
        self.assertEqual(len(stress["positions_fraction"]), 6)
        self.assertEqual(stress["depths_ppm"], [150.0, 300.0, 600.0])
        self.assertEqual(stress["n_injections_per_config"], 648)
        self.assertIn("is the only variant accepted on both grids", ext["rejected_variant_note"])
        self.assertEqual(ext["rejected_variants_passing_extended"], [])
        self.assertEqual(len(ext["rejected_variants"]), 4)
        self.assertEqual(len(ext["variants"]), 5)
        self.assertEqual({v["name"] for v in ext["variants"]} - {"det_6.75"},
                         {v["name"] for v in ext["rejected_variants"]})
        self.assertEqual(len(ext["baseline"]["summary"]), 5)
        self.assertEqual(len(ext["baseline"]["noisy_stress"]["summary"]), 3)
        for v in ext["variants"] + [ext["baseline"]]:
            self.assertIn("noisy_stress", v)
            self.assertEqual(len(v["noisy_stress"]["summary"]), 3)
            self.assertEqual(len(v["summary"]), 5)
            self.assertEqual(len(v["by_noise_tier"]), 15)
            self.assertEqual(len(v["by_duration"]), 6)
        tiers = {r["noise_tier"] for r in ext["grid"]["sectors"]}
        self.assertEqual(tiers, {"quiet", "medium", "noisy"})
        self.assertTrue(all(r["noise_ppm"] and r["noise_ppm"] > 300 for r in ext["grid"]["sectors"]))
        self.assertEqual(ext["comparison"]["decision"], "accepted")
        self.assertGreater(ext["comparison"]["gain"], 0)
        self.assertEqual({r["tier"] for r in ext["variant"]["by_noise_tier"]}, {"quiet", "medium", "noisy"})
        self.assertEqual(len(ext["variant"]["by_duration"]), 6)
        self.assertEqual(len(ext["variant"]["summary"]), 5)
        self.assertEqual(len(ext["baseline"]["summary"]), 5)
        self.assertEqual(unflagged["status"], "validated_lower_threshold_not_promoted")
        self.assertTrue(unflagged["extended_validation_passed"])
        self.assertEqual(unflagged["n_new_single_dips_pixel_checked"], 0)
        self.assertEqual(p["counts"]["n_extended_validation_sectors"], 18)
        self.assertEqual(p["counts"]["n_extended_validation_accepted"], 1)
        self.assertEqual(p["counts"]["n_extended_validation_variants_tested"], 6)
        self.assertEqual(p["counts"]["n_extended_noisy_stress_sectors"], 6)
        self.assertEqual(p["counts"]["n_extended_validation_rejected_passing"],
                         len(ext["rejected_variants_passing_extended"]))
        self.assertEqual(p["counts"]["n_new_single_dips_pixel_checked"], 0)
        maps = p["common_mode_maps"]
        self.assertEqual(len(maps), 12)
        self.assertEqual(p["counts"]["n_common_mode_maps"], 12)
        self.assertEqual(p["counts"]["n_common_mode_map_mismatches"], 0)
        self.assertEqual(Counter(m["kind"] for m in maps), {"new_lower_threshold_dip": 10, "excluded_similar_dip": 2})
        self.assertEqual(len({m["key"] for m in maps}), 12)
        for m in maps:
            self.assertTrue(m["matches_n_coincident"], m["key"])
            self.assertEqual(m["n_stars_mapped"], m["n_coincident"])
            self.assertEqual(len(m["stars"]), m["n_coincident"])
            self.assertTrue(any(s["is_target"] for s in m["stars"]))
            self.assertTrue(m["window_days"] > 0 and m["min_stars"] >= 3)
        by_kind = {m["key"]: m for m in maps}
        for ev in unflagged["new_events"]:
            key = f"{ev['id']}-{ev['sector']}-{ev['tc_btjd']:.3f}"
            self.assertIn(key, by_kind)
            self.assertEqual(by_kind[key]["n_coincident"], ev["n_coincident"])
            self.assertEqual(by_kind[key]["pool"], "unflagged_secondlook_refined_events")
        checks = {c["id"]: c for c in p["repeat_checks"]}
        for cid, c in checks.items():
            excluded = [e for e in c["events"] if e["similar_to_primary"] and not e["repeat_candidate"]]
            self.assertEqual(len(excluded), 1)
            key = f"{cid}-{excluded[0]['sector']}-{excluded[0]['tc_btjd']:.3f}"
            self.assertIn(key, by_kind)
            self.assertEqual(by_kind[key]["kind"], "excluded_similar_dip")
            self.assertEqual(by_kind[key]["n_coincident"], excluded[0]["n_coincident"])
            self.assertEqual(by_kind[key]["pool"], "canonical_reported_events")
        self.assertEqual(by_kind[next(k for k in by_kind if k.startswith("OSO-273-"))]["n_coincident"], 20)
        self.assertEqual(by_kind[next(k for k in by_kind if k.startswith("OSO-045-"))]["n_coincident"], 10)
        self.assertEqual(set(checks), {"OSO-273", "OSO-045"})
        for cid, c in checks.items():
            self.assertEqual(c["sectors_checked"], [108, 109])
            self.assertEqual(c["n_repeat_candidates"], 0)
            self.assertTrue(c["sector_coverage"])
            self.assertFalse(any(e["repeat_candidate"] for e in c["events"]))
        self.assertTrue(any(e["common_mode"] and e["similar_to_primary"] for e in checks["OSO-273"]["events"]))
        self.assertEqual(p["counts"]["n_repeat_targets_checked"], 2)
        self.assertEqual(p["counts"]["n_lower_threshold_variants_accepted"], 1)
        # Guarded review queue export: every new dip with its map and pixel guard.
        q_path = config.RESULTS_DIR / "review_queue.json"
        q_web = config.WEB_DATA_DIR / "review_queue.json"
        self.assertTrue(q_path.exists() and q_web.exists())
        self.assertEqual(q_path.read_bytes(), q_web.read_bytes())
        self.assertTrue(q_path.is_symlink() and q_web.is_symlink())
        q = json.loads(q_path.read_text())
        self.assertEqual(q["schema_version"], 1)
        self.assertIs(q["planet_confirmation"], False)
        self.assertIn("not a planet confirmation", q["guard_text"].lower())
        self.assertEqual(q["counts"]["n_entries"], len(unflagged["new_events"]))
        self.assertEqual(q["counts"]["n_planet_confirmations"], 0)
        self.assertEqual(q["counts"]["n_entries_with_common_mode_map"], len(unflagged["new_events"]))
        self.assertEqual(q["counts"]["n_common_mode_map_mismatches"], 0)
        self.assertEqual(q["counts"]["n_single_transit_candidates"], 0)
        self.assertEqual(q["source_secondlook_sha256"], hashlib.sha256(path.read_bytes()).hexdigest())
        for entry in q["entries"]:
            self.assertIs(entry["promoted"], False)
            self.assertIs(entry["planet_confirmation"], False)
            self.assertIs(entry["pixel_check"]["planet_confirmation"], False)
            self.assertEqual(entry["guard"], "not a planet confirmation")
            self.assertEqual(entry["follow_up_status"], "review_queue_only_not_promoted")
            self.assertTrue(entry["common_mode_map_attached"])
            self.assertIs(entry["common_mode_matches_n_coincident"], True)
            self.assertIsNotNone(entry["common_mode_map"])
            self.assertEqual(entry["pixel_check"]["verdict"], "not_applicable")
        q_text = q_path.read_text().lower()
        for phrase in ("planet is confirmed", "confirmed as a planet", "planet confirmed",
                       "confirmed planet candidate", "confirmed as an exoplanet"):
            self.assertNotIn(phrase, q_text)
        self.assertTrue(changes.history_in_sync(config.RESULTS_DIR)[0])

    def test_coverage_map_flags_missing_and_short_sectors(self):
        with tempfile.TemporaryDirectory() as td:
            proc_dir = pathlib.Path(td)
            t_full, flux, resid, c1, c2 = self._arrays(2003.4, 0.0012)
            self._write(proc_dir, 702, 5, (t_full, flux, resid, c1, c2))
            # A sector that covers only 10 days is short (under 75% of 27.4 days).
            keep = t_full < t_full[0] + 10.0
            self._write(proc_dir, 702, 6, (t_full[keep], flux[keep], resid[keep], c1[keep], c2[keep]))
            with mock.patch.object(longsearch, "PROC_DIR", proc_dir):
                cov = longsearch._coverage_map(702, [5, 6, 7])
                ms = longsearch._multi_sector_check_single(
                    {"sector": 5, "tc": 2003.4, "t14": 0.17, "depth": 0.0012, "depth_err": 4e-5,
                     "snr": 10.0, "resid_ok": True, "common_mode": False, "centroid_hard": False,
                     "ephemeris_match": None}, [], {5: (2003.0, 2030.0), 6: (2030.0, 2040.0)},
                    missing_sectors=[7],
                )
                longsearch._add_coverage_to_multi(ms, 702, [5, 6, 7])
        states = {r["sector"]: r for r in cov}
        self.assertTrue(states[5]["present"] and not states[5]["short"])
        self.assertTrue(states[6]["short"] and "short_span" in states[6]["short_reason"])
        self.assertTrue(states[7]["missing"] and not states[7]["present"] and states[7]["short_reason"] == "missing")
        self.assertEqual(ms["short_sectors"], [6])
        self.assertEqual(ms["n_short_sectors"], 1)
        self.assertEqual(ms["missing_sectors"], [7])
        self.assertEqual(ms["n_missing_sectors"], 1)
        self.assertEqual(len(ms["coverage_map"]), 3)
        # Canonical candidates carry coverage maps; OSO-045 has short sectors.
        p = json.loads((config.RESULTS_DIR / "longsearch.json").read_text())
        for cand in p["single_transit_candidates"] + p["long_period_candidates"]:
            ms_c = cand["multi_sector"]
            self.assertTrue(ms_c.get("coverage_map"))
            self.assertEqual(ms_c["n_short_sectors"], len(ms_c["short_sectors"]))
            self.assertEqual(ms_c["n_missing_sectors"], len(ms_c["missing_sectors"]))
        o045 = next(c for c in p["single_transit_candidates"] if c["id"] == "OSO-045")
        self.assertEqual(o045["multi_sector"]["short_sectors"], [108, 109])

    def test_viewer_off_target_never_confirmed_anywhere(self):
        on_px = {"verdict": "on_target", "offset_px": 0.05, "offset_snr": 0.6, "amplitude_snr": 4.0}
        off_px = {"verdict": "off_target", "offset_px": 3.69, "offset_snr": 10.2, "amplitude_snr": 9.4}
        cand = {"snr": 13.0, "planet_like": True, "implied_radius_rjup": 0.8}
        on_plan = eventviewer._follow_up_plan(cand, on_px)
        off_plan = eventviewer._follow_up_plan(cand, off_px)
        self.assertIs(on_plan["planet_confirmation"], False)
        self.assertIs(off_plan["planet_confirmation"], False)
        self.assertEqual(on_plan["confirmation_status"], "not_a_planet_confirmation")
        self.assertEqual(off_plan["confirmation_status"], "off_target_not_a_planet_confirmation")
        self.assertIn("not a planet confirmation", off_plan["confirmation_note"].lower())
        positive = ("planet is confirmed", "confirmed as a planet", "planet confirmed",
                    "confirmed planet candidate", "confirmed as an exoplanet")
        off_text = " ".join(str(v) for v in off_plan.values()).lower()
        for phrase in positive:
            self.assertNotIn(phrase, off_text)
        self.assertTrue(off_plan["radial_velocity"]["priority"].startswith("hold"))
        self.assertIn("off target", off_plan["order_note"].lower())

        viewer = json.loads((config.RESULTS_DIR / "single_event_viewer.json").read_text())
        self.assertEqual((config.RESULTS_DIR / "single_event_viewer.json").read_bytes(),
                         (config.WEB_DATA_DIR / "single_event_viewer.json").read_bytes())
        for ev in viewer["events"]:
            self.assertIs(ev["planet_confirmation"], False)
            self.assertIs(ev["follow_up_plan"]["planet_confirmation"], False)
            self.assertIn("not a planet confirmation", ev["follow_up_plan"]["confirmation_note"].lower())
            if ev["pixel_check"]["verdict"] == "off_target":
                self.assertEqual(ev["confirmation_status"], "off_target_not_a_planet_confirmation")
                self.assertTrue(ev["follow_up_plan"]["pixel_centroid"]["priority"].startswith("low"))
                self.assertTrue(ev["follow_up_plan"]["radial_velocity"]["priority"].startswith("hold"))
            else:
                self.assertEqual(ev["confirmation_status"], "not_a_planet_confirmation")
        o273 = next(e for e in viewer["events"] if e["id"] == "OSO-273")
        self.assertEqual(o273["pixel_check"]["verdict"], "off_target")
        self.assertEqual(o273["confirmation_status"], "off_target_not_a_planet_confirmation")
        home = " ".join((pathlib.Path(__file__).resolve().parents[1] / "web/app/page.tsx").read_text().split())
        self.assertIn("not a planet confirmation", home)
        self.assertIn("SectorCoverage", home)
        self.assertIn("ranking-pixel-verdict", home)
        # Browser tests: viewer interactions and phone coverage checks are wired into npm and CI.
        root = pathlib.Path(__file__).resolve().parents[1]
        package = json.loads((root / "web/package.json").read_text())
        self.assertIn("node tests/viewer.mjs", package["scripts"]["test:viewer"])
        self.assertIn("node tests/ranking-phone.mjs", package["scripts"]["test:phone"])
        workflow = (root / ".github/workflows/browser-test.yml").read_text()
        self.assertIn("npm run test:phone", workflow)
        self.assertIn("npm run test:viewer", workflow)
        viewer_test = (root / "web/tests/viewer.mjs").read_text()
        for phrase in ("OSO-273", "OSO-045", "viewer-readout", "Hover: t = ", "Standard residual (0.75 d)",
                       "Hide 2-min points", "Compare other detrending", "Full window",
                       "viewer-pixel-check", "viewer-pixel-verdict", "followup-pixel-priority",
                       "followup-rv-priority", "followup-confirmation-note", "not a planet confirmation",
                       "off target", "hold until imaging rules out the off-target source"):
            self.assertIn(phrase, viewer_test)
        phone_test = (root / "web/tests/ranking-phone.mjs").read_text()
        for phrase in ("coverage_map", "ranking-coverage-", "data-coverage-state", "not a planet confirmation"):
            self.assertIn(phrase, phone_test)

    def test_repeat_check_positive_control_and_diagnostic_fallback(self):
        long_p = json.loads((config.RESULTS_DIR / "longsearch.json").read_text())
        cand = next(c for c in long_p["single_transit_candidates"] if c["id"] == "OSO-273")
        base = longsearch._default_search_config()
        fake_paths = [(108, pathlib.Path("fake108")), (109, pathlib.Path("fake109"))]
        fake_data = {"t": np.linspace(4290.0, 4317.0, 100), "flux": np.ones(100),
                     "resid": np.zeros(100), "cent1": np.zeros(100), "cent2": np.zeros(100)}

        def fake_refine(t, y, resid, c1, c2, tc, sector, aperture_kw=None):
            return {
                "tc": float(cand["tc_btjd"]) if int(sector) == 108 else 4319.0,
                "t14": float(cand["t14_days"]),
                "depth": float(cand["depth_ppm"]) * 1e-6,
                "depth_err": float(cand["depth_err_ppm"]) * 1e-6,
                "snr": 13.0 if int(sector) == 108 else 12.0,
                "resid_ok": True, "resid_snr": 10.0, "coverage": 0.9,
                "centroid_hard": False, "flags": [],
            }

        def mocked_run(coincidence_events):
            with mock.patch.object(longsearch, "_star_sector_files", return_value=fake_paths), \
                 mock.patch.object(longsearch, "_load_sector", return_value=fake_data), \
                 mock.patch.object(longsearch, "detrend_long", return_value=(fake_data["t"], fake_data["flux"])), \
                 mock.patch.object(longsearch, "_scan_sector", return_value=[{"tc": 4319.0, "snr_mf": 20.0}]), \
                 mock.patch.object(longsearch, "_refine_duration_search", side_effect=fake_refine), \
                 mock.patch.object(longsearch, "_classify_event", side_effect=lambda rec, ev: ev.update(
                     classification="single_transit_candidate")):
                return secondlook._repeat_check(cand, base, coincidence_events=coincidence_events)

        positive = mocked_run([])
        self.assertEqual(positive["n_repeat_candidates"], 1)
        self.assertEqual(positive["repeat_candidates"][0]["sector"], 109)
        self.assertTrue(positive["repeat_candidates"][0]["repeat_candidate"])
        self.assertFalse(positive["repeat_candidates"][0]["is_primary_event"])
        self.assertIn("not a planet confirmation", positive["interpretation"].lower())
        # Three nearby shallow canonical events make the dip common mode and exclude it.
        coincidence = [{"id": f"OSO-9{i}", "sector": 109, "tc_btjd": 4319.02,
                        "depth_ppm": 500.0, "snr": 7.0, "star_label": "inconsistent_signal"}
                       for i in range(3)]
        excluded = mocked_run(coincidence)
        self.assertEqual(excluded["n_repeat_candidates"], 0)
        self.assertGreaterEqual(len(excluded["events"]), 1)
        self.assertTrue(any(e["common_mode"] and e["similar_to_primary"] for e in excluded["events"]))
        self.assertIn("common mode", excluded["interpretation"].lower())

        # Canonical OSO-045 payload wording names the excluded common-mode similar dip.
        p = json.loads((config.RESULTS_DIR / "secondlook.json").read_text())
        o045 = next(c for c in p["repeat_checks"] if c["id"] == "OSO-045")
        self.assertEqual(o045["n_similar_sub_threshold"], 0)
        self.assertIn("1 similar dip(s) were excluded (1 common mode", o045["interpretation"])

        # A validation pool failure falls back to the mildest lower-threshold variant, pool_3.0.
        class BoomPool:
            def __init__(self, *a, **k):
                pass
            def __enter__(self):
                return self
            def __exit__(self, *a):
                return False
            def map(self, *a, **k):
                raise RuntimeError("pool down")

        with mock.patch.object(secondlook, "ProcessPoolExecutor", BoomPool):
            out = secondlook._validate_lower_thresholds(
                base, [], selected=[(107, 100656225, pathlib.Path("fake"))]
            )
        self.assertIsNone(out["selected"])
        self.assertIn("pool down", out["error"])
        self.assertEqual(out["diagnostic_variant"], "pool_3.0")
        self.assertEqual(out["diagnostic_config"]["pool_snr"], 3.0)
        self.assertEqual(out["diagnostic_config"]["detection_snr"], 7.0)

    def test_cli_verifies_shared_payloads_and_signature_tracks_variants(self):
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            results, web = root / "results", root / "web"
            results.mkdir()
            web.mkdir()
            (results / "summary.json").write_text(json.dumps({"a": 1}))
            (web / "summary.json").write_text(json.dumps({"a": 2}))
            ns = types.SimpleNamespace(command="fake", verbose=False, func=lambda args: None)
            with mock.patch.object(cli, "build_parser") as bp, \
                 mock.patch.object(cli.logging, "basicConfig"):
                bp.return_value.parse_args.return_value = ns
                with mock.patch.object(config, "RESULTS_DIR", results), \
                     mock.patch.object(config, "WEB_DATA_DIR", web):
                    with self.assertRaises(SystemExit) as ctx:
                        cli.main([])
            self.assertIn("summary.json", str(ctx.exception))
            self.assertIn("differs", str(ctx.exception))
        lp = json.loads((config.RESULTS_DIR / "longsearch.json").read_text())
        sig1 = secondlook._input_signature(lp)
        with mock.patch.object(secondlook, "LOWER_THRESHOLD_SPECS",
                               (("det_6.75", {"pool_snr": 3.5, "detection_snr": 6.8}),)):
            sig2 = secondlook._input_signature(lp)
        self.assertNotEqual(sig1["sha256"], sig2["sha256"])
        with mock.patch.object(secondlook, "REPEAT_SECTORS", (108,)):
            sig3 = secondlook._input_signature(lp)
        self.assertNotEqual(sig1["sha256"], sig3["sha256"])


if __name__ == "__main__":
    unittest.main()
