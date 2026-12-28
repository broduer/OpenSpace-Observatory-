"""Extended-baseline follow-up with other public TESS sectors.

For every star flagged in the two-sector survey (sectors 108 + 109), this
module collects all other public SPOC 2-minute light curves available on MAST
S3, stitches them into one multi-year light curve, refines the candidate
ephemerides with a local Box Least Squares search on the longer baseline, and
re-runs the vetting tests.

The purpose is to add transits to short-baseline candidates and to test
whether their periods hold over years. A period that only lined up inside the
54-day survey window will not stay phase-coherent, and predicted transits in
other sectors will show no dip.
"""

from __future__ import annotations

import json
import logging
import time
import traceback
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

import numpy as np
from astropy.timeseries import BoxLeastSquares

from . import classify, config, tess, transit
from .utils import robust_sigma, utc_now_iso

log = logging.getLogger("oso")

EXT_CACHE = config.CACHE_DIR / "ext"
EXT_SECTORS_CACHE = EXT_CACHE / "sectors"
EXT_RAW_PATH = config.RESULTS_DIR / "vetted_raw.json"
EXT_BASE_PATH = config.RESULTS_DIR / "vetted_54d.json"

# Local period-refinement settings.
REFINE_HALF_WIDTH_FRACTION = 0.015   # search +/-1.5% in frequency around each candidate
REFINE_MIN_HALF_WIDTH_PER_BASELINE = 3.0
REFINE_STEPS_PER_BASELINE = 5.0      # coarse frequency step = 1 / (5 * baseline)
REFINE_DURATION_SCALES = (0.75, 1.0, 1.3)


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text())


def _write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=1, default=_json_default))


def _json_default(obj: Any) -> Any:
    if isinstance(obj, np.integer):
        return int(obj)
    if isinstance(obj, np.floating):
        f = float(obj)
        return f if np.isfinite(f) else None
    if isinstance(obj, np.ndarray):
        return obj.tolist()
    return str(obj)


# ---------------------------------------------------------------------------
# Sector discovery and light-curve assembly
# ---------------------------------------------------------------------------

def discover_extra_sectors(tic: int, cfg: config.SurveyConfig, refresh: bool = False) -> list[int]:
    """Return all public SPOC 2-minute sectors for this TIC except 108 and 109."""
    path = EXT_SECTORS_CACHE / f"tic_{int(tic)}.json"
    if path.exists() and not refresh:
        try:
            return [int(s) for s in _read_json(path)]
        except Exception:
            pass
    excluded = {cfg.companion_sector, cfg.primary_sector}
    sectors = [s for s in range(1, cfg.latest_sector) if s not in excluded]
    products = tess.list_tid_products(tic, sectors=sectors, workers=10, timeout=15.0)
    found = sorted({int(p["sector"]) for p in products})
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(found))
    except Exception:
        pass
    return found


def load_extended_lightcurve(
    tic: int,
    cfg: config.SurveyConfig,
    refresh_sectors: bool = False,
) -> dict[str, Any]:
    """Load, clean, flatten and stitch sectors 108 + 109 and every other public sector."""
    extra_expected = discover_extra_sectors(tic, cfg, refresh=refresh_sectors)
    failed: list[dict[str, Any]] = []
    base = tess.get_tic_lightcurves(
        tic, cfg, sectors=[cfg.companion_sector, cfg.primary_sector], max_sectors=2,
    )
    for err in base.get("errors") or []:
        failed.append({"sector": None, "error": err, "stage": "survey sectors"})
    procs: list[dict[str, Any]] = list(base.get("processed") or [])
    base_sectors = sorted(int(p["meta"].get("sector") or 0) for p in procs)

    extra_used: list[int] = []
    if extra_expected:
        products = tess.list_tid_products(tic, sectors=extra_expected, workers=8, timeout=20.0)
        by_sector = {int(p["sector"]): p for p in products}
        for sector in sorted(extra_expected):
            product = by_sector.get(sector)
            if product is None:
                failed.append({"sector": sector, "error": "no SPOC 2-minute product listed", "stage": "listing"})
                continue
            proc = tess._load_proc_cache(tic, sector)
            if proc is None:
                try:
                    lc = tess.download_lc(tic, sector, product["filename"])
                    proc = tess.process_single_sector(lc, cfg)
                    if proc is not None:
                        tess._save_proc_cache(tic, sector, proc)
                except Exception as exc:
                    failed.append({"sector": sector, "error": f"{type(exc).__name__}: {exc}", "stage": "download"})
                    proc = None
            if proc is None:
                if not any(f.get("sector") == sector for f in failed):
                    failed.append({"sector": sector, "error": "too few clean cadences", "stage": "cleaning"})
            else:
                procs.append(proc)
                extra_used.append(sector)

    stitched = tess.stitch_sectors(procs)
    return {
        "stitched": stitched,
        "base_sectors": base_sectors,
        "extra_expected": [int(s) for s in extra_expected],
        "extra_used": extra_used,
        "failed": failed,
    }


# ---------------------------------------------------------------------------
# Local ephemeris refinement on the extended baseline
# ---------------------------------------------------------------------------

def _bls_best(
    bls: BoxLeastSquares,
    f_lo: float,
    f_hi: float,
    df: float,
    durations: list[float],
    max_period: float,
    oversample: int = 5,
) -> dict[str, Any] | None:
    if f_hi <= f_lo or df <= 0:
        return None
    freqs = np.arange(f_lo, f_hi + 0.5 * df, df)
    freqs = freqs[freqs > 0]
    if len(freqs) == 0:
        return None
    periods = 1.0 / freqs
    keep = (periods >= 0.2) & (periods <= max_period)
    if not np.any(keep):
        return None
    periods = periods[keep]
    res = bls.power(periods, np.asarray(durations, dtype=float), objective="snr", oversample=oversample)
    power = np.nan_to_num(np.asarray(res.power, dtype=float), nan=-1.0, posinf=-1.0, neginf=-1.0)
    i = int(np.argmax(power))
    vals = [float(res.period[i]), float(res.transit_time[i]), float(res.duration[i]),
            float(res.depth[i]), float(res.depth_snr[i]), float(res.power[i])]
    if not all(np.isfinite(vals)):
        return None
    return {
        "period": vals[0], "t0": vals[1], "duration": vals[2], "depth": vals[3],
        "depth_snr": vals[4], "power": vals[5], "n_periods": int(len(periods)),
    }


def refine_ephemeris(
    time: np.ndarray,
    flux: np.ndarray,
    sigma: float,
    base_period: float,
    base_duration: float,
) -> dict[str, Any] | None:
    """Phase-coherent local BLS refinement of one period on the extended baseline."""
    t = np.asarray(time, dtype=float)
    y = np.asarray(flux, dtype=float)
    if len(t) < 200 or base_period <= 0 or not np.isfinite(sigma) or sigma <= 0:
        return None
    baseline = float(t[-1] - t[0])
    max_period = baseline / 2.05
    if base_period > max_period * 1.02:
        return None
    f0 = 1.0 / base_period
    half = max(REFINE_HALF_WIDTH_FRACTION * f0, REFINE_MIN_HALF_WIDTH_PER_BASELINE / baseline)
    coarse_df = 1.0 / (REFINE_STEPS_PER_BASELINE * baseline)
    durations = sorted({round(float(np.clip(base_duration * scale, 0.02, 0.5)), 5)
                        for scale in REFINE_DURATION_SCALES})
    bls = BoxLeastSquares(t, y, np.full_like(y, sigma))
    coarse = _bls_best(bls, f0 - half, f0 + half, coarse_df, durations, max_period)
    if coarse is None:
        return None
    # Fine pass around the coarse peak to pin down the period over the full baseline.
    fc = 1.0 / coarse["period"]
    fine_df = coarse_df / 4.0
    fine = _bls_best(bls, fc - 2.0 * coarse_df, fc + 2.0 * coarse_df, fine_df, durations, max_period)
    best = fine or coarse
    n_tested = coarse["n_periods"] + ((fine or {}).get("n_periods") or 0)
    # Ultra-fine pass: over a multi-year baseline the period has to hold phase
    # to a small fraction of the transit duration. Otherwise predicted transit
    # centres drift between the first and last sectors, which smears the local
    # event depths and creates fake epoch-to-epoch depth scatter.
    fu = 1.0 / best["period"]
    ultra_half = 2.0 * fine_df
    target_step = 0.05 * float(best["duration"]) / (float(best["period"]) * baseline)
    ultra_step = max(target_step, 1e-8)
    n_ultra = int(np.floor(2.0 * ultra_half / ultra_step)) + 1
    if n_ultra > 161:
        n_ultra = 161
    if n_ultra < 5:
        n_ultra = 5
    ultra_step = 2.0 * ultra_half / (n_ultra - 1)
    ultra = _bls_best(bls, fu - ultra_half, fu + ultra_half, ultra_step, durations, max_period)
    used_step = ultra_step
    if ultra is not None:
        best = ultra
        n_tested += ultra["n_periods"]
    else:
        used_step = fine_df
    best.update({
        "base_period_days": float(base_period),
        "base_duration_hours": float(base_duration * 24.0),
        "n_periods_tested": int(n_tested),
        "half_width_fraction": float(half / f0),
        "frequency_step": float(used_step),
        "baseline_days": baseline,
    })
    return best


def candidate_periods_from_record(old: dict[str, Any]) -> list[dict[str, Any]]:
    """Build the list of candidate ephemerides to refine from a 54-day record."""
    out: list[dict[str, Any]] = []

    def add(period: Any, duration_hours: Any, tag: str, is_primary_base: bool = False) -> None:
        try:
            p = float(period)
        except (TypeError, ValueError):
            return
        if not np.isfinite(p) or p <= 0.2:
            return
        for item in out:
            if abs(p - item["period"]) / item["period"] < 0.01:
                if is_primary_base:
                    item["is_primary_base"] = True
                return
        try:
            dur_h = float(duration_hours) if duration_hours else 3.6
        except (TypeError, ValueError):
            dur_h = 3.6
        if not np.isfinite(dur_h) or dur_h <= 0:
            dur_h = 3.6
        out.append({"period": p, "duration_hours": dur_h, "source": tag, "is_primary_base": is_primary_base})

    signal = old.get("signal") or {}
    p0 = signal.get("period_days")
    dur0 = signal.get("duration_hours")
    has_primary = bool(p0) and signal.get("t0") is not None
    if has_primary:
        add(p0, dur0, "primary", is_primary_base=True)
        add(2.0 * float(p0), dur0, "2x primary")
    for i, alt in enumerate(old.get("alternates") or []):
        add(alt.get("period_days"), dur0, f"alternate {i + 1}")
    for i, peak in enumerate(((old.get("bls") or {}).get("peaks") or [])[:5]):
        add(peak.get("period"), peak.get("duration", 0.15) * 24.0, f"follow-up BLS peak {i + 1}")
    return out


# ---------------------------------------------------------------------------
# Extended-baseline vetting of one target
# ---------------------------------------------------------------------------

def _evaluate_candidate(
    t: np.ndarray, y: np.ndarray, sector: np.ndarray,
    base: dict[str, Any], sigma: float,
) -> dict[str, Any] | None:
    refined = refine_ephemeris(t, y, sigma, base["period"], base["duration_hours"] / 24.0)
    if refined is None:
        return None
    events = transit.measure_events(t, y, refined["period"], refined["t0"], refined["duration"], sector=sector)
    summary = transit.summarize_events(events)
    return {
        "peak": refined,
        "summary": summary,
        "source": base["source"],
        "is_primary_base": base["is_primary_base"],
        "base_period_days": base["period"],
        "base_duration_hours": base["duration_hours"],
    }


def _choose_primary(candidates: list[dict[str, Any]]) -> tuple[dict[str, Any] | None, str]:
    """Pick the extended ephemeris: a periodic signal needs >= 2 detected epochs."""
    detected = [
        c for c in candidates
        if (c["summary"].get("n_detections") or 0) >= 2
        and (c["summary"].get("mean_depth") or 0) > 0
        and (c["summary"].get("mean_depth_err") or 0) > 0
    ]
    if detected:
        # Rank by the significance of the mean local event depth, not by the BLS
        # peak power: a period that predicts extra epochs where no dip is present
        # gets a lower mean depth, so the true period (for example 2x a period
        # halved by the survey) wins even if its raw BLS SNR is slightly lower.
        best = max(detected, key=lambda c: (c["summary"].get("depth_snr") or -1e9,
                                            c["summary"].get("n_detections") or 0,
                                            c["peak"].get("depth_snr") or 0.0))
        return best, "periodic_signal"
    if not candidates:
        return None, "none"
    primary = next((c for c in candidates if c.get("is_primary_base")), candidates[0])
    return primary, "no_periodic_signal"


def _candidate_public(cand: dict[str, Any], chosen: bool) -> dict[str, Any]:
    peak, summ = cand["peak"], cand["summary"]
    md, me = summ.get("mean_depth"), summ.get("mean_depth_err")
    return {
        "base_period_days": cand["base_period_days"],
        "period_days": peak["period"],
        "t0": peak["t0"],
        "duration_hours": peak["duration"] * 24.0,
        "bls_depth_ppm": peak["depth"] * 1e6,
        "bls_snr": peak["depth_snr"],
        "depth_ppm": md * 1e6 if md is not None else None,
        "depth_err_ppm": me * 1e6 if me is not None else None,
        "depth_snr": summ.get("depth_snr"),
        "n_transits": summ.get("n_transits"),
        "n_detections": summ.get("n_detections"),
        "depth_chi2_red": summ.get("depth_chi2_red"),
        "depth_rms_fraction": summ.get("depth_rms_fraction"),
        "odd_even_sigma": summ.get("odd_even_sigma"),
        "source": cand["source"],
        "chosen": chosen,
    }


def _alternate_public(cand: dict[str, Any]) -> dict[str, Any]:
    peak, summ = cand["peak"], cand["summary"]
    md, me = summ.get("mean_depth"), summ.get("mean_depth_err")
    return {
        "period_days": peak["period"],
        "base_period_days": cand["base_period_days"],
        "snr": summ.get("depth_snr"),
        "bls_snr": peak["depth_snr"],
        "depth_ppm": md * 1e6 if md is not None else None,
        "n_transits": summ.get("n_transits"),
        "n_detections": summ.get("n_detections"),
        "odd_even_sigma": summ.get("odd_even_sigma"),
        "secondary_snr_half": None,
        "ingress_frac": None,
        "source": cand["source"],
    }


def _initial_summary(old: dict[str, Any]) -> dict[str, Any]:
    sig = old.get("signal") or {}
    return {
        "label": old.get("label"), "confidence": old.get("confidence"),
        "period_days": sig.get("period_days"), "t0": sig.get("t0"),
        "duration_hours": sig.get("duration_hours"), "snr": sig.get("snr"),
        "depth_ppm": sig.get("depth_ppm"), "n_transits": sig.get("n_transits"),
        "sectors_used": old.get("sectors_used"),
        "baseline_days": old.get("baseline_days"),
    }


def extend_one(old: dict[str, Any], cfg: config.SurveyConfig, force: bool = False) -> dict[str, Any]:
    """Extended-baseline re-vetting of one flagged star (cached per TIC)."""
    tic = int(old["tic"])
    cache_file = EXT_CACHE / f"tic_{tic}.json"
    if cache_file.exists() and not force:
        try:
            cached = _read_json(cache_file)
            if cached.get("status") == "ok" and (cached.get("extension") or {}).get("status"):
                return cached
        except Exception:
            pass

    try:
        loaded = load_extended_lightcurve(tic, cfg)
        stitched = loaded["stitched"]
        extra_used = loaded["extra_used"]
        extra_expected = loaded["extra_expected"]
        failed = loaded["failed"]
        initial = _initial_summary(old)
        extension: dict[str, Any] = {
            "status": "no_extra_sectors",
            "extra_sectors": extra_used,
            "extra_sectors_expected": extra_expected,
            "extra_failed": failed,
            "n_extra_sectors": len(extra_used),
            "n_extra_sectors_expected": len(extra_expected),
            "initial": initial,
        }

        if not extra_used:
            rec = _unchanged_record(dict(old), extension)
            return _save(cache_file, rec)

        t = stitched["time"]
        flux = stitched["flux"]
        sector_arr = stitched["sector"]
        resid_ppm = stitched["resid"] * 1e6
        sigma = robust_sigma(stitched["resid"])
        all_sectors = stitched["sectors"]
        extension.update({
            "all_sectors": all_sectors,
            "n_sectors": len(all_sectors),
            "n_points_extended": stitched["n_points"],
            "baseline_days_extended": stitched["baseline_days"],
            "baseline_years_extended": stitched["baseline_days"] / 365.25,
        })
        stellar = old.get("stellar") or {}
        bases = candidate_periods_from_record(old)

        candidates: list[dict[str, Any]] = []
        for base in bases:
            cand = _evaluate_candidate(t, flux, sector_arr, base, sigma)
            if cand is not None:
                candidates.append(cand)
        chosen, mode = _choose_primary(candidates)

        # Base record for the extension: extended light curve bookkeeping, but
        # the 54-day classification unless the extended analysis is conclusive.
        common = {
            **{k: v for k, v in old.items() if k not in ("extension", "id")},
            "sectors_used": all_sectors,
            "per_sector_lightcurves": stitched["per_sector"],
            "baseline_days": stitched["baseline_days"],
            "n_points": stitched["n_points"],
        }

        if chosen is None:
            extension["status"] = "no_transit_candidate"
            extension["note"] = ("No transit-shaped candidate was available to refine; the star keeps its "
                                 "54-day classification (variability or known object).")
            rec = _unchanged_record(common, extension)
            return _save(cache_file, rec)

        chosen_summary = chosen["summary"]
        n_cov = int(chosen_summary.get("n_transits") or 0)
        if mode == "no_periodic_signal" and n_cov < 2:
            extension["status"] = "not_covered"
            extension["note"] = ("The extra sectors add no usable data at the predicted transit times, so the "
                                 "54-day result is kept unchanged.")
            extension["candidates_evaluated"] = [
                _candidate_public(c, c is chosen) for c in candidates
            ]
            rec = _unchanged_record(common, extension)
            return _save(cache_file, rec)

        peak_ext = chosen["peak"]
        vet_ext = transit.vet_transit_signal(
            t, flux, peak_ext["period"], peak_ext["t0"], peak_ext["duration"], peak_ext["depth"],
            stellar=stellar, sector=sector_arr, cent1=stitched["cent1"], cent2=stitched["cent2"],
            sigma=sigma, do_secondary=True,
        )
        lst = old.get("ls")
        cls = classify.classify_candidate(
            tic, stellar, peak_ext, vet_ext, old.get("known") or {}, old.get("gaia_variability"),
            all_sectors, cfg, ls=lst,
        )
        vcls = None
        if cls["label"] not in ("planet_candidate", "eclipsing_binary_candidate", "known_object", "reported_candidate"):
            vcls = old.get("variability_candidate") or classify.classify_variability(
                tic, lst, old.get("known") or {}, old.get("gaia_variability"), cfg,
            )
        label, confidence, reason, flags = cls["label"], cls["confidence"], cls["reason"], cls["flags"]
        signal, rp = cls["signal"], cls["planet_if_on_target"]
        if vcls is not None and label == "weak_signal":
            label, confidence, reason, flags = vcls["label"], vcls["confidence"], vcls["reason"], vcls["flags"]
            signal, rp = vcls["signal"], vcls["planet_if_on_target"]
        is_variable = label == "variable_candidate"

        sig_old = old.get("signal") or {}
        old_p = sig_old.get("period_days")
        new_p = peak_ext["period"]
        period_change = ((new_p - float(old_p)) / float(old_p)) if old_p else None
        events = vet_ext.get("events") or {}
        extension.update({
            "status": "ok",
            "mode": mode,
            "refined": {
                "period_days": new_p,
                "period_change_fraction": period_change,
                "t0": peak_ext["t0"],
                "duration_hours": peak_ext["duration"] * 24.0,
                "bls_depth_ppm": peak_ext["depth"] * 1e6,
                "bls_snr": peak_ext["depth_snr"],
                "depth_ppm": events.get("mean_depth") * 1e6 if events.get("mean_depth") is not None else None,
                "depth_err_ppm": events.get("mean_depth_err") * 1e6 if events.get("mean_depth_err") is not None else None,
                "depth_snr": events.get("depth_snr"),
                "n_transits": events.get("n_transits"),
                "n_detections": events.get("n_detections"),
                "depth_chi2_red": events.get("depth_chi2_red"),
                "depth_rms_fraction": events.get("depth_rms_fraction"),
                "source": chosen["source"],
                "base_period_days": chosen["base_period_days"],
            },
            "transits_initial": sig_old.get("n_transits"),
            "transits_extended": events.get("n_transits"),
            "new_transits": (int(events.get("n_transits") or 0) - int(sig_old.get("n_transits") or 0)),
            "candidates_evaluated": [
                _candidate_public(c, c is chosen) for c in candidates
            ],
        })

        alternates = [_alternate_public(c) for c in candidates if c is not chosen]

        lc_export = None
        if not is_variable and peak_ext.get("period"):
            try:
                lc_export = transit.phase_export(t, resid_ppm, peak_ext["period"], peak_ext["t0"],
                                                 peak_ext["duration"])
            except Exception:
                lc_export = None

        data_sources = [
            (f"TESS SPOC 2-minute PDCSAP light curves, sectors {', '.join(str(s) for s in all_sectors)} "
             f"(MAST); extended baseline with all public SPOC 2-minute sectors available for this star "
             f"({len(extra_used)} extra sector(s))"),
            "NASA Exoplanet Archive TOI and pscomppars tables",
            "Gaia DR3 via VizieR (I/355/gaiadr3 neighbours; I/358 variability and eclipsing binaries; ESA TAP fallback)",
            "AAVSO VSX and ASAS-SN variable-star catalogues via VizieR (CfA mirror)",
            "ExoFOP-TESS target pages",
        ]

        rec = {
            **common,
            "status": "ok",
            "label": label, "confidence": confidence, "reason": reason, "flags": flags,
            "signal": signal,
            "shape": vet_ext.get("shape") if not is_variable else None,
            "secondary": vet_ext.get("secondary") if not is_variable else None,
            "centroid": vet_ext.get("centroid") if not is_variable else None,
            "keplerian": vet_ext.get("keplerian") if not is_variable else None,
            "planet_if_on_target": rp,
            "variability_candidate": vcls,
            "alternates": alternates,
            "lightcurve": lc_export,
            "extension": extension,
            "data_sources": data_sources,
        }
        log.info(
            "Extended TIC %d: %s (%s), P=%s d, transits %s -> %s, SNR=%.1f, sectors=%s",
            tic, label, confidence, f"{new_p:.5f}", sig_old.get("n_transits"), events.get("n_transits"),
            float(peak_ext.get("depth_snr") or 0.0), all_sectors,
        )
        return _save(cache_file, rec)
    except Exception as exc:
        log.exception("Extended baseline failed for TIC %d", tic)
        rec = {
            **old,
            "status": "error",
            "error": f"{type(exc).__name__}: {exc}",
            "traceback": traceback.format_exc()[-1500:],
            "extension": {"status": "error", "error": f"{type(exc).__name__}: {exc}"},
        }
        return _save(cache_file, rec)


def _unchanged_record(common: dict[str, Any], extension: dict[str, Any]) -> dict[str, Any]:
    """Keep a 54-day result but bring its flags and confidence under current rules."""
    flags = [dict(f) for f in (common.get("flags") or [])]
    label, confidence, reason = classify.coherence_postprocess(
        flags, common.get("label"), common.get("confidence"), common.get("reason") or "",
        ((common.get("signal") or {}).get("n_transits")),
    )
    return {**common, "flags": flags, "label": label, "confidence": confidence, "reason": reason,
            "extension": extension}


def _save(cache_file: Path, rec: dict[str, Any]) -> dict[str, Any]:
    try:
        cache_file.parent.mkdir(parents=True, exist_ok=True)
        from .utils import json_clean
        cache_file.write_text(json.dumps(json_clean(rec), separators=(",", ":")))
    except Exception:
        pass
    return rec


# ---------------------------------------------------------------------------
# Batch stage
# ---------------------------------------------------------------------------

def extend_followup(
    cfg: config.SurveyConfig,
    base_records: list[dict[str, Any]] | None = None,
    limit: int | None = None,
    force: bool = False,
    workers: int | None = None,
) -> list[dict[str, Any]]:
    """Re-vet all flagged targets on the extended baseline and rewrite the results."""
    config.ensure_dirs()
    EXT_CACHE.mkdir(parents=True, exist_ok=True)
    EXT_SECTORS_CACHE.mkdir(parents=True, exist_ok=True)

    if base_records is None:
        if not EXT_BASE_PATH.exists():
            source = EXT_RAW_PATH if EXT_RAW_PATH.exists() else None
            if source is None:
                raise FileNotFoundError("No 54-day vetting results found. Run `python -m oso vet` first.")
            base_records = _read_json(source)
            if any("extension" in r for r in base_records):
                raise FileNotFoundError(
                    "results/vetted_raw.json already contains extended-baseline results and the "
                    "54-day backup results/vetted_54d.json is missing. Re-run `python -m oso vet` "
                    "to rebuild the 54-day baseline before `oso extend`.")
            EXT_BASE_PATH.write_text(json.dumps(base_records, indent=1))
        else:
            base_records = _read_json(EXT_BASE_PATH)

    tasks = [r for r in base_records if r.get("status") == "ok"]
    if limit:
        tasks = tasks[:limit]
    workers = workers or cfg.max_vet_workers
    log.info("Extended baseline: %d targets, %d worker(s)", len(tasks), workers)
    t0 = time.time()
    results: list[dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(extend_one, old, cfg, force): int(old["tic"]) for old in tasks}
        done = 0
        for fut in as_completed(futures):
            try:
                results.append(fut.result())
            except Exception as exc:
                results.append({"tic": futures[fut], "status": "error", "error": str(exc)})
            done += 1
            if done % 5 == 0 or done == len(tasks):
                log.info("  extended %d/%d done in %.0f s", done, len(tasks), time.time() - t0)
    results.sort(key=classify.ranking_key)
    for i, rec in enumerate(results, start=1):
        rec["id"] = f"OSO-{i:03d}"
    EXT_RAW_PATH.write_text(json.dumps(results, indent=1, default=_json_default))
    status_counts: dict[str, int] = {}
    for r in results:
        st = (r.get("extension") or {}).get("status", "missing")
        status_counts[st] = status_counts.get(st, 0) + 1
    log.info("Extended baseline finished in %.0f s: %d targets; extension status=%s",
             time.time() - t0, len(results), status_counts)
    return results
