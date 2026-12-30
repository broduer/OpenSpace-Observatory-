"""Validation: positive control, single-sector and multi-year injection-recovery tests."""

from __future__ import annotations

import json
import logging
import math
import time
from collections import Counter
from pathlib import Path
from typing import Any

import numpy as np
from scipy.ndimage import shift as nd_shift

from . import catalog, classify, config, extension, pipeline, pixel, tess, transit
from .utils import json_clean, robust_sigma, utc_now_iso

log = logging.getLogger("oso")

VALIDATION_PATH = config.RESULTS_DIR / "validation.json"
VETTED_RAW_PATH = config.RESULTS_DIR / "vetted_raw.json"

MULTI_YEAR_PERIOD_BINS = (
    {"key": "3-5 d", "lo": 3.0, "hi": 5.0, "center": 3.9},
    {"key": "5-10 d", "lo": 5.0, "hi": 10.0, "center": 7.1},
    {"key": "10-20 d", "lo": 10.0, "hi": 20.0, "center": 14.2},
    {"key": "20-40 d", "lo": 20.0, "hi": 40.0, "center": 28.3},
)
MULTI_YEAR_TRANSIT_BINS = (
    {"key": "1-4", "min": 1, "max": 4},
    {"key": "5-9", "min": 5, "max": 9},
    {"key": "10-19", "min": 10, "max": 19},
    {"key": "20+", "min": 20, "max": None},
)
MULTI_YEAR_PLANET_DEPTHS_PPM = (300.0, 600.0, 1200.0)
MULTI_YEAR_BINARY_DEPTHS_PPM = (3000.0, 6000.0, 12000.0)
MULTI_YEAR_BLEND_DEPTHS_PPM = (3000.0, 6000.0, 12000.0, 24000.0)
MULTI_YEAR_BINARY_SUBTYPES = ("secondary_eclipse", "odd_even", "v_shape")
MULTI_YEAR_BLEND_NEIGHBOR_OFFSET_PX = 3.0
MULTI_YEAR_BLEND_PIXEL_SECTOR = 108
MULTI_YEAR_BLEND_PIXEL_OFFSET_FRACTION = (0.8, 0.6)
MULTI_YEAR_ARCSEC_PER_PIXEL = 21.0
MULTI_YEAR_DURATION_MIN_DAYS = 0.05
MULTI_YEAR_DURATION_MAX_DAYS = 0.22
MULTI_YEAR_V_SHAPE_FLAT_FRACTION = 0.02
MULTI_YEAR_SECONDARY_RATIO = 0.30
MULTI_YEAR_ODD_EVEN_SCALE = 0.55
MULTI_YEAR_BLIND_PLANET_DEPTHS_PPM = (600.0,)
MULTI_YEAR_BLIND_PERIOD_BINS = ("3-5 d", "5-10 d", "10-20 d")
MULTI_YEAR_BLIND_SECTORS = (108, 109)
MULTI_YEAR_PIXEL_NOISE_SEED = 20261230


def _positive_control(cfg: config.SurveyConfig, n_toi: int = 5) -> dict[str, Any]:
    cats = catalog.fetch_catalogs()
    primary = catalog.ensure_sector_resources(cfg.primary_sector)
    files = {f["tic"]: f["filename"] for f in primary["files"]}

    pool: list[dict[str, Any]] = []
    for r in cats["toi"]:
        tic = int(r["tid"]) if r.get("tid") is not None else None
        if tic is None or tic not in files:
            continue
        if r.get("tfopwg_disp") not in ("CP", "KP"):
            continue
        period, depth, tmag = r.get("pl_orbper"), r.get("pl_trandep"), r.get("st_tmag")
        if period is None or depth is None or tmag is None:
            continue
        if 1.0 <= period <= 10.0 and 500.0 <= depth <= 30000.0 and 8.0 <= tmag <= 11.5:
            pool.append(r)
    pool.sort(key=lambda r: (float(r["pl_orbper"]), int(r["tid"])))
    chosen: list[dict[str, Any]] = []
    used_bins: set[int] = set()
    for r in pool:
        b = int(float(r["pl_orbper"]) * 2)
        if b in used_bins:
            continue
        chosen.append(r)
        used_bins.add(b)
        if len(chosen) >= n_toi:
            break
    for r in pool:
        if len(chosen) >= n_toi:
            break
        if r not in chosen:
            chosen.append(r)

    cases: list[dict[str, Any]] = []
    for r in chosen:
        tic = int(r["tid"])
        p_toi = float(r["pl_orbper"])
        depth_toi_ppm = float(r["pl_trandep"])
        case: dict[str, Any] = {
            "tic": tic, "toi": r.get("toi"), "disposition": r.get("tfopwg_disp"),
            "tmag": r.get("st_tmag"), "toi_period_days": p_toi, "toi_depth_ppm": depth_toi_ppm,
            "sector": cfg.primary_sector,
        }
        try:
            lc = tess.download_lc(tic, cfg.primary_sector, files[tic])
            proc = tess.process_single_sector(lc, cfg)
            if proc is None:
                raise RuntimeError("too few clean cadences")
            bls = transit.find_bls_peaks(
                proc["time"], proc["flat"], cfg.pmin, cfg.pmax, cfg.durations,
                frequency_factor=cfg.frequency_factor, oversample=cfg.oversample,
                min_power=cfg.peak_min_snr, max_peaks=5, refine_top=3,
            )
            peaks = [p.as_dict() for p in bls["peaks"]]
            case["peaks"] = peaks[:3]
            case["survey_flat_scatter_ppm"] = proc["flat_scatter"] * 1e6
            best = None
            best_rel = None
            for p in peaks:
                rel = abs(p["period"] - p_toi) / p_toi
                if best_rel is None or rel < best_rel:
                    best_rel, best = rel, p
            if best is None:
                case.update({"recovered": False, "note": "no BLS peak above threshold"})
            else:
                vet = transit.vet_transit_signal(
                    proc["time"], proc["flat"], best["period"], best["t0"], best["duration"],
                    best["depth"], sigma=bls.get("sigma"),
                )
                mean_depth = (vet.get("events") or {}).get("mean_depth")
                case.update({
                    "matched_period_days": best["period"],
                    "period_rel_error": best_rel,
                    "matched_snr": best["depth_snr"],
                    "matched_depth_ppm": mean_depth * 1e6 if mean_depth else None,
                    "depth_ratio": (mean_depth * 1e6 / depth_toi_ppm) if mean_depth else None,
                    "recovered": bool(best_rel is not None and best_rel <= 0.02
                                      and best["depth_snr"] >= cfg.detection_snr),
                })
        except Exception as exc:
            case.update({"recovered": False, "error": f"{type(exc).__name__}: {exc}"})
        cases.append(case)
        log.info("  positive control TOI %s (TIC %d): %s", r.get("toi"), tic,
                 "RECOVERED" if case.get("recovered") else "not recovered")
    recovered = sum(1 for c in cases if c.get("recovered"))
    return {
        "method": ("Known confirmed/known TOIs (CP/KP) with periods 1-10 d and depths 500-30000 ppm are "
                   "run through the identical primary-sector search; recovery requires a BLS peak within "
                   "2% of the TOI period at SNR >= the detection threshold."),
        "summary": {"total": len(cases), "recovered": recovered},
        "cases": cases,
    }


def _injection_recovery(cfg: config.SurveyConfig, n_stars: int = 8, seed: int = 4242) -> dict[str, Any]:
    records = []
    if pipeline.RAW_PATH.exists():
        records = json.loads(pipeline.RAW_PATH.read_text())
    ok_map = {int(r["tic"]): r for r in records if r.get("status") == "ok"}
    sample = [t for t in pipeline.load_sample(only_selected=True) if t["tic"] in ok_map
              and (ok_map[t["tic"]].get("flat_scatter_ppm") or 1e9) < 900.0]
    if not sample:
        sample = [t for t in pipeline.load_sample(only_selected=True) if t["tic"] in ok_map]
    if not sample:
        return {"method": "skipped: no processed survey light curves", "summary": [], "cases": []}
    idx = np.linspace(0, len(sample) - 1, min(n_stars, len(sample))).astype(int)
    stars = [sample[i] for i in idx]
    rng = np.random.default_rng(seed)
    depths_ppm = (300.0, 600.0, 1200.0)
    cases: list[dict[str, Any]] = []
    t_start = time.time()
    for star in stars:
        tic = int(star["tic"])
        try:
            lc = tess.download_lc(tic, cfg.primary_sector, star["filename_s109"])
            proc = tess.clean_lc(lc, cfg.min_clean_points)
            if proc is None:
                continue
        except Exception as exc:
            log.warning("Injection star TIC %d download failed: %s", tic, exc)
            continue
        t, f = proc["time"], proc["flux"]
        radius = float(star["radius_rsun"])
        for depth_ppm in depths_ppm:
            depth = depth_ppm * 1e-6
            period = float(rng.uniform(1.5, 8.0))
            t0 = float(t[0] + rng.uniform(0.0, 1.0) * period)
            duration = float(np.clip(0.10 * (period / 3.7) ** (1.0 / 3.0) * radius ** (2.0 / 3.0), 0.05, 0.20))
            phase = ((t - t0 + 0.5 * period) % period) - 0.5 * period
            shape = transit._trapezoid(phase, 0.0, depth, duration, 0.75, 0.0, 0.0)
            y = f + shape
            flat, _ = tess.flatten(t, y, window_days=cfg.flatten_window_days)
            bls = transit.find_bls_peaks(
                t, flat, cfg.pmin, cfg.pmax, cfg.durations,
                frequency_factor=cfg.frequency_factor, oversample=cfg.oversample,
                min_power=cfg.peak_min_snr, max_peaks=4, refine_top=2,
            )
            peaks = [p.as_dict() for p in bls["peaks"]]
            best = None
            best_rel = None
            for p in peaks:
                rel = abs(p["period"] - period) / period
                if best_rel is None or rel < best_rel:
                    best_rel, best = rel, p
            recovered = bool(best is not None and best_rel <= 0.02 and best["depth_snr"] >= cfg.detection_snr)
            cases.append({
                "tic": tic, "tmag": star.get("tmag_header"), "injected_period_days": period,
                "injected_t0": t0, "injected_duration_hours": duration * 24.0,
                "injected_depth_ppm": depth_ppm, "recovered": recovered,
                "top_peak": peaks[0] if peaks else None,
                "period_rel_error": best_rel, "depth_ratio": (best["depth"] / depth) if best else None,
                "snr": best["depth_snr"] if best else None,
                "flat_scatter_ppm": float(np.std(flat) * 1e6),
            })
            log.info("  injection TIC %d depth %.0f ppm P=%.2f d -> %s (SNR %.1f)",
                     tic, depth_ppm, period, "RECOVERED" if recovered else "missed",
                     best["depth_snr"] if best else 0.0)
    summary = []
    for depth_ppm in depths_ppm:
        sub = [c for c in cases if c["injected_depth_ppm"] == depth_ppm]
        rec = sum(1 for c in sub if c["recovered"])
        summary.append({"depth_ppm": depth_ppm, "n": len(sub), "recovered": rec,
                        "rate": (rec / len(sub)) if sub else None})
    return {
        "method": ("Real cleaned TESS light curves have synthetic trapezoidal transits injected at depths "
                   "of 300, 600 and 1200 ppm (P = 1.5-8 d, physically scaled durations). Recovery requires "
                   "a BLS peak within 2% of the injected period at SNR >= the detection threshold."),
        "summary": summary,
        "cases": cases,
        "runtime_s": time.time() - t_start,
    }


# ---------------------------------------------------------------------------
# Multi-year baseline injection-recovery and false-positive injections
# ---------------------------------------------------------------------------

def _finite_or_none(value: Any, digits: int | None = None) -> float | None:
    try:
        x = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(x):
        return None
    return round(x, digits) if digits is not None else x


def _trapezoid_dip(phase: np.ndarray, duration: float, flat_frac: float = 0.75) -> np.ndarray:
    """Unit-depth periodic dip profile (1 at transit centre, 0 outside)."""
    z = np.abs(np.asarray(phase, dtype=float))
    half = 0.5 * float(duration)
    flat_half = half * float(np.clip(flat_frac, 0.0, 1.0))
    out = np.zeros_like(z)
    if half <= 0:
        return out
    out[z <= flat_half] = 1.0
    ramp = (z > flat_half) & (z < half)
    out[ramp] = (half - z[ramp]) / max(half - flat_half, 1e-12)
    return out


def _periodic_injection(
    time: np.ndarray,
    period: float,
    t0: float,
    depth: float,
    duration: float,
    *,
    flat_frac: float = 0.75,
    secondary_depth: float = 0.0,
    secondary_phase: float = 0.5,
    odd_even_scale: float | None = None,
) -> np.ndarray:
    """Return a flux decrement (negative values) for a periodic injected signal."""
    t = np.asarray(time, dtype=float)
    phase = ((t - t0 + 0.5 * period) % period) - 0.5 * period
    if odd_even_scale is not None:
        epoch = np.floor((t - t0) / period + 0.5).astype(np.int64)
        depths = np.where(epoch % 2 == 0, float(depth), float(depth) * float(odd_even_scale))
        return -depths * _trapezoid_dip(phase, duration, flat_frac)
    signal = -float(depth) * _trapezoid_dip(phase, duration, flat_frac)
    if secondary_depth:
        phase2 = ((t - t0 - float(secondary_phase) * period + 0.5 * period) % period) - 0.5 * period
        signal = signal - float(secondary_depth) * _trapezoid_dip(phase2, duration, flat_frac)
    return signal


def _coverage_score(
    time: np.ndarray, period: float, t0: float, duration: float, cadence: float,
) -> tuple[int, float, int]:
    """Count fully covered transits and partial transits for one ephemeris."""
    t = np.asarray(time, dtype=float)
    t_min, t_max = float(t[0]), float(t[-1])
    k0 = int(math.floor((t_min - t0) / period)) - 1
    k1 = int(math.ceil((t_max - t0) / period)) + 1
    tc = t0 + np.arange(k0, k1 + 1, dtype=float) * period
    tc = tc[(tc >= t_min - 0.5 * duration) & (tc <= t_max + 0.5 * duration)]
    if len(tc) == 0:
        return 0, 0.0, 0
    half = 0.45 * duration
    out_in = 0.65 * duration
    out_out = 2.0 * duration
    li = np.searchsorted(t, tc - half, side="left")
    ri = np.searchsorted(t, tc + half, side="right")
    n_in = np.maximum(ri - li, 0)
    llo = np.searchsorted(t, tc - out_out, side="left")
    lhi = np.searchsorted(t, tc - out_in, side="right")
    n_out_l = np.maximum(lhi - llo, 0)
    rlo = np.searchsorted(t, tc + out_in, side="left")
    rhi = np.searchsorted(t, tc + out_out, side="right")
    n_out_r = np.maximum(rhi - rlo, 0)
    exp_in = max(1.0, 0.9 * duration / cadence)
    exp_out = max(1.0, 1.35 * duration / cadence)
    full = (n_in >= 0.8 * exp_in) & (n_out_l >= 0.4 * exp_out) & (n_out_r >= 0.4 * exp_out)
    return int(full.sum()), float(np.minimum(n_in / exp_in, 1.0).sum()), int(len(tc))


def _choose_transit_epoch(
    time: np.ndarray, period: float, duration: float, phase_hint: float = 0.37,
) -> tuple[float, int, int]:
    t = np.asarray(time, dtype=float)
    cadence = float(np.median(np.diff(t))) if len(t) > 1 else 120.0 / 86400.0
    if not np.isfinite(cadence) or cadence <= 0:
        cadence = 120.0 / 86400.0
    best = None
    for j in range(240):
        ph = (phase_hint + j / 240.0) % 1.0
        t0 = float(t[0] + ph * period)
        n_full, cover, n_total = _coverage_score(t, period, t0, duration, cadence)
        key = (n_full, -(n_total - n_full), cover, -abs(ph - phase_hint))
        if best is None or key > best[0]:
            best = (key, ph, t0, n_full, n_total)
    if best is None:
        return float(t[0]), 0, 0
    ph = float(best[1])
    for scale in (1.0, 0.25, 0.06):
        base_ph = ph
        for j in range(-8, 9):
            ph2 = (base_ph + j * scale / 240.0) % 1.0
            t0 = float(t[0] + ph2 * period)
            n_full, cover, n_total = _coverage_score(t, period, t0, duration, cadence)
            key = (n_full, -(n_total - n_full), cover)
            if key > best[0][:3]:
                best = (key + (0.0,), ph2, t0, n_full, n_total)
        ph = float(best[1])
    return float(best[2]), int(best[3]), int(best[4])


def _select_multi_year_stars(records: list[dict[str, Any]], n_stars: int = 4) -> list[dict[str, Any]]:
    """Pick the quietest weak-signal stars with at least four cached sectors."""
    rows = []
    for r in records:
        ext = r.get("extension") or {}
        if ext.get("status") != "ok":
            continue
        sectors = [int(s) for s in (r.get("sectors_used") or [])]
        if len(sectors) < 4:
            continue
        baseline_years = float(r.get("baseline_days") or 0.0) / 365.25
        if baseline_years < 3.0:
            continue
        stellar = r.get("stellar") or {}
        radius = stellar.get("radius_rsun")
        if radius is None or not np.isfinite(radius) or radius <= 0:
            continue
        tic = int(r["tic"])
        if not all(tess._proc_cache_path(tic, s).exists() for s in sectors):
            continue
        scatters = [
            float(s["flat_scatter_ppm"])
            for s in (r.get("per_sector_lightcurves") or [])
            if s.get("flat_scatter_ppm") is not None and np.isfinite(s["flat_scatter_ppm"])
        ]
        if not scatters:
            continue
        scatter = float(np.median(scatters))
        quiet_rank = 0 if r.get("label") == "weak_signal" else 1
        rows.append((quiet_rank, scatter, -baseline_years, str(r.get("id") or ""), r))
    rows.sort(key=lambda x: x[:4])
    out = []
    for _, scatter, _, _, r in rows[:max(0, int(n_stars))]:
        out.append({
            "id": r.get("id"), "tic": int(r["tic"]), "label": r.get("label"),
            "sectors": [int(s) for s in (r.get("sectors_used") or [])],
            "stellar": r.get("stellar") or {},
            "baseline_years": float(r.get("baseline_days") or 0.0) / 365.25,
            "flat_scatter_ppm": scatter,
        })
    return out


def _load_multi_year_curve(star: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    procs = []
    for sector in star.get("sectors") or []:
        proc = tess._load_proc_cache(int(star["tic"]), int(sector))
        if proc is not None:
            procs.append(proc)
    if len(procs) < 2:
        return [], None
    stitched = tess.stitch_sectors(procs)
    if not stitched or stitched.get("n_points", 0) < 200:
        return [], None
    return procs, stitched


def _multi_year_duration_days(period: float, radius_rsun: Any) -> float:
    radius = float(radius_rsun) if radius_rsun and np.isfinite(radius_rsun) and radius_rsun > 0 else 1.0
    value = 0.10 * (float(period) / 3.7) ** (1.0 / 3.0) * radius ** (2.0 / 3.0)
    return float(np.clip(value, MULTI_YEAR_DURATION_MIN_DAYS, MULTI_YEAR_DURATION_MAX_DAYS))


def _plan_multi_year_ephemerides(
    star: dict[str, Any], stitched: dict[str, Any], star_index: int,
) -> list[dict[str, Any]]:
    time = np.asarray(stitched["time"], dtype=float)
    radius = (star.get("stellar") or {}).get("radius_rsun")
    phase_hint = (0.21 + 0.17 * star_index) % 1.0
    out = []
    for bi, pb in enumerate(MULTI_YEAR_PERIOD_BINS):
        factor = 1.0 + 0.05 * (((star_index * 2 + bi) % 3) - 1)
        period = float(pb["center"] * factor)
        duration = _multi_year_duration_days(period, radius)
        t0, n_full, n_total = _choose_transit_epoch(time, period, duration, phase_hint)
        events = transit.measure_events(time, stitched["flux"], period, t0, duration)
        out.append({
            "period_bin": pb["key"],
            "period_days": period, "t0": t0, "duration_days": duration,
            "duration_hours": duration * 24.0, "n_transits_full": n_full,
            "n_transits_covered": len(events),
        })
    return out


def _inject_multi_year(
    procs: list[dict[str, Any]],
    period: float,
    t0: float,
    duration: float,
    depth_ppm: float,
    injection: str,
    subtype: str | None,
    cfg: config.SurveyConfig,
) -> dict[str, Any]:
    depth = float(depth_ppm) * 1e-6
    flat_frac = MULTI_YEAR_V_SHAPE_FLAT_FRACTION if subtype == "v_shape" else 0.75
    injected = []
    for proc in procs:
        t = proc["time"]
        if injection == "binary" and subtype == "secondary_eclipse":
            signal = _periodic_injection(
                t, period, t0, depth, duration, flat_frac=flat_frac,
                secondary_depth=MULTI_YEAR_SECONDARY_RATIO * depth, secondary_phase=0.5,
            )
        elif injection == "binary" and subtype == "odd_even":
            signal = _periodic_injection(
                t, period, t0, depth, duration, flat_frac=flat_frac,
                odd_even_scale=MULTI_YEAR_ODD_EVEN_SCALE,
            )
        else:
            signal = _periodic_injection(t, period, t0, depth, duration, flat_frac=flat_frac)
        y = proc["flux"] + signal
        flat, trend = tess.flatten(t, y, window_days=cfg.flatten_window_days)
        new_proc = dict(proc)
        new_proc["flux"] = y
        new_proc["flat"] = flat
        new_proc["trend"] = trend
        new_proc["resid"] = flat - 1.0
        new_proc["flat_scatter"] = robust_sigma(flat - 1.0)
        if injection == "blend":
            c1 = np.array(proc["cent1"], dtype=float, copy=True)
            c2 = np.array(proc["cent2"], dtype=float, copy=True)
            phase = ((t - t0 + 0.5 * period) % period) - 0.5 * period
            mask = np.abs(phase) <= 0.45 * duration
            shift_px = depth * MULTI_YEAR_BLEND_NEIGHBOR_OFFSET_PX
            c1[mask] += 0.8 * shift_px
            c2[mask] += 0.6 * shift_px
            new_proc["cent1"] = c1
            new_proc["cent2"] = c2
        injected.append(new_proc)
    return tess.stitch_sectors(injected)


def _run_multi_year_case(
    star: dict[str, Any],
    procs: list[dict[str, Any]],
    ephem: dict[str, Any],
    injection: str,
    depth_ppm: float,
    subtype: str | None,
    cfg: config.SurveyConfig,
) -> dict[str, Any]:
    period = float(ephem["period_days"])
    t0 = float(ephem["t0"])
    duration = float(ephem["duration_days"])
    stitched = _inject_multi_year(procs, period, t0, duration, depth_ppm, injection, subtype, cfg)
    y = stitched["flux"]
    sigma = robust_sigma(stitched["resid"])
    vet = transit.vet_transit_signal(
        stitched["time"], y, period, t0, duration, float(depth_ppm) * 1e-6,
        stellar=star["stellar"], sector=stitched["sector"],
        cent1=stitched["cent1"], cent2=stitched["cent2"], sigma=sigma, do_secondary=True,
    )
    events = vet.get("events") or {}
    secondary = vet.get("secondary") or {}
    shape = vet.get("shape") or {}
    centroid = vet.get("centroid") or {}
    ev_snr = _finite_or_none(events.get("depth_snr")) or 0.0
    peak = {
        "period": period, "t0": t0, "duration": duration,
        "depth": float(depth_ppm) * 1e-6, "depth_snr": ev_snr,
    }
    cl = classify.classify_candidate(
        int(star["tic"]), star["stellar"], peak, vet, {}, None,
        list(star["sectors"]), cfg, ls=None,
    )
    label = cl.get("label") or "weak_signal"
    flags = cl.get("flags") or []
    hard_flags = [f["code"] for f in flags if f.get("severity") == "hard"]
    warning_codes = [f["code"] for f in flags if f.get("severity") == "warning"]
    n_transits = int(events.get("n_transits") or 0)
    n_detections = int(events.get("n_detections") or 0)
    detected = bool(ev_snr >= cfg.detection_snr and n_detections >= 2)
    if injection == "planet":
        recovered = label == "planet_candidate"
    elif injection == "binary":
        recovered = label == "eclipsing_binary_candidate"
    else:
        recovered = label == "blend_candidate"
    mean_depth = events.get("mean_depth")
    sec_depth = secondary.get("depth_half")
    ratio = None
    if mean_depth is not None and sec_depth is not None and float(mean_depth) > 0:
        ratio = float(sec_depth) / float(mean_depth)
    centroid_mag = None
    if centroid:
        centroid_mag = math.hypot(float(centroid.get("dx") or 0.0), float(centroid.get("dy") or 0.0))
    shape_depth = shape.get("depth")
    return {
        "star_id": star["id"], "tic": int(star["tic"]), "injection": injection,
        "binary_subtype": subtype if injection == "binary" else None,
        "injected_depth_ppm": float(depth_ppm),
        "injected_period_days": period, "period_bin": ephem["period_bin"],
        "injected_t0": t0, "injected_duration_hours": duration * 24.0,
        "n_transits": n_transits, "n_transits_full": int(ephem["n_transits_full"]),
        "n_transits_covered": int(ephem["n_transits_covered"]),
        "baseline_years": float(star["baseline_years"]),
        "n_sectors": len(star["sectors"]),
        "label": label, "confidence": cl.get("confidence"),
        "hard_flags": hard_flags, "warning_codes": warning_codes,
        "recovered": bool(recovered), "detected": detected,
        "rejected": bool(label != "planet_candidate"),
        "event_depth_snr": _finite_or_none(ev_snr, 3),
        "measured_depth_ppm": _finite_or_none(mean_depth * 1e6, 1) if mean_depth is not None else None,
        "n_detections": n_detections,
        "odd_even_sigma": _finite_or_none(events.get("odd_even_sigma"), 2),
        "odd_even_fraction": _finite_or_none(events.get("odd_even_fraction"), 3),
        "depth_chi2_red": _finite_or_none(events.get("depth_chi2_red"), 2),
        "depth_rms_fraction": _finite_or_none(events.get("depth_rms_fraction"), 3),
        "secondary_snr_half": _finite_or_none(secondary.get("snr_half"), 2),
        "secondary_snr_best": _finite_or_none(secondary.get("snr"), 2),
        "secondary_phase": _finite_or_none(secondary.get("phase"), 4),
        "secondary_depth_ratio": _finite_or_none(ratio, 3),
        "ingress_frac": _finite_or_none(shape.get("ingress_frac"), 3),
        "shape_depth_ppm": _finite_or_none(shape_depth * 1e6, 1) if shape_depth is not None else None,
        "centroid_significance": _finite_or_none(centroid.get("significance"), 2),
        "centroid_offset_px": _finite_or_none(centroid_mag, 4),
        "injected_centroid_shift_px": _finite_or_none(
            float(depth_ppm) * 1e-6 * MULTI_YEAR_BLEND_NEIGHBOR_OFFSET_PX, 5
        ) if injection == "blend" else None,
        "neighbor_offset_px": MULTI_YEAR_BLEND_NEIGHBOR_OFFSET_PX if injection == "blend" else None,
        "binary_secondary_ratio": MULTI_YEAR_SECONDARY_RATIO if subtype == "secondary_eclipse" else None,
        "binary_odd_even_scale": MULTI_YEAR_ODD_EVEN_SCALE if subtype == "odd_even" else None,
        "v_shape_flat_fraction": MULTI_YEAR_V_SHAPE_FLAT_FRACTION if subtype == "v_shape" else None,
    }


def _run_multi_year_blind_case(
    star: dict[str, Any], procs: list[dict[str, Any]], ephem: dict[str, Any],
    depth_ppm: float, cfg: config.SurveyConfig,
) -> dict[str, Any]:
    """Blind period search: 54-day BLS on sectors 108+109, then multi-year local refinement."""
    t_start = time.time()
    period = float(ephem["period_days"])
    t0 = float(ephem["t0"])
    duration = float(ephem["duration_days"])
    stitched = _inject_multi_year(procs, period, t0, duration, depth_ppm, "planet", None, cfg)
    all_time = np.asarray(stitched["time"], dtype=float)
    all_flux = np.asarray(stitched["flux"], dtype=float)
    sectors = np.asarray(stitched["sector"], dtype=int)
    base_mask = np.isin(sectors, list(MULTI_YEAR_BLIND_SECTORS))
    if not np.any(base_mask):
        base_mask = np.ones(len(sectors), dtype=bool)
    bls = transit.find_bls_peaks(
        all_time[base_mask], all_flux[base_mask], cfg.pmin, cfg.pmax_followup,
        cfg.followup_durations, frequency_factor=cfg.followup_frequency_factor,
        oversample=cfg.oversample, min_power=cfg.peak_min_snr, max_peaks=4, refine_top=2,
    )
    peaks = list(bls.get("peaks") or [])
    ranked = sorted(peaks, key=lambda p: (float(p.power), float(p.depth_snr)), reverse=True)[:1]
    sigma_full = robust_sigma(all_flux - 1.0)
    refined: list[dict[str, Any]] = []
    for peak in ranked:
        ref = extension.refine_ephemeris(
            all_time, all_flux, sigma_full, float(peak.period), float(peak.duration),
        )
        if ref is not None and ref.get("period") is not None and ref.get("depth_snr") is not None:
            refined.append(ref)
    selected: dict[str, Any] | None = None
    if refined:
        best = refined[0]
        selected = {
            "period": float(best["period"]), "t0": float(best["t0"]),
            "duration": float(best["duration"]), "depth": float(best["depth"]),
            "depth_snr": float(best["depth_snr"]), "power": float(best.get("power") or 0.0),
            "n_periods": int(best.get("n_periods_tested") or 0), "refined": True,
        }
    elif ranked:
        top = ranked[0]
        selected = {
            "period": float(top.period), "t0": float(top.t0), "duration": float(top.duration),
            "depth": float(top.depth), "depth_snr": float(top.depth_snr),
            "power": float(top.power), "n_periods": int(bls.get("n_periods") or 0),
            "refined": False,
        }
    sel_period = float(selected["period"]) if selected else None
    rel_error = abs(sel_period - period) / period if sel_period else None
    within = bool(rel_error is not None and rel_error <= 0.02)
    snr = float(selected["depth_snr"]) if selected else None
    blind_recovered = bool(within and snr is not None and snr >= cfg.detection_snr)
    top_raw = ranked[0] if ranked else (peaks[0] if peaks else None)
    return {
        "star_id": star["id"], "tic": int(star["tic"]), "period_bin": ephem["period_bin"],
        "injected_depth_ppm": float(depth_ppm),
        "injected_period_days": _finite_or_none(period, 4),
        "injected_t0": _finite_or_none(t0, 4),
        "injected_duration_hours": _finite_or_none(duration * 24.0, 3),
        "baseline_years": _finite_or_none(star.get("baseline_years"), 2),
        "n_sectors": len(star.get("sectors") or []),
        "search_sectors": [int(s) for s in sorted(set(sectors[base_mask].tolist()))],
        "search_n_periods": int(bls.get("n_periods") or 0),
        "bls_peaks": [
            {"period": _finite_or_none(p.period, 5), "depth_snr": _finite_or_none(p.depth_snr, 2),
             "power": _finite_or_none(p.power, 2)}
            for p in peaks[:4]
        ],
        "blind_initial_period_days": _finite_or_none(float(top_raw.period), 5) if top_raw else None,
        "blind_refined_period_days": _finite_or_none(sel_period, 6),
        "blind_t0": _finite_or_none(selected["t0"], 4) if selected else None,
        "blind_duration_hours": _finite_or_none(selected["duration"] * 24.0, 3) if selected else None,
        "blind_depth_ppm": _finite_or_none(selected["depth"] * 1e6, 1) if selected else None,
        "blind_snr": _finite_or_none(snr, 2),
        "blind_refined": bool(selected and selected.get("refined")),
        "n_refined_candidates": len(refined),
        "period_rel_error": _finite_or_none(rel_error, 6),
        "period_within_2pct": within,
        "blind_period_recovered": blind_recovered,
        "runtime_s": time.time() - t_start,
    }


def _blind_case_known_recovered(case: dict[str, Any]) -> bool:
    return bool(case.get("known_ephemeris_recovered", case.get("known_recovered")))


def _summarize_blind_discovery(cases: list[dict[str, Any]]) -> dict[str, Any]:
    def row(rows: list[dict[str, Any]], **extra: Any) -> dict[str, Any]:
        n = len(rows)
        blind = sum(1 for c in rows if c.get("blind_period_recovered"))
        known = sum(1 for c in rows if _blind_case_known_recovered(c))
        within = sum(1 for c in rows if c.get("period_within_2pct"))
        rels = [float(c["period_rel_error"]) for c in rows if c.get("period_rel_error") is not None]
        return {
            **extra, "n": n,
            "blind_period_recovered": blind,
            "blind_period_rate": (blind / n) if n else None,
            "period_within_2pct": within,
            "period_within_2pct_rate": (within / n) if n else None,
            "known_ephemeris_recovered": known,
            "known_ephemeris_rate": (known / n) if n else None,
            "both_recovered": sum(1 for c in rows if c.get("blind_period_recovered") and _blind_case_known_recovered(c)),
            "blind_only_recovered": sum(1 for c in rows if c.get("blind_period_recovered") and not _blind_case_known_recovered(c)),
            "known_only_recovered": sum(1 for c in rows if _blind_case_known_recovered(c) and not c.get("blind_period_recovered")),
            "max_period_rel_error": max(rels) if rels else None,
        }

    return {
        "overall": row(cases),
        "by_period": [
            row([c for c in cases if c.get("period_bin") == b], period_bin=b)
            for b in MULTI_YEAR_BLIND_PERIOD_BINS
        ],
    }


def _blind_discovery_method(cfg: config.SurveyConfig, n_cases: int, n_stars: int) -> str:
    excluded = [pb["key"] for pb in MULTI_YEAR_PERIOD_BINS if pb["key"] not in MULTI_YEAR_BLIND_PERIOD_BINS]
    bins = ", ".join(MULTI_YEAR_BLIND_PERIOD_BINS)
    excluded_text = ", ".join(excluded) if excluded else "none"
    return (
        f"Blind multi-year period-discovery subset: {int(n_cases)} planet injections at "
        f"{_ppm_list_text(MULTI_YEAR_BLIND_PLANET_DEPTHS_PPM)} ppm for {int(n_stars)} stars in period bins "
        f"{bins}. Each injected multi-year curve is searched blindly with the survey follow-up BLS grid "
        f"({cfg.pmin:g}-{cfg.pmax_followup:g} d, {len(cfg.followup_durations)} durations, frequency factor "
        f"{cfg.followup_frequency_factor:g}, oversampling {cfg.oversample}) on the Sector "
        f"{'/'.join(str(s) for s in MULTI_YEAR_BLIND_SECTORS)} baseline; the top BLS peak (ranked by BLS "
        "power) is then refined with the extended-baseline local BLS on the full stitched multi-year curve "
        "without using the injected period. Recovery means "
        f"the selected refined period is within 2% of the injected period at depth SNR >= "
        f"{cfg.detection_snr:g}. The {excluded_text} bin is excluded because the 54-day baseline cannot "
        "cover two transits above about 27 d and a full multi-year global BLS grid is not run. Labels are not "
        "rerun in this subset; the known-ephemeris rate shown beside it is the label recovery of the same "
        "cases from the full known-ephemeris block."
    )


def _rate_row(cases: list[dict[str, Any]], **extra: Any) -> dict[str, Any]:
    n = len(cases)
    recovered = sum(1 for c in cases if c.get("recovered"))
    detected = sum(1 for c in cases if c.get("detected"))
    rejected = sum(1 for c in cases if c.get("rejected"))
    labels = Counter(str(c.get("label") or "unknown") for c in cases)
    return {
        **extra,
        "n": n,
        "recovered": recovered,
        "rate": (recovered / n) if n else None,
        "detected": detected,
        "detection_rate": (detected / n) if n else None,
        "rejected": rejected,
        "rejection_rate": (rejected / n) if n else None,
        "not_planet_candidate": rejected,
        "not_planet_candidate_rate": (rejected / n) if n else None,
        "label_counts": dict(sorted(labels.items())),
    }


def _transit_bin_key(n_transits: int) -> str | None:
    for tb in MULTI_YEAR_TRANSIT_BINS:
        if n_transits >= tb["min"] and (tb["max"] is None or n_transits <= tb["max"]):
            return tb["key"]
    if MULTI_YEAR_TRANSIT_BINS:
        return MULTI_YEAR_TRANSIT_BINS[0]["key"]
    return None


def _summarize_multi_year_cases(
    cases: list[dict[str, Any]],
    depth_values: tuple[float, ...],
    subtypes: tuple[str, ...] | None = None,
) -> dict[str, Any]:
    summary: dict[str, Any] = {
        "overall": _rate_row(cases),
        "by_depth": [
            _rate_row([c for c in cases if abs(float(c.get("injected_depth_ppm") or 0.0) - d) < 1e-9],
                      depth_ppm=d)
            for d in depth_values
        ],
        "by_period": [
            _rate_row([c for c in cases if c.get("period_bin") == pb["key"]],
                      period_bin=pb["key"], period_min_days=pb["lo"], period_max_days=pb["hi"])
            for pb in MULTI_YEAR_PERIOD_BINS
        ],
        "by_transits": [
            _rate_row([c for c in cases if _transit_bin_key(int(c.get("n_transits") or 0)) == tb["key"]],
                      transits_bin=tb["key"], min_transits=tb["min"], max_transits=tb["max"])
            for tb in MULTI_YEAR_TRANSIT_BINS
        ],
    }
    if subtypes:
        summary["by_subtype"] = [
            _rate_row([c for c in cases if c.get("binary_subtype") == s], subtype=s)
            for s in subtypes
        ]
    return summary


def _binary_diagnostic_pass(
    binary_cases: list[dict[str, Any]], planet_cases: list[dict[str, Any]], cfg: config.SurveyConfig,
) -> dict[str, Any]:
    """Replay two diagnostic conditions on measured cases without changing confirmation rules or labels."""
    def odd_even_flag(case: dict[str, Any]) -> bool:
        sig = case.get("odd_even_sigma")
        frac = case.get("odd_even_fraction")
        return bool(sig is not None and frac is not None
                    and float(sig) > cfg.odd_even_sigma_max and float(frac) > cfg.odd_even_frac_max)

    def v_shape_flag(case: dict[str, Any]) -> bool:
        ing = case.get("ingress_frac")
        return bool(ing is not None and float(ing) > cfg.ingress_frac_max)

    def block(
        subtype: str, description: str, condition: str, flag_fn: Any,
        other_subtypes: tuple[str, ...], thresholds: dict[str, float],
    ) -> dict[str, Any]:
        target = [c for c in binary_cases if c.get("binary_subtype") == subtype]
        current = sum(1 for c in target if c.get("label") == "eclipsing_binary_candidate")
        flagged = sum(1 for c in target if flag_fn(c))
        misses = [c for c in target if c.get("label") != "eclipsing_binary_candidate"]
        extra = sum(1 for c in misses if flag_fn(c))
        other = [c for c in binary_cases if c.get("binary_subtype") in other_subtypes]
        planet_flags = sum(1 for c in planet_cases if flag_fn(c))
        other_flags = sum(1 for c in other if flag_fn(c))
        by_depth = []
        for depth in MULTI_YEAR_BINARY_DEPTHS_PPM:
            rows = [c for c in target if abs(float(c.get("injected_depth_ppm") or 0.0) - depth) < 1e-9]
            by_depth.append({
                "depth_ppm": depth, "n": len(rows),
                "current_recovered": sum(1 for c in rows if c.get("label") == "eclipsing_binary_candidate"),
                "diagnostic_flagged": sum(1 for c in rows if flag_fn(c)),
            })
        n = len(target)
        return {
            "description": description, "condition": condition, "thresholds": thresholds,
            "n": n,
            "current_recovered": current,
            "current_rate": (current / n) if n else None,
            "current_missed": len(misses),
            "diagnostic_flagged": flagged,
            "diagnostic_rate": (flagged / n) if n else None,
            "extra_over_current": extra,
            "caught_of_current_misses": sum(1 for c in misses if flag_fn(c)),
            "by_depth": by_depth,
            "controls": {
                "other_binary_subtypes": list(other_subtypes),
                "other_binary_n": len(other), "other_binary_flags": other_flags,
                "planet_n": len(planet_cases), "planet_flags": planet_flags,
                "total_n": len(other) + len(planet_cases),
                "total_flags": other_flags + planet_flags,
            },
        }

    return {
        "method": (
            "Diagnostic replay on the measured multi-year binary and planet cases; confirmation rules, "
            "thresholds and published labels are unchanged. Each diagnostic drops one guard from an existing "
            "rule and counts how many injected cases it would flag, with the remaining injected binary "
            "subtypes and all planet injections as controls. These are post-hoc diagnostics on this injected "
            "set, not adopted classifiers; they do not prove low false-flag rates on real variable stars."
        ),
        "rules_unchanged": True,
        "odd_even": block(
            "odd_even",
            "Odd/even magnitude without the sector-coherence downgrade",
            f"odd_even_sigma > {cfg.odd_even_sigma_max:g} and odd_even_fraction > {cfg.odd_even_frac_max:g}",
            odd_even_flag, ("secondary_eclipse", "v_shape"),
            {"odd_even_sigma_max": cfg.odd_even_sigma_max, "odd_even_fraction_max": cfg.odd_even_frac_max},
        ),
        "v_shape": block(
            "v_shape",
            "V-shaped ingress without the depth > 0.3% cut",
            f"ingress_frac > {cfg.ingress_frac_max:g}",
            v_shape_flag, ("secondary_eclipse", "odd_even"),
            {"ingress_frac_max": cfg.ingress_frac_max},
        ),
    }


def _ppm_list_text(values: tuple[float, ...]) -> str:
    parts = [f"{float(v):g}" for v in values]
    if len(parts) <= 1:
        return parts[0] if parts else "none"
    return ", ".join(parts[:-1]) + " and " + parts[-1]


def _multi_year_methods(
    cfg: config.SurveyConfig, ephemerides: list[dict[str, Any]],
) -> tuple[str, str, str, str]:
    method_base = (
        "Real cached multi-year SPOC light curves are injected with periodic signals, re-flattened per "
        f"sector with the survey {cfg.flatten_window_days:g} d detrending filter, and vetted and classified "
        "at the known injected ephemeris with the extended-baseline code (transit.vet_transit_signal + "
        "classify_candidate). Full period discovery is not rerun for the 256 known-ephemeris cases; a separate "
        "limited blind subset (600 ppm, 3-20 d bins) runs 54-day BLS plus multi-year local refinement, while "
        "the 20-40 d bin and a full multi-year global blind search are not tested."
    )
    period_bins = ", ".join(pb["key"] for pb in MULTI_YEAR_PERIOD_BINS)
    if ephemerides:
        periods = [float(e["period_days"]) for e in ephemerides]
        coverage = []
        for pb in MULTI_YEAR_PERIOD_BINS:
            values = [int(e["n_transits_covered"]) for e in ephemerides if e["period_bin"] == pb["key"]]
            lo, hi = (min(values), max(values)) if values else (0, 0)
            coverage.append(f"{lo}" if lo == hi else f"{lo}-{hi}")
        ephemeris_text = (
            f"periods {min(periods):.1f}-{max(periods):.1f} d (period bins {period_bins}; "
            f"{', '.join(coverage)} covered transits)"
        )
    else:
        ephemeris_text = f"period bins {period_bins}"
    planet_method = (
        f"Trapezoidal planets at {_ppm_list_text(MULTI_YEAR_PLANET_DEPTHS_PPM)} ppm with the survey duration "
        f"law, {ephemeris_text}. Recovered means labelled planet_candidate; detected means event depth SNR "
        f">= {cfg.detection_snr:g} with at least two individually detected epochs."
    )
    binary_method = (
        f"Eclipsing-binary false positives at {_ppm_list_text(MULTI_YEAR_BINARY_DEPTHS_PPM)} ppm: secondary "
        f"eclipse at phase 0.5 with {MULTI_YEAR_SECONDARY_RATIO * 100:g}% of the primary depth, odd/even "
        f"alternating depths (100%/{MULTI_YEAR_ODD_EVEN_SCALE * 100:g}%), and grazing V-shaped eclipses "
        f"(flat-bottom fraction {MULTI_YEAR_V_SHAPE_FLAT_FRACTION:g}). Recovered means labelled "
        "eclipsing_binary_candidate; rejected means not labelled planet_candidate."
    )
    blend_method = (
        f"Blend false positives at {_ppm_list_text(MULTI_YEAR_BLEND_DEPTHS_PPM)} ppm: diluted transit-like "
        "dips with an in-transit photocenter shift equal to observed depth x "
        f"{MULTI_YEAR_BLEND_NEIGHBOR_OFFSET_PX:g} pixels (a neighbour "
        f"{MULTI_YEAR_BLEND_NEIGHBOR_OFFSET_PX * MULTI_YEAR_ARCSEC_PER_PIXEL:g} arcsec from the target; "
        "light-curve centroid channel, with no Gaia neighbour metadata). Recovered means labelled "
        "blend_candidate; rejected means not labelled planet_candidate. A second pixel-level "
        "difference-image channel is reported in the pixel_check block for the same injected blend cases "
        "on real TPF pixels from one sector per star."
    )
    return method_base, planet_method, binary_method, blend_method


def _pixel_psf_models(
    oot: np.ndarray, aperture: np.ndarray, offset_px: float = MULTI_YEAR_BLEND_NEIGHBOR_OFFSET_PX,
) -> tuple[np.ndarray, np.ndarray, tuple[float, float], float]:
    """Target PSF, shifted neighbour PSF, target centroid and aperture flux."""
    image = np.asarray(oot, dtype=float)
    ap = np.asarray(aperture, dtype=bool)
    bg = float(np.percentile(image, 10.0))
    weights = np.clip(image - bg, 0.0, None)
    total = float(weights.sum())
    ap_total = float(weights[ap].sum())
    if not np.isfinite(total) or total <= 0 or not np.isfinite(ap_total) or ap_total <= 0:
        raise ValueError("out-of-transit image has no positive aperture flux")
    target = weights / ap_total
    dx = float(offset_px) * MULTI_YEAR_BLEND_PIXEL_OFFSET_FRACTION[0]
    dy = float(offset_px) * MULTI_YEAR_BLEND_PIXEL_OFFSET_FRACTION[1]
    shifted = np.clip(nd_shift(weights, (dy, dx), order=1, mode="constant", cval=0.0), 0.0, None)
    shifted_ap = float(shifted[ap].sum())
    if not np.isfinite(shifted_ap) or shifted_ap <= 0:
        raise ValueError("shifted neighbour PSF has no aperture flux")
    neighbour = shifted / shifted_ap
    yy, xx = np.indices(image.shape)
    yc = float((weights * yy).sum() / total)
    xc = float((weights * xx).sum() / total)
    return target, neighbour, (yc, xc), float(image[ap].sum())


def _difference_image_moments(
    stacked: np.ndarray, var_image: np.ndarray, aperture: np.ndarray, region: np.ndarray,
    target_yx: tuple[float, float],
) -> dict[str, Any]:
    """Locate the dimming from a stacked difference image and its pixel variance."""
    stacked = np.asarray(stacked, dtype=float)
    var_image = np.asarray(var_image, dtype=float)
    ap = np.asarray(aperture, dtype=bool)
    reg = np.asarray(region, dtype=bool)
    depth = float(stacked[ap].sum())
    var_ap = np.clip(var_image[ap], 0.0, None)
    depth_err = float(np.sqrt(var_ap.sum())) if np.all(np.isfinite(var_ap)) else None
    depth_snr = float(depth / depth_err) if depth_err and depth_err > 0 and np.isfinite(depth) else None
    out: dict[str, Any] = {
        "depth": depth, "depth_err": depth_err, "depth_snr": depth_snr,
        "offset_px": None, "offset_err_px": None, "offset_snr": None,
        "diff_y_px": None, "diff_x_px": None, "verdict": "inconclusive",
    }
    weights = np.where(reg & (stacked > 0.0), stacked, 0.0)
    fsum = float(weights.sum())
    if not np.isfinite(fsum) or fsum <= 0:
        return out
    yy, xx = np.indices(stacked.shape)
    yd = float((weights * yy).sum() / fsum)
    xd = float((weights * xx).sum() / fsum)
    yc, xc = float(target_yx[0]), float(target_yx[1])
    dy = yd - yc
    dx = xd - xc
    offset = float(math.hypot(dy, dx))
    var_reg = np.clip(var_image[reg], 0.0, None)
    var_reg = np.where(np.isfinite(var_reg), var_reg, 0.0)
    vx = float(np.sum(var_reg * (xx[reg] - xd) ** 2))
    vy = float(np.sum(var_reg * (yy[reg] - yd) ** 2))
    sx = math.sqrt(max(vx, 0.0)) / fsum
    sy = math.sqrt(max(vy, 0.0)) / fsum
    if offset > 0:
        offset_err = math.sqrt((dx * sx) ** 2 + (dy * sy) ** 2) / offset
    else:
        offset_err = math.hypot(sx, sy)
    offset_snr = float(offset / offset_err) if offset_err > 0 else None
    if depth_snr is not None and depth_snr >= pixel.DETECTION_SNR_MIN:
        if (offset >= pixel.OFF_TARGET_MIN_PX and offset_snr is not None
                and offset_snr >= pixel.OFF_TARGET_SNR_MIN):
            verdict = "off_target"
        else:
            verdict = "on_target"
    else:
        verdict = "inconclusive"
    out.update({
        "offset_px": offset, "offset_err_px": offset_err, "offset_snr": offset_snr,
        "diff_y_px": yd, "diff_x_px": xd, "verdict": verdict,
    })
    return out


def _measure_pixel_difference_image(
    tpf: dict[str, Any], period: float, t0: float, duration: float,
    target_yx: tuple[float, float] | None = None, sector: int | None = None,
) -> dict[str, Any]:
    """Stack per-transit difference images in one TPF and localise the dimming."""
    t = np.asarray(tpf["time"], dtype=float)
    f = np.asarray(tpf["flux"], dtype=float)
    aperture = np.asarray(tpf["aperture"], dtype=bool)
    p1 = np.asarray(tpf["pos1"], dtype=float)
    p2 = np.asarray(tpf["pos2"], dtype=float)
    ny, nx = int(f.shape[1]), int(f.shape[2])
    region = pixel._fit_region(ny, nx)
    if target_yx is None:
        target_yx = _pixel_psf_models(np.median(f, axis=0), aperture)[2]
    k_min = int(math.floor((t[0] - t0) / period)) - 1
    k_max = int(math.ceil((t[-1] - t0) / period)) + 1
    images: list[np.ndarray] = []
    variances: list[np.ndarray] = []
    n_in_total = 0
    for k in range(k_min, k_max + 1):
        tc = t0 + k * period
        if tc < t[0] - 0.5 * duration or tc > t[-1] + 0.5 * duration:
            continue
        lo, hi = pixel._epoch_window(t, tc, duration, period)
        if hi - lo < pixel.MIN_IN + pixel.MIN_OUT:
            continue
        m = pixel._measure_at(
            t[lo:hi], f[lo:hi], aperture, p1[lo:hi], p2[lo:hi], tc, duration, region,
            period=period,
        )
        if m is None:
            continue
        n_in = int(m["n_in"])
        images.append(m["image"] * n_in)
        variances.append(m["var_image"] * float(n_in * n_in))
        n_in_total += n_in
    empty = {
        "status": "no_data", "sector": sector, "n_transits": len(images), "n_in": n_in_total,
        "target_y_px": float(target_yx[0]), "target_x_px": float(target_yx[1]),
        "depth_ppm": None, "depth_err_ppm": None, "depth_snr": None,
        "offset_px": None, "offset_err_px": None, "offset_snr": None,
        "diff_y_px": None, "diff_x_px": None, "verdict": "no_data",
    }
    if not images or n_in_total <= 0:
        return empty
    wsum = float(n_in_total)
    stacked = sum(images) / wsum
    vstack = sum(variances) / (wsum * wsum)
    moments = _difference_image_moments(stacked, vstack, aperture, region, target_yx)
    return {
        "status": "ok", "sector": sector, "n_transits": len(images), "n_in": n_in_total,
        "target_y_px": float(target_yx[0]), "target_x_px": float(target_yx[1]),
        "depth_ppm": _finite_or_none(moments["depth"] * 1e6, 1),
        "depth_err_ppm": _finite_or_none(moments["depth_err"] * 1e6, 1),
        "depth_snr": _finite_or_none(moments["depth_snr"], 1),
        "offset_px": _finite_or_none(moments["offset_px"], 3),
        "offset_err_px": _finite_or_none(moments["offset_err_px"], 3),
        "offset_snr": _finite_or_none(moments["offset_snr"], 1),
        "diff_y_px": _finite_or_none(moments["diff_y_px"], 3),
        "diff_x_px": _finite_or_none(moments["diff_x_px"], 3),
        "verdict": moments["verdict"],
    }


def _blend_pixel_method(sector: int, n_blend: int, n_controls: int) -> str:
    return (
        f"Pixel-level difference-image channel (validation subset): real SPOC 2-minute TPF pixels from "
        f"Sector {int(sector)} (one sector per star). For each of the {int(n_blend)} injected blend cases, the "
        "out-of-transit median image (10th-percentile background subtracted) is normalised to unit aperture "
        "flux as the target PSF, shifted by "
        f"{MULTI_YEAR_BLEND_NEIGHBOR_OFFSET_PX:g} px along "
        f"({MULTI_YEAR_BLEND_PIXEL_OFFSET_FRACTION[0]:g}, {MULTI_YEAR_BLEND_PIXEL_OFFSET_FRACTION[1]:g}) "
        "and normalised to unit aperture flux as the neighbour PSF; the periodic dimming is added to the "
        "TPF pixels as signal x F_target x neighbour PSF (no extra neighbour photon noise). Per-transit "
        "local difference images use the same per-pixel linear time + POS_CORR1/2 detrending as the "
        "candidate pixel check; transits are stacked in a transit-count-weighted mean. The flux-weighted "
        "centroid of positive difference-image pixels in the interior stamp gives the dimming location "
        "relative to the out-of-transit target centroid; formal per-pixel variance propagation (ignoring "
        "pixel covariance) gives depth and offset errors. A blend is recovered off-target when aperture "
        f"depth SNR >= {pixel.DETECTION_SNR_MIN:g}, offset >= {pixel.OFF_TARGET_MIN_PX:g} px and offset "
        f"SNR >= {pixel.OFF_TARGET_SNR_MIN:g}; depth SNR < {pixel.DETECTION_SNR_MIN:g} is inconclusive. "
        f"{int(n_controls)} on-target controls inject the unshifted target PSF at "
        f"{_ppm_list_text(MULTI_YEAR_PLANET_DEPTHS_PPM)} ppm for the same stars and ephemerides. This "
        "single-sector subset is separate from the candidate pixel screen. The noisy_check block repeats "
        "these cases and controls with injected-component shot noise, and calibration reports offset-SNR "
        "and null checks."
    )


def _pixel_summary_row(cases: list[dict[str, Any]], **extra: Any) -> dict[str, Any]:
    n = len(cases)
    pix = sum(1 for c in cases if c.get("pixel_recovered"))
    cen = sum(1 for c in cases if c.get("centroid_recovered"))
    both = sum(1 for c in cases if c.get("pixel_recovered") and c.get("centroid_recovered"))
    verdicts = Counter(str(c.get("verdict") or "unknown") for c in cases)
    return {
        **extra,
        "n": n,
        "pixel_recovered": pix,
        "pixel_rate": (pix / n) if n else None,
        "centroid_recovered": cen,
        "centroid_rate": (cen / n) if n else None,
        "both_recovered": both,
        "pixel_only_recovered": sum(
            1 for c in cases if c.get("pixel_recovered") and not c.get("centroid_recovered")
        ),
        "label_counts": dict(sorted(verdicts.items())),
    }


def _summarize_pixel_check(cases: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "overall": _pixel_summary_row(cases),
        "by_depth": [
            _pixel_summary_row(
                [c for c in cases if abs(float(c.get("injected_depth_ppm") or 0.0) - d) < 1e-9],
                depth_ppm=d,
            )
            for d in MULTI_YEAR_BLEND_DEPTHS_PPM
        ],
        "by_period": [
            _pixel_summary_row(
                [c for c in cases if c.get("period_bin") == pb["key"]],
                period_bin=pb["key"], period_min_days=pb["lo"], period_max_days=pb["hi"],
            )
            for pb in MULTI_YEAR_PERIOD_BINS
        ],
        "by_transits": [
            _pixel_summary_row(
                [c for c in cases if _transit_bin_key(int(c.get("n_transits") or 0)) == tb["key"]],
                transits_bin=tb["key"], min_transits=tb["min"], max_transits=tb["max"],
            )
            for tb in MULTI_YEAR_TRANSIT_BINS
        ],
    }


def _summarize_pixel_controls(
    cases: list[dict[str, Any]], depth_values: tuple[float, ...],
) -> dict[str, Any]:
    def row(rows: list[dict[str, Any]]) -> dict[str, Any]:
        n = len(rows)
        off = sum(1 for c in rows if c.get("off_target_flag"))
        det = sum(1 for c in rows if c.get("detected"))
        snrs = [float(c["depth_snr"]) for c in rows if c.get("depth_snr") is not None]
        offsets = [float(c["offset_px"]) for c in rows if c.get("offset_px") is not None]
        return {
            "n": n,
            "off_target_flags": off,
            "off_target_rate": (off / n) if n else None,
            "detected": det,
            "detection_rate": (det / n) if n else None,
            "depth_snr_min": min(snrs) if snrs else None,
            "offset_px_max": max(offsets) if offsets else None,
            "label_counts": dict(sorted(Counter(
                str(c.get("verdict") or "unknown") for c in rows
            ).items())),
        }

    return {
        "overall": row(cases),
        "by_depth": [
            {
                **row([c for c in cases if abs(float(c.get("injected_depth_ppm") or 0.0) - d) < 1e-9]),
                "depth_ppm": d,
            }
            for d in depth_values
        ],
    }


def _pixel_noisy_injection(
    base: np.ndarray, signal: np.ndarray, f0: float, psf: np.ndarray,
    timedel_s: float, rng: np.random.Generator,
) -> np.ndarray:
    """Add a PSF-shaped injection and independent Poisson-equivalent shot noise."""
    component = np.asarray(signal, dtype=float)[:, None, None] * (float(f0) * np.asarray(psf, dtype=float))[None, :, :]
    variance_rate = np.abs(component) / max(float(timedel_s), 1e-6)
    noise = np.zeros_like(component)
    mask = variance_rate > 0.0
    if np.any(mask):
        noise[mask] = rng.normal(0.0, np.sqrt(variance_rate[mask]))
    return np.asarray(base, dtype=float) + component + noise


def _pixel_offset_calibration(cases: list[dict[str, Any]], nominal_px: float) -> dict[str, Any]:
    n = len(cases)
    offsets = [float(c["offset_px"]) for c in cases if c.get("offset_px") is not None]
    errs = [float(c["offset_err_px"]) for c in cases if c.get("offset_err_px") is not None]
    snrs = [float(c["offset_snr"]) for c in cases if c.get("offset_snr") is not None]
    pulls = []
    for c in cases:
        off = c.get("offset_px")
        err = c.get("offset_err_px")
        if off is None or err is None or float(err) <= 0:
            continue
        pulls.append((float(off) - float(nominal_px)) / float(err))
    within = sum(1 for p in pulls if abs(p) <= 2.0)
    return {
        "n": n,
        "nominal_offset_px": float(nominal_px),
        "offset_px_min": min(offsets) if offsets else None,
        "offset_px_median": float(np.median(offsets)) if offsets else None,
        "offset_px_max": max(offsets) if offsets else None,
        "offset_bias_px": (float(np.median(offsets)) - float(nominal_px)) if offsets else None,
        "offset_err_px_median": float(np.median(errs)) if errs else None,
        "offset_snr_min": min(snrs) if snrs else None,
        "offset_snr_median": float(np.median(snrs)) if snrs else None,
        "offset_snr_max": max(snrs) if snrs else None,
        "pull_median": float(np.median(pulls)) if pulls else None,
        "pull_within_2sigma": within,
        "pull_within_2sigma_rate": (within / len(pulls)) if pulls else None,
    }


def _summarize_pixel_null(cases: list[dict[str, Any]]) -> dict[str, Any]:
    n = len(cases)
    snrs = [float(c["depth_snr"]) for c in cases if c.get("depth_snr") is not None]
    offsets = [float(c["offset_px"]) for c in cases if c.get("offset_px") is not None]
    off_snrs = [float(c["offset_snr"]) for c in cases if c.get("offset_snr") is not None]
    off = sum(1 for c in cases if c.get("verdict") == "off_target")
    detected = sum(1 for c in cases if c.get("detected"))
    verdicts = Counter(str(c.get("verdict") or "unknown") for c in cases)
    return {
        "n": n,
        "off_target_flags": off,
        "off_target_rate": (off / n) if n else None,
        "detected": detected,
        "detection_rate": (detected / n) if n else None,
        "abs_depth_snr_ge_3": sum(1 for s in snrs if abs(s) >= pixel.DETECTION_SNR_MIN),
        "depth_snr_min": min(snrs) if snrs else None,
        "depth_snr_median": float(np.median(snrs)) if snrs else None,
        "depth_snr_max": max(snrs) if snrs else None,
        "offset_px_median": float(np.median(offsets)) if offsets else None,
        "offset_px_max": max(offsets) if offsets else None,
        "offset_snr_median": float(np.median(off_snrs)) if off_snrs else None,
        "offset_snr_max": max(off_snrs) if off_snrs else None,
        "verdict_counts": dict(sorted(verdicts.items())),
    }


def _load_blend_pixel_tpf(star: dict[str, Any], sector: int) -> tuple[dict[str, Any], Path]:
    tic = int(star["tic"])
    path = pixel._local_tpf(tic, int(sector))
    if path is None:
        path = pixel.fetch_tpf(tic, int(sector))
    return pixel.read_tpf(path), path


def _run_blend_pixel_check(
    stars: list[dict[str, Any]], blend_cases: list[dict[str, Any]], planet_cases: list[dict[str, Any]],
    sector: int = MULTI_YEAR_BLEND_PIXEL_SECTOR,
) -> dict[str, Any]:
    """Second blend channel: pixel-level difference-image localisation on real TPFs."""
    t_start = time.time()
    errors: list[str] = []
    loaded: dict[str, dict[str, Any]] = {}
    for star in stars:
        sid = str(star.get("id"))
        try:
            tpf, path = _load_blend_pixel_tpf(star, sector)
            flux = np.asarray(tpf["flux"], dtype=float)
            aperture = np.asarray(tpf["aperture"], dtype=bool)
            oot = np.median(flux, axis=0)
            target_unit, neighbor_unit, target_yx, f0 = _pixel_psf_models(oot, aperture)
            loaded[sid] = {
                "star": star, "tpf": tpf, "path": path, "target_unit": target_unit,
                "neighbor_unit": neighbor_unit, "target_yx": target_yx, "f0": f0,
            }
            log.info("  blend pixel TPF %s TIC %d Sector %d: %s", sid, int(star["tic"]), int(sector), path.name)
        except Exception as exc:
            errors.append(f"{sid}: {exc}")
            log.warning("Blend pixel channel skipped star %s: %s", sid, exc)
    stars_info = [
        {
            "id": sid, "tic": int(info["star"]["tic"]), "sector": int(sector),
            "tpf": info["path"].name, "n_points": int(len(info["tpf"]["time"])),
            "shape": [int(x) for x in info["tpf"]["flux"].shape[1:]],
        }
        for sid, info in loaded.items()
    ]
    if not loaded:
        controls = _summarize_pixel_controls([], MULTI_YEAR_PLANET_DEPTHS_PPM)
        controls["method"] = (
            "On-target controls were not run because no TPF was loaded."
        )
        noisy_controls = _summarize_pixel_controls([], MULTI_YEAR_PLANET_DEPTHS_PPM)
        noisy_controls["method"] = "Noisy on-target controls were not run because no TPF was loaded."
        empty_null = _summarize_pixel_null([])
        empty_null["cases"] = []
        empty_cal = {
            "method": "Offset-SNR and null calibration was not run because no TPF was loaded.",
            "offset_nominal_px": MULTI_YEAR_BLEND_NEIGHBOR_OFFSET_PX,
            "offset_snr": {
                "off_target_idealized": _pixel_offset_calibration([], MULTI_YEAR_BLEND_NEIGHBOR_OFFSET_PX),
                "off_target_noisy": _pixel_offset_calibration([], MULTI_YEAR_BLEND_NEIGHBOR_OFFSET_PX),
                "on_target_idealized": _pixel_offset_calibration([], 0.0),
                "on_target_noisy": _pixel_offset_calibration([], 0.0),
            },
            "null": empty_null,
            "caveat": "No calibration result is available without loaded TPF pixels.",
        }
        return {
            "method": _blend_pixel_method(sector, 0, 0), "status": "unavailable",
            "sector": int(sector), "stars": [], "n_cases": 0, "cases": [],
            "summary": _summarize_pixel_check([]), "controls": controls,
            "noisy_check": {
                "method": "Noisy pixel check was not run because no TPF was loaded.",
                "status": "unavailable", "seed": MULTI_YEAR_PIXEL_NOISE_SEED,
                "sector": int(sector), "n_cases": 0, "cases": [],
                "summary": _summarize_pixel_check([]), "controls": noisy_controls,
                "runtime_s": 0.0, "errors": errors,
            },
            "calibration": empty_cal,
            "runtime_s": time.time() - t_start, "errors": errors,
        }
    pixel_cases: list[dict[str, Any]] = []
    for case in blend_cases:
        info = loaded.get(str(case.get("star_id")))
        if info is None:
            continue
        tpf = info["tpf"]
        time_arr = np.asarray(tpf["time"], dtype=float)
        period = float(case["injected_period_days"])
        t0 = float(case["injected_t0"])
        duration = float(case["injected_duration_hours"]) / 24.0
        depth = float(case["injected_depth_ppm"]) * 1e-6
        signal = _periodic_injection(time_arr, period, t0, depth, duration, flat_frac=0.75)
        base = np.asarray(tpf["flux"], dtype=float)
        f_inj = base + signal[:, None, None] * (info["f0"] * info["neighbor_unit"])[None, :, :]
        meas = _measure_pixel_difference_image(
            {**tpf, "flux": f_inj}, period, t0, duration,
            target_yx=info["target_yx"], sector=int(sector),
        )
        pixel_cases.append({
            "star_id": case.get("star_id"), "tic": int(case["tic"]),
            "period_bin": case.get("period_bin"),
            "injected_period_days": period,
            "injected_duration_hours": float(case["injected_duration_hours"]),
            "injected_depth_ppm": float(case["injected_depth_ppm"]),
            "neighbor_offset_px": MULTI_YEAR_BLEND_NEIGHBOR_OFFSET_PX,
            "neighbor_direction": list(MULTI_YEAR_BLEND_PIXEL_OFFSET_FRACTION),
            "sector": int(sector), **meas,
            "pixel_recovered": bool(meas.get("verdict") == "off_target"),
            "centroid_label": case.get("label"),
            "centroid_recovered": bool(case.get("recovered")),
            "centroid_rejected": bool(case.get("rejected")),
        })
        del f_inj, base
    control_cases: list[dict[str, Any]] = []
    for case in planet_cases:
        info = loaded.get(str(case.get("star_id")))
        if info is None:
            continue
        tpf = info["tpf"]
        time_arr = np.asarray(tpf["time"], dtype=float)
        period = float(case["injected_period_days"])
        t0 = float(case["injected_t0"])
        duration = float(case["injected_duration_hours"]) / 24.0
        depth = float(case["injected_depth_ppm"]) * 1e-6
        signal = _periodic_injection(time_arr, period, t0, depth, duration, flat_frac=0.75)
        base = np.asarray(tpf["flux"], dtype=float)
        f_inj = base + signal[:, None, None] * (info["f0"] * info["target_unit"])[None, :, :]
        meas = _measure_pixel_difference_image(
            {**tpf, "flux": f_inj}, period, t0, duration,
            target_yx=info["target_yx"], sector=int(sector),
        )
        control_cases.append({
            "star_id": case.get("star_id"), "tic": int(case["tic"]),
            "period_bin": case.get("period_bin"),
            "injected_period_days": period,
            "injected_duration_hours": float(case["injected_duration_hours"]),
            "injected_depth_ppm": float(case["injected_depth_ppm"]),
            "sector": int(sector), **meas,
            "off_target_flag": bool(meas.get("verdict") == "off_target"),
            "detected": bool(
                meas.get("depth_snr") is not None
                and float(meas["depth_snr"]) >= pixel.DETECTION_SNR_MIN
                and float(meas.get("depth_ppm") or 0.0) > 0
            ),
        })
        del f_inj, base
    noisy_t0 = time.time()
    noisy_cases: list[dict[str, Any]] = []
    noisy_controls: list[dict[str, Any]] = []
    noisy_errors: list[str] = []
    try:
        for idx, case in enumerate(blend_cases):
            info = loaded.get(str(case.get("star_id")))
            if info is None:
                continue
            tpf = info["tpf"]
            time_arr = np.asarray(tpf["time"], dtype=float)
            period = float(case["injected_period_days"])
            t0 = float(case["injected_t0"])
            duration = float(case["injected_duration_hours"]) / 24.0
            depth = float(case["injected_depth_ppm"]) * 1e-6
            signal = _periodic_injection(time_arr, period, t0, depth, duration, flat_frac=0.75)
            base = np.asarray(tpf["flux"], dtype=float)
            seed = MULTI_YEAR_PIXEL_NOISE_SEED + idx
            timedel_s = float(tpf.get("timedel_s") or 120.0)
            f_inj = _pixel_noisy_injection(
                base, signal, info["f0"], info["neighbor_unit"], timedel_s,
                np.random.default_rng(seed),
            )
            meas = _measure_pixel_difference_image(
                {**tpf, "flux": f_inj}, period, t0, duration,
                target_yx=info["target_yx"], sector=int(sector),
            )
            noisy_cases.append({
                "star_id": case.get("star_id"), "tic": int(case["tic"]),
                "period_bin": case.get("period_bin"),
                "injected_period_days": period,
                "injected_duration_hours": float(case["injected_duration_hours"]),
                "injected_depth_ppm": float(case["injected_depth_ppm"]),
                "neighbor_offset_px": MULTI_YEAR_BLEND_NEIGHBOR_OFFSET_PX,
                "neighbor_direction": list(MULTI_YEAR_BLEND_PIXEL_OFFSET_FRACTION),
                "sector": int(sector), "noise_seed": int(seed), "timedel_s": timedel_s, **meas,
                "pixel_recovered": bool(meas.get("verdict") == "off_target"),
                "centroid_label": case.get("label"),
                "centroid_recovered": bool(case.get("recovered")),
                "centroid_rejected": bool(case.get("rejected")),
            })
            del f_inj, base
        for idx, case in enumerate(planet_cases):
            info = loaded.get(str(case.get("star_id")))
            if info is None:
                continue
            tpf = info["tpf"]
            time_arr = np.asarray(tpf["time"], dtype=float)
            period = float(case["injected_period_days"])
            t0 = float(case["injected_t0"])
            duration = float(case["injected_duration_hours"]) / 24.0
            depth = float(case["injected_depth_ppm"]) * 1e-6
            signal = _periodic_injection(time_arr, period, t0, depth, duration, flat_frac=0.75)
            base = np.asarray(tpf["flux"], dtype=float)
            seed = MULTI_YEAR_PIXEL_NOISE_SEED + 100000 + idx
            timedel_s = float(tpf.get("timedel_s") or 120.0)
            f_inj = _pixel_noisy_injection(
                base, signal, info["f0"], info["target_unit"], timedel_s,
                np.random.default_rng(seed),
            )
            meas = _measure_pixel_difference_image(
                {**tpf, "flux": f_inj}, period, t0, duration,
                target_yx=info["target_yx"], sector=int(sector),
            )
            noisy_controls.append({
                "star_id": case.get("star_id"), "tic": int(case["tic"]),
                "period_bin": case.get("period_bin"),
                "injected_period_days": period,
                "injected_duration_hours": float(case["injected_duration_hours"]),
                "injected_depth_ppm": float(case["injected_depth_ppm"]),
                "sector": int(sector), "noise_seed": int(seed), "timedel_s": timedel_s, **meas,
                "off_target_flag": bool(meas.get("verdict") == "off_target"),
                "detected": bool(
                    meas.get("depth_snr") is not None
                    and float(meas["depth_snr"]) >= pixel.DETECTION_SNR_MIN
                    and float(meas.get("depth_ppm") or 0.0) > 0
                ),
            })
            del f_inj, base
    except Exception as exc:
        noisy_errors.append(f"noisy pixel check: {exc}")
        log.warning("Noisy pixel check failed: %s", exc)
    noisy_runtime = time.time() - noisy_t0

    null_t0 = time.time()
    null_cases: list[dict[str, Any]] = []
    null_errors: list[str] = []
    try:
        seen_null: set[tuple[str, str]] = set()
        for case in blend_cases:
            sid = str(case.get("star_id"))
            info = loaded.get(sid)
            if info is None:
                continue
            key = (sid, str(case.get("period_bin")))
            if key in seen_null:
                continue
            seen_null.add(key)
            tpf = info["tpf"]
            period = float(case["injected_period_days"])
            t0 = float(case["injected_t0"])
            duration = float(case["injected_duration_hours"]) / 24.0
            meas = _measure_pixel_difference_image(
                tpf, period, t0, duration, target_yx=info["target_yx"], sector=int(sector),
            )
            null_cases.append({
                "star_id": case.get("star_id"), "tic": int(case["tic"]),
                "period_bin": case.get("period_bin"),
                "injected_period_days": period,
                "injected_t0": t0,
                "injected_duration_hours": float(case["injected_duration_hours"]),
                "sector": int(sector), **meas,
                "off_target_flag": bool(meas.get("verdict") == "off_target"),
                "detected": bool(
                    meas.get("depth_snr") is not None
                    and float(meas["depth_snr"]) >= pixel.DETECTION_SNR_MIN
                    and float(meas.get("depth_ppm") or 0.0) > 0
                ),
            })
    except Exception as exc:
        null_errors.append(f"null calibration: {exc}")
        log.warning("Null pixel calibration failed: %s", exc)
    null_runtime = time.time() - null_t0

    status = "ok" if (len(pixel_cases) == len(blend_cases) and len(control_cases) == len(planet_cases)
                      and not errors) else "partial"
    noisy_status = "ok" if (len(noisy_cases) == len(blend_cases)
                            and len(noisy_controls) == len(planet_cases)
                            and not noisy_errors) else ("partial" if noisy_cases else "unavailable")
    if noisy_status != "ok" or null_errors:
        if status == "ok":
            status = "partial"
        errors.extend(noisy_errors)
        errors.extend(null_errors)
    summary = _summarize_pixel_check(pixel_cases)
    controls = _summarize_pixel_controls(control_cases, MULTI_YEAR_PLANET_DEPTHS_PPM)
    controls["method"] = (
        f"On-target controls: the unshifted target PSF is injected at "
        f"{_ppm_list_text(MULTI_YEAR_PLANET_DEPTHS_PPM)} ppm into the same {len(loaded)} Sector {int(sector)} "
        "TPFs at the same ephemerides as the planet injections; off_target_flag uses the same thresholds "
        "as the blend pixel channel."
    )
    noisy_summary = _summarize_pixel_check(noisy_cases)
    noisy_controls_summary = _summarize_pixel_controls(noisy_controls, MULTI_YEAR_PLANET_DEPTHS_PPM)
    noisy_controls_summary["method"] = (
        f"Noisy on-target controls: the unshifted target PSF injection at "
        f"{_ppm_list_text(MULTI_YEAR_PLANET_DEPTHS_PPM)} ppm uses the same injected-component shot-noise "
        "model and decision thresholds as the noisy blend cases."
    )
    null_summary = _summarize_pixel_null(null_cases)
    calibration = {
        "method": (
            "Offset-SNR calibration compares measured offset SNR and offset bias against the nominal "
            "injected offset, using the same formal per-pixel variance propagation (ignores pixel "
            "covariance). Pull = (measured offset - nominal offset) / offset_err_px; on-target rows use "
            "nominal 0. Null trials measure the unmodified real TPF at each star x ephemeris combination "
            "with no injection, using the same thresholds."
        ),
        "offset_nominal_px": MULTI_YEAR_BLEND_NEIGHBOR_OFFSET_PX,
        "offset_snr": {
            "off_target_idealized": _pixel_offset_calibration(pixel_cases, MULTI_YEAR_BLEND_NEIGHBOR_OFFSET_PX),
            "off_target_noisy": _pixel_offset_calibration(noisy_cases, MULTI_YEAR_BLEND_NEIGHBOR_OFFSET_PX),
            "on_target_idealized": _pixel_offset_calibration(control_cases, 0.0),
            "on_target_noisy": _pixel_offset_calibration(noisy_controls, 0.0),
        },
        "null": {**null_summary, "cases": null_cases, "runtime_s": null_runtime},
        "caveat": (
            "Formal per-pixel variance ignores pixel covariance, and the null trials cover only "
            f"{len(null_cases)} fixed ephemerides on quiet stars without injection; they do not measure a "
            "full period-search false-alarm rate and do not confirm any candidate."
        ),
    }
    noisy_check = {
        "method": (
            "Noisy pixel-level difference-image check: the same 64 blend cases and 48 on-target controls as "
            "the idealized channel, but each injection adds independent Gaussian shot noise to the injected "
            "PSF component with sigma_rate = sqrt(|signal x F_target x PSF| / timedel_s) per pixel and "
            "cadence (timedel from the TPF header); base TPF pixels keep their own target and background "
            "noise. The neighbour is still a shifted target PSF, not a real neighbour star, and formal "
            "errors still ignore pixel covariance."
        ),
        "status": noisy_status, "seed": MULTI_YEAR_PIXEL_NOISE_SEED,
        "sector": int(sector), "n_cases": len(noisy_cases), "cases": noisy_cases,
        "summary": noisy_summary, "controls": noisy_controls_summary,
        "runtime_s": noisy_runtime, "errors": noisy_errors,
    }
    runtime = time.time() - t_start
    log.info(
        "Blend pixel difference image: %d/%d off-target next to %d/%d centroid on the same cases; "
        "on-target controls flagged %d/%d (%.1f s)",
        summary["overall"]["pixel_recovered"], summary["overall"]["n"],
        summary["overall"]["centroid_recovered"], summary["overall"]["n"],
        controls["overall"]["off_target_flags"], controls["overall"]["n"], runtime,
    )
    return {
        "method": _blend_pixel_method(sector, len(pixel_cases), len(control_cases)),
        "status": status, "sector": int(sector), "stars": stars_info,
        "n_cases": len(pixel_cases), "cases": pixel_cases, "summary": summary,
        "controls": controls, "noisy_check": noisy_check, "calibration": calibration,
        "runtime_s": runtime, "errors": errors,
    }


def _multi_year_injection(cfg: config.SurveyConfig, n_stars: int = 4) -> dict[str, Any]:
    t_start = time.time()
    records = json.loads(VETTED_RAW_PATH.read_text()) if VETTED_RAW_PATH.exists() else []
    stars = _select_multi_year_stars(records, n_stars=n_stars)
    method_base, planet_method, binary_method, blend_method = _multi_year_methods(cfg, [])
    blocks = {
        "planet": {"method": planet_method, "summary": _summarize_multi_year_cases([], MULTI_YEAR_PLANET_DEPTHS_PPM),
                   "cases": [], "runtime_s": 0.0},
        "binary": {"method": binary_method,
                   "summary": _summarize_multi_year_cases([], MULTI_YEAR_BINARY_DEPTHS_PPM, MULTI_YEAR_BINARY_SUBTYPES),
                   "cases": [], "runtime_s": 0.0},
        "blend": {"method": blend_method, "summary": _summarize_multi_year_cases([], MULTI_YEAR_BLEND_DEPTHS_PPM),
                  "cases": [], "runtime_s": 0.0},
    }
    if not stars:
        log.warning("Multi-year injection skipped: no quiet extended stars with cached sectors.")
        empty_pixel = _run_blend_pixel_check([], [], [])
        empty_blind = {
            "method": _blind_discovery_method(cfg, 0, 0), "status": "unavailable",
            "n_cases": 0, "n_expected": 0, "n_stars": 0,
            "depths_ppm": list(MULTI_YEAR_BLIND_PLANET_DEPTHS_PPM),
            "period_bins": list(MULTI_YEAR_BLIND_PERIOD_BINS),
            "excluded_period_bins": [pb["key"] for pb in MULTI_YEAR_PERIOD_BINS
                                     if pb["key"] not in MULTI_YEAR_BLIND_PERIOD_BINS],
            "summary": _summarize_blind_discovery([]), "cases": [], "runtime_s": 0.0,
        }
        return {
            "method": "skipped: " + method_base, "stars": [], "ephemerides": [],
            "planet": blocks["planet"], "binary": blocks["binary"],
            "blend": {**blocks["blend"], "pixel_check": empty_pixel},
            "blind_discovery": empty_blind,
            "binary_diagnostics": _binary_diagnostic_pass([], [], cfg),
            "runtime_s": time.time() - t_start,
        }

    star_infos: list[dict[str, Any]] = []
    ephemerides: list[dict[str, Any]] = []
    cases: dict[str, list[dict[str, Any]]] = {"planet": [], "binary": [], "blend": []}
    elapsed = {"planet": 0.0, "binary": 0.0, "blend": 0.0}
    loaded_curves: dict[str, tuple[dict[str, Any], list[dict[str, Any]]]] = {}
    for si, star in enumerate(stars):
        procs, stitched = _load_multi_year_curve(star)
        if not procs or stitched is None:
            log.warning("Multi-year injection star %s skipped: cached sectors unavailable", star.get("id"))
            continue
        loaded_sectors = sorted(int(p["meta"].get("sector") or 0) for p in procs)
        star = dict(star)
        star["sectors"] = loaded_sectors
        star["baseline_years"] = float(stitched["baseline_days"]) / 365.25
        loaded_curves[str(star["id"])] = (star, procs)
        radius = (star.get("stellar") or {}).get("radius_rsun")
        star_infos.append({
            "id": star["id"], "tic": int(star["tic"]), "label": star.get("label"),
            "sectors": loaded_sectors, "n_sectors": len(loaded_sectors),
            "baseline_years": round(star["baseline_years"], 2),
            "n_points": int(stitched["n_points"]),
            "flat_scatter_ppm": round(float(star.get("flat_scatter_ppm") or 0.0), 1),
            "radius_rsun": _finite_or_none(radius, 3),
        })
        for ephem in _plan_multi_year_ephemerides(star, stitched, si):
            ephemerides.append({
                "star_id": star["id"], "tic": int(star["tic"]),
                "period_bin": ephem["period_bin"],
                "period_days": round(ephem["period_days"], 4),
                "duration_hours": round(ephem["duration_hours"], 2),
                "n_transits_full": ephem["n_transits_full"],
                "n_transits_covered": ephem["n_transits_covered"],
            })
            for depth_ppm in MULTI_YEAR_PLANET_DEPTHS_PPM:
                t1 = time.time()
                case = _run_multi_year_case(star, procs, ephem, "planet", depth_ppm, None, cfg)
                elapsed["planet"] += time.time() - t1
                cases["planet"].append(case)
                log.info("  multi-year planet %s TIC %d P=%.2f d depth %.0f ppm -> %s (%s)",
                         star["id"], star["tic"], case["injected_period_days"], depth_ppm,
                         case["label"], ",".join(case["hard_flags"]) or "no hard flag")
            for subtype in MULTI_YEAR_BINARY_SUBTYPES:
                for depth_ppm in MULTI_YEAR_BINARY_DEPTHS_PPM:
                    t1 = time.time()
                    case = _run_multi_year_case(star, procs, ephem, "binary", depth_ppm, subtype, cfg)
                    elapsed["binary"] += time.time() - t1
                    cases["binary"].append(case)
                    log.info("  multi-year binary %s TIC %d %s P=%.2f d depth %.0f ppm -> %s (%s)",
                             star["id"], star["tic"], subtype, case["injected_period_days"], depth_ppm,
                             case["label"], ",".join(case["hard_flags"]) or "no hard flag")
            for depth_ppm in MULTI_YEAR_BLEND_DEPTHS_PPM:
                t1 = time.time()
                case = _run_multi_year_case(star, procs, ephem, "blend", depth_ppm, None, cfg)
                elapsed["blend"] += time.time() - t1
                cases["blend"].append(case)
                log.info("  multi-year blend %s TIC %d P=%.2f d depth %.0f ppm -> %s (%s)",
                         star["id"], star["tic"], case["injected_period_days"], depth_ppm,
                         case["label"], ",".join(case["hard_flags"]) or "no hard flag")

    pixel_stars = [s for s in stars if any(c.get("star_id") == s.get("id") for c in cases["planet"])]
    blend_pixel = _run_blend_pixel_check(pixel_stars, cases["blend"], cases["planet"])

    blind_t0 = time.time()
    blind_cases: list[dict[str, Any]] = []
    blind_selected = [
        c for c in cases["planet"]
        if any(abs(float(c.get("injected_depth_ppm") or 0.0) - d) < 1e-9
               for d in MULTI_YEAR_BLIND_PLANET_DEPTHS_PPM)
        and c.get("period_bin") in MULTI_YEAR_BLIND_PERIOD_BINS
    ]
    for known_case in blind_selected:
        pair = loaded_curves.get(str(known_case.get("star_id")))
        if pair is None:
            continue
        star_loaded, procs_loaded = pair
        ephem = {
            "period_bin": known_case["period_bin"],
            "period_days": float(known_case["injected_period_days"]),
            "t0": float(known_case["injected_t0"]),
            "duration_days": float(known_case["injected_duration_hours"]) / 24.0,
        }
        bcase = _run_multi_year_blind_case(
            star_loaded, procs_loaded, ephem, float(known_case["injected_depth_ppm"]), cfg,
        )
        bcase.update({
            "known_label": known_case.get("label"),
            "known_ephemeris_recovered": bool(known_case.get("recovered")),
            "known_detected": bool(known_case.get("detected")),
            "known_event_depth_snr": known_case.get("event_depth_snr"),
        })
        blind_cases.append(bcase)
        log.info(
            "  multi-year blind %s TIC %d P=%.2f d -> selected %.3f d SNR %.1f (%s)",
            star_loaded["id"], int(star_loaded["tic"]), bcase["injected_period_days"],
            bcase.get("blind_refined_period_days") or 0.0, bcase.get("blind_snr") or 0.0,
            "RECOVERED" if bcase.get("blind_period_recovered") else "missed",
        )
    blind_stars = sorted({str(c.get("star_id")) for c in blind_cases})
    blind_block = {
        "method": _blind_discovery_method(cfg, len(blind_cases), len(blind_stars)),
        "status": "ok" if blind_cases and len(blind_cases) == len(blind_selected) else (
            "partial" if blind_cases else "unavailable"),
        "n_cases": len(blind_cases), "n_expected": len(blind_selected), "n_stars": len(blind_stars),
        "depths_ppm": list(MULTI_YEAR_BLIND_PLANET_DEPTHS_PPM),
        "period_bins": list(MULTI_YEAR_BLIND_PERIOD_BINS),
        "excluded_period_bins": [pb["key"] for pb in MULTI_YEAR_PERIOD_BINS
                                 if pb["key"] not in MULTI_YEAR_BLIND_PERIOD_BINS],
        "summary": _summarize_blind_discovery(blind_cases),
        "cases": blind_cases,
        "runtime_s": time.time() - blind_t0,
    }
    binary_diagnostics = _binary_diagnostic_pass(cases["binary"], cases["planet"], cfg)
    method_base, planet_method, binary_method, blend_method = _multi_year_methods(cfg, ephemerides)
    blocks["planet"] = {
        "method": planet_method,
        "summary": _summarize_multi_year_cases(cases["planet"], MULTI_YEAR_PLANET_DEPTHS_PPM),
        "cases": cases["planet"], "runtime_s": elapsed["planet"],
    }
    blocks["binary"] = {
        "method": binary_method,
        "summary": _summarize_multi_year_cases(
            cases["binary"], MULTI_YEAR_BINARY_DEPTHS_PPM, MULTI_YEAR_BINARY_SUBTYPES),
        "cases": cases["binary"], "runtime_s": elapsed["binary"],
    }
    blocks["blend"] = {
        "method": blend_method,
        "summary": _summarize_multi_year_cases(cases["blend"], MULTI_YEAR_BLEND_DEPTHS_PPM),
        "cases": cases["blend"], "runtime_s": elapsed["blend"],
        "pixel_check": blend_pixel,
    }
    runtime = time.time() - t_start
    log.info("Multi-year injection: planet %s; binary %s; blend %s (%.0f s)",
             blocks["planet"]["summary"]["overall"],
             blocks["binary"]["summary"]["overall"],
             blocks["blend"]["summary"]["overall"], runtime)
    return {
        "method": method_base,
        "stars": star_infos,
        "ephemerides": ephemerides,
        "planet": blocks["planet"],
        "binary": blocks["binary"],
        "blend": blocks["blend"],
        "blind_discovery": blind_block,
        "binary_diagnostics": binary_diagnostics,
        "runtime_s": runtime,
    }


def run_validation(cfg: config.SurveyConfig, force: bool = False) -> dict[str, Any]:
    config.ensure_dirs()
    if VALIDATION_PATH.exists() and not force:
        try:
            old = json.loads(VALIDATION_PATH.read_text())
            my = old.get("multi_year_injection") or {}
            if (
                old.get("positive_control", {}).get("cases")
                and old.get("injection_recovery", {}).get("cases")
                and (my.get("planet") or {}).get("cases")
                and (my.get("binary") or {}).get("cases")
                and (my.get("blend") or {}).get("cases")
                and isinstance((my.get("blend") or {}).get("pixel_check"), dict)
                and isinstance(((my.get("blend") or {}).get("pixel_check") or {}).get("noisy_check"), dict)
                and isinstance(((my.get("blend") or {}).get("pixel_check") or {}).get("calibration"), dict)
                and isinstance(my.get("blind_discovery"), dict)
                and isinstance(my.get("binary_diagnostics"), dict)
            ):
                log.info("Validation results already exist (use force=True to rerun).")
                return old
        except Exception:
            pass
    log.info("Running positive control (known TOIs) ...")
    pc = _positive_control(cfg)
    log.info("Running injection-recovery tests ...")
    inj = _injection_recovery(cfg)
    log.info("Running multi-year baseline and false-positive injections ...")
    multi_year = _multi_year_injection(cfg)
    out = {
        "generated_at": utc_now_iso(),
        "pipeline": "OSO transit search (same functions as the survey)",
        "survey_name": cfg.name,
        "positive_control": pc,
        "injection_recovery": inj,
        "multi_year_injection": multi_year,
        "notes": [
            "These tests check that the search and vetting code recover signals it should find; they do not validate individual new candidates.",
            "Single-sector injection tests use the same primary sector and BLS grid as the first-pass survey.",
            "Multi-year injection tests inject known ephemerides into real multi-year light curves and measure extended-baseline vetting and classification; only a limited 12-case blind subset at 600 ppm in the 3-20 d bins reruns period discovery (54-day BLS plus multi-year local refinement), and the 20-40 d bin and full multi-year global BLS are not tested. Blend recovery reports the light-curve centroid channel and, next to it, a pixel-level difference-image channel on a 64-case single-sector TPF subset, plus a noisy shot-noise repeat and offset-SNR/null calibration; the candidate pixel screen and Gaia-neighbour checks are separate. Binary diagnostics replay alternate odd/even and V-shape conditions on the measured cases without changing confirmation rules or labels.",
        ],
    }
    VALIDATION_PATH.write_text(json.dumps(json_clean(out), indent=1))
    return out
