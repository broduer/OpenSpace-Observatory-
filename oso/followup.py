"""Follow-up checks against public catalogues and services.

Every "new" claim is screened against known TOIs/planets (NASA Exoplanet
Archive), variable-star catalogues (AAVSO VSX, ASAS-SN) via VizieR, Gaia DR3
variability and neighbour data, and ExoFOP-TESS target pages.
"""

from __future__ import annotations

import csv
import io
import json
import math
import re
import urllib.parse
from typing import Any

import numpy as np

from . import config
from .catalog import gaia_tap_query, http_get
from .utils import angular_separation_arcsec, to_float


# ---------------------------------------------------------------------------
# VizieR (VSX and ASAS-SN)
# ---------------------------------------------------------------------------

def parse_vizier_tsv(text: str) -> list[dict[str, str]]:
    """Parse the Tab-Separated-Values format returned by VizieR ASU."""
    lines = [ln for ln in text.splitlines() if not ln.startswith("#") and ln.strip()]
    if len(lines) < 4:
        return []
    header_idx = None
    for i, ln in enumerate(lines[:6]):
        if "\t" in ln and not ln.startswith("---"):
            header_idx = i
            break
    if header_idx is None:
        return []
    header = [h.strip() for h in lines[header_idx].split("\t")]
    # VizieR ASU layout: header, units line, dashed separator, data rows. Anchor
    # on the dashed line so unit rows such as "deg  deg  mag ..." are skipped.
    data_start = header_idx + 1
    sep_idx = None
    for j in range(header_idx + 1, min(header_idx + 4, len(lines))):
        if lines[j].startswith("---"):
            sep_idx = j
            break
    if sep_idx is not None:
        data_start = sep_idx + 1
    else:
        while data_start < len(lines) and (lines[data_start].startswith("---") or lines[data_start].startswith(" ")):
            data_start += 1
        if data_start < len(lines):
            first = lines[data_start].split("\t")[0].strip()
            if first == "" and len(lines[data_start].split("\t")) == len(header):
                data_start += 1
    rows: list[dict[str, str]] = []
    for ln in lines[data_start:]:
        if ln.startswith("---"):
            continue
        parts = [p.strip() for p in ln.split("\t")]
        if len(parts) < 2:
            continue
        if len(parts) < len(header):
            parts += [""] * (len(header) - len(parts))
        rows.append({header[i]: parts[i] for i in range(len(header))})
    return rows


def vizier_cone(
    source: str,
    ra: float,
    dec: float,
    radius_arcsec: float,
    out_max: int = 20,
    timeout: float = 45.0,
) -> list[dict[str, str]]:
    """Query a VizieR catalogue around a position (CfA mirror, ASU TSV)."""
    coord = f"{ra:.6f}+{dec:.6f}"
    url = (f"{config.VIZIER_ASU}?-source={urllib.parse.quote(source)}"
           f"&-c={coord}&-c.rs={radius_arcsec:g}&-out.max={out_max}")
    try:
        payload = http_get(url, timeout=timeout, retries=2)
    except Exception:
        return []
    return parse_vizier_tsv(payload.decode("utf-8", errors="replace"))


def vsx_lookup(ra: float, dec: float, radius_arcsec: float = 30.0) -> list[dict[str, Any]]:
    """Look up AAVSO VSX variable stars within ``radius_arcsec``."""
    rows = vizier_cone("B/vsx", ra, dec, radius_arcsec)
    out: list[dict[str, Any]] = []
    for row in rows:
        vra, vdec = to_float(row.get("RAJ2000")), to_float(row.get("DEJ2000"))
        sep = None
        if vra is not None and vdec is not None:
            sep = float(angular_separation_arcsec(ra, dec, vra, vdec)[0])
        out.append({
            "name": row.get("Name", "").strip(),
            "type": row.get("Type", "").strip(),
            "period_days": to_float(row.get("Period")),
            "max_mag": to_float(row.get("max")),
            "min_mag": to_float(row.get("min")),
            "ra": vra, "dec": vdec,
            "separation_arcsec": sep,
        })
    out.sort(key=lambda r: r["separation_arcsec"] if r["separation_arcsec"] is not None else 1e9)
    return out


def asassn_lookup(ra: float, dec: float, radius_arcsec: float = 45.0, tic: int | None = None) -> list[dict[str, Any]]:
    """Look up the ASAS-SN Variable Stars Catalogue (II/366/catv2021)."""
    rows = vizier_cone("II/366/catv2021", ra, dec, radius_arcsec)
    out: list[dict[str, Any]] = []
    for row in rows:
        sra, sdec = to_float(row.get("RAJ2000")), to_float(row.get("DEJ2000"))
        sep = None
        if sra is not None and sdec is not None:
            sep = float(angular_separation_arcsec(ra, dec, sra, sdec)[0])
        cat_tic = to_float(row.get("TIC"))
        out.append({
            "name": row.get("ASASSN-V", "").strip(),
            "type": row.get("Type", "").strip(),
            "period_days": to_float(row.get("Per")),
            "amplitude_mag": to_float(row.get("Amp")),
            "vmag": to_float(row.get("Vmag")),
            "tic": int(cat_tic) if cat_tic is not None else None,
            "tic_match": bool(tic is not None and cat_tic is not None and int(cat_tic) == int(tic)),
            "ra": sra, "dec": sdec,
            "separation_arcsec": sep,
        })
    out.sort(key=lambda r: r["separation_arcsec"] if r["separation_arcsec"] is not None else 1e9)
    return out


# ---------------------------------------------------------------------------
# Gaia DR3
# ---------------------------------------------------------------------------

def gaia_neighbors(
    ra: float,
    dec: float,
    tmag: float | None = None,
    radius_arcsec: float = 40.0,
) -> dict[str, Any] | None:
    """Query Gaia DR3 neighbours and assess TESS-aperture contamination risk.

    TESS pixels are ~21 arcsec. A bright neighbour inside the photometric
    aperture can mimic or dilute a transit, so the crowding ratio in the
    Gaia G band and the closest bright neighbours are reported.
    """
    cache_file = config.CACHE_DIR / "gaia_neighbors" / f"ra{ra:.5f}_dec{dec:.5f}_r{radius_arcsec:g}.json"
    if cache_file.exists():
        try:
            return json.loads(cache_file.read_text())
        except Exception:
            pass

    def _remember(result: dict[str, Any]) -> dict[str, Any]:
        try:
            cache_file.parent.mkdir(parents=True, exist_ok=True)
            cache_file.write_text(json.dumps(result))
        except Exception:
            pass
        return result

    sql = (
        "SELECT source_id, ra, dec, phot_g_mean_mag, phot_bp_mean_mag, phot_rp_mean_mag, "
        "parallax, parallax_error, pmra, pmdec, ruwe, non_single_star, ipd_frac_multi_peak, "
        "phot_variable_flag, has_xp_continuous "
        "FROM gaiadr3.gaia_source "
        f"WHERE 1=CONTAINS(POINT('ICRS', ra, dec), CIRCLE('ICRS', {ra:.6f}, {dec:.6f}, {radius_arcsec / 3600.0:.7f})) "
        "ORDER BY phot_g_mean_mag ASC"
    )
    try:
        rows = gaia_tap_query(sql, timeout=45.0, retries=2)
    except Exception:
        return None
    sources: list[dict[str, Any]] = []
    for row in rows:
        sra, sdec = to_float(row.get("ra")), to_float(row.get("dec"))
        gmag = to_float(row.get("phot_g_mean_mag"))
        if sra is None or sdec is None:
            continue
        sep = float(angular_separation_arcsec(ra, dec, sra, sdec)[0])
        sources.append({
            "source_id": int(row["source_id"]),
            "ra": sra, "dec": sdec, "separation_arcsec": sep,
            "g_mag": gmag,
            "bp_mag": to_float(row.get("phot_bp_mean_mag")),
            "rp_mag": to_float(row.get("phot_rp_mean_mag")),
            "parallax_mas": to_float(row.get("parallax")),
            "parallax_error_mas": to_float(row.get("parallax_error")),
            "pmra": to_float(row.get("pmra")), "pmdec": to_float(row.get("pmdec")),
            "ruwe": to_float(row.get("ruwe")),
            "non_single_star": row.get("non_single_star"),
            "ipd_frac_multi_peak": to_float(row.get("ipd_frac_multi_peak")),
            "phot_variable_flag": row.get("phot_variable_flag"),
        })
    if not sources:
        return _remember({"target": None, "neighbors": [], "crowding_ratio_21": 0.0,
                          "close_neighbor_risk": False, "risk_reason": None, "n_sources": 0})
    # Identify the target among Gaia sources using position and magnitude.
    def target_score(src: dict[str, Any]) -> float:
        score = src["separation_arcsec"] / 2.0
        if tmag is not None and src["g_mag"] is not None:
            score += abs(src["g_mag"] - tmag) / 1.5
        if src["g_mag"] is not None and src["g_mag"] > 16.5:
            score += 10.0
        return score

    within = [s for s in sources if s["separation_arcsec"] <= 12.0]
    target = min(within, key=target_score) if within else sources[0]
    neighbors = [s for s in sources if s is not target]

    crowding = 0.0
    risk = False
    reasons: list[str] = []
    target_g = target.get("g_mag")
    if target_g is not None:
        for nb in neighbors:
            if nb["separation_arcsec"] <= 21.0 and nb["g_mag"] is not None:
                ratio = 10.0 ** (-0.4 * (nb["g_mag"] - target_g))
                crowding += ratio
                if nb["separation_arcsec"] < 15.0 and (nb["g_mag"] - target_g) < 2.5:
                    risk = True
                    reasons.append(
                        f"neighbour Gaia DR3 {nb['source_id']} at {nb['separation_arcsec']:.1f} arcsec, "
                        f"delta_G={nb['g_mag'] - target_g:.2f}"
                    )
    for nb in neighbors:
        nb["delta_g"] = (nb["g_mag"] - target_g) if (nb["g_mag"] is not None and target_g is not None) else None
    neighbors.sort(key=lambda s: s["separation_arcsec"])
    return _remember({
        "target": target,
        "neighbors": neighbors[:12],
        "crowding_ratio_21": float(crowding),
        "close_neighbor_risk": bool(risk),
        "risk_reason": "; ".join(reasons) if reasons else None,
        "n_sources": len(sources),
    })


_GAIA_EB_CLASSES = ("ECL", "EA", "EB", "EW", "ELL", "RS", "CEP?")


def gaia_variability(source_ids: list[int]) -> dict[str, dict[str, Any]]:
    """Fetch Gaia DR3 variability classes and eclipsing-binary flags in bulk."""
    ids = sorted({int(s) for s in source_ids if s is not None})
    out: dict[str, dict[str, Any]] = {str(i): {"classes": [], "eclipsing_binary": False} for i in ids}
    if not ids:
        return out
    for start in range(0, len(ids), 60):
        chunk = ids[start:start + 60]
        in_list = ",".join(str(i) for i in chunk)
        try:
            cls_rows = gaia_tap_query(
                "SELECT source_id, classifier_name, best_class_name, best_class_score "
                f"FROM gaiadr3.vari_classifier_result WHERE source_id IN ({in_list})",
                timeout=90.0,
            )
            for row in cls_rows:
                key = str(int(row["source_id"]))
                out.setdefault(key, {"classes": [], "eclipsing_binary": False})
                out[key]["classes"].append({
                    "classifier": row.get("classifier_name"),
                    "class": row.get("best_class_name"),
                    "score": to_float(row.get("best_class_score")),
                })
        except Exception:
            pass
        try:
            eb_rows = gaia_tap_query(
                f"SELECT source_id FROM gaiadr3.vari_eclipsing_binary WHERE source_id IN ({in_list})",
                timeout=90.0,
            )
            for row in eb_rows:
                key = str(int(row["source_id"]))
                out.setdefault(key, {"classes": [], "eclipsing_binary": False})
                out[key]["eclipsing_binary"] = True
        except Exception:
            pass
    for item in out.values():
        item["classes"].sort(key=lambda c: c.get("score") or 0.0, reverse=True)
    return out


# ---------------------------------------------------------------------------
# ExoFOP-TESS and NASA Exoplanet Archive
# ---------------------------------------------------------------------------

def exofop_summary(tic: int, timeout: float = 30.0) -> dict[str, Any]:
    """Read the TOI/CTOI/planet counts from an ExoFOP-TESS target page."""
    url = config.EXOFOP_TARGET.format(tic=int(tic))
    out: dict[str, Any] = {"url": url, "ok": False, "tois": None, "ctois": None,
                           "planets": None, "stellar_companions": None}
    try:
        html = http_get(url, timeout=timeout, retries=2).decode("utf-8", errors="replace")
    except Exception as exc:
        out["error"] = str(exc)
        return out
    out["ok"] = True
    for key, anchor in (("tois", "tois"), ("ctois", "ctois"), ("planets", "planets"),
                        ("stellar_companions", "stellarcomp")):
        m = re.search(
            rf'href="#{anchor}"[^>]*>\s*[^<]*<span class="super">(\d+)</span>',
            html,
        )
        out[key] = int(m.group(1)) if m else None
    out["has_any"] = any((out.get(k) or 0) > 0 for k in ("tois", "ctois", "planets"))
    return out


# ---------------------------------------------------------------------------
# Gaia DR3 via VizieR (faster and steadier than the ESA TAP service)
# ---------------------------------------------------------------------------

def _vizier_cone_strict(source: str, ra: float, dec: float, radius_arcsec: float,
                        out_max: int = 50, timeout: float = 30.0) -> list[dict[str, str]]:
    """VizieR cone search that raises on HTTP failure (so errors are not cached as empty)."""
    coord = f"{ra:.6f}+{dec:.6f}"
    url = (f"{config.VIZIER_ASU}?-source={urllib.parse.quote(source)}"
           f"&-c={coord}&-c.rs={radius_arcsec:g}&-out.max={out_max}")
    payload = http_get(url, timeout=timeout, retries=2)
    return parse_vizier_tsv(payload.decode("utf-8", errors="replace"))


def _gaia_neighbors_vizier(ra: float, dec: float, tmag: float | None = None,
                           radius_arcsec: float = 40.0) -> dict[str, Any]:
    """Gaia DR3 neighbours from VizieR table I/355/gaiadr3, same shape as gaia_neighbors()."""
    rows = _vizier_cone_strict("I/355/gaiadr3", ra, dec, radius_arcsec, out_max=80, timeout=30.0)
    sources: list[dict[str, Any]] = []
    seen: set[int] = set()
    for row in rows:
        sra, sdec = to_float(row.get("RA_ICRS")), to_float(row.get("DE_ICRS"))
        if sra is None or sdec is None:
            continue
        # Parse the 19-digit source id as text; float64 would round it.
        src_raw = (row.get("Source") or "").strip()
        try:
            sid = int(src_raw)
        except ValueError:
            sid_f = to_float(src_raw)
            if sid_f is None:
                continue
            sid = int(sid_f)
        if sid in seen:
            continue
        seen.add(sid)
        sep = float(angular_separation_arcsec(ra, dec, sra, sdec)[0])
        sources.append({
            "source_id": sid, "ra": sra, "dec": sdec, "separation_arcsec": sep,
            "g_mag": to_float(row.get("Gmag")),
            "bp_mag": to_float(row.get("BPmag")),
            "rp_mag": to_float(row.get("RPmag")),
            "parallax_mas": to_float(row.get("Plx")),
            "parallax_error_mas": to_float(row.get("e_Plx")),
            "pmra": to_float(row.get("pmRA")), "pmdec": to_float(row.get("pmDE")),
            "ruwe": to_float(row.get("RUWE")),
            "non_single_star": to_float(row.get("NSS")),
            "ipd_frac_multi_peak": None,
            "phot_variable_flag": None,
        })
    if not sources:
        return {"target": None, "neighbors": [], "crowding_ratio_21": 0.0,
                "close_neighbor_risk": False, "risk_reason": None, "n_sources": 0}
    sources.sort(key=lambda s: s["g_mag"] if s["g_mag"] is not None else 99.0)

    def target_score(src: dict[str, Any]) -> float:
        score = src["separation_arcsec"] / 2.0
        if tmag is not None and src["g_mag"] is not None:
            score += abs(src["g_mag"] - tmag) / 1.5
        if src["g_mag"] is not None and src["g_mag"] > 16.5:
            score += 10.0
        return score

    within = [s for s in sources if s["separation_arcsec"] <= 12.0]
    target = min(within, key=target_score) if within else sources[0]
    neighbors = [s for s in sources if s is not target]
    crowding = 0.0
    risk = False
    reasons: list[str] = []
    target_g = target.get("g_mag")
    if target_g is not None:
        for nb in neighbors:
            if nb["separation_arcsec"] <= 21.0 and nb["g_mag"] is not None:
                crowding += 10.0 ** (-0.4 * (nb["g_mag"] - target_g))
                if nb["separation_arcsec"] < 15.0 and (nb["g_mag"] - target_g) < 2.5:
                    risk = True
                    reasons.append(
                        f"neighbour Gaia DR3 {nb['source_id']} at {nb['separation_arcsec']:.1f} arcsec, "
                        f"delta_G={nb['g_mag'] - target_g:.2f}"
                    )
    for nb in neighbors:
        nb["delta_g"] = (nb["g_mag"] - target_g) if (nb["g_mag"] is not None and target_g is not None) else None
    neighbors.sort(key=lambda s: s["separation_arcsec"])
    return {
        "target": target, "neighbors": neighbors[:12],
        "crowding_ratio_21": float(crowding), "close_neighbor_risk": bool(risk),
        "risk_reason": "; ".join(reasons) if reasons else None,
        "n_sources": len(sources),
    }


def gaia_neighbors_cached(ra: float, dec: float, tmag: float | None = None,
                          radius_arcsec: float = 40.0) -> dict[str, Any] | None:
    """Cached Gaia DR3 neighbour lookup: VizieR first, ESA TAP as fallback."""
    cache_file = config.CACHE_DIR / "gaia_neighbors" / f"ra{ra:.5f}_dec{dec:.5f}_r{radius_arcsec:g}.json"
    if cache_file.exists():
        try:
            cached = json.loads(cache_file.read_text())
            if (cached.get("target") or {}).get("source_id"):
                return cached
        except Exception:
            pass
    result: dict[str, Any] | None = None
    try:
        result = _gaia_neighbors_vizier(ra, dec, tmag=tmag, radius_arcsec=radius_arcsec)
        if not (result.get("target") or {}).get("source_id"):
            result = None
    except Exception:
        result = None
    if result is None:
        try:
            result = gaia_neighbors(ra, dec, tmag=tmag, radius_arcsec=radius_arcsec)
        except Exception:
            result = None
    if result is not None and (result.get("target") or {}).get("source_id"):
        try:
            cache_file.parent.mkdir(parents=True, exist_ok=True)
            cache_file.write_text(json.dumps(result))
        except Exception:
            pass
    return result


def _gaia_variability_vizier(ra: float, dec: float, gaia_id: int | None = None) -> dict[str, Any]:
    """Gaia DR3 variability class and eclipsing-binary membership from VizieR."""
    classes: list[dict[str, Any]] = []
    eb = False
    rows = _vizier_cone_strict("I/358/vclassre", ra, dec, 3.0, out_max=5, timeout=25.0)
    for row in rows:
        src = (row.get("Source") or "").strip()
        if gaia_id is not None and src and src != str(gaia_id):
            continue
        cls = (row.get("Class") or "").strip()
        if cls:
            classes.append({
                "classifier": (row.get("Classifier") or "").strip() or None,
                "class": cls, "score": None,
            })
    rows_eb = _vizier_cone_strict("I/358/veb", ra, dec, 3.0, out_max=5, timeout=25.0)
    for row in rows_eb:
        src = (row.get("Source") or "").strip()
        if gaia_id is not None and src and src != str(gaia_id):
            continue
        eb = True
    return {"classes": classes, "eclipsing_binary": eb}


def gaia_variability_for_target(ra: float, dec: float, gaia_id: int | None = None) -> dict[str, Any] | None:
    """Cached Gaia DR3 variability lookup for one target position."""
    cache_file = config.CACHE_DIR / "gaia_variability" / f"ra{ra:.5f}_dec{dec:.5f}.json"
    if cache_file.exists():
        try:
            return json.loads(cache_file.read_text())
        except Exception:
            pass
    try:
        result = _gaia_variability_vizier(ra, dec, gaia_id=gaia_id)
    except Exception:
        return None
    try:
        cache_file.parent.mkdir(parents=True, exist_ok=True)
        cache_file.write_text(json.dumps(result))
    except Exception:
        pass
    return result


def merge_known_checks(
    tic: int,
    ra: float,
    dec: float,
    catalog_index: Any,
    tmag: float | None = None,
    vsx_radius: float = 30.0,
) -> dict[str, Any]:
    """Run the catalogue cross-checks for one target (network-bound)."""
    target = catalog_index.known_for_tic(tic)
    coords = catalog_index.match_coordinates(ra, dec, radius_arcsec=25.0)
    return {
        "target": target,
        "coordinate_matches": coords,
        "vsx": vsx_lookup(ra, dec, vsx_radius),
        "asassn": asassn_lookup(ra, dec, 45.0, tic=tic),
        "gaia_neighbors": gaia_neighbors_cached(ra, dec, tmag=tmag),
        "exofop": exofop_summary(tic),
    }
