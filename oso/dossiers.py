"""Follow-up dossiers for every planet candidate.

For each star labelled ``planet_candidate``, build a planning dossier from the
stored vetted record and public catalogue checks (no network):

1. Ephemeris: refined period, mid-transit time (BTJD), duration, depth and
   baseline.
2. Next observable transits: predicted mid-transit times in the next 365 days
   and the ground observatories where the target is at least 30 degrees above
   the horizon at mid-transit while the Sun is at least 12 degrees below it.
3. Observatory visibility: per-site counts, best altitude and next date within
   the window.
4. Radial-velocity (RV) work: predicted stellar velocity wobble K for 1 and 10
   Earth-mass and 1 Jupiter-mass companions (circular orbit; stellar mass from
   TIC log g and radius), and the number of epochs needed for a 5-sigma
   detection of a 10 Earth-mass companion at 1.5 m/s per-epoch precision.
5. Imaging work: Gaia RUWE, crowding, neighbours inside the 21-arcsec TESS
   pixel and VSX/ASAS-SN neighbours, with a benchmark contrast goal.

Transit times assume a constant period. Visibility is a rough screen at
approximate site coordinates; it ignores weather, moonlight and telescope
scheduling. No observations are taken or scheduled. No candidate is a
confirmed planet.
"""

from __future__ import annotations

import json
import logging
import math
import time
import warnings
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import astropy.units as u
from astropy.coordinates import AltAz, EarthLocation, SkyCoord, get_sun
from astropy.time import Time
from astropy.utils import iers
from astropy.utils.iers import conf as iers_conf

from . import config
from .utils import json_clean, utc_now_iso

log = logging.getLogger("oso")

# Work offline with the IERS tables bundled with astropy. The polar-motion
# warning for future dates is expected and suppressed around the transforms.
iers.conf.auto_download = False
iers_conf.auto_download = False

METHOD = (
    "follow-up dossiers for planet candidates: transit ephemerides, observatory "
    "visibility, radial-velocity and imaging requirements"
)
TARGET_LABEL = "planet_candidate"

# Planning window and visibility thresholds.
PLANNING_WINDOW_DAYS = 365.0
MAX_TRANSITS_LISTED = 8
MIN_TARGET_ALTITUDE_DEG = 30.0
MAX_SUN_ALTITUDE_DEG = -12.0
TESS_BTJD_OFFSET = 2457000.0
TESS_PIXEL_ARCSEC = 21.0

# Radial-velocity benchmarks (circular orbit, edge-on transit).
RV_K_JUP_1MSUN_1YR_MS = 28.4329
M_EARTH_IN_MJUP = 1.0 / 317.83
RV_BENCHMARK_PRECISION_MS = 1.5
RV_DETECTION_SIGMA = 5.0
RV_BENCHMARK_MASS_M_EARTH = 10.0
RV_MIN_RECOMMENDED_EPOCHS = 12
G_SUN_CGS = 27400.0

# Imaging benchmark.
IMAGING_CONTRAST_MAG = 5.0
IMAGING_MIN_SEPARATION_ARCSEC = 0.1
IMAGING_MAX_SEPARATION_ARCSEC = 1.5
GAIA_RUWE_WARN = 1.4
BRIGHT_NEIGHBOR_DELTA_G = 6.0

# Approximate coordinates of ground observatories spread in longitude. These
# are screening locations, not a model of telescope limits or availability.
SITES: tuple[dict[str, Any], ...] = (
    {"id": "lco", "name": "Las Campanas Observatory", "short_name": "Las Campanas",
     "country": "Chile", "latitude_deg": -29.014, "longitude_deg": -70.692, "elevation_m": 2380.0},
    {"id": "paranal", "name": "Paranal Observatory", "short_name": "Paranal",
     "country": "Chile", "latitude_deg": -24.627, "longitude_deg": -70.404, "elevation_m": 2635.0},
    {"id": "ctio", "name": "Cerro Tololo Inter-American Observatory", "short_name": "Cerro Tololo",
     "country": "Chile", "latitude_deg": -30.165, "longitude_deg": -70.806, "elevation_m": 2207.0},
    {"id": "sutherland", "name": "Sutherland (SAAO)", "short_name": "Sutherland",
     "country": "South Africa", "latitude_deg": -32.380, "longitude_deg": 20.811, "elevation_m": 1760.0},
    {"id": "siding_spring", "name": "Siding Spring Observatory", "short_name": "Siding Spring",
     "country": "Australia", "latitude_deg": -31.273, "longitude_deg": 149.061, "elevation_m": 1165.0},
    {"id": "la_palma", "name": "Roque de los Muchachos Observatory", "short_name": "La Palma",
     "country": "Spain", "latitude_deg": 28.760, "longitude_deg": -17.892, "elevation_m": 2396.0},
    {"id": "mcdonald", "name": "McDonald Observatory", "short_name": "McDonald",
     "country": "USA", "latitude_deg": 30.671, "longitude_deg": -104.022, "elevation_m": 2070.0},
    {"id": "kitt_peak", "name": "Kitt Peak National Observatory", "short_name": "Kitt Peak",
     "country": "USA", "latitude_deg": 31.958, "longitude_deg": -111.597, "elevation_m": 2096.0},
    {"id": "mauna_kea", "name": "Mauna Kea Observatory", "short_name": "Mauna Kea",
     "country": "USA", "latitude_deg": 19.826, "longitude_deg": -155.474, "elevation_m": 4205.0},
)


# ---------------------------------------------------------------------------
# Paths and small helpers
# ---------------------------------------------------------------------------

def _results_path() -> Path:
    return config.RESULTS_DIR / "dossiers.json"


def _web_path() -> Path:
    return config.WEB_DATA_DIR / "dossiers.json"


def _vetted_path() -> Path:
    return config.RESULTS_DIR / "vetted_raw.json"


def _pixel_path() -> Path:
    return config.RESULTS_DIR / "pixel_check.json"


def _finite(value: Any) -> float | None:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def _utc_iso(t: Time) -> str:
    """ISO UTC timestamp with second precision and a trailing Z."""
    return t.utc.strftime("%Y-%m-%dT%H:%M:%SZ")


def _as_utc_time(value: str | Time | None) -> Time:
    if isinstance(value, Time):
        return value.utc
    if value is None:
        return Time(datetime.now(timezone.utc).replace(second=0, microsecond=0), scale="utc")
    text = str(value).strip()
    if text.endswith("Z"):
        text = text[:-1]
    try:
        return Time(text, scale="utc")
    except ValueError as exc:
        raise ValueError(f"Invalid UTC start time {value!r}; use ISO format, e.g. 2026-12-30T00:00:00Z") from exc


def _fmt_ms(value: float | None) -> str:
    if value is None:
        return "—"
    return f"{value:.2f}" if abs(value) < 10 else f"{value:.1f}"


# ---------------------------------------------------------------------------
# Stellar mass and radial-velocity predictions
# ---------------------------------------------------------------------------

def star_mass_msun(logg: float | None, radius_rsun: float | None) -> float | None:
    """Estimate stellar mass from TIC log g (cm/s^2) and radius (R_sun).

    g = G M / R^2, so M/M_sun = 10^(log g - log g_sun) * (R/R_sun)^2 with
    log g_sun = log10(27400) = 4.4377. Typical uncertainty is about 10-20%.
    """
    lg = _finite(logg)
    radius = _finite(radius_rsun)
    if lg is None or radius is None or radius <= 0 or not (2.0 <= lg <= 6.0):
        return None
    mass = 10.0 ** (lg - math.log10(G_SUN_CGS)) * radius * radius
    return mass if 0.05 <= mass <= 20.0 else None


def rv_amplitudes(period_days: float | None, stellar_mass_msun: float | None) -> dict[str, float | None]:
    """Predicted RV semi-amplitude K (m/s) for circular, edge-on orbits.

    K = 28.4329 m/s * (M_p / M_Jup) * (M_star / M_sun)^(-2/3) * (P / yr)^(-1/3)
    for M_p << M_star.
    """
    period = _finite(period_days)
    mass = _finite(stellar_mass_msun)
    out: dict[str, float | None] = {
        "k_ms_1_mearth": None,
        "k_ms_10_mearth": None,
        "k_ms_1_mjup": None,
    }
    if period is None or mass is None or period <= 0 or mass <= 0:
        return out
    k_jup = (RV_K_JUP_1MSUN_1YR_MS * (mass ** (-2.0 / 3.0))
             * ((period / 365.25) ** (-1.0 / 3.0)))
    out["k_ms_1_mearth"] = k_jup * M_EARTH_IN_MJUP
    out["k_ms_10_mearth"] = k_jup * 10.0 * M_EARTH_IN_MJUP
    out["k_ms_1_mjup"] = k_jup
    return out


def rv_epochs(
    k_ms: float | None,
    precision_ms: float = RV_BENCHMARK_PRECISION_MS,
    detection_sigma: float = RV_DETECTION_SIGMA,
) -> int | None:
    """Minimum evenly sampled epochs for a detection at ``detection_sigma``.

    For a circular orbit with N measurements of precision sigma, the amplitude
    significance is about K * sqrt(N / 2) / sigma, so N = 2 * (n_sigma * sigma / K)^2.
    """
    k = _finite(k_ms)
    if k is None or k <= 0 or precision_ms <= 0 or detection_sigma <= 0:
        return None
    return int(math.ceil(2.0 * (detection_sigma * precision_ms / k) ** 2))


# ---------------------------------------------------------------------------
# Transit predictions and observatory visibility
# ---------------------------------------------------------------------------

def compute_visibility(
    ra_deg: float | None,
    dec_deg: float | None,
    period_days: float | None,
    t0_btjd: float | None,
    duration_hours: float | None,
    start_utc: str | Time | None = None,
    window_days: float = PLANNING_WINDOW_DAYS,
    max_listed: int = MAX_TRANSITS_LISTED,
) -> dict[str, Any]:
    """Predict transits in the window and screen observatory visibility.

    A transit is observable from a site when the target altitude is at least
    ``MIN_TARGET_ALTITUDE_DEG`` and the Sun altitude is at most
    ``MAX_SUN_ALTITUDE_DEG`` at the predicted mid-transit time.
    """
    ra = _finite(ra_deg)
    dec = _finite(dec_deg)
    period = _finite(period_days)
    t0 = _finite(t0_btjd)
    if ra is None or dec is None or period is None or period <= 0 or t0 is None:
        raise ValueError("missing or invalid coordinates or ephemeris for transit prediction")
    dur_h = _finite(duration_hours) or 0.0
    dur_days = max(dur_h, 0.0) / 24.0
    start = _as_utc_time(start_utc)
    window = float(window_days)
    start_tdb_btjd = float(start.tdb.jd) - TESS_BTJD_OFFSET
    end_tdb_btjd = start_tdb_btjd + window
    k0 = int(math.floor((start_tdb_btjd - t0) / period)) + 1
    k1 = int(math.floor((end_tdb_btjd - t0) / period))

    empty = {
        "n_predicted_in_window": 0,
        "n_observable_in_window": 0,
        "next_transit": None,
        "next_observable": [],
        "sites": [
            {
                "id": s["id"], "name": s["name"], "short_name": s["short_name"],
                "country": s["country"], "n_observable": 0,
                "next_observable_utc": None, "max_altitude_deg": None,
            }
            for s in SITES
        ],
        "best_site": None,
        "n_sites_observable": 0,
    }
    if k1 < k0:
        return empty

    ks = np.arange(k0, k1 + 1, dtype=int)
    t0_time = Time(t0 + TESS_BTJD_OFFSET, format="jd", scale="tdb")
    times_tdb = t0_time + (ks * period) * u.day
    times_utc = times_tdb.utc
    coord = SkyCoord(ra * u.deg, dec * u.deg, frame="icrs")
    sun = get_sun(times_tdb)

    arrays: list[dict[str, Any]] = []
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", message="Tried to get polar motions.*")
        for site in SITES:
            location = EarthLocation(
                lat=site["latitude_deg"] * u.deg,
                lon=site["longitude_deg"] * u.deg,
                height=site["elevation_m"] * u.m,
            )
            frame = AltAz(obstime=times_tdb, location=location)
            alt = np.asarray(coord.transform_to(frame).alt.deg, dtype=float)
            sun_alt = np.asarray(sun.transform_to(frame).alt.deg, dtype=float)
            ok = (alt >= MIN_TARGET_ALTITUDE_DEG) & (sun_alt <= MAX_SUN_ALTITUDE_DEG)
            arrays.append({"site": site, "alt": alt, "sun": sun_alt, "ok": ok})

    site_rows: list[dict[str, Any]] = []
    for arr in arrays:
        site = arr["site"]
        ok = arr["ok"]
        idx = np.flatnonzero(ok)
        site_rows.append({
            "id": site["id"], "name": site["name"], "short_name": site["short_name"],
            "country": site["country"],
            "n_observable": int(len(idx)),
            "next_observable_utc": _utc_iso(times_utc[int(idx[0])]) if len(idx) else None,
            "max_altitude_deg": round(float(arr["alt"][idx].max()), 1) if len(idx) else None,
        })
    site_rows.sort(key=lambda s: (-s["n_observable"], -(s["max_altitude_deg"] or 0.0), s["name"]))

    any_ok = np.zeros(len(ks), dtype=bool)
    for arr in arrays:
        any_ok |= arr["ok"]
    n_observable = int(any_ok.sum())

    listed: list[dict[str, Any]] = []
    next_transit: dict[str, Any] | None = None
    for i in range(len(ks)):
        want_detail = (i == 0) or (bool(any_ok[i]) and len(listed) < max_listed)
        if not want_detail:
            continue
        visible: list[dict[str, Any]] = []
        for arr in arrays:
            if arr["ok"][i]:
                alt = float(arr["alt"][i])
                sun_alt = float(arr["sun"][i])
                visible.append({
                    "site_id": arr["site"]["id"],
                    "name": arr["site"]["short_name"],
                    "altitude_deg": round(alt, 1),
                    "airmass": round(1.0 / math.sin(math.radians(alt)), 2),
                    "sun_altitude_deg": round(sun_alt, 1),
                })
        visible.sort(key=lambda s: -s["altitude_deg"])
        mid_utc = _utc_iso(times_utc[i])
        if i == 0:
            next_transit = {
                "epoch": int(ks[0]),
                "mid_utc": mid_utc,
                "observable": bool(visible),
                "n_sites": len(visible),
                "best_site_id": visible[0]["site_id"] if visible else None,
                "best_site": visible[0]["name"] if visible else None,
                "best_altitude_deg": visible[0]["altitude_deg"] if visible else None,
            }
        if visible and len(listed) < max_listed:
            listed.append({
                "epoch": int(ks[i]),
                "mid_utc": mid_utc,
                "start_utc": _utc_iso(times_tdb[i] - (dur_days / 2.0) * u.day if dur_days > 0 else times_tdb[i]),
                "end_utc": _utc_iso(times_tdb[i] + (dur_days / 2.0) * u.day if dur_days > 0 else times_tdb[i]),
                "duration_hours": round(dur_h, 2),
                "n_sites": len(visible),
                "best_site_id": visible[0]["site_id"],
                "best_site": visible[0]["name"],
                "best_altitude_deg": visible[0]["altitude_deg"],
                "sites": visible,
            })
        if i > 0 and len(listed) >= max_listed:
            break

    best = site_rows[0] if site_rows and site_rows[0]["n_observable"] > 0 else None
    return {
        "n_predicted_in_window": int(len(ks)),
        "n_observable_in_window": n_observable,
        "next_transit": next_transit,
        "next_observable": listed,
        "sites": site_rows,
        "best_site": (
            {"id": best["id"], "name": best["name"], "short_name": best["short_name"]}
            if best else None
        ),
        "n_sites_observable": int(sum(1 for s in site_rows if s["n_observable"] > 0)),
    }


# ---------------------------------------------------------------------------
# Imaging assessment
# ---------------------------------------------------------------------------

def imaging_assessment(rec: dict[str, Any], pixel: dict[str, Any] | None) -> dict[str, Any]:
    """Summarise Gaia neighbours, RUWE and the imaging work needed."""
    known = rec.get("known") or {}
    gaia = known.get("gaia_neighbors") or {}
    target = gaia.get("target") or {}
    ruwe = _finite(target.get("ruwe"))
    crowding = _finite(gaia.get("crowding_ratio_21"))
    if crowding is None:
        crowding = 0.0

    neighbors: list[dict[str, Any]] = []
    for nb in gaia.get("neighbors") or []:
        sep = _finite(nb.get("separation_arcsec"))
        if sep is None:
            continue
        neighbors.append({
            "source_id": str(nb.get("source_id")) if nb.get("source_id") is not None else None,
            "separation_arcsec": round(sep, 2),
            "g_mag": _finite(nb.get("g_mag")),
            "delta_g": _finite(nb.get("delta_g")),
            "inside_tess_pixel": bool(sep <= TESS_PIXEL_ARCSEC),
        })
    neighbors.sort(key=lambda n: n["separation_arcsec"])
    inside = [n for n in neighbors if n["inside_tess_pixel"]]
    bright_inside = [
        n for n in inside
        if n["delta_g"] is not None and n["delta_g"] < BRIGHT_NEIGHBOR_DELTA_G
    ]

    vsx: list[dict[str, Any]] = []
    for v in known.get("vsx") or []:
        sep = _finite(v.get("separation_arcsec"))
        vsx.append({
            "name": v.get("name"),
            "type": v.get("type"),
            "period_days": _finite(v.get("period_days")),
            "separation_arcsec": round(sep, 2) if sep is not None else None,
            "inside_tess_pixel": bool(sep is not None and sep <= TESS_PIXEL_ARCSEC),
        })
    asassn: list[dict[str, Any]] = []
    for v in known.get("asassn") or []:
        sep = _finite(v.get("separation_arcsec"))
        asassn.append({
            "name": v.get("name"),
            "type": v.get("type"),
            "separation_arcsec": round(sep, 2) if sep is not None else None,
            "inside_tess_pixel": bool(sep is not None and sep <= TESS_PIXEL_ARCSEC),
        })

    pixel = pixel or {}
    pixel_verdict = pixel.get("verdict")
    flag_codes = [str(f.get("code")) for f in (rec.get("flags") or []) if f.get("code")]
    high_ruwe = bool(ruwe is not None and ruwe > GAIA_RUWE_WARN)
    vsx_inside = [v for v in vsx if v["inside_tess_pixel"]]
    asassn_inside = [v for v in asassn if v["inside_tess_pixel"]]
    centroid_sigma = _finite((rec.get("centroid") or {}).get("significance"))

    findings: list[str] = []
    if high_ruwe:
        findings.append("high_ruwe")
    if bright_inside:
        findings.append("bright_neighbor_inside_pixel")
    elif inside:
        findings.append("faint_neighbor_inside_pixel")
    if vsx_inside:
        findings.append("vsx_neighbor_inside_pixel")
    if asassn_inside:
        findings.append("asassn_neighbor_inside_pixel")
    if pixel_verdict and pixel_verdict != "on_target":
        findings.append(f"pixel_check_{pixel_verdict}")
    if "centroid_high_sigma" in flag_codes:
        findings.append("centroid_warning")

    sentences: list[str] = [
        "High-resolution imaging (speckle or adaptive optics) is needed to rule out a blended "
        "eclipsing binary or a companion inside the TESS aperture (one TESS pixel is about "
        f"{TESS_PIXEL_ARCSEC:.0f} arcsec). Benchmark goal: detect companions "
        f"{IMAGING_CONTRAST_MAG:.0f} magnitudes fainter than the target or brighter "
        f"(Δmag ≥ {IMAGING_CONTRAST_MAG:.0f}) at separations "
        f"{IMAGING_MIN_SEPARATION_ARCSEC:.1f}–{IMAGING_MAX_SEPARATION_ARCSEC:.1f} arcsec, "
        "plus wide-field imaging out to 21 arcsec."
    ]
    if high_ruwe and ruwe is not None:
        sentences.append(
            f"Gaia RUWE is {ruwe:.2f} (above {GAIA_RUWE_WARN:.1f}), which hints at an unresolved "
            "companion; aim for an inner working angle of 0.2 arcsec or better and check line "
            "profiles in RV spectra."
        )
    if bright_inside:
        listed_neighbors = "; ".join(
            f"{n['separation_arcsec']:.1f} arcsec (ΔG {n['delta_g']:.1f})"
            for n in bright_inside[:3] if n["delta_g"] is not None
        )
        sentences.append(
            f"Resolve the Gaia neighbour(s) inside the TESS pixel: {listed_neighbors}. "
            "A bright or moderately bright neighbour can dilute the transit or cause it."
        )
    elif inside:
        nearest = inside[0]
        dg = f" (ΔG {nearest['delta_g']:.1f})" if nearest["delta_g"] is not None else ""
        sentences.append(
            f"{len(inside)} Gaia neighbour(s) lie inside the TESS pixel; the nearest is at "
            f"{nearest['separation_arcsec']:.1f} arcsec{dg}. Check for faint blends."
        )
    else:
        sentences.append("No Gaia DR3 neighbour within 21 arcsec is listed; still check for faint companions.")
    if vsx_inside:
        listed_vsx = "; ".join(
            f"{v['name']} ({v['type'] or 'variable'}"
            + (f", period {v['period_days']:.4f} d" if v["period_days"] else "")
            + f") at {v['separation_arcsec']:.1f} arcsec"
            for v in vsx_inside[:3]
        )
        sentences.append(
            f"VSX lists a variable neighbour inside the aperture: {listed_vsx}. Image it and "
            "check whether the dip is on the target."
        )
    if asassn_inside:
        sentences.append("ASAS-SN lists a variable neighbour inside the aperture; image it to check for blends.")
    if centroid_sigma is not None and "centroid_high_sigma" in flag_codes:
        sentences.append(
            f"The light-centroid test raised a warning ({centroid_sigma:.1f}σ significance); "
            "high-resolution imaging is needed to check for a blend."
        )
    if pixel_verdict == "on_target":
        sentences.append(
            "The pixel-level check found the dimming centroid on the target, but this screening "
            "does not replace high-resolution imaging."
        )
    else:
        sentences.append(
            f"The pixel-level check verdict is {(pixel_verdict or 'missing').replace('_', ' ')}; "
            "centroid and imaging follow-up are needed to confirm the dimming is on the target."
        )

    return {
        "ruwe": ruwe,
        "high_ruwe": high_ruwe,
        "crowding_ratio_21": crowding,
        "close_neighbor_risk": bool(gaia.get("close_neighbor_risk")),
        "n_neighbors_within_pixel": len(inside),
        "neighbors": neighbors,
        "vsx_neighbors": vsx,
        "asassn_neighbors": asassn,
        "pixel_verdict": pixel_verdict,
        "benchmark_contrast_mag": IMAGING_CONTRAST_MAG,
        "benchmark_separation_range_arcsec": [
            IMAGING_MIN_SEPARATION_ARCSEC, IMAGING_MAX_SEPARATION_ARCSEC,
        ],
        "tess_pixel_arcsec": TESS_PIXEL_ARCSEC,
        "findings": findings,
        "needed": " ".join(sentences),
    }


# ---------------------------------------------------------------------------
# Dossier assembly
# ---------------------------------------------------------------------------

def _rv_text(
    period_days: float,
    mass_msun: float | None,
    amps: dict[str, float | None],
    n_epochs: int | None,
    recommended: int | None,
) -> str:
    if mass_msun is None or amps.get("k_ms_10_mearth") is None:
        return (
            "Radial-velocity follow-up is needed to confirm the companion and measure its mass. "
            "The stellar mass could not be derived from TIC log g and radius, so no velocity "
            "amplitude is predicted here; measure the mass with a high-resolution spectrograph "
            "and check stellar activity indicators."
        )
    k1 = _fmt_ms(amps["k_ms_1_mearth"])
    k10 = _fmt_ms(amps["k_ms_10_mearth"])
    kj = _fmt_ms(amps["k_ms_1_mjup"])
    return (
        "Radial-velocity follow-up is needed to confirm the companion and measure its mass. "
        f"For a circular orbit at P = {period_days:.4f} d around a {mass_msun:.2f} M☉ star, the "
        f"predicted stellar velocity wobble (semi-amplitude K) is {k1} m/s for 1 M⊕, {k10} m/s "
        f"for 10 M⊕ and {kj} m/s for 1 M♃. With {RV_BENCHMARK_PRECISION_MS:.1f} m/s per-epoch "
        f"precision, a {RV_DETECTION_SIGMA:.0f}σ detection of a 10 M⊕ companion needs at least "
        f"about {n_epochs} epochs with even phase coverage; plan at least {recommended} spectra "
        "over three or more orbits, including in-transit and out-of-transit points, using a "
        "high-resolution optical spectrograph with about 1.5 m/s stability (for example "
        "ESPRESSO, EXPRES, NEID or MAROON-X). Measure activity indicators and line bisectors to "
        "rule out stellar activity. Real precision depends on the star's rotation, activity and "
        "the instrument."
    )


def build_dossier(rec: dict[str, Any], pixel: dict[str, Any] | None, start_utc: str | Time | None = None) -> dict[str, Any]:
    """Build one follow-up dossier from a vetted planet-candidate record."""
    oid = str(rec.get("id"))
    stellar = rec.get("stellar") or {}
    sig = rec.get("signal") or {}
    ext = rec.get("extension") or {}
    ref = ext.get("refined") or {}
    rp = rec.get("planet_if_on_target") or {}
    known = rec.get("known") or {}
    gaia = known.get("gaia_neighbors") or {}
    gaia_target = gaia.get("target") or {}

    ra = _finite(stellar.get("ra", rec.get("ra")))
    dec = _finite(stellar.get("dec", rec.get("dec")))
    period = _finite(sig.get("period_days"))
    t0 = _finite(sig.get("t0"))
    duration_hours = _finite(ref.get("duration_hours", sig.get("duration_hours"))) or 0.0
    if period is None or period <= 0 or t0 is None:
        raise ValueError(f"{oid}: missing period or mid-transit time for follow-up dossier")

    logg = _finite(stellar.get("logg"))
    radius = _finite(stellar.get("radius_rsun"))
    mass = star_mass_msun(logg, radius)
    amps = rv_amplitudes(period, mass)
    k10 = amps.get("k_ms_10_mearth")
    n_epochs = rv_epochs(k10)
    recommended = max(RV_MIN_RECOMMENDED_EPOCHS, 2 * n_epochs) if n_epochs else None
    rv = {
        "stellar_mass_msun": round(mass, 2) if mass is not None else None,
        "assumptions": (
            "circular orbit, edge-on transit, companion mass much smaller than the star, "
            "stellar mass estimated from TIC log g and radius"
        ),
        "k_ms_1_mearth": round(amps["k_ms_1_mearth"], 3) if amps["k_ms_1_mearth"] is not None else None,
        "k_ms_10_mearth": round(k10, 3) if k10 is not None else None,
        "k_ms_1_mjup": round(amps["k_ms_1_mjup"], 2) if amps["k_ms_1_mjup"] is not None else None,
        "benchmark_mass_mearth": RV_BENCHMARK_MASS_M_EARTH,
        "benchmark_k_ms": round(k10, 3) if k10 is not None else None,
        "benchmark_precision_ms": RV_BENCHMARK_PRECISION_MS,
        "detection_sigma": RV_DETECTION_SIGMA,
        "n_epochs_5sigma": n_epochs,
        "recommended_epochs": recommended,
        "needed": _rv_text(period, mass, amps, n_epochs, recommended),
    }

    imaging = imaging_assessment(rec, pixel)
    transits = compute_visibility(ra, dec, period, t0, duration_hours, start_utc=start_utc)

    secondary = rec.get("secondary") or {}
    centroid = rec.get("centroid") or {}
    dx = _finite(centroid.get("dx"))
    dy = _finite(centroid.get("dy"))
    offset_px = math.hypot(dx, dy) if dx is not None and dy is not None else None
    parallax = _finite(gaia_target.get("parallax_mas"))
    distance_pc = (1000.0 / parallax) if parallax and parallax > 0 else None
    flags = [
        {"code": str(f.get("code")), "severity": f.get("severity"), "detail": f.get("detail")}
        for f in (rec.get("flags") or []) if f.get("code")
    ]
    n_transits_observed = ref.get("n_transits")
    if n_transits_observed is None:
        n_transits_observed = sig.get("n_transits")

    return {
        "id": oid,
        "tic": int(rec["tic"]),
        "label": rec.get("label"),
        "confidence": rec.get("confidence"),
        "not_confirmed": True,
        "ra_deg": ra,
        "dec_deg": dec,
        "tmag": _finite(stellar.get("tmag")),
        "teff_k": _finite(stellar.get("teff")),
        "logg": logg,
        "radius_rsun": radius,
        "stellar_mass_msun": round(mass, 2) if mass is not None else None,
        "gaia_source_id": (str(gaia_target.get("source_id"))
                           if gaia_target.get("source_id") is not None else None),
        "parallax_mas": parallax,
        "distance_pc": round(distance_pc, 1) if distance_pc is not None else None,
        "radius_rearth": _finite(rp.get("radius_rearth")),
        "radius_rjup": _finite(rp.get("radius_rjup")),
        "ephemeris": {
            "period_days": period,
            "t0_btjd": t0,
            "duration_hours": duration_hours,
            "depth_ppm": _finite(sig.get("depth_ppm")),
            "depth_err_ppm": _finite(sig.get("depth_err_ppm")),
            "snr": _finite(sig.get("snr")),
            "n_transits_observed": int(n_transits_observed) if n_transits_observed is not None else None,
            "baseline_days": _finite(rec.get("baseline_days")),
            "sectors": [int(s) for s in (rec.get("sectors_used") or [])],
        },
        "signal_quality": {
            "flags": flags,
            "flag_codes": [f["code"] for f in flags],
            "pixel_verdict": (pixel or {}).get("verdict"),
            "pixel_amplitude_ppm": _finite((pixel or {}).get("amplitude_ppm")),
            "pixel_amplitude_err_ppm": _finite((pixel or {}).get("amplitude_err_ppm")),
            "pixel_flags": [
                str(f.get("code")) for f in ((pixel or {}).get("flags") or []) if f.get("code")
            ],
            "centroid_significance": _finite(centroid.get("significance")),
            "centroid_offset_px": offset_px,
            "secondary_snr_half": _finite(secondary.get("snr_half")),
            "odd_even_sigma": _finite(sig.get("odd_even_sigma")),
            "ruwe": imaging["ruwe"],
        },
        "transits": transits,
        "rv": rv,
        "imaging": imaging,
    }


def _settings() -> dict[str, Any]:
    return {
        "target_label": TARGET_LABEL,
        "planning_window_days": PLANNING_WINDOW_DAYS,
        "max_transits_listed": MAX_TRANSITS_LISTED,
        "min_target_altitude_deg": MIN_TARGET_ALTITUDE_DEG,
        "max_sun_altitude_deg": MAX_SUN_ALTITUDE_DEG,
        "tess_pixel_arcsec": TESS_PIXEL_ARCSEC,
        "rv_benchmark_precision_ms": RV_BENCHMARK_PRECISION_MS,
        "rv_detection_sigma": RV_DETECTION_SIGMA,
        "rv_benchmark_mass_mearth": RV_BENCHMARK_MASS_M_EARTH,
        "rv_min_recommended_epochs": RV_MIN_RECOMMENDED_EPOCHS,
        "imaging_contrast_mag": IMAGING_CONTRAST_MAG,
        "imaging_separation_range_arcsec": [
            IMAGING_MIN_SEPARATION_ARCSEC, IMAGING_MAX_SEPARATION_ARCSEC,
        ],
        "gaia_ruwe_warn": GAIA_RUWE_WARN,
        "bright_neighbor_delta_g": BRIGHT_NEIGHBOR_DELTA_G,
        "sites": [s["id"] for s in SITES],
    }


def _write_payload(payload: dict[str, Any], limit: int | None = None) -> None:
    """Write the payload; limited debug runs never overwrite canonical files."""
    text = json.dumps(json_clean(payload), indent=1)
    if limit is not None:
        dest = config.RESULTS_DIR / f"dossiers.limit{int(limit)}.json"
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(text)
        return
    for dest in (_results_path(), _web_path()):
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(text)


def build_payload(
    start_utc: str | Time | None = None,
    limit: int | None = None,
) -> dict[str, Any]:
    """Build the dossier payload from the cached vetted and pixel-check results."""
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

    pixel_by_id: dict[str, dict[str, Any]] = {}
    pixel_path = _pixel_path()
    if pixel_path.exists():
        try:
            pixel_payload = json.loads(pixel_path.read_text())
            pixel_by_id = {
                str(c.get("id")): c for c in (pixel_payload.get("candidates") or [])
                if c.get("id")
            }
        except Exception:
            pixel_by_id = {}

    start = _as_utc_time(start_utc)
    window = float(PLANNING_WINDOW_DAYS)
    dossiers = [build_dossier(rec, pixel_by_id.get(str(rec.get("id"))), start_utc=start) for rec in records_all]

    counts = {
        "n_candidates": len(dossiers),
        "n_transits_predicted_in_window": int(sum(d["transits"]["n_predicted_in_window"] for d in dossiers)),
        "n_transits_observable_in_window": int(sum(d["transits"]["n_observable_in_window"] for d in dossiers)),
        "n_candidates_with_observable_transit": int(
            sum(1 for d in dossiers if d["transits"]["n_observable_in_window"] > 0)
        ),
        "n_candidates_with_high_ruwe": int(sum(1 for d in dossiers if d["imaging"]["high_ruwe"])),
        "n_candidates_with_neighbor_within_pixel": int(
            sum(1 for d in dossiers if d["imaging"]["n_neighbors_within_pixel"] > 0)
        ),
        "n_candidates_with_pixel_warning": int(
            sum(1 for d in dossiers if d["signal_quality"]["pixel_verdict"] != "on_target")
        ),
    }
    payload: dict[str, Any] = {
        "generated_at": utc_now_iso(),
        "survey_name": getattr(config.DEFAULT_CONFIG, "survey_name", "OpenSpace Observatory TESS FGK survey"),
        "method": METHOD,
        "planning": {
            "start_utc": _utc_iso(start),
            "end_utc": _utc_iso(start + window * u.day),
            "window_days": window,
            "min_target_altitude_deg": MIN_TARGET_ALTITUDE_DEG,
            "max_sun_altitude_deg": MAX_SUN_ALTITUDE_DEG,
            "max_transits_listed": MAX_TRANSITS_LISTED,
            "criteria": (
                "mid-transit target altitude >= 30 deg and Sun altitude <= -12 deg at the "
                "approximate site coordinates; weather, moonlight and telescope limits are ignored"
            ),
            "runtime_s": round(time.time() - t_start, 3),
        },
        "settings": _settings(),
        "sites": [
            {
                "id": s["id"], "name": s["name"], "short_name": s["short_name"],
                "country": s["country"], "latitude_deg": s["latitude_deg"],
                "longitude_deg": s["longitude_deg"], "elevation_m": s["elevation_m"],
            }
            for s in SITES
        ],
        "counts": counts,
        "dossiers": dossiers,
        "notes": [
            "These dossiers are planning aids built from stored ephemerides and public catalogue "
            "checks. No observations are taken or scheduled, and no candidate is a confirmed planet.",
            "Transit times assume a constant period and are predicted from the stored mid-transit "
            "time (BTJD, TDB) and period. Refine the ephemeris with fresh observations; real transit "
            "times can drift if the period is slightly off.",
            "Visibility is a rough screen: target altitude >= 30 deg and Sun altitude <= -12 deg at "
            "predicted mid-transit, using approximate site coordinates. It ignores weather, "
            "moonlight, telescope pointing limits, aperture and instrument availability.",
            "Radial-velocity amplitudes assume a circular orbit, an edge-on transit and a stellar "
            "mass estimated from TIC log g and radius (about 10-20% uncertainty). The 1.5 m/s "
            "per-epoch precision and epoch count are benchmarks, not guarantees.",
            "Imaging goals (detect companions at Delta mag >= 5 at 0.1-1.5 arcsec and out to 21 arcsec) "
            "are screening benchmarks; real requirements depend on the instrument and conditions.",
        ],
    }
    return payload


def run_dossiers(
    limit: int | None = None,
    start_utc: str | Time | None = None,
) -> dict[str, Any]:
    """Build the dossiers and export the payload (always fresh; no network)."""
    t_start = time.time()
    payload = build_payload(start_utc=start_utc, limit=limit)
    _write_payload(payload, limit=limit)
    counts = payload["counts"]
    log.info(
        "Dossiers finished in %.0f s: %d planet candidates, %d observable transits of %d predicted",
        time.time() - t_start, counts["n_candidates"], counts["n_transits_observable_in_window"],
        counts["n_transits_predicted_in_window"],
    )
    return payload
