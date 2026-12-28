"""Small shared helpers (statistics, sky geometry, JSON hygiene)."""

from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Any, Iterable

import numpy as np

ARCSEC_PER_RAD = 206264.80624709636


def robust_sigma(values: np.ndarray) -> float:
    """Return a MAD-based standard deviation estimate (robust to outliers)."""
    arr = np.asarray(values, dtype=float)
    arr = arr[np.isfinite(arr)]
    if arr.size == 0:
        return float("nan")
    med = float(np.median(arr))
    mad = float(np.median(np.abs(arr - med)))
    sigma = 1.4826 * mad
    if not np.isfinite(sigma) or sigma <= 0:
        sigma = float(np.std(arr))
    return float(sigma)


def weighted_mean(values: Iterable[float], errors: Iterable[float]) -> tuple[float, float]:
    """Inverse-variance weighted mean and its 1-sigma error."""
    val = np.asarray(list(values), dtype=float)
    err = np.asarray(list(errors), dtype=float)
    good = np.isfinite(val) & np.isfinite(err) & (err > 0)
    if not np.any(good):
        return float("nan"), float("nan")
    val, err = val[good], err[good]
    w = 1.0 / (err * err)
    sw = float(np.sum(w))
    mean = float(np.sum(w * val) / sw)
    error = float(math.sqrt(1.0 / sw))
    return mean, error


def angular_separation_arcsec(ra1: float, dec1: float, ra2: Any, dec2: Any) -> np.ndarray:
    """Great-circle separation in arcseconds between one point and arrays of points."""
    ra2_arr = np.atleast_1d(np.asarray(ra2, dtype=float))
    dec2_arr = np.atleast_1d(np.asarray(dec2, dtype=float))
    ra1r, dec1r = math.radians(ra1), math.radians(dec1)
    ra2r = np.radians(ra2_arr)
    dec2r = np.radians(dec2_arr)
    dra = ra2r - ra1r
    ddec = dec2r - dec1r
    a = np.sin(ddec / 2.0) ** 2 + math.cos(dec1r) * np.cos(dec2r) * np.sin(dra / 2.0) ** 2
    a = np.clip(a, 0.0, 1.0)
    return 2.0 * np.arcsin(np.sqrt(a)) * ARCSEC_PER_RAD


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def json_clean(value: Any) -> Any:
    """Recursively convert numpy types and non-finite floats into JSON-safe values."""
    if isinstance(value, dict):
        return {str(k): json_clean(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_clean(v) for v in value]
    if isinstance(value, np.ndarray):
        return [json_clean(v) for v in value.tolist()]
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.floating, float)):
        f = float(value)
        return f if math.isfinite(f) else None
    if isinstance(value, (np.bool_,)):
        return bool(value)
    return value


def to_float(value: Any) -> float | None:
    """Best-effort conversion of a FITS/table value to a finite float or None."""
    if value is None:
        return None
    try:
        f = float(value)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def parse_int(value: Any) -> int | None:
    """Extract the first integer from values like 'TIC 12345' or 12345."""
    if value is None:
        return None
    if isinstance(value, (int, np.integer)):
        return int(value)
    try:
        return int(float(value))
    except (TypeError, ValueError):
        pass
    digits = "".join(ch for ch in str(value) if ch.isdigit())
    return int(digits) if digits else None
