"""Run history snapshots, change diffs, rollback and consistency checks.

Each CLI run that changes a shared payload appends a small snapshot to
``results/run_history.json`` (and its dashboard copy). A snapshot holds the
candidate ranking, numeric result counts, SHA-256 hashes of every shared
payload and the recorded extended-validation sector draw. The dashboard and
``oso changes`` compare the two newest snapshots.

``oso rollback <payload>`` switches one payload pair back one complete version
and then appends a new history snapshot for the rolled-back state, so the
newest snapshot always matches the visible payload bytes. ``run_history.json``
itself is append-only and cannot be rolled back.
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


def extended_sector_draw_summary(results_dir: Path | None = None) -> dict[str, Any] | None:
    """Return the recorded random-sector draw and grid shape from secondlook."""
    results_dir = Path(results_dir or config.RESULTS_DIR)
    second = _read_json(results_dir / "secondlook.json")
    if not isinstance(second, dict):
        return None
    extended = second.get("extended_validation")
    if not isinstance(extended, dict):
        return None
    grid = extended.get("grid")
    if not isinstance(grid, dict):
        return None
    draw = grid.get("sector_draw")
    if not isinstance(draw, dict):
        return None
    stress = grid.get("noisy_stress") or {}
    return {
        "seed": draw.get("seed"),
        "algorithm": draw.get("algorithm"),
        "requested_random_sectors": draw.get("requested_random_sectors"),
        "population_size": draw.get("population_size"),
        "population_sha256": draw.get("population_sha256"),
        "population": draw.get("population") or [],
        "exclude_keys": draw.get("exclude_keys") or [],
        "drawn_keys": draw.get("drawn_keys") or [],
        "drawn": draw.get("drawn") or [],
        "n_sectors": grid.get("n_sectors"),
        "n_pinned_sectors": grid.get("n_pinned_sectors"),
        "n_random_sectors": grid.get("n_random_sectors"),
        "positions_fraction": grid.get("positions_fraction") or [],
        "durations_hours": grid.get("durations_hours") or [],
        "depths_ppm": grid.get("depths_ppm") or [],
        "n_injections_per_config": grid.get("n_injections_per_config"),
        "variant_names": grid.get("variant_names") or [],
        "noisy_stress": {
            "n_sectors": stress.get("n_sectors"),
            "sector_keys": stress.get("sector_keys") or [],
            "positions_fraction": stress.get("positions_fraction") or [],
            "depths_ppm": stress.get("depths_ppm") or [],
            "n_injections_per_config": stress.get("n_injections_per_config"),
        },
    }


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
        ("review_queue", "review_queue.json"),
        ("pixel_check", "pixel_check.json"),
        ("single_event_pixel", "single_event_pixel.json"),
    ):
        data = _read_json(results_dir / filename)
        counts.update(_numeric_counts(prefix, data))
    snapshot: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "recorded_at": utc_now_iso(),
        "ranking": ranking,
        "counts": dict(sorted(counts.items())),
        "payload_hashes": payload_hashes(results_dir),
    }
    draw = extended_sector_draw_summary(results_dir)
    if draw is not None:
        snapshot["extended_sector_draw"] = draw
    return json_clean(snapshot)


def _content_key(snapshot: dict[str, Any]) -> dict[str, Any]:
    return {
        "ranking": snapshot.get("ranking") or [],
        "counts": snapshot.get("counts") or {},
        "payload_hashes": snapshot.get("payload_hashes") or {},
        "extended_sector_draw": snapshot.get("extended_sector_draw") or {},
    }


def load_history(results_dir: Path | None = None) -> dict[str, Any]:
    path, _ = history_paths(results_dir)
    data = _read_json(path)
    if isinstance(data, dict) and isinstance(data.get("runs"), list):
        return data
    return {"schema_version": SCHEMA_VERSION, "runs": []}


def record_run(
    force: bool = False,
    results_dir: Path | None = None,
    web_data_dir: Path | None = None,
) -> dict[str, Any] | None:
    """Append a snapshot when any shared payload changed. Returns the payload."""
    results_dir = Path(results_dir or config.RESULTS_DIR)
    web_data_dir = Path(web_data_dir or config.WEB_DATA_DIR)
    results_path, web_path = history_paths(results_dir, web_data_dir)
    if not payload_hashes(results_dir):
        return None
    history = load_history(results_dir)
    runs = [r for r in history.get("runs") or [] if isinstance(r, dict)]
    snapshot = build_snapshot(results_dir, web_data_dir)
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
            "Each snapshot stores the candidate ranking, scalar result counts, SHA-256 hashes "
            "of every shared payload and the extended-validation random-sector draw record; "
            "the dashboard compares the two newest snapshots."
        ),
        "runs": runs,
    })
    payloads.write_pair_atomic(results_path, web_path, json.dumps(out, indent=1))
    log.info("Run history: appended snapshot %d of %d", len(runs), MAX_RUNS)
    return out


def history_in_sync(
    results_dir: Path | None = None,
    web_data_dir: Path | None = None,
) -> tuple[bool, list[str]]:
    """Check that the newest snapshot hashes match both visible payload copies."""
    explicit_results = results_dir is not None
    results_dir = Path(results_dir or config.RESULTS_DIR)
    if web_data_dir is None and not explicit_results:
        web_data_dir = config.WEB_DATA_DIR
    current = payload_hashes(results_dir)
    web_current = payload_hashes(Path(web_data_dir)) if web_data_dir is not None else {}
    history = load_history(results_dir)
    runs = [r for r in history.get("runs") or [] if isinstance(r, dict)]
    if not runs:
        if not current and not web_current:
            return True, []
        return False, [
            f"no run-history snapshot exists for {len(current) + len(web_current)} visible payload(s)"
        ]
    recorded = runs[-1].get("payload_hashes")
    recorded = recorded if isinstance(recorded, dict) else {}
    issues: list[str] = []
    sides = [("", current)]
    if web_data_dir is not None:
        sides.append(("web/", web_current))
    for prefix, side in sides:
        for name in sorted(set(side) | set(recorded)):
            label = f"{prefix}{name}"
            cur, rec = side.get(name), recorded.get(name)
            if cur is None:
                issues.append(f"{label}: recorded in the latest snapshot but missing from disk")
            elif rec is None:
                issues.append(f"{label}: present on disk but missing from the latest snapshot")
            elif cur.get("sha256") != rec.get("sha256"):
                issues.append(
                    f"{label}: on-disk sha256 {cur.get('sha256')} differs from latest snapshot "
                    f"{rec.get('sha256')}"
                )
            elif cur.get("bytes") != rec.get("bytes"):
                issues.append(
                    f"{label}: on-disk size {cur.get('bytes')} differs from latest snapshot "
                    f"{rec.get('bytes')}"
                )
    return (len(issues) == 0, issues)


def history_alert(
    results_dir: Path | None = None,
    web_data_dir: Path | None = None,
) -> dict[str, Any]:
    """Return payload hash changes that have no matching history snapshot."""
    explicit_results = results_dir is not None
    results_dir = Path(results_dir or config.RESULTS_DIR)
    if web_data_dir is None and not explicit_results:
        web_data_dir = config.WEB_DATA_DIR
    ok, issues = history_in_sync(results_dir, web_data_dir)
    history = load_history(results_dir)
    runs = [r for r in history.get("runs") or [] if isinstance(r, dict)]
    if not runs:
        changed = sorted(payload_hashes(results_dir))
    else:
        changed = sorted({issue.split(":", 1)[0] for issue in issues if ":" in issue})
    return {
        "in_sync": ok,
        "issues": issues,
        "changed_payloads": changed,
        "latest_recorded_at": runs[-1].get("recorded_at") if runs else None,
        "current_hashes": payload_hashes(results_dir),
    }


def _ranking_map(rows: Any) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    if not isinstance(rows, list):
        return out
    for row in rows:
        if not isinstance(row, dict):
            continue
        key = str(row.get("id") if row.get("id") is not None else f"rank-{row.get('rank')}")
        out.setdefault(key, row)
    return out


def diff_snapshots(previous: dict[str, Any] | None, latest: dict[str, Any] | None) -> dict[str, Any]:
    """Return ranking, count and payload-hash differences between two snapshots."""
    prev = previous if isinstance(previous, dict) else None
    new = latest if isinstance(latest, dict) else None
    prev_rank = _ranking_map(prev.get("ranking") if prev else None)
    new_rank = _ranking_map(new.get("ranking") if new else None)
    added, removed, moved = [], [], []
    for key, after in new_rank.items():
        before = prev_rank.get(key)
        if before is None:
            added.append(after)
            continue
        changed = any(
            before.get(field) != after.get(field)
            for field in ("rank", "score", "score_low", "score_high", "kind",
                          "evidence_fingerprint", "period_days")
        )
        if changed:
            moved.append({
                "id": key, "before": before, "after": after,
                "rank_before": before.get("rank"), "rank_after": after.get("rank"),
                "score_before": before.get("score"), "score_after": after.get("score"),
            })
    for key, before in prev_rank.items():
        if key not in new_rank:
            removed.append(before)
    moved.sort(key=lambda row: (row.get("rank_after") if row.get("rank_after") is not None else 999))
    prev_counts = (prev or {}).get("counts") or {}
    new_counts = (new or {}).get("counts") or {}
    count_changes = []
    for key in sorted(set(prev_counts) | set(new_counts)):
        before = prev_counts.get(key)
        after = new_counts.get(key)
        if before != after:
            count_changes.append({"key": key, "before": before, "after": after})
    prev_hashes = (prev or {}).get("payload_hashes") or {}
    new_hashes = (new or {}).get("payload_hashes") or {}
    hash_rows = []
    hash_changes = []
    for name in sorted(set(prev_hashes) | set(new_hashes)):
        b, a = prev_hashes.get(name), new_hashes.get(name)
        b_hash = b.get("sha256") if isinstance(b, dict) else None
        a_hash = a.get("sha256") if isinstance(a, dict) else None
        changed = b_hash != a_hash
        row = {
            "name": name,
            "before": b_hash, "after": a_hash,
            "before_bytes": b.get("bytes") if isinstance(b, dict) else None,
            "after_bytes": a.get("bytes") if isinstance(a, dict) else None,
            "before_schema": b.get("schema_version") if isinstance(b, dict) else None,
            "after_schema": a.get("schema_version") if isinstance(a, dict) else None,
            "changed": changed,
        }
        hash_rows.append(row)
        if changed:
            hash_changes.append(row)
    return {
        "has_comparison": bool(prev and new),
        "ranking_added": added,
        "ranking_removed": removed,
        "ranking_moved": moved,
        "count_changes": count_changes,
        "hash_rows": hash_rows,
        "hash_changes": hash_changes,
        "unchanged_hashes": len(hash_rows) - len(hash_changes),
    }


def changes_data(
    results_dir: Path | None = None,
    web_data_dir: Path | None = None,
) -> dict[str, Any]:
    results_dir = Path(results_dir or config.RESULTS_DIR)
    history = load_history(results_dir)
    runs = [r for r in history.get("runs") or [] if isinstance(r, dict)]
    latest = runs[-1] if runs else None
    previous = runs[-2] if len(runs) > 1 else None
    ok, issues = history_in_sync(results_dir, web_data_dir)
    return {
        "n_runs": len(runs),
        "latest": latest,
        "previous": previous,
        "diff": diff_snapshots(previous, latest),
        "current_hashes": payload_hashes(results_dir),
        "in_sync": ok,
        "issues": issues,
    }


def format_changes(
    results_dir: Path | None = None,
    web_data_dir: Path | None = None,
) -> str:
    """Human-readable change report with the SHA-256 hash of each payload."""
    data = changes_data(results_dir, web_data_dir)
    latest, previous, diff = data["latest"], data["previous"], data["diff"]
    lines: list[str] = [f"Run history snapshots: {data['n_runs']}"]
    if not latest:
        lines.append("No run-history snapshot exists yet.")
    else:
        lines.append(f"Latest snapshot: {latest.get('recorded_at')}")
        lines.append(
            f"Previous snapshot: {previous.get('recorded_at')}"
            if previous else "Previous snapshot: none (only one snapshot recorded)"
        )
        if diff["has_comparison"]:
            lines.append(
                "Ranking: "
                f"+{len(diff['ranking_added'])} -{len(diff['ranking_removed'])} "
                f"moved/rescored {len(diff['ranking_moved'])}"
            )
            for row in diff["ranking_added"]:
                lines.append(f"  added {row.get('id')} rank {row.get('rank')} score {row.get('score')}")
            for row in diff["ranking_removed"]:
                lines.append(f"  removed {row.get('id')} was rank {row.get('rank')}")
            for row in diff["ranking_moved"]:
                lines.append(
                    f"  moved {row['id']} rank {row.get('rank_before')} -> {row.get('rank_after')} "
                    f"score {row.get('score_before')} -> {row.get('score_after')}"
                )
            if not diff["count_changes"]:
                lines.append("Counts: no numeric count changes")
            else:
                lines.append("Count changes:")
                for row in diff["count_changes"]:
                    lines.append(f"  {row['key']}: {row['before']} -> {row['after']}")
        else:
            lines.append("No previous snapshot is available for a comparison.")
    lines.append("Payload hashes (latest snapshot, SHA-256 of each payload):")
    hashes = (latest or {}).get("payload_hashes") or {}
    if not hashes:
        lines.append("  (no payload hashes recorded)")
    else:
        change_by_name = {row["name"]: row for row in diff["hash_changes"]}
        for name in sorted(hashes):
            entry = hashes[name]
            state = "changed" if name in change_by_name else ("unchanged" if diff["has_comparison"] else "recorded")
            prev_row = change_by_name.get(name)
            prev_text = ""
            if prev_row and prev_row.get("before"):
                prev_text = f" previous_sha256={prev_row['before']}"
            schema = f" schema=v{entry['schema_version']}" if "schema_version" in entry else ""
            lines.append(
                f"  {name}: sha256={entry.get('sha256')} bytes={entry.get('bytes')}{schema} "
                f"[{state}]{prev_text}"
            )
        for row in diff["hash_changes"]:
            if row["name"] not in hashes:
                lines.append(
                    f"  {row['name']}: removed (previous_sha256={row.get('before')})"
                )
    if data["in_sync"]:
        lines.append("History consistency: OK (latest snapshot matches visible payload hashes)")
    else:
        lines.append("History consistency: OUT OF STEP")
        for issue in data["issues"]:
            lines.append(f"  {issue}")
    return "\n".join(lines)


def rollback_payload(
    name: str,
    results_dir: Path | None = None,
    web_data_dir: Path | None = None,
) -> dict[str, Any]:
    """Roll one payload pair back one version and keep run history in step."""
    results_dir = Path(results_dir or config.RESULTS_DIR)
    web_data_dir = Path(web_data_dir or config.WEB_DATA_DIR)
    if name not in payloads.SHARED_PAYLOAD_NAMES:
        raise ValueError(
            f"Unknown shared payload {name!r}. Known payloads: "
            + ", ".join(payloads.SHARED_PAYLOAD_NAMES)
        )
    if name == HISTORY_NAME:
        raise ValueError(
            "run_history.json is append-only and cannot be rolled back; "
            "use `oso rollback <payload>` to roll back another payload and record the result."
        )
    rp, wp = results_dir / name, web_data_dir / name
    current = payloads.current_pair_version(rp)
    if current is None:
        raise ValueError(f"No current payload pair exists for {name}")
    previous = payloads.pair_previous_version(rp)
    if not previous:
        raise ValueError(f"No previous payload pair is available for {name}")
    history_exists = (results_dir / HISTORY_NAME).exists()
    if history_exists:
        ok, issues = history_in_sync(results_dir, web_data_dir)
        if not ok:
            raise ValueError(
                "Refusing rollback because run history is already out of step with visible "
                "payloads: " + "; ".join(issues)
            )
    payloads.rollback_pair(rp, wp)
    try:
        payloads.verify_shared_payloads(results_dir, web_data_dir, [name])
        recorded = record_run(results_dir=results_dir, web_data_dir=web_data_dir)
        if recorded is None:
            raise ValueError("Cannot record run history after rollback: no shared payloads found")
        ok, issues = history_in_sync(results_dir, web_data_dir)
        if not ok:
            raise ValueError(
                "Run history is out of step after rollback: " + "; ".join(issues)
            )
    except Exception:
        try:
            payloads.activate_pair_version(rp, wp, current)
            record_run(results_dir=results_dir, web_data_dir=web_data_dir)
            payloads.verify_shared_payloads(results_dir, web_data_dir, [name])
        except Exception:
            log.exception("Failed to restore %s after rollback error", name)
        raise
    runs = load_history(results_dir).get("runs") or []
    return {
        "payload": name,
        "from_version": current,
        "to_version": str(previous),
        "history_runs": len(runs),
        "recorded_at": runs[-1].get("recorded_at") if runs else None,
    }
