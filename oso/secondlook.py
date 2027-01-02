"""Second-look follow-up: repeat dips and a validation-gated lower-threshold search.

Two jobs are exported to ``results/secondlook.json`` and its web copy:

1. Repeat check for the ranked single events OSO-273 and OSO-045 in TESS
   Sectors 108 and 109. Every peak near their cached light curves is scanned,
   fitted from all durations, and compared with the primary event in depth and
   duration. Dips below the validated detection cut are listed separately and
   are not counted as support.
2. A lower-threshold search of the 193 unflagged survey stars (386 cached
   sectors). Lower matched-filter and detection thresholds are first tested on
   the same 10 pinned sectors and injection grid as the sensitivity pass. A
   variant is accepted only if background coincidences and background sites do
   not rise at any tested depth, recovery does not fall at 300-600-1200 ppm,
   and recovery rises at one of those depths. If no variant passes, the lower
   threshold scan is still recorded as a diagnostic-only search and no event
   is promoted to the ranking.

No event in this payload is a planet confirmation.
"""

from __future__ import annotations

import copy
import hashlib
import json
import logging
import time
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

import numpy as np

from . import commonmode, config, extended, longsearch, payloads, pixel, reviewqueue
from .utils import json_clean, utc_now_iso

log = logging.getLogger("oso")

SCHEMA_VERSION = 3
METHOD = (
    "Second-look pass on ranked single events. Repeat check: scan Sectors 108 and 109 "
    "for OSO-273 and OSO-045 with the same detrending, matched filter and multi-duration "
    "fit as the main search, exclude the primary event, and compare depth and duration "
    "with the primary event. Lower-threshold search: test lower pool and detection SNR "
    "variants on the same 10 pinned sectors and injection grid; accept only variants that "
    "do not raise background coincidences or background sites at any depth, do not lower "
    "300-600-1200 ppm recovery, and raise recovery at one of those depths. Retest the "
    "baseline, the selected variant and every rejected variant on a wider extended grid: "
    "18 real cached sectors (10 pinned plus 8 drawn at random with a fixed seed), 4 positions, "
    "6 durations and 5 depths, plus a noisy-tier stress pass at 6 positions and depths "
    "150/300/600 ppm. The pinned grid alone selects the variant; any rejected variant that "
    "passes the extended grid is reported plainly and stays rejected. Search the 193 "
    "unflagged stars with the selected validated variant; if none passes, run the mildest "
    "lower-threshold variant as diagnostic-only output that is never promoted. All rows "
    "are dips or follow-up targets, never planet confirmations."
)

REPEAT_TARGET_IDS = ("OSO-273", "OSO-045")
REPEAT_SECTORS = (108, 109)
REPEAT_EVENT_SNR_MIN = 5.0
REPEAT_MAX_PEAKS_PER_SECTOR = 18
REPEAT_DEDUPE_DAYS = 0.15
DIAGNOSTIC_MAX_EVENTS = 60
DIAGNOSTIC_MAX_PAIRS = 20
DIAGNOSTIC_VARIANT_NAME = "pool_3.0"

LOWER_THRESHOLD_SPECS: tuple[tuple[str, dict[str, float]], ...] = (
    ("det_6.75", {"pool_snr": 3.5, "detection_snr": 6.75}),
    ("pool_3.0", {"pool_snr": 3.0, "detection_snr": 7.0}),
    ("pool_2.75", {"pool_snr": 2.75, "detection_snr": 7.0}),
    ("pool_3.0_det_6.5", {"pool_snr": 3.0, "detection_snr": 6.5}),
    ("pool_2.75_det_6.0", {"pool_snr": 2.75, "detection_snr": 6.0}),
)


def _results_path() -> Path:
    return config.RESULTS_DIR / "secondlook.json"


def _web_path() -> Path:
    return config.WEB_DATA_DIR / "secondlook.json"


def _threshold_variants(base_config: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    base = longsearch._normalise_search_config(base_config)
    return [(name, {**base, **overrides}) for name, overrides in LOWER_THRESHOLD_SPECS]


def _variant_gain(summary: list[dict[str, Any]]) -> int:
    return sum(int(r["n_recovered"]) for r in summary
               if round(float(r["depth_ppm"])) in (300, 600, 1200))


def _select_validated_variant(tested: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Pick the accepted variant with the largest 300-1200 ppm gain, else None."""
    accepted = [t for t in tested if t.get("decision") == "accepted"]
    if not accepted:
        return None
    return max(accepted, key=lambda t: _variant_gain(t.get("summary") or []))


def _run_variant(
    args: tuple[str, dict[str, Any], list[tuple[int, int, Path]]]
) -> tuple[str, dict[str, Any], list[dict[str, Any]]]:
    name, cfg, selected = args
    out = longsearch._injection_recovery(search_cfg=cfg, include_attenuation=False, selected=selected)
    return name, cfg, out["summary"]


def _validate_lower_thresholds(
    base_config: dict[str, Any],
    baseline_summary: list[dict[str, Any]],
    selected: list[tuple[int, int, Path]] | None = None,
) -> dict[str, Any]:
    """Run every lower-threshold variant on the pinned injection grid."""
    if selected is None:
        selected = longsearch._pick_injection_sectors()
    variants = _threshold_variants(base_config)
    tested: list[dict[str, Any]] = []
    error = None
    try:
        with ProcessPoolExecutor(max_workers=min(4, len(variants))) as pool:
            for name, cfg, summary in pool.map(
                _run_variant, [(n, c, selected) for n, c in variants]
            ):
                decision, reason = longsearch._sensitivity_decision(baseline_summary, summary)
                tested.append({"name": name, "config": cfg, "summary": summary,
                               "decision": decision, "reason": reason, "gain": _variant_gain(summary)})
    except Exception as exc:  # pragma: no cover - depends on process pool availability
        error = f"Lower-threshold validation failed: {exc}"
    best = _select_validated_variant(tested)
    diagnostic = next((t for t in tested if t["name"] == DIAGNOSTIC_VARIANT_NAME), None)
    fallback_cfg = next(
        (cfg for name, cfg in variants if name == DIAGNOSTIC_VARIANT_NAME), variants[0][1]
    )
    diagnostic_cfg = (diagnostic or {}).get("config") or dict(fallback_cfg)
    return {
        "method": (
            "Lower-threshold sensitivity test on the same 10 pinned cached sectors and injection "
            "grid as the main sensitivity pass. Each variant lowers the box matched-filter pool "
            "threshold and/or the local-depth detection threshold. A variant is accepted only if "
            "background coincidences and background sites do not rise at 300, 600, 1200 or 2400 "
            "ppm, recovery does not fall at 300, 600 or 1200 ppm, and recovery rises at one of "
            "those depths. If none passes, the mildest lower-threshold variant is used only for a "
            "diagnostic scan that is never promoted to the ranking."
        ),
        "grid": {
            "n_sectors": len(selected),
            "sectors": [{"sector": s, "tic": tic} for s, tic, _ in selected],
            "positions_fraction": list(longsearch.INJECTION_POSITIONS),
            "durations_hours": [d * 24.0 for d in longsearch.INJECTION_DURATIONS],
            "depths_ppm": [d * 1e6 for d in longsearch.INJECTION_DEPTHS],
        },
        "baseline": baseline_summary,
        "baseline_config": longsearch._normalise_search_config(base_config),
        "variants": tested,
        "accepted": [t["name"] for t in tested if t["decision"] == "accepted"],
        "selected": best["name"] if best else None,
        "selected_config": best["config"] if best else None,
        "diagnostic_config": diagnostic_cfg,
        "diagnostic_variant": (diagnostic or {}).get("name") or DIAGNOSTIC_VARIANT_NAME,
        "error": error,
    }


def _public_event_short(ev: dict[str, Any]) -> dict[str, Any]:
    return {
        "sector": int(ev["sector"]), "tc_btjd": float(ev["tc"]),
        "duration_hours": float(ev["t14"]) * 24.0,
        "depth_ppm": float(ev["depth"]) * 1e6,
        "depth_err_ppm": float(ev["depth_err"]) * 1e6,
        "snr": float(ev["snr"]), "resid_snr": ev.get("resid_snr"),
        "resid_ok": bool(ev.get("resid_ok")),
        "coverage": float(ev.get("coverage") or 0.0),
        "centroid_hard": bool(ev.get("centroid_hard")),
        "common_mode": bool(ev.get("common_mode")),
        "n_coincident": int(ev.get("n_coincident") or 0),
        "flags": list(ev.get("flags") or []),
        "classification": ev.get("classification"),
    }


def _repeat_check(
    cand: dict[str, Any], base_config: dict[str, Any] | None = None,
    coincidence_events: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Scan Sectors 108 and 109 for dips matching a primary ranked event.

    A dip is excluded from repeat support when it is a common-mode event
    (coincident with shallow events in at least three stars of the same sector,
    using the canonical event list as the coincidence pool), when the standard
    0.75-day residual veto fails, or when the light-curve centroid is off target.
    """
    cfg = longsearch._normalise_search_config(base_config)
    tic = int(cand["tic"])
    pool_by_sector: dict[int, list[tuple[str, float]]] = defaultdict(list)
    for other in coincidence_events or []:
        if other.get("star_label") == "known_object":
            continue
        depth_frac = float(other.get("depth_ppm") or 0.0) * 1e-6
        if float(other.get("snr") or 0.0) >= 5.0 and depth_frac < longsearch.COINCIDENCE_MAX_DEPTH:
            pool_by_sector[int(other["sector"])].append((str(other.get("id")), float(other["tc_btjd"])))
    primary = {
        "sector": int(cand["sector"]), "tc_btjd": float(cand["tc_btjd"]),
        "t14": float(cand["t14_days"]), "depth": float(cand["depth_ppm"]) * 1e-6,
        "depth_err": float(cand["depth_err_ppm"]) * 1e-6,
        "duration_hours": float(cand["duration_hours"]),
        "depth_ppm": float(cand["depth_ppm"]), "snr": float(cand["snr"]),
    }
    files = dict(longsearch._star_sector_files(tic))
    events: list[dict[str, Any]] = []
    n_scanned = 0
    sector_reports: list[dict[str, Any]] = []
    for sector in REPEAT_SECTORS:
        path = files.get(int(sector))
        if path is None:
            sector_reports.append({"sector": int(sector), "present": False, "n_peaks_scanned": 0})
            continue
        data = longsearch._load_sector(path)
        if data is None:
            sector_reports.append({"sector": int(sector), "present": False, "n_peaks_scanned": 0})
            continue
        t, y = longsearch.detrend_long(
            data["t"], data["flux"],
            window_days=float(cfg["window_days"]), n_iter=int(cfg["n_iter"]),
        )
        resid = data["resid"]
        peaks = longsearch._scan_sector(t, y, resid, min_snr=float(cfg["pool_snr"]))
        peaks = sorted(peaks, key=lambda p: -float(p["snr_mf"]))[:REPEAT_MAX_PEAKS_PER_SECTOR]
        n_peaks_sector = 0
        found: list[dict[str, Any]] = []
        for peak in peaks:
            ev = longsearch._refine_duration_search(
                t, y, resid, data["cent1"], data["cent2"], peak["tc"], sector,
                aperture_kw=cfg["aperture"],
            )
            if ev is None:
                continue
            n_peaks_sector += 1
            ev["sector"] = int(sector)
            ev["snr_mf"] = float(peak["snr_mf"])
            ev["ephemeris_match"] = None
            longsearch._classify_event({"id": cand["id"], "tic": tic, "label": cand.get("star_label") or "",
                                        "stellar": {}}, ev)
            ev["snr_ok"] = bool(float(ev["snr"]) >= float(cfg["detection_snr"]))
            ev["reported"] = bool(float(ev["snr"]) >= REPEAT_EVENT_SNR_MIN)
            near = {
                star for star, tc in pool_by_sector.get(int(sector), [])
                if star != str(cand["id"])
                and abs(tc - float(ev["tc"])) <= longsearch.COINCIDENCE_WINDOW_DAYS
            }
            if float(ev["depth"]) < longsearch.COINCIDENCE_MAX_DEPTH:
                # Mirror _flag_common_mode: the star itself counts when it is in the pool.
                near.add(str(cand["id"]))
            ev["n_coincident"] = len(near)
            ev["common_mode"] = bool(len(near) >= longsearch.COINCIDENCE_MIN_STARS)
            if ev["common_mode"] and "common_mode" not in ev["flags"]:
                ev["flags"] = list(ev["flags"]) + ["common_mode"]
            is_primary = bool(
                int(sector) == int(cand["sector"])
                and abs(float(ev["tc"]) - primary["tc_btjd"]) <= max(0.15, 1.5 * primary["t14"])
            )
            ev["is_primary_event"] = is_primary
            ev["similar_to_primary"] = bool(
                (not is_primary) and longsearch._pair_duration_ok(primary, ev)
            )
            ev["repeat_candidate"] = bool(
                ev["reported"] and ev["snr_ok"] and ev["resid_ok"]
                and not ev["centroid_hard"] and not ev["common_mode"]
                and ev["similar_to_primary"]
            )
            found.append(ev)
        found.sort(key=lambda e: float(e["tc"]))
        # Deduplicate refined fits for the same dip; keep the highest-SNR fit.
        deduped: list[dict[str, Any]] = []
        for ev in sorted(found, key=lambda e: -float(e["snr"])):
            if any(int(ev["sector"]) == int(prev["sector"])
                   and abs(float(ev["tc"]) - float(prev["tc"])) <= REPEAT_DEDUPE_DAYS
                   for prev in deduped):
                continue
            deduped.append(ev)
        deduped.sort(key=lambda e: float(e["tc"]))
        n_scanned += n_peaks_sector
        sector_reports.append({"sector": int(sector), "present": True, "n_peaks_scanned": n_peaks_sector})
        for ev in deduped:
            if ev["reported"]:
                events.append(ev)
    events.sort(key=lambda e: (int(e["sector"]), float(e["tc"])))
    repeat_candidates = [e for e in events if e["repeat_candidate"]]
    sub_threshold = [
        e for e in events
        if (not e["snr_ok"]) and e["resid_ok"] and not e["centroid_hard"]
        and not e["common_mode"] and e["similar_to_primary"]
    ]
    excluded_similar = [
        e for e in events
        if e["similar_to_primary"] and not e["repeat_candidate"] and (e["common_mode"] or not e["resid_ok"] or e["centroid_hard"])
    ]
    public_events = []
    for ev in events:
        row = _public_event_short(ev)
        row["snr_ok"] = ev["snr_ok"]
        row["common_mode"] = ev["common_mode"]
        row["n_coincident"] = ev["n_coincident"]
        row["is_primary_event"] = ev["is_primary_event"]
        row["similar_to_primary"] = ev["similar_to_primary"]
        row["repeat_candidate"] = ev["repeat_candidate"]
        public_events.append(row)
    if repeat_candidates:
        interpretation = (
            f"{len(repeat_candidates)} dip(s) in Sectors 108/109 pass the detection cut and match the "
            "primary event in depth and duration. This is a follow-up target, not a planet confirmation."
        )
    else:
        if sub_threshold:
            extra = f"{len(sub_threshold)} similar dip(s) fall below the detection cut and are not support."
        elif excluded_similar:
            n_common = sum(1 for e in excluded_similar if e["common_mode"])
            extra = (
                f"{len(excluded_similar)} similar dip(s) were excluded ({n_common} common mode, "
                f"{len(excluded_similar) - n_common} failed the residual or centroid check); none is support."
            )
        else:
            extra = "No similar dip was found in these sectors."
        interpretation = (
            "No dip in Sectors 108 and 109 passes the detection cut and matches the primary event in "
            "depth and duration. " + extra
        )
    return {
        "id": cand["id"], "tic": tic, "primary_event": {
            "sector": primary["sector"], "tc_btjd": primary["tc_btjd"],
            "duration_hours": primary["duration_hours"], "depth_ppm": primary["depth_ppm"],
            "snr": primary["snr"],
        },
        "sectors_checked": list(REPEAT_SECTORS),
        "sector_coverage": longsearch._coverage_map(tic, list(REPEAT_SECTORS)),
        "sector_reports": sector_reports,
        "n_peaks_scanned": int(n_scanned),
        "n_events_snr_ge_5": len(public_events),
        "n_repeat_candidates": len(repeat_candidates),
        "n_similar_sub_threshold": len(sub_threshold),
        "repeat_candidates": [r for r in public_events if r["repeat_candidate"]],
        "events": public_events,
        "interpretation": interpretation,
    }


def _canonical_event_match(ev: dict[str, Any], canonical: list[dict[str, Any]]) -> bool:
    tol = max(0.15, 1.5 * float(ev["t14"]))
    for other in canonical:
        if int(other.get("sector", -1)) != int(ev["sector"]):
            continue
        if str(other.get("id")) != str(ev.get("id")):
            continue
        if abs(float(other.get("tc_btjd", 0.0)) - float(ev["tc"])) <= tol:
            return True
    return False


def _scan_unflagged(
    cfg: dict[str, Any],
    canonical_payload: dict[str, Any],
    unflagged_limit: int | None = None,
    validated: bool = True,
) -> dict[str, Any]:
    """Re-search unflagged survey stars with the active lower-threshold config."""
    t0 = time.time()
    records_all = longsearch._load_longsearch_records(longsearch._vetted_path())
    unflagged = [r for r in records_all if r.get("unflagged_survey")]
    if unflagged_limit is not None:
        unflagged = unflagged[: int(unflagged_limit)]
    records = {str(r["id"]): r for r in unflagged}
    events_by_id: dict[str, list[dict[str, Any]]] = {}
    n_sec = n_raw = n_kept = n_cadences = 0
    for i, rec in enumerate(unflagged):
        oid = str(rec["id"])
        evs, sec, raw, kept, cad = longsearch._search_star(rec, search_config=cfg)
        events_by_id[oid] = evs
        n_sec += sec
        n_raw += raw
        n_kept += kept
        n_cadences += cad
        if (i + 1) % 25 == 0 or (i + 1) == len(unflagged):
            log.info("  secondlook unflagged scan %d/%d stars in %.0f s", i + 1, len(unflagged), time.time() - t0)
    longsearch._flag_common_mode(events_by_id, records)
    detection_snr = float(cfg["detection_snr"])
    reported: list[dict[str, Any]] = []
    for rec in unflagged:
        oid = str(rec["id"])
        for ev in events_by_id.get(oid, []):
            if float(ev["snr"]) < detection_snr:
                continue
            ev["ephemeris_match"] = None
            longsearch._classify_event(rec, ev)
            reported.append(ev)
    reported.sort(key=lambda e: -float(e["snr"]))
    canonical = canonical_payload.get("events") or []
    new_events = [e for e in reported if not _canonical_event_match(e, canonical)]
    class_counts = Counter(str(e.get("classification")) for e in reported)
    new_counts = Counter(str(e.get("classification")) for e in new_events)
    single_new = [e for e in new_events if e.get("classification") == "single_transit_candidate"]

    # Pair new clean events across sectors for the same unflagged star.
    pairs = longsearch._pair_star_events(records, events_by_id, search_config=cfg)
    canonical_pair_keys = {
        (str(c.get("id")), round(float(c.get("period_days") or 0.0), 6))
        for c in canonical_payload.get("long_period_candidates") or []
    }
    new_pairs = [
        c for c in pairs
        if (str(c.get("id")), round(float(c.get("period_days") or 0.0), 6)) not in canonical_pair_keys
    ]
    pair_class_counts = Counter(str(c.get("classification")) for c in pairs)

    public_new: list[dict[str, Any]] = []
    for ev in new_events[:DIAGNOSTIC_MAX_EVENTS]:
        row = longsearch._public_event(ev)
        row["diagnostic_only"] = not validated
        row["promoted"] = False
        row["planet_confirmation"] = False
        row["confirmation_status"] = "not_a_planet_confirmation"
        if row.get("classification") == "single_transit_candidate":
            row["pixel_check"] = {
                "verdict": "not_checked", "status": "pending",
                "note": "Pixel-event check pending; no event here is a planet confirmation.",
            }
        else:
            row["pixel_check"] = {
                "verdict": "not_applicable", "status": "not_a_single_transit_candidate",
                "note": "No pixel-event check: this event is not a single-transit candidate.",
            }
        public_new.append(row)
    public_pairs: list[dict[str, Any]] = []
    for cand in new_pairs[:DIAGNOSTIC_MAX_PAIRS]:
        row = json_clean(cand)
        row["diagnostic_only"] = not validated
        row["promoted"] = False
        row["planet_confirmation"] = False
        row["confirmation_status"] = "not_a_planet_confirmation"
        row["pixel_check"] = {
            "verdict": "not_applicable", "status": "not_a_single_transit_event",
            "note": "No pixel-event check: new long-period pairs are not a single-transit event.",
        }
        public_pairs.append(row)
    common_mode_maps = commonmode.unflagged_maps(
        events_by_id, records, new_events[:DIAGNOSTIC_MAX_EVENTS]
    )
    return json_clean({
        "method": (
            "Every unflagged survey star (193 stars, 386 cached Sectors 108 and 109) is searched "
            "with the lower-threshold variant selected by the validation rule. If no variant is "
            "accepted, the mildest lower-threshold variant is run as a diagnostic only and no "
            "event is promoted. Events are compared with the canonical longsearch event list "
            "(same id, sector and time within 1.5 fitted durations) to identify new dips. New "
            "dips are capped in this payload; all counts cover the full scan."
        ),
        "config": longsearch._normalise_search_config(cfg),
        "status": "computed",
        "n_stars": len(unflagged),
        "n_sectors_searched": int(n_sec),
        "n_cadences": int(n_cadences),
        "n_raw_peaks": int(n_raw),
        "n_kept_peaks": int(n_kept),
        "n_refined_events": int(sum(len(v) for v in events_by_id.values())),
        "n_events_at_detection": len(reported),
        "n_new_events_vs_canonical": len(new_events),
        "n_new_single_transit_candidates": len(single_new),
        "n_new_long_period_candidates": len(new_pairs),
        "new_events": public_new,
        "common_mode_maps": common_mode_maps,
        "new_events_truncated": max(0, len(new_events) - len(public_new)),
        "new_long_period_candidates": public_pairs,
        "new_long_period_candidates_truncated": max(0, len(new_pairs) - len(public_pairs)),
        "events_by_classification_at_detection": dict(sorted(class_counts.items())),
        "new_events_by_classification": dict(sorted(new_counts.items())),
        "long_period_by_classification": dict(sorted(pair_class_counts.items())),
        "runtime_s": float(time.time() - t0),
    })


def _attach_new_event_pixel_checks(
    unflagged: dict[str, Any], validated: bool = True, checker: Any = None
) -> dict[str, Any]:
    """Run the single-event pixel check on new single-transit candidates.

    Every new event keeps explicit confirmation flags and a pixel-check block.
    Events that are not single-transit candidates get a ``not_applicable``
    verdict so the dashboard can always show a pixel verdict and never a
    confirmation.
    """
    check_fn = checker or pixel.check_single_event
    n_checked = 0
    for row in unflagged.get("new_events") or []:
        row["planet_confirmation"] = False
        row["promoted"] = False
        row["diagnostic_only"] = not validated
        if row.get("classification") == "single_transit_candidate":
            rec = {
                "id": row.get("id"), "tic": row.get("tic"),
                "star_label": row.get("star_label"), "sector": row.get("sector"),
                "tc_btjd": row.get("tc_btjd"), "duration_hours": row.get("duration_hours"),
                "t14_days": row.get("t14_days"),
            }
            try:
                res = check_fn(rec)
            except Exception as exc:  # pragma: no cover - defensive around TPF I/O
                res = {"verdict": "no_data", "status": "error", "error": str(exc)}
            # A failed read is an error state, not a localization verdict: do
            # not write a verdict field, and let the queue guard mark it not_checked.
            failed = res.get("status") == "error"
            verdict = None if failed else str(res.get("verdict") or "no_data")
            n_checked += 1
            sectors = res.get("sectors") if isinstance(res.get("sectors"), list) else []
            first_sector = sectors[0] if sectors and isinstance(sectors[0], dict) else {}
            row["pixel_check"] = {
                "status": res.get("status"),
                "amplitude_ppm": res.get("amplitude_ppm"),
                "amplitude_err_ppm": res.get("amplitude_err_ppm"),
                "amplitude_snr": res.get("amplitude_snr"),
                "offset_px": res.get("offset_px"),
                "offset_err_px": res.get("offset_err_px"),
                "offset_snr": res.get("offset_snr"),
                "pixel_scale_arcsec": res.get("pixel_scale_arcsec"),
                "in_transit_used": res.get("in_transit_used"),
                "in_transit_expected": res.get("in_transit_expected"),
                "tpf_source": first_sector.get("tpf_source"),
                "tpf_file": first_sector.get("tpf_file"),
                "error": res.get("error"),
                "note": "Single-event pixel check; this candidate is not a planet confirmation.",
            }
            if verdict is not None:
                row["pixel_check"]["verdict"] = verdict
            row["confirmation_status"] = (
                "off_target_not_a_planet_confirmation" if verdict == "off_target"
                else "not_a_planet_confirmation"
            )
        else:
            row["confirmation_status"] = "not_a_planet_confirmation"
            if not isinstance(row.get("pixel_check"), dict):
                row["pixel_check"] = {
                    "verdict": "not_applicable", "status": "not_a_single_transit_candidate",
                    "note": "No pixel-event check: this event is not a single-transit candidate.",
                }
        row["pixel_check"]["planet_confirmation"] = False
    for pair in unflagged.get("new_long_period_candidates") or []:
        pair["planet_confirmation"] = False
        pair["promoted"] = False
        pair["diagnostic_only"] = not validated
        pair["confirmation_status"] = "not_a_planet_confirmation"
        pair["pixel_check"] = {
            "verdict": "not_applicable", "status": "not_a_single_transit_event",
            "planet_confirmation": False,
            "note": "No pixel-event check: new long-period pairs are not a single-transit event.",
        }
    unflagged["n_new_single_dips_pixel_checked"] = n_checked
    return unflagged


def _input_signature(long_payload: dict[str, Any]) -> dict[str, Any]:
    base_cfg = longsearch._normalise_search_config((long_payload.get("settings") or {}).get("search_config"))
    sens = (long_payload.get("validation") or {}).get("sensitivity_pass") or {}
    rows = [
        {"rank": r.get("rank"), "kind": r.get("kind"), "id": r.get("id"),
         "sector": r.get("sector"), "evidence_fingerprint": r.get("evidence_fingerprint")}
        for r in long_payload.get("candidate_ranking") or []
    ]
    blob = json.dumps(json_clean({
        "method": METHOD, "rows": rows,
        "base_config": base_cfg,
        "sensitivity_baseline": sens.get("baseline"),
        "sensitivity_grid": sens.get("grid"),
        "variants": [{"name": name, "config": cfg} for name, cfg in _threshold_variants(base_cfg)],
        "repeat_sectors": list(REPEAT_SECTORS),
        "repeat_event_snr_min": REPEAT_EVENT_SNR_MIN,
        "repeat_max_peaks_per_sector": REPEAT_MAX_PEAKS_PER_SECTOR,
        "repeat_dedupe_days": REPEAT_DEDUPE_DAYS,
        "repeat_target_ids": list(REPEAT_TARGET_IDS),
        "schema_version": SCHEMA_VERSION,
        "extended_seed": extended.EXTENDED_RANDOM_SEED,
        "extended_random_sectors": extended.EXTENDED_RANDOM_SECTOR_COUNT,
        "extended_durations": list(extended.EXTRA_VALIDATION_DURATIONS),
        "extended_depths": list(extended.EXTENDED_DEPTHS),
        "extended_positions": list(extended.EXTENDED_POSITIONS),
        "extended_noisy_stress_positions": list(extended.NOISY_STRESS_POSITIONS),
        "extended_noisy_stress_depths": list(extended.NOISY_STRESS_DEPTHS),
        "extended_rejected_variants_tested": True,
        "coincidence_window_days": longsearch.COINCIDENCE_WINDOW_DAYS,
        "coincidence_min_stars": longsearch.COINCIDENCE_MIN_STARS,
        "coincidence_max_depth": longsearch.COINCIDENCE_MAX_DEPTH,
        "pixel_method": getattr(pixel, "SINGLE_EVENT_METHOD", "single_event_pixel_check"),
    }), sort_keys=True, separators=(",", ":"))
    return {"sha256": hashlib.sha256(blob.encode("utf-8")).hexdigest(),
            "ranking": rows, "base_config": base_cfg}


def run_secondlook(force: bool = False, unflagged_limit: int | None = None) -> dict[str, Any]:
    """Build results/secondlook.json and its web copy."""
    long_path = config.RESULTS_DIR / "longsearch.json"
    if not long_path.exists():
        raise FileNotFoundError(
            f"No long-search results found at {long_path}; run `python -m oso longsearch` first."
        )
    long_payload = json.loads(long_path.read_text())
    signature = _input_signature(long_payload)
    out_path = _results_path()
    if out_path.exists() and not force and unflagged_limit is None:
        try:
            cached = json.loads(out_path.read_text())
            if (cached.get("schema_version") == SCHEMA_VERSION
                    and cached.get("method") == METHOD
                    and cached.get("input_signature") == signature):
                payloads.sync_pair(out_path, _web_path())
                queue_results = config.RESULTS_DIR / reviewqueue.PAYLOAD_NAME
                queue_web = config.WEB_DATA_DIR / reviewqueue.PAYLOAD_NAME
                if reviewqueue.queue_matches_secondlook(out_path, queue_results):
                    payloads.sync_pair(queue_results, queue_web)
                else:
                    reviewqueue.write_from_secondlook_file(
                        out_path, generated_at=cached.get("generated_at")
                    )
                log.info("Using existing %s; pass --force to rerun", out_path)
                return cached
        except Exception:
            pass
    base_cfg = longsearch._normalise_search_config((long_payload.get("settings") or {}).get("search_config"))
    sens = (long_payload.get("validation") or {}).get("sensitivity_pass") or {}
    baseline_summary = sens.get("baseline")
    if not baseline_summary:
        log.info("  secondlook: computing baseline injection summary for threshold validation")
        baseline_summary = longsearch._injection_recovery(
            search_cfg=base_cfg, include_attenuation=False
        )["summary"]
    log.info("  secondlook: validating lower-threshold variants on the pinned injection grid")
    validation = _validate_lower_thresholds(base_cfg, baseline_summary)
    log.info("  secondlook: extended validation of the selected threshold on more sectors and durations")
    extended_validation = extended.run_extended_validation(
        base_cfg, validation["selected"], validation["selected_config"],
        variants=validation["variants"],
    )
    pinned_selected = validation["selected"] is not None
    validated = bool(pinned_selected and extended_validation.get("accepted"))
    search_cfg = (validation["selected_config"] if validated else validation["diagnostic_config"])
    assert search_cfg is not None
    log.info(
        "  secondlook: lower thresholds %s; scanning unflagged stars with %s config",
        "accepted: " + str(validation["selected"]) if validated else "pinned pass but extended rejected; diagnostic only" if pinned_selected else "all rejected; diagnostic only",
        validation["selected"] if validated else f"diagnostic {validation['diagnostic_variant']}",
    )
    unflagged = _scan_unflagged(
        search_cfg, long_payload, unflagged_limit=unflagged_limit, validated=validated
    )
    _attach_new_event_pixel_checks(unflagged, validated=validated)
    unflagged["validation_passed"] = bool(validated)
    unflagged["extended_validation_passed"] = bool(extended_validation.get("accepted"))
    unflagged["promoted"] = False
    unflagged["promotion_rule"] = (
        "Lower-threshold events are never added to the canonical ranking automatically. They are "
        "follow-up targets only; any candidate must pass the full search, ranking, pixel and "
        "multi-sector checks before it can enter the ranking."
    )
    unflagged["diagnostic_only"] = not validated
    if not validated:
        if pinned_selected:
            unflagged["status"] = "diagnostic_only_extended_validation_failed"
            unflagged["note"] = (
                f"Variant {validation['selected']} passed the 10-sector pinned grid but failed the "
                f"extended validation ({extended_validation.get('comparison', {}).get('reason', 'error')}). "
                "The search is reported for transparency only; none of these dips is validated, and "
                "none is promoted to the ranking or called a candidate or planet confirmation."
            )
        else:
            unflagged["status"] = "diagnostic_only_thresholds_rejected"
            unflagged["note"] = (
                "Every lower-threshold variant failed the background or recovery rule. The search is "
                "reported for transparency only; none of these dips is validated, and none is promoted "
                "to the ranking or called a candidate or planet confirmation."
            )
    else:
        unflagged["status"] = "validated_lower_threshold_not_promoted"
        ext_grid = extended_validation.get("grid") or {}
        unflagged["note"] = (
            f"Variant {validation['selected']} passed the 10-sector pinned grid and the extended "
            f"validation ({ext_grid.get('n_sectors', 0)} sectors, "
            f"{len(ext_grid.get('positions_fraction') or [])} positions, "
            f"{len(ext_grid.get('durations_hours') or [])} durations, "
            f"{len(ext_grid.get('depths_ppm') or [])} depths). New dips are reported as "
            "follow-up targets and are not added to the canonical ranking."
        )
    log.info("  secondlook: repeat checks for %s", ", ".join(REPEAT_TARGET_IDS))
    repeat_checks: list[dict[str, Any]] = []
    single_by_id = {str(s.get("id")): s for s in long_payload.get("single_transit_candidates") or []}
    for target_id in REPEAT_TARGET_IDS:
        cand = single_by_id.get(target_id)
        if cand is None:
            repeat_checks.append({"id": target_id, "error": "No ranked single-transit event is stored for this id.",
                                  "repeat_candidates": [], "events": []})
            continue
        repeat_checks.append(_repeat_check(
            cand, base_config=base_cfg, coincidence_events=long_payload.get("events") or []
        ))
    common_mode_maps = list(unflagged.pop("common_mode_maps", []) or [])
    for check in repeat_checks:
        for ev in check.get("events") or []:
            if (ev.get("similar_to_primary") and not ev.get("repeat_candidate")
                    and (ev.get("common_mode") or not ev.get("resid_ok") or ev.get("centroid_hard"))):
                common_mode_maps.append(commonmode.canonical_map(
                    str(check["id"]), check.get("tic"), ev, long_payload.get("events") or []
                ))
    counts = {
        "n_repeat_targets_checked": len([r for r in repeat_checks if "error" not in r]),
        "n_repeat_candidates": int(sum(int(r.get("n_repeat_candidates") or 0) for r in repeat_checks)),
        "n_repeat_similar_sub_threshold": int(sum(int(r.get("n_similar_sub_threshold") or 0) for r in repeat_checks)),
        "n_unflagged_stars": int(unflagged.get("n_stars") or 0),
        "n_unflagged_new_events": int(unflagged.get("n_new_events_vs_canonical") or 0),
        "n_unflagged_new_single_dips": int(unflagged.get("n_new_single_transit_candidates") or 0),
        "n_unflagged_new_long_period_pairs": int(unflagged.get("n_new_long_period_candidates") or 0),
        "n_lower_threshold_variants_accepted": len(validation["accepted"]),
        "n_new_single_dips_pixel_checked": int(unflagged.get("n_new_single_dips_pixel_checked") or 0),
        "n_common_mode_maps": len(common_mode_maps),
        "n_common_mode_map_mismatches": int(sum(
            1 for m in common_mode_maps if not m.get("matches_n_coincident")
        )),
        "n_extended_validation_sectors": int(extended_validation.get("grid", {}).get("n_sectors") or 0),
        "n_extended_validation_accepted": 1 if extended_validation.get("accepted") else 0,
        "n_extended_validation_variants_tested": int(
            extended_validation.get("grid", {}).get("n_variants_tested") or 0
        ),
        "n_extended_validation_rejected_passing": len(
            extended_validation.get("rejected_variants_passing_extended") or []
        ),
        "n_extended_noisy_stress_sectors": int(
            (extended_validation.get("grid", {}).get("noisy_stress") or {}).get("n_sectors") or 0
        ),
    }
    payload = json_clean({
        "schema_version": SCHEMA_VERSION,
        "generated_at": utc_now_iso(),
        "survey_name": long_payload.get("survey_name") or config.DEFAULT_CONFIG.name,
        "method": METHOD,
        "input_signature": signature,
        "planet_confirmation": False,
        "not_confirmed_note": (
            "Every entry is a dip, a follow-up target or diagnostic output. None is a planet "
            "confirmation. Lower-threshold events are not added to the ranking."
        ),
        "thresholds_validation": validation,
        "extended_validation": extended_validation,
        "common_mode_maps": common_mode_maps,
        "repeat_checks": repeat_checks,
        "unflagged_search": unflagged,
        "counts": counts,
    })
    text = json.dumps(payload, indent=1)
    if unflagged_limit is not None:
        dest = config.RESULTS_DIR / f"secondlook.limit{int(unflagged_limit)}.json"
        payloads.write_text_atomic(dest, text)
        log.info("Limited secondlook written to %s (canonical results untouched)", dest)
        return payload
    payloads.write_pair_atomic(out_path, _web_path(), text)
    reviewqueue.write_queue(
        payload, generated_at=payload["generated_at"],
        source_sha256=hashlib.sha256(text.encode("utf-8")).hexdigest(),
    )
    log.info(
        "Secondlook wrote %d repeat checks and unflagged search (%s): %s",
        counts["n_repeat_targets_checked"], unflagged["status"], counts,
    )
    return payload
