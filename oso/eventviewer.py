"""Export single-event viewer data for ranked single-transit candidates.

The viewer shows the detrended light curve around the event with the dip
marked, the existing single-event pixel-centroid check, and a follow-up plan
that ranks the pixel-centroid check before radial-velocity work.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import numpy as np

from . import config, longsearch, payloads
from .utils import json_clean, robust_sigma, utc_now_iso

log = logging.getLogger("oso")

SCHEMA_VERSION = 2
METHOD = (
    "For every ranked single-transit candidate, cut the cached Sector light curve "
    "around the event, detrend it with the same long masked filter as the search, and "
    "also export the standard 0.75-day flattened residual. The dip band marks the fitted "
    "trapezoid duration. The pixel-centroid block copies the single-event TPF difference-image "
    "result. The follow-up plan lists the pixel-centroid check first and radial-velocity "
    "monitoring second, each with a priority and reason. Numbers are candidates, not "
    "confirmed planets."
)

NOT_CONFIRMED_NOTE = (
    "These are single dips, not confirmed planets. A single event can come from noise, a "
    "blend, a stellar flare or a systematic. Pixel-centroid and radial-velocity follow-up "
    "are needed before any planet claim."
)


def _results_path() -> Path:
    return config.RESULTS_DIR / "single_event_viewer.json"


def _web_path() -> Path:
    return config.WEB_DATA_DIR / "single_event_viewer.json"


def _bin_curve(t: np.ndarray, y: np.ndarray, bin_days: float = 10.0 / 1440.0) -> dict[str, list[float]]:
    out_t: list[float] = []
    out_y: list[float] = []
    out_e: list[float] = []
    if len(t) == 0:
        return {"t": out_t, "ppm": out_y, "err_ppm": out_e}
    edges = np.arange(float(t[0]), float(t[-1]) + bin_days, bin_days)
    if len(edges) < 2:
        return {"t": out_t, "ppm": out_y, "err_ppm": out_e}
    idx = np.clip(np.digitize(t, edges) - 1, 0, len(edges) - 2)
    for b in range(len(edges) - 1):
        sel = idx == b
        n = int(sel.sum())
        if n == 0:
            continue
        vals = y[sel] * 1e6
        sigma = robust_sigma(vals)
        out_t.append(float(np.median(t[sel])))
        out_y.append(float(np.median(vals)))
        out_e.append(float(sigma / np.sqrt(n)) if np.isfinite(sigma) else 0.0)
    return {"t": out_t, "ppm": out_y, "err_ppm": out_e}


def _follow_up_plan(cand: dict[str, Any], pixel: dict[str, Any] | None) -> dict[str, Any]:
    verdict = (pixel or {}).get("verdict")
    offset_snr = (pixel or {}).get("offset_snr")
    offset_px = (pixel or {}).get("offset_px")
    amp_snr = (pixel or {}).get("amplitude_snr")
    off_target = verdict == "off_target"
    if pixel is None:
        pixel_priority = "high"
        pixel_reason = (
            "No single-event pixel-centroid result is stored for this candidate yet, so an "
            "on-target check is still required."
        )
    elif verdict == "off_target":
        pixel_priority = "low (source appears off target; do not spend RV time before imaging)"
        pixel_reason = (
            f"The difference image places the dimming source off target ({float(offset_px or 0.0):.2f} px, "
            f"{float(offset_snr or 0.0):.1f} sigma). This candidate is not a planet confirmation; "
            "confirm the blend with imaging instead."
        )
    elif verdict == "inconclusive":
        pixel_priority = "high"
        pixel_reason = (
            "The difference image does not detect the dip at 3 sigma, so the current pixel test "
            "cannot say whether the source is on the target."
        )
    else:
        pixel_priority = "high"
        pixel_reason = (
            f"The single-epoch difference image is on target (offset {float(offset_px or 0.0):.2f} px, "
            f"{float(offset_snr or 0.0):.1f} sigma; amplitude SNR {float(amp_snr or 0.0):.1f}). Re-check "
            "with an independent event or a repeat difference image, and obtain high-resolution "
            "imaging for neighbors inside the TESS pixel."
        )
    rv_priority = ("hold until imaging rules out the off-target source" if verdict == "off_target"
                  else "high" if cand.get("planet_like") else "medium")
    rv_reason = (
        f"The event has local SNR {float(cand.get('snr') or 0.0):.1f} and implied radius "
        f"{float(cand.get('implied_radius_rjup') or 0.0):.2f} R_jup if on target. Radial velocity "
        "is needed to reject a blend or stellar event and to test whether the dip comes from a "
        "planetary-mass companion; a single event has no period yet, so observations should be "
        "spread over several weeks and checked for a coherent signal."
    )
    order_note = (
        "The pixel-centroid result is off target, so resolve the blend with imaging first and "
        "do not spend radial-velocity time until that is settled."
        if verdict == "off_target" else
        "Do the pixel-centroid check before requesting radial-velocity time. A centroid or "
        "imaging blend removes the need for RV follow-up."
    )
    confirmation_status = "off_target_not_a_planet_confirmation" if off_target else "not_a_planet_confirmation"
    confirmation_note = (
        "This candidate is off target in the pixel check and is not a planet confirmation. "
        "Do not describe it as a confirmed or likely planet; imaging must rule out the blend first."
        if off_target else
        "This candidate is not a planet confirmation. It is a single dip that needs pixel-centroid and "
        "radial-velocity follow-up before any planet claim."
    )
    return {
        "planet_confirmation": False,
        "confirmation_status": confirmation_status,
        "confirmation_note": confirmation_note,
        "priority_order": ["pixel_centroid", "radial_velocity"],
        "order_note": order_note,
        "pixel_centroid": {
            "priority": pixel_priority,
            "reason": pixel_reason,
            "actions": [
                "Review the stored single-epoch difference image and its control-epoch error.",
                "Look for a repeat dip at the same time in other sectors or in a re-observation.",
                "Obtain high-resolution imaging of neighbors inside the TESS pixel.",
            ],
        },
        "radial_velocity": {
            "priority": rv_priority,
            "reason": rv_reason,
            "actions": [
                "Take several spectra spread over weeks, enough to rule out a stellar blend or activity signal.",
                "Check whether the velocities show a coherent signal at the candidate epoch or a trial period.",
                "Report any velocity variation before calling the event a planet candidate.",
            ],
        },
        "other": [
            "Check whether any other cached sector covers the event time; a non-detection there is "
            "support against a repeating signal, while a missing sector is not.",
            "Keep the light-curve and pixel evidence tied to this candidate ID when files are shared.",
        ],
    }


def _pixel_summary(pixel: dict[str, Any] | None) -> dict[str, Any] | None:
    if pixel is None:
        return None
    sector = (pixel.get("sectors") or [{}])[0]
    return {
        "verdict": pixel.get("verdict"),
        "amplitude_ppm": pixel.get("amplitude_ppm"),
        "amplitude_err_ppm": pixel.get("amplitude_err_ppm"),
        "amplitude_snr": pixel.get("amplitude_snr"),
        "offset_px": pixel.get("offset_px"),
        "offset_err_px": pixel.get("offset_err_px"),
        "offset_arcsec": pixel.get("offset_arcsec"),
        "offset_snr": pixel.get("offset_snr"),
        "pixel_scale_arcsec": pixel.get("pixel_scale_arcsec"),
        "n_controls": sector.get("n_controls"),
        "formal_amplitude_err_ppm": sector.get("formal_amplitude_err_ppm"),
        "in_transit_used": sector.get("in_transit_used"),
        "in_transit_expected": sector.get("in_transit_expected"),
        "tpf_file": sector.get("tpf_file"),
        "tpf_source": sector.get("tpf_source"),
    }


def _viewer_for_candidate(
    cand: dict[str, Any], pixel: dict[str, Any] | None, rank_entry: dict[str, Any] | None,
    search_config: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    tic, sector = int(cand["tic"]), int(cand["sector"])
    tc, t14 = float(cand["tc_btjd"]), float(cand["t14_days"])
    cfg = longsearch._normalise_search_config(search_config)
    files = dict(longsearch.star_sector_files(tic))
    path = files.get(sector)
    if path is None:
        return None
    data = longsearch.load_sector(path)
    if data is None:
        return None
    t_all, y_all = longsearch.detrend_long(
        data["t"], data["flux"], window_days=float(cfg["window_days"]), n_iter=int(cfg["n_iter"])
    )
    resid_all = data["resid"]
    half = max(0.4, 2.5 * t14)
    sel = np.abs(t_all - tc) <= half
    if int(sel.sum()) < 10:
        return None
    t = t_all[sel]
    y_ppm = y_all[sel] * 1e6
    resid_ppm = resid_all[sel] * 1e6
    binned = _bin_curve(t, y_all[sel])
    binned_resid = _bin_curve(t, resid_all[sel])
    follow_up_plan = _follow_up_plan(cand, pixel)
    return {
        "id": cand["id"],
        "tic": tic,
        "star_label": cand.get("star_label"),
        "sector": sector,
        "tc_btjd": tc,
        "t14_days": t14,
        "duration_hours": float(cand.get("duration_hours") or t14 * 24.0),
        "depth_ppm": cand.get("depth_ppm"),
        "depth_err_ppm": cand.get("depth_err_ppm"),
        "snr": cand.get("snr"),
        "resid_snr": cand.get("resid_snr"),
        "implied_radius_rjup": cand.get("implied_radius_rjup"),
        "planet_like": bool(cand.get("planet_like")),
        "classification": cand.get("classification"),
        "flags": list(cand.get("flags") or []),
        "rank": rank_entry.get("rank") if rank_entry else cand.get("rank"),
        "score": rank_entry.get("score") if rank_entry else cand.get("explain_away_score"),
        "score_low": rank_entry.get("score_low") if rank_entry else cand.get("explain_away_score_low"),
        "score_high": rank_entry.get("score_high") if rank_entry else cand.get("explain_away_score_high"),
        "survives_reason": cand.get("survives_reason"),
        "main_risk": cand.get("main_risk"),
        "rank_factors": list(cand.get("rank_factors") or []),
        "multi_sector": cand.get("multi_sector"),
        "window_half_days": float(half),
        "light_curve": {
            "t_btjd": [float(v) for v in t],
            "detrended_ppm": [float(v) for v in y_ppm],
            "residual_ppm": [float(v) for v in resid_ppm],
            "binned_detrended": binned,
            "binned_residual": binned_resid,
        },
        "pixel_check": _pixel_summary(pixel),
        "planet_confirmation": False,
        "confirmation_status": follow_up_plan["confirmation_status"],
        "follow_up_plan": follow_up_plan,
    }


def _viewer_input_signature(
    long_payload: dict[str, Any], pixel_payload: dict[str, Any]
) -> dict[str, Any]:
    """Rows that must match before a cached viewer payload can be reused."""
    pixels_by_id = {(p.get("id"), int(p.get("sector") or 0)): p
                    for p in pixel_payload.get("candidates", [])}
    pixels_by_tic = {(int(p.get("tic") or 0), int(p.get("sector") or 0)): p
                     for p in pixel_payload.get("candidates", [])}
    rank_by_key = {
        (r.get("id"), r.get("sector")): r
        for r in long_payload.get("candidate_ranking") or [] if r.get("kind") == "single_transit"
    }
    rows: list[dict[str, Any]] = []
    for cand in long_payload.get("single_transit_candidates") or []:
        key = (cand.get("id"), cand.get("sector"))
        px = pixels_by_id.get(key) or pixels_by_tic.get(
            (int(cand.get("tic") or 0), int(cand.get("sector") or 0))
        )
        r = rank_by_key.get(key)
        rows.append({
            "id": key[0], "sector": key[1],
            "evidence_fingerprint": cand.get("evidence_fingerprint"),
            "rank": (r or {}).get("rank"),
            "score": (r or {}).get("score"),
            "score_low": (r or {}).get("score_low"),
            "score_high": (r or {}).get("score_high"),
            "pixel_verdict": px.get("verdict") if px else None,
            "pixel_amplitude_ppm": px.get("amplitude_ppm") if px else None,
            "pixel_offset_px": px.get("offset_px") if px else None,
            "pixel_flags": (px or {}).get("flags"),
        })
    search_cfg = longsearch._normalise_search_config((long_payload.get("settings") or {}).get("search_config"))
    return {"candidates": rows, "search_config": search_cfg}


def run_event_viewer(force: bool = False) -> dict[str, Any]:
    """Build results/single_event_viewer.json and its web copy."""
    long_path = config.RESULTS_DIR / "longsearch.json"
    if not long_path.exists():
        raise FileNotFoundError(
            f"No long-search results found at {long_path}; run `python -m oso longsearch` first."
        )
    long_payload = json.loads(long_path.read_text())
    pixel_path = config.RESULTS_DIR / "single_event_pixel.json"
    pixel_payload = json.loads(pixel_path.read_text()) if pixel_path.exists() else {"candidates": []}
    input_signature = _viewer_input_signature(long_payload, pixel_payload)
    search_config = (long_payload.get("settings") or {}).get("search_config")
    out_path = _results_path()
    if out_path.exists() and not force:
        try:
            cached = json.loads(out_path.read_text())
            if (cached.get("schema_version") == SCHEMA_VERSION
                    and cached.get("method") == METHOD
                    and cached.get("input_signature") == input_signature):
                payloads.sync_pair(out_path, _web_path())
                return cached
        except Exception:
            pass
    pixels_by_id = {(p.get("id"), int(p.get("sector") or 0)): p
                    for p in pixel_payload.get("candidates", [])}
    pixels_by_tic = {(int(p.get("tic") or 0), int(p.get("sector") or 0)): p
                     for p in pixel_payload.get("candidates", [])}
    ranking = long_payload.get("candidate_ranking") or []
    rank_by_key = {
        (r.get("id"), r.get("sector")): r for r in ranking if r.get("kind") == "single_transit"
    }
    events: list[dict[str, Any]] = []
    for cand in long_payload.get("single_transit_candidates") or []:
        key = (cand.get("id"), cand.get("sector"))
        pixel = pixels_by_id.get(key) or pixels_by_tic.get((int(cand.get("tic") or 0), int(cand.get("sector") or 0)))
        viewer = _viewer_for_candidate(cand, pixel, rank_by_key.get(key), search_config=search_config)
        if viewer is not None:
            events.append(viewer)
    events.sort(key=lambda e: (e.get("rank") is None, e.get("rank") or 9999, str(e.get("id"))))
    payload = json_clean({
        "schema_version": SCHEMA_VERSION,
        "generated_at": utc_now_iso(),
        "survey_name": long_payload.get("survey_name") or config.DEFAULT_CONFIG.name,
        "method": METHOD,
        "input_signature": input_signature,
        "not_confirmed_note": NOT_CONFIRMED_NOTE,
        "score_uncertainty_method": long_payload.get("score_uncertainty_method"),
        "counts": {
            "n_ranked_single_transits": len(rank_by_key),
            "n_viewers": len(events),
            "n_with_pixel_check": sum(1 for e in events if e.get("pixel_check") is not None),
        },
        "events": events,
    })
    text = json.dumps(payload, indent=1)
    payloads.write_pair_atomic(out_path, _web_path(), text)
    log.info("Event viewer wrote %d events to %s and %s", len(events), out_path, _web_path())
    return payload
