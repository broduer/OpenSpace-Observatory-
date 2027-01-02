"""Run history snapshots and "what changed since last run" data.

Each CLI run that changes a shared payload appends a small snapshot to
``results/run_history.json`` (and its dashboard copy). A snapshot holds the
candidate ranking, numeric result counts and SHA-256 hashes of every shared
payload. The dashboard compares the two newest snapshots.
"""

from __future__ import annotations

import hashlib
import json
import logging
from pathlib import Path
from typing import Any

from . import config, payloads
from .utils import json_clean, utc_now_iso

log = logging.getLogger("oso")

SCHEMA_VERSION = 1
MAX_RUNS = 20
HISTORY_NAME = "run_history.json"


def history_paths(
    results_dir: Path | None = None, web_data_dir: Path | None = None
) -> tuple[Path, Path]:
    results_dir = Path(results_dir or config.RESULTS_DIR)
    web_data_dir = Path(web_data_dir or config.WEB_DATA_DIR)
    return results_dir / HISTORY_NAME, web_data_dir / HISTORY_NAME


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def _numeric_counts(prefix: str, data: Any) -> dict[str, float | int]:
    out: dict[str, float | int] = {}
    if not isinstance(data, dict):
        return out
    counts = data.get("counts")
    if not isinstance(counts, dict):
        return out
    for key, value in counts.items():
        if isinstance(value, bool):
            continue
        if isinstance(value, (int, float)):
            out[f"{prefix}.{key}"] = value
    return out


def payload_hashes(results_dir: Path | None = None) -> dict[str, dict[str, Any]]:
    results_dir = Path(results_dir or config.RESULTS_DIR)
    hashes: dict[str, dict[str, Any]] = {}
    for name in payloads.SHARED_PAYLOAD_NAMES:
        if name == HISTORY_NAME:
            continue
        path = results_dir / name
        if not path.exists():
            continue
        raw = path.read_bytes()
        entry: dict[str, Any] = {
            "sha256": hashlib.sha256(raw).hexdigest(),
            "bytes": len(raw),
        }
        if name.endswith(".json"):
            data = _read_json(path)
            if isinstance(data, dict) and isinstance(data.get("schema_version"), int):
                entry["schema_version"] = data["schema_version"]
        hashes[name] = entry
    return hashes


def build_snapshot(results_dir: Path | None = None, web_data_dir: Path | None = None) -> dict[str, Any]:
    results_dir = Path(results_dir or config.RESULTS_DIR)
    long_payload = _read_json(results_dir / "longsearch.json") or {}
    ranking: list[dict[str, Any]] = []
    for row in long_payload.get("candidate_ranking") or []:
        if not isinstance(row, dict):
            continue
        ranking.append({
            "rank": row.get("rank"),
            "id": row.get("id"),
            "kind": row.get("kind"),
            "sector": row.get("sector"),
            "period_days": row.get("period_days"),
            "score": row.get("score"),
            "score_low": row.get("score_low"),
            "score_high": row.get("score_high"),
            "evidence_fingerprint": row.get("evidence_fingerprint"),
        })
    counts: dict[str, float | int] = {}
    for prefix, filename in (
        ("longsearch", "longsearch.json"),
        ("secondlook", "secondlook.json"),
        ("pixel_check", "pixel_check.json"),
        ("single_event_pixel", "single_event_pixel.json"),
    ):
        data = _read_json(results_dir / filename)
        counts.update(_numeric_counts(prefix, data))
    return json_clean({
        "schema_version": SCHEMA_VERSION,
        "recorded_at": utc_now_iso(),
        "ranking": ranking,
        "counts": dict(sorted(counts.items())),
        "payload_hashes": payload_hashes(results_dir),
    })


def _content_key(snapshot: dict[str, Any]) -> dict[str, Any]:
    return {
        "ranking": snapshot.get("ranking") or [],
        "counts": snapshot.get("counts") or {},
        "payload_hashes": snapshot.get("payload_hashes") or {},
    }


def load_history(results_dir: Path | None = None) -> dict[str, Any]:
    path, _ = history_paths(results_dir)
    data = _read_json(path)
    if isinstance(data, dict) and isinstance(data.get("runs"), list):
        return data
    return {"schema_version": SCHEMA_VERSION, "runs": []}


def record_run(force: bool = False) -> dict[str, Any] | None:
    """Append a snapshot when any shared payload changed. Returns the payload."""
    results_path, web_path = history_paths()
    if not payload_hashes():
        return None
    history = load_history()
    runs = [r for r in history.get("runs") or [] if isinstance(r, dict)]
    snapshot = build_snapshot()
    if runs and not force and _content_key(runs[-1]) == _content_key(snapshot):
        if results_path.exists():
            try:
                payloads.sync_pair(results_path, web_path)
            except OSError:
                pass
        return history
    runs.append(snapshot)
    runs = runs[-MAX_RUNS:]
    out = json_clean({
        "schema_version": SCHEMA_VERSION,
        "generated_at": snapshot["recorded_at"],
        "method": (
            "Snapshots are appended by the CLI after shared payloads pass the equality check. "
            "Each snapshot stores the candidate ranking, scalar result counts and SHA-256 hashes "
            "of every shared payload; the dashboard compares the two newest snapshots."
        ),
        "runs": runs,
    })
    payloads.write_pair_atomic(results_path, web_path, json.dumps(out, indent=1))
    log.info("Run history: appended snapshot %d of %d", len(runs), MAX_RUNS)
    return out
