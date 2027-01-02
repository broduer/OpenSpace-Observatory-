"""Dedicated single-transit and long-period search over all 2-minute SPOC sectors.

The periodic pipeline (``oso survey`` / ``oso extend``) uses Box Least Squares
on flattened light curves and therefore needs a signal to repeat several times
inside the observed baseline. A long-period planet (period longer than a sector,
or with only one or two transits in the data) is missed by that search. This
module adds a separate, event-based search:

1. Every cached 2-minute sector (``data/cache/proc/tic_{tic}_s{sector}.npz``)
   is detrended with a longer 1.8-day Savitzky-Golay window, so dips lasting
   4-12 hours are not absorbed by the trend. Systematics with smooth, multi-day
   shapes still survive this step, so every candidate must also be a dip in the
   standard 0.75-day flattened curve (``resid``) and must not coincide with
   shallow events in other stars of the same sector.
2. A box matched filter scans durations from 0.96 to 12 hours; peaks are fitted
   from every duration in that grid with a trapezoid plus a linear baseline, and
   the valid fit with the highest local-depth SNR is kept. Events are measured
   with a local linear baseline and checked for coverage, left/right half
   consistency and a photocenter shift. They are compared with the stored
   ephemerides for that star (main signal, refined extension ephemeris,
   extension candidates and BLS peaks; primary and secondary phase).
3. Clean events not predicted by an existing ephemeris are paired across
   sectors to test long periods P >= 20 days. For every alias P = dt / n, all predicted epochs inside data
   coverage are measured. A period is ``supported`` when at least one extra
   epoch shows a consistent dip and none is missing, ``pair_only`` when no extra
   epoch is covered, and ``refuted`` otherwise.
4. Injection-recovery tests on real sectors measure the completeness as a
   function of duration and depth.

All results are candidates or dips, never confirmed planets.
"""

from __future__ import annotations

import copy
import hashlib
import json
import logging
import math
import re
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import numpy as np
from scipy.optimize import least_squares
from scipy.signal import savgol_filter

from . import config, payloads, tess, tpf_cache
from .classify import implied_radius
from .transit import _trapezoid, local_depth
from .utils import json_clean, robust_sigma, utc_now_iso, weighted_mean

log = logging.getLogger("oso")

PROC_DIR = config.CACHE_DIR / "proc"

# Light-curve detrending used only for this search. The 1.8-day window keeps
# 4-12 hour dips; the standard 0.75-day resid is used as an independent veto.
WINDOW_DAYS = 1.8
WINDOW_N_ITER = 5
WINDOW_NEG_SIGMA = 2.0
WINDOW_POS_SIGMA = 4.0
GAP_DAYS = 0.4

# Box matched-filter duration grid (days), 0.96 to 12 hours.
DURATIONS = (0.04, 0.06, 0.09, 0.13, 0.19, 0.27, 0.38, 0.50)
POOL_SNR = 3.5            # matched-filter peak threshold (before fitting)
DETECTION_SNR = 7.0       # local-depth significance for a reported event
MAX_T14_DAYS = 0.55       # trapezoid duration upper bound (13.2 h)
MAX_KEEP_PER_SECTOR = 6
MAX_KEEP_TOTAL = 15
MIN_COVERAGE = 0.6        # fraction of expected in-transit cadences
MIN_HALF_RATIO = 0.25

# Common-mode veto: shallow events in at least this many distinct stars of the
# same sector within +/- this window are flagged as a likely sector systematic.
COINCIDENCE_WINDOW_DAYS = 0.5
COINCIDENCE_MIN_STARS = 3
COINCIDENCE_MAX_DEPTH = 0.02

# Long-period pairing.
LONG_PERIOD_MIN_DAYS = 20.0
MIN_DURATION_RATIO_FOR_PAIR = 1.8
MAX_PAIRS_PER_STAR = 8
MAX_PAIRS_KNOWN_STAR = 5
TESS_PIXEL_ARCSEC = 21.0

# Validation.
N_INJECTION_SECTORS = 10
INJECTION_DURATIONS = (0.08, 0.17, 0.33, 0.50)
INJECTION_DEPTHS = (300e-6, 600e-6, 1200e-6, 2400e-6)
INJECTION_POSITIONS = (0.3, 0.5, 0.7)
INJECTION_FLAT_FRAC = 0.75

# Local box-depth aperture used by the background check and attenuation check.
LOCAL_DEPTH_KW = {"in_frac": 0.45, "out_in": 0.65, "out_out": 2.0,
                   "min_in": 8, "min_out": 16}
BACKGROUND_SNR_MIN = DETECTION_SNR

# Coverage-map definitions. A full TESS sector spans about 27.4 days at a
# 2-minute cadence (720 cadences per day); a sector is marked short when its
# observed time span is under 75% of a full sector or its cadence count is
# below 60% of the nominal count.
TESS_SECTOR_DAYS = 27.4
TESS_CADENCES_PER_SECTOR = int(round(TESS_SECTOR_DAYS * 720))
SHORT_SECTOR_SPAN_FRACTION = 0.75
SHORT_CADENCE_FRACTION = 0.6


def _default_search_config() -> dict[str, Any]:
    """Baseline search settings used by the single-transit search."""
    return {"window_days": float(WINDOW_DAYS), "n_iter": int(WINDOW_N_ITER),
            "aperture": dict(LOCAL_DEPTH_KW), "pool_snr": float(POOL_SNR),
            "detection_snr": float(DETECTION_SNR)}


def _normalise_search_config(config_in: dict[str, Any] | None = None) -> dict[str, Any]:
    """Merge a partial search config with the baseline and fill the aperture."""
    cfg = _default_search_config()
    if config_in:
        ap = dict(cfg["aperture"])
        ap.update(config_in.get("aperture") or {})
        cfg["aperture"] = ap
        if config_in.get("window_days") is not None:
            cfg["window_days"] = float(config_in["window_days"])
        if config_in.get("n_iter") is not None:
            cfg["n_iter"] = int(config_in["n_iter"])
        if config_in.get("pool_snr") is not None:
            cfg["pool_snr"] = float(config_in["pool_snr"])
        if config_in.get("detection_snr") is not None:
            cfg["detection_snr"] = float(config_in["detection_snr"])
    return cfg
BACKGROUND_DEPTH_FRACTION = 0.5

# Reproducible 12-hour dip attenuation check: same sectors and positions, three
# windows. This isolates the filter loss; the production window stays 1.8 days.
ATTENUATION_WINDOWS_DAYS = (WINDOW_DAYS, 2.4, 3.0)
ATTENUATION_DURATION_DAYS = 0.50
ATTENUATION_DEPTHS = (600e-6, 1200e-6, 2400e-6)

METHOD = (
    "Event-based single-transit search on every cached SPOC 2-minute sector: "
    "1.8-day masked Savitzky-Golay detrending, 0.96-12 h box matched filter, "
    "per-peak multi-duration trapezoid search keeping the valid fit with the highest "
    "local-depth SNR, local linear-baseline depth, standard-flatten dip consistency, "
    "common-mode coincidence veto, single-event centroid test, comparison with all "
    "existing ephemerides (primary and secondary phase), and pairing of clean events "
    "not predicted by an existing ephemeris to test periods P >= 20 d with alias and "
    "missed-epoch checks. Validation also records a direct 12-hour dip attenuation "
    "check comparing 1.8-, 2.4- and 3.0-day windows on the same real sectors."
)

CLASSIFICATIONS = (
    "existing_signal",
    "common_mode_suspect",
    "trend_suspect",
    "blend_or_off_target",
    "known_star_dip",
    "eclipsing_or_variable_dip",
    "single_transit_candidate",
)
PAIR_CLASSIFICATIONS = (
    "existing_signal_long_period",
    "known_star_long_period_pair",
    "eclipsing_or_variable_long_period",
    "long_period_candidate",
)


def _results_path() -> Path:
    return config.RESULTS_DIR / "longsearch.json"


def _web_path() -> Path:
    return config.WEB_DATA_DIR / "longsearch.json"


def _vetted_path() -> Path:
    return config.RESULTS_DIR / "vetted_raw.json"


def _load_longsearch_records(vetted_path: Path | None = None) -> list[dict[str, Any]]:
    """Load the 163 vetted stars plus the 193 unflagged survey targets.

    Unflagged targets were searched by the periodic survey but not vetted, so
    they have no stored ephemerides. They get stable IDs after the vetted IDs
    and are searched with the same single-transit and pairing code.
    """
    path = Path(vetted_path) if vetted_path is not None else _vetted_path()
    if not path.exists():
        raise FileNotFoundError(f"No vetted results found at {path}; run `python -m oso vet` first.")
    records = [
        r for r in json.loads(path.read_text())
        if r.get("status", "ok") == "ok" and r.get("tic") is not None
    ]
    targets_path = config.RESULTS_DIR / "targets.json"
    sample_path = config.RESULTS_DIR / "survey_targets.csv"
    if not (targets_path.exists() and sample_path.exists()):
        return records
    import csv
    with sample_path.open(newline="") as fh:
        rows = {int(r["tic"]): r for r in csv.DictReader(fh)}
    targets = json.loads(targets_path.read_text())
    vetted_tics = {int(r["tic"]) for r in records}
    unflagged = sorted(
        (t for t in targets if t.get("tic") is not None and int(t["tic"]) not in vetted_tics),
        key=lambda t: int(t["tic"]),
    )
    start = 164
    for r in records:
        m = re.match(r"OSO-(\d+)$", str(r.get("id") or ""))
        if m:
            start = max(start, int(m.group(1)) + 1)
    for i, t in enumerate(unflagged):
        tic = int(t["tic"])
        row = rows.get(tic, {})
        records.append({
            "id": f"OSO-{start + i:03d}", "tic": tic, "ra": t.get("ra"), "dec": t.get("dec"),
            "status": "ok", "label": "unflagged_survey", "confidence": "none",
            "reason": ("Unflagged in the two-sector periodic survey; added to the single-transit "
                       "and long-period search with no stored ephemerides."),
            "flags": [], "survey_snr": t.get("top_snr"),
            "stellar": {
                "teff": t.get("teff"), "logg": row.get("logg"),
                "radius_rsun": t.get("radius_rsun"),
                "tmag": row.get("tmag_header") or t.get("tmag"),
            },
            "sectors_used": [108, 109], "sectors_expected": [108, 109],
            "unflagged_survey": True, "signal": None, "bls": None, "extension": None,
        })
    return records


# ---------------------------------------------------------------------------
# Loading, detrending and detection
# ---------------------------------------------------------------------------

def _load_sector(path: Path) -> dict[str, Any] | None:
    """Load one cached processed sector, keeping finite positive-flux cadences."""
    path = Path(path)
    if not path.exists():
        return None
    with tpf_cache.cache_dir_lock(path.parent, shared=True):
        # Verify the sidecar before reading; a mismatch raises and never falls back.
        tpf_cache.verify_proc_checksum(path)
        try:
            with np.load(path, allow_pickle=False) as z:
                t = np.asarray(z["time"], dtype=float)
                flux = np.asarray(z["flux"], dtype=float)
                resid = np.asarray(z["resid"], dtype=float)
                cent1 = np.asarray(z["cent1"], dtype=float) if "cent1" in z else None
                cent2 = np.asarray(z["cent2"], dtype=float) if "cent2" in z else None
        except Exception:
            return None
    if len(t) == 0:
        return None
    good = np.isfinite(t) & np.isfinite(flux) & np.isfinite(resid) & (flux > 0)
    if cent1 is not None:
        cent1 = np.where(np.isfinite(cent1), cent1, np.nan)
    if cent2 is not None:
        cent2 = np.where(np.isfinite(cent2), cent2, np.nan)
    if int(good.sum()) < 100:
        return None
    t, flux, resid = t[good], flux[good], resid[good]
    if cent1 is not None:
        cent1 = cent1[good]
    if cent2 is not None:
        cent2 = cent2[good]
    order = np.argsort(t, kind="mergesort")
    t, flux, resid = t[order], flux[order], resid[order]
    if cent1 is not None:
        cent1 = cent1[order]
    if cent2 is not None:
        cent2 = cent2[order]
    return {"t": t, "flux": flux, "resid": resid, "cent1": cent1, "cent2": cent2}


def detrend_long(
    time: np.ndarray,
    flux: np.ndarray,
    window_days: float = WINDOW_DAYS,
    polyorder: int = 2,
    n_iter: int = WINDOW_N_ITER,
    gap_days: float = GAP_DAYS,
) -> tuple[np.ndarray, np.ndarray]:
    """Remove slow trends with a long masked Savitzky-Golay filter.

    Returns ``(t, residual)`` where residual = flux / trend - 1 for finite
    positive-flux cadences, sorted in time. The window is chosen so transits of
    a few hours to ~half a day are largely preserved.
    """
    t = np.asarray(time, dtype=float)
    f = np.asarray(flux, dtype=float)
    good = np.isfinite(t) & np.isfinite(f) & (f > 0)
    t, f = t[good], f[good]
    if len(t) == 0:
        return t, f.copy()
    order = np.argsort(t, kind="mergesort")
    t, f = t[order], f[order]
    trend = np.full_like(f, np.nan)
    breaks = np.where(np.diff(t) > gap_days)[0] + 1
    for idx in np.split(np.arange(len(t)), breaks):
        if len(idx) < max(30, polyorder + 5):
            continue
        dt = float(np.median(np.diff(t[idx]))) if len(idx) > 1 else 120.0 / 86400.0
        if not np.isfinite(dt) or dt <= 0:
            dt = 120.0 / 86400.0
        window = int(round(window_days / dt))
        if window % 2 == 0:
            window += 1
        maxw = len(idx) if len(idx) % 2 == 1 else len(idx) - 1
        window = min(window, maxw)
        if window <= polyorder + 2:
            continue
        ti, y = t[idx], f[idx]
        tr = savgol_filter(y, window, polyorder)
        mask = np.zeros(len(y), dtype=bool)
        for _ in range(n_iter):
            resid = y - tr
            base = resid[~mask] if np.count_nonzero(~mask) > 50 else resid
            sigma = robust_sigma(base)
            if not np.isfinite(sigma) or sigma <= 0:
                break
            new_mask = (resid < -WINDOW_NEG_SIGMA * sigma) | (resid > WINDOW_POS_SIGMA * sigma)
            if np.count_nonzero(new_mask) == 0 or np.count_nonzero(new_mask) > 0.35 * len(y):
                break
            if np.array_equal(new_mask, mask):
                break
            yi = np.interp(ti, ti[~new_mask], y[~new_mask])
            tr = savgol_filter(yi, window, polyorder)
            mask = new_mask
        trend[idx] = tr
    bad = ~np.isfinite(trend) | (trend <= 0)
    if np.any(bad):
        trend[bad] = np.median(f) if np.all(bad) else np.median(f[~bad])
    return t, f / trend - 1.0


def _box_depth(t: np.ndarray, y: np.ndarray, tc: float, duration: float) -> float | None:
    """Box depth with sidebands 0.75-2.0 durations on each side."""
    adt = np.abs(t - tc)
    inp = adt <= 0.5 * duration
    out = (adt >= 0.75 * duration) & (adt <= 2.0 * duration)
    if int(inp.sum()) < 8 or int(out.sum()) < 16:
        return None
    return float(np.mean(y[out]) - np.mean(y[inp]))


def _nms_peaks(peaks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Greedy non-maximum suppression of matched-filter peaks within one sector."""
    kept: list[dict[str, Any]] = []
    for p in sorted(peaks, key=lambda q: -q["snr_mf"]):
        ok = True
        for q in kept:
            sep = max(0.12, 0.6 * (p["duration"] + q["duration"]))
            if abs(p["tc"] - q["tc"]) <= sep:
                ok = False
                break
        if ok:
            kept.append(p)
    return kept


def _scan_sector(
    t: np.ndarray,
    y: np.ndarray,
    resid: np.ndarray,
    durations: tuple[float, ...] = DURATIONS,
    min_snr: float = POOL_SNR,
) -> list[dict[str, Any]]:
    """Box matched-filter scan of one detrended sector.

    Peaks must have a positive box depth in the standard 0.75-day flattened
    residual ``resid`` as well; this cheap pre-veto removes inverted smooth
    trends before candidate ranking.
    """
    if len(t) < 200:
        return []
    cadence = float(np.median(np.diff(t)))
    if not np.isfinite(cadence) or cadence <= 0:
        return []
    centers_idx = np.arange(0, len(t), 2)
    tc = t[centers_idx]
    cs = np.concatenate(([0.0], np.cumsum(y)))
    peaks: list[dict[str, Any]] = []
    for duration in durations:
        i0 = np.searchsorted(t, tc - 0.5 * duration, "left")
        i1 = np.searchsorted(t, tc + 0.5 * duration, "right")
        l0 = np.searchsorted(t, tc - 2.0 * duration, "left")
        l1 = np.searchsorted(t, tc - 0.75 * duration, "left")
        r0 = np.searchsorted(t, tc + 0.75 * duration, "right")
        r1 = np.searchsorted(t, tc + 2.0 * duration, "right")
        n_in = i1 - i0
        nl = l1 - l0
        nr = r1 - r0
        n_out = nl + nr
        need_in = max(10, int(0.75 * duration / cadence))
        valid = (n_in >= need_in) & (nl >= 12) & (nr >= 12) & (n_out >= 24)
        if int(valid.sum()) < 10:
            continue
        mean_in = (cs[i1] - cs[i0]) / np.maximum(n_in, 1)
        mean_out = ((cs[l1] - cs[l0]) + (cs[r1] - cs[r0])) / np.maximum(n_out, 1)
        depth = mean_out - mean_in
        sigma = robust_sigma(depth[valid])
        if not np.isfinite(sigma) or sigma <= 0:
            continue
        snr = depth / sigma
        snr[~valid] = -99.0
        cand = np.where((snr >= min_snr) & (snr >= np.roll(snr, 1)) & (snr >= np.roll(snr, -1)))[0]
        for j in cand:
            rd = _box_depth(t, resid, float(tc[j]), duration)
            if rd is None or rd <= 0:
                continue
            peaks.append({
                "tc": float(tc[j]), "duration": float(duration), "depth": float(depth[j]),
                "snr_mf": float(snr[j]), "sigma_mf": float(sigma), "n_in": int(n_in[j]),
                "n_out": int(n_out[j]), "resid_box": float(rd),
            })
    return _nms_peaks(peaks)


def _select_peaks(peaks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Keep a per-sector quota and an overall quota of peaks for fitting."""
    if not peaks:
        return []
    kept = sorted(peaks, key=lambda p: -p["snr_mf"])
    by_sector: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for p in kept:
        by_sector[p["sector"]].append(p)
    chosen: list[dict[str, Any]] = []
    seen: set[tuple[int, float, float]] = set()
    for sector in sorted(by_sector):
        for p in sorted(by_sector[sector], key=lambda q: -q["snr_mf"])[:MAX_KEEP_PER_SECTOR]:
            key = (p["sector"], p["tc"], p["duration"])
            if key not in seen:
                seen.add(key)
                chosen.append(p)
    for p in kept[:MAX_KEEP_TOTAL]:
        key = (p["sector"], p["tc"], p["duration"])
        if key not in seen:
            seen.add(key)
            chosen.append(p)
    return sorted(chosen, key=lambda p: -p["snr_mf"])[:MAX_KEEP_TOTAL]


# ---------------------------------------------------------------------------
# Event fitting and measurements
# ---------------------------------------------------------------------------

def _fit_event(t: np.ndarray, y: np.ndarray, tc0: float, d0: float) -> dict[str, Any] | None:
    """Trapezoid + local linear baseline fit to the detrended residual."""
    half = max(1.5 * d0, 0.10)
    sel = np.abs(t - tc0) <= half
    if int(sel.sum()) < 40:
        return None
    x = t[sel] - tc0
    yy = y[sel]
    sig = robust_sigma(yy)
    if not np.isfinite(sig) or sig <= 0:
        return None
    keep = (yy > -0.6) & (yy < 5.0 * sig)
    if int(keep.sum()) >= 40:
        x, yy = x[keep], yy[keep]
    near = np.abs(x) <= 0.4 * d0
    depth0 = max(float(np.clip(-np.median(yy[near]) if np.any(near) else sig, 1e-4, 0.5)), 1e-4)
    t14_0 = float(np.clip(d0 * 1.1, 0.03, 0.45))
    p0 = np.array([0.0, min(depth0, 0.5), t14_0, 0.7, 0.0, 0.0])
    lo = np.array([-0.35 * t14_0, 0.0, 0.02, 0.0, -5 * sig, -5 * sig])
    hi = np.array([0.35 * t14_0, min(0.95, max(3.0 * depth0, 0.005)), MAX_T14_DAYS, 0.99, 5 * sig, 5 * sig])

    def residuals(p: np.ndarray) -> np.ndarray:
        return _trapezoid(x, *p) - yy

    try:
        fit = least_squares(residuals, p0, bounds=(lo, hi), loss="soft_l1", f_scale=sig, max_nfev=150)
    except Exception:
        return None
    shift, d_fit, t14, flat_frac, offset, slope = [float(v) for v in fit.x]
    model = _trapezoid(x, *fit.x)
    rchi2 = float(np.sum(((yy - model) / sig) ** 2) / max(len(x) - 6, 1))
    return {
        "shift": shift, "depth_fit": d_fit, "t14": t14, "flat_frac": flat_frac,
        "ingress_frac": 0.5 * (1.0 - flat_frac), "rchi2": rchi2,
        "offset": offset, "slope": slope,
    }


def _event_centroid(
    t: np.ndarray,
    cent1: np.ndarray | None,
    cent2: np.ndarray | None,
    tc: float,
    t14: float,
) -> dict[str, Any] | None:
    """In-transit versus out-of-transit photocenter shift for one event."""
    if cent1 is None or cent2 is None:
        return None
    dt = t - tc
    adt = np.abs(dt)
    in_mask = adt <= 0.45 * t14
    out_mask = (adt >= 0.65 * t14) & (adt <= 2.0 * t14)
    if int(in_mask.sum()) < 8 or int(out_mask.sum()) < 16:
        return None
    vals: list[tuple[float, float]] = []
    for arr in (np.asarray(cent1, dtype=float), np.asarray(cent2, dtype=float)):
        good_in = in_mask & np.isfinite(arr)
        good_out = out_mask & np.isfinite(arr)
        if int(good_in.sum()) < 8 or int(good_out.sum()) < 16:
            return None
        x_in, y_in = dt[good_in], arr[good_in]
        x_out, y_out = dt[good_out], arr[good_out]
        coef = np.polyfit(x_out, y_out, 1)
        res = y_out - np.polyval(coef, x_out)
        sigma = robust_sigma(res)
        if np.isfinite(sigma) and sigma > 0:
            k = np.abs(res) < 3.5 * sigma
            if int(k.sum()) >= 8:
                coef = np.polyfit(x_out[k], y_out[k], 1)
                res = y_out[k] - np.polyval(coef, x_out[k])
                sigma = robust_sigma(res)
        if not np.isfinite(sigma) or sigma <= 0:
            return None
        shift = float(np.median(y_in - np.polyval(coef, x_in)))
        err = float(1.2533 * sigma * math.sqrt(1.0 / len(y_in) + 1.0 / len(y_out)))
        if not np.isfinite(shift) or not np.isfinite(err) or err <= 0:
            return None
        vals.append((shift, err))
    (dx, dx_err), (dy, dy_err) = vals
    significance = math.sqrt((dx / dx_err) ** 2 + (dy / dy_err) ** 2)
    return {
        "dx": dx, "dx_err": dx_err, "dy": dy, "dy_err": dy_err,
        "significance": float(significance), "offset_px": float(math.hypot(dx, dy)),
        "offset_arcsec": float(math.hypot(dx, dy) * TESS_PIXEL_ARCSEC),
    }


def _refine_event(
    t: np.ndarray,
    y: np.ndarray,
    resid: np.ndarray,
    cent1: np.ndarray | None,
    cent2: np.ndarray | None,
    tc0: float,
    d0: float,
    sector: int,
    min_coverage: float = MIN_COVERAGE,
    aperture_kw: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Fit one peak and return a measured event, or None if it fails the cuts."""
    ap = dict(LOCAL_DEPTH_KW if aperture_kw is None else aperture_kw)
    in_frac = float(ap["in_frac"])
    out_in = float(ap["out_in"])
    out_out = float(ap["out_out"])
    fit = _fit_event(t, y, tc0, d0)
    if fit is None:
        return None
    tc = tc0 + fit["shift"]
    t14 = fit["t14"]
    if not np.isfinite(t14) or t14 > MAX_T14_DAYS + 1e-6 or t14 < 0.02:
        return None
    meas = local_depth(t, 1.0 + y, tc, t14, **ap)
    if meas is None or not np.isfinite(meas["depth"]) or meas["depth"] <= 0 or meas["depth_err"] <= 0:
        return None
    cadence = float(np.median(np.diff(t)))
    expected = 0.9 * t14 / cadence if cadence > 0 else 0.0
    coverage = meas["n_in"] / expected if expected > 0 else 0.0
    dt = t - tc
    nl = int(np.count_nonzero((dt >= -out_out * t14) & (dt <= -out_in * t14)))
    nr = int(np.count_nonzero((dt >= out_in * t14) & (dt <= out_out * t14)))
    if coverage < min_coverage or nl < 10 or nr < 10:
        return None
    left = (dt >= -in_frac * t14) & (dt < 0.0)
    right = (dt >= 0.0) & (dt <= in_frac * t14)
    out = (np.abs(dt) >= out_in * t14) & (np.abs(dt) <= out_out * t14)
    if int(left.sum()) < 4 or int(right.sum()) < 4 or int(out.sum()) < 16:
        return None
    xo, yo = dt[out], (1.0 + y)[out]
    coef = np.polyfit(xo, yo, 1)
    res = yo - np.polyval(coef, xo)
    sigma = robust_sigma(res)
    if np.isfinite(sigma) and sigma > 0:
        k = np.abs(res) < 3.5 * sigma
        if int(k.sum()) >= 8:
            coef = np.polyfit(xo[k], yo[k], 1)
    dleft = -float(np.median((1.0 + y)[left] - np.polyval(coef, dt[left])))
    dright = -float(np.median((1.0 + y)[right] - np.polyval(coef, dt[right])))
    if dleft < MIN_HALF_RATIO * meas["depth"] or dright < MIN_HALF_RATIO * meas["depth"]:
        return None
    half_ratio = float(min(dleft, dright) / max(dleft, dright)) if max(dleft, dright) > 0 else 0.0

    rm = local_depth(t, 1.0 + resid, tc, t14, **ap)
    rd = float(rm["depth"]) if rm is not None else None
    re_ = float(rm["depth_err"]) if rm is not None else None
    rsnr = float(rd / re_) if (rd is not None and re_ is not None and re_ > 0) else None
    centroid = _event_centroid(t, cent1, cent2, tc, t14)
    return {
        "sector": int(sector), "tc": float(tc), "t14": float(t14),
        "depth": float(meas["depth"]), "depth_err": float(meas["depth_err"]),
        "snr": float(meas["depth"] / meas["depth_err"]),
        "n_in": int(meas["n_in"]), "n_out": int(meas["n_out"]), "coverage": float(coverage),
        "flat_frac": float(fit["flat_frac"]), "ingress_frac": float(fit["ingress_frac"]),
        "rchi2": float(fit["rchi2"]), "half_ratio": half_ratio,
        "resid_depth": rd, "resid_depth_err": re_, "resid_snr": rsnr,
        "resid_ratio": float(rd / meas["depth"]) if rd is not None else None,
        "centroid": centroid,
    }


def _refine_duration_search(
    t: np.ndarray,
    y: np.ndarray,
    resid: np.ndarray,
    cent1: np.ndarray | None,
    cent2: np.ndarray | None,
    tc0: float,
    sector: int,
    aperture_kw: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Fit one peak from every duration in the grid and keep the highest local SNR.

    A short-duration matched-filter peak can sit near the edge of a longer dip.
    Starting the trapezoid fit from every grid duration removes that bias without
    using the injection parameters. The existing cuts in ``_refine_event`` apply
    to every trial, and the selected fit must still reach local-depth SNR >= 7
    later in the pipeline.
    """
    best: dict[str, Any] | None = None
    for d0 in DURATIONS:
        ev = _refine_event(t, y, resid, cent1, cent2, tc0, d0, sector,
                           aperture_kw=aperture_kw)
        if ev is None:
            continue
        if best is None or ev["snr"] > best["snr"]:
            best = ev
    return best


def _star_sector_files(tic: int) -> list[tuple[int, Path]]:
    out: list[tuple[int, Path]] = []
    for path in sorted(Path(PROC_DIR).glob(f"tic_{int(tic)}_s*.npz")):
        m = re.search(r"_s(\d+)\.npz$", path.name)
        if m:
            out.append((int(m.group(1)), path))
    return sorted(out)


# Public names used by other pipeline stages (e.g. oso.aliassearch).
load_sector = _load_sector
star_sector_files = _star_sector_files


def _search_star(
    record: dict[str, Any], search_config: dict[str, Any] | None = None
) -> tuple[list[dict[str, Any]], int, int, int, int]:
    """Search every cached sector of one star with the active search config.

    Returns (refined events, n_sectors, n_raw_peaks, n_kept_peaks, n_cadences).
    """
    cfg = _normalise_search_config(search_config)
    peaks: list[dict[str, Any]] = []
    sectors: dict[int, tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray | None, np.ndarray | None]] = {}
    n_cadences = 0
    files = _star_sector_files(int(record["tic"]))
    for sector, path in files:
        data = _load_sector(path)
        if data is None:
            continue
        t, y = detrend_long(data["t"], data["flux"],
                            window_days=float(cfg["window_days"]),
                            n_iter=int(cfg["n_iter"]))
        if len(t) < 200:
            continue
        # _load_sector sorts by time and detrend_long keeps that order.
        resid = data["resid"]
        n_cadences += len(t)
        sectors[sector] = (t, y, resid, data["cent1"], data["cent2"])
        for peak in _scan_sector(t, y, resid, min_snr=float(cfg["pool_snr"])):
            peak["sector"] = sector
            peaks.append(peak)
    n_raw = len(peaks)
    chosen = _select_peaks(peaks)
    events: list[dict[str, Any]] = []
    for peak in chosen:
        t, y, resid, cent1, cent2 = sectors[peak["sector"]]
        ev = _refine_duration_search(t, y, resid, cent1, cent2, peak["tc"], peak["sector"],
                                     aperture_kw=cfg["aperture"])
        if ev is not None:
            ev["snr_mf"] = float(peak["snr_mf"])
            events.append(ev)
    return events, len(sectors), n_raw, len(chosen), n_cadences


# ---------------------------------------------------------------------------
# Ephemeris comparison, common-mode flag and classification
# ---------------------------------------------------------------------------

def _full_ephemerides(record: dict[str, Any]) -> list[dict[str, Any]]:
    """Primary ephemerides available for this star.

    Covers the main signal, the refined extension ephemeris, every extension
    candidate and every BLS peak stored in the vetted record. Candidate
    alternates do not carry an independent t0 and are not separate ephemerides.
    """
    out: list[dict[str, Any]] = []
    seen: set[tuple[str, float, float]] = set()

    def add(source: str, period: Any, t0: Any, duration_hours: Any) -> None:
        try:
            p = float(period)
            t_zero = float(t0)
        except (TypeError, ValueError):
            return
        if not (np.isfinite(p) and p > 0 and np.isfinite(t_zero)):
            return
        try:
            dur_h = float(duration_hours)
        except (TypeError, ValueError):
            dur_h = 0.0
        if not np.isfinite(dur_h) or dur_h < 0:
            dur_h = 0.0
        key = (source, round(p, 6), round(t_zero, 6))
        if key in seen:
            return
        seen.add(key)
        out.append({"source": source, "period_days": p, "t0": t_zero,
                    "duration_hours": dur_h, "duration_days": dur_h / 24.0})

    signal = record.get("signal") or {}
    add("signal", signal.get("period_days"), signal.get("t0"), signal.get("duration_hours"))
    extension = record.get("extension") or {}
    refined = extension.get("refined") or {}
    add("extension_refined", refined.get("period_days"), refined.get("t0"), refined.get("duration_hours"))
    for i, cand in enumerate(extension.get("candidates_evaluated") or []):
        add(f"extension_candidate_{i + 1}", cand.get("period_days"), cand.get("t0"), cand.get("duration_hours"))
    for i, peak in enumerate((record.get("bls") or {}).get("peaks") or []):
        dur = peak.get("duration")
        add(f"bls_peak_{i + 1}", peak.get("period"), peak.get("t0"),
            float(dur) * 24.0 if dur is not None else None)
    return out


def _match_ephemeris(record: dict[str, Any], tc: float, t14: float) -> dict[str, Any] | None:
    """Match an event time against existing ephemerides at primary/secondary phase."""
    best: dict[str, Any] | None = None
    for eph in _full_ephemerides(record):
        period = eph["period_days"]
        phase_days = ((tc - eph["t0"] + 0.5 * period) % period) - 0.5 * period
        tolerance = max(1.2 * t14, 0.5 * max(eph["duration_days"], t14) + 0.01, 0.06)
        if abs(phase_days) <= tolerance:
            kind = "primary"
        elif abs(abs(phase_days) - 0.5 * period) <= tolerance:
            kind = "secondary"
        else:
            continue
        score = abs(phase_days) if kind == "primary" else abs(abs(phase_days) - 0.5 * period)
        if best is not None and score >= best["_score"]:
            continue
        best = {
            "kind": kind, "source": eph["source"], "period_days": period, "t0": eph["t0"],
            "duration_hours": eph["duration_hours"], "phase_days": float(phase_days),
            "phase_fraction": float(phase_days / period), "tolerance_days": float(tolerance),
            "_score": score,
        }
    if best is not None:
        best.pop("_score", None)
    return best


def _flag_common_mode(events_by_id: dict[str, list[dict[str, Any]]], records: dict[str, dict[str, Any]]) -> None:
    """Set ``n_coincident`` and ``common_mode`` on every refined event.

    The coincidence pool holds shallow (depth < 2%) events with local SNR >= 5
    on stars that are not known objects. A sector systematic shows up as a dip
    at the same time in several unrelated stars, whereas real transits are not
    synchronized across the field.
    """
    pool: dict[int, list[tuple[str, float]]] = defaultdict(list)
    for oid, events in events_by_id.items():
        if (records.get(oid) or {}).get("label") == "known_object":
            continue
        for ev in events:
            if ev["snr"] >= 5.0 and ev["depth"] < COINCIDENCE_MAX_DEPTH:
                pool[ev["sector"]].append((oid, ev["tc"]))
    for oid, events in events_by_id.items():
        label = (records.get(oid) or {}).get("label")
        for ev in events:
            if ev["snr"] < 5.0:
                ev["n_coincident"] = 0
                ev["common_mode"] = False
                continue
            in_pool = label != "known_object" and ev["depth"] < COINCIDENCE_MAX_DEPTH
            if not in_pool:
                ev["n_coincident"] = 1
                ev["common_mode"] = False
                continue
            near = {star for star, tc in pool.get(ev["sector"], []) if abs(tc - ev["tc"]) <= COINCIDENCE_WINDOW_DAYS}
            ev["n_coincident"] = len(near)
            ev["common_mode"] = len(near) >= COINCIDENCE_MIN_STARS


def _event_eb_like(ev: dict[str, Any]) -> bool:
    """True when the event shape or depth looks like an eclipse or variable dip."""
    ingress = float(ev.get("ingress_frac") or 0.0)
    return bool(
        float(ev["depth"]) >= 0.02
        or (ingress > 0.38 and float(ev["depth"]) > 0.003)
        or float(ev.get("half_ratio") or 0.0) < 0.5
        or float(ev["t14"]) > 0.45
    )


def _clean_unmatched_events(
    events: list[dict[str, Any]], label: str, detection_snr: float = DETECTION_SNR
) -> list[dict[str, Any]]:
    """Clean events not predicted by an existing ephemeris, capped and sorted in time."""
    clean = [
        e for e in events
        if e["snr"] >= detection_snr and e.get("resid_ok") and not e.get("common_mode")
        and not e.get("centroid_hard") and e.get("ephemeris_match") is None
    ]
    cap = MAX_PAIRS_KNOWN_STAR if label == "known_object" else MAX_PAIRS_PER_STAR
    return sorted(sorted(clean, key=lambda e: -e["snr"])[:cap], key=lambda e: float(e["tc"]))


def _classify_event(record: dict[str, Any], ev: dict[str, Any]) -> None:
    """Attach flags, classification, planet_like and implied radius to an event."""
    t14 = float(ev["t14"])
    depth = float(ev["depth"])
    rd, rs, rr = ev.get("resid_depth"), ev.get("resid_snr"), ev.get("resid_ratio")
    if t14 > 0.27:
        resid_ok = bool(rd is not None and rd > 0 and rs is not None and rs >= 2.0
                        and (rr is None or rr >= 0.15))
    else:
        resid_ok = bool(rd is not None and rd > 0 and rs is not None and rs >= 0.5)
    ev["resid_ok"] = resid_ok
    common = bool(ev.get("common_mode"))
    centroid = ev.get("centroid")
    centroid_sig = float(centroid["significance"]) if centroid else None
    centroid_offset = float(centroid["offset_px"]) if centroid else None
    centroid_hard = bool(centroid is not None and centroid_sig is not None
                         and centroid_sig > 4.0 and centroid_offset is not None and centroid_offset > 0.02)
    centroid_warn = bool(centroid is not None and centroid_sig is not None and centroid_sig > 4.0 and not centroid_hard)
    ev["centroid_hard"] = centroid_hard

    star_label = record.get("label") or ""
    eph = ev.get("ephemeris_match")
    ingress = float(ev.get("ingress_frac") or 0.0)
    half_ratio = float(ev.get("half_ratio") or 0.0)
    deep = depth >= 0.02
    v_hard = ingress > 0.38 and depth > 0.003
    v_mild = ingress > 0.38 and depth <= 0.003
    long_duration = t14 > 0.45
    eb_like = star_label == "eclipsing_binary_candidate" or _event_eb_like(ev)

    flags: list[str] = []
    if eph is not None:
        flags.append("ephemeris_primary" if eph["kind"] == "primary" else "ephemeris_secondary")
    if common:
        flags.append("common_mode")
    if not resid_ok:
        flags.append("resid_veto")
    if centroid_hard:
        flags.append("centroid_off_target")
    elif centroid_warn:
        flags.append("centroid_high_sigma")
    if v_hard:
        flags.append("v_shaped_hard")
    elif v_mild:
        flags.append("v_shaped_mild")
    if deep:
        flags.append("deep_dip")
    if long_duration:
        flags.append("long_duration")
    if half_ratio < 0.5:
        flags.append("half_asymmetric")
    if star_label == "known_object":
        flags.append("known_star")
    elif star_label == "eclipsing_binary_candidate":
        flags.append("host_eclipsing_candidate")
    elif star_label == "variable_candidate":
        flags.append("host_variable_candidate")
    elif star_label == "blend_candidate":
        flags.append("host_blend_candidate")
    ev["flags"] = flags

    if eph is not None:
        classification = "existing_signal"
    elif common:
        classification = "common_mode_suspect"
    elif not resid_ok:
        classification = "trend_suspect"
    elif centroid_hard:
        classification = "blend_or_off_target"
    elif star_label == "known_object":
        classification = "known_star_dip"
    elif eb_like:
        classification = "eclipsing_or_variable_dip"
    else:
        classification = "single_transit_candidate"
    ev["classification"] = classification

    radius = implied_radius(depth, (record.get("stellar") or {}).get("radius_rsun"))
    ev["implied_radius_rjup"] = radius.get("radius_rjup")
    ev["implied_radius_rearth"] = radius.get("radius_rearth")
    planet_like = bool(
        classification == "single_transit_candidate"
        and depth <= 0.02
        and half_ratio >= 0.6
        and 0.03 <= t14 <= 0.42
        and (ingress <= 0.38 or depth <= 0.003)
        and (ev["implied_radius_rjup"] is None or ev["implied_radius_rjup"] <= 2.5)
    )
    ev["planet_like"] = planet_like
    ev["id"] = record.get("id")
    ev["tic"] = int(record["tic"])
    ev["star_label"] = star_label


# ---------------------------------------------------------------------------
# Long-period pairing
# ---------------------------------------------------------------------------

def _load_star_segments(tic: int, search_config: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Load and detrend all cached sectors of a star as contiguous segments."""
    cfg = _normalise_search_config(search_config)
    segments: list[dict[str, Any]] = []
    for sector, path in _star_sector_files(tic):
        data = _load_sector(path)
        if data is None:
            continue
        t, y = detrend_long(data["t"], data["flux"],
                            window_days=float(cfg["window_days"]), n_iter=int(cfg["n_iter"]))
        if len(t) < 200:
            continue
        breaks = np.where(np.diff(t) > GAP_DAYS)[0] + 1
        for idx in np.split(np.arange(len(t)), breaks):
            if len(idx) >= 50:
                segments.append({"sector": sector, "t": t[idx], "y": y[idx]})
    segments.sort(key=lambda s: float(s["t"][0]))
    return segments


def _epoch_at(
    segments: list[dict[str, Any]], tc: float, t14: float,
    min_coverage: float = MIN_COVERAGE,
    aperture_kw: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Measure a predicted epoch if it is covered by data well enough."""
    ap = dict(LOCAL_DEPTH_KW if aperture_kw is None else aperture_kw)
    for seg in segments:
        t = seg["t"]
        if tc < float(t[0]) - 0.5 * t14 or tc > float(t[-1]) + 0.5 * t14:
            continue
        lo = int(np.searchsorted(t, tc - 2.1 * t14, "left"))
        hi = int(np.searchsorted(t, tc + 2.1 * t14, "right"))
        if hi - lo < 24:
            return {"covered": False}
        ts, ys = t[lo:hi], seg["y"][lo:hi]
        meas = local_depth(ts, 1.0 + ys, tc, t14, **ap)
        if meas is None or meas["depth_err"] <= 0:
            return {"covered": False}
        cadence = float(np.median(np.diff(ts)))
        expected = 0.9 * t14 / cadence if cadence > 0 else 0.0
        coverage = meas["n_in"] / expected if expected > 0 else 0.0
        dt = ts - tc
        nl = int(np.count_nonzero((dt >= -2.0 * t14) & (dt <= -0.65 * t14)))
        nr = int(np.count_nonzero((dt >= 0.65 * t14) & (dt <= 2.0 * t14)))
        if coverage < min_coverage or nl < 6 or nr < 6:
            return {"covered": False}
        return {
            "covered": True, "sector": int(seg["sector"]), "tc": float(tc),
            "depth": float(meas["depth"]), "depth_err": float(meas["depth_err"]),
            "snr": float(meas["depth"] / meas["depth_err"]), "coverage": float(coverage),
        }
    return {"covered": False}


def _eval_alias(
    a: dict[str, Any], b: dict[str, Any], n: int, period: float,
    segments: list[dict[str, Any]], d_mean: float, pair_err: float,
    aperture_kw: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Test P = (tc_b - tc_a) / n at every predicted epoch inside data coverage."""
    t14 = 0.5 * (float(a["t14"]) + float(b["t14"]))
    tc_a = float(a["tc"])
    extra: list[dict[str, Any]] = []
    n_covered = n_detected = n_missed = 0
    for seg in segments:
        t = seg["t"]
        k_lo = int(math.ceil((float(t[0]) - tc_a) / period))
        k_hi = int(math.floor((float(t[-1]) - tc_a) / period))
        if k_hi < k_lo:
            continue
        for k in range(k_lo, k_hi + 1):
            if k == 0 or k == n:
                continue
            tc_pred = tc_a + k * period
            if abs(tc_pred - float(a["tc"])) < 0.15 or abs(tc_pred - float(b["tc"])) < 0.15:
                continue
            meas = _epoch_at([seg], tc_pred, t14, aperture_kw=aperture_kw)
            if not meas.get("covered"):
                continue
            n_covered += 1
            depth, err = float(meas["depth"]), float(meas["depth_err"])
            snr = float(meas["snr"])
            scale = max(err, pair_err)
            low = max(0.0, 0.33 * d_mean - 2.0 * scale)
            high = 2.5 * d_mean + 3.0 * scale
            consistent = bool(snr >= 2.0 and low <= depth <= high)
            if consistent:
                n_detected += 1
            else:
                n_missed += 1
            if len(extra) < 10:
                extra.append({
                    "tc_btjd": float(tc_pred), "sector": int(meas["sector"]),
                    "depth_ppm": depth * 1e6, "depth_err_ppm": err * 1e6, "snr": snr,
                    "coverage": float(meas["coverage"]), "consistent": consistent,
                })
    if n_missed > 0:
        status = "refuted"
    elif n_detected >= 1:
        status = "supported"
    else:
        status = "pair_only"
    return {
        "period_days": float(period), "alias_n": int(n), "status": status,
        "n_covered_extra": n_covered, "n_detected_extra": n_detected,
        "n_missed_extra": n_missed, "extra_epochs": extra,
    }


def _pair_duration_ok(a: dict[str, Any], b: dict[str, Any]) -> bool:
    t14a, t14b = float(a["t14"]), float(b["t14"])
    if max(t14a, t14b) / min(t14a, t14b) > MIN_DURATION_RATIO_FOR_PAIR:
        return False
    da, db = float(a["depth"]), float(b["depth"])
    err = math.hypot(float(a.get("depth_err") or 0.0), float(b.get("depth_err") or 0.0))
    return abs(da - db) <= max(3.0 * err, 0.35 * max(da, db))


def _existing_period_match(record: dict[str, Any], period: float, tol: float = 0.015) -> str | None:
    for eph in _full_ephemerides(record):
        if abs(period - eph["period_days"]) / eph["period_days"] <= tol:
            return eph["source"]
    return None


def _search_long_periods(
    record: dict[str, Any], events: list[dict[str, Any]], segments: list[dict[str, Any]],
    search_config: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Pair clean events across sectors and test long periods."""
    cfg = _normalise_search_config(search_config)
    detection_snr = float(cfg["detection_snr"])
    aperture_kw = cfg["aperture"]
    label = record.get("label") or ""
    # Events already predicted by an existing ephemeris carry no new timing
    # information: any long period built from them is an alias of the known
    # signal. Only events not matched to an existing ephemeris enter the pool.
    clean = _clean_unmatched_events(events, label, detection_snr=detection_snr)
    if len(clean) < 2 or not segments:
        return []

    alias_results: list[dict[str, Any]] = []
    for i in range(len(clean)):
        for j in range(i + 1, len(clean)):
            a, b = clean[i], clean[j]
            dt = float(b["tc"]) - float(a["tc"])
            if dt < LONG_PERIOD_MIN_DAYS:
                continue
            if not _pair_duration_ok(a, b):
                continue
            d_mean, _ = weighted_mean([a["depth"], b["depth"]], [a["depth_err"], b["depth_err"]])
            if not np.isfinite(d_mean) or d_mean <= 0:
                d_mean = 0.5 * (float(a["depth"]) + float(b["depth"]))
            pair_err = math.hypot(float(a["depth_err"]), float(b["depth_err"]))
            n_max = int(dt // LONG_PERIOD_MIN_DAYS)
            for n in range(1, n_max + 1):
                period = dt / n
                if period < LONG_PERIOD_MIN_DAYS - 1e-9:
                    continue
                res = _eval_alias(a, b, n, period, segments, float(d_mean), pair_err,
                                  aperture_kw=aperture_kw)
                res.update({
                    "a": a, "b": b, "dt_days": dt, "depth_ppm": float(d_mean) * 1e6,
                    "pair_err_ppm": pair_err * 1e6,
                    "duration_hours": 12.0 * (float(a["t14"]) + float(b["t14"])),
                })
                alias_results.append(res)

    def candidate_public(res: dict[str, Any], aliases: list[float] | None = None) -> dict[str, Any]:
        a, b = res["a"], res["b"]
        star_label = record.get("label") or ""
        existing = _existing_period_match(record, res["period_days"])
        both_existing = a.get("ephemeris_match") is not None and b.get("ephemeris_match") is not None
        eb_like = (
            star_label == "eclipsing_binary_candidate"
            or _event_eb_like(a) or _event_eb_like(b)
        )
        if existing is not None or both_existing:
            classification = "existing_signal_long_period"
        elif star_label == "known_object":
            classification = "known_star_long_period_pair"
        elif eb_like:
            classification = "eclipsing_or_variable_long_period"
        else:
            classification = "long_period_candidate"
        planet_like = bool(
            classification == "long_period_candidate"
            and a.get("planet_like") and b.get("planet_like")
        )
        flags: list[str] = []
        if existing is not None:
            flags.append("matches_existing_period")
        if both_existing:
            flags.append("both_events_existing_signal")
        if res["status"] == "pair_only":
            flags.append("pair_only")
        if res["status"] == "supported":
            flags.append("supported_by_extra_epochs")
        if res["n_missed_extra"] > 0:
            flags.append("missed_epochs")
        if star_label == "known_object":
            flags.append("known_star")
        if star_label == "eclipsing_binary_candidate":
            flags.append("host_eclipsing_candidate")
        if a.get("planet_like") and b.get("planet_like"):
            flags.append("both_events_planet_like")
        # Events on the same star that are not predicted by this period.
        predicted = []
        for k in range(-400, 401):
            tc_pred = float(a["tc"]) + k * float(res["period_days"])
            if tc_pred < float(segments[0]["t"][0]) - 2.0 or tc_pred > float(segments[-1]["t"][-1]) + 2.0:
                if k > 0 and tc_pred > float(segments[-1]["t"][-1]) + 2.0:
                    break
                continue
            predicted.append(tc_pred)
        n_other = 0
        for ev in events:
            if ev is a or ev is b or ev["snr"] < detection_snr:
                continue
            tol = max(0.3, 1.5 * float(ev["t14"]))
            if not any(abs(float(ev["tc"]) - tp) <= tol for tp in predicted):
                n_other += 1
        out = {
            "id": record.get("id"), "tic": int(record["tic"]), "star_label": star_label,
            "classification": classification, "planet_like": planet_like, "flags": flags,
            "period_days": float(res["period_days"]), "alias_n": int(res["alias_n"]),
            "status": res["status"],
            "n_covered_extra": int(res["n_covered_extra"]),
            "n_detected_extra": int(res["n_detected_extra"]),
            "n_missed_extra": int(res["n_missed_extra"]),
            "depth_ppm": float(res["depth_ppm"]), "depth_err_ppm": float(res["pair_err_ppm"]),
            "duration_hours": float(res["duration_hours"]),
            "dt_days": float(res["dt_days"]), "n_other_clean_events": int(n_other),
            "defining_events": [
                {"sector": int(a["sector"]), "tc_btjd": float(a["tc"]),
                 "duration_hours": float(a["t14"]) * 24.0, "depth_ppm": float(a["depth"]) * 1e6,
                 "snr": float(a["snr"]), "ephemeris_matched": a.get("ephemeris_match") is not None},
                {"sector": int(b["sector"]), "tc_btjd": float(b["tc"]),
                 "duration_hours": float(b["t14"]) * 24.0, "depth_ppm": float(b["depth"]) * 1e6,
                 "snr": float(b["snr"]), "ephemeris_matched": b.get("ephemeris_match") is not None},
            ],
            "extra_epochs": res["extra_epochs"],
        }
        if aliases is not None:
            alias_list = [float(p) for p in aliases[:12]]
            out["alias_periods"] = alias_list
            out["n_alias_periods"] = len(alias_list)
        return out

    candidates: list[dict[str, Any]] = []
    supported = [r for r in alias_results if r["status"] == "supported"]
    supported.sort(key=lambda r: (-r["n_detected_extra"], -r["n_covered_extra"], -r["depth_ppm"]))
    used_periods: list[float] = []
    for res in supported:
        if any(abs(res["period_days"] - p) / p < 0.01 for p in used_periods):
            continue
        used_periods.append(res["period_days"])
        cand = candidate_public(res)
        candidates.append(cand)
        if len(candidates) >= 3:
            break
    if candidates:
        return candidates

    pair_only = [r for r in alias_results if r["status"] == "pair_only" and r["alias_n"] == 1]
    if not pair_only:
        return []
    pair_only.sort(key=lambda r: (-(float(r["a"]["snr"]) + float(r["b"]["snr"])), -r["dt_days"]))
    best = pair_only[0]
    family = [r for r in alias_results
              if r["a"] is best["a"] and r["b"] is best["b"] and r["status"] == "pair_only"]
    aliases = sorted({round(r["period_days"], 6) for r in family if r["alias_n"] > 1}, reverse=True)
    return [candidate_public(best, aliases=aliases)]


# ---------------------------------------------------------------------------
# Injection-recovery validation
# ---------------------------------------------------------------------------

PINNED_VALIDATION_SECTORS = (
    (107, 100656225), (7, 114021052), (107, 121011020), (107, 121104034),
    (107, 124026958), (5, 13270989), (106, 139638029), (98, 139758317),
    (6, 143234741), (108, 146380072),
)


def _pick_injection_sectors(count: int = N_INJECTION_SECTORS) -> list[tuple[int, int, Path]]:
    """Deterministically choose well-sampled cached sectors from the sorted file list."""
    if count == N_INJECTION_SECTORS:
        pinned: list[tuple[int, int, Path]] = []
        for sector, tic in PINNED_VALIDATION_SECTORS:
            path = Path(PROC_DIR) / f"tic_{tic}_s{sector}.npz"
            if path.exists():
                pinned.append((sector, tic, path))
        if len(pinned) == len(PINNED_VALIDATION_SECTORS):
            return pinned
    files: list[tuple[int, int, Path]] = []
    for path in sorted(Path(PROC_DIR).glob("tic_*_s*.npz")):
        m = re.match(r"tic_(\d+)_s(\d+)\.npz$", path.name)
        if m:
            files.append((int(m.group(2)), int(m.group(1)), path))
    if not files:
        return []
    # Step evenly through the sorted cache file list; keep sectors whose
    # longest segment is long enough for a 12-hour dip plus out-of-transit wings.
    step = max(1, len(files) // max(count * 4, 1))
    picked: list[tuple[int, int, Path]] = []
    for idx in range(0, len(files), step):
        sector, tic, path = files[idx]
        data = _load_sector(path)
        if data is None or len(data["t"]) < 6000:
            continue
        t = data["t"]
        breaks = np.where(np.diff(t) > GAP_DAYS)[0] + 1
        segs = np.split(np.arange(len(t)), breaks)
        if not len(segs):
            continue
        longest = max(segs, key=len)
        span = float(t[longest[-1]] - t[longest[0]])
        if span < 4.0 or len(longest) < 3000:
            continue
        picked.append((sector, tic, path))
        if len(picked) >= count:
            break
    return picked


def _injection_positions_for(
    t: np.ndarray, longest: np.ndarray, duration: float,
    positions: tuple[float, ...] | None = None,
) -> list[float]:
    """Pick valid injection times along one segment for a given duration.

    The positions are quantiles of sampled times that have enough in-transit
    and out-of-transit cadences in the actual light curve. This prevents an
    injection from landing inside a short data gap (a gap that is smaller than
    GAP_DAYS is still a gap for the test signal).
    """
    if len(longest) == 0 or len(t) < 2:
        return []
    seg_t = t[longest]
    cadence = float(np.median(np.diff(t)))
    if not np.isfinite(cadence) or cadence <= 0:
        return []
    need = max(10, int(0.75 * duration / cadence))
    i0 = np.searchsorted(t, seg_t - 0.5 * duration, "left")
    i1 = np.searchsorted(t, seg_t + 0.5 * duration, "right")
    l0 = np.searchsorted(t, seg_t - 2.0 * duration, "left")
    l1 = np.searchsorted(t, seg_t - 0.75 * duration, "left")
    r0 = np.searchsorted(t, seg_t + 0.75 * duration, "right")
    r1 = np.searchsorted(t, seg_t + 2.0 * duration, "right")
    n_in = i1 - i0
    nl = l1 - l0
    nr = r1 - r0
    valid = (n_in >= need) & (nl >= 12) & (nr >= 12) & ((nl + nr) >= 24)
    cand = seg_t[valid]
    if len(cand) == 0:
        return []
    t_lo, t_hi = float(seg_t[0]), float(seg_t[-1])
    out: list[float] = []
    for frac in (INJECTION_POSITIONS if positions is None else positions):
        target = t_lo + frac * (t_hi - t_lo)
        tc0, tc1, lc0, lc1, rc0, rc1 = (
            target - 0.5 * duration, target + 0.5 * duration,
            target - 2.0 * duration, target - 0.75 * duration,
            target + 0.75 * duration, target + 2.0 * duration,
        )
        ni = int(np.searchsorted(t, tc1, "right") - np.searchsorted(t, tc0, "left"))
        n_l = int(np.searchsorted(t, lc1, "left") - np.searchsorted(t, lc0, "left"))
        n_r = int(np.searchsorted(t, rc1, "right") - np.searchsorted(t, rc0, "right"))
        if ni >= need and n_l >= 12 and n_r >= 12 and (n_l + n_r) >= 24:
            out.append(float(target))
        else:
            out.append(float(cand[int(np.argmin(np.abs(cand - target)))]))
    return out


def _background_consistent(
    t_base: np.ndarray, y_base: np.ndarray, ev: dict[str, Any],
    aperture_kw: dict[str, Any] | None = None,
) -> bool:
    """True when an un-injected sector already shows the recovered dip.

    Validation counts a recovery only when the injected dip is needed for the
    detection. If the un-injected baseline at the same time and fitted duration
    already has local-depth SNR >= 7 and at least half the recovered depth, the
    event is a background coincidence and is excluded.
    """
    ap = dict(LOCAL_DEPTH_KW if aperture_kw is None else aperture_kw)
    bm = local_depth(t_base, 1.0 + y_base, float(ev["tc"]), float(ev["t14"]), **ap)
    if bm is None or not np.isfinite(bm["depth_err"]) or bm["depth_err"] <= 0:
        return False
    return bool(bm["depth"] / bm["depth_err"] >= BACKGROUND_SNR_MIN
                and bm["depth"] >= BACKGROUND_DEPTH_FRACTION * float(ev["depth"]))


def _attenuation_check(
    selected: list[tuple[int, int, Path]],
) -> dict[str, Any]:
    """Measure how much 12-hour dip depth survives at three detrending windows."""
    rows: dict[float, dict[str, Any]] = {
        float(w): {"n": 0, "n_peak": 0, "fractions": []}
        for w in ATTENUATION_WINDOWS_DAYS
    }
    for _sector, _tic, path in selected:
        data = _load_sector(path)
        if data is None:
            continue
        t_all, flux_all = data["t"], data["flux"]
        breaks = np.where(np.diff(t_all) > GAP_DAYS)[0] + 1
        segs = np.split(np.arange(len(t_all)), breaks)
        if not len(segs):
            continue
        longest = max(segs, key=len)
        tcs = _injection_positions_for(t_all, longest, ATTENUATION_DURATION_DAYS)
        for tc in tcs:
            for depth in ATTENUATION_DEPTHS:
                flux_inj = flux_all.copy()
                flux_inj[np.abs(t_all - tc) <= 0.5 * ATTENUATION_DURATION_DAYS] -= depth
                flat, _ = tess.flatten(t_all, flux_inj,
                                       window_days=config.DEFAULT_CONFIG.flatten_window_days)
                resid = flat - 1.0
                for window in ATTENUATION_WINDOWS_DAYS:
                    t, y = detrend_long(t_all, flux_inj, window_days=window)
                    row = rows[float(window)]
                    row["n"] += 1
                    bm = local_depth(t, 1.0 + y, tc, ATTENUATION_DURATION_DAYS,
                                     **LOCAL_DEPTH_KW)
                    if bm is not None and np.isfinite(bm["depth"]):
                        row["fractions"].append(float(bm["depth"] / depth))
                    peaks = _scan_sector(t, y, resid)
                    if any(abs(p["tc"] - tc) <= 0.5 * ATTENUATION_DURATION_DAYS
                           for p in peaks):
                        row["n_peak"] += 1
    out_rows = []
    for window in ATTENUATION_WINDOWS_DAYS:
        row = rows[float(window)]
        fracs = row["fractions"]
        out_rows.append({
            "window_days": float(window), "n": int(row["n"]),
            "n_peak": int(row["n_peak"]),
            "median_depth_fraction": float(np.median(fracs)) if fracs else None,
            "mean_depth_fraction": float(np.mean(fracs)) if fracs else None,
            "p25_depth_fraction": float(np.percentile(fracs, 25)) if fracs else None,
        })
    return {
        "duration_hours": ATTENUATION_DURATION_DAYS * 24.0,
        "depths_ppm": [d * 1e6 for d in ATTENUATION_DEPTHS],
        "windows_days": list(ATTENUATION_WINDOWS_DAYS),
        "rows": out_rows,
        "method": (
            "Box dips of 12 h at 600, 1200 and 2400 ppm are injected at three positions "
            "in the same 10 real cached sectors; each injected curve is detrended with "
            "1.8-, 2.4- and 3.0-day masked Savitzky-Golay windows and the box depth is "
            "measured at the true time and duration with the same local aperture as "
            "recovery. n_peak counts matched-filter peaks within half a duration of the "
            "injected time. This isolates detrending attenuation; the production window "
            "remains 1.8 days."
        ),
    }


def _injection_recovery(
    search_cfg: dict[str, Any] | None = None, include_attenuation: bool = True,
    selected: list[tuple[int, int, Path]] | None = None,
    durations: tuple[float, ...] | None = None,
    depths: tuple[float, ...] | None = None,
    positions: tuple[float, ...] | None = None,
    per_sector: bool = False,
) -> dict[str, Any]:
    """Inject box dips into real sectors and measure recovery of the search."""
    t0 = time.time()
    cfg = search_cfg or {}
    durations = tuple(INJECTION_DURATIONS if durations is None else durations)
    depths = tuple(INJECTION_DEPTHS if depths is None else depths)
    positions = tuple(INJECTION_POSITIONS if positions is None else positions)
    window_days = float(cfg.get("window_days", WINDOW_DAYS))
    n_iter = int(cfg.get("n_iter", WINDOW_N_ITER))
    aperture = dict(cfg.get("aperture") or LOCAL_DEPTH_KW)
    pool_snr = float(cfg.get("pool_snr", POOL_SNR))
    detection_snr = float(cfg.get("detection_snr", DETECTION_SNR))
    if selected is None:
        selected = _pick_injection_sectors()
    cells: list[dict[str, Any]] = []
    fraction_rows: dict[tuple[float, float], list[float]] = defaultdict(list)
    peak_rows: dict[tuple[float, float], list[int]] = defaultdict(list)
    rec_rows: dict[tuple[float, float], list[int]] = defaultdict(list)
    clean_rows: dict[tuple[float, float], list[int]] = defaultdict(list)
    background_rows: dict[tuple[float, float], int] = defaultdict(int)
    background_site_rows: dict[tuple[float, float], int] = defaultdict(int)
    sector_rows: dict[tuple[float, float], dict[str, dict[str, int]]] = defaultdict(dict)
    n_used = 0
    for sector, tic, path in selected:
        data = _load_sector(path)
        if data is None:
            continue
        t_all, flux_all = data["t"], data["flux"]
        cent1, cent2 = data["cent1"], data["cent2"]
        t_base, y_base = detrend_long(t_all, flux_all, window_days=window_days, n_iter=n_iter)
        breaks = np.where(np.diff(t_all) > GAP_DAYS)[0] + 1
        segs = np.split(np.arange(len(t_all)), breaks)
        longest = max(segs, key=len)
        n_used += 1
        sector_key = f"{sector}:{tic}"
        for duration in durations:
            tcs = _injection_positions_for(t_all, longest, duration, positions=positions)
            for tc in tcs:
                for depth in depths:
                    key = (duration, depth)
                    srow = sector_rows[key].setdefault(
                        sector_key, {"n": 0, "n_recovered": 0, "n_background": 0,
                                    "n_background_sites": 0, "n_clean": 0}
                    )
                    flux_inj = flux_all.copy()
                    flux_inj[np.abs(t_all - tc) <= 0.5 * duration] -= depth
                    flat, _ = tess.flatten(t_all, flux_inj, window_days=config.DEFAULT_CONFIG.flatten_window_days)
                    resid = flat - 1.0
                    t, y = detrend_long(t_all, flux_inj, window_days=window_days, n_iter=n_iter)
                    peaks = _scan_sector(t, y, resid, min_snr=pool_snr)
                    near = [p for p in peaks if abs(p["tc"] - tc) <= 0.5 * duration]
                    srow["n"] += 1
                    # Counted before any detection or refinement cut so a
                    # filtering bug cannot silently zero the background count.
                    if _background_consistent(t_base, y_base,
                                              {"tc": tc, "t14": duration, "depth": depth},
                                              aperture_kw=aperture):
                        background_site_rows[key] += 1
                        srow["n_background_sites"] += 1
                    peak_rows[key].append(1 if near else 0)
                    if not near:
                        rec_rows[key].append(0)
                        clean_rows[key].append(0)
                        fraction_rows[key].append(float("nan"))
                        continue
                    best_peak = max(near, key=lambda p: p["snr_mf"])
                    ev = _refine_duration_search(
                        t, y, resid, cent1, cent2, best_peak["tc"], sector,
                        aperture_kw=aperture,
                    )
                    ok = bool(
                        ev is not None
                        and abs(ev["tc"] - tc) <= 0.5 * duration
                        and 0.5 * duration <= ev["t14"] <= 1.8 * duration
                        and ev["snr"] >= detection_snr
                    )
                    if ok and _background_consistent(t_base, y_base, ev, aperture_kw=aperture):
                        background_rows[key] += 1
                        srow["n_background"] += 1
                        ok = False
                    rec_rows[key].append(1 if ok else 0)
                    if ok:
                        srow["n_recovered"] += 1
                        fraction_rows[key].append(float(ev["depth"] / depth))
                        rd, rs, rr, t14 = ev.get("resid_depth"), ev.get("resid_snr"), ev.get("resid_ratio"), ev["t14"]
                        # Injected event passes the same residual consistency rule
                        # as a real candidate (no common-mode pool in a single test).
                        if t14 > 0.27:
                            rok = bool(rd is not None and rd > 0 and rs is not None and rs >= 2.0 and (rr is None or rr >= 0.15))
                        else:
                            rok = bool(rd is not None and rd > 0 and rs is not None and rs >= 0.5)
                        cent_ok = not (ev.get("centroid") is not None and ev["centroid"]["significance"] > 4.0
                                       and ev["centroid"]["offset_px"] > 0.02)
                        clean_rows[key].append(1 if (rok and cent_ok) else 0)
                        if rok and cent_ok:
                            srow["n_clean"] += 1
                    else:
                        fraction_rows[key].append(float("nan"))
                        clean_rows[key].append(0)
    for duration in durations:
        for depth in depths:
            key = (duration, depth)
            n = len(rec_rows[key])
            if n == 0:
                continue
            rec = sum(rec_rows[key])
            clean = sum(clean_rows[key])
            fracs = [f for f in fraction_rows[key] if np.isfinite(f)]
            cell = {
                "duration_hours": duration * 24.0, "depth_ppm": depth * 1e6,
                "n": n, "n_peak": int(sum(peak_rows[key])), "n_recovered": int(rec),
                "n_background": int(background_rows[key]),
                "n_background_sites": int(background_site_rows[key]), "n_clean": int(clean),
                "recovery_rate": rec / n, "clean_rate": clean / n,
                "median_depth_fraction": float(np.median(fracs)) if fracs else None,
                "n_depth_fraction": len(fracs),
            }
            if per_sector:
                cell["by_sector"] = dict(sector_rows[key])
            cells.append(cell)
    summary = []
    for depth in depths:
        rows = [c for c in cells if abs(c["depth_ppm"] - depth * 1e6) < 1e-6]
        n = sum(c["n"] for c in rows)
        rec = sum(c["n_recovered"] for c in rows)
        clean = sum(c["n_clean"] for c in rows)
        background = sum(c["n_background"] for c in rows)
        background_sites = sum(c["n_background_sites"] for c in rows)
        summary.append({
            "depth_ppm": depth * 1e6, "n": int(n), "n_recovered": int(rec),
            "n_background": int(background), "n_background_sites": int(background_sites),
            "rate": rec / n if n else None,
            "n_clean": int(clean), "clean_rate": clean / n if n else None,
        })
    positions_text = (
        "three valid sampled-time positions" if len(positions) == 3
        else f"{len(positions)} valid sampled-time position" + ("" if len(positions) == 1 else "s")
    )
    return {
        "method": (
            f"Box-shaped dips injected at {positions_text} along the "
            f"longest segment of {n_used} real cached sectors (positions avoid short data gaps), "
            "processed with the same 1.8-day masked detrending, 3.5-sigma box matched-filter "
            "scan, standard 0.75-day flatten residual veto and trapezoid refinement. "
            f"Every matched-filter peak is fitted from every duration in the "
            f"{min(durations) * 24.0:.2f}-{max(durations) * 24.0:.2f} h grid, "
            "and the valid fit with the highest local depth SNR is kept. Recovery requires "
            f"the matched-filter peak within half a duration, the refined time within half a "
            f"duration, the fitted duration within factors 0.5-1.8, and local depth SNR >= {detection_snr:g}. "
            f"A recovery is excluded as a background coincidence when the un-injected sector "
            f"at the same time and fitted duration also has local depth SNR >= {BACKGROUND_SNR_MIN:g} and at least "
            "half the recovered depth. n_background_sites counts pre-existing strong dips at "
            "the true injected time and duration before any detection cut and independent of "
            "the peak scan, so a peak-filter mistake cannot zero that count; it still uses "
            "detrending and the local-depth thresholds. The clean rate also requires the "
            "residual veto and real centroid test to pass; median depth fraction is over "
            "genuine recoveries only."
        ),
        "n_sectors": n_used,
        "sectors": [{"sector": s, "tic": tic} for s, tic, _ in selected],
        "positions_fraction": list(positions),
        "durations_hours": [d * 24.0 for d in durations],
        "depths_ppm": [d * 1e6 for d in depths],
        "search_config": {
            "window_days": window_days, "n_iter": n_iter,
            "aperture": aperture, "pool_snr": pool_snr,
            "detection_snr": detection_snr,
        },
        "cells": cells,
        "summary": summary,
        "attenuation_check": _attenuation_check(selected) if include_attenuation else None,
        "runtime_s": float(time.time() - t0),
    }


PROBE_DURATION_DAYS = 0.17
PROBE_DEPTH = 5000e-6


def _strong_injection_probe(
    selected: list[tuple[int, int, Path]], records: dict[int, dict[str, Any]] | None = None
) -> dict[str, Any]:
    """Inject a strong test signal and verify the search and classification path finds it."""
    if not selected:
        return {"passed": False, "n_probes": 0, "n_found": 0, "details": [],
                "note": "No cached sector was available for the probe."}
    sector, tic, path = selected[0]
    data = _load_sector(path)
    if data is None:
        return {"passed": False, "n_probes": 0, "n_found": 0, "details": [],
                "note": "The probe sector could not be loaded."}
    t_all, flux_all = data["t"], data["flux"]
    cent1, cent2 = data["cent1"], data["cent2"]
    duration = PROBE_DURATION_DAYS
    depth = PROBE_DEPTH
    record = (records or {}).get(int(tic)) or {
        "id": f"PROBE-{int(tic)}", "tic": int(tic), "label": "", "stellar": {},
    }
    breaks = np.where(np.diff(t_all) > GAP_DAYS)[0] + 1
    longest = max(np.split(np.arange(len(t_all)), breaks), key=len)
    tcs = _injection_positions_for(t_all, longest, duration)
    t_base, y_base = detrend_long(t_all, flux_all)
    # Keep the injected test signal away from epochs already predicted by an
    # existing ephemeris; otherwise the pipeline correctly calls it existing_signal.
    probe_tcs: list[float] = []
    lo, hi = float(t_all[longest[0]]), float(t_all[longest[-1]])
    for base in tcs:
        options = [base] if _match_ephemeris(record, base, duration) is None else [
            base + off for off in (0.25, -0.25, 0.5, -0.5, 0.75, -0.75, 1.0, -1.0, 1.5, -1.5)
        ]
        for cand in options:
            if not (lo + 0.5 * duration + 0.1 <= cand <= hi - 0.5 * duration - 0.1):
                continue
            if _match_ephemeris(record, cand, duration) is not None:
                continue
            if _background_consistent(t_base, y_base, {"tc": cand, "t14": duration, "depth": depth}):
                continue
            if (np.count_nonzero(np.abs(t_all - cand) <= 0.5 * duration) < 5
                    or np.count_nonzero(np.abs(t_all - cand) <= 1.5 * duration) < 15):
                continue
            probe_tcs.append(float(cand))
            break
    tcs = probe_tcs
    details: list[dict[str, Any]] = []
    for tc in tcs:
        flux_inj = flux_all.copy()
        flux_inj[np.abs(t_all - tc) <= 0.5 * duration] -= depth
        flat, _ = tess.flatten(t_all, flux_inj,
                              window_days=config.DEFAULT_CONFIG.flatten_window_days)
        resid = flat - 1.0
        t, y = detrend_long(t_all, flux_inj)
        peaks = _scan_sector(t, y, resid)
        near = [p for p in peaks if abs(p["tc"] - tc) <= 0.5 * duration]
        found = False
        classification = None
        resid_ok = None
        flags: list[str] = []
        if near:
            best = max(near, key=lambda p: p["snr_mf"])
            ev = _refine_duration_search(t, y, resid, cent1, cent2, best["tc"], sector)
            basic = bool(
                ev is not None
                and abs(ev["tc"] - tc) <= 0.5 * duration
                and 0.5 * duration <= ev["t14"] <= 1.8 * duration
                and ev["snr"] >= DETECTION_SNR
                and not _background_consistent(t_base, y_base, ev)
            )
            if basic and ev is not None:
                ev["ephemeris_match"] = _match_ephemeris(record, ev["tc"], ev["t14"])
                _classify_event(record, ev)
                classification = ev.get("classification")
                resid_ok = bool(ev.get("resid_ok"))
                flags = list(ev.get("flags") or [])
                found = bool(
                    ev.get("resid_ok") and not ev.get("common_mode")
                    and not ev.get("centroid_hard")
                    and classification in ("single_transit_candidate", "known_star_dip",
                                           "eclipsing_or_variable_dip")
                )
        details.append({
            "tc_btjd": float(tc), "found": found, "n_peaks": len(peaks),
            "classification": classification, "resid_ok": resid_ok, "flags": flags,
        })
    n_found = sum(1 for d in details if d["found"])
    return {
        "passed": bool(len(details) > 0 and n_found == len(details)),
        "sector": int(sector), "tic": int(tic), "duration_hours": duration * 24.0,
        "depth_ppm": depth * 1e6, "n_probes": len(details), "n_found": n_found,
        "details": details,
        "note": "A 5000 ppm, 4.08 h dip is injected at every valid position in a validation "
                "sector with no existing ephemeris and put through scan, multi-duration "
                "refinement, the SNR cut, the background check, existing-ephemeris matching, "
                "residual and centroid flags, and classification. It does not test long-period "
                "pairing, multi-sector matching, candidate ranking or payload export.",
    }


def _background_gate_probe(selected: list[tuple[int, int, Path]]) -> dict[str, Any]:
    """Verify the background gate fires on a real pre-existing dip."""
    if not selected:
        return {"passed": False, "note": "No cached sector was available for the probe."}
    sector, tic, path = selected[0]
    data = _load_sector(path)
    if data is None:
        return {"passed": False, "note": "The probe sector could not be loaded."}
    t_all, flux_all = data["t"], data["flux"]
    duration = PROBE_DURATION_DAYS
    depth = PROBE_DEPTH
    breaks = np.where(np.diff(t_all) > GAP_DAYS)[0] + 1
    longest = max(np.split(np.arange(len(t_all)), breaks), key=len)
    tcs = _injection_positions_for(t_all, longest, duration)
    if not tcs:
        return {"passed": False, "note": "No valid probe time was available."}
    t_base, y_base = detrend_long(t_all, flux_all)
    tc = tcs[0]
    for cand in tcs:
        ev = {"tc": cand, "t14": duration, "depth": depth}
        if not _background_consistent(t_base, y_base, ev):
            tc = cand
            break
    ev = {"tc": tc, "t14": duration, "depth": depth}
    clean_flagged = bool(_background_consistent(t_base, y_base, ev))
    flux_pre = flux_all.copy()
    flux_pre[np.abs(t_all - tc) <= 0.5 * duration] -= depth
    t_pre, y_pre = detrend_long(t_all, flux_pre)
    pre_flagged = bool(_background_consistent(t_pre, y_pre, ev))
    return {
        "passed": bool((not clean_flagged) and pre_flagged),
        "sector": int(sector), "tic": int(tic), "tc_btjd": float(tc),
        "depth_ppm": depth * 1e6, "duration_hours": duration * 24.0,
        "clean_baseline_flagged": clean_flagged,
        "injected_baseline_flagged": pre_flagged,
        "note": "A 5000 ppm dip is added to the un-injected baseline at a clean time; "
                "the background gate must flag it there and not flag the clean baseline. "
                "This is separate from the scan-filter-independent n_background_sites count "
                "(which still uses the same detrending and local-depth thresholds).",
    }


def _data_integrity_checks() -> dict[str, Any]:
    """Run the repeatable data-integrity probes and record what remains untested."""
    selected_all = _pick_injection_sectors(count=N_INJECTION_SECTORS)
    records: dict[int, dict[str, Any]] = {}
    vetted_path = _vetted_path()
    if vetted_path.exists():
        try:
            for rec in json.loads(vetted_path.read_text()):
                if rec.get("tic") is not None:
                    records[int(rec["tic"])] = rec
        except Exception:
            records = {}
    selected = selected_all[:1]
    for item in selected_all:
        rec = records.get(int(item[1]))
        if rec is None or not _full_ephemerides(rec):
            selected = [item]
            break
    strong = _strong_injection_probe(selected, records)
    background = _background_gate_probe(selected)
    return {
        "strong_injection_probe": strong,
        "background_gate_probe": background,
        "passed": bool(strong.get("passed") and background.get("passed")),
        "passed_scope": (
            "passed covers only strong_injection_probe and background_gate_probe; score "
            "recompute, payload write guards, multi-sector dedupe, shared-payload equality, "
            "interrupted-write rollback, sector coverage maps, off-target confirmation wording, "
            "dashboard reload determinism and both browser tests are checked in the tests and "
            "CI, not by this flag."
        ),
        "reload_check": (
            "The Python tests compare results/longsearch.json and web/public/data/longsearch.json "
            "byte for byte, round-trip the payload through JSON, recompute the ranking from the "
            "candidate fields and verify every candidate appears once with the same rank, score, "
            "range, reason, main risk and evidence fingerprint. Each evidence fingerprint is a SHA-256 "
            "of every candidate field except the derived ranking fields. Before writing, the payload is "
            "checked against a snapshot of the candidate set, evidence fingerprints, events, counts and "
            "ranking taken from the search result, and internal counts must match the candidate and "
            "event lists. Shared payload files are written through one atomic pair helper and checked "
            "byte for byte between results/ and web/public/data/ on every report and full run. The CI "
            "browser tests load the ranking panel at 390x844 and both single-event viewer pages, compare "
            "displayed scores, ranges, coverage maps, pixel verdicts and priorities with the payloads, "
            "exercise hover readouts and chart toggles, and check for horizontal overflow."
        ),
        "not_tested": [
            "The strong-injection probe uses one real sector, one duration and one depth; "
            "weak injections remain incomplete and are reported separately in injection_recovery. "
            "It does not exercise long-period pairing, multi-sector matching, candidate ranking "
            "or payload export.",
            "The background probes use one real sector and one injected pre-existing dip; "
            "real stellar variability can add background events that these probes do not cover. "
            "n_background_sites bypasses the peak scan but still uses detrending, the local-depth "
            "aperture and the background-consistency thresholds.",
            "Multi-sector matching sees only the events kept per star by the search (up to 15 "
            "strongest peaks); a faint matching dip in another sector could be dropped before "
            "the check. The current candidate stars have 8, 8, 5 and 10 reported events.",
            "The payload write guard checks scores, ranges, reasons, evidence fingerprints, events "
            "and counts inside one process. It cannot detect a candidate that was already missing "
            "before the guard snapshot was taken (upstream search data loss). Atomic pair writes "
            "roll back on a normal exception and never leave a half-written JSON file; a hard kill "
            "between the two renames can leave one old and one new complete file, which the shared "
            "payload check detects on the next report or full run. Multi-sector dedupe, missing-sector "
            "reporting, coverage-map short/missing states and the expected-sector helper are tested on "
            "synthetic rows because the canonical results have no duplicate event and no missing "
            "expected sector; a flagged star's expected extras come from extension.extra_sectors_expected.",
            "The phone-width browser test checks the ranking panel layout, score range and coverage chips "
            "at 390x844; the viewer browser test checks both events at 1100 px wide, not every page or "
            "screen size. The viewer chart is not checked at phone width in an automated test, and its "
            "robust baseline is not tested against synthetic outlier curves.",
            "Sector coverage thresholds are fixed definitions (under 75% of 27.4 days or under 60% of the "
            "nominal 2-minute cadence count). They flag short data but do not measure science quality, "
            "and a sector with a large gap can still pass if its total span and cadence count are high.",
            "The second-look lower-threshold pass is validated on 10 pinned sectors and one injection grid. "
            "Its accepted detection-threshold variant is not promoted to the canonical ranking; new dips "
            "are follow-up targets only and are not checked with the single-event pixel test.",
            "The sensitivity pass uses 10 pinned cached sectors and one fixed injection grid, so "
            "it does not cover other noise levels or real transits of different shapes.",
        ],
    }


def _star_sector_ranges(tic: int) -> dict[int, tuple[float, float]]:
    """Time range of every cached sector for one star."""
    out: dict[int, tuple[float, float]] = {}
    for sector, path in _star_sector_files(int(tic)):
        data = _load_sector(path)
        if data is not None and len(data["t"]):
            out[int(sector)] = (float(data["t"][0]), float(data["t"][-1]))
    return out


def _coverage_map(tic: int, expected_sectors: list[int] | None = None) -> list[dict[str, Any]]:
    """Sector-by-sector coverage for one candidate star.

    Every expected sector and every cached sector is listed. Missing sectors
    have ``present=False`` and ``missing=True``. A present sector is short when
    its time span is below 75% of a 27.4-day sector or its finite cadence count
    is below 60% of the nominal 2-minute count.
    """
    files = dict(_star_sector_files(int(tic)))
    expected = {int(s) for s in (expected_sectors or []) if s is not None}
    sectors = sorted(expected | set(files))
    rows: list[dict[str, Any]] = []
    for sector in sectors:
        path = files.get(sector)
        data = _load_sector(path) if path is not None else None
        if data is None or len(data["t"]) == 0:
            rows.append({
                "sector": sector, "present": False, "missing": True, "short": False,
                "n_cadences": 0, "span_days": 0.0, "start_btjd": None, "end_btjd": None,
                "max_gap_days": None, "span_fraction": 0.0, "cadence_fraction": 0.0,
                "short_reason": "missing",
            })
            continue
        t = np.asarray(data["t"], dtype=float)
        span = float(t[-1] - t[0]) if len(t) > 1 else 0.0
        max_gap = float(np.max(np.diff(t))) if len(t) > 1 else 0.0
        span_fraction = span / TESS_SECTOR_DAYS
        cadence_fraction = len(t) / TESS_CADENCES_PER_SECTOR
        reasons: list[str] = []
        if span_fraction < SHORT_SECTOR_SPAN_FRACTION:
            reasons.append("short_span")
        if cadence_fraction < SHORT_CADENCE_FRACTION:
            reasons.append("few_cadences")
        rows.append({
            "sector": sector, "present": True, "missing": False,
            "short": bool(reasons), "short_reason": "+".join(reasons) or None,
            "n_cadences": int(len(t)), "span_days": round(span, 3),
            "start_btjd": round(float(t[0]), 4), "end_btjd": round(float(t[-1]), 4),
            "max_gap_days": round(max_gap, 3),
            "span_fraction": round(span_fraction, 4),
            "cadence_fraction": round(cadence_fraction, 4),
        })
    return rows


def _add_coverage_to_multi(multi: dict[str, Any], tic: int, expected_sectors: list[int]) -> None:
    cov = _coverage_map(tic, expected_sectors)
    multi["coverage_map"] = cov
    multi["short_sectors"] = [r["sector"] for r in cov if r.get("short")]
    multi["n_short_sectors"] = len(multi["short_sectors"])
    missing = [r["sector"] for r in cov if r.get("missing")]
    if missing != list(multi.get("missing_sectors") or []):
        # The coverage map reads the same cache as the search ranges; keep the
        # missing list consistent if a sector became unreadable.
        multi["missing_sectors"] = missing
        multi["n_missing_sectors"] = len(missing)


SENSITIVITY_TARGET_DEPTHS_PPM = (300.0, 600.0, 1200.0)
SENSITIVITY_ALL_DEPTHS_PPM = (300.0, 600.0, 1200.0, 2400.0)


def _sensitivity_variants() -> list[tuple[str, dict[str, Any]]]:
    """Detrending and aperture variants tested against the same injection grid."""
    ap = dict(LOCAL_DEPTH_KW)
    return [
        ("window_2.4", {"window_days": 2.4, "n_iter": WINDOW_N_ITER, "aperture": ap}),
        ("window_1.4", {"window_days": 1.4, "n_iter": WINDOW_N_ITER, "aperture": ap}),
        ("aperture_in0.40", {"window_days": WINDOW_DAYS, "n_iter": WINDOW_N_ITER,
                              "aperture": {**ap, "in_frac": 0.40}}),
        ("aperture_in0.35", {"window_days": WINDOW_DAYS, "n_iter": WINDOW_N_ITER,
                              "aperture": {**ap, "in_frac": 0.35}}),
        ("aperture_out0.60_2.5", {"window_days": WINDOW_DAYS, "n_iter": WINDOW_N_ITER,
                                   "aperture": {**ap, "out_in": 0.60, "out_out": 2.5}}),
    ]


def _sensitivity_decision(
    baseline_summary: list[dict[str, Any]], variant_summary: list[dict[str, Any]]
) -> tuple[str, str]:
    """Reject any variant that raises background counts or lowers 300-1200 ppm recovery."""
    base = {round(float(r["depth_ppm"])): r for r in baseline_summary}
    var = {round(float(r["depth_ppm"])): r for r in variant_summary}
    reasons: list[str] = []
    for depth in SENSITIVITY_ALL_DEPTHS_PPM:
        d = int(depth)
        if d not in base or d not in var:
            reasons.append(f"{d} ppm row missing")
            continue
        b, v = base[d], var[d]
        if int(v["n_background"]) > int(b["n_background"]):
            reasons.append(
                f"{d} ppm background count rose from {int(b['n_background'])} to {int(v['n_background'])}"
            )
        if int(v["n_background_sites"]) > int(b["n_background_sites"]):
            reasons.append(
                f"{d} ppm background sites rose from {int(b['n_background_sites'])} "
                f"to {int(v['n_background_sites'])}"
            )
    gains: list[int] = []
    for depth in SENSITIVITY_TARGET_DEPTHS_PPM:
        d = int(depth)
        if d not in base or d not in var:
            continue
        b_rec, v_rec = int(base[d]["n_recovered"]), int(var[d]["n_recovered"])
        if v_rec < b_rec:
            reasons.append(f"{d} ppm recovery fell from {b_rec} to {v_rec}")
        elif v_rec > b_rec:
            gains.append(d)
    if not gains:
        reasons.append("no recovery gain at 300-1200 ppm")
    if reasons:
        return "rejected", "; ".join(reasons)
    return "accepted", f"background did not rise and recovery improved at {', '.join(map(str, gains))} ppm"


def _sensitivity_run_variant(
    args: tuple[str, dict[str, Any], list[tuple[int, int, Path]]]
) -> tuple[str, dict[str, Any], list[dict[str, Any]]]:
    name, cfg, selected = args
    out = _injection_recovery(search_cfg=cfg, include_attenuation=False, selected=selected)
    return name, cfg, out["summary"]


def _sensitivity_pass(baseline_summary: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Test detrending and aperture alternatives with the same injection grid."""
    selected = _pick_injection_sectors()
    if baseline_summary is None:
        baseline_summary = _injection_recovery(include_attenuation=False, selected=selected)["summary"]
    variants = _sensitivity_variants()
    tested: list[dict[str, Any]] = []
    error = None
    try:
        from concurrent.futures import ProcessPoolExecutor
        with ProcessPoolExecutor(max_workers=min(4, len(variants))) as pool:
            for name, cfg, summary in pool.map(
                _sensitivity_run_variant, [(n, c, selected) for n, c in variants]
            ):
                decision, reason = _sensitivity_decision(baseline_summary, summary)
                tested.append({"name": name, "config": cfg, "summary": summary,
                               "decision": decision, "reason": reason})
    except Exception as exc:  # pragma: no cover - depends on process pool availability
        error = f"Sensitivity run failed: {exc}"
    accepted = [t for t in tested if t["decision"] == "accepted"]
    selected_name = "baseline"
    selected_config = {"window_days": WINDOW_DAYS, "n_iter": WINDOW_N_ITER,
                       "aperture": dict(LOCAL_DEPTH_KW)}
    if accepted:
        def _gain(t: dict[str, Any]) -> int:
            return sum(int(r["n_recovered"]) for r in t["summary"]
                       if round(float(r["depth_ppm"])) in (300, 600, 1200))
        best = max(accepted, key=_gain)
        selected_name = best["name"]
        selected_config = best["config"]
    return {
        "method": (
            "Sensitivity pass on the 1.8-day masked detrending window and the local-depth "
            "aperture. Each variant runs the same 10 pinned cached sectors, the same 3 sampled-time "
            "positions, the same 0.96-12 h duration grid and the same 300, 600, 1200 and 2400 ppm "
            "depths (120 injections per depth) with the real background coincidence check. "
            "A variant is kept only if its background coincidence count and background_sites do "
            "not rise at any tested depth, its recovered count does not fall at 300, 600 or "
            "1200 ppm, and it raises recovery at one of those depths."
        ),
        "grid": {
            "n_sectors": len(selected),
            "sectors": [{"sector": s, "tic": tic} for s, tic, _ in selected],
            "positions_fraction": list(INJECTION_POSITIONS),
            "durations_hours": [d * 24.0 for d in INJECTION_DURATIONS],
            "depths_ppm": [d * 1e6 for d in INJECTION_DEPTHS],
        },
        "baseline": baseline_summary,
        "variants": tested,
        "selected": selected_name,
        "selected_config": selected_config,
        "error": error,
        "note": (
            "No variant replaced the baseline unless it passed the rule above. Keeping the "
            "baseline avoids trading a lower background count for a small recovery gain."
        ),
    }


def _expected_sectors(rec: dict[str, Any]) -> list[int]:
    """Sectors expected for a star: explicit list, or used sectors plus expected extras."""
    explicit = rec.get("sectors_expected")
    if explicit:
        return sorted({int(s) for s in explicit if s is not None})
    vals = {int(s) for s in rec.get("sectors_used") or [] if s is not None}
    ext = rec.get("extension") or {}
    vals.update(int(s) for s in ext.get("extra_sectors_expected") or [] if s is not None)
    return sorted(vals)


def _multi_sector_check_single(
    ev: dict[str, Any], star_events: list[dict[str, Any]], ranges: dict[int, tuple[float, float]],
    missing_sectors: list[int] | None = None,
) -> dict[str, Any]:
    """Combine one single-sector event with all other sectors searched for its star."""
    own = int(ev["sector"])
    others = sorted(s for s in ranges if s != own)
    missing = sorted({int(s) for s in (missing_sectors or []) if int(s) not in ranges})
    matches: list[dict[str, Any]] = []
    existing_matches: list[dict[str, Any]] = []
    rejected_matches: list[dict[str, Any]] = []
    # Event identity is sector plus mid-time: duplicate rows for one event must
    # never be counted twice, even if a duplicate row has a different duration.
    seen = {(own, round(float(ev["tc"]), 5))}
    for oe in star_events:
        key = (int(oe["sector"]), round(float(oe.get("tc") or 0.0), 5))
        if key in seen:
            continue
        seen.add(key)
        if int(oe["sector"]) == own or float(oe.get("snr") or 0.0) < DETECTION_SNR:
            continue
        if not _pair_duration_ok(ev, oe):
            continue
        known_ephemeris = bool(oe.get("ephemeris_match") is not None
                               or oe.get("classification") == "existing_signal")
        clean_match = bool(
            not known_ephemeris
            and oe.get("resid_ok", True)
            and not oe.get("common_mode")
            and not oe.get("centroid_hard")
        )
        if known_ephemeris:
            existing_matches.append(oe)
        elif clean_match:
            matches.append(oe)
        else:
            rejected_matches.append(oe)
    matching_sectors = sorted({int(oe["sector"]) for oe in matches})
    existing_sectors = sorted({int(oe["sector"]) for oe in existing_matches})
    rejected_sectors = sorted({int(oe["sector"]) for oe in rejected_matches})

    def _ms_record(oe: dict[str, Any]) -> dict[str, Any]:
        return {
            "sector": int(oe["sector"]), "tc_btjd": float(oe["tc"]),
            "depth_ppm": float(oe["depth"]) * 1e6, "duration_hours": float(oe["t14"]) * 24.0,
            "snr": float(oe["snr"]), "classification": oe.get("classification"),
            "flags": list(oe.get("flags") or []),
        }

    def _sorted_ms(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [_ms_record(oe) for oe in sorted(rows, key=lambda x: (int(x["sector"]), float(x["tc"])))]

    t14 = float(ev["t14"])
    tc = float(ev["tc"])
    same_time_covered = [
        s for s in others
        if ranges[s][0] - 0.5 * t14 <= tc <= ranges[s][1] + 0.5 * t14
    ]
    n_other = len(others)
    n_match = len(matching_sectors)
    rejected_text = (
        f" {len(rejected_matches)} similar dip(s) in Sector(s) "
        f"{', '.join(str(s) for s in rejected_sectors)} are flagged or trend-vetoed and are "
        "not independent support." if rejected_matches else ""
    )
    missing_text = (
        f" Sector(s) {', '.join(str(s) for s in missing)} are expected for this star but have "
        "no searched light curve; they are reported as missing and not counted as no support."
        if missing else ""
    )
    if n_match > 0:
        effect = (
            f"A clean matching dip appears in {n_match} other sector(s). If one sector can "
            f"produce a false alarm with probability p, requiring the same depth and "
            f"duration in {n_match + 1} independent sectors makes the chance roughly "
            f"p^{n_match + 1}, which is much lower. This assumes the sectors are independent."
            + rejected_text + missing_text
        )
    elif existing_sectors:
        effect = (
            f"No clean unmatched matching dip appears in {n_other} other sector(s); a similar "
            f"dip in Sector(s) {', '.join(str(s) for s in existing_sectors)} is already "
            "matched to an existing ephemeris and is not independent support."
            + (" No other sector covers this event time, so the false-alarm rate stays at the "
               "single-sector value." if not same_time_covered else
               " Where another sector covers this event time, a missing dip weakens a repeating "
               "explanation, but a one-off transit is not expected to repeat, so the false-alarm "
               "rate is not simply divided by the number of sectors.")
            + rejected_text + missing_text
        )
    elif n_other == 0:
        effect = (
            ("This star has only one searched sector, so combining cannot lower the "
             "single-sector false-alarm rate.") + missing_text if missing else
            "This star has only one searched sector, so combining cannot lower the "
            "single-sector false-alarm rate."
        )
    elif same_time_covered:
        effect = (
            f"No clean matching dip appears in {n_other} other sector(s), and "
            f"{len(same_time_covered)} covers this event time. Where the time is covered, "
            "a missing dip weakens a repeating explanation, but a one-off transit is not "
            "expected to repeat, so the false-alarm rate is not simply divided by the "
            "number of sectors." + rejected_text + missing_text
        )
    else:
        effect = (
            f"No clean matching dip appears in {n_other} other sector(s), but none covers this "
            "event time. Absence there does not lower the false-alarm rate for this "
            "one-off dip; the rate stays at the single-sector value." + rejected_text + missing_text
        )
    return {
        "sectors_searched": sorted(ranges),
        "missing_sectors": missing,
        "n_missing_sectors": len(missing),
        "n_sectors_searched": len(ranges),
        "n_other_sectors": n_other,
        "other_sector_matches": _sorted_ms(matches),
        "existing_signal_matches": _sorted_ms(existing_matches),
        "rejected_matches": _sorted_ms(rejected_matches),
        "n_existing_signal_matches": len(existing_matches),
        "n_existing_signal_sectors": len(existing_sectors),
        "existing_signal_sectors": existing_sectors,
        "n_rejected_matches": len(rejected_matches),
        "rejected_sectors": rejected_sectors,
        "n_matching_other_sectors": n_match,
        "matching_sectors": matching_sectors,
        "same_time_covered_sectors": same_time_covered,
        "multi_sector_support": ("supported" if n_match > 0 else
                                 "single_sector_missing_data" if missing else "single_sector"),
        "false_alarm_effect": effect,
    }


def _multi_sector_check_pair(
    cand: dict[str, Any], ranges: dict[int, tuple[float, float]],
    missing_sectors: list[int] | None = None,
) -> dict[str, Any]:
    """Summarise how many independent sectors support a long-period pair."""
    defining = sorted({int(e["sector"]) for e in cand.get("defining_events") or []})
    extra_detected = sorted({int(e["sector"]) for e in cand.get("extra_epochs") or []
                             if e.get("consistent")})
    consistent = sorted(set(defining) | set(extra_detected))
    n_consistent = len(consistent)
    if n_consistent >= 2:
        effect = (
            f"The pair is defined in {len(defining)} sector(s) and has consistent extra "
            f"detections in {len(set(extra_detected) - set(defining))} more, for "
            f"{n_consistent} consistent sector(s) in total. If one sector can produce a "
            f"matching dip with probability p, requiring agreement in {n_consistent} "
            f"independent sectors makes the chance roughly p^{n_consistent}."
        )
    else:
        effect = "Only one sector supports this pair, so combining does not lower the false-alarm rate."
    defining_events = cand.get("defining_events") or []
    extras = [e for e in (cand.get("extra_epochs") or []) if e.get("consistent")]
    mean_depth = (sum(float(e.get("depth_ppm") or 0.0) for e in defining_events) / len(defining_events)
                  if defining_events else 0.0)
    weak_extras = [e for e in extras
                   if float(e.get("snr") or 0.0) < 5.0
                   or (mean_depth > 0 and float(e.get("depth_ppm") or 0.0) < 0.5 * mean_depth)]
    if weak_extras:
        effect = effect.rstrip() + (
            " The extra epoch is weak ("
            + ", ".join(
                f"{float(e.get('depth_ppm') or 0.0):.0f} +/- {float(e.get('depth_err_ppm') or 0.0):.0f} ppm, "
                f"SNR {float(e.get('snr') or 0.0):.1f}" for e in weak_extras
            )
            + f" versus {mean_depth:.0f} ppm pair mean), so it gives only partial support and is "
            "not independent sector confirmation."
        )
    missing = sorted({int(s) for s in (missing_sectors or []) if int(s) not in ranges})
    if missing:
        effect = effect.rstrip() + (
            f" Sector(s) {', '.join(str(s) for s in missing)} are expected for this star but have "
            "no searched light curve; they are reported as missing and not counted as no support."
        )
    return {
        "sectors_searched": sorted(ranges),
        "n_sectors_searched": len(ranges),
        "missing_sectors": missing,
        "n_missing_sectors": len(missing),
        "defining_sectors": defining,
        "extra_detected_sectors": extra_detected,
        "consistent_sectors": consistent,
        "n_consistent_sectors": n_consistent,
        "n_covered_extra": int(cand.get("n_covered_extra") or 0),
        "n_detected_extra": int(cand.get("n_detected_extra") or 0),
        "n_missed_extra": int(cand.get("n_missed_extra") or 0),
        "false_alarm_effect": effect,
    }


SCORE_RANGE_NOTE = (
    "Score range uses plus or minus one sigma measurement uncertainty in local SNR and "
    "standard-residual SNR for single transits, and plus or minus one sigma depth and SNR "
    "uncertainty in extra epochs for pairs. Flags, centroid status, multi-sector counts and "
    "the candidate label stay fixed. The range is a ranking aid, not a probability."
)


_DERIVED_CANDIDATE_FIELDS = frozenset({
    "rank", "explain_away_score", "explain_away_score_low", "explain_away_score_high",
    "evidence_fingerprint", "survives_reason", "main_risk", "rank_factors",
})


def _evidence_fingerprint(kind: str, cand: dict[str, Any]) -> str:
    """Stable hash of every evidence field that must survive a payload write.

    Derived ranking fields are excluded; all other candidate fields are hashed
    so a new evidence field is covered automatically.
    """
    fields = {k: v for k, v in cand.items() if k not in _DERIVED_CANDIDATE_FIELDS}
    fields["_kind"] = kind
    blob = json.dumps(json_clean(fields), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]


def _payload_digest(value: Any) -> str:
    blob = json.dumps(json_clean(value), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def _payload_guard_snapshot(payload: dict[str, Any]) -> dict[str, Any]:
    """Snapshot of candidates, evidence, events, counts and ranking before a write."""
    candidates: dict[str, str] = {}
    for s in payload.get("single_transit_candidates") or []:
        key = f"single_transit:{s.get('id')}:{s.get('sector')}"
        candidates[key] = _evidence_fingerprint("single_transit", s)
    for c in payload.get("long_period_candidates") or []:
        key = f"long_period:{c.get('id')}"
        candidates[key] = _evidence_fingerprint("long_period", c)
    return {
        "candidates": candidates,
        "events_sha256": _payload_digest(payload.get("events")),
        "counts_sha256": _payload_digest(payload.get("counts")),
        "ranking_sha256": _payload_digest(payload.get("candidate_ranking")),
    }


def _rank_candidates(
    singles: list[dict[str, Any]], pairs: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Rank every surviving candidate by how hard it is to explain away."""
    entries: list[dict[str, Any]] = []
    for s in singles:
        flags = set(s.get("flags") or [])
        multi = s.get("multi_sector") or {}
        factors: list[str] = []
        snr = float(s.get("snr") or 0.0)
        factors.append(f"local SNR {snr:.1f}")
        has_resid = "resid_veto" not in flags and s.get("resid_snr") is not None
        resid_snr = float(s["resid_snr"]) if has_resid else 0.0
        if has_resid:
            factors.append(f"standard-residual SNR {resid_snr:.1f}")
        fixed = 0.0
        centroid = s.get("centroid")
        if centroid and float(centroid.get("significance") or 0.0) <= 3.0 and float(centroid.get("offset_px") or 1.0) <= 0.02:
            fixed += 15.0
            factors.append(f"centroid on target ({float(centroid['offset_px']):.3f} px, {float(centroid['significance']):.1f} sigma)")
        elif centroid and float(centroid.get("significance") or 0.0) <= 4.0:
            fixed += 8.0
            factors.append("centroid within warning limit")
        else:
            fixed += 5.0
            factors.append("centroid not decisive")
        if s.get("planet_like"):
            fixed += 10.0
            factors.append("planet-like radius and shape")
        if float(s.get("half_ratio") or 0.0) >= 0.6:
            fixed += 5.0
            factors.append("left/right halves agree")
        if float(s.get("coverage") or 0.0) >= 0.8:
            fixed += 5.0
            factors.append("good in-transit coverage")
        if "v_shaped_hard" in flags or "v_shaped_mild" in flags:
            factors.append("V-shaped flag")
        n_match = int(multi.get("n_matching_other_sectors") or 0)
        if n_match > 0:
            fixed += min(n_match * 10.0, 20.0)
            factors.append(f"matching dip in {n_match} other sector(s)")

        def _single_score(snr_v: float, resid_v: float) -> float:
            total = fixed + min(max((snr_v - DETECTION_SNR) / 10.0, 0.0), 1.0) * 25.0
            if has_resid:
                total += min(max(resid_v / 10.0, 0.0), 1.0) * 15.0
            return round(max(0.0, min(100.0, total)), 1)

        score = _single_score(snr, resid_snr)
        score_low = _single_score(max(0.0, snr - 1.0),
                                  max(0.0, resid_snr - 1.0) if has_resid else 0.0)
        score_high = _single_score(snr + 1.0, resid_snr + 1.0 if has_resid else 0.0)
        survives = (
            f"Unmatched dip at SNR {snr:.1f} ({float(s['depth_ppm']):.0f} +/- {float(s['depth_err_ppm']):.0f} ppm, "
            f"{float(s['duration_hours']):.2f} h) passes the standard 0.75-day residual check"
            + (f" (SNR {float(s['resid_snr']):.1f})" if s.get("resid_snr") is not None else "")
            + ", has no common-mode or ephemeris match, and"
            + (" stays on target in the light-curve centroid." if centroid and not ("centroid_off_target" in flags) else " has no centroid veto.")
        )
        if n_match > 0:
            survives += f" A matching dip also appears in {n_match} other sector(s)."
        risks: list[str] = []
        if "v_shaped_hard" in flags or "v_shaped_mild" in flags:
            risks.append(
                f"The dip is {'deeply ' if 'v_shaped_hard' in flags else ''}V-shaped (ingress fraction "
                f"{float(s.get('ingress_frac') or 0.0):.2f}); a grazing eclipse, blend or noise bump can make that shape."
            )
        if snr < DETECTION_SNR + 1.5:
            risks.append(f"Local SNR {snr:.1f} is close to the {DETECTION_SNR:.1f} threshold, so noise alone can still produce it.")
        if n_match == 0:
            if multi.get("same_time_covered_sectors"):
                risks.append("No matching dip appears in the other sectors, and at least one other sector covers this epoch.")
            elif multi.get("n_other_sectors", 0):
                risks.append(
                    f"It is a single-sector dip: the {multi.get('n_other_sectors')} other sector(s) searched do "
                    "not cover this event time, so they cannot confirm or reject it."
                )
            else:
                risks.append("It is a single-sector dip with no other searched sector of this star to check it.")
        if "resid_veto" in flags:
            risks.append("The standard 0.75-day flattened residual does not confirm the dip.")
        if not risks:
            risks.append("No single dominant weakness is flagged, but this remains a candidate, not a confirmed planet.")
        main_risk = risks[0]
        if len(risks) > 1:
            main_risk += " " + risks[1]
        fp = _evidence_fingerprint("single_transit", s)
        s["explain_away_score"] = score
        s["explain_away_score_low"] = score_low
        s["explain_away_score_high"] = score_high
        s["evidence_fingerprint"] = fp
        s["survives_reason"] = survives
        s["main_risk"] = main_risk
        s["rank_factors"] = factors
        entries.append({"kind": "single_transit", "id": s.get("id"), "sector": s.get("sector"),
                        "period_days": None, "dt_days": None, "classification": s.get("classification"),
                        "planet_like": bool(s.get("planet_like")), "score": score,
                        "score_low": score_low, "score_high": score_high,
                        "evidence_fingerprint": fp,
                        "survives_reason": survives, "main_risk": main_risk,
                        "rank_factors": factors, "candidate": s})
    for c in pairs:
        flags = set(c.get("flags") or [])
        status = str(c.get("status") or "")
        n_extra = int(c.get("n_detected_extra") or 0)
        n_missed = int(c.get("n_missed_extra") or 0)
        events = c.get("defining_events") or []
        extras = [e for e in (c.get("extra_epochs") or []) if e.get("consistent")]
        mean_depth = (sum(float(e.get("depth_ppm") or 0.0) for e in events) / len(events)
                      if events else 0.0)
        weak_extras = [e for e in extras
                       if float(e.get("snr") or 0.0) < 5.0
                       or (mean_depth > 0 and float(e.get("depth_ppm") or 0.0) < 0.5 * mean_depth)]
        extra_pts = 0.0
        extra_pts_low = 0.0
        extra_pts_high = 0.0

        def _is_strong_extra(depth_v: float, snr_v: float) -> bool:
            return bool(snr_v >= 5.0 and mean_depth > 0 and depth_v >= 0.5 * mean_depth)

        for e in extras:
            depth_v = float(e.get("depth_ppm") or 0.0)
            err_v = float(e.get("depth_err_ppm") or 0.0)
            snr_v = float(e.get("snr") or 0.0)
            strong_extra = _is_strong_extra(depth_v, snr_v)
            extra_pts += 10.0 if strong_extra else 3.0
            if err_v > 0:
                lo_strong = _is_strong_extra(max(0.0, depth_v - err_v), max(0.0, snr_v - 1.0))
                hi_strong = _is_strong_extra(depth_v + err_v, snr_v + 1.0)
            else:
                lo_strong = hi_strong = strong_extra
            extra_pts_low += 10.0 if lo_strong else 3.0
            extra_pts_high += 10.0 if (hi_strong or strong_extra) else 3.0
        if not extras:
            extra_pts = extra_pts_low = extra_pts_high = min(n_extra, 3) * 10.0
        # Score uses only measured evidence (status, extra epochs, misses, shape).
        # The candidate label is never an input.
        base_score = 10.0 + (25.0 if status == "supported" else 5.0 if status == "pair_only" else 0.0)
        if n_missed == 0:
            base_score += 10.0
        if c.get("planet_like"):
            base_score += 10.0

        def _pair_score(pts: float) -> float:
            return round(max(0.0, min(100.0, base_score + min(pts, 30.0))), 1)

        score = _pair_score(extra_pts)
        score_low = _pair_score(extra_pts_low)
        score_high = _pair_score(extra_pts_high)
        ev_text = ", ".join(
            f"{float(e['depth_ppm']):.0f} ppm / {float(e['duration_hours']):.1f} h" for e in events
        )
        survives = (
            f"Two clean unmatched dips {float(c.get('dt_days') or 0.0):.2f} d apart agree in depth and "
            f"duration ({ev_text})."
        )
        if n_extra > 0:
            extra_detail = ""
            if extras:
                extra_detail = " (" + ", ".join(
                    f"{float(e.get('depth_ppm') or 0.0):.0f} +/- {float(e.get('depth_err_ppm') or 0.0):.0f} ppm, "
                    f"SNR {float(e.get('snr') or 0.0):.1f}" for e in extras
                ) + ")"
            survives += (
                f" {n_extra} predicted extra epoch(s) are covered and detected{extra_detail}, "
                f"with {n_missed} missed."
            )
        elif status == "pair_only":
            survives += " No extra predicted epoch is covered, so the period rests on the pair alone."
        risks: list[str] = []
        if c.get("classification") == "known_star_long_period_pair" or "known_star" in flags:
            risks.append("The star is labelled known_object, so a known or unknown astrophysical source can still explain the pair.")
        if weak_extras:
            weak_text = " and ".join(
                f"{float(e.get('depth_ppm') or 0.0):.0f} +/- {float(e.get('depth_err_ppm') or 0.0):.0f} ppm "
                f"(SNR {float(e.get('snr') or 0.0):.1f})" for e in weak_extras
            )
            risks.append(
                f"The extra epoch is weak: {weak_text} versus {mean_depth:.0f} ppm mean for the defining "
                "dips; it gives only partial support and is not independent confirmation."
            )
        if status == "pair_only":
            risks.append("No extra predicted epoch is covered, so the period is supported only by the two dips (pair-only).")
        if n_missed > 0:
            risks.append(f"{n_missed} predicted extra epoch(s) are covered but do not show the dip.")
        aliases = int(c.get("alias_n") or 1)
        if aliases > 1:
            risks.append(f"{aliases} alias periods (dt/n) fit the same two epochs; the period is not unique.")
        if not risks:
            risks.append("The pair is not confirmed and needs multi-sector or radial-velocity follow-up.")
        main_risk = risks[0]
        if len(risks) > 1:
            main_risk += " " + risks[1]
        fp = _evidence_fingerprint("long_period", c)
        c["explain_away_score"] = score
        c["explain_away_score_low"] = score_low
        c["explain_away_score_high"] = score_high
        c["evidence_fingerprint"] = fp
        c["survives_reason"] = survives
        c["main_risk"] = main_risk
        c["rank_factors"] = [
            f"status {status}",
            f"extra epochs detected {n_extra} ({extra_pts:.0f} pts; range {extra_pts_low:.0f}-{extra_pts_high:.0f})",
            f"{n_missed} extra epoch(s) missed",
            "planet-like shape" if c.get("planet_like") else "shape not scored",
        ]
        entries.append({"kind": "long_period", "id": c.get("id"), "sector": None,
                        "period_days": float(c.get("period_days") or 0.0),
                        "dt_days": float(c.get("dt_days") or 0.0),
                        "classification": c.get("classification"),
                        "planet_like": bool(c.get("planet_like")), "score": score,
                        "score_low": score_low, "score_high": score_high,
                        "evidence_fingerprint": fp,
                        "survives_reason": survives, "main_risk": main_risk,
                        "rank_factors": c["rank_factors"], "candidate": c})
    entries.sort(key=lambda e: (-float(e["score"]), 0 if e["kind"] == "single_transit" else 1,
                                 str(e["id"]), float(e["period_days"] or 0.0)))
    ranked: list[dict[str, Any]] = []
    for i, e in enumerate(entries, start=1):
        e["rank"] = i
        e["candidate"]["rank"] = i
        e["candidate"]["explain_away_score"] = e["score"]
        e["candidate"]["explain_away_score_low"] = e["score_low"]
        e["candidate"]["explain_away_score_high"] = e["score_high"]
        e["candidate"]["evidence_fingerprint"] = e["evidence_fingerprint"]
        ranked.append({k: v for k, v in e.items() if k != "candidate"})
    return ranked


# ---------------------------------------------------------------------------
# Public payload, batch runner and export
# ---------------------------------------------------------------------------

def _public_event(ev: dict[str, Any]) -> dict[str, Any]:
    cent = ev.get("centroid")
    cent_pub = None
    if cent is not None:
        cent_pub = {
            "dx": cent["dx"], "dx_err": cent["dx_err"], "dy": cent["dy"], "dy_err": cent["dy_err"],
            "significance": cent["significance"], "offset_px": cent["offset_px"],
            "offset_arcsec": cent["offset_arcsec"],
        }
    return {
        "id": ev["id"], "tic": ev["tic"], "star_label": ev["star_label"],
        "sector": ev["sector"], "tc_btjd": ev["tc"], "t14_days": ev["t14"],
        "duration_hours": ev["t14"] * 24.0,
        "depth_ppm": ev["depth"] * 1e6, "depth_err_ppm": ev["depth_err"] * 1e6,
        "snr": ev["snr"], "snr_mf": ev.get("snr_mf"),
        "resid_depth_ppm": ev["resid_depth"] * 1e6 if ev.get("resid_depth") is not None else None,
        "resid_depth_err_ppm": ev["resid_depth_err"] * 1e6 if ev.get("resid_depth_err") is not None else None,
        "resid_snr": ev.get("resid_snr"), "resid_ratio": ev.get("resid_ratio"),
        "implied_radius_rjup": ev.get("implied_radius_rjup"),
        "implied_radius_rearth": ev.get("implied_radius_rearth"),
        "coverage": ev["coverage"], "n_in": ev["n_in"], "n_out": ev["n_out"],
        "flat_frac": ev["flat_frac"], "ingress_frac": ev["ingress_frac"], "rchi2": ev["rchi2"],
        "half_ratio": ev["half_ratio"], "n_coincident": int(ev.get("n_coincident") or 0),
        "centroid": cent_pub, "ephemeris_match": ev.get("ephemeris_match"),
        "flags": list(ev.get("flags") or []), "classification": ev["classification"],
        "planet_like": bool(ev.get("planet_like")),
        "multi_sector": ev.get("multi_sector"),
    }


def _pair_star_events(
    records: dict[str, dict[str, Any]], events_by_id: dict[str, list[dict[str, Any]]],
    search_config: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Run the long-period pairing for every star with at least two clean events."""
    cfg = _normalise_search_config(search_config)
    out: list[dict[str, Any]] = []
    for oid in sorted(events_by_id):
        events = events_by_id[oid]
        clean = _clean_unmatched_events(
            events, str(records[oid].get("label") or ""), detection_snr=float(cfg["detection_snr"])
        )
        if len(clean) < 2:
            continue
        segments = _load_star_segments(int(records[oid]["tic"]), search_config=cfg)
        if not segments:
            continue
        cands = _search_long_periods(records[oid], events, segments, search_config=cfg)
        for cand in cands:
            out.append(cand)
    out.sort(key=lambda c: (
        0 if c["classification"] == "long_period_candidate" else 1,
        0 if c["status"] == "supported" else 1,
        -float(c["depth_ppm"]),
    ))
    return out


def _verify_payload_integrity(
    payload: dict[str, Any], expected: dict[str, Any] | None = None
) -> None:
    """Refuse a write if any candidate is dropped or its evidence, events or counts change."""
    if "candidate_ranking" not in payload:
        return
    singles = payload.get("single_transit_candidates") or []
    pairs = payload.get("long_period_candidates") or []
    ranking = payload.get("candidate_ranking") or []
    if len(ranking) != len(singles) + len(pairs):
        raise ValueError(
            f"Payload ranking has {len(ranking)} rows for {len(singles) + len(pairs)} candidates; "
            "a candidate was dropped or duplicated."
        )
    expected_keys: Counter[tuple[str, Any, Any]] = Counter(
        ("single_transit", s.get("id"), s.get("sector")) for s in singles
    )
    expected_keys.update(("long_period", c.get("id"), None) for c in pairs)
    actual = Counter((r.get("kind"), r.get("id"), r.get("sector")) for r in ranking)
    if actual != expected_keys:
        raise ValueError("Payload ranking does not cover every candidate exactly once.")
    singles_copy = copy.deepcopy(singles)
    pairs_copy = copy.deepcopy(pairs)
    fresh_rank = _rank_candidates(singles_copy, pairs_copy)
    if json.dumps(json_clean(fresh_rank), sort_keys=True) != json.dumps(json_clean(ranking), sort_keys=True):
        raise ValueError("Stored ranking does not match a fresh recompute; refusing to write.")
    candidate_keys = (
        "rank", "explain_away_score", "explain_away_score_low", "explain_away_score_high",
        "evidence_fingerprint", "survives_reason", "main_risk", "rank_factors",
    )
    for orig, fresh in list(zip(singles, singles_copy)) + list(zip(pairs, pairs_copy)):
        for key in candidate_keys:
            if orig.get(key) != fresh.get(key):
                raise ValueError(
                    f"Candidate {orig.get('id')} field {key} does not match a fresh recompute; refusing to write."
                )
        kind = "single_transit" if "sector" in orig else "long_period"
        if orig.get("evidence_fingerprint") != _evidence_fingerprint(kind, orig):
            raise ValueError(f"Candidate {orig.get('id')} evidence fingerprint does not match; refusing to write.")
    counts = payload.get("counts")
    events = payload.get("events")
    if isinstance(counts, dict):
        for key, n in (("n_ranked_candidates", len(ranking)),
                       ("n_single_transit_candidates", len(singles)),
                       ("n_long_period_candidates", len(pairs))):
            if key in counts and counts[key] != n:
                raise ValueError(f"Payload counts.{key}={counts[key]} does not match {n}; refusing to write.")
        if events is not None and "n_events_snr_ge_7" in counts and counts["n_events_snr_ge_7"] != len(events):
            raise ValueError("Payload events count does not match events list; refusing to write.")
        if events is not None and "events_by_classification" in counts:
            actual_cls = dict(sorted(Counter(str(e.get("classification")) for e in events).items()))
            if counts["events_by_classification"] != actual_cls:
                raise ValueError("Payload events_by_classification does not match events; refusing to write.")
    if expected is not None:
        current = _payload_guard_snapshot(payload)
        if current.get("candidates") != expected.get("candidates"):
            raise ValueError("Payload candidate set or evidence changed since the search snapshot; refusing to write.")
        for key, label in (("events_sha256", "events"), ("counts_sha256", "counts"),
                           ("ranking_sha256", "ranking")):
            if current.get(key) != expected.get(key):
                raise ValueError(f"Payload {label} changed since the search snapshot; refusing to write.")


def _write_payload(
    payload: dict[str, Any], limit: int | None = None,
    expected: dict[str, Any] | None = None,
) -> None:
    """Verify and write the payload; limited debugging runs never overwrite canonical files."""
    _verify_payload_integrity(payload, expected=expected)
    text = json.dumps(json_clean(payload), indent=1)
    if limit is not None:
        dest = config.RESULTS_DIR / f"longsearch.limit{int(limit)}.json"
        payloads.write_text_atomic(dest, text)
        return
    payloads.write_pair_atomic(_results_path(), _web_path(), text)


def run_longsearch(
    limit: int | None = None,
    force: bool = False,
    validate: bool = True,
    search_config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Run the full single-transit and long-period search and export the JSON payload.

    With validation enabled, the sensitivity pass runs before the star scan and
    its selected config (baseline unless a variant passes) drives detrending,
    matched-filter threshold, local-depth aperture and pairing measurements.
    """
    t_start = time.time()
    vetted_path = _vetted_path()
    if not vetted_path.exists():
        raise FileNotFoundError(f"No vetted results found at {vetted_path}; run `python -m oso vet` first.")
    records_all = _load_longsearch_records(vetted_path)
    if limit:
        records_all = records_all[: int(limit)]
    out_path = _results_path()
    requested_config = _normalise_search_config(search_config) if search_config is not None else None

    if out_path.exists() and not force and limit is None:
        try:
            cached = json.loads(out_path.read_text())
            has_validation = cached.get("validation") is not None
            current_scope = cached.get("scope", {}).get("n_stars") == len(records_all)
            current_range = cached.get("score_uncertainty_method") == SCORE_RANGE_NOTE
            cached_config = (cached.get("settings") or {}).get("search_config")
            config_ok = requested_config is None or cached_config == requested_config
            if (cached.get("method") and cached.get("events") is not None
                    and current_scope and current_range and config_ok
                    and (not validate or has_validation)):
                if payloads.sync_pair(out_path, _web_path()):
                    log.info("Synced dashboard copy of %s from canonical results", out_path)
                log.info("Using existing %s; pass --force to rerun", out_path)
                return cached
        except Exception:
            pass

    pre_sensitivity: dict[str, Any] | None = None
    if requested_config is not None:
        active_config = requested_config
    elif validate:
        log.info("  running pre-search sensitivity pass to choose the search config")
        pre_sensitivity = _sensitivity_pass()
        active_config = _normalise_search_config(pre_sensitivity.get("selected_config"))
    else:
        active_config = _default_search_config()
    log.info("  longsearch active config: window %.2f d, n_iter %d, aperture %s, pool SNR %.2f, detection SNR %.2f",
             active_config["window_days"], active_config["n_iter"], active_config["aperture"],
             active_config["pool_snr"], active_config["detection_snr"])

    records = {str(r["id"]): r for r in records_all}
    events_by_id: dict[str, list[dict[str, Any]]] = {}
    n_raw = n_kept = n_sectors = n_cadences = 0
    sectors_seen: set[int] = set()
    stars_with_sectors = 0
    for i, rec in enumerate(records_all):
        oid = str(rec["id"])
        evs, n_sec, raw, kept, cad = _search_star(rec, search_config=active_config)
        events_by_id[oid] = evs
        n_raw += raw
        n_kept += kept
        n_sectors += n_sec
        n_cadences += cad
        stars_with_sectors += 1 if n_sec else 0
        sectors_seen.update(s for s, _ in _star_sector_files(int(rec["tic"])))
        if (i + 1) % 20 == 0 or (i + 1) == len(records_all):
            log.info("  longsearch %d/%d stars in %.0f s", i + 1, len(records_all), time.time() - t_start)

    _flag_common_mode(events_by_id, records)

    reported: list[dict[str, Any]] = []
    for rec in records_all:
        oid = str(rec["id"])
        for ev in events_by_id.get(oid, []):
            if ev["snr"] < float(active_config["detection_snr"]):
                continue
            ev["ephemeris_match"] = _match_ephemeris(rec, ev["tc"], ev["t14"])
            _classify_event(rec, ev)
            reported.append(ev)
    reported.sort(key=lambda e: -e["snr"])

    long_period_pairs = _pair_star_events(records, events_by_id, search_config=active_config)
    t_search_end = time.time()
    new_long = [c for c in long_period_pairs if c["classification"] == "long_period_candidate"]
    new_single = [e for e in reported if e["classification"] == "single_transit_candidate"]
    planet_like = [e for e in new_single if e.get("planet_like")]

    # Combine each candidate with the other sectors searched for the same star.
    range_cache: dict[int, dict[int, tuple[float, float]]] = {}
    expected_cache: dict[int, list[int]] = {}
    for rec in records_all:
        tic = int(rec["tic"])
        expected_cache[tic] = _expected_sectors(rec)
    for ev in new_single:
        tic = int(ev["tic"])
        if tic not in range_cache:
            range_cache[tic] = _star_sector_ranges(tic)
        missing = [s for s in expected_cache.get(tic, []) if s not in range_cache[tic]]
        ev["multi_sector"] = _multi_sector_check_single(
            ev, events_by_id.get(str(ev["id"]), []), range_cache[tic], missing_sectors=missing
        )
        _add_coverage_to_multi(ev["multi_sector"], tic, expected_cache.get(tic, []))
    for cand in long_period_pairs:
        tic = int(cand["tic"])
        if tic not in range_cache:
            range_cache[tic] = _star_sector_ranges(tic)
        missing = [s for s in expected_cache.get(tic, []) if s not in range_cache[tic]]
        cand["multi_sector"] = _multi_sector_check_pair(
            cand, range_cache[tic], missing_sectors=missing
        )
        _add_coverage_to_multi(cand["multi_sector"], tic, expected_cache.get(tic, []))

    class_counts = Counter(e["classification"] for e in reported)
    pair_class_counts = Counter(c["classification"] for c in long_period_pairs)
    matched_by_source: Counter[str] = Counter()
    matched_events = 0
    for e in reported:
        eph = e.get("ephemeris_match")
        if eph is not None:
            matched_events += 1
            matched_by_source[str(eph.get("source"))] += 1

    validation: dict[str, Any] | None = None
    if validate:
        log.info("  running injection-recovery validation on real sectors")
        inj = _injection_recovery(search_cfg=active_config)
        sens = pre_sensitivity if pre_sensitivity is not None else _sensitivity_pass(inj["summary"])
        validation = {
            "injection_recovery": inj,
            "existing_ephemeris": {
                "n_events_snr_ge_7": len(reported),
                "n_events_matched": int(matched_events),
                "n_stars_matched": int(len({e["id"] for e in reported if e.get("ephemeris_match")})),
                "by_source": dict(sorted(matched_by_source.items())),
                "note": (
                    "Events are compared with the main signal, the refined extension ephemeris, "
                    "every extension candidate and every BLS peak evaluated by the periodic "
                    "pipeline, at both primary and secondary phase. A match means the dip is "
                    "already predicted by an existing ephemeris, not a new event."
                ),
            },
            "systematics_control": {
                "n_refined_events": int(sum(len(v) for v in events_by_id.values())),
                "n_pool_events_snr_ge_5": int(sum(1 for evs in events_by_id.values() for e in evs if e["snr"] >= 5.0)),
                "n_common_mode_flagged_snr_ge_7": int(class_counts.get("common_mode_suspect", 0)),
                "n_trend_vetoed_snr_ge_7": int(class_counts.get("trend_suspect", 0)),
                "n_off_target_blends_snr_ge_7": int(class_counts.get("blend_or_off_target", 0)),
                "note": (
                    "The common-mode flag needs shallow events (depth < 2%) in at least three "
                    "distinct non-known stars of the same sector within +/-0.5 days. The trend "
                    "veto requires a positive dip of matching duration in the standard "
                    "0.75-day flattened residual. Long-period pairing uses only clean events "
                    "not predicted by an existing ephemeris."
                ),
            },
            "sensitivity_pass": sens,
            "search_config_used": active_config,
            "data_integrity": _data_integrity_checks(),
        }

    public_events = [_public_event(e) for e in reported]
    public_single = [_public_event(e) for e in new_single]
    candidate_ranking = _rank_candidates(public_single, long_period_pairs)
    n_unflagged = int(sum(1 for r in records_all if r.get("unflagged_survey")))
    counts_payload = {
        "n_stars": len(records_all),
        "n_flagged_stars": len(records_all) - n_unflagged,
        "n_unflagged_stars": n_unflagged,
        "n_sectors_searched": int(n_sectors),
        "n_raw_peaks": int(n_raw), "n_kept_peaks": int(n_kept),
        "n_refined_events": int(sum(len(v) for v in events_by_id.values())),
        "n_pool_events_snr_ge_5": int(sum(1 for evs in events_by_id.values() for e in evs if e["snr"] >= 5.0)),
        "n_events_snr_ge_7": len(public_events),
        "n_stars_with_events": int(len({e["id"] for e in reported})),
        "n_events_matched_existing_ephemeris": int(matched_events),
        "n_events_common_mode": int(class_counts.get("common_mode_suspect", 0)),
        "n_events_trend_suspect": int(class_counts.get("trend_suspect", 0)),
        "n_events_blend_or_off_target": int(class_counts.get("blend_or_off_target", 0)),
        "n_events_known_star_dip": int(class_counts.get("known_star_dip", 0)),
        "n_events_eclipsing_or_variable_dip": int(class_counts.get("eclipsing_or_variable_dip", 0)),
        "n_single_transit_candidates": len(public_single),
        "n_planet_like_candidates": len(planet_like),
        "n_long_period_candidates": len(long_period_pairs),
        "n_new_long_period_candidates": len(new_long),
        "n_supported_long_period_candidates": int(sum(1 for c in long_period_pairs if c["status"] == "supported")),
        "n_pair_only_long_period_candidates": int(sum(1 for c in long_period_pairs if c["status"] == "pair_only")),
        "n_ranked_candidates": len(candidate_ranking),
        "events_by_classification": dict(sorted(class_counts.items())),
        "long_period_by_classification": dict(sorted(pair_class_counts.items())),
    }
    guard_source = json_clean({
        "single_transit_candidates": public_single,
        "long_period_candidates": long_period_pairs,
        "candidate_ranking": candidate_ranking,
        "events": public_events,
        "counts": counts_payload,
    })
    expected_snapshot = _payload_guard_snapshot(guard_source)
    payload = {
        "generated_at": utc_now_iso(),
        "survey_name": config.DEFAULT_CONFIG.name,
        "method": METHOD,
        "score_uncertainty_method": SCORE_RANGE_NOTE,
        "settings": {
            "search_config": active_config,
            "window_days": float(active_config["window_days"]),
            "durations_hours": [d * 24.0 for d in DURATIONS],
            "pool_snr": float(active_config["pool_snr"]),
            "detection_snr": float(active_config["detection_snr"]),
            "max_t14_hours": MAX_T14_DAYS * 24.0, "min_coverage": MIN_COVERAGE,
            "max_kept_peaks_per_star": MAX_KEEP_TOTAL,
            "coincidence_window_days": COINCIDENCE_WINDOW_DAYS,
            "coincidence_min_stars": COINCIDENCE_MIN_STARS,
            "coincidence_max_depth": COINCIDENCE_MAX_DEPTH,
            "long_period_min_days": LONG_PERIOD_MIN_DAYS,
            "duration_ratio_for_pair": MIN_DURATION_RATIO_FOR_PAIR,
            "tess_pixel_arcsec": TESS_PIXEL_ARCSEC,
        },
        "scope": {
            "n_stars": len(records_all), "n_stars_with_sectors": int(stars_with_sectors),
            "n_flagged_stars": len(records_all) - n_unflagged,
            "n_unflagged_stars": n_unflagged,
            "n_sectors_searched": int(n_sectors),
            "sectors": sorted(int(s) for s in sectors_seen),
            "n_cadences": int(n_cadences),
            "search_runtime_s": float(t_search_end - t_start),
        },
        "counts": counts_payload,
        "candidate_ranking": candidate_ranking,
        "single_transit_candidates": public_single,
        "long_period_candidates": long_period_pairs,
        "new_long_period_candidates": new_long,
        "events": public_events,
        "validation": validation,
    }
    payload = json_clean(payload)
    _write_payload(payload, limit=limit, expected=expected_snapshot)
    if limit is not None:
        log.info("Limited run written to %s (canonical results untouched)",
                 config.RESULTS_DIR / f"longsearch.limit{int(limit)}.json")
    log.info(
        "Longsearch finished in %.0f s: %d events SNR>=7 (%d matched existing), %d single-transit candidates, "
        "%d long-period pairs (%d new)",
        time.time() - t_start, len(public_events), matched_events, len(public_single),
        len(long_period_pairs), len(new_long),
    )
    return payload
