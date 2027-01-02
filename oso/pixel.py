"""Pixel-level difference-imaging check for planet candidates.

For each candidate this module downloads the SPOC 2-minute target pixel files
(TPFs) for the sectors that contain the candidate's transits and asks whether
the light-curve dimming is located on the target star. For every predicted
transit it builds a local difference image: each pixel is detrended with a
linear time term plus the SPOC pointing corrections (POS_CORR1, POS_CORR2),
and the in-transit prediction is subtracted from the observed in-transit mean.
The normalized difference image is fitted with the target PSF, its two spatial
derivatives and a uniform background:

    d(x, y) = A P(x, y) + B dP/dx + C dP/dy + U

A is the fractional dimming at the target (relative to the out-of-transit
aperture flux); (-B/A, -C/A) is the first-order offset of the dimming source
from the target in pixels. Null epochs (same measurement at random times, or
the scatter of individual transits in a sector with at least four transits)
set the uncertainty on A, B and C. Sectors are combined by inverse variance,
with the centroid error inflated when the sector shifts disagree.

The test is a first-pass localisation screen: TESS pixels are 21 arcsec, and
data gaps or systematics can limit the per-sector constraints. It does not
prove that a signal is planetary.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import re
import urllib.parse
import warnings
from collections import Counter
from pathlib import Path
from typing import Any, Callable, Iterable

import numpy as np
from astropy.io import fits

from . import config, payloads
from .catalog import http_get
from .utils import json_clean, to_float, utc_now_iso, weighted_mean

log = logging.getLogger("oso")

_TPF_RE = re.compile(r"^tess\d+-s(\d{4})-(\d{16})-\d+-s_tp\.fits$")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
TPF_CHECKSUM_SUFFIX = ".sha256"

RAW_DIR = config.CACHE_DIR / "pixel" / "raw"

# Window definitions match the light-curve vetting (transit.py): the in-transit
# box is |dt| <= 0.45 D, and the local baseline is 0.65-2.0 D from transit
# centre, clipped to stay clear of neighbouring transits for short periods.
IN_FRAC = 0.45
OUT_IN = 0.65
OUT_OUT = 2.0
MIN_IN = 20
MIN_OUT = 40
N_CONTROLS = 400
CONTROL_EXCLUSION_DURATIONS = 2.5
FIT_MARGIN = 1
DEFAULT_PIXEL_SCALE = 21.0
CLIP_MAD = 4.0

# TESS SPOC quality bit 8 (value 128): "Manual Exclude. The cadence was excluded
# because of an anomaly." These cadences stay out of the fit: they have no
# POS_CORR pointing solution, and an attempted recovery biased the amplitude and
# inflated the errors (see docs/METHODS.md). They are counted in the audit.
QUALITY_MANUAL_EXCLUDE = 128
QUALITY_POLICY = "strict: QUALITY == 0 only"

# Decision thresholds.
DETECTION_SNR_MIN = 3.0
OFF_TARGET_SNR_MIN = 3.0
OFF_TARGET_MIN_PX = 1.0
PARTIAL_COVERAGE_FRAC = 0.8
PARTIAL_FLAG_FRACTION = 0.25
SHIFT_CHI2_WARN = 4.0
TRANSIT_SCATTER_MIN = 4
FORMAL_CLIP_FACTOR = 6.0
OUTLIER_SIGMA = 5.0

METHOD = (
    "SPOC 2-minute target pixel files; per-transit local difference image with "
    "per-pixel linear time + POS_CORR1/2 detrending; PSF + gradients + "
    "background fit for amplitude A and offset (-B/A, -C/A); uncertainty from "
    "random control epochs (few transits) or transit-to-transit scatter (>=4 "
    "transits); inverse-variance sector combination."
)

SINGLE_EVENT_METHOD = (
    "SPOC 2-minute target pixel file; one local difference image at the single-event "
    "epoch with per-pixel linear time + POS_CORR1/2 detrending; PSF + gradients + "
    "background fit for amplitude A and offset (-B/A, -C/A); uncertainty from random "
    "control epochs plus the formal out-of-transit covariance; the same detection, "
    "off-target and coverage rules as the periodic pixel check."
)


# ---------------------------------------------------------------------------
# TPF discovery, download and parsing
# ---------------------------------------------------------------------------

def tpf_s3_url(filename: str) -> str:
    """Build the direct public S3 URL for a TESS SPOC 2-minute TPF filename."""
    m = _TPF_RE.match(filename)
    if not m:
        raise ValueError(f"Not a TESS SPOC 2-minute target pixel filename: {filename}")
    sector, tid = m.group(1), m.group(2)
    return (f"{config.TESS_S3}/tess/public/tid/s{sector}/"
            f"{tid[0:4]}/{tid[4:8]}/{tid[8:12]}/{tid[12:16]}/{filename}")


def _local_tpf(tic: int, sector: int) -> Path | None:
    """Return a cached local TPF for this TIC and sector, if one exists."""
    if not RAW_DIR.exists():
        return None
    tid = f"{int(tic):016d}"
    matches = []
    for path in RAW_DIR.glob("*-s_tp.fits"):
        m = _TPF_RE.match(path.name)
        if m and int(m.group(1)) == int(sector) and m.group(2) == tid:
            matches.append(path)
    return sorted(matches)[-1] if matches else None


def list_tpf_products(tic: int, sector: int, timeout: float = 20.0) -> list[dict[str, Any]]:
    """List available SPOC 2-minute target pixel files for one TIC and sector."""
    tid = f"{int(tic):016d}"
    prefix = (f"tess/public/tid/s{int(sector):04d}/"
              f"{tid[0:4]}/{tid[4:8]}/{tid[8:12]}/{tid[12:16]}/")
    url = f"{config.TESS_S3}/?list-type=2&max-keys=20&prefix={urllib.parse.quote(prefix, safe='/')}"
    try:
        xml = http_get(url, timeout=timeout, retries=2).decode("utf-8", errors="replace")
    except Exception:
        return []
    out = []
    for key in re.findall(r"<Key>([^<]+)</Key>", xml):
        name = key.rsplit("/", 1)[-1]
        m = _TPF_RE.match(name)
        if m and int(m.group(1)) == int(sector) and m.group(2) == tid:
            out.append({"tic": int(tic), "sector": int(sector), "filename": name})
    out.sort(key=lambda r: r["filename"])
    return out


def tpf_checksum_path(path: Path) -> Path:
    """Return the required SHA-256 sidecar path for a cached TPF."""
    path = Path(path)
    return path.with_name(path.name + TPF_CHECKSUM_SUFFIX)


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _write_sidecar_digest(path: Path, digest: str) -> Path:
    sidecar = tpf_checksum_path(path)
    tmp = sidecar.with_name(sidecar.name + ".tmp")
    try:
        tmp.write_text(f"{digest}  {path.name}\n", encoding="utf-8")
        tmp.replace(sidecar)
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
    return sidecar


def write_tpf_checksum(path: Path) -> Path:
    """Hash a cached TPF once and write its SHA-256 sidecar atomically."""
    path = Path(path)
    digest = _sha256_file(path)
    return _write_sidecar_digest(path, digest)


def verify_tpf_checksum(path: Path, *, backfill: bool = True) -> str:
    """Verify a cached TPF on read and backfill a missing sidecar once.

    A sidecar mismatch always fails. If an old cache entry has no sidecar, the
    file is hashed once and its sidecar is written atomically; a read-only cache
    with no sidecar fails clearly without changing any file.
    """
    path = Path(path)
    sidecar = tpf_checksum_path(path)
    if sidecar.exists():
        try:
            parts = sidecar.read_text(encoding="utf-8").split()
        except OSError as exc:
            raise ValueError(f"cached TPF checksum file unreadable for {path.name}: {exc}") from exc
        expected = parts[0].lower() if parts else ""
        if not _SHA256_RE.fullmatch(expected):
            raise ValueError(f"cached TPF checksum file is invalid for {path.name}")
        actual = _sha256_file(path)
        if actual != expected:
            raise ValueError(
                f"cached TPF checksum mismatch for {path.name}: expected {expected}, got {actual}"
            )
        return actual
    actual = _sha256_file(path)
    if not backfill:
        raise ValueError(f"cached TPF {path.name} has no checksum sidecar")
    try:
        _write_sidecar_digest(path, actual)
    except OSError as exc:
        raise ValueError(
            f"cached TPF {path.name} has no checksum sidecar and the cache is read-only or not writable: {exc}"
        ) from exc
    return actual


def backfill_tpf_checksums(directory: Path | str | None = None) -> dict[str, Any]:
    """Read each cached TPF once and create or verify its SHA-256 sidecar."""
    target = Path(directory) if directory is not None else RAW_DIR
    result: dict[str, Any] = {
        "directory": str(target),
        "checked": 0,
        "created": 0,
        "verified": 0,
        "failed": 0,
        "errors": [],
        "ok": True,
    }
    if not target.is_dir():
        result["failed"] = 1
        result["errors"].append({"file": str(target), "error": "TPF cache directory does not exist"})
        result["ok"] = False
        return result
    for path in sorted(target.glob("*-s_tp.fits")):
        result["checked"] += 1
        had_sidecar = tpf_checksum_path(path).exists()
        try:
            verify_tpf_checksum(path, backfill=True)
        except (OSError, ValueError) as exc:
            result["failed"] += 1
            result["errors"].append({"file": path.name, "error": str(exc)})
            continue
        if had_sidecar:
            result["verified"] += 1
        else:
            result["created"] += 1
    result["ok"] = result["failed"] == 0
    return result


def _write_cached_tpf(path: Path, blob: bytes) -> None:
    """Store a downloaded TPF and its SHA-256 sidecar as one cache operation."""
    path.parent.mkdir(parents=True, exist_ok=True)
    sidecar = tpf_checksum_path(path)
    tmp = path.with_name(path.name + ".tmp")
    sidecar_tmp = sidecar.with_name(sidecar.name + ".tmp")
    try:
        tmp.write_bytes(blob)
        digest = hashlib.sha256(blob).hexdigest()
        sidecar_tmp.write_text(f"{digest}  {path.name}\n", encoding="utf-8")
        tmp.replace(path)
        try:
            sidecar_tmp.replace(sidecar)
        except Exception:
            # Never leave a new cache file without its integrity sidecar.
            path.unlink(missing_ok=True)
            raise
    finally:
        tmp.unlink(missing_ok=True)
        sidecar_tmp.unlink(missing_ok=True)


def fetch_tpf(tic: int, sector: int, timeout: float = 180.0) -> Path:
    """Return the local path of the sector TPF, downloading it if needed."""
    local = _local_tpf(tic, sector)
    if local is not None:
        return local
    products = list_tpf_products(tic, sector)
    if not products:
        raise FileNotFoundError(f"no SPOC 2-minute target pixel file for TIC {tic} sector {sector}")
    filename = products[-1]["filename"]
    blob = http_get(tpf_s3_url(filename), timeout=timeout, retries=3)
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    path = RAW_DIR / filename
    _write_cached_tpf(path, blob)
    return path


def _fits_col(data: Any, name: str, n: int, dtype: Any = float) -> np.ndarray:
    try:
        return np.array(data[name], dtype=dtype)
    except (KeyError, ValueError, TypeError):
        return np.zeros(n, dtype=dtype)


def read_tpf(path: Path) -> dict[str, Any]:
    """Read the arrays needed from a SPOC 2-minute target pixel file."""
    path = Path(path)
    verify_tpf_checksum(path)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            with fits.open(path, memmap=True) as hdul:
                if len(hdul) < 2 or hdul[1].data is None:
                    raise ValueError("TPF FITS file has no PIXELS extension")
                data = hdul[1].data
                n = len(data)
                timedel_s = 120.0
                try:
                    td = float(hdul[1].header.get("TIMEDEL"))
                    if np.isfinite(td) and td > 0:
                        timedel_s = td * 86400.0
                except (TypeError, ValueError):
                    pass
                time = _fits_col(data, "TIME", n, float)
                try:
                    flux = np.array(data["FLUX"], dtype=np.float64)
                except (KeyError, ValueError, TypeError) as exc:
                    raise ValueError("TPF PIXELS extension has no FLUX column") from exc
                quality = _fits_col(data, "QUALITY", n, int)
                pos1 = _fits_col(data, "POS_CORR1", n, float)
                pos2 = _fits_col(data, "POS_CORR2", n, float)
                if flux.ndim != 3:
                    raise ValueError(f"TPF FLUX has unexpected shape {flux.shape}")
                ny, nx = int(flux.shape[1]), int(flux.shape[2])
                aperture_mask = np.zeros((ny, nx), dtype=int)
                pixel_scale = DEFAULT_PIXEL_SCALE
                if len(hdul) > 2 and hdul[2].data is not None:
                    arr = np.array(hdul[2].data, dtype=int)
                    if arr.shape == (ny, nx):
                        aperture_mask = arr
                    header = hdul[2].header
                    try:
                        scale = abs(float(header.get("CDELT1"))) * 3600.0
                        if np.isfinite(scale) and 5.0 < scale < 60.0:
                            pixel_scale = scale
                    except (TypeError, ValueError):
                        pass
    except (OSError, EOFError) as exc:
        raise ValueError(
            f"cached TPF {path.name} has a corrupt or truncated FITS header or data: {exc}"
        ) from exc
    aperture = (aperture_mask & 2) != 0
    if not aperture.any():
        aperture = aperture_mask != 0
    if not aperture.any():
        aperture[ny // 2, nx // 2] = True

    finite_time = np.isfinite(time)
    flux_ok = np.isfinite(flux).all(axis=(1, 2))
    flux_ok &= np.nansum(flux[:, aperture], axis=1) > 0
    good = finite_time & flux_ok & (quality == 0) & np.isfinite(pos1) & np.isfinite(pos2)
    if int(good.sum()) < 2 * MIN_OUT + MIN_IN:
        raise ValueError(f"TPF has too few clean cadences ({int(good.sum())})")
    order = np.argsort(time[good], kind="mergesort")
    t = time[good][order]
    keep = np.concatenate(([True], np.diff(t) > 1e-9)) if len(t) > 1 else np.ones(len(t), dtype=bool)
    return {
        "time": t[keep],
        "flux": flux[good][order][keep],
        "pos1": pos1[good][order][keep],
        "pos2": pos2[good][order][keep],
        "aperture": aperture,
        "pixel_scale_arcsec": float(pixel_scale),
        "timedel_s": float(timedel_s),
        "n_clean": int(keep.sum()),
        # Raw finite-time rows for the coverage audit: used cadences, manual
        # exclude, other quality flags, missing pointing, and true gaps.
        "raw_time": time[finite_time],
        "raw_quality": quality[finite_time],
        "raw_flux_ok": flux_ok[finite_time],
    }


# ---------------------------------------------------------------------------
# Difference image and PSF fit
# ---------------------------------------------------------------------------

def _fit_region(ny: int, nx: int) -> np.ndarray:
    """Pixels used for the PSF fit: the stamp without its outer 1-pixel border."""
    region = np.zeros((ny, nx), dtype=bool)
    if ny > 2 * FIT_MARGIN and nx > 2 * FIT_MARGIN:
        region[FIT_MARGIN:ny - FIT_MARGIN, FIT_MARGIN:nx - FIT_MARGIN] = True
    else:
        region[:, :] = True
    return region


def _baseline_half_width(duration: float, period: float | None) -> float:
    """Out-of-transit search half-width: 2 D, clipped at 0.5 P for short periods."""
    max_out = OUT_OUT * duration
    if period is not None and np.isfinite(period) and period > 0:
        max_out = min(max_out, 0.5 * period)
    return max_out


def _epoch_window(t: np.ndarray, tc: float, duration: float, period: float | None) -> tuple[int, int]:
    max_out = _baseline_half_width(duration, period)
    half = max(max_out, IN_FRAC * duration) + 1e-6
    lo = int(np.searchsorted(t, tc - half, side="left"))
    hi = int(np.searchsorted(t, tc + half, side="right"))
    return lo, hi


def _measure_at(
    t: np.ndarray,
    f: np.ndarray,
    aperture: np.ndarray,
    p1: np.ndarray,
    p2: np.ndarray,
    tc: float,
    duration: float,
    region: np.ndarray,
    period: float | None = None,
    min_in: int = MIN_IN,
    min_out: int = MIN_OUT,
) -> dict[str, Any] | None:
    """Build one local difference image and fit the PSF model."""
    dt = t - tc
    adt = np.abs(dt)
    in_m = adt <= IN_FRAC * duration
    max_out = _baseline_half_width(duration, period)
    out_m = (adt >= OUT_IN * duration) & (adt <= max_out)
    if period is not None and np.isfinite(period) and period > 0:
        out_m &= (period - adt) >= OUT_IN * duration
    n_in = int(np.count_nonzero(in_m))
    n_out = int(np.count_nonzero(out_m))
    if n_in < min_in or n_out < min_out:
        return None
    x_in = np.column_stack([np.ones(n_in), dt[in_m], p1[in_m], p2[in_m]])
    x_out = np.column_stack([np.ones(n_out), dt[out_m], p1[out_m], p2[out_m]])
    ny, nx = int(f.shape[1]), int(f.shape[2])
    y_out = f[out_m].reshape(n_out, ny * nx)
    y_in = f[in_m].reshape(n_in, ny * nx)
    try:
        coef = np.linalg.lstsq(x_out, y_out, rcond=None)[0]
    except np.linalg.LinAlgError:
        return None
    if not np.all(np.isfinite(coef)):
        return None
    model_in = (x_in @ coef).reshape(n_in, ny, nx).mean(axis=0)
    observed_in = y_in.mean(axis=0).reshape(ny, nx)
    diff = model_in - observed_in
    oot = np.median(f[out_m], axis=0)
    norm = float(oot[aperture].sum())
    if not np.isfinite(norm) or norm <= 0:
        return None
    image = diff / norm
    template = model_in / norm
    if not np.isfinite(template[region].sum()) or abs(float(template[region].sum())) < 1e-9:
        return None
    gx = np.gradient(template, axis=1)
    gy = np.gradient(template, axis=0)
    design = np.column_stack([
        template[region], gx[region], gy[region], np.ones(int(region.sum())),
    ])
    try:
        fit = np.linalg.lstsq(design, image[region], rcond=None)[0]
    except np.linalg.LinAlgError:
        return None
    if not np.all(np.isfinite(fit)):
        return None
    # Formal covariance of (A, B, C) from the actual out-of-transit residuals
    # and the model extrapolation to the in-transit mean. This captures a bad
    # local baseline at this specific transit (which random controls cannot).
    resid = y_out - x_out @ coef
    dof = max(n_out - x_out.shape[1], 1)
    s2 = np.sum(resid * resid, axis=0) / float(dof)
    xbar = x_in.mean(axis=0)
    leverage = float(xbar @ np.linalg.pinv(x_out.T @ x_out) @ xbar)
    if not np.isfinite(leverage) or leverage < 0:
        leverage = 0.0
    var_d = (s2 * (leverage + 1.0 / n_in)) / (norm * norm)
    pmat = np.linalg.pinv(design)
    var_reg = var_d.reshape(ny, nx)[region]
    cov_formal = np.asarray((pmat * var_reg[None, :]) @ pmat.T, dtype=float)[:3, :3]
    if cov_formal.shape != (3, 3) or not np.all(np.isfinite(cov_formal)):
        cov_formal = np.full((3, 3), np.nan)
    return {
        "A": float(fit[0]), "B": float(fit[1]), "C": float(fit[2]), "U": float(fit[3]),
        "aperture_depth": float(image[aperture].sum()),
        "image": image,
        "var_image": var_d.reshape(ny, nx),
        "n_in": n_in, "n_out": n_out,
        "cov_formal": cov_formal,
    }


def _robust_cov(rows: np.ndarray) -> np.ndarray:
    """Covariance of coefficient rows after clipping 4-MAD outliers per column."""
    rows = np.asarray(rows, dtype=float)
    n = len(rows)
    if n < 3 or rows.ndim != 2 or rows.shape[1] != 3:
        return np.full((3, 3), np.nan)
    med = np.median(rows, axis=0)
    mad = 1.4826 * np.median(np.abs(rows - med), axis=0)
    keep = np.ones(n, dtype=bool)
    for j in range(3):
        if np.isfinite(mad[j]) and mad[j] > 0:
            keep &= np.abs(rows[:, j] - med[j]) <= CLIP_MAD * mad[j]
    sub = rows[keep]
    if len(sub) < max(3, n // 2):
        sub = rows
    cov = np.cov(sub.T, ddof=1)
    if cov.shape != (3, 3) or not np.all(np.isfinite(cov)):
        return np.full((3, 3), np.nan)
    return cov


def _shift_and_errors(coef: np.ndarray, cov: np.ndarray) -> dict[str, float | None]:
    """Source offset (-B/A, -C/A) and delta-method errors from control covariance."""
    out: dict[str, float | None] = {"dx_px": None, "dy_px": None, "dx_err_px": None, "dy_err_px": None}
    if len(coef) != 3 or not np.all(np.isfinite(coef)) or not np.all(np.isfinite(cov)):
        return out
    a, b, c = float(coef[0]), float(coef[1]), float(coef[2])
    if abs(a) < 1e-12:
        return out
    out["dx_px"] = -b / a
    out["dy_px"] = -c / a
    gx = np.array([b / (a * a), -1.0 / a, 0.0])
    gy = np.array([c / (a * a), 0.0, -1.0 / a])
    vx = float(gx @ cov @ gx)
    vy = float(gy @ cov @ gy)
    out["dx_err_px"] = math.sqrt(vx) if np.isfinite(vx) and vx >= 0 else None
    out["dy_err_px"] = math.sqrt(vy) if np.isfinite(vy) and vy >= 0 else None
    return out


# ---------------------------------------------------------------------------
# Per-sector and combined measurements
# ---------------------------------------------------------------------------

def measure_sector(
    tpf: dict[str, Any],
    period: float | None,
    t0: float,
    duration: float,
    sector: int | None = None,
    n_controls: int = N_CONTROLS,
    rng: np.random.Generator | None = None,
    region: np.ndarray | None = None,
) -> dict[str, Any]:
    """Measure predicted transits in one sector, or one epoch when period is None."""
    t = np.asarray(tpf["time"], dtype=float)
    f = np.asarray(tpf["flux"], dtype=float)
    aperture = np.asarray(tpf["aperture"], dtype=bool)
    p1 = np.asarray(tpf["pos1"], dtype=float)
    p2 = np.asarray(tpf["pos2"], dtype=float)
    ny, nx = int(f.shape[1]), int(f.shape[2])
    if region is None:
        region = _fit_region(ny, nx)
    cadence = float(np.median(np.diff(t))) if len(t) > 1 else 120.0 / 86400.0
    if not np.isfinite(cadence) or cadence <= 0:
        cadence = 120.0 / 86400.0
    expected_in = (2.0 * IN_FRAC * duration) / cadence
    pixel_scale = float(tpf.get("pixel_scale_arcsec", DEFAULT_PIXEL_SCALE))
    raw_time = np.asarray(tpf.get("raw_time", []), dtype=float)
    raw_quality = np.asarray(tpf.get("raw_quality", []), dtype=int)
    raw_flux_ok = np.asarray(tpf.get("raw_flux_ok", []), dtype=bool)
    has_raw = len(raw_time) > 0 and len(raw_time) == len(raw_quality) == len(raw_flux_ok)

    epochs = []
    if period is None:
        if t[0] - 0.5 * duration <= t0 <= t[-1] + 0.5 * duration:
            epochs.append((0, float(t0)))
    else:
        k_min = int(math.floor((t[0] - t0) / period)) - 1
        k_max = int(math.ceil((t[-1] - t0) / period)) + 1
        for k in range(k_min, k_max + 1):
            tc = t0 + k * period
            if tc < t[0] - 0.5 * duration or tc > t[-1] + 0.5 * duration:
                continue
            epochs.append((k, tc))
    real_tcs = [tc for _, tc in epochs]
    transits: list[dict[str, Any]] = []
    coef_rows: list[list[float]] = []
    formal_covs: list[np.ndarray] = []
    for k, tc in epochs:
        lo, hi = _epoch_window(t, tc, duration, period)
        if hi - lo < MIN_IN + MIN_OUT:
            continue
        m = _measure_at(
            t[lo:hi], f[lo:hi], aperture, p1[lo:hi], p2[lo:hi], tc, duration, region, period=period,
        )
        if m is None:
            continue
        dx = -m["B"] / m["A"] if abs(m["A"]) > 1e-12 else None
        dy = -m["C"] / m["A"] if abs(m["A"]) > 1e-12 else None
        cf = np.asarray(m["cov_formal"], dtype=float)
        formal_sigma = math.sqrt(float(cf[0, 0])) * 1e6 if np.all(np.isfinite(cf)) and cf[0, 0] > 0 else None
        n_slots = int(round(expected_in))
        n_manual = n_other_q = n_invalid_flux = n_no_pointing = n_missing = 0
        if has_raw:
            raw_in = np.abs(raw_time - tc) <= IN_FRAC * duration
            n_raw_rows = int(np.count_nonzero(raw_in))
            # Inclusive window edges can hold one more cadence than the nominal
            # slot count; take the larger so the audit parts sum to expected.
            n_slots = max(n_slots, n_raw_rows)
            raw_valid = raw_in & raw_flux_ok
            is_manual = (raw_quality & QUALITY_MANUAL_EXCLUDE) != 0
            n_manual = int(np.count_nonzero(raw_valid & is_manual))
            n_other_q = int(np.count_nonzero(raw_valid & (raw_quality != 0) & ~is_manual))
            n_invalid_flux = int(np.count_nonzero(raw_in & ~raw_flux_ok))
            n_q0_valid = int(np.count_nonzero(raw_valid & (raw_quality == 0)))
            n_no_pointing = max(0, n_q0_valid - int(m["n_in"]))
            n_missing = max(0, n_slots - n_raw_rows)
        # Coverage uses the same integer slot count as the audit, so the flag and
        # the reported in_transit totals always agree.
        coverage = float(min(1.0, m["n_in"] / n_slots)) if n_slots > 0 else None
        transits.append({
            "epoch": int(k), "tc": float(tc),
            "n_in": int(m["n_in"]), "n_out": int(m["n_out"]),
            "n_in_expected": n_slots,
            "n_in_used": int(m["n_in"]),
            "n_in_missing": n_missing,
            "n_in_manual_exclude": n_manual,
            "n_in_other_quality": n_other_q,
            "n_in_no_pointing": n_no_pointing,
            "n_in_invalid_flux": n_invalid_flux,
            "in_transit_coverage": coverage,
            "amplitude_ppm": float(m["A"] * 1e6),
            "aperture_depth_ppm": float(m["aperture_depth"] * 1e6),
            "formal_sigma_a_ppm": formal_sigma,
            "dx_px": dx, "dy_px": dy,
        })
        coef_rows.append([m["A"], m["B"], m["C"]])
        formal_covs.append(cf)
    if not transits:
        if not epochs:
            status = "not_covered"
            note = (
                "the event epoch falls outside this sector's TPF coverage"
                if period is None else
                "no predicted transit falls inside this sector's TPF coverage"
            )
        else:
            status = "no_data"
            note = "predicted transit(s) have too few clean in- or out-of-transit cadences (data gaps or quality flags)"
        return {
            "sector": sector, "status": status, "n_transits": 0, "transits": [],
            "n_predicted_transits": len(epochs), "note": note,
        }
    # Drop rare individual transits whose local baseline fit is far noisier than
    # the rest (only when there are enough transits to define a typical value).
    excluded_epochs: list[int] = []
    if len(transits) >= TRANSIT_SCATTER_MIN:
        formal_sigmas = [x["formal_sigma_a_ppm"] for x in transits]
        valid_sigmas = [s for s in formal_sigmas if s is not None and np.isfinite(s)]
        med_sigma = float(np.median(valid_sigmas)) if valid_sigmas else float("nan")
        if np.isfinite(med_sigma) and med_sigma > 0:
            keep_mask = [
                (s is not None and np.isfinite(s) and s <= FORMAL_CLIP_FACTOR * med_sigma)
                for s in formal_sigmas
            ]
            if sum(keep_mask) >= max(3, len(transits) // 2) and not all(keep_mask):
                excluded_epochs = [t["epoch"] for t, kp in zip(transits, keep_mask) if not kp]
                transits = [t for t, kp in zip(transits, keep_mask) if kp]
                coef_rows = [c for c, kp in zip(coef_rows, keep_mask) if kp]
                formal_covs = [c for c, kp in zip(formal_covs, keep_mask) if kp]
    coefs = np.array(coef_rows, dtype=float)
    mean_coef = coefs.mean(axis=0)

    n_used_controls = 0
    if len(transits) >= TRANSIT_SCATTER_MIN:
        calibration = "transit_scatter"
        cov_emp = _robust_cov(coefs) / float(len(transits))
    else:
        calibration = "control_epochs"
        if rng is None:
            rng = np.random.default_rng(20261229)
        controls: list[list[float]] = []
        tries = 0
        max_tries = max(200, int(n_controls) * 50)
        while len(controls) < int(n_controls) and tries < max_tries:
            tries += 1
            control_tc = float(rng.uniform(t[0], t[-1]))
            if any(abs(control_tc - rt) < CONTROL_EXCLUSION_DURATIONS * duration for rt in real_tcs):
                continue
            lo, hi = _epoch_window(t, control_tc, duration, period)
            if hi - lo < MIN_IN + MIN_OUT:
                continue
            mc = _measure_at(
                t[lo:hi], f[lo:hi], aperture, p1[lo:hi], p2[lo:hi],
                control_tc, duration, region, period=period,
            )
            if mc is None:
                continue
            controls.append([mc["A"], mc["B"], mc["C"]])
        n_used_controls = len(controls)
        if n_used_controls < 10:
            return {
                "sector": sector, "status": "error",
                "error": "not enough clean control epochs",
                "n_transits": len(transits), "transits": transits,
                "n_controls": n_used_controls,
            }
        cov_emp = _robust_cov(np.array(controls, dtype=float))

    cov_formal_mean = np.zeros((3, 3), dtype=float)
    for cf in formal_covs:
        if np.all(np.isfinite(cf)):
            cov_formal_mean += cf
        else:
            cov_formal_mean = np.full((3, 3), np.nan)
            break
    cov_formal_mean = cov_formal_mean / float(len(formal_covs) ** 2)
    emp_ok = np.all(np.isfinite(cov_emp))
    formal_ok = np.all(np.isfinite(cov_formal_mean))
    if emp_ok and formal_ok:
        cov = cov_emp + cov_formal_mean
    elif emp_ok:
        cov = cov_emp
    elif formal_ok:
        cov = cov_formal_mean
    else:
        cov = np.full((3, 3), np.nan)

    mean_a = float(mean_coef[0])
    sigma_a = math.sqrt(float(cov[0, 0])) if np.all(np.isfinite(cov)) and cov[0, 0] > 0 else float("nan")
    sigma_formal = math.sqrt(float(cov_formal_mean[0, 0])) if formal_ok and cov_formal_mean[0, 0] > 0 else float("nan")
    shift = _shift_and_errors(mean_coef, cov)
    dx, dy = shift["dx_px"], shift["dy_px"]
    offset_px = math.hypot(dx, dy) if dx is not None and dy is not None else None
    coverages = [x["in_transit_coverage"] for x in transits if x["in_transit_coverage"] is not None]
    n_partial = int(sum(1 for c in coverages if c < PARTIAL_COVERAGE_FRAC))
    partial_fraction = float(n_partial / len(coverages)) if coverages else None

    def _total(key: str) -> int:
        return int(sum(int(x.get(key) or 0) for x in transits))

    total_expected = _total("n_in_expected")
    total_used = _total("n_in_used")
    return {
        "sector": sector,
        "status": "ok",
        "calibration": calibration,
        "quality_policy": QUALITY_POLICY,
        "in_transit_expected": total_expected,
        "in_transit_used": total_used,
        "in_transit_coverage": float(total_used / total_expected) if total_expected > 0 else None,
        "in_transit_missing": _total("n_in_missing"),
        "in_transit_manual_exclude": _total("n_in_manual_exclude"),
        "in_transit_other_quality": _total("n_in_other_quality"),
        "in_transit_no_pointing": _total("n_in_no_pointing"),
        "in_transit_invalid_flux": _total("n_in_invalid_flux"),
        "n_transits": len(transits),
        "n_predicted_transits": len(epochs),
        "n_controls": n_used_controls,
        "n_excluded_transits": len(excluded_epochs),
        "excluded_epochs": excluded_epochs,
        "amplitude_ppm": float(mean_a * 1e6),
        "amplitude_err_ppm": float(sigma_a * 1e6) if np.isfinite(sigma_a) else None,
        "formal_amplitude_err_ppm": float(sigma_formal * 1e6) if np.isfinite(sigma_formal) else None,
        "amplitude_snr": float(mean_a / sigma_a) if np.isfinite(sigma_a) and sigma_a > 0 else None,
        "aperture_depth_ppm": float(np.mean([x["aperture_depth_ppm"] for x in transits])),
        "dx_px": dx, "dx_err_px": shift["dx_err_px"],
        "dy_px": dy, "dy_err_px": shift["dy_err_px"],
        "offset_px": offset_px,
        "offset_arcsec": float(offset_px * pixel_scale) if offset_px is not None else None,
        "pixel_scale_arcsec": pixel_scale,
        "min_in_transit_coverage": float(min(coverages)) if coverages else None,
        "median_in_transit_coverage": float(np.median(coverages)) if coverages else None,
        "n_partial_transits": n_partial,
        "partial_fraction": partial_fraction,
        "partial_coverage": bool(partial_fraction is not None and partial_fraction >= PARTIAL_FLAG_FRACTION),
        "transits": transits,
    }


def _combine_axis(values: list[Any], errors: list[Any]) -> dict[str, float | None]:
    """Inverse-variance mean, with a Birge-ratio error inflation if the inputs disagree."""
    vals: list[float] = []
    errs: list[float] = []
    for v, e in zip(values, errors):
        if v is None or e is None:
            continue
        fv, fe = float(v), float(e)
        if np.isfinite(fv) and np.isfinite(fe) and fe > 0:
            vals.append(fv)
            errs.append(fe)
    if not vals:
        return {"value": None, "err": None, "chi2_red": None}
    mean, err = weighted_mean(vals, errs)
    if not np.isfinite(mean) or not np.isfinite(err):
        return {"value": None, "err": None, "chi2_red": None}
    chi2_red = None
    if len(vals) >= 2:
        chi2 = float(sum(((v - mean) / e) ** 2 for v, e in zip(vals, errs)))
        chi2_red = chi2 / float(len(vals) - 1)
        if np.isfinite(chi2_red) and chi2_red > 1.0:
            err *= math.sqrt(chi2_red)
    return {"value": float(mean), "err": float(err), "chi2_red": chi2_red}


def _screen_sector_outliers(
    sectors: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Drop a sector whose amplitude disagrees strongly with the other sectors."""
    keep = [
        s for s in sectors
        if s.get("amplitude_ppm") is not None and s.get("amplitude_err_ppm") is not None
    ]
    dropped: list[dict[str, Any]] = []
    while len(keep) >= 2:
        vals = np.array([float(s["amplitude_ppm"]) for s in keep])
        errs = np.array([float(s["amplitude_err_ppm"]) for s in keep])
        valid = np.isfinite(vals) & np.isfinite(errs) & (errs > 0)
        if int(valid.sum()) < 2:
            break
        best_j = None
        best_sigma = 0.0
        best_diff = 0.0
        for j in range(len(keep)):
            if not valid[j]:
                continue
            other = valid.copy()
            other[j] = False
            if not np.any(other):
                continue
            ov, oe = vals[other], errs[other]
            w = 1.0 / (oe * oe)
            omean = float(np.sum(w * ov) / np.sum(w))
            oerr = math.sqrt(1.0 / float(np.sum(w)))
            sigma = abs(vals[j] - omean) / math.sqrt(errs[j] ** 2 + oerr * oerr)
            if sigma > best_sigma:
                best_sigma, best_j, best_diff = sigma, j, float(vals[j] - omean)
        if best_j is None or best_sigma < OUTLIER_SIGMA:
            break
        if len(keep) == 2:
            e0, e1 = float(errs[0]), float(errs[1])
            # With two sectors, drop the less precise one only when it is much
            # less precise; otherwise keep both and let the Birge factor act.
            if max(e0, e1) < 3.0 * min(e0, e1):
                break
            best_j = 0 if e0 > e1 else 1
            best_diff = float(vals[best_j] - vals[1 - best_j])
        dropped.append({
            "sector": keep[best_j].get("sector"),
            "amplitude_ppm": float(vals[best_j]),
            "amplitude_err_ppm": float(errs[best_j]),
            "tension_sigma": float(best_sigma),
            "detail": (f"sector {keep[best_j].get('sector')} amplitude "
                       f"{vals[best_j]:.0f} +/- {errs[best_j]:.0f} ppm differs from the other "
                       f"sector(s) by {best_diff:.0f} ppm ({best_sigma:.1f} sigma); excluded "
                       "from the combination"),
        })
        keep.pop(best_j)
    return keep, dropped


def combine_sector_results(sectors: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """Combine per-sector amplitudes and centroid offsets and assign a verdict."""
    sectors = list(sectors)
    ok_all = [s for s in sectors if s.get("status") == "ok"]
    ok, dropped = _screen_sector_outliers(ok_all)
    flags: list[dict[str, Any]] = []
    for d in dropped:
        flags.append({
            "code": "sector_outlier_excluded", "severity": "warning",
            "sector": d.get("sector"), "detail": d.get("detail"),
        })
    amp = _combine_axis([s.get("amplitude_ppm") for s in ok], [s.get("amplitude_err_ppm") for s in ok])
    dx = _combine_axis([s.get("dx_px") for s in ok], [s.get("dx_err_px") for s in ok])
    dy = _combine_axis([s.get("dy_px") for s in ok], [s.get("dy_err_px") for s in ok])

    amp_snr = (amp["value"] / amp["err"]) if amp["value"] is not None and amp["err"] else None

    offset_px = offset_err_px = offset_snr = None
    if dx["value"] is not None and dy["value"] is not None:
        offset_px = math.hypot(dx["value"], dy["value"])
        if dx["err"] is not None and dy["err"] is not None:
            if offset_px > 0:
                offset_err_px = math.sqrt(
                    (dx["value"] * dx["err"]) ** 2 + (dy["value"] * dy["err"]) ** 2
                ) / offset_px
            else:
                offset_err_px = math.hypot(dx["err"], dy["err"])
            if offset_err_px > 0:
                offset_snr = offset_px / offset_err_px

    scale_vals = [float(s.get("pixel_scale_arcsec", DEFAULT_PIXEL_SCALE)) for s in ok]
    pixel_scale = float(np.mean(scale_vals)) if scale_vals else DEFAULT_PIXEL_SCALE

    for s in ok:
        if not s.get("partial_coverage"):
            continue
        transits = s.get("transits") or []
        if not transits:
            continue
        worst = min(transits, key=lambda tr: tr.get("in_transit_coverage") if tr.get("in_transit_coverage") is not None else 1.0)
        cov = worst.get("in_transit_coverage")
        cov_txt = f"{cov * 100:.1f}% of expected" if cov is not None else "incomplete"
        if len(transits) > 1:
            n_partial = int(s.get("n_partial_transits") or 0)
            detail = (f"sector {s.get('sector')}: {n_partial} of {len(transits)} transits have "
                      f"under {PARTIAL_COVERAGE_FRAC * 100:.0f}% in-transit coverage; minimum "
                      f"{cov_txt} (epoch {worst.get('epoch')})")
        else:
            detail = (f"sector {s.get('sector')}, epoch {worst.get('epoch')}: "
                      f"{worst.get('n_in')} in-transit cadences ({cov_txt}); data gap or "
                      "quality flags during the transit")
        flags.append({
            "code": "partial_transit_coverage", "severity": "warning",
            "sector": s.get("sector"), "detail": detail,
        })
    chi2_reds = [c for c in (dx.get("chi2_red"), dy.get("chi2_red")) if c is not None]
    if chi2_reds and max(chi2_reds) > SHIFT_CHI2_WARN:
        dx_chi, dy_chi = dx.get("chi2_red"), dy.get("chi2_red")
        chi_txt = (
            (f"dx={dx_chi:.2f}" if isinstance(dx_chi, (int, float)) else "dx=n/a") + ", "
            + (f"dy={dy_chi:.2f}" if isinstance(dy_chi, (int, float)) else "dy=n/a")
        )
        flags.append({
            "code": "sector_shift_inconsistent", "severity": "warning",
            "detail": (f"per-sector centroid shifts disagree beyond their errors "
                       f"(reduced chi2 {chi_txt}); "
                       "the combined centroid error was inflated by sqrt(reduced chi2)"),
        })
    if amp_snr is not None and amp_snr < DETECTION_SNR_MIN:
        flags.append({
            "code": "low_pixel_snr", "severity": "warning",
            "detail": f"pixel-level dimming SNR is {amp_snr:.1f} (< {DETECTION_SNR_MIN:.1f})",
        })

    if not ok or amp["value"] is None:
        verdict = "no_data"
        flags.append({
            "code": "no_pixel_data", "severity": "warning",
            "detail": "no TPF sector produced a usable difference-image measurement",
        })
    elif amp_snr is None or amp_snr < DETECTION_SNR_MIN:
        verdict = "inconclusive"
    elif offset_px is None or offset_err_px is None:
        verdict = "inconclusive"
        flags.append({
            "code": "centroid_unconstrained", "severity": "warning",
            "detail": "the amplitude is detected but the centroid could not be constrained",
        })
    elif offset_px >= OFF_TARGET_MIN_PX and offset_snr is not None and offset_snr >= OFF_TARGET_SNR_MIN:
        verdict = "off_target"
        flags.append({
            "code": "off_target_dimming", "severity": "warning",
            "detail": (f"dimming source is offset by {offset_px:.2f} +/- {offset_err_px:.2f} px "
                       f"({offset_px * pixel_scale:.1f} arcsec) from the target "
                       f"({offset_snr:.1f} sigma)"),
        })
    else:
        verdict = "on_target"

    def _sector_total(key: str) -> int:
        return int(sum(int(s.get(key) or 0) for s in ok))

    in_expected = _sector_total("in_transit_expected")
    in_used = _sector_total("in_transit_used")
    in_transit = {
        "expected": in_expected,
        "used": in_used,
        "coverage": float(in_used / in_expected) if in_expected > 0 else None,
        "missing_data_gap": _sector_total("in_transit_missing"),
        "manual_exclude": _sector_total("in_transit_manual_exclude"),
        "other_quality": _sector_total("in_transit_other_quality"),
        "no_pointing": _sector_total("in_transit_no_pointing"),
        "invalid_flux": _sector_total("in_transit_invalid_flux"),
    }

    return {
        "verdict": verdict,
        "amplitude_ppm": amp["value"],
        "amplitude_err_ppm": amp["err"],
        "amplitude_snr": amp_snr,
        "dx_px": dx["value"], "dx_err_px": dx["err"],
        "dy_px": dy["value"], "dy_err_px": dy["err"],
        "offset_px": offset_px,
        "offset_err_px": offset_err_px,
        "offset_arcsec": float(offset_px * pixel_scale) if offset_px is not None else None,
        "offset_err_arcsec": float(offset_err_px * pixel_scale) if offset_err_px is not None else None,
        "offset_snr": offset_snr,
        "pixel_scale_arcsec": pixel_scale,
        "n_sectors": len(ok),
        "n_sectors_used": len(sectors),
        "n_sectors_not_covered": int(sum(1 for s in sectors if s.get("status") == "not_covered")),
        "n_sectors_no_data": int(sum(1 for s in sectors if s.get("status") == "no_data")),
        "n_sectors_error": int(sum(1 for s in sectors if s.get("status") == "error")),
        "excluded_sectors": [d.get("sector") for d in dropped],
        "n_transits": int(sum(int(s.get("n_transits") or 0) for s in ok)),
        "quality_policy": QUALITY_POLICY,
        "in_transit": in_transit,
        "flags": flags,
        "thresholds": {
            "detection_snr_min": DETECTION_SNR_MIN,
            "off_target_snr_min": OFF_TARGET_SNR_MIN,
            "off_target_min_px": OFF_TARGET_MIN_PX,
        },
    }


def _check_sector(
    tic: int, sec: int, measure: Callable[[dict[str, Any]], dict[str, Any]],
) -> dict[str, Any]:
    """Fetch/read one sector TPF, run measure(tpf), and tag source or error info."""
    tpf_source = "cache" if _local_tpf(tic, sec) is not None else "download"
    tpf_path: Path | None = None
    tpf_read = False
    try:
        tpf_path = fetch_tpf(tic, sec)
        tpf = read_tpf(tpf_path)
        tpf_read = True
        sec_res = measure(tpf)
        sec_res["tpf_file"] = tpf_path.name
        sec_res["tpf_source"] = tpf_source
    except Exception as exc:
        # A missing, unreadable or failed TPF counts as unavailable, not as a
        # cache hit, even if a corrupt local file existed.
        sec_res = {
            "sector": sec, "status": "error", "error": str(exc),
            "n_transits": 0, "transits": [],
            "tpf_file": tpf_path.name if tpf_path is not None else None,
            "tpf_source": tpf_source if tpf_read else "error",
        }
    return sec_res


def _combine_checked_sectors(out: dict[str, Any]) -> dict[str, Any]:
    out.update(combine_sector_results(out["sectors"]))
    errors = [s for s in out["sectors"] if s.get("status") == "error"]
    out["sector_errors"] = [
        {"sector": s.get("sector"), "error": s.get("error")} for s in errors
    ]
    if any(s.get("status") == "ok" for s in out["sectors"]):
        out["status"] = "ok"
    elif errors and len(errors) == len(out["sectors"]):
        out["status"] = "error"
        messages = [str(e.get("error")) for e in errors if e.get("error")]
        out["error"] = "; ".join(dict.fromkeys(messages)) or "TPF read failed"
    else:
        out["status"] = "no_data"
    return out


def check_single_event(rec: dict[str, Any], n_controls: int = N_CONTROLS) -> dict[str, Any]:
    """Run the pixel-level difference-image check for one single-transit event."""
    tic_val = rec.get("tic")
    try:
        tic = int(tic_val) if tic_val is not None else None
    except (TypeError, ValueError):
        tic = None
    tc = to_float(rec.get("tc_btjd"))
    dur_h = to_float(rec.get("duration_hours"))
    t14_days = to_float(rec.get("t14_days"))
    if dur_h is None and t14_days is not None:
        dur_h = t14_days * 24.0
    if t14_days is None and dur_h is not None:
        t14_days = dur_h / 24.0
    sec_val = rec.get("sector")
    try:
        sector = int(sec_val) if sec_val is not None else None
    except (TypeError, ValueError):
        sector = None
    out: dict[str, Any] = {
        "id": rec.get("id"), "tic": tic, "star_label": rec.get("star_label"),
        "sector": sector, "tc_btjd": tc,
        "t14_days": t14_days, "duration_hours": dur_h,
        "sectors_used": [sector] if sector is not None else [],
        "single_event": True, "sectors": [],
    }
    if tic is None or tc is None or dur_h is None or dur_h <= 0 or sector is None:
        out.update(combine_sector_results([]))
        out["status"] = "error"
        out["error"] = "single-event record is missing a valid tic, epoch, duration or sector"
        out["sector_errors"] = []
        return out
    duration = dur_h / 24.0

    def measure(tpf: dict[str, Any]) -> dict[str, Any]:
        rng = np.random.default_rng(20261229 + 97 * tic + 13 * sector)
        return measure_sector(
            tpf, None, tc, duration, sector=sector, n_controls=n_controls, rng=rng,
        )

    out["sectors"].append(_check_sector(tic, sector, measure))
    return _combine_checked_sectors(out)


def check_candidate(rec: dict[str, Any], n_controls: int = N_CONTROLS) -> dict[str, Any]:
    """Run the pixel-level check for one candidate record."""
    tic = int(rec.get("tic"))
    sig = rec.get("signal") or {}
    period = to_float(sig.get("period_days"))
    t0 = to_float(sig.get("t0"))
    dur_h = to_float(sig.get("duration_hours"))
    sectors_used: list[int] = []
    for s in rec.get("sectors_used") or []:
        try:
            si = int(s)
        except (TypeError, ValueError):
            continue
        if si not in sectors_used:
            sectors_used.append(si)
    sectors_used.sort()
    out: dict[str, Any] = {
        "id": rec.get("id"), "tic": tic, "label": rec.get("label"),
        "confidence": rec.get("confidence"),
        "period_days": period, "t0_btjd": t0, "duration_hours": dur_h,
        "sectors_used": sectors_used, "sectors": [],
    }
    if period is None or t0 is None or dur_h is None or period <= 0 or dur_h <= 0:
        out.update(combine_sector_results([]))
        out["status"] = "error"
        out["error"] = "candidate record is missing a valid ephemeris"
        return out
    duration = dur_h / 24.0
    for sec in sectors_used:
        def measure(tpf: dict[str, Any], sec: int = sec) -> dict[str, Any]:
            rng = np.random.default_rng(20261229 + 97 * tic + 13 * sec)
            return measure_sector(
                tpf, period, t0, duration, sector=sec, n_controls=n_controls, rng=rng,
            )

        out["sectors"].append(_check_sector(tic, sec, measure))
    return _combine_checked_sectors(out)


# ---------------------------------------------------------------------------
# Batch run and export
# ---------------------------------------------------------------------------

def _cache_dir_label() -> str:
    """Cache directory path for display (relative to the project when possible)."""
    try:
        return RAW_DIR.resolve().relative_to(config.ROOT.resolve()).as_posix()
    except Exception:
        return str(RAW_DIR)


def _count_cached_tpfs() -> int:
    if not RAW_DIR.exists():
        return 0
    return int(sum(1 for path in RAW_DIR.glob("*-s_tp.fits") if _TPF_RE.match(path.name)))


def _filter_records(
    records: list[dict[str, Any]], ids: str | Iterable[str] | None, limit: int | None,
) -> list[dict[str, Any]]:
    if isinstance(ids, str):
        wanted = {x.strip() for x in ids.split(",") if x.strip()}
    elif ids is not None:
        wanted = {str(x) for x in ids}
    else:
        wanted = None
    if wanted is not None:
        records = [r for r in records if r.get("id") in wanted]
    if limit is not None:
        records = records[: max(0, int(limit))]
    return records


def _load_merged_pixel_results(out_path: Path, force: bool) -> dict[str, dict[str, Any]]:
    merged: dict[str, dict[str, Any]] = {}
    if not force and out_path.exists():
        try:
            old = json.loads(out_path.read_text())
            for c in old.get("candidates") or []:
                if isinstance(c, dict) and c.get("id"):
                    merged[str(c["id"])] = c
        except Exception:
            merged = {}
    return merged


def _build_pixel_payload(
    survey_name: Any, method: str, cands: list[dict[str, Any]],
) -> dict[str, Any]:
    counts = Counter(c.get("verdict") or "no_data" for c in cands)
    sectors_all = [
        s for c in cands for s in (c.get("sectors") or []) if isinstance(s, dict)
    ]
    cache_info = {
        "tpf_dir": _cache_dir_label(),
        "tpfs_from_cache": int(sum(1 for s in sectors_all if s.get("tpf_source") == "cache")),
        "tpfs_downloaded": int(sum(1 for s in sectors_all if s.get("tpf_source") == "download")),
        "tpfs_unavailable": int(sum(1 for s in sectors_all if s.get("tpf_source") not in ("cache", "download"))),
        "tpfs_cached_total": _count_cached_tpfs(),
    }
    return {
        "generated_at": utc_now_iso(),
        "survey_name": survey_name,
        "method": method,
        "nominal_pixel_scale_arcsec": DEFAULT_PIXEL_SCALE,
        "quality_policy": QUALITY_POLICY,
        "cache": cache_info,
        "thresholds": {
            "detection_snr_min": DETECTION_SNR_MIN,
            "off_target_snr_min": OFF_TARGET_SNR_MIN,
            "off_target_min_px": OFF_TARGET_MIN_PX,
            "partial_coverage_fraction": PARTIAL_COVERAGE_FRAC,
            "in_frac": IN_FRAC,
            "out_in": OUT_IN,
            "out_out": OUT_OUT,
        },
        "counts": {
            "checked": len(cands),
            "on_target": int(counts.get("on_target", 0)),
            "off_target": int(counts.get("off_target", 0)),
            "inconclusive": int(counts.get("inconclusive", 0)),
            "no_data": int(counts.get("no_data", 0)),
        },
        "candidates": cands,
    }


def _write_pixel_payload(out_payload: dict[str, Any], filename: str) -> None:
    text = json.dumps(json_clean(out_payload), indent=1)
    payloads.write_pair_atomic(config.RESULTS_DIR / filename, config.WEB_DATA_DIR / filename, text)


def _read_candidates() -> dict[str, Any]:
    path = config.RESULTS_DIR / "candidates.json"
    if not path.exists():
        raise FileNotFoundError("No candidate results found. Run `python -m oso report` first.")
    payload = json.loads(path.read_text())
    if isinstance(payload, dict):
        return payload
    return {"candidates": payload}


def run_pixel_checks(
    ids: str | Iterable[str] | None = None,
    limit: int | None = None,
    force: bool = False,
    n_controls: int = N_CONTROLS,
) -> dict[str, Any]:
    """Check the planet candidates and write results/pixel_check.json and the web copy."""
    payload = _read_candidates()
    records = payload.get("candidates") or []
    selected = [
        r for r in records
        if isinstance(r, dict) and r.get("label") == "planet_candidate" and r.get("status") == "ok"
    ]
    selected = _filter_records(selected, ids, limit)
    if not selected:
        raise ValueError("no matching planet candidates to check")
    out_path = config.RESULTS_DIR / "pixel_check.json"
    merged = _load_merged_pixel_results(out_path, force)
    for rec in selected:
        result = check_candidate(rec, n_controls=n_controls)
        merged[str(result.get("id"))] = result
        amp = result.get("amplitude_ppm")
        err = result.get("amplitude_err_ppm")
        off = result.get("offset_px")
        log.info(
            "Pixel check %s (TIC %s): %s; amplitude %s ppm, offset %s px",
            result.get("id"), result.get("tic"), result.get("verdict"),
            f"{amp:.0f} +/- {err:.0f}" if amp is not None and err is not None else "n/a",
            f"{off:.2f}" if off is not None else "n/a",
        )
    cands = sorted(merged.values(), key=lambda c: str(c.get("id") or ""))
    out_payload = _build_pixel_payload(payload.get("survey_name"), METHOD, cands)
    _write_pixel_payload(out_payload, "pixel_check.json")
    return out_payload


def _read_longsearch() -> dict[str, Any]:
    path = config.RESULTS_DIR / "longsearch.json"
    if not path.exists():
        raise FileNotFoundError(
            "No long-search results found. Run `python -m oso longsearch` first."
        )
    payload = json.loads(path.read_text())
    if isinstance(payload, dict):
        return payload
    return {"single_transit_candidates": payload}


def run_single_event_pixel_checks(
    ids: str | Iterable[str] | None = None,
    limit: int | None = None,
    force: bool = False,
    n_controls: int = N_CONTROLS,
) -> dict[str, Any]:
    """Check single-transit candidates and write results/single_event_pixel.json."""
    payload = _read_longsearch()
    records = [
        r for r in (payload.get("single_transit_candidates") or [])
        if isinstance(r, dict) and r.get("id")
    ]
    records = _filter_records(records, ids, limit)
    if not records:
        raise ValueError("no matching single-transit candidates to check")
    out_path = config.RESULTS_DIR / "single_event_pixel.json"
    merged = _load_merged_pixel_results(out_path, force)
    for rec in records:
        result = check_single_event(rec, n_controls=n_controls)
        if result.get("status") == "error":
            detail = result.get("error") or "TPF check failed"
            raise RuntimeError(
                f"single-event pixel check failed for {result.get('id') or rec.get('id')}: {detail}"
            )
        merged[str(result.get("id"))] = result
        amp = result.get("amplitude_ppm")
        err = result.get("amplitude_err_ppm")
        off = result.get("offset_px")
        log.info(
            "Single-event pixel check %s (TIC %s, Sector %s): %s; amplitude %s ppm, offset %s px",
            result.get("id"), result.get("tic"), result.get("sector"),
            result.get("verdict"),
            f"{amp:.0f} +/- {err:.0f}" if amp is not None and err is not None else "n/a",
            f"{off:.2f}" if off is not None else "n/a",
        )
    cands = sorted(merged.values(), key=lambda c: str(c.get("id") or ""))
    out_payload = _build_pixel_payload(payload.get("survey_name"), SINGLE_EVENT_METHOD, cands)
    _write_pixel_payload(out_payload, "single_event_pixel.json")
    return out_payload
