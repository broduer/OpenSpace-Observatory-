"""Access to public catalogues: NASA Exoplanet Archive, TESS target lists and
bulk light-curve scripts, and local cross-match indexes.
"""

from __future__ import annotations

import csv
import gzip
import io
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

import numpy as np

from . import config, tpf_cache
from .utils import angular_separation_arcsec, json_clean, parse_int, utc_now_iso

USER_AGENT = "OSO/1.0 (OpenSpace Observatory; public astronomy data pipeline)"

TOI_COLUMNS = [
    "toi", "tid", "tfopwg_disp", "ra", "dec", "pl_orbper", "pl_trandep",
    "pl_trandurh", "st_tmag", "st_teff", "st_logg", "st_rad", "st_dist",
    "pl_pnum", "toi_created", "release_date",
]
PLANET_COLUMNS = [
    "pl_name", "hostname", "tic_id", "gaia_dr3_id", "ra", "dec", "disc_year",
    "disc_facility", "disc_instrument", "discoverymethod", "pl_orbper",
    "pl_rade", "pl_bmasse", "pl_trandep", "pl_trandur", "sy_dist", "sy_tmag",
    "sy_vmag", "st_teff", "st_rad", "st_logg", "disc_pubdate", "disc_refname",
]

_TOI_PATH = config.CATALOG_DIR / "toi_snapshot.json.gz"
_PLANETS_PATH = config.CATALOG_DIR / "planets_snapshot.json.gz"
_META_PATH = config.CATALOG_DIR / "catalog_meta.json"


def http_get(
    url: str,
    params: dict[str, Any] | None = None,
    timeout: float = 60.0,
    retries: int = 3,
    headers: dict[str, str] | None = None,
) -> bytes:
    """GET a URL with retries on transient failures (403/429/5xx/timeouts)."""
    if params:
        sep = "&" if "?" in url else "?"
        url = f"{url}{sep}{urllib.parse.urlencode(params)}"
    request_headers = {"User-Agent": USER_AGENT}
    if headers:
        request_headers.update(headers)
    last_error: Exception | None = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers=request_headers)
            with urllib.request.urlopen(req, timeout=timeout) as response:
                return response.read()
        except urllib.error.HTTPError as exc:
            last_error = exc
            if exc.code == 404:
                raise
            if exc.code not in (403, 429, 500, 502, 503, 504):
                raise
        except Exception as exc:  # network timeouts, resets, etc.
            last_error = exc
        time.sleep(min(12.0, 2.0 * (attempt + 1)))
    raise RuntimeError(f"GET failed after {retries} attempts: {url} ({last_error})")


def tap_query(base_url: str, sql: str, fmt: str = "json", timeout: float = 120.0) -> list[dict[str, Any]]:
    """Run an ADQL/SQL query against a TAP sync endpoint and return row dicts."""
    payload = http_get(
        base_url,
        params={"query": sql, "format": fmt},
        timeout=timeout,
        retries=4,
    )
    text = payload.decode("utf-8", errors="replace").strip()
    if not text:
        return []
    data = json.loads(text)
    if isinstance(data, list):
        return data
    if isinstance(data, dict) and "data" in data:
        cols = [m["name"] for m in data.get("metadata", [])]
        return [dict(zip(cols, row)) for row in data["data"]]
    return []


def gaia_tap_query(sql: str, timeout: float = 90.0, retries: int = 2) -> list[dict[str, Any]]:
    """Run an ADQL query against Gaia DR3 TAP (uses the IVOA request keywords)."""
    payload = http_get(
        config.GAIA_TAP,
        params={"REQUEST": "doQuery", "LANG": "ADQL", "FORMAT": "json", "QUERY": sql},
        timeout=timeout,
        retries=retries,
    )
    text = payload.decode("utf-8", errors="replace").strip()
    if not text:
        return []
    data = json.loads(text)
    if isinstance(data, dict) and "data" in data:
        cols = [m["name"] for m in data.get("metadata", [])]
        return [dict(zip(cols, row)) for row in data["data"]]
    return []


def _write_json_gz(path: Path, obj: Any) -> None:
    text = json.dumps(json_clean(obj), separators=(",", ":")).encode("utf-8")
    tpf_cache.write_cache_bytes(Path(path), gzip.compress(text))


def _decode_json_gz(path: Path, raw: bytes) -> Any:
    try:
        return json.loads(gzip.decompress(raw).decode("utf-8"))
    except Exception as exc:
        raise ValueError(f"cached catalog file {Path(path).name} is unreadable: {exc}") from exc


def _decode_json(path: Path, raw: bytes) -> Any:
    try:
        return json.loads(raw.decode("utf-8"))
    except Exception as exc:
        raise ValueError(f"cached catalog file {Path(path).name} is unreadable: {exc}") from exc


def _read_json_gz(path: Path) -> Any:
    path = Path(path)
    raw = tpf_cache.read_cached_bytes(path, kind="catalog")
    return _decode_json_gz(path, raw)


def fetch_catalogs(refresh: bool = False) -> dict[str, Any]:
    """Fetch and cache compact snapshots of the NASA Exoplanet Archive tables.

    Returns a dict with ``toi`` (TESS Objects of Interest), ``planets``
    (confirmed planets, ``pscomppars``), and ``meta``.
    """
    config.ensure_dirs()
    if not refresh:
        blobs = tpf_cache.read_existing_cache_bytes(
            (_TOI_PATH, _PLANETS_PATH, _META_PATH), kind="catalog",
        )
        if all(raw is not None for raw in blobs.values()):
            return {
                "toi": _decode_json_gz(_TOI_PATH, blobs[_TOI_PATH]),
                "planets": _decode_json_gz(_PLANETS_PATH, blobs[_PLANETS_PATH]),
                "meta": _decode_json(_META_PATH, blobs[_META_PATH]),
            }

    toi_rows = tap_query(
        config.EXOPLANET_TAP,
        "select " + ",".join(TOI_COLUMNS) + " from toi",
        timeout=150.0,
    )
    planet_rows = tap_query(
        config.EXOPLANET_TAP,
        "select " + ",".join(PLANET_COLUMNS) + " from pscomppars",
        timeout=150.0,
    )
    # Validate that the archive returned the columns we rely on.
    if toi_rows and not {"toi", "tid", "tfopwg_disp"}.issubset(toi_rows[0].keys()):
        raise RuntimeError("Unexpected TOI table schema from NASA Exoplanet Archive")
    if planet_rows and not {"pl_name", "tic_id", "disc_year"}.issubset(planet_rows[0].keys()):
        raise RuntimeError("Unexpected pscomppars schema from NASA Exoplanet Archive")

    for row in planet_rows:
        row["tic"] = parse_int(row.get("tic_id"))

    # Compact rows: drop keys that are entirely null.
    def compact(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        keys = [k for k in (rows[0].keys() if rows else []) if any(r.get(k) is not None for r in rows)]
        return [{k: r.get(k) for k in keys} for r in rows]

    toi_compact = compact(toi_rows)
    planets_compact = compact(planet_rows)
    _write_json_gz(_TOI_PATH, toi_compact)
    _write_json_gz(_PLANETS_PATH, planets_compact)

    toi_releases = [str(r.get("release_date")) for r in toi_compact if r.get("release_date")]
    meta = {
        "fetched_at": utc_now_iso(),
        "source": "NASA Exoplanet Archive TAP (exoplanetarchive.ipac.caltech.edu)",
        "toi_count": len(toi_compact),
        "planet_count": len(planets_compact),
        "toi_max_release_date": max(toi_releases) if toi_releases else None,
    }
    tpf_cache.write_cache_text(_META_PATH, json.dumps(meta, indent=2))
    return {"toi": toi_compact, "planets": planets_compact, "meta": meta}


# ---------------------------------------------------------------------------
# TESS sector target lists and bulk download scripts
# ---------------------------------------------------------------------------

def _strip_comments(text: str) -> io.StringIO:
    lines = [ln for ln in text.splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
    return io.StringIO("\n".join(lines))


def ensure_sector_resources(sector: int, refresh: bool = False) -> dict[str, Any]:
    """Download and cache the MIT 2-minute target list and the MAST bulk script.

    Returns ``{"targets": [...], "files": [...]}`` where each file entry has
    ``tic`` and ``filename``.
    """
    config.ensure_dirs()
    tl_path = config.CATALOG_DIR / f"targets_S{sector:03d}.csv"
    sc_path = config.CATALOG_DIR / f"tess_lc_sector_{sector:03d}.csv"

    if refresh:
        cached_blobs: dict[Path, bytes | None] = {tl_path: None, sc_path: None}
    else:
        cached_blobs = tpf_cache.read_existing_cache_bytes(
            (tl_path, sc_path), kind="catalog",
        )
    tl_bytes = cached_blobs[tl_path]
    if tl_bytes is None:
        last_error: Exception | None = None
        for version in ("v1", "v2", "v3"):
            url = config.TESS_MIT_TARGET_LIST.format(sector=sector).replace("_v1.csv", f"_{version}.csv")
            try:
                payload = http_get(url, timeout=60.0)
                tpf_cache.write_cache_bytes(tl_path, payload)
                tl_bytes = payload
                break
            except Exception as exc:
                last_error = exc
        else:
            raise RuntimeError(f"Target list for sector {sector} not found: {last_error}")

    sc_bytes = cached_blobs[sc_path]
    if sc_bytes is None:
        # archive.stsci.edu occasionally answers 503 under load; retry patiently.
        payload = http_get(config.TESS_BULK_SCRIPT.format(sector=sector), timeout=120.0, retries=8)
        text = payload.decode("utf-8", errors="replace")
        rows: list[dict[str, Any]] = []
        seen: set[str] = set()
        for match in re.finditer(r"-o\s+(\S+_lc\.fits)", text):
            filename = match.group(1)
            m = re.match(r"tess\d+-s(\d{4})-(\d{16})-\d+-s_lc\.fits$", filename)
            if not m or filename in seen:
                continue
            seen.add(filename)
            rows.append({"tic": int(m.group(2)), "sector": int(m.group(1)), "filename": filename})
        buf = io.StringIO()
        writer = csv.DictWriter(buf, fieldnames=["tic", "sector", "filename"])
        writer.writeheader()
        writer.writerows(rows)
        sc_text_value = buf.getvalue()
        tpf_cache.write_cache_text(sc_path, sc_text_value)
        sc_bytes = sc_text_value.encode("utf-8")

    targets_text = tl_bytes.decode("utf-8", errors="replace")
    targets: list[dict[str, Any]] = []
    for row in csv.DictReader(_strip_comments(targets_text)):
        try:
            targets.append({
                "tic": int(row["TICID"]),
                "camera": int(row.get("Camera") or 0),
                "ccd": int(row.get("CCD") or 0),
                "tmag": float(row["Tmag"]),
                "ra": float(row["RA"]),
                "dec": float(row["Dec"]),
            })
        except (KeyError, TypeError, ValueError):
            continue

    files: list[dict[str, Any]] = []
    sc_text = sc_bytes.decode("utf-8", errors="replace")
    for row in csv.DictReader(io.StringIO(sc_text)):
        files.append({"tic": int(row["tic"]), "sector": int(row["sector"]), "filename": row["filename"]})
    return {"targets": targets, "files": files}


# ---------------------------------------------------------------------------
# Cross-match index
# ---------------------------------------------------------------------------

class CatalogIndex:
    """Fast lookups against the TOI and confirmed-planet tables."""

    def __init__(self, toi: list[dict[str, Any]], planets: list[dict[str, Any]]):
        self.toi = toi
        self.planets = planets
        self.toi_by_tid: dict[int, list[dict[str, Any]]] = {}
        for row in toi:
            tid = parse_int(row.get("tid"))
            if tid is not None:
                self.toi_by_tid.setdefault(tid, []).append(row)
        self.planets_by_tic: dict[int, list[dict[str, Any]]] = {}
        for row in planets:
            tic = row.get("tic") or parse_int(row.get("tic_id"))
            if tic is not None:
                self.planets_by_tic.setdefault(int(tic), []).append(row)

        self._toi_geo = self._geo_arrays(toi)
        self._planet_geo = self._geo_arrays(planets)

    @staticmethod
    def _geo_arrays(rows: list[dict[str, Any]]) -> tuple[np.ndarray, np.ndarray, list[dict[str, Any]]]:
        valid = [r for r in rows if r.get("ra") is not None and r.get("dec") is not None]
        ra = np.array([float(r["ra"]) for r in valid])
        dec = np.array([float(r["dec"]) for r in valid])
        return ra, dec, valid

    def known_for_tic(self, tic: int) -> dict[str, Any]:
        toi_rows = self.toi_by_tid.get(int(tic), [])
        planet_rows = self.planets_by_tic.get(int(tic), [])
        return {"is_toi_host": bool(toi_rows), "is_planet_host": bool(planet_rows),
                "toi": toi_rows, "planets": planet_rows}

    def match_coordinates(self, ra: float, dec: float, radius_arcsec: float = 30.0) -> dict[str, Any]:
        """Match a sky position against TOIs and confirmed planets."""
        out: dict[str, Any] = {"toi": [], "planets": []}
        for key, (ra_arr, dec_arr, rows) in (
            ("toi", self._toi_geo), ("planets", self._planet_geo)
        ):
            if ra_arr.size == 0:
                continue
            sep = angular_separation_arcsec(ra, dec, ra_arr, dec_arr)
            idx = np.where(sep <= radius_arcsec)[0]
            for i in idx[np.argsort(sep[idx])]:
                row = dict(rows[int(i)])
                row["separation_arcsec"] = float(round(sep[int(i)], 3))
                out[key].append(row)
        return out

    def toi_summary(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for row in self.toi:
            disp = row.get("tfopwg_disp") or "UNKNOWN"
            counts[disp] = counts.get(disp, 0) + 1
        return counts


def recent_planets(planets: list[dict[str, Any]], year_from: int = 2025) -> list[dict[str, Any]]:
    """Confirmed planets first published in ``year_from`` or later, newest first."""
    rows = [p for p in planets if (p.get("disc_year") or 0) >= year_from]
    rows.sort(key=lambda p: (p.get("disc_pubdate") or "", p.get("disc_year") or 0, p.get("pl_name") or ""), reverse=True)
    return rows
