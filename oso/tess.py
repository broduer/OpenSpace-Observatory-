"""TESS light-curve access, cleaning and detrending.

SPOC 2-minute light curves are fetched directly from the public MAST S3 bucket
(``stpubdata``), which mirrors the MAST download service and avoids the slow
MAST API for bulk work. TIC stellar parameters come from the primary FITS
header; a small HTTP Range request fetches that header without the light
curve.
"""

from __future__ import annotations

import io
import json
import math
import re
import urllib.parse
import warnings
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Iterable

import numpy as np
from astropy.io import fits
from scipy.signal import savgol_filter

from . import config, tpf_cache
from .catalog import http_get
from .utils import robust_sigma, to_float

_FILENAME_RE = re.compile(r"^tess\d+-s(\d{4})-(\d{16})-\d+-s_lc\.fits$")

_HEADER_FLOAT_KEYS = (
    "TEFF", "LOGG", "RADIUS", "MH", "TESSMAG", "RA_OBJ", "DEC_OBJ", "PMRA", "PMDEC",
    "TSTART", "TSTOP", "CROWDSAP", "FLFRCSAP", "TESSBAND",
)


def s3_url_for(filename: str) -> str:
    """Build the direct public S3 URL for a TESS SPOC light-curve filename."""
    m = _FILENAME_RE.match(filename)
    if not m:
        raise ValueError(f"Not a TESS SPOC 2-minute light-curve filename: {filename}")
    sector, tid = m.group(1), m.group(2)
    return (f"{config.TESS_S3}/tess/public/tid/s{sector}/"
            f"{tid[0:4]}/{tid[4:8]}/{tid[8:12]}/{tid[12:16]}/{filename}")


def _extract_meta(header: Any) -> dict[str, Any]:
    meta: dict[str, Any] = {
        "tic": int(header.get("TICID")) if header.get("TICID") is not None else None,
        "sector": int(header.get("SECTOR")) if header.get("SECTOR") is not None else None,
        "camera": int(header.get("CAMERA")) if header.get("CAMERA") is not None else None,
        "ccd": int(header.get("CCD")) if header.get("CCD") is not None else None,
    }
    for key in _HEADER_FLOAT_KEYS:
        meta[key.lower()] = to_float(header.get(key))
    return meta


def fetch_primary_header(url: str, timeout: float = 25.0) -> dict[str, Any] | None:
    """Fetch only the FITS primary header (first 5760 bytes) via HTTP Range."""
    try:
        blob = http_get(url, timeout=timeout, retries=2, headers={"Range": "bytes=0-5759"})
    except Exception:
        return None
    if len(blob) < 2880:
        return None
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            with fits.open(io.BytesIO(blob), ignore_missing_end=True) as hdul:
                return _extract_meta(hdul[0].header)
    except Exception:
        return None


def _fits_array(data: Any, name: str, length: int | None = None) -> np.ndarray:
    try:
        col = data[name]
    except (KeyError, ValueError):
        if length is None:
            raise
        return np.full(length, np.nan)
    arr = np.array(col, dtype=float, copy=True)
    return arr


def read_lc_blob(blob: bytes) -> dict[str, Any]:
    """Parse a SPOC light-curve FITS blob into native numpy arrays and metadata."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        with fits.open(io.BytesIO(blob), memmap=False) as hdul:
            primary = hdul[0].header
            data = hdul[1].data
            n = len(data)
            time = _fits_array(data, "TIME", n)
            flux = _fits_array(data, "PDCSAP_FLUX", n)
            flux_err = _fits_array(data, "PDCSAP_FLUX_ERR", n)
            quality = _fits_array(data, "QUALITY", n)
            cent1 = _fits_array(data, "MOM_CENTR1", n)
            cent2 = _fits_array(data, "MOM_CENTR2", n)
            meta = _extract_meta(primary)
    return {
        "time": time, "flux": flux, "flux_err": flux_err, "quality": quality,
        "cent1": cent1, "cent2": cent2, "meta": meta, "n_raw": int(n),
    }


def clean_lc(lc: dict[str, Any], min_clean_points: int = 100) -> dict[str, Any] | None:
    """Apply SPOC quality flags, normalize flux, and clip clear outliers.

    Positive outliers (flares, cosmic rays) above 6 robust sigma are removed.
    Catastrophic negative points (more than an 80% drop, likely bad cadences)
    are removed, while genuine deep eclipses are kept for the variability and
    eclipsing-binary search.
    """
    time = np.asarray(lc["time"], dtype=float)
    flux = np.asarray(lc["flux"], dtype=float)
    ferr = np.asarray(lc["flux_err"], dtype=float)
    quality = np.asarray(lc["quality"], dtype=float)
    mask = (quality == 0) & np.isfinite(time) & np.isfinite(flux) & np.isfinite(ferr) & (ferr > 0)
    if mask.sum() < min_clean_points:
        return None
    time, flux, ferr = time[mask], flux[mask], ferr[mask]
    c1 = np.asarray(lc["cent1"], dtype=float)[mask]
    c2 = np.asarray(lc["cent2"], dtype=float)[mask]
    order = np.argsort(time, kind="mergesort")
    time, flux, ferr, c1, c2 = time[order], flux[order], ferr[order], c1[order], c2[order]
    # Drop duplicate timestamps, keeping the first.
    if len(time) > 1:
        keep = np.concatenate(([True], np.diff(time) > 1e-7))
        time, flux, ferr, c1, c2 = time[keep], flux[keep], ferr[keep], c1[keep], c2[keep]

    median = float(np.median(flux))
    if not np.isfinite(median) or median <= 0:
        return None
    fn = flux / median
    en = ferr / median
    raw_scatter = robust_sigma(fn)
    # Floor the clipping scale so a noiseless (constant) light curve keeps its points.
    clip_sigma = max(raw_scatter, 1e-4)
    good = (fn > 0.2) & (fn < 1.0 + 6.0 * clip_sigma)
    time, fn, en, c1, c2 = time[good], fn[good], en[good], c1[good], c2[good]
    if len(time) < min_clean_points:
        return None
    return {
        "time": time, "flux": fn, "flux_err": en, "cent1": c1, "cent2": c2,
        "meta": lc.get("meta", {}), "n_clean": int(len(time)),
        "n_raw": int(lc.get("n_raw", len(time))),
        "raw_scatter": raw_scatter,
        "baseline_days": float(time[-1] - time[0]),
    }


def flatten(
    time: np.ndarray,
    flux: np.ndarray,
    window_days: float = 0.75,
    polyorder: int = 2,
    gap_days: float = 0.4,
    n_iter: int = 2,
) -> tuple[np.ndarray, np.ndarray]:
    """Remove slow trends with a robust Savitzky-Golay filter.

    Each contiguous segment is detrended separately. Negative excursions
    (transits) and positive outliers (flares) are masked iteratively so the
    trend does not absorb them. This is a fast, dependency-light alternative
    to a sliding biweight.
    """
    t = np.asarray(time, dtype=float)
    f = np.asarray(flux, dtype=float)
    trend = np.full_like(f, np.nan)
    if len(t) == 0:
        return f.copy(), trend
    breaks = np.where(np.diff(t) > gap_days)[0] + 1
    segments = np.split(np.arange(len(t)), breaks)
    for idx in segments:
        if len(idx) < max(30, polyorder + 5):
            continue
        dt = float(np.median(np.diff(t[idx]))) if len(idx) > 1 else 120.0 / 86400.0
        if not np.isfinite(dt) or dt <= 0:
            dt = 120.0 / 86400.0
        window = int(round(window_days / dt))
        if window % 2 == 0:
            window += 1
        max_window = len(idx) if len(idx) % 2 == 1 else len(idx) - 1
        window = min(window, max_window)
        if window <= polyorder + 2:
            continue
        y = f[idx].copy()
        ti = t[idx]
        tr = savgol_filter(y, window, polyorder)
        for _ in range(n_iter):
            resid = y - tr
            sigma = robust_sigma(resid)
            if not np.isfinite(sigma) or sigma <= 0:
                break
            mask = (resid < -2.5 * sigma) | (resid > 4.0 * sigma)
            if mask.sum() == 0 or mask.sum() > 0.35 * len(y):
                break
            yi = np.interp(ti, ti[~mask], y[~mask])
            tr = savgol_filter(yi, window, polyorder)
        trend[idx] = tr
    bad = ~np.isfinite(trend) | (trend <= 0)
    if np.any(bad):
        # Short segments: fall back to a constant median so they stay usable.
        if np.all(bad):
            trend[:] = np.median(f)
        else:
            trend[bad] = np.median(f[~bad])
    flat = f / trend
    return flat, trend


def list_tid_products(
    tic: int,
    sectors: Iterable[int] | None = None,
    workers: int = 12,
    timeout: float = 15.0,
) -> list[dict[str, Any]]:
    """List available SPOC 2-minute light curves for a TIC across sectors (S3)."""
    tid = f"{int(tic):016d}"
    target_prefix = f"tess/public/tid/s{{sector:04d}}/{tid[0:4]}/{tid[4:8]}/{tid[8:12]}/{tid[12:16]}/"
    sector_list = list(sectors) if sectors is not None else list(range(1, config.SurveyConfig.latest_sector + 1))

    def probe(sector: int) -> list[dict[str, Any]]:
        prefix = target_prefix.format(sector=sector)
        url = f"{config.TESS_S3}/?list-type=2&max-keys=20&prefix={urllib.parse.quote(prefix, safe='/')}"
        try:
            xml = http_get(url, timeout=timeout, retries=1).decode("utf-8", errors="replace")
        except Exception:
            return []
        out = []
        for key in re.findall(r"<Key>([^<]+)</Key>", xml):
            name = key.rsplit("/", 1)[-1]
            if _FILENAME_RE.match(name) and name.endswith("-s_lc.fits"):
                out.append({"tic": int(tic), "sector": sector, "filename": name})
        return out

    results: list[dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(probe, s) for s in sector_list]
        for fut in as_completed(futures):
            results.extend(fut.result())
    results.sort(key=lambda r: r["sector"])
    return results


def download_lc(tic: int, sector: int, filename: str, timeout: float = 60.0) -> dict[str, Any]:
    """Download and parse one SPOC light curve from S3."""
    url = s3_url_for(filename)
    blob = http_get(url, timeout=timeout, retries=3)
    lc = read_lc_blob(blob)
    if lc["meta"].get("tic") is None:
        lc["meta"]["tic"] = int(tic)
    if lc["meta"].get("sector") is None:
        lc["meta"]["sector"] = int(sector)
    return lc


def process_single_sector(lc: dict[str, Any], cfg: config.SurveyConfig) -> dict[str, Any] | None:
    """Clean, flatten, and return a processed light curve with residuals."""
    cleaned = clean_lc(lc, min_clean_points=cfg.min_clean_points)
    if cleaned is None:
        return None
    flat, trend = flatten(
        cleaned["time"], cleaned["flux"],
        window_days=cfg.flatten_window_days,
    )
    cleaned["flat"] = flat
    cleaned["trend"] = trend
    cleaned["resid"] = flat - 1.0
    cleaned["flat_scatter"] = robust_sigma(flat - 1.0)
    return cleaned


def stitch_sectors(processed: list[dict[str, Any]]) -> dict[str, Any]:
    """Combine per-sector residuals (each already flattened separately)."""
    processed = sorted(processed, key=lambda p: p["meta"].get("sector") or 0)
    if not processed:
        return {}
    time = np.concatenate([p["time"] for p in processed])
    resid = np.concatenate([p["resid"] for p in processed])
    ferr = np.concatenate([p["flux_err"] for p in processed])
    cent1 = np.concatenate([p["cent1"] - np.nanmedian(p["cent1"]) for p in processed])
    cent2 = np.concatenate([p["cent2"] - np.nanmedian(p["cent2"]) for p in processed])
    sector = np.concatenate([np.full(len(p["time"]), int(p["meta"].get("sector") or 0)) for p in processed])
    order = np.argsort(time, kind="mergesort")
    return {
        "time": time[order], "resid": resid[order], "flux": (1.0 + resid)[order],
        "flux_err": ferr[order], "cent1": cent1[order], "cent2": cent2[order],
        "sector": sector[order], "sectors": [int(p["meta"].get("sector") or 0) for p in processed],
        "n_points": int(len(time)),
        "baseline_days": float(time[order][-1] - time[order][0]),
        "per_sector": [
            {"sector": int(p["meta"].get("sector") or 0), "n_clean": p["n_clean"],
             "raw_scatter_ppm": p["raw_scatter"] * 1e6, "flat_scatter_ppm": p["flat_scatter"] * 1e6,
             "baseline_days": p["baseline_days"]}
            for p in processed
        ],
    }


def download_and_process(tic: int, sector: int, filename: str, cfg: config.SurveyConfig) -> dict[str, Any] | None:
    lc = download_lc(tic, sector, filename)
    return process_single_sector(lc, cfg)


# Processed light curves (clean + flattened) are cached per target and sector so
# follow-up reruns and resumed jobs do not re-download the same FITS files.
def _proc_cache_path(tic: int, sector: int) -> Path:
    return config.CACHE_DIR / "proc" / f"tic_{int(tic)}_s{int(sector)}.npz"


def _load_proc_cache(tic: int, sector: int) -> dict[str, Any] | None:
    path = _proc_cache_path(tic, sector)
    if not path.exists():
        return None
    with tpf_cache.cache_dir_lock(path.parent, shared=True):
        # A checksum error must propagate: returning None would make callers
        # re-download the sector and overwrite the corrupted cache entry.
        tpf_cache.verify_proc_checksum(path)
        try:
            with np.load(path, allow_pickle=False) as z:
                return {
                    "time": z["time"], "flux": z["flux"], "flux_err": z["flux_err"],
                    "cent1": z["cent1"], "cent2": z["cent2"],
                    "flat": z["flat"], "trend": z["trend"], "resid": z["resid"],
                    "meta": json.loads(str(z["meta"].item())),
                    "n_clean": int(z["n_clean"]), "n_raw": int(z["n_raw"]),
                    "raw_scatter": float(z["raw_scatter"]), "flat_scatter": float(z["flat_scatter"]),
                    "baseline_days": float(z["baseline_days"]),
                }
        except Exception as exc:
            raise ValueError(f"cached light curve {path.name} is unreadable: {exc}") from exc


def _save_proc_cache(tic: int, sector: int, proc: dict[str, Any]) -> None:
    """Write a processed light curve atomically, then its SHA-256 sidecar."""
    path = _proc_cache_path(tic, sector)
    try:
        tpf_cache.write_cache_entry(
            path,
            lambda handle: np.savez_compressed(
                handle,
                time=proc["time"], flux=proc["flux"], flux_err=proc["flux_err"],
                cent1=proc["cent1"], cent2=proc["cent2"],
                flat=proc["flat"], trend=proc["trend"], resid=proc["resid"],
                meta=np.array(json.dumps(proc.get("meta") or {}, default=str)),
                n_clean=np.int64(proc["n_clean"]), n_raw=np.int64(proc["n_raw"]),
                raw_scatter=np.float64(proc["raw_scatter"]),
                flat_scatter=np.float64(proc["flat_scatter"]),
                baseline_days=np.float64(proc["baseline_days"]),
            ),
        )
    except Exception:
        # A missing sidecar is recoverable on read; failed writes do not stop processing.
        pass


def get_tic_lightcurves(
    tic: int,
    cfg: config.SurveyConfig,
    sectors: Iterable[int] | None = None,
    max_sectors: int = 6,
) -> dict[str, Any]:
    """Download, clean and flatten all available SPOC sectors for one TIC."""
    products = list_tid_products(tic, sectors=sectors)
    if not products:
        return {"processed": [], "products": [], "errors": ["no products found"]}
    # Prefer our survey sectors, then the most recent ones.
    priority = {cfg.primary_sector: 0, cfg.companion_sector: 1}

    def sort_key(p: dict[str, Any]) -> tuple[int, int]:
        return (priority.get(p["sector"], 2), -p["sector"])

    products.sort(key=sort_key)
    products = products[:max_sectors]
    processed: list[dict[str, Any]] = []
    errors: list[str] = []
    for product in products:
        try:
            proc = _load_proc_cache(tic, product["sector"])
            if proc is None:
                lc = download_lc(tic, product["sector"], product["filename"])
                proc = process_single_sector(lc, cfg)
                if proc is not None:
                    _save_proc_cache(tic, product["sector"], proc)
            if proc is not None:
                processed.append(proc)
            else:
                errors.append(f"sector {product['sector']}: too few clean points")
        except Exception as exc:
            errors.append(f"sector {product['sector']}: {exc}")
    return {"processed": processed, "products": products, "errors": errors}
