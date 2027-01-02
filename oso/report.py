"""Export survey results, candidate tables, and new-planet catalogues for the web UI."""

from __future__ import annotations

import csv
import json
import math
import shutil
import urllib.parse
from collections import Counter
from pathlib import Path
from typing import Any

from . import catalog, config
from .utils import json_clean, utc_now_iso


def _write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(json_clean(obj), indent=1))


def _candidate_row(rec: dict[str, Any]) -> dict[str, Any]:
    sig = rec.get("signal") or {}
    stellar = rec.get("stellar") or {}
    shape = rec.get("shape") or {}
    sec = rec.get("secondary") or {}
    cent = rec.get("centroid") or {}
    rp = rec.get("planet_if_on_target") or {}
    flags = rec.get("flags") or []
    known = rec.get("known") or {}
    exo = known.get("exofop") or {}
    ext = rec.get("extension") or {}
    ext_initial = ext.get("initial") or {}
    ext_refined = ext.get("refined") or {}
    return {
        "id": rec.get("id"),
        "label": rec.get("label"),
        "confidence": rec.get("confidence"),
        "tic": rec.get("tic"),
        "ra_deg": stellar.get("ra", rec.get("ra")),
        "dec_deg": stellar.get("dec", rec.get("dec")),
        "tmag": stellar.get("tmag"),
        "teff_k": stellar.get("teff"),
        "logg": stellar.get("logg"),
        "radius_rsun": stellar.get("radius_rsun"),
        "period_days": sig.get("period_days"),
        "t0_btjd": sig.get("t0"),
        "duration_hours": sig.get("duration_hours"),
        "depth_ppm": sig.get("depth_ppm"),
        "bls_depth_ppm": sig.get("bls_depth_ppm"),
        "snr": sig.get("snr"),
        "n_transits": sig.get("n_transits"),
        "odd_even_sigma": sig.get("odd_even_sigma"),
        "secondary_snr_half": sec.get("snr_half"),
        "ingress_frac": shape.get("ingress_frac"),
        "centroid_sigma": cent.get("significance"),
        "radius_rearth_if_on_target": rp.get("radius_rearth"),
        "radius_rjup_if_on_target": rp.get("radius_rjup"),
        "sectors": ",".join(str(s) for s in (rec.get("sectors_used") or [])),
        "n_sectors": len(rec.get("sectors_used") or []),
        "n_extra_sectors": ext.get("n_extra_sectors"),
        "baseline_days": rec.get("baseline_days"),
        "baseline_years": (rec.get("baseline_days") or 0.0) / 365.25 if rec.get("baseline_days") else None,
        "extended_status": ext.get("status"),
        "initial_period_days": ext_initial.get("period_days"),
        "refined_period_days": ext_refined.get("period_days"),
        "initial_transits": ext_initial.get("n_transits"),
        "extended_transits": ext_refined.get("n_transits"),
        "exofop_tois": exo.get("tois"), "exofop_ctois": exo.get("ctois"),
        "flag_codes": ";".join(f.get("code", "") for f in flags),
        "reason": rec.get("reason"),
    }


def _recent_planets_payload(planets: list[dict[str, Any]], year_from: int = 2025) -> dict[str, Any]:
    rows = catalog.recent_planets(planets, year_from=year_from)
    keep = [
        "pl_name", "hostname", "tic", "tic_id", "gaia_dr3_id", "ra", "dec", "disc_year",
        "disc_facility", "disc_instrument", "discoverymethod", "pl_orbper", "pl_rade",
        "pl_bmasse", "pl_trandep", "sy_dist", "sy_tmag", "sy_vmag", "st_teff", "st_rad",
        "st_logg", "disc_pubdate", "disc_refname",
    ]
    out_rows = []
    for r in rows:
        row = {k: r.get(k) for k in keep}
        host = r.get("hostname") or r.get("pl_name")
        row["archive_url"] = "https://exoplanetarchive.ipac.caltech.edu/overview/" + urllib.parse.quote(str(host))
        out_rows.append(row)
    years = Counter(int(r["disc_year"]) for r in rows if r.get("disc_year"))
    facilities = Counter(str(r.get("disc_facility") or "Unknown") for r in rows)
    methods = Counter(str(r.get("discoverymethod") or "Unknown") for r in rows)
    return {
        "generated_at": utc_now_iso(),
        "source": "NASA Exoplanet Archive, pscomppars table (confirmed planets only)",
        "note": ("Confirmed planets with discovery year 2025 or 2026 (archive disc_year) present in the public "
                 "NASA Exoplanet Archive when this survey was built. They were discovered by other teams with "
                 "TESS, Gaia, JWST, ground-based facilities and other telescopes; they are not discoveries of "
                 "this project."),
        "year_from": year_from,
        "count": len(out_rows),
        "by_year": [{"year": y, "count": c} for y, c in sorted(years.items())],
        "by_facility": [{"facility": f, "count": c} for f, c in facilities.most_common(15)],
        "by_method": [{"method": m, "count": c} for m, c in methods.most_common()],
        "planets": out_rows,
    }


def _validation_pixel_summary(pixel_check: dict[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(pixel_check, dict):
        return None
    out = {}
    for key in ("method", "status", "sector", "stars", "n_cases", "summary", "controls",
                "runtime_s", "errors"):
        if key in pixel_check:
            out[key] = pixel_check[key]
    noisy = pixel_check.get("noisy_check")
    if isinstance(noisy, dict):
        out["noisy_check"] = {
            k: noisy[k]
            for k in ("method", "status", "seed", "sector", "n_cases", "summary", "controls",
                      "runtime_s", "errors")
            if k in noisy
        }
    real = pixel_check.get("real_neighbor_check")
    if isinstance(real, dict):
        out["real_neighbor_check"] = {
            k: real[k]
            for k in ("method", "status", "seed", "flux_ratio", "seed_offsets", "sector", "n_cases",
                      "summary", "controls", "runtime_s", "errors")
            if k in real
        }
    calibration = pixel_check.get("calibration")
    if isinstance(calibration, dict):
        cal_out = {
            k: calibration[k]
            for k in ("method", "offset_nominal_px", "offset_snr", "caveat")
            if k in calibration
        }
        null = calibration.get("null")
        if isinstance(null, dict):
            cal_out["null"] = {
                k: null[k]
                for k in ("n", "off_target_flags", "off_target_rate", "detected", "detection_rate",
                          "abs_depth_snr_ge_3", "depth_snr_min", "depth_snr_median", "depth_snr_max",
                          "offset_px_median", "offset_px_max", "offset_snr_median", "offset_snr_max",
                          "verdict_counts", "runtime_s")
                if k in null
            }
        elif null is not None:
            cal_out["null"] = null
        out["calibration"] = cal_out
    return out


def _validation_block_summary(block: dict[str, Any] | None) -> dict[str, Any] | None:
    if not block:
        return None
    out = {"method": block.get("method"), "summary": block.get("summary"),
           "runtime_s": block.get("runtime_s")}
    if isinstance(block.get("pixel_check"), dict):
        out["pixel_check"] = _validation_pixel_summary(block["pixel_check"])
    return out


def _validation_blind_summary(blind: dict[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(blind, dict):
        return None
    return {
        k: blind[k]
        for k in ("method", "status", "n_cases", "n_expected", "n_stars", "depths_ppm",
                  "period_bins", "excluded_period_bins", "summary", "runtime_s")
        if k in blind
    }


def _validation_global_blind_summary(block: dict[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(block, dict):
        return None
    return {
        k: block[k]
        for k in ("method", "status", "n_cases", "n_expected", "n_stars", "depths_ppm", "period_bins",
                  "excluded_period_bins", "grid", "summary", "runtime_s")
        if k in block
    }


def _validation_null_grid_summary(grid: dict[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(grid, dict):
        return None
    return {
        k: grid[k]
        for k in ("method", "status", "n_curves", "n_expected", "n_stars", "n_sectors", "n_with_peak",
                  "grid", "top_snr_min", "top_snr_median", "top_snr_max", "thresholds", "errors",
                  "runtime_s")
        if k in grid
    }


def _validation_null_summary(block: dict[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(block, dict):
        return None
    return {
        "method": block.get("method"),
        "thresholds": block.get("thresholds"),
        "survey_grid": _validation_null_grid_summary(block.get("survey_grid")),
        "global_multi_year_grid": _validation_null_grid_summary(block.get("global_multi_year_grid")),
        "runtime_s": block.get("runtime_s"),
    }


def _validation_multi_year_summary(data: dict[str, Any] | None) -> dict[str, Any] | None:
    if not data:
        return None
    return {
        "method": data.get("method"),
        "stars": data.get("stars") or [],
        "planet": _validation_block_summary(data.get("planet")),
        "binary": _validation_block_summary(data.get("binary")),
        "blend": _validation_block_summary(data.get("blend")),
        "blind_discovery": _validation_blind_summary(data.get("blind_discovery")),
        "global_blind": _validation_global_blind_summary(data.get("global_blind")),
        "null_period_search": _validation_null_summary(data.get("null_period_search")),
        "binary_diagnostics": data.get("binary_diagnostics"),
        "runtime_s": data.get("runtime_s"),
    }


_NUMBER_WORDS = {1: "one", 2: "two", 3: "three", 4: "four", 5: "five", 6: "six", 7: "seven", 8: "eight", 9: "nine", 10: "ten"}


def _floor_pct(rate: float | None, digits: int = 1) -> str:
    """Format a rate as a truncated percentage (never rounded up)."""
    if rate is None:
        return "—"
    scale = 10 ** digits
    return f"{math.floor(float(rate) * 100.0 * scale) / scale:.{digits}f}%"


def _fmt(value: Any, digits: int = 2, signed: bool = False) -> str:
    if value is None:
        return "—"
    return f"{float(value):+.{digits}f}" if signed else f"{float(value):.{digits}f}"


def _validation_method_text(validation: dict[str, Any]) -> str:
    my = validation.get("multi_year_injection") or {}
    stars = my.get("stars") or []
    single = (
        "Validation: the same search code is run on known TOIs (positive control) and on real light curves "
        "with synthetic transits injected at 300, 600 and 1200 ppm (single-sector injection-recovery)."
    )
    if not stars:
        return single
    baselines = [float(s.get("baseline_years") or 0.0) for s in stars]
    baseline_text = f"{min(baselines):.1f}-{max(baselines):.1f} yr"
    sector_counts = sorted({len(s.get("sectors") or []) for s in stars})
    sector_text = "/".join(str(n) for n in sector_counts)
    n_word = _NUMBER_WORDS.get(len(stars), str(len(stars)))
    planet = my.get("planet") or {}
    binary = my.get("binary") or {}
    blend = my.get("blend") or {}

    def depths(block: dict[str, Any]) -> str:
        rows = (block.get("summary") or {}).get("by_depth") or []
        parts = [f"{float(r.get('depth_ppm')):g}" for r in rows if r.get("depth_ppm") is not None]
        if len(parts) <= 1:
            return parts[0] if parts else "none"
        return ", ".join(parts[:-1]) + " and " + parts[-1]

    def bins(block: dict[str, Any]) -> str:
        rows = (block.get("summary") or {}).get("by_period") or []
        return ", ".join(str(r.get("period_bin")) for r in rows if r.get("period_bin"))

    ephems = my.get("ephemerides") or []
    periods = [float(e.get("period_days")) for e in ephems if e.get("period_days")]
    ephem_text = f"periods {min(periods):.1f}-{max(periods):.1f} d" if periods else "four period bins"
    transit_parts = []
    for row in (planet.get("summary") or {}).get("by_period") or []:
        vals = [int(e.get("n_transits_covered") or 0) for e in ephems if e.get("period_bin") == row.get("period_bin")]
        if vals:
            lo, hi = min(vals), max(vals)
            transit_parts.append(f"{lo}" if lo == hi else f"{lo}-{hi}")
    transit_text = ("; " + ", ".join(transit_parts) + " covered transits") if transit_parts else ""
    shift = 3.0
    for case in blend.get("cases") or []:
        if case.get("injected_centroid_shift_px") and case.get("injected_depth_ppm"):
            shift = float(case["injected_centroid_shift_px"]) / (float(case["injected_depth_ppm"]) * 1e-6)
            break
    pixel_check = blend.get("pixel_check") or {}
    pixel_overall = (pixel_check.get("summary") or {}).get("overall") or {}
    controls_overall = (pixel_check.get("controls") or {}).get("overall") or {}
    pixel_text = ""
    if pixel_overall.get("n"):
        pixel_text = (
            f" A separate pixel-level difference-image channel on real TPF pixels (Sector "
            f"{pixel_check.get('sector')}; {pixel_overall.get('n')} injected blend cases, one sector per star) "
            f"recovered {pixel_overall.get('pixel_recovered')}/{pixel_overall.get('n')} "
            f"({_floor_pct(pixel_overall.get('pixel_rate'))} truncated) off-target, next to "
            f"{pixel_overall.get('centroid_recovered')}/{pixel_overall.get('n')} "
            f"({_floor_pct(pixel_overall.get('centroid_rate'))} truncated) for the light-curve centroid channel "
            f"on the same cases, and flagged {controls_overall.get('off_target_flags')}/"
            f"{controls_overall.get('n')} on-target planet controls off-target. The neighbour in this idealized "
            "subset is a shifted target PSF added to real TPF pixels with no extra neighbour photon noise; it is "
            "not the candidate pixel screen."
        )
    noisy = pixel_check.get("noisy_check") or {}
    noisy_overall = (noisy.get("summary") or {}).get("overall") or {}
    noisy_controls = (noisy.get("controls") or {}).get("overall") or {}
    noisy_text = ""
    if noisy_overall.get("n"):
        noisy_text = (
            f" A noisy repeat adds independent Gaussian shot noise to the injected component on the same "
            f"{noisy_overall.get('n')} blend cases (base seed {noisy.get('seed')} with per-case offsets): "
            f"{noisy_overall.get('pixel_recovered')}/{noisy_overall.get('n')} "
            f"({_floor_pct(noisy_overall.get('pixel_rate'))} truncated) off-target, with noisy on-target controls "
            f"flagged off-target {noisy_controls.get('off_target_flags')}/{noisy_controls.get('n')} and detected "
            f"{noisy_controls.get('detected')}/{noisy_controls.get('n')} "
            f"({_floor_pct(noisy_controls.get('detection_rate'))} truncated)."
        )
    real = pixel_check.get("real_neighbor_check") or {}
    real_overall = (real.get("summary") or {}).get("overall") or {}
    real_controls = (real.get("controls") or {}).get("overall") or {}
    real_text = ""
    if real_overall.get("n"):
        real_text = (
            f" A real-neighbour repeat adds a continuous source PSF at {real.get('flux_ratio', 2):g} x the target "
            "aperture flux with its own out-of-transit flux and shot noise on the same cases, with the added "
            "source dimming by depth x (1 + ratio) / ratio so the total aperture fractional dip equals the "
            "injected depth: "
            f"{real_overall.get('pixel_recovered')}/{real_overall.get('n')} "
            f"({_floor_pct(real_overall.get('pixel_rate'))} truncated) off-target, with real-neighbour on-target "
            f"controls flagged off-target {real_controls.get('off_target_flags')}/{real_controls.get('n')} and "
            f"detected {real_controls.get('detected')}/{real_controls.get('n')} "
            f"({_floor_pct(real_controls.get('detection_rate'))} truncated). The neighbour PSF is still a shifted "
            "target PSF and the flux ratio is assumed."
        )
    calibration = pixel_check.get("calibration") or {}
    offset = calibration.get("offset_snr") or {}
    off_i = offset.get("off_target_idealized") or {}
    off_n = offset.get("off_target_noisy") or {}
    on_i = offset.get("on_target_idealized") or {}
    on_n = offset.get("on_target_noisy") or {}
    null = calibration.get("null") or {}
    cal_text = ""
    if off_i.get("n"):
        cal_text = (
            f" Offset-SNR calibration against nominal 3 px: off-target median "
            f"{_fmt(off_i.get('offset_px_median'), 4)} px (bias {_fmt(off_i.get('offset_bias_px'), 4, signed=True)} px; "
            f"formal offset error median {_fmt(off_i.get('offset_err_px_median'), 3)} px), offset SNR median "
            f"{_fmt(off_i.get('offset_snr_median'), 1)} but pull within 2 sigma "
            f"{off_i.get('pull_within_2sigma')}/{off_i.get('n')} "
            f"({_floor_pct(off_i.get('pull_within_2sigma_rate'))} truncated), so offset SNR is not an absolute error "
            f"calibration. Noisy off-target: offset median {_fmt(off_n.get('offset_px_median'), 4)} px, offset SNR median "
            f"{_fmt(off_n.get('offset_snr_median'), 1)}, pull within 2 sigma {off_n.get('pull_within_2sigma')}/"
            f"{off_n.get('n')} ({_floor_pct(off_n.get('pull_within_2sigma_rate'))} truncated). On-target idealized/noisy: "
            f"offset median {_fmt(on_i.get('offset_px_median'), 3)}/{_fmt(on_n.get('offset_px_median'), 3)} px, pull within "
            f"2 sigma {on_i.get('pull_within_2sigma')}/{on_i.get('n')} "
            f"({_floor_pct(on_i.get('pull_within_2sigma_rate'))} truncated) and {on_n.get('pull_within_2sigma')}/"
            f"{on_n.get('n')} ({_floor_pct(on_n.get('pull_within_2sigma_rate'))} truncated)."
        )
    if null.get("n"):
        cal_text += (
            f" Null calibration (no injection, {null.get('n')} fixed ephemerides): "
            f"{null.get('off_target_flags')}/{null.get('n')} flagged off-target "
            f"({_floor_pct(null.get('off_target_rate'))} truncated), |depth SNR| >= 3 for "
            f"{null.get('abs_depth_snr_ge_3')}/{null.get('n')}, depth SNR {_fmt(null.get('depth_snr_min'), 1, signed=True)} "
            f"to {_fmt(null.get('depth_snr_max'), 1, signed=True)} (median {_fmt(null.get('depth_snr_median'), 1, signed=True)}), "
            f"offset SNR median {_fmt(null.get('offset_snr_median'), 1)} and max {_fmt(null.get('offset_snr_max'), 1)}; "
            "it uses fixed ephemerides on quiet stars, is separate from the full-grid null period-search block, "
            "and does not confirm candidates."
        )
    blind = my.get("blind_discovery") or {}
    blind_overall = (blind.get("summary") or {}).get("overall") or {}
    planet_rate = ((planet.get("summary") or {}).get("overall") or {}).get("rate")
    blind_text = ""
    if blind_overall.get("n"):
        blind_text = (
            f" A separate blind period-discovery subset ({blind_overall.get('n')} cases at "
            f"{', '.join(f'{float(d):g}' for d in blind.get('depths_ppm') or [])} ppm in bins "
            f"{', '.join(blind.get('period_bins') or [])}; {blind.get('n_stars')} stars) injects unknown "
            "ephemerides, runs the 54-day BLS search, then refines the top power-ranked peak locally on the "
            f"multi-year curve: {blind_overall.get('blind_period_recovered')}/{blind_overall.get('n')} "
            f"({_floor_pct(blind_overall.get('blind_period_rate'))} truncated) recover the injected period within 2%, "
            f"next to known-ephemeris label recovery {blind_overall.get('known_ephemeris_recovered')}/"
            f"{blind_overall.get('n')} ({_floor_pct(blind_overall.get('known_ephemeris_rate'))} truncated) on the same "
            f"cases (full 48-case known-ephemeris rate {_floor_pct(planet_rate)} truncated). Bins "
            f"{', '.join(blind.get('excluded_period_bins') or [])} are excluded from this 54-day subset; the "
            "20-40 d bin is covered by the separate coarse global grid, and labels are not rerun in this subset."
        )
    global_blind = my.get("global_blind") or {}
    global_overall = (global_blind.get("summary") or {}).get("overall") or {}
    global_grid = global_blind.get("grid") or {}
    global_text = ""
    if global_overall.get("n"):
        comp = (global_blind.get("summary") or {}).get("comparison_3_20") or {}
        per_bin = ", ".join(
            f"{r.get('period_bin')} {r.get('recovered')}/{r.get('n')}"
            for r in (global_blind.get("summary") or {}).get("by_period") or [] if r.get("n")
        )
        global_text = (
            f" A separate full multi-year global blind BLS subset covers all four period bins including 20-40 d "
            f"({global_overall.get('n')} cases at "
            f"{', '.join(f'{float(d):g}' for d in global_blind.get('depths_ppm') or [])} ppm; "
            f"{global_blind.get('n_stars')} stars, no excluded bins) on "
            f"{global_grid.get('bin_minutes', 30):g}-minute bins over "
            f"{global_grid.get('pmin_days', 0.5):g}-{global_grid.get('pmax_days', 40):g} d with frequency factor "
            f"{global_grid.get('frequency_factor', 200):g}, one {', '.join(str(x) for x in global_grid.get('durations_days') or [])} d "
            f"duration, {global_grid.get('total_trial_periods', 0):,} trial periods across cases, and top-peak local "
            f"refinement: {global_overall.get('recovered')}/{global_overall.get('n')} "
            f"({_floor_pct(global_overall.get('rate'))} truncated) recover the injected period within 2% "
            f"({per_bin}; runtime {_fmt(global_blind.get('runtime_s'), 1)} s). The 3-20 d subset is "
            f"{comp.get('recovered')}/{comp.get('n')} ({_floor_pct(comp.get('rate'))} truncated), next to "
            f"{comp.get('previous_recovered')}/{comp.get('previous_n')} "
            f"({_floor_pct(comp.get('previous_rate'))} truncated) for the earlier 54-day blind subset on the same "
            f"cases. The grid is about 100x coarser than the survey factor-2 grid, uses a single duration and "
            "top-peak-only refinement, and a full-resolution factor-2 multi-year grid is not run."
        )
    null_search = my.get("null_period_search") or {}
    null_text = ""
    survey_null = null_search.get("survey_grid") or {}
    global_null = null_search.get("global_multi_year_grid") or {}
    if survey_null.get("n_curves"):
        def thresh_text(grid: dict[str, Any]) -> str:
            return ", ".join(
                f">= {float(r.get('threshold')):g}: {r.get('n_above')}/{r.get('n')} "
                f"({_floor_pct(r.get('rate'))} truncated)"
                for r in grid.get("thresholds") or []
            )
        global_null_bits = ""
        if global_null.get("n_curves"):
            global_null_bits = (
                f" On the coarse 0.5-40 d multi-year global grid ({global_null.get('n_curves')} unmodified curves; "
                f"top SNR max {_fmt(global_null.get('top_snr_max'), 2)}): {thresh_text(global_null)}."
            )
        null_text = (
            f" A separate full-grid null period-search calibration runs the real BLS search on unmodified curves "
            f"with no injection: the survey single-sector grid (0.5-13 d, 8 durations, factor 2) on "
            f"{survey_null.get('n_curves')} cached weak-signal curves from {survey_null.get('n_stars')} stars "
            f"({survey_null.get('grid', {}).get('total_trial_periods', 0):,} trials) gives top-peak false-alarm "
            f"rates {thresh_text(survey_null)}.{global_null_bits} The survey grid uses only the cached "
            "weak-signal subset, not the full 356-star survey, because a full run at the measured ~4 s per "
            "curve would take roughly 25 minutes, above the ~10-minute stage cap; the multi-year grid uses "
            "only the quiet multi-year curves available to that block. Unmodified weak-signal curves may "
            "contain real astrophysical signals or variability; it does not confirm any candidate."
        )
    diagnostics = my.get("binary_diagnostics") or {}
    oe = diagnostics.get("odd_even") or {}
    vshape = diagnostics.get("v_shape") or {}
    diag_text = ""
    if oe.get("n") and vshape.get("n"):
        oe_controls = oe.get("controls") or {}
        v_controls = vshape.get("controls") or {}
        diag_text = (
            f" Binary diagnostic replay (flags and labels unchanged): odd/even "
            f"{oe.get('current_recovered')}/{oe.get('n')} ({_floor_pct(oe.get('current_rate'))} truncated) -> "
            f"{oe.get('diagnostic_flagged')}/{oe.get('n')} ({_floor_pct(oe.get('diagnostic_rate'))} truncated), catching "
            f"{oe.get('caught_of_current_misses')}/{oe.get('current_missed')} current misses, "
            f"{oe_controls.get('total_flags')}/{oe_controls.get('total_n')} controls flagged; V-shape "
            f"{vshape.get('current_recovered')}/{vshape.get('n')} ({_floor_pct(vshape.get('current_rate'))} truncated) -> "
            f"{vshape.get('diagnostic_flagged')}/{vshape.get('n')} ({_floor_pct(vshape.get('diagnostic_rate'))} truncated), "
            f"catching {vshape.get('caught_of_current_misses')}/{vshape.get('current_missed')} current misses, "
            f"{v_controls.get('total_flags')}/{v_controls.get('total_n')} controls flagged."
        )
    return (
        f"{single} Multi-year injection-recovery uses {n_word} quiet weak-signal stars with {sector_text} cached "
        f"sectors each ({baseline_text} baselines): planet transits at {depths(planet)} ppm ({ephem_text} across "
        f"bins {bins(planet)}{transit_text}), eclipsing-binary false positives at {depths(binary)} ppm (bins "
        f"{bins(binary)}; secondary eclipse at phase 0.5, odd/even alternating depths, and V-shaped eclipses) "
        f"and blend false positives at {depths(blend)} ppm (bins {bins(blend)}) with an in-transit centroid shift "
        f"of observed depth x {shift:g} px. Signals are re-flattened per sector and vetted and classified at the "
        "known injected ephemeris with the extended-baseline code (the main 256-case block does not rerun period "
        f"discovery); rates are published by depth, period bin and covered-transit count.{pixel_text}{noisy_text}"
        f"{cal_text}{blind_text}{real_text}{global_text}{null_text}{diag_text}"
    )


def _validation_caveat(validation: dict[str, Any] | None) -> str:
    """Caveat text for multi-year validation, keeping old numbers beside new ones."""
    my = (validation or {}).get("multi_year_injection") or {}
    blend = my.get("blend") or {}
    pixel_check = blend.get("pixel_check") or {}
    pixel_overall = (pixel_check.get("summary") or {}).get("overall") or {}
    controls_overall = (pixel_check.get("controls") or {}).get("overall") or {}
    n_pixel = pixel_overall.get("n") or 64
    n_controls = controls_overall.get("n") or 48
    text = (
        "Multi-year injection tests inject known ephemerides into real cached multi-year light curves and measure "
        "the extended-baseline vetting and classification path; the main 256-case block does not rerun period "
        "discovery. The light-curve centroid channel recovers 30/64 blends: shallow blends at 3000-6000 ppm shift "
        "the centroid by only 0.009-0.018 px, below the 0.02 px hard threshold, so all 32 are labelled "
        f"planet_candidate. A pixel-level difference-image channel on the same {n_pixel} injected cases (real Sector "
        f"{pixel_check.get('sector', 108)} TPF pixels, one sector per star) recovers "
        f"{pixel_overall.get('pixel_recovered', '—')}/{n_pixel} off-target and flags "
        f"{controls_overall.get('off_target_flags', '—')}/{n_controls} on-target planet controls off-target. That "
        "idealized channel is a synthetic-neighbour test (a shifted target PSF added to real TPF pixels, with no "
        "extra neighbour photon noise) and it does not change candidate labels or confirm planets."
    )
    noisy = pixel_check.get("noisy_check") or {}
    noisy_overall = (noisy.get("summary") or {}).get("overall") or {}
    noisy_controls = (noisy.get("controls") or {}).get("overall") or {}
    if noisy_overall.get("n"):
        text += (
            f" A noisy repeat adds independent Gaussian shot noise to the injected component on the same cases "
            f"(base seed {noisy.get('seed')} with per-case offsets) and recovers {noisy_overall.get('pixel_recovered')}/"
            f"{noisy_overall.get('n')} ({_floor_pct(noisy_overall.get('pixel_rate'))} truncated) off-target, with "
            f"noisy on-target controls {noisy_controls.get('off_target_flags')}/{noisy_controls.get('n')} flagged "
            f"off-target and {noisy_controls.get('detected')}/{noisy_controls.get('n')} detected."
        )
    real = pixel_check.get("real_neighbor_check") or {}
    real_overall = (real.get("summary") or {}).get("overall") or {}
    real_controls = (real.get("controls") or {}).get("overall") or {}
    if real_overall.get("n"):
        text += (
            f" A real-neighbour repeat adds a continuous source PSF at {real.get('flux_ratio', 2):g} x the target "
            "aperture flux with its own out-of-transit flux and shot noise on the same cases, with the added "
            "source dimming by depth x (1 + ratio) / ratio so the total aperture fractional dip equals the "
            "injected depth: "
            f"{real_overall.get('pixel_recovered')}/{real_overall.get('n')} "
            f"({_floor_pct(real_overall.get('pixel_rate'))} truncated) off-target, with controls "
            f"{real_controls.get('off_target_flags')}/{real_controls.get('n')} flagged off-target and "
            f"{real_controls.get('detected')}/{real_controls.get('n')} detected. This is still a shifted target "
            "PSF with an assumed flux ratio and a single TPF sector per star, not a measured neighbour PSF, and "
            "formal errors still ignore pixel covariance."
        )
    calibration = pixel_check.get("calibration") or {}
    offset = calibration.get("offset_snr") or {}
    off_i = offset.get("off_target_idealized") or {}
    off_n = offset.get("off_target_noisy") or {}
    on_i = offset.get("on_target_idealized") or {}
    on_n = offset.get("on_target_noisy") or {}
    null = calibration.get("null") or {}
    if off_i.get("n"):
        text += (
            f" Against nominal 3 px, off-target offset is median {_fmt(off_i.get('offset_px_median'), 4)} px (bias "
            f"{_fmt(off_i.get('offset_bias_px'), 4, signed=True)} px, formal error median "
            f"{_fmt(off_i.get('offset_err_px_median'), 3)} px): offset SNR median {_fmt(off_i.get('offset_snr_median'), 1)} "
            f"but pull within 2 sigma {off_i.get('pull_within_2sigma')}/{off_i.get('n')} "
            f"({_floor_pct(off_i.get('pull_within_2sigma_rate'))} truncated) idealized and "
            f"{off_n.get('pull_within_2sigma')}/{off_n.get('n')} "
            f"({_floor_pct(off_n.get('pull_within_2sigma_rate'))} truncated) noisy, so formal offset SNR is a "
            f"noise-scale significance, not an absolute error calibration; on-target pull within 2 sigma is "
            f"{on_i.get('pull_within_2sigma')}/{on_i.get('n')} ({_floor_pct(on_i.get('pull_within_2sigma_rate'))} "
            f"truncated) idealized and {on_n.get('pull_within_2sigma')}/{on_n.get('n')} "
            f"({_floor_pct(on_n.get('pull_within_2sigma_rate'))} truncated) noisy."
        )
    if null.get("n"):
        text += (
            f" Null calibration (no injection, {null.get('n')} fixed ephemerides) flags "
            f"{null.get('off_target_flags')}/{null.get('n')} off-target "
            f"({_floor_pct(null.get('off_target_rate'))} truncated) and "
            f"{null.get('abs_depth_snr_ge_3')}/{null.get('n')} with |depth SNR| >= 3; it uses fixed ephemerides on "
            "quiet stars, is separate from the full-grid period-search calibration, and does not confirm any candidate."
        )
    blind = my.get("blind_discovery") or {}
    blind_overall = (blind.get("summary") or {}).get("overall") or {}
    if blind_overall.get("n"):
        text += (
            f" Blind period discovery on a {blind_overall.get('n')}-case subset at "
            f"{', '.join(f'{float(d):g}' for d in blind.get('depths_ppm') or [])} ppm in bins "
            f"{', '.join(blind.get('period_bins') or [])} recovers the injected period within 2% for "
            f"{blind_overall.get('blind_period_recovered')}/{blind_overall.get('n')} "
            f"({_floor_pct(blind_overall.get('blind_period_rate'))} truncated), next to known-ephemeris label "
            f"recovery {blind_overall.get('known_ephemeris_recovered')}/{blind_overall.get('n')} "
            f"({_floor_pct(blind_overall.get('known_ephemeris_rate'))} truncated) on the same cases; this checks "
            f"period recovery only, excludes bins {', '.join(blind.get('excluded_period_bins') or [])} from the "
            "54-day search (the 20-40 d bin is covered by the separate coarse global grid), and does not rerun labels."
        )
    global_blind = my.get("global_blind") or {}
    global_overall = (global_blind.get("summary") or {}).get("overall") or {}
    if global_overall.get("n"):
        comp = (global_blind.get("summary") or {}).get("comparison_3_20") or {}
        per_bin = ", ".join(
            f"{r.get('period_bin')} {r.get('recovered')}/{r.get('n')}"
            for r in (global_blind.get("summary") or {}).get("by_period") or [] if r.get("n")
        )
        text += (
            f" A coarse full multi-year global blind BLS grid covers 0.5-40 d including 20-40 d "
            f"({global_overall.get('n')} cases; {per_bin}; "
            f"{(global_blind.get('grid') or {}).get('total_trial_periods', 0):,} trial periods) and recovers "
            f"{global_overall.get('recovered')}/{global_overall.get('n')} "
            f"({_floor_pct(global_overall.get('rate'))} truncated), versus "
            f"{comp.get('previous_recovered')}/{comp.get('previous_n')} "
            f"({_floor_pct(comp.get('previous_rate'))} truncated) for the 12-case 54-day blind result on 3-20 d; "
            "it uses 30-minute bins, one fixed duration, frequency factor 200 and top-peak-only refinement, so a "
            "full-resolution factor-2 multi-year grid remains untested, only 600 ppm injections are covered, "
            "and labels are not rerun."
        )
    null_search = my.get("null_period_search") or {}
    survey_null = null_search.get("survey_grid") or {}
    global_null = null_search.get("global_multi_year_grid") or {}
    if survey_null.get("n_curves"):
        def caveat_thresh(grid: dict[str, Any]) -> str:
            return ", ".join(
                f">= {float(r.get('threshold')):g}: {r.get('n_above')}/{r.get('n')} "
                f"({_floor_pct(r.get('rate'))} truncated)"
                for r in grid.get("thresholds") or []
            )
        null_bits = ""
        if global_null.get("n_curves"):
            null_bits = (
                f" The coarse 0.5-40 d multi-year null search uses only {global_null.get('n_curves')} curves "
                f"({caveat_thresh(global_null)})."
            )
        text += (
            f" Full-grid null period-search calibration (no injection) gives false-alarm rates "
            f"{caveat_thresh(survey_null)} on the survey single-sector grid for {survey_null.get('n_curves')} "
            f"unmodified weak-signal curves ({survey_null.get('n_stars')} stars, {survey_null.get('n_curves')} "
            f"cached sectors); this is not "
            "the full 356-star survey, and real weak astrophysical signals or variability in those curves cannot "
            f"be separated from algorithmic false alarms.{null_bits} The survey subset was cut to cached "
            "weak-signal sectors because a full 356-star run would take roughly 25 minutes, above the "
            "~10-minute stage cap; the multi-year grid uses only the quiet multi-year curves available to that "
            "block. It does not confirm any candidate."
        )
    diag = my.get("binary_diagnostics") or {}
    oe = diag.get("odd_even") or {}
    vshape = diag.get("v_shape") or {}
    if oe.get("n") and vshape.get("n"):
        oe_controls = oe.get("controls") or {}
        v_controls = vshape.get("controls") or {}
        text += (
            f" Binary diagnostic replay (labels and rules unchanged): odd/even flags "
            f"{oe.get('diagnostic_flagged')}/{oe.get('n')} ({_floor_pct(oe.get('diagnostic_rate'))} truncated) vs "
            f"{oe.get('current_recovered')}/{oe.get('n')} current, catching {oe.get('caught_of_current_misses')}/"
            f"{oe.get('current_missed')} current misses with {oe_controls.get('total_flags')}/"
            f"{oe_controls.get('total_n')} controls flagged; V-shape flags {vshape.get('diagnostic_flagged')}/"
            f"{vshape.get('n')} ({_floor_pct(vshape.get('diagnostic_rate'))} truncated) vs "
            f"{vshape.get('current_recovered')}/{vshape.get('n')} current, catching "
            f"{vshape.get('caught_of_current_misses')}/{vshape.get('current_missed')} current misses with "
            f"{v_controls.get('total_flags')}/{v_controls.get('total_n')} controls flagged. These alternates are "
            "post-hoc, are not adopted classifiers or confirmation rules, and do not prove low false-flag rates on "
            "real variable stars."
        )
    text += (
        " Odd/even and V-shape binary recovery is low: 31/48 (64.5%, truncated) and 22/48 (45.8%), including "
        "V-shape 0/16 at 3000 ppm and 6/16 at 6000 ppm; secondary eclipses recover 48/48."
    )
    return text


def write_report(
    cfg: config.SurveyConfig,
    selection: dict[str, Any],
    records: list[dict[str, Any]],
    stats: dict[str, Any],
    vetted: list[dict[str, Any]],
    validation: dict[str, Any] | None,
    cats: dict[str, Any],
) -> dict[str, Any]:
    """Write results/*.json|csv and copy the web payloads into web/public/data."""
    config.ensure_dirs()
    web_data = config.WEB_DATA_DIR
    web_data.mkdir(parents=True, exist_ok=True)

    vetted_ok = [v for v in vetted if v.get("status") == "ok"]
    label_counts = Counter(v.get("label") for v in vetted_ok)
    conf_counts = Counter(v.get("confidence") for v in vetted_ok)
    planet_candidates = [v for v in vetted_ok if v.get("label") == "planet_candidate"]
    eb_candidates = [v for v in vetted_ok if v.get("label") == "eclipsing_binary_candidate"]
    var_candidates = [v for v in vetted_ok if v.get("label") == "variable_candidate"]

    recent = _recent_planets_payload(cats["planets"], year_from=2025)

    # ---- Extended-baseline summary -----------------------------------------
    exts = [v.get("extension") or {} for v in vetted_ok]
    ext_status = Counter(e.get("status", "missing") for e in exts)
    ext_ok = [e for e in exts if e.get("status") == "ok"]
    baseline_years = sorted((v.get("baseline_days") or 0.0) / 365.25 for v in vetted_ok)
    median_baseline = baseline_years[len(baseline_years) // 2] if baseline_years else 0.0
    label_changes = []
    for v, e in zip(vetted_ok, exts):
        before = (e.get("initial") or {}).get("label")
        if before and before != v.get("label"):
            label_changes.append({"id": v.get("id"), "tic": v.get("tic"), "from": before,
                                  "to": v.get("label"), "confidence": v.get("confidence")})
    extension_block = {
        "survey_sectors": [cfg.companion_sector, cfg.primary_sector],
        "extra_sector_range": [1, cfg.latest_sector - 2],
        "n_targets": len(exts),
        "n_with_extra_sectors": sum(1 for e in exts if (e.get("n_extra_sectors") or 0) > 0),
        "n_without_extra_sectors": ext_status.get("no_extra_sectors", 0),
        "n_extra_light_curves": sum(int(e.get("n_extra_sectors") or 0) for e in exts),
        "n_extra_light_curves_expected": sum(int(e.get("n_extra_sectors_expected") or 0) for e in exts),
        "n_extra_light_curves_failed": sum(len(e.get("extra_failed") or []) for e in exts if e.get("status") != "no_extra_sectors"),
        "status_counts": dict(ext_status),
        "n_revetted_extended": len(ext_ok),
        "n_not_covered": ext_status.get("not_covered", 0),
        "n_no_transit_candidate": ext_status.get("no_transit_candidate", 0),
        "n_targets_more_transits": sum(1 for e in ext_ok if (e.get("new_transits") or 0) > 0),
        "n_targets_fewer_transits": sum(1 for e in ext_ok if (e.get("new_transits") or 0) < 0),
        "n_new_transits": sum(int(e.get("new_transits") or 0) for e in ext_ok if (e.get("new_transits") or 0) > 0),
        "n_lost_transits": sum(-int(e.get("new_transits") or 0) for e in ext_ok if (e.get("new_transits") or 0) < 0),
        "n_net_transits": sum(int(e.get("new_transits") or 0) for e in ext_ok),
        "n_ephemerides_refined": sum(1 for e in ext_ok if e.get("refined")),
        "n_candidates_checked": sum(len(e.get("candidates_evaluated") or []) for e in exts),
        "n_periods_changed": sum(1 for e in ext_ok
                                 if abs(((e.get("refined") or {}).get("period_change_fraction") or 0.0)) > 0.001),
        "n_labels_changed": len(label_changes),
        "label_changes": label_changes,
        "extra_sectors": sorted({int(s) for e in exts for s in (e.get("extra_sectors") or [])}),
        "all_sectors": sorted({int(s) for v in vetted_ok for s in (v.get("sectors_used") or [])}),
        "median_baseline_years": round(median_baseline, 2),
        "max_baseline_years": round(max(baseline_years), 2) if baseline_years else None,
        "n_targets_multi_year": sum(1 for b in baseline_years if b >= 1.0),
        "total_light_curves": 2 * len(records) + sum(int(e.get("n_extra_sectors") or 0) for e in exts),
    }

    survey_block = {
        "name": cfg.name,
        "primary_sector": cfg.primary_sector,
        "companion_sector": cfg.companion_sector,
        "selection": selection,
        "search": stats,
        "followup": {
            "n_vetted": len(vetted),
            "n_vetted_ok": len(vetted_ok),
            "label_counts": dict(label_counts),
            "confidence_counts": dict(conf_counts),
            "n_planet_candidates": len(planet_candidates),
            "n_eclipsing_binary_candidates": len(eb_candidates),
            "n_variable_candidates": len(var_candidates),
            "extension": extension_block,
        },
    }

    summary = {
        "generated_at": utc_now_iso(),
        "survey": survey_block,
        "config": cfg.as_dict(),
        "catalogues": {
            "snapshot": cats["meta"],
            "toi_dispositions": catalog.CatalogIndex(cats["toi"], cats["planets"]).toi_summary(),
            "confirmed_planets_total": len(cats["planets"]),
            "confirmed_planets_2025_2026": recent["count"],
            "confirmed_planets_by_year_2025_2026": recent["by_year"],
        },
        "recent_planets_summary": {
            "count": recent["count"], "by_year": recent["by_year"],
            "by_facility": recent["by_facility"][:8], "by_method": recent["by_method"],
        },
        "validation": (
            {
                "positive_control": validation.get("positive_control", {}).get("summary"),
                "injection_recovery": validation.get("injection_recovery", {}).get("summary"),
                "multi_year_injection": _validation_multi_year_summary(validation.get("multi_year_injection")),
                "generated_at": validation.get("generated_at"),
            } if validation else None
        ),
        "data_sources": [
            {"name": "TESS SPOC 2-minute PDCSAP light curves", "archive": "MAST (bulk scripts + public S3 bucket)",
             "url": "https://archive.stsci.edu/missions/tess/download_scripts/sector/",
             "use": f"Primary survey data: TESS sectors {cfg.companion_sector} and {cfg.primary_sector}"},
            {"name": "TESS SPOC 2-minute light curves, other sectors", "archive": "MAST public S3 bucket",
             "url": "https://archive.stsci.edu/missions/tess/download_scripts/sector/",
             "use": f"Extended baseline: every other public sector from 1 to {cfg.latest_sector - 2} for each flagged star"},
            {"name": "TESS Objects of Interest", "archive": "NASA Exoplanet Archive",
             "url": "https://exoplanetarchive.ipac.caltech.edu/", "use": "Exclusion of known TOI hosts and cross-match"},
            {"name": "Confirmed exoplanets (pscomppars)", "archive": "NASA Exoplanet Archive",
             "url": "https://exoplanetarchive.ipac.caltech.edu/", "use": "Known-planet exclusion and 2025-2026 confirmed-planet catalogue (discovery year 2025-2026)"},
            {"name": "TESS 2-minute target lists", "archive": "MIT TESS Science Office",
             "url": "https://tess.mit.edu/public/target_lists/target_lists.html", "use": "Sector target lists (TIC, Tmag, RA, Dec)"},
            {"name": "Gaia DR3", "archive": "VizieR I/355 + I/358 (CfA mirror); ESA Gaia archive",
             "url": "https://vizier.cfa.harvard.edu/",
             "use": "Neighbour/crowding analysis (I/355/gaiadr3), variability classes (I/358/vclassre) and eclipsing-binary catalogue (I/358/veb)"},
            {"name": "AAVSO VSX", "archive": "VizieR (CfA mirror)", "url": "https://vizier.cfa.harvard.edu/",
             "use": "Known variable-star cross-match"},
            {"name": "ASAS-SN Variable Stars Catalogue", "archive": "VizieR II/366/catv2021",
             "url": "https://vizier.cfa.harvard.edu/", "use": "Known variable-star cross-match"},
            {"name": "ExoFOP-TESS", "archive": "NASA Exoplanet Archive / IPAC",
             "url": "https://exofop.ipac.caltech.edu/tess/", "use": "TOI/CTOI/planet-parameter check on target pages"},
        ],
        "methods": [
            "Sample: TIC targets observed at 2-minute cadence in both TESS sectors 108 and 109, not listed as TOI or confirmed-planet hosts, with Tmag 7-11.5; FITS headers are read with HTTP Range requests and filtered to FGK dwarfs (Teff 4300-6800 K, logg >= 3.9, radius 0.4-1.8 R_sun).",
            "Cleaning: SPOC QUALITY = 0 cadences, finite PDCSAP flux and error, normalized to the median; positive outliers above 6 robust sigma and catastrophic dips below 20% flux are removed.",
            "Detrending: per-sector robust Savitzky-Golay filter (0.75 d window, order 2) with iterative masking of transits and flares.",
            "Search: Box Least Squares (astropy) over 0.5-13 d in the primary sector (0.5-20 d on stitched sectors 108+109 for flagged targets), 8 durations from 0.03 to 0.30 d in the survey and 3 durations (0.08, 0.15, 0.27 d) in the follow-up re-search on the 54-day baseline, SNR objective, with local refinement of the strongest peaks. A star is flagged for follow-up when its strongest primary-sector BLS peak reaches SNR 7.0, or when it shows strong periodic variability (Lomb-Scargle FAP < 1e-6, power > 0.1, amplitude > 1200 ppm). Variability-only stars are capped at the 40 strongest; all flagged stars in this run were followed up.",
            "Follow-up: transit and variability metrics are recomputed on the stitched two-sector light curve (sectors 108+109): per-transit local depths (with fractional RMS scatter and number of individually detected epochs), odd/even test, secondary-eclipse search at phase 0.5 and over up to 71 phases from 0.15 to 0.85 (boxes and local baselines kept at least 2.5 transit durations clear of the primary), out-of-transit folded-curve modulation, trapezoid shape fit, photocenter shift, Keplerian duration check and per-sector depth consistency.",
            f"Extended baseline: every flagged star was searched on MAST for all other public SPOC 2-minute sectors (sectors 1-{cfg.latest_sector - 2}), giving {extension_block['n_extra_light_curves']} extra light curves (0-6 per star; {extension_block['n_with_extra_sectors']} of {extension_block['n_targets']} stars have at least one). Extra sectors were cleaned and flattened in the same way and stitched with sectors 108+109 into one light curve of up to about 8 years.",
            "Period re-check: each 54-day candidate period (primary, 2x primary, alternates and top follow-up BLS peaks) is refined with a local BLS search within +/-1.5% in frequency on the extended baseline (grid step 1/(5T) with a finer zoom around the peak, three durations around the 54-day duration). The candidate with at least two individually detected epochs (depth >= 2.5 sigma) and the highest mean-depth significance is re-vetted with all the same tests on the extended light curve, including the up-to-71-phase secondary scan, shape fit, centroid and per-sector checks. A robust epoch-depth scatter rule is used on long baselines: reduced chi2 > 5 is a hard inconsistency flag only when the epoch-to-epoch RMS scatter also exceeds 25% of the mean depth. If no periodic signal is detected, the refined old-primary ephemeris is still tested when at least two predicted transits have data; candidates whose dips do not repeat are downgraded to inconsistent signals. When the extra sectors add no data at the predicted transit times, the 54-day result is kept marked 'not covered'; stars with no data outside sectors 108-109 keep their 54-day result.",
            "Catalogues: target matched to TOI/planet lists by TIC and coordinates; VSX within 30 arcsec and ASAS-SN within 45 arcsec; Gaia DR3 neighbours within 40 arcsec (crowding and bright-neighbour risk) and Gaia variability classes from VizieR (with ESA TAP as fallback); and ExoFOP-TESS TOI/CTOI/planet counts.",
            "Classification: explicit rule-based labels with recorded flags in priority order: known object, reported candidate, eclipsing-binary candidate, blend candidate, inconsistent signal, planet candidate, variable candidate, weak signal. A planet candidate needs no known-object match, SNR >= 7.5, >= 2 transits, depth <= 3%, implied radius <= 2.5 R_jup, no secondary eclipse (phase 0.5 deeper than 5% of the transit at >4 sigma, or an off-phase scan dip >= 8 sigma and >= 5% deep), no odd/even mismatch, no V-shaped fit at depth > 0.3%, no centroid shift, no close bright Gaia neighbour, and consistent depths across epochs/sectors. 'Strong' further needs SNR >= 10, >= 3 transits, at least two sectors, and no warnings other than crowding, RUWE or duration anomaly. 'Moderate' needs SNR >= 8.5, >= 3 transits, and no two-transit, off-phase-dip, VSX/ASAS-SN neighbour, centroid-significance, out-of-transit-modulation or depth-scatter warning. An odd/even mismatch is hard EB evidence only when the signal is coherent; if depths differ between sectors (>3 sigma and >30%) or the folded out-of-transit curve is modulated (>25% of the transit depth at >5 sigma), the odd/even mismatch is recorded as a warning. Epoch-depth scatter with reduced chi2 > 5 and fractional RMS > 25% of the mean depth is a hard inconsistency flag; chi2 > 3 alone is a warning. Eclipsing-binary candidates are 'strong' with SNR >= 15 and two or more EB indicators, 'moderate' with SNR >= 10; both need >= 2 transits, and confidence is capped at low when the depth or shape is inconsistent across epochs or sectors or when only one transit is observed. Weak signals are below SNR 7.5 or a single transit with no hard flag; stars with strong variability and no stronger transit label become variable candidates.",
            "Alias search (diagnostic): the 29 inconsistent signals are re-searched over all their cached sectors (147 sectors, 2.26 million cadences) with a global Lomb-Scargle variability test (20-minute bins, 0.05-30 d; power >= 0.20, amplitude >= 1000 ppm, variation explained >= 50%, phase scatter <= 45 deg and amplitude in at least 60% of sectors) and a global family of 3,458 alias, harmonic and window-alias periods refined on 10-minute bins. A period resolves the star only with >= 3 covered and >= 3 detected epochs (detection fraction >= 0.25), depth SNR >= 7, no depth scatter, odd/even or sector mismatch, duration <= 0.45 P, no significant non-half-phase dip (SNR >= 5 and depth >= 15% of the primary) and capture of >= 80% of the original detected dips at primary or secondary phase. Outcomes: 12 resolved as coherent variability, 0 as a consistent period, 17 unresolved; labels are unchanged.",
            _validation_method_text(validation or {}),
        ],
        "caveats": [
            "No candidate is a confirmed planet. A planet candidate is a signal that survived automated checks and needs independent follow-up (pixel-level centroid/difference imaging, spectroscopy for radius and mass, and radial-velocity confirmation).",
            "'New' means not found in the TOI and confirmed-planet snapshots, AAVSO VSX, ASAS-SN, Gaia DR3 variability, or ExoFOP TOI/CTOI listings checked at the time of the run. It cannot rule out unpublished analyses, theses or very recent papers.",
            "Only 2-minute SPOC light curves were used: sectors 108 and 109 for the full sample, plus all other public SPOC 2-minute sectors for the flagged stars. TESS full-frame-image (QLP) light curves and Kepler/K2 data were not used. The dedicated single-transit search covers all 1,185 cached sectors of all 356 survey stars (163 flagged plus 193 unflagged with Sectors 108-109 downloaded), and its single-dip injection-recovery is low (1.6% at 300 ppm, 13.3% at 600 ppm, 44.1% at 1200 ppm, 58.3% at 2400 ppm; 25 coincident background events excluded; 53 background sites counted before detection cuts), so shallow single transits are still missed. Sensitivity variants of the detrending window and local-depth aperture did not pass the rule that background counts must not rise while 300-1200 ppm recovery improves, so the baseline is kept. The extended-baseline stage refines periods only within +/-1.5% in frequency of each 54-day candidate period; the separate global period-alias and harmonic search tests 3,458 wider alias and harmonic periods for the 29 inconsistent signals only and does not re-label other stars.",
            "The 29 stars labelled inconsistent_signal were re-searched with a global period-alias and harmonic search over all their cached sectors (147 sectors, 2,256,953 cadences; 3,458 alias and harmonic periods refined and checked). No alias or harmonic period gave consistent dips that capture the original dips: 0 stars are resolved as a consistent period, 12 are resolved as coherent periodic stellar variability (including OSO-045 / TIC 78055898 at 4.02 days, whose 12.9936-day BLS signal is not supported), and 17 remain unresolved. This diagnostic stage does not change any star label, and no candidate is a confirmed planet.",
            _validation_caveat(validation),
            "PDCSAP depths are crowding-corrected, but implied radii still assume the transit occurs on the target star and use the TIC stellar radius. Unresolved companions can bias both.",
            "The secondary-eclipse phase scan tests up to 71 orbital phases (fewer for very short periods where the box is wide compared with the orbit; boxes and baselines kept at least 2.5 durations clear of the primary are excluded), so it carries a look-elsewhere penalty. Dimmer off-phase dips stay a warning; only a dip reaching 8 sigma with at least 5% of the transit depth (too deep for a planet's TESS-band thermal emission) is treated as hard eclipsing-binary evidence.",
            "Catalogue lookups can fail transiently; when a lookup fails the candidate page says so. Missing catalogue data lowers the chance of flagging a known object, so each planet candidate's check list should be inspected.",
        ],
        "disclaimer": "OSO (OpenSpace Observatory) is a public-data research and education project. It does not claim planet discoveries. Any real new world must be confirmed by professional astronomers and announced through the proper channels.",
    }

    candidates_payload = {
        "generated_at": utc_now_iso(),
        "survey_name": cfg.name,
        "counts": dict(label_counts),
        "candidates": vetted,
        "survey_targets": [
            {
                "tic": v.get("tic"), "label": v.get("label"), "confidence": v.get("confidence"),
                "id": v.get("id"),
            } for v in vetted_ok
        ],
    }

    # Write primary result files.
    _write_json(config.RESULTS_DIR / "summary.json", summary)
    _write_json(config.RESULTS_DIR / "candidates.json", candidates_payload)
    _write_json(config.RESULTS_DIR / "recent_planets.json", recent)
    if validation:
        _write_json(config.RESULTS_DIR / "validation.json", validation)
    rows = [_candidate_row(v) for v in vetted_ok]
    if rows:
        with (config.RESULTS_DIR / "candidates.csv").open("w", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
            writer.writeheader()
            writer.writerows(rows)

    # Web payloads.
    _write_json(web_data / "summary.json", summary)
    _write_json(web_data / "candidates.json", candidates_payload)
    _write_json(web_data / "recent_planets.json", recent)
    if validation:
        _write_json(web_data / "validation.json", validation)
    if rows:
        with (web_data / "candidates.csv").open("w", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
            writer.writeheader()
            writer.writerows(rows)

    # Compact target table for transparency and the field map.
    vetted_by_tic = {int(v["tic"]): v for v in vetted_ok}
    target_rows = []
    map_rows = []
    for r in records:
        if r.get("status") != "ok":
            continue
        peaks = (r.get("bls") or {}).get("peaks") or []
        top = peaks[0] if peaks else {}
        ls = r.get("ls") or {}
        stellar = r.get("stellar") or {}
        v = vetted_by_tic.get(int(r.get("tic")))
        target_rows.append({
            "tic": r.get("tic"), "ra": r.get("ra"), "dec": r.get("dec"),
            "tmag": stellar.get("tmag"), "teff_k": stellar.get("teff"), "logg": stellar.get("logg"),
            "radius_rsun": stellar.get("radius_rsun"),
            "n_clean": r.get("n_clean"), "flat_scatter_ppm": r.get("flat_scatter_ppm"),
            "top_bls_period_days": top.get("period"), "top_bls_snr": top.get("depth_snr"),
            "top_bls_depth_ppm": (top.get("depth") * 1e6) if top.get("depth") is not None else None,
            "ls_period_days": ls.get("period"), "ls_power": ls.get("power"),
            "ls_amplitude_ppm": ls.get("amplitude_ppm"),
        })
        map_rows.append({
            "tic": r.get("tic"), "ra": r.get("ra"), "dec": r.get("dec"),
            "tmag": stellar.get("tmag"), "teff": stellar.get("teff"),
            "radius_rsun": stellar.get("radius_rsun"),
            "top_snr": top.get("depth_snr"), "top_period_days": top.get("period"),
            "top_depth_ppm": (top.get("depth") * 1e6) if top.get("depth") is not None else None,
            "ls_amplitude_ppm": ls.get("amplitude_ppm"), "ls_period_days": ls.get("period"),
            "vetted": bool(v), "id": v.get("id") if v else None,
            "label": v.get("label") if v else None, "confidence": v.get("confidence") if v else None,
            "survey_reason": (v.get("survey_reason") if v else None),
        })
    _write_json(web_data / "targets.json", map_rows)
    _write_json(config.RESULTS_DIR / "targets.json", map_rows)
    if target_rows:
        for dest in (config.RESULTS_DIR / "survey_targets_results.csv", web_data / "survey_targets_results.csv"):
            with dest.open("w", newline="") as fh:
                writer = csv.DictWriter(fh, fieldnames=list(target_rows[0].keys()))
                writer.writeheader()
                writer.writerows(target_rows)

    return summary
