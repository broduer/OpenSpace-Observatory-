"""Global period-alias and harmonic search over all cached SPOC sectors.

Targets are the vetted stars labelled ``inconsistent_signal``: the 54-day
periodic pipeline found dips, but their depths disagree across epochs or
sectors. The extended-baseline stage refined each candidate only within +/-1.5%
in frequency of its 54-day period, so a true period that is an alias
(harmonic multiple or submultiple, or a sampling-window alias) was never
tested. This module searches those stars again without that local restriction:

1. Every cached 2-minute sector (``data/cache/proc/tic_{tic}_s{sector}.npz``)
   is stitched. A global Lomb-Scargle periodogram of the raw (normalised)
   flux on 20-minute bins covers 0.05-30 days with frequency step
   1/(5 * baseline); the top peak is refined on a fine local grid. This gives
   the dominant coherent variability period ``P_var``. A per-sector Fourier
   series at ``P_var`` (fundamental + 4 harmonics, 4-sigma clipped) measures
   the fundamental amplitude, phase coherence and the fraction of the raw
   scatter explained across all sectors. Coherent variability that explains
   the data and is present in most sectors resolves the star as a variable
   rather than a transit host.
2. A family of dip-search periods is built from every base period (the stored
   signal, the 54-day Lomb-Scargle period, the global peak, and up to five BLS
   peaks) using ratios x2, x3, x4, /2, /3, /4, 3/2 and 2/3 and sampling-window
   aliases f +/- m/T for T = 1, 13.7, 27.4 and 365.25 days (m = 1, 2).
   Periods below 1.3 signal durations (or 0.2 days) and above baseline/2.05
   are skipped, and near-duplicates (0.4%) are removed.
3. Each family period is refined with the phase-coherent local BLS of
   :func:`oso.extension.refine_ephemeris` on 10-minute binned residuals, then
   every predicted epoch is measured with :func:`oso.transit.measure_events`
   and summarised with :func:`oso.transit.summarize_events`. A period passes
   only when it has at least 3 covered and 3 detected epochs (detection
   fraction >= 0.25), depth SNR >= 7, no depth scatter (reduced chi2 > 5 with
   RMS fraction > 25%), no odd/even mismatch (> 3.5 sigma and > 15%), no
   sector inconsistency (> 3 sigma and > 30%) and a duration <= 0.45 P.
4. Candidates that pass the base checks are tested further: the folded binned
   residuals are scanned for a significant dip at non-primary phases from 2.5
   durations after the primary to 2.5 durations before it (excluding 1.5
   durations around phase 0.5, where a secondary's wings would bias a box; SNR
   >= 5 and depth >= 15% of the primary rejects), a secondary eclipse at phase
   0.5 is recorded but allowed (measured when duration/P < 0.2), and at least
   80% of the original signal's detected dips (depth SNR >= 3 at the stored
   ephemeris) must line up with the candidate's primary or secondary phase.
   Candidates too wide for an off-phase box and a secondary baseline
   (duration/P >= 0.2) fail as ``off_phase_unverifiable``. Candidates within
   0.5% of the stored period are marked as the original ephemeris and never
   count as a resolution.

Outcomes are ``resolved_period`` (a consistent new ephemeris), 
``resolved_variability`` (coherent periodic variability at ``P_var`` explains
the signal) or ``unresolved``. This is a diagnostic stage: it does not change
any star label and no candidate is a confirmed planet.
"""

from __future__ import annotations

import json
import logging
import math
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import numpy as np
from astropy.timeseries import LombScargle

from . import config, extension, longsearch, transit
from .utils import json_clean, robust_sigma, utc_now_iso

log = logging.getLogger("oso")

METHOD = "global period-alias and harmonic search over all cached SPOC sectors"
TARGET_LABEL = "inconsistent_signal"

# Binning and global Lomb-Scargle variability search. The periodogram and
# harmonic fit use 20-minute bins; dip refinement and event measurements use
# 10-minute bins.
BIN_MINUTES = 10.0
BIN_WIDTH_DAYS = BIN_MINUTES / 1440.0
VAR_BIN_MINUTES = 20.0
VAR_BIN_WIDTH_DAYS = VAR_BIN_MINUTES / 1440.0
LS_PMIN_DAYS = 0.05
LS_PMAX_DAYS = 30.0
LS_OVERSAMPLE = 5.0
LS_PEAK_SEPARATION = 0.01
LS_PEAKS_KEPT = 3
LS_FINE_POINTS = 61
HARMONICS = 4
AMP_CLIP_SIGMA = 4.0
SECTOR_AMPLITUDE_FRACTION = 0.3

# Coherent-variability acceptance thresholds.
VAR_MIN_POWER = 0.20
VAR_MIN_AMPLITUDE_PPM = 1000.0
VAR_MIN_EXPLAINED = 0.50
VAR_MAX_PHASE_SCATTER_DEG = 45.0
VAR_MIN_SECTOR_FRACTION = 0.60

# Alias and harmonic period family.
RATIOS = (
    (2.0, "harmonic_2x"),
    (3.0, "harmonic_3x"),
    (4.0, "harmonic_4x"),
    (0.5, "subharmonic_2"),
    (1.0 / 3.0, "subharmonic_3"),
    (0.25, "subharmonic_4"),
    (1.5, "ratio_3_2"),
    (2.0 / 3.0, "ratio_2_3"),
)
WINDOW_ALIAS_PERIODS_DAYS = (1.0, 13.7, 27.4, 365.25)
WINDOW_ALIAS_MULTIPLIERS = (1, 2)
FAMILY_DEDUP_FRACTION = 0.004
MIN_PERIOD_DAYS = 0.2
MIN_PERIOD_DURATION_FACTOR = 1.3
MAX_PERIOD_BASELINE_FRACTION = 1.0 / 2.05
MAX_DURATION_PERIOD_FRACTION = 0.45
REFINE_DURATION_PERIOD_FRACTION = 0.30
BLS_PEAKS_MAX = 5

# Per-epoch dip consistency thresholds (same cuts as oso.classify).
MIN_COVERED_EPOCHS = 3
MIN_DETECTED_EPOCHS = 3
MIN_DETECTED_FRACTION = 0.25
MIN_DEPTH_SNR = 7.0
MAX_DEPTH_CHI2_RED = 5.0
MAX_DEPTH_RMS_FRACTION = 0.25
MAX_ODD_EVEN_SIGMA = 3.5
MAX_ODD_EVEN_FRACTION = 0.15
MAX_SECTOR_DIFF_SIGMA = 3.0
MAX_SECTOR_DIFF_FRACTION = 0.30

# Off-phase dip scan and secondary eclipse.
OFF_PHASE_PRIMARY_SEP = 2.5       # durations from phase 0 on both sides
OFF_PHASE_HALF_EXCLUSION = 1.5    # durations around phase 0.5
OFF_PHASE_MIN_SNR = 5.0
OFF_PHASE_MIN_DEPTH_RATIO = 0.15
OFF_PHASE_MAX_PHASES = 241
SECONDARY_PHASE = 0.5
SECONDARY_MIN_SNR = 5.0
SECONDARY_MIN_DEPTH_RATIO = 0.05

# Original-dip capture.
ORIGINAL_DETECTION_SNR = 3.0
ORIGINAL_CAPTURE_MIN_FRACTION = 0.80
ORIGINAL_CAPTURE_DURATION_FACTOR = 0.75
ORIGINAL_CAPTURE_ORIG_DURATION_FACTOR = 0.5
ORIGINAL_CAPTURE_MIN_TOL_DAYS = 0.02
ORIGINAL_SAME_PERIOD_FRACTION = 0.005

MAX_WORKERS = 4


# ---------------------------------------------------------------------------
# Paths and small helpers
# ---------------------------------------------------------------------------

def _results_path() -> Path:
    return config.RESULTS_DIR / "aliassearch.json"


def _web_path() -> Path:
    return config.WEB_DATA_DIR / "aliassearch.json"


def _vetted_path() -> Path:
    return config.RESULTS_DIR / "vetted_raw.json"


def _finite_or_none(value: Any) -> float | None:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def _default_workers() -> int:
    configured = getattr(config.DEFAULT_CONFIG, "max_vet_workers", MAX_WORKERS)
    try:
        configured = int(configured)
    except (TypeError, ValueError):
        configured = MAX_WORKERS
    return max(1, min(MAX_WORKERS, configured))


# ---------------------------------------------------------------------------
# Light-curve loading and binning
# ---------------------------------------------------------------------------

def _load_star(tic: int) -> dict[str, Any] | None:
    """Stitch every cached processed sector of one star, sorted in time."""
    parts_t: list[np.ndarray] = []
    parts_flux: list[np.ndarray] = []
    parts_resid: list[np.ndarray] = []
    parts_sector: list[np.ndarray] = []
    for sector, path in longsearch.star_sector_files(int(tic)):
        data = longsearch.load_sector(path)
        if data is None:
            continue
        n = len(data["t"])
        parts_t.append(data["t"])
        parts_flux.append(data["flux"])
        parts_resid.append(data["resid"])
        parts_sector.append(np.full(n, int(sector), dtype=int))
    if not parts_t:
        return None
    t = np.concatenate(parts_t)
    flux = np.concatenate(parts_flux)
    resid = np.concatenate(parts_resid)
    sector = np.concatenate(parts_sector)
    order = np.argsort(t, kind="mergesort")
    return {
        "t": t[order], "flux": flux[order], "resid": resid[order], "sector": sector[order],
    }


def _bin_values(t: np.ndarray, y: np.ndarray, width: float = BIN_WIDTH_DAYS) -> tuple[np.ndarray, np.ndarray]:
    """Average ``y`` in fixed time bins starting at ``t[0]``; keep bins with >= 2 points."""
    if len(t) == 0:
        return np.array([], dtype=float), np.array([], dtype=float)
    bins = np.floor((t - t[0]) / width).astype(np.int64)
    uniq, inv = np.unique(bins, return_inverse=True)
    counts = np.bincount(inv)
    t_mean = np.bincount(inv, weights=t) / counts
    y_mean = np.bincount(inv, weights=y) / counts
    keep = counts >= 2
    del uniq
    return t_mean[keep], y_mean[keep]


def _bin_lightcurve(
    t: np.ndarray, y: np.ndarray, sector: np.ndarray, width: float = BIN_WIDTH_DAYS,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Bin times, values and sector labels; ``t`` must be sorted in time."""
    if len(t) == 0:
        return np.array([], dtype=float), np.array([], dtype=float), np.array([], dtype=int)
    bins = np.floor((t - t[0]) / width).astype(np.int64)
    uniq, inv = np.unique(bins, return_inverse=True)
    counts = np.bincount(inv)
    t_mean = np.bincount(inv, weights=t) / counts
    y_mean = np.bincount(inv, weights=y) / counts
    # Time-sorted input gives non-decreasing bin indices, so the first point of
    # each bin identifies its sector (boundary bins take the earlier sector).
    starts = np.searchsorted(inv, np.arange(len(uniq)), side="left")
    sector_mean = sector[np.clip(starts, 0, len(t) - 1)].astype(int)
    keep = counts >= 2
    return t_mean[keep], y_mean[keep], sector_mean[keep]


# ---------------------------------------------------------------------------
# Variability search: global Lomb-Scargle and per-sector harmonics
# ---------------------------------------------------------------------------

def _ls_peaks(freq: np.ndarray, power: np.ndarray, n_keep: int = LS_PEAKS_KEPT) -> list[dict[str, Any]]:
    """Return up to ``n_keep`` separated highest periodogram peaks."""
    order = np.argsort(power)[::-1]
    peaks: list[dict[str, Any]] = []
    for idx in order:
        period = float(1.0 / freq[idx])
        if any(abs(period - q["period_days"]) / q["period_days"] < LS_PEAK_SEPARATION for q in peaks):
            continue
        peaks.append({
            "period_days": period, "frequency_per_day": float(freq[idx]), "power": float(power[idx]),
        })
        if len(peaks) >= n_keep:
            break
    return peaks


def _harmonic_metrics(
    t: np.ndarray, flux: np.ndarray, sector: np.ndarray, period_days: float,
) -> dict[str, Any]:
    """Fit fundamental + ``HARMONICS`` harmonics at ``period_days`` in each sector."""
    sector_ids = sorted(int(s) for s in set(np.asarray(sector).tolist()))
    w = 2.0 * math.pi / period_days
    rms_before: list[float] = []
    rms_after: list[float] = []
    amplitudes: list[float] = []
    phases_deg: list[float] = []
    for sec in sector_ids:
        mask = sector == sec
        if int(mask.sum()) < 2 * HARMONICS + 8:
            continue
        ts = t[mask]
        ys = flux[mask] - 1.0
        cols = [np.ones_like(ts)]
        for k in range(1, HARMONICS + 1):
            cols.append(np.cos(k * w * ts))
            cols.append(np.sin(k * w * ts))
        design = np.column_stack(cols)
        coef, *_ = np.linalg.lstsq(design, ys, rcond=None)
        res = ys - design @ coef
        sigma = float(robust_sigma(res))
        if np.isfinite(sigma) and sigma > 0:
            keep = np.abs(res) < AMP_CLIP_SIGMA * sigma
            if int(keep.sum()) > design.shape[1] + 2:
                coef, *_ = np.linalg.lstsq(design[keep], ys[keep], rcond=None)
                res = ys - design @ coef
        rms_before.append(float(robust_sigma(ys)))
        rms_after.append(float(robust_sigma(res)))
        amplitudes.append(float(math.hypot(coef[1], coef[2])))
        phases_deg.append(float(math.degrees(math.atan2(-coef[2], coef[1]))))

    raw_sigma = float(robust_sigma(flux - 1.0))
    empty = {
        "period_days": float(period_days), "raw_sigma_ppm": raw_sigma * 1e6,
        "median_sector_rms_before_ppm": None, "median_sector_rms_after_ppm": None,
        "variation_explained": 0.0, "phase_scatter_deg": None,
        "amplitude_ppm": 0.0, "global_amplitude_ppm": None,
        "sector_amplitudes_ppm": [], "sector_phases_deg": [],
        "n_sectors_with_amplitude": 0, "n_sectors": len(sector_ids),
    }
    if not rms_after or not rms_before or raw_sigma <= 0:
        return empty

    med_after = float(np.median(rms_after))
    explained = 1.0 - (med_after / raw_sigma) ** 2
    angles = np.radians(np.asarray(phases_deg, dtype=float))
    resultant = math.hypot(float(np.mean(np.cos(angles))), float(np.mean(np.sin(angles))))
    phase_scatter = float(math.degrees(math.sqrt(max(0.0, -2.0 * math.log(max(resultant, 1e-9))))))
    amp_med = float(np.median(amplitudes))
    n_with_amp = int(sum(1 for a in amplitudes if amp_med > 0 and a > SECTOR_AMPLITUDE_FRACTION * amp_med))

    # Single-sinusoid amplitude fitted over all sectors together.
    full_design = np.column_stack([np.ones_like(t), np.cos(w * t), np.sin(w * t)])
    full_coef, *_ = np.linalg.lstsq(full_design, flux - 1.0, rcond=None)
    global_amp = float(math.hypot(full_coef[1], full_coef[2]))

    return {
        "period_days": float(period_days),
        "raw_sigma_ppm": raw_sigma * 1e6,
        "median_sector_rms_before_ppm": float(np.median(rms_before)) * 1e6,
        "median_sector_rms_after_ppm": med_after * 1e6,
        "variation_explained": float(explained),
        "phase_scatter_deg": phase_scatter,
        "amplitude_ppm": amp_med * 1e6,
        "global_amplitude_ppm": global_amp * 1e6,
        "sector_amplitudes_ppm": [a * 1e6 for a in amplitudes],
        "sector_phases_deg": [float(p) for p in phases_deg],
        "n_sectors_with_amplitude": n_with_amp,
        "n_sectors": len(sector_ids),
    }


def _relation_to_signal(ratio: float | None) -> str:
    """Name the relation between the stored transit period P0 and another period."""
    if ratio is None or not np.isfinite(ratio) or ratio <= 0:
        return "unknown"
    for m in range(1, 9):
        if abs(ratio - m) / m <= 0.02:
            if m == 1:
                return "same_period"
            return f"harmonic_{m}x"
    if abs(ratio - 0.5) / 0.5 <= 0.02:
        return "half_period_alias"
    return "unrelated"


def _variability_assessment(
    rec: dict[str, Any], t: np.ndarray, flux: np.ndarray, sector: np.ndarray, baseline: float,
) -> dict[str, Any]:
    """Global LS variability metrics and acceptance checks for one star."""
    tb, fb = _bin_values(t, flux, VAR_BIN_WIDTH_DAYS)
    df = 1.0 / (LS_OVERSAMPLE * max(baseline, 30.0))
    fmin = 1.0 / LS_PMAX_DAYS
    fmax = 1.0 / LS_PMIN_DAYS
    nfreq = int((fmax - fmin) / df) + 1
    freq = np.linspace(fmin, fmax, nfreq)
    ls = LombScargle(tb, fb - 1.0, fit_mean=True, center_data=True)
    try:
        power = ls.power(freq, method="fast")
    except Exception:
        power = ls.power(freq)
    power = np.nan_to_num(np.asarray(power, dtype=float), nan=-1.0, posinf=-1.0, neginf=-1.0)
    peaks = _ls_peaks(freq, power)
    if not peaks:
        raise ValueError(f"{rec.get('id')}: global Lomb-Scargle returned no peaks")
    top = peaks[0]
    f0 = top["frequency_per_day"]
    fg = np.linspace(f0 - 1.5 * df, f0 + 1.5 * df, LS_FINE_POINTS)
    try:
        pg = ls.power(fg, method="fast")
    except Exception:
        pg = ls.power(fg)
    pg = np.nan_to_num(np.asarray(pg, dtype=float), nan=-1.0, posinf=-1.0, neginf=-1.0)
    j = int(np.argmax(pg))
    period_var = float(1.0 / fg[j])
    try:
        # The fine grid used the fast approximation; report the exact power.
        power_at_period = float(ls.power(1.0 / period_var))
    except Exception:
        power_at_period = float(pg[j])

    metrics = _harmonic_metrics(t, flux, sector, period_var)
    sig = rec.get("signal") or {}
    p0 = float(sig.get("period_days") or 0.0)
    ratio = (p0 / period_var) if (p0 > 0 and period_var > 0) else None
    relation = _relation_to_signal(ratio)
    needed_sectors = max(2, math.ceil(VAR_MIN_SECTOR_FRACTION * max(metrics["n_sectors"], 1)))
    checks = {
        "ls_power": power_at_period >= VAR_MIN_POWER,
        "amplitude": metrics["amplitude_ppm"] >= VAR_MIN_AMPLITUDE_PPM,
        "variation_explained": metrics["variation_explained"] >= VAR_MIN_EXPLAINED,
        "phase_scatter": (metrics["phase_scatter_deg"] is not None
                          and metrics["phase_scatter_deg"] <= VAR_MAX_PHASE_SCATTER_DEG),
        "sector_count": metrics["n_sectors_with_amplitude"] >= needed_sectors,
    }
    fail_reasons = [name for name, ok in checks.items() if not ok]
    metrics.update({
        "ls_peak_period_days": top["period_days"],
        "ls_peak_power": top["power"],
        "ls_frequency_step": df,
        "ls_n_frequencies": nfreq,
        "ls_peaks": peaks,
        "power_at_period": power_at_period,
        "p0_ratio": ratio,
        "relation_to_signal": relation,
        "needed_sectors_with_amplitude": needed_sectors,
        "checks": checks,
        "fail_reasons": fail_reasons,
        "passed": len(fail_reasons) == 0,
    })
    return metrics


def _bases_for(rec: dict[str, Any], variability: dict[str, Any]) -> list[dict[str, Any]]:
    """Collect distinct base periods from the stored signal, LS and BLS results."""
    bases: list[dict[str, Any]] = []

    def add(period: Any, source: str, duration: Any = None) -> None:
        try:
            value = float(period)
        except (TypeError, ValueError):
            return
        if not np.isfinite(value) or value <= 0:
            return
        if any(abs(value - b["period_days"]) / b["period_days"] < FAMILY_DEDUP_FRACTION for b in bases):
            return
        bases.append({"period_days": value, "source": source})

    sig = rec.get("signal") or {}
    add(sig.get("period_days"), "signal")
    ls54 = (rec.get("ls") or {}).get("period")
    if ls54 is not None:
        add(ls54, "ls_54d")
    add(variability.get("period_days"), "global_ls")
    for i, peak in enumerate((rec.get("bls") or {}).get("peaks") or []):
        if i >= BLS_PEAKS_MAX:
            break
        add(peak.get("period"), f"bls_peak_{i + 1}")
    return bases


# ---------------------------------------------------------------------------
# Alias / harmonic period family
# ---------------------------------------------------------------------------

def alias_family(
    duration_days: float,
    bases: list[dict[str, Any]],
    baseline_days: float,
) -> list[dict[str, Any]]:
    """Build the deduplicated family of candidate periods to refine.

    Each base period contributes itself, eight harmonic/subharmonic ratios and
    sampling-window aliases ``|1/P +/- m/T|`` for the four window periods.
    """
    out: list[dict[str, Any]] = []
    dur = float(duration_days) if duration_days and np.isfinite(duration_days) else 0.0
    baseline = float(baseline_days) if baseline_days and np.isfinite(baseline_days) else 0.0
    min_period = max(MIN_PERIOD_DAYS, MIN_PERIOD_DURATION_FACTOR * dur if dur > 0 else 0.0)
    max_period = (baseline / 2.05) if baseline > 0 else float("inf")

    def add(period: float, source: str, relation: str) -> None:
        if not (np.isfinite(period) and period > 0):
            return
        if period < min_period or period > max_period:
            return
        for item in out:
            if abs(period - item["period_days"]) / item["period_days"] < FAMILY_DEDUP_FRACTION:
                return
        out.append({"period_days": float(period), "source": source, "relation": relation})

    for base in bases:
        try:
            base_period = float(base["period_days"])
        except (KeyError, TypeError, ValueError):
            continue
        if not (np.isfinite(base_period) and base_period > 0):
            continue
        tag = str(base.get("source") or "base")
        add(base_period, tag, "base")
        for ratio, name in RATIOS:
            add(base_period * ratio, tag, name)
        f_base = 1.0 / base_period
        for window in WINDOW_ALIAS_PERIODS_DAYS:
            for m in WINDOW_ALIAS_MULTIPLIERS:
                for sign in (-1, 1):
                    f_alias = abs(f_base + sign * m / window)
                    if f_alias <= 0:
                        continue
                    direction = "plus" if sign > 0 else "minus"
                    add(1.0 / f_alias, tag, f"window_alias_{window:g}d_x{m}_{direction}")
    return out


# ---------------------------------------------------------------------------
# Dip consistency, off-phase scan and original-dip capture
# ---------------------------------------------------------------------------

def _consistency(sm: dict[str, Any], duration_days: float, period_days: float) -> dict[str, Any]:
    """Apply the per-epoch and per-sector dip consistency cuts to one ephemeris."""
    n_transits = int(sm.get("n_transits") or 0)
    n_detections = int(sm.get("n_detections") or 0)
    mean_depth = _finite_or_none(sm.get("mean_depth"))
    depth_snr = _finite_or_none(sm.get("depth_snr"))
    chi2 = _finite_or_none(sm.get("depth_chi2_red"))
    rms_frac = _finite_or_none(sm.get("depth_rms_fraction"))
    odd_even_sigma = _finite_or_none(sm.get("odd_even_sigma"))
    odd_even_fraction = _finite_or_none(sm.get("odd_even_fraction"))

    def publishable(value: float | None) -> float | None:
        # summarize_events leaves NaN for undefined odd/even and scatter values;
        # NaN is not valid JSON in the strict sense, so map it to None here.
        return value if (value is not None and math.isfinite(value)) else None

    detection_fraction = (n_detections / n_transits) if n_transits > 0 else 0.0
    covered_ok = n_transits >= MIN_COVERED_EPOCHS
    detected_ok = n_detections >= MIN_DETECTED_EPOCHS
    fraction_ok = detection_fraction >= MIN_DETECTED_FRACTION
    snr_ok = (depth_snr is not None and mean_depth is not None
              and depth_snr >= MIN_DEPTH_SNR and mean_depth > 0)
    scatter_ok = not (n_transits >= 3 and chi2 is not None and chi2 > MAX_DEPTH_CHI2_RED
                      and (rms_frac is None or rms_frac > MAX_DEPTH_RMS_FRACTION))
    odd_even_ok = not (odd_even_sigma is not None and odd_even_fraction is not None
                       and odd_even_sigma > MAX_ODD_EVEN_SIGMA and odd_even_fraction > MAX_ODD_EVEN_FRACTION)

    per_sector = sm.get("per_sector") or {}
    vals: list[tuple[float, float, str]] = []
    for sec, entry in per_sector.items():
        depth = _finite_or_none(entry.get("depth"))
        err = _finite_or_none(entry.get("depth_err"))
        if depth is not None and err is not None and err > 0:
            vals.append((depth, err, str(sec)))
    sector_diff = None
    if len(vals) >= 2:
        deepest = max(vals, key=lambda x: x[0])
        shallowest = min(vals, key=lambda x: x[0])
        diff = deepest[0] - shallowest[0]
        err = math.hypot(deepest[1], shallowest[1])
        denominator = abs(mean_depth) if (mean_depth is not None and mean_depth != 0) else 1e-12
        sigma = diff / err if err > 0 else float("inf")
        fraction = diff / denominator
        sector_diff = {"sigma": float(sigma), "fraction": float(fraction)}
    sector_ok = not (sector_diff is not None and sector_diff["sigma"] > MAX_SECTOR_DIFF_SIGMA
                     and sector_diff["fraction"] > MAX_SECTOR_DIFF_FRACTION)
    duration_ok = not (period_days > 0 and duration_days > MAX_DURATION_PERIOD_FRACTION * period_days)

    checks = {
        "covered_epochs": covered_ok,
        "detected_epochs": detected_ok,
        "detection_fraction": n_transits > 0 and fraction_ok,
        "depth_snr": snr_ok,
        "depth_scatter": scatter_ok,
        "odd_even": odd_even_ok,
        "sector_consistency": sector_ok,
        "duration": duration_ok,
    }
    reasons: list[str] = []
    for ok, reason in (
        (covered_ok, "fewer_than_3_covered_epochs"),
        (detected_ok, "fewer_than_3_detected_epochs"),
        (n_transits == 0 or fraction_ok, "detection_fraction_low"),
        (snr_ok, "depth_snr_low"),
        (scatter_ok, "depth_scatter"),
        (odd_even_ok, "odd_even_mismatch"),
        (sector_ok, "sector_inconsistent"),
        (duration_ok, "duration_too_wide"),
    ):
        if not ok:
            reasons.append(reason)
    return {
        "consistent": len(reasons) == 0,
        "reasons": reasons,
        "checks": checks,
        "n_transits": n_transits,
        "n_detections": n_detections,
        "detection_fraction": float(detection_fraction),
        "mean_depth": mean_depth,
        "mean_depth_err": publishable(_finite_or_none(sm.get("mean_depth_err"))),
        "depth_snr": publishable(depth_snr),
        "depth_chi2_red": publishable(chi2),
        "depth_rms_fraction": publishable(rms_frac),
        "odd_even_sigma": publishable(odd_even_sigma),
        "odd_even_fraction": publishable(odd_even_fraction),
        "sector_diff": sector_diff,
    }


def _measure_phase(
    tb: np.ndarray, rb: np.ndarray, sb: np.ndarray,
    period: float, t0: float, duration: float, phase: float,
) -> dict[str, Any] | None:
    """Measure a box at one trial orbital phase of an ephemeris."""
    events = transit.measure_events(tb, rb, period, t0 + phase * period, duration, sector=sb)
    if not events:
        return None
    sm = transit.summarize_events(events)
    depth = _finite_or_none(sm.get("mean_depth"))
    snr = _finite_or_none(sm.get("depth_snr"))
    if depth is None or snr is None:
        return None
    return {
        "phase": float(phase),
        "depth_ppm": depth * 1e6,
        "depth_snr": float(snr),
        "n_transits": int(sm.get("n_transits") or 0),
    }


def _off_phase_checks(
    tb: np.ndarray, rb: np.ndarray, sb: np.ndarray,
    period: float, t0: float, duration: float, primary_depth: float,
) -> dict[str, Any]:
    """Scan non-primary phases for dips and measure a phase-0.5 secondary.

    The grid spans from 2.5 durations after the primary to 2.5 durations before
    it, skipping the 1.5-duration window around phase 0.5 where a secondary's
    wings would bias a box. A phase-0.5 secondary is measured when the duty
    cycle (duration/P) is below 0.25, so its baseline stays clear of the primary.
    Candidates with no non-primary phase and no measurable secondary are marked
    ``unverifiable``; the caller rejects them.
    """
    w = duration / period
    sep = OFF_PHASE_PRIMARY_SEP * w
    lo = sep
    hi = 1.0 - sep
    phases: list[float] = []
    if lo < hi:
        span = hi - lo
        step = max(0.5 * w, 0.004)
        n_phases = int(math.ceil(span / step)) + 1
        if n_phases > OFF_PHASE_MAX_PHASES:
            n_phases = OFF_PHASE_MAX_PHASES
        n_phases = max(2, n_phases)
        exclusion = OFF_PHASE_HALF_EXCLUSION * w
        for phase in np.linspace(lo, hi, n_phases):
            phase = float(phase)
            if min(phase, 1.0 - phase) <= 0.0:
                continue
            if abs(phase - SECONDARY_PHASE) < exclusion:
                continue
            phases.append(phase)

    secondary = None
    # The secondary baseline reaches 2 durations from phase 0.5, so it stays
    # clear of the primary's box for duration/P <= 0.2 (sep <= 0.5).
    secondary_checked = bool(sep < SECONDARY_PHASE)
    if secondary_checked:
        half = _measure_phase(tb, rb, sb, period, t0, duration, SECONDARY_PHASE)
        if (half is not None and primary_depth > 0 and half["depth_ppm"] > 0
                and half["depth_snr"] >= SECONDARY_MIN_SNR
                and (half["depth_ppm"] * 1e-6) / primary_depth >= SECONDARY_MIN_DEPTH_RATIO):
            half["depth_ratio"] = float((half["depth_ppm"] * 1e-6) / primary_depth)
            secondary = half

    best: dict[str, Any] | None = None
    off_phase = None
    for phase in phases:
        meas = _measure_phase(tb, rb, sb, period, t0, duration, phase)
        if meas is None:
            continue
        if best is None or meas["depth_snr"] > best["depth_snr"]:
            best = meas
        if primary_depth > 0 and meas["depth_ppm"] > 0:
            ratio = (meas["depth_ppm"] * 1e-6) / primary_depth
            if meas["depth_snr"] >= OFF_PHASE_MIN_SNR and ratio >= OFF_PHASE_MIN_DEPTH_RATIO:
                off_phase = dict(meas, depth_ratio=float(ratio))
                break
    return {
        "secondary": secondary,
        "off_phase_dip": off_phase,
        "best_non_half_phase": best,
        "n_phases_scanned": len(phases),
        "secondary_checked": secondary_checked,
        "unverifiable": len(phases) == 0 and not secondary_checked,
    }


def _original_detections(
    tb: np.ndarray, rb: np.ndarray, sb: np.ndarray,
    p0: float, t0: float, dur0: float,
) -> list[dict[str, Any]]:
    """Dips detected at the stored signal ephemeris with depth SNR >= 3."""
    if p0 <= 0 or dur0 <= 0:
        return []
    events = transit.measure_events(tb, rb, p0, t0, dur0, sector=sb)
    out: list[dict[str, Any]] = []
    for event in events:
        depth = _finite_or_none(event.get("depth"))
        err = _finite_or_none(event.get("depth_err"))
        if depth is None or err is None or err <= 0 or depth <= 0:
            continue
        snr = depth / err
        if snr >= ORIGINAL_DETECTION_SNR:
            out.append({
                "epoch": int(event.get("epoch", 0)), "tc": float(event["tc"]),
                "depth_ppm": depth * 1e6, "depth_err_ppm": err * 1e6, "snr": float(snr),
            })
    return out


def _capture_fraction(
    detections: list[dict[str, Any]],
    period: float, t0: float, duration_candidate: float, duration_original: float,
) -> dict[str, Any] | None:
    """Fraction of original dips that line up with candidate primary or secondary phase."""
    if not detections:
        return None
    tol = max(
        ORIGINAL_CAPTURE_DURATION_FACTOR * duration_candidate,
        ORIGINAL_CAPTURE_ORIG_DURATION_FACTOR * duration_original,
        ORIGINAL_CAPTURE_MIN_TOL_DAYS,
    )
    captured = 0
    for det in detections:
        phase = ((det["tc"] - t0) / period) % 1.0
        distance = min(phase, abs(phase - SECONDARY_PHASE), 1.0 - phase) * period
        if distance <= tol:
            captured += 1
    return {
        "n_detected": len(detections),
        "n_captured": captured,
        "fraction": float(captured / len(detections)),
        "tolerance_days": float(tol),
    }


# ---------------------------------------------------------------------------
# Per-target analysis
# ---------------------------------------------------------------------------

def _compact_candidate(item: dict[str, Any]) -> dict[str, Any]:
    """Keep the fields needed to explain one refined period candidate."""
    keys = (
        "input_period_days", "source", "relation", "period_days", "t0", "duration_hours",
        "mean_depth_ppm", "depth_err_ppm", "n_transits", "n_detections", "detection_fraction",
        "depth_snr", "depth_chi2_red", "depth_rms_fraction", "odd_even_sigma",
        "odd_even_fraction", "sector_diff", "refined_depth_snr", "checks", "original_ephemeris",
        "off_phase_dip", "secondary_eclipse", "original_capture",
    )
    compact = {key: item.get(key) for key in keys}
    compact["reasons"] = list(item.get("reasons") or [])
    compact["passed"] = bool(item.get("passed"))
    return compact


def _rank_key(item: dict[str, Any]) -> tuple[Any, ...]:
    snr = item.get("depth_snr")
    chi2 = item.get("depth_chi2_red")
    return (
        -(item.get("n_detections") or 0),
        -(snr if snr is not None else -1.0),
        chi2 if chi2 is not None else 1e9,
        item.get("period_days") or 0.0,
    )


def _dedup_passed(passed: list[dict[str, Any]], fraction: float = 0.002) -> list[dict[str, Any]]:
    """Sort passed candidates best first and drop refined near-duplicates."""
    kept: list[dict[str, Any]] = []
    for item in sorted(passed, key=_rank_key):
        period = item.get("period_days") or 0.0
        if any(abs(period - other["period_days"]) / other["period_days"] < fraction for other in kept):
            continue
        kept.append(item)
    return kept


def _analyze_target(rec: dict[str, Any]) -> dict[str, Any]:
    """Run the variability and alias/harmonic search for one inconsistent signal."""
    oid = str(rec.get("id"))
    tic = int(rec["tic"])
    data = _load_star(tic)
    if data is None:
        raise ValueError(f"{oid}: no cached processed sectors under {longsearch.PROC_DIR}")
    t, flux, resid, sector = data["t"], data["flux"], data["resid"], data["sector"]
    baseline = float(t[-1] - t[0])
    sectors = sorted(int(s) for s in set(sector.tolist()))

    tb, rb, sb = _bin_lightcurve(t, resid, sector, BIN_WIDTH_DAYS)
    sigb = float(robust_sigma(rb)) if len(rb) else 0.0
    if len(tb) < 200 or not np.isfinite(sigb) or sigb <= 0:
        raise ValueError(f"{oid}: too few usable binned cadences ({len(tb)}) for period refinement")

    sig = rec.get("signal") or {}
    p0 = float(sig.get("period_days") or 0.0)
    t0 = float(sig.get("t0") or 0.0)
    dur0 = float(sig.get("duration_hours") or 3.0) / 24.0

    variability = _variability_assessment(rec, t, flux, sector, baseline)
    bases = _bases_for(rec, variability)
    family = alias_family(dur0, bases, baseline)
    original_detections = _original_detections(tb, rb, sb, p0, t0, dur0)

    results: list[dict[str, Any]] = []
    for cand in family:
        p_in = float(cand["period_days"])
        dsearch = min(dur0, REFINE_DURATION_PERIOD_FRACTION * p_in)
        ref = extension.refine_ephemeris(tb, rb, sigb, p_in, dsearch)
        if ref is None:
            results.append({
                "input_period_days": p_in, "source": cand["source"], "relation": cand["relation"],
                "period_days": None, "t0": None, "duration_hours": None,
                "mean_depth_ppm": None, "depth_err_ppm": None,
                "n_transits": 0, "n_detections": 0, "detection_fraction": 0.0,
                "depth_snr": None, "depth_chi2_red": None, "depth_rms_fraction": None,
                "odd_even_sigma": None, "odd_even_fraction": None, "sector_diff": None,
                "refined_depth_snr": None, "checks": {}, "original_ephemeris": False,
                "off_phase_dip": None, "secondary_eclipse": None, "original_capture": None,
                "reasons": ["refinement_failed"], "passed": False,
            })
            continue

        p_ref = float(ref["period"])
        t0_ref = float(ref["t0"])
        dur_ref = float(ref["duration"])
        is_original = bool(p0 > 0 and abs(p_ref - p0) / p0 <= ORIGINAL_SAME_PERIOD_FRACTION)
        events = transit.measure_events(tb, rb, p_ref, t0_ref, dur_ref, sector=sb)
        sm = transit.summarize_events(events)
        con = _consistency(sm, dur_ref, p_ref)
        reasons = list(con["reasons"])
        if is_original:
            reasons.append("matches_original_ephemeris")

        mean_depth = con["mean_depth"]
        depth_err = con["mean_depth_err"]
        item: dict[str, Any] = {
            "input_period_days": p_in,
            "source": cand["source"],
            "relation": cand["relation"],
            "period_days": p_ref,
            "t0": t0_ref,
            "duration_hours": dur_ref * 24.0,
            "mean_depth_ppm": mean_depth * 1e6 if mean_depth is not None else None,
            "depth_err_ppm": depth_err * 1e6 if depth_err is not None else None,
            "n_transits": con["n_transits"],
            "n_detections": con["n_detections"],
            "detection_fraction": con["detection_fraction"],
            "depth_snr": con["depth_snr"],
            "depth_chi2_red": con["depth_chi2_red"],
            "depth_rms_fraction": con["depth_rms_fraction"],
            "odd_even_sigma": con["odd_even_sigma"],
            "odd_even_fraction": con["odd_even_fraction"],
            "sector_diff": con["sector_diff"],
            "refined_depth_snr": _finite_or_none(ref.get("depth_snr")),
            "checks": con["checks"],
            "original_ephemeris": is_original,
            "off_phase_dip": None,
            "secondary_eclipse": None,
            "original_capture": None,
            "reasons": reasons,
            "passed": False,
        }
        if not is_original and not con["reasons"] and mean_depth is not None and mean_depth > 0:
            off = _off_phase_checks(tb, rb, sb, p_ref, t0_ref, dur_ref, mean_depth)
            item["secondary_eclipse"] = off["secondary"]
            item["off_phase_dip"] = off["off_phase_dip"]
            if off["off_phase_dip"] is not None:
                reasons.append("off_phase_dips")
            if off["unverifiable"]:
                reasons.append("off_phase_unverifiable")
            capture = _capture_fraction(original_detections, p_ref, t0_ref, dur_ref, dur0)
            item["original_capture"] = capture
            if capture is not None and capture["fraction"] < ORIGINAL_CAPTURE_MIN_FRACTION:
                reasons.append("original_dips_unexplained")
            item["passed"] = len(reasons) == 0
        item["reasons"] = reasons
        results.append(item)

    passed = _dedup_passed([item for item in results if item["passed"]])
    rejection_counts = Counter()
    for item in results:
        for reason in item["reasons"]:
            rejection_counts[reason] += 1

    best_failed = None
    failed = [item for item in results if not item["passed"] and item.get("period_days") is not None]
    if failed:
        def failure_key(item: dict[str, Any]) -> tuple[Any, ...]:
            snr = item.get("depth_snr")
            return (len(item["reasons"]), -(snr if snr is not None else -1e9),
                    -(item.get("n_detections") or 0), item.get("period_days") or 0.0)
        best_failed = _compact_candidate(sorted(failed, key=failure_key)[0])

    p0_ratio = (p0 / passed[0]["period_days"]) if passed else None
    var_period = variability["period_days"]
    p0_var_ratio = (p0 / var_period) if (p0 > 0 and var_period > 0) else None
    relation = _relation_to_signal(p0_var_ratio)

    outcome = "unresolved"
    resolution: dict[str, Any] | None = None
    unresolved_reasons: list[str] = []
    if passed:
        outcome = "resolved_period"
        best = passed[0]
        flags = ["secondary_eclipse"] if best["secondary_eclipse"] is not None else []
        resolution = {
            "type": "consistent_ephemeris",
            "period_days": best["period_days"],
            "t0": best["t0"],
            "duration_hours": best["duration_hours"],
            "depth_ppm": best["mean_depth_ppm"],
            "depth_err_ppm": best["depth_err_ppm"],
            "depth_snr": best["depth_snr"],
            "n_transits": best["n_transits"],
            "n_detections": best["n_detections"],
            "detection_fraction": best["detection_fraction"],
            "depth_chi2_red": best["depth_chi2_red"],
            "depth_rms_fraction": best["depth_rms_fraction"],
            "odd_even_sigma": best["odd_even_sigma"],
            "odd_even_fraction": best["odd_even_fraction"],
            "sector_diff": best["sector_diff"],
            "input_period_days": best["input_period_days"],
            "source": best["source"],
            "relation": best["relation"],
            "p0_ratio": p0_ratio,
            "relation_to_signal": _relation_to_signal(p0_ratio),
            "secondary_eclipse": best["secondary_eclipse"],
            "original_capture": best["original_capture"],
            "flags": flags,
            "note": (
                "A period outside the +/-1.5% refinement window has consistent dips across "
                "epochs and sectors. This is a consistent ephemeris, not a confirmed planet; "
                "the original hard flags and label are unchanged."
            ),
        }
    elif variability["passed"]:
        outcome = "resolved_variability"
        resolution = {
            "type": "stellar_variability",
            "period_days": var_period,
            "ls_power": variability["power_at_period"],
            "amplitude_ppm": variability["amplitude_ppm"],
            "global_amplitude_ppm": variability["global_amplitude_ppm"],
            "variation_explained": variability["variation_explained"],
            "phase_scatter_deg": variability["phase_scatter_deg"],
            "n_sectors_with_amplitude": variability["n_sectors_with_amplitude"],
            "n_sectors": variability["n_sectors"],
            "p0_ratio": p0_var_ratio,
            "relation_to_signal": relation,
            "note": (
                "Coherent periodic stellar variability across the cached sectors explains the "
                "signal; no alias or harmonic period produced consistent dips. The stored "
                "transit-like ephemeris is not supported. Not a planet."
            ),
        }
    else:
        unresolved_reasons = ["no_consistent_alias_or_harmonic_period"] + list(variability["fail_reasons"])

    signal_record = {
        "period_days": p0,
        "t0": t0,
        "duration_hours": float(sig.get("duration_hours") or dur0 * 24.0),
        "depth_ppm": _finite_or_none(sig.get("depth_ppm")),
        "depth_err_ppm": _finite_or_none(sig.get("depth_err_ppm")),
        "snr": _finite_or_none(sig.get("snr")),
        "n_transits": int(sig["n_transits"]) if sig.get("n_transits") is not None else None,
        "depth_chi2_red": _finite_or_none(sig.get("depth_chi2_red")),
        "odd_even_sigma": _finite_or_none(sig.get("odd_even_sigma")),
        "odd_even_fraction": _finite_or_none(sig.get("odd_even_fraction")),
        "flags": [str(flag.get("code")) for flag in (rec.get("flags") or []) if flag.get("code")],
        "hard_flags": [str(flag.get("code")) for flag in (rec.get("flags") or [])
                       if flag.get("code") and flag.get("severity") == "hard"],
    }
    variability_public = {k: v for k, v in variability.items() if k not in ("fail_reasons",)}
    variability_public["fail_reasons"] = list(variability["fail_reasons"])
    period_search = {
        "n_bases": len(bases),
        "n_candidates": len(results),
        "n_original_ephemeris": int(sum(1 for item in results if item["original_ephemeris"])),
        "n_passed": len(passed),
        "rejection_counts": dict(sorted(rejection_counts.items(), key=lambda kv: (-kv[1], kv[0]))),
        "resolved_ephemerides": [_compact_candidate(item) for item in passed],
        "best_failed": best_failed,
    }
    return {
        "id": oid,
        "tic": tic,
        "outcome": outcome,
        "label_unchanged": str(rec.get("label")),
        "baseline_days": baseline,
        "n_sectors": len(sectors),
        "sectors": sectors,
        "n_points": int(len(t)),
        "signal": signal_record,
        "variability": variability_public,
        "period_search": period_search,
        "resolution": resolution,
        "unresolved_reasons": unresolved_reasons,
    }


# ---------------------------------------------------------------------------
# Payload, caching and export
# ---------------------------------------------------------------------------

def _settings() -> dict[str, Any]:
    return {
        "target_label": TARGET_LABEL,
        "bin_minutes": BIN_MINUTES,
        "var_bin_minutes": VAR_BIN_MINUTES,
        "ls_pmin_days": LS_PMIN_DAYS,
        "ls_pmax_days": LS_PMAX_DAYS,
        "ls_oversample": LS_OVERSAMPLE,
        "ls_peaks_kept": LS_PEAKS_KEPT,
        "ls_fine_points": LS_FINE_POINTS,
        "harmonics": HARMONICS,
        "var_min_power": VAR_MIN_POWER,
        "var_min_amplitude_ppm": VAR_MIN_AMPLITUDE_PPM,
        "var_min_explained": VAR_MIN_EXPLAINED,
        "var_max_phase_scatter_deg": VAR_MAX_PHASE_SCATTER_DEG,
        "var_min_sector_fraction": VAR_MIN_SECTOR_FRACTION,
        "ratios": [name for _, name in RATIOS],
        "window_alias_periods_days": list(WINDOW_ALIAS_PERIODS_DAYS),
        "window_alias_multipliers": list(WINDOW_ALIAS_MULTIPLIERS),
        "family_dedup_fraction": FAMILY_DEDUP_FRACTION,
        "min_period_days": MIN_PERIOD_DAYS,
        "min_period_duration_factor": MIN_PERIOD_DURATION_FACTOR,
        "max_period_baseline_fraction": MAX_PERIOD_BASELINE_FRACTION,
        "max_duration_period_fraction": MAX_DURATION_PERIOD_FRACTION,
        "min_covered_epochs": MIN_COVERED_EPOCHS,
        "min_detected_epochs": MIN_DETECTED_EPOCHS,
        "min_detected_fraction": MIN_DETECTED_FRACTION,
        "min_depth_snr": MIN_DEPTH_SNR,
        "max_depth_chi2_red": MAX_DEPTH_CHI2_RED,
        "max_depth_rms_fraction": MAX_DEPTH_RMS_FRACTION,
        "max_odd_even_sigma": MAX_ODD_EVEN_SIGMA,
        "max_odd_even_fraction": MAX_ODD_EVEN_FRACTION,
        "max_sector_diff_sigma": MAX_SECTOR_DIFF_SIGMA,
        "max_sector_diff_fraction": MAX_SECTOR_DIFF_FRACTION,
        "off_phase_min_snr": OFF_PHASE_MIN_SNR,
        "off_phase_min_depth_ratio": OFF_PHASE_MIN_DEPTH_RATIO,
        "secondary_min_snr": SECONDARY_MIN_SNR,
        "secondary_min_depth_ratio": SECONDARY_MIN_DEPTH_RATIO,
        "original_detection_snr": ORIGINAL_DETECTION_SNR,
        "original_capture_min_fraction": ORIGINAL_CAPTURE_MIN_FRACTION,
        "original_same_period_fraction": ORIGINAL_SAME_PERIOD_FRACTION,
    }


def _write_payload(payload: dict[str, Any], limit: int | None = None) -> None:
    """Write the payload; limited debugging runs never overwrite canonical files."""
    text = json.dumps(json_clean(payload), indent=1)
    if limit is not None:
        dest = config.RESULTS_DIR / f"aliassearch.limit{int(limit)}.json"
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(text)
        return
    for dest in (_results_path(), _web_path()):
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(text)


def run_aliassearch(limit: int | None = None, force: bool = False) -> dict[str, Any]:
    """Run the alias/harmonic search over all inconsistent signals and export the payload."""
    t_start = time.time()
    vetted_path = _vetted_path()
    if not vetted_path.exists():
        raise FileNotFoundError(f"No vetted results found at {vetted_path}; run `python -m oso vet` first.")
    records_all = json.loads(vetted_path.read_text())
    records_all = [
        r for r in records_all
        if r.get("status", "ok") == "ok" and r.get("tic") is not None and r.get("label") == TARGET_LABEL
    ]
    records_all.sort(key=lambda r: str(r.get("id")))
    if limit is not None:
        records_all = records_all[: int(limit)]

    out_path = _results_path()
    if out_path.exists() and not force and limit is None:
        try:
            cached = json.loads(out_path.read_text())
            cached_stars = cached.get("stars")
            cached_ids = ([str(s.get("id")) for s in cached_stars]
                          if isinstance(cached_stars, list) else [])
            expected_ids = [str(r.get("id")) for r in records_all]
            if (cached.get("method") == METHOD and isinstance(cached_stars, list)
                    and (cached.get("counts") or {}).get("n_stars") == len(records_all)
                    and cached_ids == expected_ids and cached.get("settings") == _settings()):
                web = _web_path()
                try:
                    if not web.exists() or web.read_bytes() != out_path.read_bytes():
                        web.parent.mkdir(parents=True, exist_ok=True)
                        web.write_bytes(out_path.read_bytes())
                except OSError:
                    pass
                log.info("Using existing %s; pass --force to rerun", out_path)
                return cached
        except Exception:
            pass

    workers = _default_workers()
    stars: list[dict[str, Any]] = []
    if records_all:
        log.info("Aliassearch: %d inconsistent signals, %d workers", len(records_all), workers)
        if workers <= 1 or limit == 1 or len(records_all) == 1:
            for i, rec in enumerate(records_all):
                stars.append(_analyze_target(rec))
                log.info("  aliassearch %d/%d stars in %.0f s", i + 1, len(records_all), time.time() - t_start)
        else:
            with ThreadPoolExecutor(max_workers=min(workers, len(records_all))) as pool:
                futures = [pool.submit(_analyze_target, rec) for rec in records_all]
                for i, future in enumerate(futures):
                    stars.append(future.result())
                    if (i + 1) % 5 == 0 or (i + 1) == len(records_all):
                        log.info("  aliassearch %d/%d stars in %.0f s", i + 1, len(records_all),
                                 time.time() - t_start)
    t_search_end = time.time()

    counts_resolution = Counter(star["outcome"] for star in stars)
    relation_counts = Counter(star["variability"]["relation_to_signal"] for star in stars)
    rejection_counts = Counter()
    for star in stars:
        for reason, number in (star["period_search"].get("rejection_counts") or {}).items():
            rejection_counts[reason] += int(number)
    resolved_period_ids = [s["id"] for s in stars if s["outcome"] == "resolved_period"]
    resolved_var_ids = [s["id"] for s in stars if s["outcome"] == "resolved_variability"]
    unresolved_ids = [s["id"] for s in stars if s["outcome"] == "unresolved"]
    resolution_types = Counter(s["resolution"]["type"] for s in stars if s["resolution"])
    sectors_seen = sorted({int(sec) for s in stars for sec in s["sectors"]})
    baselines = [float(s["baseline_days"]) for s in stars]
    n_sectors = int(sum(int(s["n_sectors"]) for s in stars))
    n_cadences = int(sum(int(s["n_points"]) for s in stars))
    n_candidates = int(sum(int(s["period_search"]["n_candidates"]) for s in stars))

    payload: dict[str, Any] = {
        "generated_at": utc_now_iso(),
        "survey_name": getattr(config.DEFAULT_CONFIG, "survey_name", "OpenSpace Observatory TESS FGK survey"),
        "method": METHOD,
        "settings": _settings(),
        "scope": {
            "target_label": TARGET_LABEL,
            "n_stars": len(stars),
            "n_sectors_searched": n_sectors,
            "sectors": sectors_seen,
            "n_cadences": n_cadences,
            "baseline_min_days": min(baselines) if baselines else None,
            "baseline_max_days": max(baselines) if baselines else None,
            "baseline_max_years": (max(baselines) / 365.25) if baselines else None,
            "search_runtime_s": t_search_end - t_start,
            "workers": workers,
        },
        "counts": {
            "n_stars": len(stars),
            "n_sectors_searched": n_sectors,
            "n_cadences": n_cadences,
            "n_candidates_tested": n_candidates,
            "n_original_ephemeris_candidates": int(
                sum(int(s["period_search"]["n_original_ephemeris"]) for s in stars)
            ),
            "n_stars_with_consistent_period": len(resolved_period_ids),
            "n_resolved_period": len(resolved_period_ids),
            "n_resolved_variability": len(resolved_var_ids),
            "n_unresolved": len(unresolved_ids),
            "n_resolved_total": len(resolved_period_ids) + len(resolved_var_ids),
            "resolved_period_ids": resolved_period_ids,
            "resolved_variability_ids": resolved_var_ids,
            "unresolved_ids": unresolved_ids,
            "outcome_counts": dict(sorted(counts_resolution.items())),
            "resolution_by_type": dict(sorted(resolution_types.items())),
            "variability_relation_counts": dict(sorted(relation_counts.items())),
            "candidate_rejection_counts": dict(sorted(rejection_counts.items(), key=lambda kv: (-kv[1], kv[0]))),
        },
        "stars": stars,
        "notes": [
            f"This is a diagnostic stage over the {len(stars)} stars labelled {TARGET_LABEL}; no star label or "
            "candidate classification is changed and no candidate is a confirmed planet.",
            "A resolved_variability outcome means coherent periodic variability explains the light curve and "
            "no alias or harmonic period gave consistent dips; the stored transit-like ephemeris is not supported.",
            "A resolved_period outcome means one alias/harmonic period has consistent dips and captures the "
            "original dips; it still needs full vetting before any planet interpretation.",
        ],
    }
    oso045 = next((s for s in stars if s["id"] == "OSO-045"), None)
    if oso045 is not None:
        var = oso045["variability"]
        if oso045["outcome"] == "resolved_variability":
            payload["notes"].append(
                f"OSO-045 (TIC {oso045['tic']}) is resolved as coherent variability at "
                f"{var['period_days']:.2f} days; its {oso045['signal']['period_days']:.4f}-day BLS signal is "
                f"not supported by coherent dips and no tested alias or harmonic period is consistent."
            )
        else:
            payload["notes"].append(
                f"OSO-045 (TIC {oso045['tic']}) outcome: {oso045['outcome']}."
            )
    _write_payload(payload, limit=limit)
    log.info(
        "Aliassearch finished in %.0f s: %d resolved period, %d resolved variability, %d unresolved",
        time.time() - t_start, len(resolved_period_ids), len(resolved_var_ids), len(unresolved_ids),
    )
    return payload
