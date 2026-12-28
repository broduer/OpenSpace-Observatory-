"""Validation: positive control on known TOIs and injection-recovery tests."""

from __future__ import annotations

import json
import logging
import math
import time
from pathlib import Path
from typing import Any

import numpy as np

from . import catalog, config, pipeline, tess, transit
from .utils import json_clean, utc_now_iso

log = logging.getLogger("oso")

VALIDATION_PATH = config.RESULTS_DIR / "validation.json"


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


def run_validation(cfg: config.SurveyConfig, force: bool = False) -> dict[str, Any]:
    config.ensure_dirs()
    if VALIDATION_PATH.exists() and not force:
        try:
            old = json.loads(VALIDATION_PATH.read_text())
            if old.get("positive_control", {}).get("cases") and old.get("injection_recovery", {}).get("cases"):
                log.info("Validation results already exist (use force=True to rerun).")
                return old
        except Exception:
            pass
    log.info("Running positive control (known TOIs) ...")
    pc = _positive_control(cfg)
    log.info("Running injection-recovery tests ...")
    inj = _injection_recovery(cfg)
    out = {
        "generated_at": utc_now_iso(),
        "pipeline": "OSO transit search (same functions as the survey)",
        "survey_name": cfg.name,
        "positive_control": pc,
        "injection_recovery": inj,
        "notes": [
            "These tests check that the search and vetting code recover signals it should find; they do not validate individual new candidates.",
            "Single-sector injection tests use the same primary sector and BLS grid as the first-pass survey.",
        ],
    }
    VALIDATION_PATH.write_text(json.dumps(json_clean(out), indent=1))
    return out
