"""Guarded review triage state, notes and export.

Triage is a follow-up workflow for entries in ``review_queue.json``. It stores
only a status, a short note and an update time per queue key. It never stores
or changes a pixel verdict or confirmation flag: exports copy the pixel verdict
from the review queue and set ``promoted`` and ``planet_confirmation`` to false.

The dashboard keeps triage state in browser localStorage (``web/lib/triage.ts``
uses the same rules). The CLI can keep script-side state in
``results/review_triage.json`` and export JSON/CSV. Neither side writes to the
shared review-queue payload.
"""

from __future__ import annotations

import csv
import io
import json
import math
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import config, payloads, reviewqueue
from .claims import text_has_confirmation_claim


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

SCHEMA_VERSION = 1
PAYLOAD_NAME = "review_triage.json"
ALLOWED_STATUSES = ("unreviewed", "follow_up", "needs_data", "not_a_candidate")
STATUS_LABELS = {
    "unreviewed": "Unreviewed",
    "follow_up": "Follow up",
    "needs_data": "Needs more data",
    "not_a_candidate": "Not a candidate",
}
GUARD_TEXT = (
    "Triage tracks follow-up only. Triage never confirms a planet. "
    "Pixel verdicts come from the review queue and are never changed here."
)
GUARD_SHORT = "not a planet confirmation"
NOTE_MAX_LENGTH = 1000
KEY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,96}$")
SAFE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,64}$")
SAFE_TOKEN_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,96}$")
FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r", "\n")


def _safe_key(value: Any) -> str | None:
    text = str(value if value is not None else "").strip()
    if KEY_RE.fullmatch(text) and not text_has_confirmation_claim(text):
        return text
    return None


def _safe_id(value: Any) -> str:
    text = str(value if value is not None else "").strip()
    if SAFE_ID_RE.fullmatch(text) and not text_has_confirmation_claim(text):
        return text
    return "review-target"


def _maybe_float(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _safe_tpf_source(value: Any) -> str | None:
    if value is None:
        return None
    text = "".join(ch if 32 <= ord(ch) <= 126 else " " for ch in str(value)).strip()[:120]
    if not text or text_has_confirmation_claim(text):
        return None
    return text


def _safe_tpf_file(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if not SAFE_TOKEN_RE.fullmatch(text) or text_has_confirmation_claim(text):
        return None
    return text


def sanitize_timestamp(value: Any) -> str | None:
    """Keep a short claim-free timestamp token; drop hostile or malformed values."""
    if value is None:
        return None
    text = str(value).strip()[:64]
    if not text or text_has_confirmation_claim(text):
        return None
    if any(ord(ch) < 33 or ord(ch) > 126 or ch.isspace() for ch in text):
        return None
    return text


def sanitize_note(value: Any) -> str:
    """Trim a note, drop control characters and clear it if it makes a confirmation claim."""
    if value is None:
        return ""
    text = "".join(
        ch if ch in "\n\t" or ord(ch) >= 32 else " "
        for ch in str(value)
    ).strip()
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    if len(text) > NOTE_MAX_LENGTH:
        text = text[:NOTE_MAX_LENGTH].rstrip()
    if text_has_confirmation_claim(text):
        return ""
    return text


def sanitize_status(value: Any) -> str:
    text = str(value if value is not None else "")
    return text if text in ALLOWED_STATUSES else "unreviewed"


def default_state() -> dict[str, Any]:
    return {"schema_version": SCHEMA_VERSION, "entries": {}}


def sanitize_state(raw: Any) -> dict[str, Any]:
    """Keep only safe keys, allowed statuses, sanitized notes and update times."""
    state = default_state()
    entries = raw.get("entries") if isinstance(raw, dict) else None
    if not isinstance(entries, dict):
        return state
    for raw_key, raw_entry in entries.items():
        key = _safe_key(raw_key)
        if key is None or not isinstance(raw_entry, dict):
            continue
        note = sanitize_note(raw_entry.get("note"))
        status = sanitize_status(raw_entry.get("status"))
        state["entries"][key] = {
            "status": status,
            "note": note,
            "updated_at": sanitize_timestamp(raw_entry.get("updated_at")),
        }
    return state


def _entry(state: dict[str, Any], key: str) -> dict[str, Any]:
    entries = state.setdefault("entries", {})
    row = entries.get(key)
    if not isinstance(row, dict):
        row = {"status": "unreviewed", "note": "", "updated_at": None}
        entries[key] = row
    return row


def set_status(
    state: dict[str, Any],
    key: str,
    status: str,
    now: str | None = None,
) -> dict[str, Any]:
    """Set a status in state and return the sanitized state."""
    safe_key = _safe_key(key)
    if safe_key is None:
        raise ValueError(f"Invalid review queue key: {key!r}")
    if status not in ALLOWED_STATUSES:
        raise ValueError(
            f"Unknown triage status {status!r}. Allowed statuses: "
            + ", ".join(ALLOWED_STATUSES)
        )
    clean = sanitize_state(state)
    state.clear()
    state.update(clean)
    row = _entry(state, safe_key)
    row["status"] = status
    row["updated_at"] = sanitize_timestamp(now) or utc_now_iso()
    return state


def set_note(
    state: dict[str, Any],
    key: str,
    note: str | None,
    now: str | None = None,
) -> dict[str, Any]:
    """Set or clear a note and return the sanitized state.

    An empty or whitespace-only note clears it; a note with a confirmation
    claim is cleared instead of stored.
    """
    safe_key = _safe_key(key)
    if safe_key is None:
        raise ValueError(f"Invalid review queue key: {key!r}")
    clean = sanitize_state(state)
    state.clear()
    state.update(clean)
    row = _entry(state, safe_key)
    row["note"] = sanitize_note(note)
    row["updated_at"] = sanitize_timestamp(now) or utc_now_iso()
    return state


def entry_rows(queue: dict[str, Any], state: dict[str, Any]) -> list[dict[str, Any]]:
    """Join queue entries with triage state; the pixel verdict always comes from the queue."""
    clean_state = sanitize_state(state)
    rows: list[dict[str, Any]] = []
    for raw in queue.get("entries") or []:
        if not isinstance(raw, dict):
            continue
        key = _safe_key(raw.get("key"))
        if key is None:
            continue
        px = raw.get("pixel_check") if isinstance(raw.get("pixel_check"), dict) else {}
        verdict = str(px.get("verdict") or "not_checked")
        if verdict not in reviewqueue.ALLOWED_PIXEL_VERDICTS:
            verdict = "inconclusive"
        status_raw = px.get("status")
        pixel_status = None
        if status_raw is not None:
            pixel_status = "".join(
                ch if 32 <= ord(ch) <= 126 else " " for ch in str(status_raw)
            ).strip()[:120]
            if pixel_status and text_has_confirmation_claim(pixel_status):
                pixel_status = "guarded"
            if not pixel_status:
                pixel_status = None
        sector_raw = raw.get("sector")
        sector = (
            sector_raw
            if isinstance(sector_raw, (int, float)) and not isinstance(sector_raw, bool)
            and math.isfinite(float(sector_raw))
            else None
        )
        tr = clean_state["entries"].get(key) or {
            "status": "unreviewed", "note": "", "updated_at": None,
        }
        rows.append({
            "key": key,
            "id": _safe_id(raw.get("id")),
            "sector": sector,
            "status": tr["status"],
            "note": tr["note"],
            "updated_at": tr["updated_at"],
            "pixel_verdict": verdict,
            "pixel_status": pixel_status,
            "pixel_tpf_source": _safe_tpf_source(px.get("tpf_source")),
            "pixel_tpf_file": _safe_tpf_file(px.get("tpf_file")),
            "pixel_amplitude_ppm": _maybe_float(px.get("amplitude_ppm")),
            "pixel_amplitude_err_ppm": _maybe_float(px.get("amplitude_err_ppm")),
            "pixel_amplitude_snr": _maybe_float(px.get("amplitude_snr")),
            "pixel_offset_px": _maybe_float(px.get("offset_px")),
            "pixel_offset_err_px": _maybe_float(px.get("offset_err_px")),
            "pixel_offset_snr": _maybe_float(px.get("offset_snr")),
            "pixel_planet_confirmation": False,
            "promoted": False,
            "planet_confirmation": False,
            "confirmation_status": "not_a_planet_confirmation",
            "guard": GUARD_SHORT,
        })
    return rows


def build_export(
    queue: dict[str, Any],
    state: dict[str, Any] | None = None,
    generated_at: str | None = None,
) -> dict[str, Any]:
    """Build a guarded triage export. Triage state cannot change any pixel verdict."""
    rows = entry_rows(queue, state or default_state())
    counts = {
        "n_entries": len(rows),
        "n_planet_confirmations": 0,
        **{f"n_{status}": sum(1 for row in rows if row["status"] == status)
           for status in ALLOWED_STATUSES},
    }
    return {
        "schema_version": SCHEMA_VERSION,
        "generated_at": sanitize_timestamp(generated_at) or utc_now_iso(),
        "source_payload": "review_queue.json",
        "source_queue_generated_at": sanitize_timestamp(queue.get("generated_at")),
        "planet_confirmation": False,
        "guard_text": GUARD_TEXT,
        "counts": counts,
        "entries": rows,
    }


def csv_safe(value: Any) -> str:
    """Return a CSV cell string that cannot start with a spreadsheet formula character."""
    if value is None:
        return ""
    if isinstance(value, bool):
        text = "True" if value else "False"
    else:
        text = str(value)
    stripped = text.lstrip(" \u00a0")
    if stripped and stripped[0] in FORMULA_PREFIXES:
        return "'" + text
    return text


TRIAGE_CSV_FIELDS = (
    "key", "id", "sector", "status", "note", "updated_at", "pixel_verdict",
    "pixel_status", "pixel_tpf_source", "pixel_tpf_file", "pixel_amplitude_ppm",
    "pixel_amplitude_err_ppm", "pixel_amplitude_snr", "pixel_offset_px",
    "pixel_offset_err_px", "pixel_offset_snr", "promoted", "planet_confirmation",
    "confirmation_status", "guard",
)


def csv_text(export: dict[str, Any]) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(
        buf, fieldnames=list(TRIAGE_CSV_FIELDS), lineterminator="\n", extrasaction="ignore",
    )
    writer.writeheader()
    for row in export.get("entries") or []:
        writer.writerow({field: csv_safe(row.get(field)) for field in TRIAGE_CSV_FIELDS})
    return buf.getvalue()


def load_state(path: Path | None = None) -> dict[str, Any]:
    path = Path(path or (config.RESULTS_DIR / PAYLOAD_NAME))
    if not path.is_file():
        return default_state()
    try:
        return sanitize_state(json.loads(path.read_text(encoding="utf-8")))
    except Exception:
        return default_state()


def save_state(state: dict[str, Any], path: Path | None = None) -> Path:
    path = Path(path or (config.RESULTS_DIR / PAYLOAD_NAME))
    clean = sanitize_state(state)
    payloads.write_text_atomic(path, json.dumps(clean, indent=1) + "\n")
    return path
