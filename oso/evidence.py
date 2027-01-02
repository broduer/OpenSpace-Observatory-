"""Per-candidate evidence packets: build, validate, export/import and check.

The packet gathers stored values from existing result files. It never computes
a verdict, changes a threshold or writes a positive confirmation flag.
This module uses only the standard library plus ``oso.claims``, ``oso.config``
and ``oso.payloads``, so the CLI can run before scientific packages are installed.
"""

from __future__ import annotations

import argparse
import copy
import csv
import json
import math
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import claims, config, payloads

SCHEMA_VERSION = 1
PACKET_TYPE = "candidate_evidence_packet"
SCHEMA_PATH = config.ROOT / "docs" / "evidence_packet.schema.json"
WEB_SCHEMA_COPY = config.ROOT / "web" / "lib" / "evidence_packet.schema.json"
EVIDENCE_DIRNAME = "evidence"
NOT_CONFIRMED_NOTE = (
    "This packet records evidence already stored in the OSO results. It is not a planet "
    "confirmation. It does not compute a new verdict, lower a threshold or add a positive flag."
)
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
TRIAGE_PAYLOAD_NAME = "review_triage.json"
TRIAGE_STATUSES = ("unreviewed", "follow_up", "needs_data", "not_a_candidate")
TRIAGE_KEY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,96}$")
THRESHOLD_FIELDS = ("detection_snr_min", "off_target_snr_min", "off_target_min_px",
                    "partial_coverage_fraction", "in_frac", "out_in", "out_out")
LIGHT_CURVE_SIGNAL_FIELDS = (
    "period_days", "t0", "duration_hours", "depth_ppm", "depth_err_ppm",
    "bls_depth_ppm", "snr", "n_transits", "n_odd", "n_even",
    "odd_depth_ppm", "even_depth_ppm", "odd_even_sigma",
    "odd_even_fraction", "depth_chi2_red", "shape_depth_ratio", "amplitude_ppm",
    "power", "fap",
)
SIGNAL_INT_FIELDS = {"n_transits", "n_odd", "n_even"}


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------------------------------------------------------------------------
# Strict schema validation (subset of JSON Schema draft 2020-12 used by the packet)
# ---------------------------------------------------------------------------

def load_schema(path: Path | None = None) -> dict[str, Any]:
    schema_path = Path(path or SCHEMA_PATH)
    return json.loads(schema_path.read_text(encoding="utf-8"))


def _resolve_ref(ref: str, root: dict[str, Any]) -> dict[str, Any]:
    if not ref.startswith("#/"):
        raise ValueError(f"unsupported schema reference: {ref}")
    node: Any = root
    for part in ref[2:].split("/"):
        node = node[part.replace("~1", "/").replace("~0", "~")]
    if not isinstance(node, dict):
        raise ValueError(f"schema reference does not resolve to an object: {ref}")
    return node


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _type_matches(value: Any, expected: str) -> bool:
    if expected == "object":
        return isinstance(value, dict)
    if expected == "array":
        return isinstance(value, list)
    if expected == "string":
        return isinstance(value, str)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "null":
        return value is None
    if expected == "integer":
        if isinstance(value, bool):
            return False
        return isinstance(value, int) or (isinstance(value, float) and value.is_integer())
    if expected == "number":
        return _is_number(value) and math.isfinite(value)
    raise ValueError(f"unsupported schema type: {expected}")


def _value_matches_const(value: Any, expected: Any) -> bool:
    if isinstance(expected, bool):
        return isinstance(value, bool) and value is expected
    if value is None or expected is None:
        return value is expected
    if _is_number(expected) and _is_number(value):
        return value == expected
    return type(value) is type(expected) and value == expected


def _validate_node(
    value: Any,
    schema: dict[str, Any],
    path: str,
    root: dict[str, Any],
    errors: list[str],
) -> None:
    if "$ref" in schema:
        _validate_node(value, _resolve_ref(schema["$ref"], root), path, root, errors)
        return
    if "const" in schema and not _value_matches_const(value, schema["const"]):
        errors.append(f"{path}: expected constant {schema['const']!r}, got {value!r}")
        return
    if "enum" in schema and not any(_value_matches_const(value, item) for item in schema["enum"]):
        errors.append(f"{path}: value {value!r} is not one of {schema['enum']!r}")
        return
    if "type" in schema:
        expected_types = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
        if not any(_type_matches(value, item) for item in expected_types):
            shown = ", ".join(expected_types)
            errors.append(f"{path}: expected {shown}, got {type(value).__name__}")
            return
    if isinstance(value, dict):
        required = schema.get("required") or []
        for key in required:
            if key not in value:
                errors.append(f"{path}: missing required field '{key}'")
        properties = schema.get("properties") or {}
        additional = schema.get("additionalProperties", True)
        for key, item in value.items():
            child_path = f"{path}.{key}"
            if key in properties:
                _validate_node(item, properties[key], child_path, root, errors)
            elif additional is False:
                errors.append(f"{path}: unknown field '{key}'")
            elif isinstance(additional, dict):
                _validate_node(item, additional, child_path, root, errors)
    if isinstance(value, list):
        items = schema.get("items")
        if isinstance(items, dict):
            for index, item in enumerate(value):
                _validate_node(item, items, f"{path}[{index}]", root, errors)
        if "minItems" in schema and len(value) < schema["minItems"]:
            errors.append(f"{path}: expected at least {schema['minItems']} item(s)")
    if isinstance(value, str):
        if "minLength" in schema and len(value) < schema["minLength"]:
            errors.append(f"{path}: string is shorter than {schema['minLength']} character(s)")
        if "maxLength" in schema and len(value) > schema["maxLength"]:
            errors.append(f"{path}: string is longer than {schema['maxLength']} character(s)")
        if "pattern" in schema and not re.search(schema["pattern"], value):
            errors.append(f"{path}: string does not match pattern {schema['pattern']!r}")
    if _is_number(value):
        if "minimum" in schema and value < schema["minimum"]:
            errors.append(f"{path}: value {value!r} is below minimum {schema['minimum']!r}")
        if "maximum" in schema and value > schema["maximum"]:
            errors.append(f"{path}: value {value!r} is above maximum {schema['maximum']!r}")


def validate_packet(packet: Any, schema: dict[str, Any] | None = None) -> list[str]:
    """Return a list of schema errors. An empty list means the packet is valid."""
    root = schema if schema is not None else load_schema()
    errors: list[str] = []
    _validate_node(packet, root, "$", root, errors)
    return errors


def check_packet(packet: Any, schema: dict[str, Any] | None = None) -> dict[str, Any]:
    errors = validate_packet(packet, schema)
    return {"ok": not errors, "errors": errors}


def export_packet(packet: dict[str, Any], schema: dict[str, Any] | None = None) -> str:
    """Validate a packet and return its canonical JSON text for download."""
    errors = validate_packet(packet, schema)
    if errors:
        raise ValueError("invalid evidence packet: " + "; ".join(errors))
    return json.dumps(packet, indent=1, ensure_ascii=False) + "\n"


def import_packet(text: str, schema: dict[str, Any] | None = None) -> dict[str, Any]:
    """Parse and validate a packet JSON text without changing any value."""
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"evidence packet is not valid JSON: {exc}") from exc
    errors = validate_packet(parsed, schema)
    if errors:
        raise ValueError("invalid evidence packet: " + "; ".join(errors))
    return copy.deepcopy(parsed)


# ---------------------------------------------------------------------------
# Value helpers that never invent stored evidence
# ---------------------------------------------------------------------------

def _num(value: Any) -> float | int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if value != value or value in (float("inf"), float("-inf")):
        return None
    return value


def _int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return None


def _str(value: Any) -> str | None:
    return value if isinstance(value, str) else None


def _bool(value: Any) -> bool | None:
    return value if isinstance(value, bool) else None


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _add_missing(target: list[str], item: str) -> None:
    if item not in target:
        target.append(item)


def _normalize_flags(raw: Any, *, pixel: bool = False) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for item in _list(raw):
        if not isinstance(item, dict):
            continue
        if pixel:
            out.append({
                "code": _str(item.get("code")) or "",
                "severity": _str(item.get("severity")) or "",
                "sector": _int(item.get("sector")),
                "detail": _str(item.get("detail")),
            })
        else:
            out.append({
                "code": _str(item.get("code")) or "",
                "severity": _str(item.get("severity")) or "",
                "detail": _str(item.get("detail")) or "",
            })
    return out


# ---------------------------------------------------------------------------
# Packet sections
# ---------------------------------------------------------------------------

def _tpf_checksum(pixel_dir: Path, tpf_file: str | None) -> dict[str, Any]:
    if not tpf_file:
        return {"status": "missing", "algorithm": "sha256", "sha256": None, "sidecar_file": None}
    sidecar = pixel_dir / f"{tpf_file}.sha256"
    try:
        text = sidecar.read_text(encoding="utf-8")
    except OSError:
        return {"status": "missing", "algorithm": "sha256", "sha256": None,
                "sidecar_file": sidecar.name}
    parts = text.split()
    digest = parts[0] if parts else ""
    if not SHA256_RE.fullmatch(digest):
        return {"status": "missing", "algorithm": "sha256", "sha256": None,
                "sidecar_file": sidecar.name}
    return {"status": "recorded", "algorithm": "sha256", "sha256": digest,
            "sidecar_file": sidecar.name}


def build_inputs(
    candidate: dict[str, Any],
    pixel_check: dict[str, Any],
    survey_row: dict[str, str] | None,
    pixel_dir: Path,
    commit: str | None,
    *,
    primary_sector: int = 109,
    companion_sector: int = 108,
) -> dict[str, Any]:
    missing: list[str] = []
    stellar = _dict(candidate.get("stellar"))
    ra = _num(candidate.get("ra"))
    if ra is None:
        ra = _num(stellar.get("ra"))
    dec = _num(candidate.get("dec"))
    if dec is None:
        dec = _num(stellar.get("dec"))
    if ra is None:
        _add_missing(missing, "inputs.target.ra_deg")
    if dec is None:
        _add_missing(missing, "inputs.target.dec_deg")
    used = sorted({value for value in (_int(s) for s in _list(candidate.get("sectors_used"))) if value is not None})
    sector_row = survey_row or {}
    light_curves: list[dict[str, Any]] = []
    known_sectors: set[int] = set()
    for sector, column in ((primary_sector, f"filename_s{primary_sector:03d}"),
                           (companion_sector, f"filename_s{companion_sector:03d}")):
        filename = _str(sector_row.get(column))
        if filename and (sector in used or not used):
            light_curves.append({
                "sector": sector, "filename": filename,
                "source": f"results/survey_targets.csv ({column})",
            })
            known_sectors.add(sector)
    light_curves.sort(key=lambda row: row["sector"])
    unresolved = [s for s in used if s not in known_sectors]
    for sector in unresolved:
        _add_missing(missing, f"inputs.file_names.light_curves.sector_{sector}")
    if survey_row is None and not light_curves:
        _add_missing(missing, "inputs.file_names.light_curves")
    tpfs: list[dict[str, Any]] = []
    for sector_entry in _list(pixel_check.get("sectors")):
        if not isinstance(sector_entry, dict):
            continue
        sector = _int(sector_entry.get("sector"))
        if sector is None:
            continue
        tpf_file = _str(sector_entry.get("tpf_file"))
        tpf_source = _str(sector_entry.get("tpf_source"))
        checksum = _tpf_checksum(pixel_dir, tpf_file)
        tpfs.append({
            "sector": sector, "filename": tpf_file, "source": tpf_source,
            "checksum": checksum,
        })
        if tpf_file is None:
            _add_missing(missing, f"inputs.file_names.tpfs.sector_{sector}.filename")
        if checksum["status"] == "missing":
            _add_missing(missing, f"inputs.file_names.tpfs.sector_{sector}.checksum")
    commit_text = _str(commit) or ""
    if not commit_text.strip():
        commit_text = "missing"
        _add_missing(missing, "inputs.commit")
    pixel_checked = sorted({
        value for value in (
            _int(entry.get("sector"))
            for entry in _list(pixel_check.get("sectors"))
            if isinstance(entry, dict)
        ) if value is not None
    })
    return {
        "target": {
            "id": _str(candidate.get("id")) or "missing",
            "tic": _int(candidate.get("tic")) if _int(candidate.get("tic")) is not None else -1,
            "ra_deg": ra, "dec_deg": dec,
        },
        "sector": {
            "primary": int(primary_sector), "companion": int(companion_sector),
            "used": used, "pixel_checked": pixel_checked,
        },
        "cadence": {
            "light_curve_seconds": 120, "pixel_seconds": 120,
            "source": "TESS SPOC 2-minute cadence",
        },
        "file_names": {
            "light_curves": light_curves, "tpfs": tpfs,
            "unresolved_light_curve_sectors": unresolved,
        },
        "commit": commit_text,
        "missing": missing,
    }


def build_light_curve_summary(candidate: dict[str, Any]) -> dict[str, Any]:
    missing: list[str] = []
    signal_src = candidate.get("signal")
    if not isinstance(signal_src, dict):
        signal_src = None
        _add_missing(missing, "light_curve_summary.signal")
    ls_src = candidate.get("ls")
    if not isinstance(ls_src, dict):
        ls_src = None
        _add_missing(missing, "light_curve_summary.ls")
    signal: dict[str, Any] = {}
    for key in LIGHT_CURVE_SIGNAL_FIELDS:
        value = None if signal_src is None else (
            _int(signal_src.get(key)) if key in SIGNAL_INT_FIELDS else _num(signal_src.get(key))
        )
        if value is None and key in ("amplitude_ppm", "power", "fap") and ls_src is not None:
            value = _num(ls_src.get(key))
        signal[key] = value
        if value is None and signal_src is not None:
            _add_missing(missing, f"light_curve_summary.signal.{key}")

    def subblock(name: str, fields: tuple[str, ...], int_fields: set[str] = frozenset()) -> dict[str, Any]:
        raw = candidate.get(name)
        if not isinstance(raw, dict):
            _add_missing(missing, f"light_curve_summary.{name}")
            return {field: None for field in fields}
        out: dict[str, Any] = {}
        for field in fields:
            source_field = "t14" if name == "shape" and field == "t14_days" else field
            value = _int(raw.get(source_field)) if field in int_fields else _num(raw.get(source_field))
            out[field] = value
            if value is None:
                _add_missing(missing, f"light_curve_summary.{name}.{field}")
        return out

    shape = subblock("shape", ("flat_frac", "ingress_frac", "rchi2", "t14_days", "depth", "n_points"), {"n_points"})
    secondary = subblock("secondary", ("phase", "snr", "snr_half", "depth", "depth_half"))
    centroid = subblock("centroid", ("significance", "dx", "dy"))
    keplerian = subblock("keplerian", ("duration_ratio", "a_over_rstar", "expected_t14_days", "observed_t14_days"))
    ls_fields = (("period", "num"), ("power", "num"), ("fap", "num"),
                 ("amplitude_ppm", "num"), ("n_bins", "int"), ("bin_minutes", "num"),
                 ("pmin", "num"), ("pmax", "num"))
    ls: dict[str, Any] = {}
    for field, kind in ls_fields:
        value = None if ls_src is None else (
            _int(ls_src.get(field)) if kind == "int" else _num(ls_src.get(field))
        )
        ls[field] = value
        if value is None and ls_src is not None:
            _add_missing(missing, f"light_curve_summary.ls.{field}")
    baseline_days = _num(candidate.get("baseline_days"))
    n_points = _int(candidate.get("n_points"))
    if baseline_days is None:
        _add_missing(missing, "light_curve_summary.baseline_days")
    if n_points is None:
        _add_missing(missing, "light_curve_summary.n_points")
    per_sector: list[dict[str, Any]] = []
    raw_sectors = candidate.get("per_sector_lightcurves")
    if not isinstance(raw_sectors, list) or not raw_sectors:
        _add_missing(missing, "light_curve_summary.per_sector")
        raw_sectors = []
    for index, row in enumerate(raw_sectors):
        if not isinstance(row, dict):
            _add_missing(missing, f"light_curve_summary.per_sector[{index}]")
            continue
        sector = _int(row.get("sector"))
        if sector is None:
            _add_missing(missing, f"light_curve_summary.per_sector[{index}].sector")
            continue
        per_sector.append({
            "sector": sector,
            "n_clean": _int(row.get("n_clean")),
            "raw_scatter_ppm": _num(row.get("raw_scatter_ppm")),
            "flat_scatter_ppm": _num(row.get("flat_scatter_ppm")),
            "baseline_days": _num(row.get("baseline_days")),
        })
    data_sources = [item for item in _list(candidate.get("data_sources")) if isinstance(item, str)]
    if signal_src is None:
        status = "missing"
    elif missing:
        status = "partial"
    else:
        status = "recorded"
    return {
        "status": status, "signal": signal, "shape": shape, "secondary": secondary,
        "centroid": centroid, "keplerian": keplerian, "ls": ls, "baseline_days": baseline_days,
        "n_points": n_points, "per_sector": per_sector, "data_sources": data_sources,
        "missing": missing,
    }


def build_pixel_check(
    pixel_candidate: dict[str, Any] | None,
    source_payload: str | None,
    pixel_dir: Path,
    source_thresholds: dict[str, Any] | None = None,
) -> dict[str, Any]:
    missing: list[str] = []
    thresholds = {key: None for key in THRESHOLD_FIELDS}
    if not isinstance(pixel_candidate, dict):
        return {
            "status": "missing", "source_payload": None, "verdict": None, "check_status": None,
            "label": None, "confidence": None, "amplitude_ppm": None, "amplitude_err_ppm": None,
            "amplitude_snr": None, "offset_px": None, "offset_err_px": None,
            "offset_arcsec": None, "offset_snr": None, "n_sectors": None, "n_sectors_used": None,
            "n_transits": None, "quality_policy": None, "flags": [], "thresholds": thresholds,
            "sectors": [], "missing": ["pixel_check"],
        }
    raw_thresholds = _dict(pixel_candidate.get("thresholds"))
    payload_thresholds = _dict(source_thresholds)
    for key in THRESHOLD_FIELDS:
        value = _num(raw_thresholds.get(key))
        if value is None:
            value = _num(payload_thresholds.get(key))
        thresholds[key] = value
        if value is None:
            _add_missing(missing, f"pixel_check.thresholds.{key}")
    sectors: list[dict[str, Any]] = []
    for index, entry in enumerate(_list(pixel_candidate.get("sectors"))):
        if not isinstance(entry, dict):
            continue
        sector = _int(entry.get("sector"))
        if sector is None:
            _add_missing(missing, f"pixel_check.sectors[{index}].sector")
            continue
        tpf_file = _str(entry.get("tpf_file"))
        tpf_source = _str(entry.get("tpf_source"))
        checksum = _tpf_checksum(pixel_dir, tpf_file)
        sectors.append({
            "sector": sector, "tpf_file": tpf_file, "tpf_source": tpf_source,
            "tpf_checksum": checksum,
        })
        if tpf_file is None:
            _add_missing(missing, f"pixel_check.sectors[{index}].tpf_file")
        if tpf_source is None:
            _add_missing(missing, f"pixel_check.sectors[{index}].tpf_source")
        if checksum["status"] == "missing":
            _add_missing(missing, f"pixel_check.sectors[{index}].tpf_checksum")
    verdict = _str(pixel_candidate.get("verdict"))
    if verdict is None:
        _add_missing(missing, "pixel_check.verdict")
    result = {
        "status": "recorded",
        "source_payload": _str(source_payload),
        "verdict": verdict,
        "check_status": _str(pixel_candidate.get("status")),
        "label": _str(pixel_candidate.get("label")),
        "confidence": _str(pixel_candidate.get("confidence")),
        "amplitude_ppm": _num(pixel_candidate.get("amplitude_ppm")),
        "amplitude_err_ppm": _num(pixel_candidate.get("amplitude_err_ppm")),
        "amplitude_snr": _num(pixel_candidate.get("amplitude_snr")),
        "offset_px": _num(pixel_candidate.get("offset_px")),
        "offset_err_px": _num(pixel_candidate.get("offset_err_px")),
        "offset_arcsec": _num(pixel_candidate.get("offset_arcsec")),
        "offset_snr": _num(pixel_candidate.get("offset_snr")),
        "n_sectors": _int(pixel_candidate.get("n_sectors")),
        "n_sectors_used": _int(pixel_candidate.get("n_sectors_used")),
        "n_transits": _int(pixel_candidate.get("n_transits")),
        "quality_policy": _str(pixel_candidate.get("quality_policy")),
        "flags": _normalize_flags(pixel_candidate.get("flags"), pixel=True),
        "thresholds": thresholds,
        "sectors": sectors,
        "missing": missing,
    }
    return result


def build_validation(candidate: dict[str, Any]) -> dict[str, Any]:
    missing: list[str] = []
    flags = _normalize_flags(candidate.get("flags"))
    reason = _str(candidate.get("reason"))
    status = _str(candidate.get("status"))
    label = _str(candidate.get("label"))
    confidence = _str(candidate.get("confidence"))
    survey_reason = _str(candidate.get("survey_reason"))
    survey_snr = _num(candidate.get("survey_snr"))
    for key, value in (("status", status), ("label", label), ("confidence", confidence),
                       ("reason", reason), ("survey_snr", survey_snr),
                       ("survey_reason", survey_reason)):
        if value is None:
            _add_missing(missing, f"validation.{key}")
    reasons: list[str] = []
    if reason:
        reasons.append(reason)
    for flag in flags:
        if flag["detail"]:
            reasons.append(flag["detail"])
    return {
        "stage": "candidate classification and vetting",
        "stage_source": "results/candidates.json (stored candidate record)",
        "status": status, "label": label, "confidence": confidence, "reason": reason,
        "reasons": reasons, "flags": flags, "survey_snr": survey_snr,
        "survey_reason": survey_reason, "missing": missing,
    }


def _sanitize_triage_state(raw: Any) -> dict[str, dict[str, Any]]:
    """Stdlib-only copy of the triage state whitelist (status, note, updated_at)."""
    state: dict[str, dict[str, Any]] = {}
    entries = raw.get("entries") if isinstance(raw, dict) else None
    if not isinstance(entries, dict):
        return state
    for raw_key, raw_entry in entries.items():
        key = str(raw_key)
        if not TRIAGE_KEY_RE.fullmatch(key) or claims.text_has_confirmation_claim(key):
            continue
        if not isinstance(raw_entry, dict):
            continue
        status = raw_entry.get("status")
        status = status if status in TRIAGE_STATUSES else "unreviewed"
        note = raw_entry.get("note")
        note_text = ""
        if isinstance(note, str):
            note_text = "".join(ch if ch in "\n\t" or ord(ch) >= 32 else " " for ch in note).strip()
            note_text = re.sub(r"[ \t]+", " ", note_text)
            note_text = re.sub(r"\n{3,}", "\n\n", note_text)[:1000].rstrip()
            if claims.text_has_confirmation_claim(note_text):
                note_text = ""
        updated = raw_entry.get("updated_at")
        updated_text = None
        if isinstance(updated, str):
            candidate = updated.strip()[:64]
            if candidate and not claims.text_has_confirmation_claim(candidate) and all(
                33 <= ord(ch) <= 126 and not ch.isspace() for ch in candidate
            ):
                updated_text = candidate
        state[key] = {"status": status, "note": note_text, "updated_at": updated_text}
    return state


def build_triage(
    candidate_id: str,
    queue: dict[str, Any] | None,
    triage_state: dict[str, Any] | None,
    *,
    triage_state_exists: bool,
) -> dict[str, Any]:
    entries_raw = [
        entry for entry in _list((queue or {}).get("entries"))
        if isinstance(entry, dict) and _str(entry.get("id")) == candidate_id
    ]
    if not entries_raw:
        return {
            "status": "not_applicable",
            "why": "No canonical review queue entry has this candidate id.",
            "entries": [],
            "missing": [],
        }
    state_entries = _sanitize_triage_state(triage_state or {})
    rows: list[dict[str, Any]] = []
    missing: list[str] = []
    recorded_count = 0
    for index, raw in enumerate(entries_raw):
        key = _str(raw.get("key")) or f"entry-{index}"
        row_state = state_entries.get(key)
        if triage_state_exists and isinstance(row_state, dict):
            recorded_count += 1
            rows.append({
                "key": key,
                "status": row_state["status"],
                "note": row_state["note"],
                "updated_at": row_state["updated_at"],
            })
        else:
            rows.append({"key": key, "status": None, "note": None, "updated_at": None})
            _add_missing(missing, f"triage.{key}")
    if recorded_count == 0:
        status = "missing"
        why = "A canonical review queue entry exists, but no matching triage state was recorded."
    elif missing:
        status = "missing"
        why = "Some canonical review queue entries have no recorded triage state."
    else:
        status = "recorded"
        why = "Triage state comes from the recorded server-side triage file; browser notes stay local."
    return {"status": status, "why": why, "entries": rows, "missing": missing}


def build_archive_comparison(candidate: dict[str, Any]) -> dict[str, Any]:
    known = _dict(candidate.get("known"))
    missing: list[str] = []
    # NASA Exoplanet Archive target and coordinate matches.
    target = known.get("target")
    coord = known.get("coordinate_matches")
    nasa_missing: list[str] = []
    if not isinstance(target, dict) and not isinstance(coord, dict):
        _add_missing(nasa_missing, "archive_comparison.nasa_exoplanet_archive")
    target_d = _dict(target)
    coord_d = _dict(coord)
    toi_target = _list(target_d.get("toi"))
    planet_target = _list(target_d.get("planets"))
    toi_coord = _list(coord_d.get("toi"))
    planet_coord = _list(coord_d.get("planets"))
    toi_matches: list[dict[str, Any]] = []
    for raw in toi_target + toi_coord:
        row = _dict(raw)
        toi_value = row.get("toi")
        toi_matches.append({
            "toi": str(toi_value) if toi_value is not None else None,
            "tfopwg_disp": _str(row.get("tfopwg_disp")),
            "pl_orbper": _num(row.get("pl_orbper")),
        })
    planet_matches: list[dict[str, Any]] = []
    for raw in planet_target + planet_coord:
        row = _dict(raw)
        planet_matches.append({
            "pl_name": _str(row.get("pl_name")),
            "disc_year": _int(row.get("disc_year")),
        })
    nasa_recorded = isinstance(target, dict) or isinstance(coord, dict)
    nasa = {
        "status": "missing" if nasa_missing else "recorded",
        "is_toi_host": _bool(target_d.get("is_toi_host")),
        "is_planet_host": _bool(target_d.get("is_planet_host")),
        "toi_target_count": len(toi_target) if isinstance(target, dict) else None,
        "planet_target_count": len(planet_target) if isinstance(target, dict) else None,
        "toi_coordinate_match_count": len(toi_coord) if isinstance(coord, dict) else None,
        "planet_coordinate_match_count": len(planet_coord) if isinstance(coord, dict) else None,
        "toi_matches": toi_matches,
        "planet_matches": planet_matches,
    }
    if not nasa_recorded:
        missing.extend(nasa_missing)

    def match_block(name: str, fields: tuple[str, ...], int_fields: set[str] = frozenset(),
                    bool_fields: set[str] = frozenset()) -> dict[str, Any]:
        raw = known.get(name)
        if not isinstance(raw, list):
            _add_missing(missing, f"archive_comparison.{name}")
            return {"status": "missing", "n_matches": None, "matches": []}
        matches: list[dict[str, Any]] = []
        for row in raw:
            item = _dict(row)
            out: dict[str, Any] = {}
            for field in fields:
                if field in int_fields:
                    out[field] = _int(item.get(field))
                elif field in bool_fields:
                    out[field] = _bool(item.get(field))
                elif field in ("name", "type"):
                    out[field] = _str(item.get(field))
                else:
                    out[field] = _num(item.get(field))
            matches.append(out)
        return {"status": "recorded", "n_matches": len(matches), "matches": matches}

    vsx = match_block(
        "vsx",
        ("name", "type", "period_days", "max_mag", "min_mag", "separation_arcsec"),
    )
    asassn = match_block(
        "asassn",
        ("name", "type", "period_days", "amplitude_mag", "vmag", "tic", "tic_match",
         "separation_arcsec"),
        int_fields={"tic"}, bool_fields={"tic_match"},
    )

    gn = known.get("gaia_neighbors")
    if not isinstance(gn, dict):
        _add_missing(missing, "archive_comparison.gaia_neighbors")
        gaia = {
            "status": "missing", "n_sources": None, "crowding_ratio_21": None,
            "close_neighbor_risk": None, "risk_reason": None,
            "target": {"source_id": None, "ruwe": None, "g_mag": None, "separation_arcsec": None},
            "neighbors": [],
        }
    else:
        gn_target = _dict(gn.get("target"))
        neighbors: list[dict[str, Any]] = []
        for raw in _list(gn.get("neighbors")):
            row = _dict(raw)
            neighbors.append({
                "source_id": _int(row.get("source_id")),
                "ruwe": _num(row.get("ruwe")),
                "g_mag": _num(row.get("g_mag")),
                "delta_g": _num(row.get("delta_g")),
                "separation_arcsec": _num(row.get("separation_arcsec")),
            })
        gaia = {
            "status": "recorded",
            "n_sources": _int(gn.get("n_sources")),
            "crowding_ratio_21": _num(gn.get("crowding_ratio_21")),
            "close_neighbor_risk": _bool(gn.get("close_neighbor_risk")),
            "risk_reason": _str(gn.get("risk_reason")),
            "target": {
                "source_id": _int(gn_target.get("source_id")),
                "ruwe": _num(gn_target.get("ruwe")),
                "g_mag": _num(gn_target.get("g_mag")),
                "separation_arcsec": _num(gn_target.get("separation_arcsec")),
            },
            "neighbors": neighbors,
        }

    exo_raw = known.get("exofop")
    if not isinstance(exo_raw, dict):
        _add_missing(missing, "archive_comparison.exofop")
        exofop = {
            "status": "missing", "url": None, "ok": None, "tois": None, "ctois": None,
            "planets": None, "stellar_companions": None, "has_any": None, "error": None,
        }
    else:
        exofop = {
            "status": "recorded",
            "url": _str(exo_raw.get("url")),
            "ok": _bool(exo_raw.get("ok")),
            "tois": _int(exo_raw.get("tois")),
            "ctois": _int(exo_raw.get("ctois")),
            "planets": _int(exo_raw.get("planets")),
            "stellar_companions": _int(exo_raw.get("stellar_companions")),
            "has_any": _bool(exo_raw.get("has_any")),
            "error": _str(exo_raw.get("error")),
        }

    section_statuses = [nasa["status"], vsx["status"], asassn["status"], gaia["status"], exofop["status"]]
    if all(item == "recorded" for item in section_statuses):
        status = "recorded"
    elif all(item == "missing" for item in section_statuses):
        status = "missing"
    else:
        status = "partial"
    return {
        "status": status,
        "nasa_exoplanet_archive": nasa,
        "vsx": vsx,
        "asassn": asassn,
        "gaia_neighbors": gaia,
        "exofop": exofop,
        "missing": missing,
    }


def build_evidence_packet(
    candidate: dict[str, Any],
    *,
    pixel_candidate: dict[str, Any] | None,
    pixel_source: str | None,
    survey_row: dict[str, str] | None,
    pixel_dir: Path,
    commit: str | None,
    queue: dict[str, Any] | None,
    triage_state: dict[str, Any] | None,
    triage_state_exists: bool,
    generated_at: str,
    primary_sector: int = 109,
    companion_sector: int = 108,
    pixel_thresholds: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build one packet from stored records. Does not calculate a verdict."""
    pixel_check = build_pixel_check(
        pixel_candidate, pixel_source, pixel_dir, source_thresholds=pixel_thresholds,
    )
    inputs = build_inputs(
        candidate, pixel_check, survey_row, pixel_dir, commit,
        primary_sector=primary_sector, companion_sector=companion_sector,
    )
    light_curve = build_light_curve_summary(candidate)
    validation = build_validation(candidate)
    candidate_id = _str(candidate.get("id")) or "missing"
    triage_block = build_triage(
        candidate_id, queue, triage_state, triage_state_exists=triage_state_exists,
    )
    archive = build_archive_comparison(candidate)
    flags = _normalize_flags(candidate.get("flags"))
    missing: list[str] = []
    for section in (inputs, light_curve, pixel_check, validation, triage_block, archive):
        for item in section.get("missing") or []:
            _add_missing(missing, item)
    return {
        "schema_version": SCHEMA_VERSION,
        "packet_type": PACKET_TYPE,
        "generated_at": generated_at,
        "planet_confirmation": False,
        "not_confirmed_note": NOT_CONFIRMED_NOTE,
        "candidate": {
            "id": candidate_id,
            "tic": _int(candidate.get("tic")) if _int(candidate.get("tic")) is not None else -1,
            "label": _str(candidate.get("label")),
            "confidence": _str(candidate.get("confidence")),
            "status": _str(candidate.get("status")),
            "reason": _str(candidate.get("reason")),
            "survey_snr": _num(candidate.get("survey_snr")),
            "survey_reason": _str(candidate.get("survey_reason")),
            "flags": flags,
        },
        "inputs": inputs,
        "light_curve_summary": light_curve,
        "pixel_check": pixel_check,
        "validation": validation,
        "triage": triage_block,
        "archive_comparison": archive,
        "missing": missing,
    }


# ---------------------------------------------------------------------------
# Build and check all packets
# ---------------------------------------------------------------------------

def _load_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def resolve_commit(root: Path | None = None) -> str:
    try:
        result = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=str(root or config.ROOT),
            check=True, capture_output=True, text=True, timeout=10,
        )
    except Exception:
        return "missing"
    text = result.stdout.strip()
    return text if re.fullmatch(r"[0-9a-f]{7,64}", text) else "missing"


def _survey_rows(path: Path) -> dict[int, dict[str, str]]:
    rows: dict[int, dict[str, str]] = {}
    try:
        with path.open("r", encoding="utf-8", newline="") as handle:
            for row in csv.DictReader(handle):
                tic = _int(row.get("tic"))
                if tic is None:
                    try:
                        tic = int(str(row.get("tic") or "").strip())
                    except ValueError:
                        continue
                rows[tic] = {str(k): str(v) for k, v in row.items() if k is not None and v is not None}
    except OSError:
        return {}
    return rows


def build_all_packets(
    results_dir: Path | None = None,
    web_data_dir: Path | None = None,
    pixel_cache_dir: Path | None = None,
    *,
    commit: str | None = None,
    generated_at: str | None = None,
    candidate_ids: list[str] | None = None,
    write: bool = True,
) -> dict[str, Any]:
    results_dir = Path(results_dir or config.RESULTS_DIR)
    web_data_dir = Path(web_data_dir or config.WEB_DATA_DIR)
    pixel_dir = Path(pixel_cache_dir or (config.CACHE_DIR / "pixel" / "raw"))
    candidates_payload = _load_json(results_dir / "candidates.json")
    if not isinstance(candidates_payload, dict) or not isinstance(candidates_payload.get("candidates"), list):
        raise FileNotFoundError(
            f"No candidate records found at {results_dir / 'candidates.json'}; run the pipeline first."
        )
    pixel_payload = _load_json(results_dir / "pixel_check.json")
    single_payload = _load_json(results_dir / "single_event_pixel.json")
    queue_payload = _load_json(results_dir / "review_queue.json")
    triage_path = results_dir / TRIAGE_PAYLOAD_NAME
    triage_exists = triage_path.is_file()
    triage_state = _load_json(triage_path) if triage_exists else None
    survey_rows = _survey_rows(results_dir / "survey_targets.csv")
    pixel_by_id = {
        str(row.get("id")): row for row in _list(_dict(pixel_payload).get("candidates"))
        if isinstance(row, dict) and isinstance(row.get("id"), str)
    }
    single_by_id = {
        str(row.get("id")): row for row in _list(_dict(single_payload).get("candidates"))
        if isinstance(row, dict) and isinstance(row.get("id"), str)
    }
    pixel_thresholds = _dict(_dict(pixel_payload).get("thresholds"))
    single_thresholds = _dict(_dict(single_payload).get("thresholds"))
    queue = queue_payload if isinstance(queue_payload, dict) else None
    stamp = generated_at or utc_now_iso()
    commit_text = resolve_commit() if commit is None else str(commit)
    cfg = config.DEFAULT_CONFIG
    wanted = set(candidate_ids) if candidate_ids else None
    packets: list[dict[str, Any]] = []
    ids: list[str] = []
    for raw_candidate in candidates_payload["candidates"]:
        if not isinstance(raw_candidate, dict):
            continue
        candidate_id = _str(raw_candidate.get("id"))
        if not candidate_id or (wanted is not None and candidate_id not in wanted):
            continue
        if candidate_id in pixel_by_id:
            pixel_candidate, pixel_source = pixel_by_id[candidate_id], "pixel_check.json"
            thresholds_for_candidate = pixel_thresholds
        elif candidate_id in single_by_id:
            pixel_candidate, pixel_source = single_by_id[candidate_id], "single_event_pixel.json"
            thresholds_for_candidate = single_thresholds
        else:
            pixel_candidate, pixel_source, thresholds_for_candidate = None, None, None
        tic = _int(raw_candidate.get("tic"))
        packet = build_evidence_packet(
            raw_candidate,
            pixel_candidate=pixel_candidate,
            pixel_source=pixel_source,
            survey_row=survey_rows.get(tic) if tic is not None else None,
            pixel_dir=pixel_dir,
            commit=commit_text,
            queue=queue,
            triage_state=triage_state,
            triage_state_exists=triage_exists,
            generated_at=stamp,
            primary_sector=cfg.primary_sector,
            companion_sector=cfg.companion_sector,
            pixel_thresholds=thresholds_for_candidate,
        )
        errors = validate_packet(packet)
        if errors:
            raise ValueError(f"evidence packet {candidate_id} is invalid: " + "; ".join(errors))
        text = export_packet(packet)
        if write:
            results_path = results_dir / EVIDENCE_DIRNAME / f"{candidate_id}.json"
            web_path = web_data_dir / EVIDENCE_DIRNAME / f"{candidate_id}.json"
            payloads.write_text_atomic(results_path, text)
            payloads.write_text_atomic(web_path, text)
        packets.append(packet)
        ids.append(candidate_id)
    if write:
        schema_text = SCHEMA_PATH.read_text(encoding="utf-8")
        payloads.write_text_atomic(web_data_dir / "evidence_packet.schema.json", schema_text)
    return {
        "ok": True,
        "count": len(packets),
        "ids": ids,
        "commit": commit_text,
        "generated_at": stamp,
        "packets": packets,
        "results_dir": str(results_dir),
        "web_dir": str(web_data_dir),
    }


def verify_packets(
    results_dir: Path | None = None,
    web_data_dir: Path | None = None,
) -> list[str]:
    """Validate all written packets and check results/web copies and schema copies."""
    results_dir = Path(results_dir or config.RESULTS_DIR)
    web_data_dir = Path(web_data_dir or config.WEB_DATA_DIR)
    issues: list[str] = []
    schema_text = SCHEMA_PATH.read_text(encoding="utf-8")
    try:
        schema = json.loads(schema_text)
    except json.JSONDecodeError as exc:
        return [f"docs/evidence_packet.schema.json is not valid JSON: {exc}"]
    for label, path in (
        ("web/lib/evidence_packet.schema.json", WEB_SCHEMA_COPY),
        ("web/public/data/evidence_packet.schema.json", web_data_dir / "evidence_packet.schema.json"),
    ):
        try:
            if path.read_text(encoding="utf-8") != schema_text:
                issues.append(f"{label} differs from docs/evidence_packet.schema.json")
        except OSError:
            issues.append(f"{label} is missing")
    candidates_payload = _load_json(results_dir / "candidates.json")
    candidate_ids = [
        str(row.get("id")) for row in _list(_dict(candidates_payload).get("candidates"))
        if isinstance(row, dict) and isinstance(row.get("id"), str)
    ]
    if not candidate_ids:
        issues.append("results/candidates.json is missing or has no candidates")
    for candidate_id in candidate_ids:
        rp = results_dir / EVIDENCE_DIRNAME / f"{candidate_id}.json"
        wp = web_data_dir / EVIDENCE_DIRNAME / f"{candidate_id}.json"
        if not rp.is_file():
            issues.append(f"evidence packet {candidate_id} is missing from results/evidence")
            continue
        if not wp.is_file():
            issues.append(f"evidence packet {candidate_id} is missing from web/public/data/evidence")
            continue
        try:
            rtext = rp.read_text(encoding="utf-8")
            wtext = wp.read_text(encoding="utf-8")
        except OSError as exc:
            issues.append(f"evidence packet {candidate_id} cannot be read: {exc}")
            continue
        if rtext != wtext:
            issues.append(f"evidence packet {candidate_id} results and web copies differ")
        try:
            packet = json.loads(rtext)
        except json.JSONDecodeError as exc:
            issues.append(f"evidence packet {candidate_id} is not valid JSON: {exc}")
            continue
        errors = validate_packet(packet, schema)
        for error in errors:
            issues.append(f"evidence packet {candidate_id}: {error}")
        if not isinstance(packet, dict):
            continue
        if packet.get("planet_confirmation") is not False:
            issues.append(f"evidence packet {candidate_id}: planet_confirmation must be false")
        if "confirmation_status" in packet:
            issues.append(f"evidence packet {candidate_id}: unexpected confirmation status field")
    return issues


def check_packets(
    results_dir: Path | None = None,
    web_data_dir: Path | None = None,
) -> dict[str, Any]:
    issues = verify_packets(results_dir, web_data_dir)
    return {"ok": not issues, "errors": issues}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m oso evidence",
        description="Build, validate and check per-candidate evidence packets",
    )
    parser.add_argument("--candidate", action="append", default=None, help="candidate id to write (repeatable); default all")
    parser.add_argument("--commit", default=None, help="input commit sha to record (default git HEAD)")
    parser.add_argument("--check", action="store_true", help="validate written packets without writing")
    parser.add_argument("--json", action="store_true", help="print JSON")
    parser.add_argument("--results-dir", default=None)
    parser.add_argument("--web-dir", default=None)
    parser.add_argument("--pixel-cache-dir", default=None)
    args = parser.parse_args(argv)
    results_dir = Path(args.results_dir) if args.results_dir else None
    web_dir = Path(args.web_dir) if args.web_dir else None
    if args.check:
        report = check_packets(results_dir, web_dir)
    else:
        try:
            report = build_all_packets(
                results_dir, web_dir,
                Path(args.pixel_cache_dir) if args.pixel_cache_dir else None,
                commit=args.commit, candidate_ids=args.candidate,
            )
        except (OSError, ValueError) as exc:
            if args.json:
                print(json.dumps({"ok": False, "errors": [str(exc)]}, indent=1, sort_keys=True))
            else:
                print(f"Evidence packet build failed: {exc}")
            return 1
        report = {
            "ok": True,
            "count": report["count"],
            "ids": report["ids"],
            "commit": report["commit"],
            "generated_at": report["generated_at"],
            "results_dir": report["results_dir"],
            "web_dir": report["web_dir"],
            "errors": [],
        }
    if args.json:
        print(json.dumps(report, indent=1, sort_keys=True))
    elif args.check:
        if report["ok"]:
            print("Evidence packet check passed: all packets are valid and the results and web copies match.")
        else:
            print("Evidence packet check failed:")
            for error in report["errors"]:
                print(f"  - {error}")
    else:
        print(
            f"Wrote {report['count']} evidence packet(s) for commit {report['commit']} "
            f"to {report['results_dir']}/evidence and {report['web_dir']}/evidence."
        )
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
