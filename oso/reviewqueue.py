"""Review queue export for new lower-threshold dips.

The queue is built from ``secondlook.json``. Every entry keeps the event
fields, the single-event pixel-check block (a default ``not_checked`` block
when missing), the matching cross-star common-mode map, and explicit
not-a-planet-confirmation guards. No value from the source payload can mark an
entry as a planet confirmation.

The canonical export is ``results/review_queue.json`` plus its dashboard copy
``web/public/data/review_queue.json``, written as one versioned pair. A CSV
export with the full common-mode map JSON per row is also available.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import logging
import math
import re
from pathlib import Path
from typing import Any

from . import config, payloads
from .claims import text_has_confirmation_claim
from .utils import json_clean, utc_now_iso

log = logging.getLogger("oso")

SCHEMA_VERSION = 1
PAYLOAD_NAME = "review_queue.json"
GUARD_TEXT = (
    "This queue is not a planet confirmation. No entry in this review queue is a planet "
    "confirmation. Every row is a follow-up target or a diagnostic dip. A pixel verdict, "
    "including on_target, never confirms a planet."
)
NOT_CONFIRMED_NOTE = (
    "All review-queue entries are unconfirmed follow-up targets. New dips are not added "
    "to the canonical ranking and are never shown as planet confirmations."
)
POSITIVE_CONFIRMATION_PHRASES = (
    "planet is confirmed",
    "confirmed as a planet",
    "planet confirmed",
    "confirmed planet candidate",
    "confirmed as an exoplanet",
)
ALLOWED_PIXEL_VERDICTS = {
    "on_target", "off_target", "inconclusive", "no_data", "not_checked", "not_applicable",
}


def _contains_confirmation_claim(text: str) -> bool:
    return text_has_confirmation_claim(text)


SAFE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,64}$")


def _safe_label(value: Any, fallback: str) -> str:
    text = str(value if value is not None else "").strip()
    if not text or _contains_confirmation_claim(text):
        return fallback
    return text


def _safe_id(value: Any, fallback: str = "review-target") -> str:
    text = str(value if value is not None else "").strip()
    if SAFE_ID_RE.fullmatch(text) and not _contains_confirmation_claim(text):
        return text
    return fallback


def _safe_int(value: Any, fallback: int | None = None) -> int | None:
    if isinstance(value, bool) or value is None:
        return fallback
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return fallback


def _safe_float(value: Any, fallback: float | None = None) -> float | None:
    if isinstance(value, bool) or value is None:
        return fallback
    try:
        out = float(value)
    except (TypeError, ValueError, OverflowError):
        return fallback
    return out if math.isfinite(out) else fallback


def _safe_bool(value: Any, fallback: bool | None = False) -> bool | None:
    return value if isinstance(value, bool) else fallback


def result_paths(results_dir: Path | None = None, web_data_dir: Path | None = None) -> tuple[Path, Path]:
    results_dir = Path(results_dir or config.RESULTS_DIR)
    web_data_dir = Path(web_data_dir or config.WEB_DATA_DIR)
    return results_dir / PAYLOAD_NAME, web_data_dir / PAYLOAD_NAME


def event_key(event: dict[str, Any]) -> str:
    safe_id = _safe_id(event.get("id")) 
    sector = _safe_int(event.get("sector"), -1)
    tc = _safe_float(event.get("tc_btjd", event.get("tc")), 0.0)
    return f"{safe_id}-{sector}-{tc:.3f}"


def _safe_pixel_check(raw: Any, classification: str) -> dict[str, Any]:
    src = raw if isinstance(raw, dict) else {}
    verdict = str(src.get("verdict") or "not_checked")
    if verdict not in ALLOWED_PIXEL_VERDICTS:
        verdict = "inconclusive"
    raw_status = src.get("status")
    status = _safe_label(raw_status, "guarded") if raw_status else None
    if not status:
        status = "pending" if verdict == "not_checked" else None
    note = str(src.get("note") or "").strip()
    if _contains_confirmation_claim(note):
        note = ""
    if "not a planet confirmation" not in note.lower():
        note = (note + " " if note else "") + "Not a planet confirmation."
    pc: dict[str, Any] = {
        "verdict": verdict,
        "status": status,
        "note": note,
        "planet_confirmation": False,
    }
    for key in (
        "amplitude_ppm", "amplitude_err_ppm", "amplitude_snr",
        "offset_px", "offset_err_px", "offset_snr", "pixel_scale_arcsec",
    ):
        if key in src:
            pc[key] = _safe_float(src[key], None)
    for key in ("in_transit_used", "in_transit_expected"):
        if key in src:
            pc[key] = _safe_int(src[key], None)
    if "error" in src:
        value = str(src.get("error") or "").strip()
        pc["error"] = value if value and not _contains_confirmation_claim(value) else None
    if "tpf_source" in src and src.get("tpf_source") is not None:
        source = _safe_label(src.get("tpf_source"), "guarded")
        if source in ("cache", "download", "error"):
            pc["tpf_source"] = source
    if "tpf_file" in src and src.get("tpf_file"):
        tpf_file = str(src.get("tpf_file")).strip()
        if SAFE_ID_RE.fullmatch(tpf_file) and not _contains_confirmation_claim(tpf_file):
            pc["tpf_file"] = tpf_file
    if classification != "single_transit_candidate" and verdict == "not_checked":
        pc["verdict"] = "not_applicable"
        pc["status"] = "not_a_single_transit_candidate"
        pc["note"] = "No pixel-event check: this event is not a single-transit candidate. Not a planet confirmation."
    return pc


def _safe_map(raw: dict[str, Any]) -> dict[str, Any]:
    """Keep only known map fields with typed values and no confirmation claim text."""
    stars: list[dict[str, Any]] = []
    raw_stars = raw.get("stars")
    for star in raw_stars if isinstance(raw_stars, list) else []:
        if not isinstance(star, dict):
            continue
        stars.append({
            "id": _safe_id(star.get("id"), "follow-up-target"),
            "tic": _safe_int(star.get("tic"), None),
            "sector": _safe_int(star.get("sector"), -1),
            "tc_btjd": _safe_float(star.get("tc_btjd"), 0.0),
            "offset_hours": _safe_float(star.get("offset_hours"), 0.0),
            "depth_ppm": _safe_float(star.get("depth_ppm"), 0.0),
            "snr": _safe_float(star.get("snr"), 0.0),
            "event_origin": _safe_label(star.get("event_origin"), "event"),
            "is_target": _safe_bool(star.get("is_target"), False),
        })
    map_id = _safe_id(raw.get("id"))
    sector = _safe_int(raw.get("sector"), -1)
    tc = _safe_float(raw.get("tc_btjd"), 0.0)
    map_key = _safe_id(raw.get("key"), f"{map_id}-{sector}-{tc:.3f}")
    return {
        "key": map_key,
        "id": map_id,
        "kind": _safe_label(raw.get("kind"), "follow_up_target"),
        "tic": _safe_int(raw.get("tic"), None),
        "sector": sector,
        "tc_btjd": tc,
        "depth_ppm": _safe_float(raw.get("depth_ppm"), 0.0),
        "snr": _safe_float(raw.get("snr"), 0.0),
        "n_coincident": _safe_int(raw.get("n_coincident"), 0),
        "n_stars_mapped": _safe_int(raw.get("n_stars_mapped"), len(stars)),
        "matches_n_coincident": _safe_bool(raw.get("matches_n_coincident"), False),
        "window_days": _safe_float(raw.get("window_days"), 0.0),
        "min_stars": _safe_int(raw.get("min_stars"), 0),
        "max_depth_fraction": _safe_float(raw.get("max_depth_fraction"), 0.0),
        "pool": _safe_label(raw.get("pool"), "event_pool"),
        "summary": _safe_label(raw.get("summary"), "Cross-star common-mode map; follow-up target only."),
        "stars": stars,
    }


def _confirmation_status(classification: str, verdict: str) -> str:
    if classification == "single_transit_candidate" and verdict == "off_target":
        return "off_target_not_a_planet_confirmation"
    return "not_a_planet_confirmation"


def _map_index(maps: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for m in maps:
        if not isinstance(m, dict):
            continue
        key = event_key({"id": m.get("id"), "sector": m.get("sector"), "tc_btjd": m.get("tc_btjd")})
        out[key] = m
    return out


def _nearest_map(event: dict[str, Any], maps: list[dict[str, Any]]) -> dict[str, Any] | None:
    best = None
    best_dt = None
    for m in maps:
        if not isinstance(m, dict):
            continue
        if _safe_id(m.get("id")) != _safe_id(event.get("id")):
            continue
        if _safe_int(m.get("sector"), -2) != _safe_int(event.get("sector"), -1):
            continue
        dt = abs(_safe_float(m.get("tc_btjd"), 0.0) - _safe_float(event.get("tc_btjd"), 0.0))
        if dt <= 0.01 and (best_dt is None or dt < best_dt):
            best, best_dt = m, dt
    return best


def build_queue(
    secondlook_payload: dict[str, Any],
    generated_at: str | None = None,
    source_sha256: str | None = None,
) -> dict[str, Any]:
    """Build the guarded review queue from a secondlook payload."""
    unflagged = secondlook_payload.get("unflagged_search") or {}
    events = unflagged.get("new_events") or []
    maps = [_safe_map(m) for m in (secondlook_payload.get("common_mode_maps") or [])
            if isinstance(m, dict)]
    by_key = _map_index(maps)
    entries: list[dict[str, Any]] = []
    used_map_keys: set[str] = set()
    for raw in events:
        if not isinstance(raw, dict):
            continue
        raw_key = event_key(raw)
        safe_id = _safe_id(raw.get("id"))
        sector = _safe_int(raw.get("sector"), -1)
        tc_btjd = _safe_float(raw.get("tc_btjd"), 0.0)
        key = f"{safe_id}-{sector}-{tc_btjd:.3f}"
        event_map = by_key.get(raw_key) or _nearest_map(raw, maps)
        map_key = event_key(event_map) if event_map else None
        if map_key:
            used_map_keys.add(map_key)
        classification = _safe_label(raw.get("classification"), "follow_up_target")
        if classification in ("confirmed", "confirmed_planet", "planet_confirmed"):
            classification = "follow_up_target"
        pixel = _safe_pixel_check(raw.get("pixel_check"), classification)
        verdict = str(pixel["verdict"])
        raw_flags = raw.get("flags") or []
        flags = [
            _safe_label(flag, "guarded")
            for flag in (raw_flags if isinstance(raw_flags, list) else [])
        ]
        entry = {
            "key": key,
            "id": safe_id,
            "tic": _safe_int(raw.get("tic"), None),
            "star_label": (_safe_label(raw.get("star_label"), "follow_up_target")
                           if raw.get("star_label") else None),
            "sector": sector,
            "tc_btjd": tc_btjd,
            "duration_hours": _safe_float(raw.get("duration_hours"), 0.0),
            "t14_days": _safe_float(raw.get("t14_days"), None),
            "depth_ppm": _safe_float(raw.get("depth_ppm"), 0.0),
            "depth_err_ppm": _safe_float(raw.get("depth_err_ppm"), None),
            "snr": _safe_float(raw.get("snr"), 0.0),
            "resid_snr": _safe_float(raw.get("resid_snr"), None),
            "resid_ok": _safe_bool(raw.get("resid_ok"), None),
            "coverage": _safe_float(raw.get("coverage"), None),
            "centroid_hard": _safe_bool(raw.get("centroid_hard"), None),
            "common_mode": _safe_bool(raw.get("common_mode"), None),
            "n_coincident": _safe_int(raw.get("n_coincident"), None),
            "flags": flags,
            "classification": classification,
            "diagnostic_only": _safe_bool(raw.get("diagnostic_only"), False),
            "promoted": False,
            "planet_confirmation": False,
            "confirmation_status": _confirmation_status(classification, verdict),
            "pixel_check": pixel,
            "common_mode_map": event_map,
            "common_mode_map_key": map_key,
            "common_mode_map_attached": bool(event_map),
            "common_mode_star_count": len(event_map.get("stars") or []) if event_map else 0,
            "common_mode_matches_n_coincident": (
                bool(event_map.get("matches_n_coincident")) if event_map else None
            ),
            "follow_up_status": "review_queue_only_not_promoted",
            "guard": "not a planet confirmation",
        }
        entries.append(entry)
    entries.sort(key=lambda e: (-(float(e.get("snr") or 0.0)), str(e.get("id"))))
    single = [e for e in entries if e["classification"] == "single_transit_candidate"]
    with_map = [e for e in entries if e.get("common_mode_map_attached")]
    mismatches = [e for e in entries if e.get("common_mode_matches_n_coincident") is False]
    pixel_checked = [
        e for e in entries
        if e["pixel_check"].get("verdict") not in ("not_applicable", "not_checked")
    ]
    counts = {
        "n_entries": len(entries),
        "n_single_transit_candidates": len(single),
        "n_single_transit_candidates_pixel_checked": int(sum(
            1 for e in single if e["pixel_check"].get("verdict") not in ("not_applicable", "not_checked")
        )),
        "n_pixel_checked": len(pixel_checked),
        "n_pixel_not_applicable": int(sum(
            1 for e in entries if e["pixel_check"].get("verdict") == "not_applicable"
        )),
        "n_pixel_not_checked": int(sum(
            1 for e in entries if e["pixel_check"].get("verdict") == "not_checked"
        )),
        "n_entries_with_common_mode_map": len(with_map),
        "n_common_mode_map_mismatches": len(mismatches),
        "n_maps_not_attached": len(entries) - len(with_map),
        "n_entries_truncated_in_source": int(unflagged.get("new_events_truncated") or 0),
        "n_planet_confirmations": 0,
    }
    payload = {
        "schema_version": SCHEMA_VERSION,
        "generated_at": generated_at or secondlook_payload.get("generated_at") or utc_now_iso(),
        "source_payload": "secondlook.json",
        "source_generated_at": secondlook_payload.get("generated_at"),
        "source_secondlook_sha256": source_sha256,
        "planet_confirmation": False,
        "not_confirmed_note": NOT_CONFIRMED_NOTE,
        "guard_text": GUARD_TEXT,
        "method": (
            "Review queue exported from secondlook.json. Each row is a new lower-threshold dip "
            "with its classification, confirmation guard, pixel-check block and matching "
            "cross-star common-mode map. Rows stay follow-up targets and are never promoted "
            "or shown as planet confirmations."
        ),
        "counts": counts,
        "entries": entries,
        "unmatched_maps": [
            m for m in maps
            if event_key({"id": m.get("id"), "sector": m.get("sector"), "tc_btjd": m.get("tc_btjd")})
            not in used_map_keys
        ],
    }
    return json_clean(payload)


def write_queue(
    secondlook_payload: dict[str, Any],
    results_dir: Path | None = None,
    web_data_dir: Path | None = None,
    generated_at: str | None = None,
    source_sha256: str | None = None,
) -> dict[str, Any]:
    """Build and write the review queue as a versioned shared payload pair."""
    queue = build_queue(secondlook_payload, generated_at=generated_at, source_sha256=source_sha256)
    rp, wp = result_paths(results_dir, web_data_dir)
    payloads.write_pair_atomic(rp, wp, json.dumps(queue, indent=1))
    log.info("Review queue wrote %d entries (%d single-transit candidate(s))",
             queue["counts"]["n_entries"], queue["counts"]["n_single_transit_candidates"])
    return queue


def write_from_secondlook_file(
    secondlook_path: Path | None = None,
    results_dir: Path | None = None,
    web_data_dir: Path | None = None,
    generated_at: str | None = None,
) -> dict[str, Any]:
    """Read secondlook.json bytes, hash them, and write the queue pair."""
    secondlook_path = Path(secondlook_path or (Path(results_dir or config.RESULTS_DIR) / "secondlook.json"))
    raw = secondlook_path.read_bytes()
    payload = json.loads(raw.decode("utf-8"))
    return write_queue(
        payload, results_dir=results_dir, web_data_dir=web_data_dir,
        generated_at=generated_at or payload.get("generated_at"),
        source_sha256=hashlib.sha256(raw).hexdigest(),
    )


def queue_matches_secondlook(
    secondlook_path: Path | None = None,
    queue_path: Path | None = None,
) -> bool:
    """True when the existing review queue was built from the current secondlook bytes."""
    if secondlook_path is None:
        secondlook_path = config.RESULTS_DIR / "secondlook.json"
    if queue_path is None:
        queue_path = config.RESULTS_DIR / PAYLOAD_NAME
    try:
        source_hash = hashlib.sha256(Path(secondlook_path).read_bytes()).hexdigest()
        queue = json.loads(Path(queue_path).read_text(encoding="utf-8"))
    except Exception:
        return False
    return bool(
        queue.get("schema_version") == SCHEMA_VERSION
        and queue.get("source_secondlook_sha256") == source_hash
    )


def entries_csv_text(queue: dict[str, Any]) -> str:
    """Return a CSV with one row per queue entry and the full common-mode map JSON."""
    fields = [
        "key", "id", "tic", "star_label", "sector", "tc_btjd", "duration_hours",
        "depth_ppm", "snr", "classification", "diagnostic_only", "promoted",
        "planet_confirmation", "confirmation_status", "guard",
        "pixel_verdict", "pixel_status", "pixel_check_json",
        "common_mode_map_key", "common_mode_star_count",
        "common_mode_matches_n_coincident", "common_mode_map_json",
    ]
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=fields, lineterminator="\n", extrasaction="ignore")
    writer.writeheader()
    for entry in queue.get("entries") or []:
        pc = entry.get("pixel_check") or {}
        cmap = entry.get("common_mode_map")
        row = {
            "key": entry.get("key"),
            "id": entry.get("id"),
            "tic": entry.get("tic"),
            "star_label": entry.get("star_label"),
            "sector": entry.get("sector"),
            "tc_btjd": entry.get("tc_btjd"),
            "duration_hours": entry.get("duration_hours"),
            "depth_ppm": entry.get("depth_ppm"),
            "snr": entry.get("snr"),
            "classification": entry.get("classification"),
            "diagnostic_only": entry.get("diagnostic_only"),
            "promoted": False,
            "planet_confirmation": False,
            "confirmation_status": entry.get("confirmation_status"),
            "guard": "not a planet confirmation",
            "pixel_verdict": pc.get("verdict"),
            "pixel_status": pc.get("status"),
            "pixel_check_json": json.dumps(pc, sort_keys=True, separators=(",", ":"), ensure_ascii=False),
            "common_mode_map_key": entry.get("common_mode_map_key"),
            "common_mode_star_count": entry.get("common_mode_star_count"),
            "common_mode_matches_n_coincident": entry.get("common_mode_matches_n_coincident"),
            "common_mode_map_json": (
                json.dumps(cmap, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
                if cmap is not None else ""
            ),
        }
        writer.writerow({key: csv_safe(value) for key, value in row.items()})
    return buf.getvalue()


def csv_safe(value: Any) -> str:
    """Prefix cells that could start a spreadsheet formula with a single quote."""
    if value is None:
        return ""
    if isinstance(value, bool):
        text = "True" if value else "False"
    else:
        text = str(value)
    stripped = text.lstrip(" \u00a0")
    if stripped and stripped[0] in ("=", "+", "-", "@", "\t", "\r", "\n"):
        return "'" + text
    return text
