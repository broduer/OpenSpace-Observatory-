"""Atomic payload writes and shared-result consistency checks.

Every shared dashboard payload has two copies: one under ``results/`` (the
canonical copy) and one under ``web/public/data/``. Writes go to temporary
files in the destination directory first. Only complete JSON is parsed and
renamed into place, and a failed two-file write restores the previous files.
"""

from __future__ import annotations

import json
import os
import uuid
from pathlib import Path
from typing import Iterable

from . import config

SHARED_PAYLOAD_NAMES = (
    "aliassearch.json",
    "candidates.csv",
    "candidates.json",
    "dossiers.json",
    "longsearch.json",
    "pixel_check.json",
    "recent_planets.json",
    "secondlook.json",
    "single_event_pixel.json",
    "single_event_viewer.json",
    "summary.json",
    "survey_targets_results.csv",
    "targets.json",
    "validation.json",
)


def _check_json(text: str, path: Path) -> None:
    if path.suffix.lower() == ".json":
        try:
            json.loads(text)
        except Exception as exc:
            raise ValueError(f"Refusing to write invalid JSON to {path}: {exc}") from exc


def _temp_path(path: Path) -> Path:
    return path.with_name(f".{path.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp")


def _write_temp(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = _temp_path(path)
    with tmp.open("w", encoding="utf-8") as fh:
        fh.write(text)
        fh.flush()
        os.fsync(fh.fileno())
    return tmp


def write_text_atomic(path: Path, text: str) -> None:
    """Write one file completely before it replaces the destination."""
    path = Path(path)
    _check_json(text, path)
    tmp = _write_temp(path, text)
    try:
        os.replace(tmp, path)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise


def _restore(path: Path, old: bytes | None) -> None:
    if old is None:
        path.unlink(missing_ok=True)
        return
    tmp = _write_temp(path, old.decode("utf-8"))
    os.replace(tmp, path)


def write_pair_atomic(results_path: Path, web_path: Path, text: str) -> None:
    """Write both copies from one string and roll back if either rename fails.

    A hard kill between the two renames can still leave one old and one new
    complete file; ``verify_shared_payloads`` detects that mismatch and the
    files themselves are never half-written or invalid JSON.
    """
    results_path, web_path = Path(results_path), Path(web_path)
    _check_json(text, results_path)
    old_results = results_path.read_bytes() if results_path.exists() else None
    old_web = web_path.read_bytes() if web_path.exists() else None
    tmps: list[Path] = []
    replaced: list[Path] = []
    try:
        tmps.append(_write_temp(results_path, text))
        tmps.append(_write_temp(web_path, text))
        os.replace(tmps[0], results_path)
        replaced.append(results_path)
        os.replace(tmps[1], web_path)
        replaced.append(web_path)
    except Exception:
        for tmp in tmps:
            tmp.unlink(missing_ok=True)
        if replaced:
            _restore(results_path, old_results)
            if web_path in replaced:
                _restore(web_path, old_web)
        raise


def sync_pair(results_path: Path, web_path: Path) -> bool:
    """Copy the canonical file to its web twin if they differ."""
    results_path, web_path = Path(results_path), Path(web_path)
    if not results_path.exists():
        return False
    text = results_path.read_text(encoding="utf-8")
    if web_path.exists() and web_path.read_text(encoding="utf-8") == text:
        return False
    write_pair_atomic(results_path, web_path, text)
    return True


def shared_payload_mismatches(
    results_dir: Path | None = None,
    web_data_dir: Path | None = None,
    names: Iterable[str] | None = None,
) -> list[str]:
    """Return a message for every shared file that is missing a copy or differs."""
    results_dir = Path(results_dir or config.RESULTS_DIR)
    web_data_dir = Path(web_data_dir or config.WEB_DATA_DIR)
    wanted = list(names) if names is not None else list(SHARED_PAYLOAD_NAMES)
    problems: list[str] = []
    for name in wanted:
        rp, wp = results_dir / name, web_data_dir / name
        if not rp.exists() and not wp.exists():
            continue
        if not rp.exists():
            problems.append(f"{name}: missing canonical copy under results/")
            continue
        if not wp.exists():
            problems.append(f"{name}: missing dashboard copy under web/public/data/")
            continue
        if rp.read_bytes() != wp.read_bytes():
            problems.append(f"{name}: dashboard copy differs from canonical results copy")
    return problems


def verify_shared_payloads(
    results_dir: Path | None = None,
    web_data_dir: Path | None = None,
    names: Iterable[str] | None = None,
) -> None:
    """Raise ValueError unless every shared dashboard copy matches its canonical file."""
    problems = shared_payload_mismatches(results_dir=results_dir, web_data_dir=web_data_dir, names=names)
    if problems:
        raise ValueError("Shared payload mismatch: " + "; ".join(problems))
