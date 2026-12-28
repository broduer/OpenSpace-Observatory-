"""Lomb-Scargle variability metrics for detecting pulsators, rotators and EBs."""

from __future__ import annotations

from typing import Any

import numpy as np
from astropy.timeseries import LombScargle

from .utils import robust_sigma


def _bin_means(time: np.ndarray, flux: np.ndarray, bin_minutes: float) -> tuple[np.ndarray, np.ndarray]:
    if len(time) == 0:
        return time, flux
    t0 = float(time[0])
    bin_width = bin_minutes / 1440.0
    idx = np.floor((time - t0) / bin_width).astype(np.int64)
    uniq, inv = np.unique(idx, return_inverse=True)
    sums = np.bincount(inv, weights=flux)
    counts = np.bincount(inv)
    tb = np.empty(len(uniq), dtype=float)
    yb = np.empty(len(uniq), dtype=float)
    # Time of each bin = weighted? Use mean time of points in the bin.
    tsums = np.bincount(inv, weights=time)
    tb = tsums / counts
    yb = sums / counts
    return tb, yb


def variability_metrics(
    time: np.ndarray,
    flux: np.ndarray,
    pmin: float = 0.05,
    pmax: float = 13.0,
    bin_minutes: float = 20.0,
    samples_per_peak: int = 5,
    compute_periodogram: bool = True,
) -> dict[str, Any]:
    """Compute scatter, dip proxies, and a Lomb-Scargle summary.

    ``flux`` is the cleaned normalized light curve (not flattened), so
    rotational and pulsational signals are preserved.
    """
    t = np.asarray(time, dtype=float)
    y = np.asarray(flux, dtype=float)
    good = np.isfinite(t) & np.isfinite(y)
    t, y = t[good], y[good]
    out: dict[str, Any] = {"n_points": int(len(t))}
    if len(t) < 50:
        return out
    med = float(np.median(y))
    yn = y / med if med != 0 else y
    yc = yn - 1.0
    sigma_raw = robust_sigma(yc)
    out["raw_scatter_ppm"] = float(sigma_raw * 1e6)
    out["p01"] = float(np.percentile(yc, 1))
    out["p99"] = float(np.percentile(yc, 99))
    out["min_flux"] = float(np.min(yc))
    out["max_flux"] = float(np.max(yc))
    out["deep_dip_frac"] = float(np.mean(yc < -5.0 * sigma_raw)) if sigma_raw > 0 else 0.0
    if not compute_periodogram:
        return out

    tb, yb = _bin_means(t, yn, bin_minutes)
    base = float(tb[-1] - tb[0]) if len(tb) > 1 else 0.0
    pmax_eff = min(float(pmax), max(base / 2.0, 0.5))
    if len(tb) < 30 or base <= 0 or pmax_eff <= pmin * 1.1:
        out["ls"] = None
        return out
    yb0 = yb - float(np.median(yb))
    try:
        ls = LombScargle(tb, yb0, fit_mean=True, center_data=True)
        freq, power = ls.autopower(
            minimum_frequency=1.0 / pmax_eff,
            maximum_frequency=1.0 / float(pmin),
            samples_per_peak=samples_per_peak,
            method="fast",
        )
        power = np.nan_to_num(np.asarray(power, dtype=float), nan=0.0, posinf=0.0, neginf=0.0)
        i = int(np.argmax(power))
        peak_freq = float(freq[i])
        peak_period = 1.0 / peak_freq if peak_freq > 0 else float("nan")
        peak_power = float(power[i])
        try:
            fap = float(ls.false_alarm_probability(peak_power, method="baluev"))
        except Exception:
            fap = None
        try:
            model = ls.model(tb, peak_freq)
            amp_ppm = float((np.max(model) - np.min(model)) / 2.0 * 1e6)
        except Exception:
            amp_ppm = None
        out["ls"] = {
            "period": peak_period, "power": peak_power, "fap": fap,
            "amplitude_ppm": amp_ppm, "n_bins": int(len(tb)),
            "bin_minutes": bin_minutes, "pmin": pmin, "pmax": pmax_eff,
        }
    except Exception as exc:
        out["ls"] = None
        out["ls_error"] = str(exc)
    return out
