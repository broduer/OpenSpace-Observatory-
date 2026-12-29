"""Fast unit tests for the OSO science core (no network access required)."""

from __future__ import annotations

import csv
import json
import math
import pathlib
import tempfile
import unittest
from unittest import mock

import numpy as np
from astropy.io import fits

from oso import classify, cli, config, extension, followup, longsearch, pixel, report, tess, transit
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
             mock.patch.object(cli.extension, "extend_followup") as run:
            self.assertEqual(cli.main(["extend", "--limit", "3", "--workers", "2", "--force"]), 0)
        run.assert_called_once_with(config.DEFAULT_CONFIG, limit=3, force=True, workers=2)

    def test_cli_extend_defaults(self):
        with mock.patch.object(cli.logging, "basicConfig"), \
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
            (results / "pixel_check.json").write_text(json.dumps({
                "candidates": [{"id": "OSO-900", "verdict": "inconclusive"}],
            }))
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
                with mock.patch.object(longsearch, "_injection_recovery", return_value=stub_validation):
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
            self.assertEqual(cell["recovery_rate"], cell["n_recovered"] / cell["n"])
        self.assertEqual(by_depth[2400]["n_recovered"], 2)
        self.assertEqual(by_depth[2400]["n_clean"], 2)
        self.assertAlmostEqual(by_depth[2400]["median_depth_fraction"], 1.0, delta=0.25)
        self.assertLessEqual(by_depth[300]["n_recovered"], by_depth[2400]["n_recovered"])
        self.assertEqual(len(inj["summary"]), 2)
        self.assertEqual([row["depth_ppm"] for row in inj["summary"]], [2400.0, 300.0])
        self.assertIn("three positions", inj["method"])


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
        self.assertEqual(scope["n_stars"], 163)
        self.assertEqual(scope["n_stars_with_sectors"], 163)
        self.assertEqual(scope["n_sectors_searched"], 799)
        self.assertEqual(scope["n_cadences"], 12332546)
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
        self.assertTrue(any(s["id"] == "OSO-050" for s in singles))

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
        candidates = [s for s in p["single_transit_candidates"] if s["id"] == "OSO-050"]
        self.assertEqual(len(candidates), 1)
        oso050 = candidates[0]
        self.assertEqual((oso050["sector"], oso050["star_label"]), (5, "inconsistent_signal"))
        self.assertAlmostEqual(oso050["tc_btjd"], 1444.062, delta=0.01)
        self.assertAlmostEqual(oso050["duration_hours"], 6.94, delta=0.3)
        self.assertAlmostEqual(oso050["depth_ppm"], 881.0, delta=25.0)
        self.assertAlmostEqual(oso050["snr"], 23.6, delta=1.0)
        self.assertTrue(oso050["planet_like"])
        self.assertLess(oso050["implied_radius_rjup"], 2.5)
        new_pairs = [c for c in p["long_period_candidates"] if c["classification"] == "long_period_candidate"]
        self.assertEqual(p["new_long_period_candidates"], new_pairs)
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
        self.assertIn("193 unflagged survey stars were not scanned", caveats)
        self.assertIn("32.5% at 1200 ppm", caveats)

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
            self.assertAlmostEqual(cell["recovery_rate"], cell["n_recovered"] / cell["n"], places=9)
            self.assertAlmostEqual(cell["clean_rate"], cell["n_clean"] / cell["n"], places=9)
        self.assertEqual(len(inj["summary"]), len(inj["depths_ppm"]))
        for row, depth in zip(inj["summary"], inj["depths_ppm"]):
            rows = [c for c in inj["cells"] if abs(c["depth_ppm"] - depth) < 1e-6]
            self.assertAlmostEqual(row["depth_ppm"], depth)
            self.assertEqual(row["n"], sum(c["n"] for c in rows))
            self.assertEqual(row["n_recovered"], sum(c["n_recovered"] for c in rows))
            self.assertEqual(row["n_clean"], sum(c["n_clean"] for c in rows))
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


if __name__ == "__main__":
    unittest.main()
