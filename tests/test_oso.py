"""Fast unit tests for the OSO science core (no network access required)."""

from __future__ import annotations

import math
import unittest

import numpy as np

from oso import classify, config, extension, followup, tess, transit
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
        import json
        import pathlib
        import tempfile
        from unittest import mock
        with tempfile.TemporaryDirectory() as td:
            tmp = pathlib.Path(td)
            raw = tmp / "vetted_raw.json"
            raw.write_text(json.dumps([{"tic": 1, "status": "ok", "extension": {"status": "ok"}}]))
            with mock.patch.object(extension, "EXT_BASE_PATH", tmp / "vetted_54d.json"), \
                 mock.patch.object(extension, "EXT_RAW_PATH", raw):
                with self.assertRaises(FileNotFoundError):
                    extension.extend_followup(config.DEFAULT_CONFIG, force=True)


if __name__ == "__main__":
    unittest.main()
