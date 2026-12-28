"""Transit search and signal-vetting measurements.

All functions operate on normalized, flattened light curves (flux ~ 1) with
times in days (BTJD). The design follows common TESS vetting practice:
BLS detection, per-transit local depth measurements, odd/even comparison,
secondary-eclipse search, trapezoid shape fit, centroid-shift test, and
Keplerian duration consistency.
"""

from __future__ import annotations

import math
import time as _time
from dataclasses import asdict, dataclass
from typing import Any

import numpy as np
from astropy.timeseries import BoxLeastSquares
from scipy.optimize import least_squares

from .utils import robust_sigma, weighted_mean

LOGG_SUN = 4.438


@dataclass
class BlsPeak:
    period: float
    t0: float
    duration: float
    depth: float
    depth_snr: float
    power: float

    def as_dict(self) -> dict[str, float]:
        return asdict(self)


def find_bls_peaks(
    time: np.ndarray,
    flux: np.ndarray,
    pmin: float,
    pmax: float,
    durations: tuple[float, ...] | list[float],
    frequency_factor: float = 2.0,
    oversample: int = 5,
    min_power: float = 6.5,
    max_peaks: int = 5,
    separation_fraction: float = 0.01,
    refine_top: int = 1,
) -> dict[str, Any]:
    """Run Box Least Squares and return the strongest distinct periodic peaks."""
    t = np.asarray(time, dtype=float)
    y = np.asarray(flux, dtype=float)
    good = np.isfinite(t) & np.isfinite(y)
    t, y = t[good], y[good]
    out: dict[str, Any] = {"peaks": [], "sigma": None, "baseline_days": 0.0, "n_periods": 0, "runtime_s": 0.0}
    if len(t) < 200:
        return out
    baseline = float(t[-1] - t[0])
    out["baseline_days"] = baseline
    sigma = robust_sigma(y - np.median(y))
    out["sigma"] = sigma
    if not np.isfinite(sigma) or sigma <= 0:
        return out
    effective_pmax = min(float(pmax), baseline / 2.05)
    if effective_pmax <= pmin * 1.05:
        return out
    bls = BoxLeastSquares(t, y, np.full_like(y, sigma))
    periods = bls.autoperiod(
        duration=np.asarray(durations, dtype=float),
        minimum_period=float(pmin),
        maximum_period=effective_pmax,
        minimum_n_transit=2,
        frequency_factor=frequency_factor,
    )
    if len(periods) == 0:
        return out
    out["n_periods"] = int(len(periods))
    t_start = _time.time()
    result = bls.power(periods, np.asarray(durations, dtype=float), objective="snr", oversample=oversample)
    out["runtime_s"] = float(_time.time() - t_start)
    power = np.nan_to_num(np.asarray(result.power, dtype=float), nan=-1.0, posinf=-1.0, neginf=-1.0)
    order = np.argsort(power)[::-1]

    peaks: list[BlsPeak] = []
    for idx in order:
        if power[idx] < min_power or len(peaks) >= max_peaks:
            break
        period = float(result.period[idx])
        t0 = float(result.transit_time[idx])
        duration = float(result.duration[idx])
        depth = float(result.depth[idx])
        snr = float(result.depth_snr[idx])
        if not all(np.isfinite([period, t0, duration, depth, snr])):
            continue
        if any(abs(period - p.period) / p.period < separation_fraction for p in peaks):
            continue
        peaks.append(BlsPeak(period, t0, duration, depth, snr, float(power[idx])))

    for i in range(min(refine_top, len(peaks))):
        peaks[i] = refine_peak(bls, peaks[i], effective_pmax)

    out["peaks"] = peaks
    return out


def refine_peak(
    bls: BoxLeastSquares,
    peak: BlsPeak,
    pmax: float,
    span_fraction: float = 0.004,
    n_grid: int = 121,
) -> BlsPeak:
    """Refine a BLS peak on a fine period grid at fixed duration."""
    p_lo = max(peak.period * (1.0 - span_fraction), 0.02)
    p_hi = min(peak.period * (1.0 + span_fraction), pmax)
    if p_hi <= p_lo:
        return peak
    grid = np.linspace(p_lo, p_hi, n_grid)
    try:
        res = bls.power(grid, np.array([peak.duration]), objective="snr", oversample=10)
    except Exception:
        return peak
    power = np.nan_to_num(np.asarray(res.power, dtype=float), nan=-1.0, posinf=-1.0, neginf=-1.0)
    i = int(np.argmax(power))
    if power[i] <= peak.power:
        return peak
    return BlsPeak(
        period=float(res.period[i]),
        t0=float(res.transit_time[i]),
        duration=float(res.duration[i]),
        depth=float(res.depth[i]),
        depth_snr=float(res.depth_snr[i]),
        power=float(res.power[i]),
    )


# ---------------------------------------------------------------------------
# Per-transit local measurements
# ---------------------------------------------------------------------------

def _linear_baseline(x_out: np.ndarray, y_out: np.ndarray, x_in: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Robust linear fit to out-of-transit points, evaluated at in-transit times."""
    if len(x_out) < 4:
        model = np.full(len(x_in), float(np.median(y_out)))
        return model, y_out - float(np.median(y_out))
    coef = np.polyfit(x_out, y_out, 1)
    resid = y_out - np.polyval(coef, x_out)
    sigma = robust_sigma(resid)
    if np.isfinite(sigma) and sigma > 0:
        keep = np.abs(resid) < 3.5 * sigma
        if keep.sum() >= 4:
            coef = np.polyfit(x_out[keep], y_out[keep], 1)
            resid = y_out[keep] - np.polyval(coef, x_out[keep])
    model = np.polyval(coef, x_in)
    return model, resid


def local_depth(
    time: np.ndarray,
    flux: np.ndarray,
    tc: float,
    duration: float,
    in_frac: float = 0.45,
    out_in: float = 0.65,
    out_out: float = 2.0,
    min_in: int = 3,
    min_out: int = 12,
) -> dict[str, Any] | None:
    """Measure the flux dip at one transit epoch using a local linear baseline."""
    dt = time - tc
    adt = np.abs(dt)
    in_mask = adt <= in_frac * duration
    out_mask = (adt >= out_in * duration) & (adt <= out_out * duration)
    n_in = int(in_mask.sum())
    n_out = int(out_mask.sum())
    if n_in < min_in or n_out < min_out:
        return None
    x_in, y_in = dt[in_mask], flux[in_mask]
    x_out, y_out = dt[out_mask], flux[out_mask]
    good_in = np.isfinite(y_in)
    good_out = np.isfinite(y_out)
    if good_in.sum() < min_in or good_out.sum() < min_out:
        return None
    x_in, y_in = x_in[good_in], y_in[good_in]
    x_out, y_out = x_out[good_out], y_out[good_out]
    model, resid = _linear_baseline(x_out, y_out, x_in)
    sigma = robust_sigma(resid)
    if not np.isfinite(sigma) or sigma <= 0:
        return None
    r_in = y_in - model
    # The median is robust to flares/bad cadences and, unlike sigma clipping,
    # it does not reject the coherent negative flux of a deep eclipse.
    depth = float(-np.median(r_in))
    err = float(1.2533 * sigma * math.sqrt(1.0 / len(y_in) + 1.0 / len(y_out)))
    return {
        "tc": float(tc), "depth": depth, "depth_err": err,
        "n_in": int(len(y_in)), "n_out": int(len(y_out)),
        "scatter": float(sigma),
    }


def measure_events(
    time: np.ndarray,
    flux: np.ndarray,
    period: float,
    t0: float,
    duration: float,
    sector: np.ndarray | None = None,
) -> list[dict[str, Any]]:
    """Measure local depth for every predicted transit epoch in the data."""
    t = np.asarray(time, dtype=float)
    y = np.asarray(flux, dtype=float)
    if len(t) == 0 or period <= 0:
        return []
    sec_arr = None if sector is None else np.asarray(sector)
    if len(t) > 1 and np.any(np.diff(t) < 0):
        order = np.argsort(t, kind="mergesort")
        t, y = t[order], y[order]
        if sec_arr is not None:
            sec_arr = sec_arr[order]
    t_min, t_max = float(t[0]), float(t[-1])
    k_min = int(math.floor((t_min - t0) / period)) - 1
    k_max = int(math.ceil((t_max - t0) / period)) + 1
    pad = 2.0001 * duration
    events: list[dict[str, Any]] = []
    for k in range(k_min, k_max + 1):
        tc = t0 + k * period
        if tc < t_min - 0.5 * duration or tc > t_max + 0.5 * duration:
            continue
        # local_depth only uses |dt| <= 2 durations, so touch just that slice.
        lo = int(np.searchsorted(t, tc - pad, side="left"))
        hi = int(np.searchsorted(t, tc + pad, side="right"))
        if hi - lo < 15:
            continue
        meas = local_depth(t[lo:hi], y[lo:hi], tc, duration)
        if meas is None:
            continue
        sec_val = None
        if sec_arr is not None:
            near = np.abs(t[lo:hi] - tc) <= 0.5 * duration
            if np.any(near):
                vals = sec_arr[lo:hi][near]
                vals = vals[vals > 0]
                if len(vals):
                    sec_val = int(np.bincount(vals.astype(int)).argmax())
        events.append({
            "epoch": int(k), "tc": float(tc), "depth": meas["depth"],
            "depth_err": meas["depth_err"], "n_in": meas["n_in"], "n_out": meas["n_out"],
            "sector": sec_val,
        })
    return events


def summarize_events(events: list[dict[str, Any]]) -> dict[str, Any]:
    """Weighted mean depth, odd/even test, and event-to-event consistency."""
    if not events:
        return {"n_transits": 0}
    depths = [e["depth"] for e in events]
    errs = [e["depth_err"] for e in events]
    mean_depth, mean_err = weighted_mean(depths, errs)
    odd = [(e["depth"], e["depth_err"]) for e in events if e["epoch"] % 2 != 0]
    even = [(e["depth"], e["depth_err"]) for e in events if e["epoch"] % 2 == 0]
    out: dict[str, Any] = {
        "n_transits": len(events), "n_odd": len(odd), "n_even": len(even),
        "mean_depth": mean_depth, "mean_depth_err": mean_err,
        "events": events,
    }
    if odd and even:
        d_odd, e_odd = weighted_mean([x[0] for x in odd], [x[1] for x in odd])
        d_even, e_even = weighted_mean([x[0] for x in even], [x[1] for x in even])
        diff = d_odd - d_even
        diff_err = math.sqrt(e_odd * e_odd + e_even * e_even)
        out.update({
            "odd_depth": d_odd, "odd_err": e_odd,
            "even_depth": d_even, "even_err": e_even,
            "odd_even_diff": diff, "odd_even_err": diff_err,
            "odd_even_sigma": abs(diff) / diff_err if diff_err > 0 else float("nan"),
            "odd_even_fraction": abs(diff) / abs(mean_depth) if abs(mean_depth) > 0 else float("nan"),
        })
    if len(events) > 1 and np.isfinite(mean_err) and mean_err > 0:
        d_arr = np.asarray(depths, dtype=float)
        e_arr = np.asarray(errs, dtype=float)
        chi2 = float(np.sum(((d_arr - mean_depth) / e_arr) ** 2))
        out["depth_chi2_red"] = chi2 / (len(events) - 1)
        # Fractional depth scatter: with hundreds of transits a tiny fractional
        # variation gives a huge chi2, so the classifier also checks its size.
        w = 1.0 / (e_arr * e_arr)
        rms = math.sqrt(max(chi2, 0.0) / float(np.sum(w)))
        out["depth_rms_fraction"] = (rms / abs(mean_depth)) if mean_depth not in (0.0, None) and np.isfinite(mean_depth) else None
    else:
        out["depth_chi2_red"] = None
        out["depth_rms_fraction"] = None
    out["depth_snr"] = (mean_depth / mean_err) if (np.isfinite(mean_err) and mean_err > 0 and np.isfinite(mean_depth)) else None
    out["n_detections"] = int(sum(1 for d, e in zip(depths, errs) if np.isfinite(e) and e > 0 and np.isfinite(d) and d / e >= 2.5))
    # Per-sector consistency (for multi-sector vetting).
    sectors = sorted({e["sector"] for e in events if e.get("sector") is not None})
    if sectors:
        per_sector = {}
        for sec in sectors:
            sub = [e for e in events if e.get("sector") == sec]
            d_sec, e_sec = weighted_mean([e["depth"] for e in sub], [e["depth_err"] for e in sub])
            per_sector[str(sec)] = {"n_transits": len(sub), "depth": d_sec, "depth_err": e_sec}
        out["per_sector"] = per_sector
    return out


def secondary_eclipse(
    time: np.ndarray,
    flux: np.ndarray,
    period: float,
    t0: float,
    duration: float,
    n_phases: int = 71,
) -> dict[str, Any]:
    """Scan orbital phases 0.15-0.85 for a significant secondary dip."""
    # Keep the whole secondary measurement clear of the primary eclipse: the
    # secondary box and its local out-of-transit baseline window (up to 2
    # durations from the box centre) must not touch the primary dip. For boxes
    # that are wide compared with the orbit this leaves no valid phase at all.
    min_sep = 2.5 * float(duration) / float(period) if period > 0 else 0.0
    lo = max(0.15, min_sep)
    hi = min(0.85, 1.0 - min_sep)
    phases: list[float] = []
    if lo < hi:
        default_step = (hi - lo) / max(n_phases - 1, 1)
        # Do not sample phases much closer than the box width: overlapping
        # boxes add cost without adding information.
        step = max(default_step, float(duration) / (3.0 * float(period)), 0.004)
        n_eff = max(2, min(n_phases, int(np.floor((hi - lo) / step)) + 1))
        phases = [float(p) for p in np.linspace(lo, hi, n_eff)]
        if lo <= 0.5 <= hi and not any(abs(p - 0.5) < 1e-9 for p in phases):
            phases.append(0.5)
    best: dict[str, Any] = {"phase": None, "depth": None, "depth_err": None, "snr": 0.0,
                            "depth_half": None, "err_half": None, "snr_half": 0.0}
    for phase in phases:
        events = measure_events(time, flux, period, t0 + phase * period, duration)
        if not events:
            continue
        summ = summarize_events(events)
        depth = summ.get("mean_depth")
        err = summ.get("mean_depth_err")
        if depth is None or err is None or not np.isfinite(err) or err <= 0:
            continue
        snr = depth / err
        if snr > best["snr"]:
            best.update({"phase": float(phase), "depth": float(depth), "depth_err": float(err), "snr": float(snr)})
        if abs(phase - 0.5) < 1e-6:
            best.update({"depth_half": float(depth), "err_half": float(err), "snr_half": float(snr)})
    return best


# ---------------------------------------------------------------------------
# Shape, centroid, and physical consistency
# ---------------------------------------------------------------------------

def _trapezoid(x: np.ndarray, shift: float, depth: float, t14: float, flat_frac: float,
               offset: float, slope: float) -> np.ndarray:
    z = np.abs(x - shift)
    half = 0.5 * t14
    flat_half = half * flat_frac
    model = np.zeros_like(z)
    model[z <= flat_half] = 1.0
    ramp = (z > flat_half) & (z < half)
    denom = max(half - flat_half, 1e-9)
    model[ramp] = (half - z[ramp]) / denom
    return offset + slope * (x - shift) - depth * model


def fit_trapezoid(
    time: np.ndarray,
    flux: np.ndarray,
    period: float,
    t0: float,
    duration: float,
    depth: float,
    sigma: float | None = None,
) -> dict[str, Any] | None:
    """Fit a symmetric trapezoid to the folded transit to measure shape."""
    t = np.asarray(time, dtype=float)
    y = np.asarray(flux, dtype=float)
    good = np.isfinite(t) & np.isfinite(y)
    t, y = t[good], y[good]
    phase = ((t - t0 + 0.5 * period) % period) - 0.5 * period
    half_window = max(1.6 * duration, 0.06)
    sel = np.abs(phase) <= half_window
    if sel.sum() < 40:
        return None
    x, yy = phase[sel], y[sel]
    if len(x) > 24000:
        # Long multi-sector baselines: fit the same trapezoid to a deterministic,
        # phase-uniform subsample so the non-linear fit stays fast.
        order = np.argsort(x, kind="mergesort")
        take = order[np.linspace(0, len(order) - 1, 24000).astype(int)]
        x, yy = x[take], yy[take]
    baseline = float(np.median(yy))
    yy = yy - baseline
    depth0 = max(float(depth), 1e-4)
    t14_0 = float(np.clip(duration, 0.03, 0.45))
    if sigma is None or not np.isfinite(sigma) or sigma <= 0:
        oot = np.abs(x) > 0.6 * t14_0
        sigma = robust_sigma(yy[oot]) if oot.sum() >= 30 else robust_sigma(yy)
    if not np.isfinite(sigma) or sigma <= 0:
        return None
    # Drop only unphysical outliers and strong positive flares; keep dips.
    keep = (yy > -0.7) & (yy < 5.0 * sigma)
    if keep.sum() >= 40:
        x, yy = x[keep], yy[keep]
    p0 = np.array([0.0, min(depth0, 0.5), t14_0, 0.7, 0.0, 0.0])
    lo = np.array([-0.35 * t14_0, 0.0, 0.02, 0.0, -5 * sigma, -5 * sigma])
    hi = np.array([0.35 * t14_0, min(0.95, max(3.0 * depth0, 0.005)), 0.48, 0.99, 5 * sigma, 5 * sigma])

    def residuals(params: np.ndarray) -> np.ndarray:
        return _trapezoid(x, *params) - yy

    try:
        fit = least_squares(residuals, p0, bounds=(lo, hi), loss="soft_l1",
                            f_scale=sigma, max_nfev=250)
    except Exception:
        return None
    shift, d_fit, t14, flat_frac, offset, slope = [float(v) for v in fit.x]
    model = _trapezoid(x, *fit.x)
    resid = yy - model
    rchi2 = float(np.sum((resid / sigma) ** 2) / max(len(x) - 6, 1))
    ingress_frac = 0.5 * (1.0 - flat_frac)
    return {
        "ok": True, "shift": shift, "depth": d_fit, "t14": t14, "t23": t14 * flat_frac,
        "flat_frac": flat_frac, "ingress_frac": ingress_frac,
        "offset": offset, "slope": slope, "rchi2": rchi2, "n_points": int(len(x)),
    }


def centroid_shift(
    time: np.ndarray,
    cent1: np.ndarray,
    cent2: np.ndarray,
    period: float,
    t0: float,
    duration: float,
) -> dict[str, Any] | None:
    """Measure in-transit vs out-of-transit photocenter shifts (pixels)."""
    t = np.asarray(time, dtype=float)
    c1 = np.asarray(cent1, dtype=float)
    c2 = np.asarray(cent2, dtype=float)
    if len(t) > 1 and np.any(np.diff(t) < 0):
        order = np.argsort(t, kind="mergesort")
        t, c1, c2 = t[order], c1[order], c2[order]
    t_min, t_max = float(np.nanmin(t)), float(np.nanmax(t))
    k_min = int(math.floor((t_min - t0) / period)) - 1
    k_max = int(math.ceil((t_max - t0) / period)) + 1
    pad = 2.0001 * duration
    dxs, dx_errs, dys, dy_errs = [], [], [], []
    for k in range(k_min, k_max + 1):
        tc = t0 + k * period
        if tc < t_min - 0.5 * duration or tc > t_max + 0.5 * duration:
            continue
        lo = int(np.searchsorted(t, tc - pad, side="left"))
        hi = int(np.searchsorted(t, tc + pad, side="right"))
        if hi - lo < 15:
            continue
        dt = t[lo:hi] - tc
        adt = np.abs(dt)
        c1s, c2s = c1[lo:hi], c2[lo:hi]
        fin = np.isfinite(c1s) & np.isfinite(c2s)
        in_mask = (adt <= 0.45 * duration) & fin
        out_mask = (adt >= 0.65 * duration) & (adt <= 2.0 * duration) & fin
        if in_mask.sum() < 3 or out_mask.sum() < 12:
            continue
        for arr, shifts, errs in ((c1s, dxs, dx_errs), (c2s, dys, dy_errs)):
            x_in, y_in = dt[in_mask], arr[in_mask]
            x_out, y_out = dt[out_mask], arr[out_mask]
            model, resid = _linear_baseline(x_out, y_out, x_in)
            sigma = robust_sigma(resid)
            if not np.isfinite(sigma) or sigma <= 0:
                continue
            r_in = y_in - model
            shifts.append(float(np.median(r_in)))
            errs.append(float(1.2533 * sigma * math.sqrt(1.0 / len(y_in) + 1.0 / len(y_out))))
    if not dxs or not dys:
        return None
    dx, dx_err = weighted_mean(dxs, dx_errs)
    dy, dy_err = weighted_mean(dys, dy_errs)
    if not all(np.isfinite([dx, dx_err, dy, dy_err])) or dx_err <= 0 or dy_err <= 0:
        return None
    sig = math.sqrt((dx / dx_err) ** 2 + (dy / dy_err) ** 2)
    return {"dx": dx, "dx_err": dx_err, "dy": dy, "dy_err": dy_err,
            "significance": float(sig), "n_transits": len(dxs)}


def keplerian_duration(period: float, stellar: dict[str, Any], rp_rsun: float = 0.1) -> dict[str, Any] | None:
    """Expected circular-orbit transit duration from TIC stellar parameters.

    rp_rsun defaults to one Jupiter radius (~0.1 R_sun), so the impact of the
    planet radius on the chord is small.
    """
    radius = stellar.get("radius")
    if radius is None:
        radius = stellar.get("radius_rsun")
    logg = stellar.get("logg")
    if not radius or not logg or radius <= 0 or not np.isfinite(radius) or not np.isfinite(logg):
        return None
    mass_msun = (10.0 ** (logg - LOGG_SUN)) * (radius ** 2)
    if not np.isfinite(mass_msun) or mass_msun <= 0:
        return None
    a_au = (mass_msun * (period / 365.25) ** 2) ** (1.0 / 3.0)
    a_rsun = a_au * 215.032
    a_over_rstar = a_rsun / radius
    if a_over_rstar <= 1.0:
        return None
    k = rp_rsun / radius
    duration = (period / math.pi) * math.asin(min(1.0, (1.0 + k) / a_over_rstar))
    return {"stellar_mass_msun": float(mass_msun), "a_over_rstar": float(a_over_rstar),
            "expected_t14_days": float(duration)}


def folded_modulation(
    time: np.ndarray,
    flux: np.ndarray,
    period: float,
    t0: float,
    duration: float,
    depth: float,
) -> dict[str, Any] | None:
    """Measure out-of-transit variation in the folded light curve.

    A flat-baseline transit has the same mean flux at every out-of-transit
    phase. Stars whose folded curve varies smoothly (phase curves, ellipsoidal
    variation, pulsations, spots) can make a box-shaped dip look transit-like
    even though there is no flat baseline.
    """
    t = np.asarray(time, dtype=float)
    y = np.asarray(flux, dtype=float)
    good = np.isfinite(t) & np.isfinite(y)
    t, y = t[good], y[good]
    if len(t) < 200 or period <= 0 or depth <= 0:
        return None
    u = ((t - t0) / period) % 1.0
    adist = np.minimum(u, 1.0 - u)
    edge = min(0.45, max(0.08, 0.5 * float(duration) / float(period) + 0.015))
    sel = adist >= edge
    if sel.sum() < 100:
        return None
    x = np.where(u[sel] <= 0.5, adist[sel], -adist[sel])
    ys = y[sel]
    edges = np.linspace(-0.5, 0.5, 21)
    means, errs = [], []
    for i in range(len(edges) - 1):
        centre = 0.5 * (edges[i] + edges[i + 1])
        if abs(centre) < edge:
            continue
        m = (x >= edges[i]) & (x < edges[i + 1])
        if m.sum() < 15:
            continue
        vals = ys[m]
        means.append(float(np.mean(vals)))
        errs.append(float(np.std(vals) / math.sqrt(len(vals))))
    if len(means) < 4:
        return None
    i_max = int(np.argmax(means))
    i_min = int(np.argmin(means))
    half_range = 0.5 * (means[i_max] - means[i_min])
    err_max = float(errs[i_max])
    err_min = float(errs[i_min])
    denom = math.sqrt(err_max ** 2 + err_min ** 2)
    if not np.isfinite(half_range) or denom <= 0:
        return None
    return {
        "half_range_ppm": float(half_range * 1e6),
        "half_range": float(half_range),
        "ratio_to_depth": float(half_range / depth),
        # Significance of the difference between the highest and lowest bins.
        "snr": float((means[i_max] - means[i_min]) / denom),
        "n_bins": len(means),
    }


def phase_export(
    time: np.ndarray,
    resid_ppm: np.ndarray,
    period: float,
    t0: float,
    duration: float,
) -> dict[str, Any]:
    """Compact folded/binned light-curve arrays for the web dashboard."""
    phase_days = ((time - t0 + 0.5 * period) % period) - 0.5 * period
    out: dict[str, Any] = {}

    def bin_curve(edges: np.ndarray) -> dict[str, list[float]]:
        idx = np.digitize(phase_days, edges) - 1
        valid = (idx >= 0) & (idx < len(edges) - 1)
        xs, ys, es = [], [], []
        for b in range(len(edges) - 1):
            m = valid & (idx == b)
            if m.sum() >= 3:
                vals = resid_ppm[m]
                xs.append(float(0.5 * (edges[b] + edges[b + 1]) / period))
                ys.append(float(np.mean(vals)))
                es.append(float(np.std(vals) / math.sqrt(len(vals))))
        return {"phase": xs, "ppm": ys, "err_ppm": es}

    edges_full = np.linspace(-0.5 * period, 0.5 * period, 121)
    out["bins_full"] = bin_curve(edges_full)
    # Never zoom past +/-0.45 of an orbit: for very short periods the folded
    # phase would otherwise wrap around and duplicate the transit.
    half_zoom = min(max(2.5 * duration, 0.04), 0.45 * period)
    edges_zoom = np.linspace(-half_zoom, half_zoom, 81)
    out["bins_zoom"] = bin_curve(edges_zoom)
    out["zoom_half_days"] = float(half_zoom)

    order = np.argsort(phase_days)
    take = order[np.linspace(0, len(order) - 1, min(500, len(order))).astype(int)]
    out["scatter_phase"] = np.round(phase_days[take] / period, 5).tolist()
    out["scatter_ppm"] = np.round(resid_ppm[take], 1).tolist()

    # 30-minute binned time series (up to ~450 points).
    t0_bin = float(time[0])
    bidx = np.floor((time - t0_bin) / (30.0 / 1440.0)).astype(np.int64)
    uniq, inv = np.unique(bidx, return_inverse=True)
    counts = np.bincount(inv)
    tb = np.bincount(inv, weights=time) / counts
    yb = np.bincount(inv, weights=resid_ppm) / counts
    if len(tb) > 450:
        sel = np.linspace(0, len(tb) - 1, 450).astype(int)
        tb, yb = tb[sel], yb[sel]
    out["time_days"] = np.round(tb - t0_bin, 4).tolist()
    out["time_ppm"] = np.round(yb, 1).tolist()
    return out


def vet_transit_signal(
    time: np.ndarray,
    flux: np.ndarray,
    period: float,
    t0: float,
    duration: float,
    depth: float,
    stellar: dict[str, Any] | None = None,
    sector: np.ndarray | None = None,
    cent1: np.ndarray | None = None,
    cent2: np.ndarray | None = None,
    sigma: float | None = None,
    do_secondary: bool = True,
    n_phases: int = 71,
) -> dict[str, Any]:
    """Run all light-curve-only vetting tests for one candidate ephemeris."""
    t = np.asarray(time, dtype=float)
    y = np.asarray(flux, dtype=float)
    events = measure_events(t, y, period, t0, duration, sector=sector)
    summary = summarize_events(events)
    out: dict[str, Any] = {"ephemeris": {"period": period, "t0": t0, "duration": duration, "depth": depth},
                           "events": summary}
    out["modulation"] = folded_modulation(t, y, period, t0, duration, depth)
    if do_secondary:
        out["secondary"] = secondary_eclipse(t, y, period, t0, duration, n_phases=n_phases)
    fit = fit_trapezoid(t, y, period, t0, duration, depth, sigma=sigma)
    out["shape"] = fit
    if cent1 is not None and cent2 is not None:
        out["centroid"] = centroid_shift(t, cent1, cent2, period, t0, duration)
    if stellar:
        kp = keplerian_duration(period, stellar)
        if kp:
            kp["observed_t14_days"] = duration
            kp["duration_ratio"] = duration / kp["expected_t14_days"] if kp["expected_t14_days"] > 0 else None
            out["keplerian"] = kp
    return out
