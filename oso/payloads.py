"""Atomic payload writes and shared-result consistency checks.

Every shared dashboard payload has two visible copies: one under ``results/``
(the canonical copy) and one under ``web/public/data/``. Both are links through
a single versioned pair folder and one atomic ``current`` pointer. A write
builds a complete new version folder (both copies), then switches the pointer
with one atomic symlink rename, so a crash at any point leaves either the old
pair or the new pair visible, never a mixed pair. ``rollback_pair`` switches
the pointer back to the previous version.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
import time
import uuid
from pathlib import Path
from typing import Iterable

from . import config

log = logging.getLogger("oso")

SHARED_PAYLOAD_NAMES = (
    "aliassearch.json",
    "candidates.csv",
    "candidates.json",
    "dossiers.json",
    "longsearch.json",
    "pixel_check.json",
    "recent_planets.json",
    "review_queue.json",
    "run_history.json",
    "secondlook.json",
    "single_event_pixel.json",
    "single_event_viewer.json",
    "summary.json",
    "survey_targets_results.csv",
    "targets.json",
    "validation.json",
)

PAIR_ROOT_DIRNAME = ".payload_pairs"
CURRENT_POINTER = "current"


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
    with tmp.open("w", encoding="utf-8", newline="") as fh:
        fh.write(text)
        fh.flush()
        os.fsync(fh.fileno())
    return tmp


def _fsync_dir(path: Path) -> None:
    try:
        fd = os.open(path, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def write_text_atomic(path: Path, text: str) -> None:
    """Write one file completely before it replaces the destination."""
    path = Path(path)
    _check_json(text, path)
    tmp = _write_temp(path, text)
    try:
        os.replace(tmp, path)
        _fsync_dir(path.parent)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise


def _pair_root(results_path: Path) -> Path:
    return results_path.parent / PAIR_ROOT_DIRNAME / results_path.name


def _current_version(pair_root: Path) -> str | None:
    pointer = pair_root / CURRENT_POINTER
    if not pointer.is_symlink() and not pointer.exists():
        return None
    try:
        target = os.readlink(pointer)
    except OSError:
        return None
    version = Path(target).name
    version_dir = pair_root / version
    if not (version_dir / "results").is_dir() or not (version_dir / "web").is_dir():
        return None
    return version


def _new_version_id() -> str:
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    return f"{stamp}-{uuid.uuid4().hex[:8]}"


def _write_version_files(
    results_path: Path, web_path: Path, text: str, version_dir: Path,
    version: str, previous: str | None,
) -> None:
    """Write both payload copies and metadata inside a new version folder."""
    rdir, wdir = version_dir / "results", version_dir / "web"
    rdir.mkdir(parents=True, exist_ok=True)
    wdir.mkdir(parents=True, exist_ok=True)
    for target in (rdir / results_path.name, wdir / results_path.name):
        tmp = _write_temp(target, text)
        os.replace(tmp, target)
    meta = {
        "name": results_path.name,
        "version": version,
        "previous": previous,
        "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        "bytes": len(text.encode("utf-8")),
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    meta_tmp = _write_temp(version_dir / "pair.json", json.dumps(meta, indent=1))
    os.replace(meta_tmp, version_dir / "pair.json")
    for directory in (version_dir, rdir, wdir):
        _fsync_dir(directory)


def _set_pointer(pair_root: Path, version: str) -> None:
    """Atomically switch the single ``current`` symlink to a version folder."""
    pair_root.mkdir(parents=True, exist_ok=True)
    pointer = pair_root / CURRENT_POINTER
    tmp = pair_root / f".{CURRENT_POINTER}.{os.getpid()}.{uuid.uuid4().hex}.tmp"
    try:
        os.symlink(version, tmp)
        os.replace(tmp, pointer)
        _fsync_dir(pair_root)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise


def _install_link(link_path: Path, target: str) -> None:
    """Atomically replace a path with a symlink to a relative target."""
    link_path.parent.mkdir(parents=True, exist_ok=True)
    if link_path.is_symlink():
        try:
            if os.readlink(link_path) == target:
                return
        except OSError:
            pass
    tmp = link_path.with_name(f".{link_path.name}.{os.getpid()}.{uuid.uuid4().hex}.link")
    try:
        os.symlink(target, tmp)
        os.replace(tmp, link_path)
        _fsync_dir(link_path.parent)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise


def _link_targets(results_path: Path, web_path: Path, pair_root: Path) -> tuple[str, str]:
    current = pair_root / CURRENT_POINTER
    r_target = os.path.relpath(current / "results" / results_path.name, results_path.parent)
    w_target = os.path.relpath(current / "web" / web_path.name, web_path.parent)
    return r_target, w_target


def _write_legacy_version(
    results_path: Path, web_path: Path, pair_root: Path,
    old_results: bytes | None, old_web: bytes | None,
) -> str:
    """Store existing regular files as the first version so links keep old data."""
    version = "legacy-" + _new_version_id()
    version_dir = pair_root / version
    if old_results is not None:
        canonical_text = old_results.decode("utf-8", errors="replace")
    else:
        canonical_text = (old_web or b"").decode("utf-8", errors="replace")
    # Both visible links point at the canonical bytes. If the old dashboard copy
    # differed, the one-time migration aligns it with the canonical copy instead
    # of preserving a pre-existing mismatch.
    _write_version_files(results_path, web_path, canonical_text, version_dir, version, None)
    _set_pointer(pair_root, version)
    return version


def _prune_versions(pair_root: Path, keep: set[str]) -> None:
    if not pair_root.is_dir():
        return
    versions: list[tuple[float, str]] = []
    for child in pair_root.iterdir():
        if child.is_dir() and not child.is_symlink() and not child.name.startswith("."):
            try:
                versions.append((child.stat().st_mtime, child.name))
            except OSError:
                continue
    versions.sort(reverse=True)
    allowed = set(keep)
    for _mtime, name in versions:
        if name in allowed:
            continue
        shutil.rmtree(pair_root / name, ignore_errors=True)


def write_pair_atomic(results_path: Path, web_path: Path, text: str) -> None:
    """Write both copies into a versioned folder and switch one pointer atomically."""
    results_path, web_path = Path(results_path), Path(web_path)
    _check_json(text, results_path)
    pair_root = _pair_root(results_path)
    old_version = _current_version(pair_root)
    old_results = results_path.read_bytes() if results_path.exists() else None
    old_web = web_path.read_bytes() if web_path.exists() else None
    if old_version is None and (old_results is not None or old_web is not None):
        # One-time migration from regular files: store the old canonical bytes
        # as a legacy version, point current at it, and install both visible
        # links. If the bytes being written match those old bytes, no second
        # identical version is stored.
        canonical_bytes = old_results if old_results is not None else old_web
        legacy = _write_legacy_version(
            results_path, web_path, pair_root, old_results, old_web
        )
        old_version = legacy
        r_target, w_target = _link_targets(results_path, web_path, pair_root)
        _install_link(results_path, r_target)
        _install_link(web_path, w_target)
        if canonical_bytes == text.encode("utf-8"):
            _prune_versions(pair_root, {legacy})
            _refresh_manifest_sidecar(results_path, web_path)
            return
    version = _new_version_id()
    version_dir = pair_root / version
    installed_new = False
    try:
        _write_version_files(results_path, web_path, text, version_dir, version, old_version)
        r_target, w_target = _link_targets(results_path, web_path, pair_root)
        # Links point through the pointer; the old version stays visible until
        # the pointer changes, so both copies switch together.
        _install_link(results_path, r_target)
        _install_link(web_path, w_target)
        _set_pointer(pair_root, version)
        installed_new = True
        keep = {version}
        if old_version:
            keep.add(old_version)
        _prune_versions(pair_root, keep)
        _refresh_manifest_sidecar(results_path, web_path)
    except Exception:
        if not installed_new:
            shutil.rmtree(version_dir, ignore_errors=True)
        raise


def _refresh_manifest_sidecar(results_path: Path, web_path: Path) -> None:
    """Rebuild the provenance sidecar when one already exists for this payload directory."""
    results_dir, web_dir = Path(results_path).parent, Path(web_path).parent
    if not (results_dir / "manifest.json").exists() and not (web_dir / "manifest.json").exists():
        return
    try:
        from . import manifest
        manifest.refresh_if_present(results_dir, web_dir)
    except Exception as exc:
        log.warning("Provenance manifest sidecar refresh failed: %s", exc)


def activate_pair_version(results_path: Path, web_path: Path | None, version: str) -> None:
    """Switch one pair to a named complete version (used by rollback and recovery)."""
    results_path = Path(results_path)
    pair_root = _pair_root(results_path)
    version_dir = pair_root / str(version)
    if not (version_dir / "results" / results_path.name).is_file() or not (
        version_dir / "web" / results_path.name
    ).is_file():
        raise ValueError(f"Payload pair version {version} is incomplete for {results_path.name}")
    meta_path = version_dir / "pair.json"
    if meta_path.exists():
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        raw = (version_dir / "results" / results_path.name).read_bytes()
        if meta.get("sha256") and meta["sha256"] != hashlib.sha256(raw).hexdigest():
            raise ValueError(f"Payload pair version {version} checksum mismatch for {results_path.name}")
    if web_path is not None:
        r_target, w_target = _link_targets(results_path, Path(web_path), pair_root)
        _install_link(results_path, r_target)
        _install_link(Path(web_path), w_target)
    _set_pointer(pair_root, str(version))


def rollback_pair(results_path: Path, web_path: Path | None = None) -> str:
    """Switch the pair pointer back to the previous complete version."""
    results_path = Path(results_path)
    pair_root = _pair_root(results_path)
    current = _current_version(pair_root)
    if current is None:
        raise ValueError(f"No current payload pair exists for {results_path.name}")
    meta_path = pair_root / current / "pair.json"
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise ValueError(f"Cannot read pair metadata for {results_path.name}: {exc}") from exc
    previous = meta.get("previous")
    if not previous or not (pair_root / previous / "results").is_dir():
        raise ValueError(f"No previous payload pair is available for {results_path.name}")
    activate_pair_version(results_path, web_path, str(previous))
    return str(previous)


def current_pair_version(results_path: Path) -> str | None:
    return _current_version(_pair_root(Path(results_path)))


def pair_previous_version(results_path: Path) -> str | None:
    version = current_pair_version(results_path)
    if version is None:
        return None
    try:
        meta = json.loads((_pair_root(Path(results_path)) / version / "pair.json").read_text())
    except Exception:
        return None
    return meta.get("previous")


def sync_pair(results_path: Path, web_path: Path) -> bool:
    """Copy the canonical bytes to the web twin if they differ exactly."""
    results_path, web_path = Path(results_path), Path(web_path)
    if not results_path.exists():
        return False
    raw = results_path.read_bytes()
    if web_path.exists() and web_path.read_bytes() == raw:
        return False
    write_pair_atomic(results_path, web_path, raw.decode("utf-8"))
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
        # A dangling symlink has exists() == False, so check is_symlink() too:
        # a deleted pair folder or broken current pointer must fail, not be skipped.
        if (rp.is_symlink() and not rp.exists()) or (wp.is_symlink() and not wp.exists()):
            problems.append(f"{name}: visible pair symlink is broken (missing pair folder or current pointer)")
            continue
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
            continue
        pair_root = results_dir / PAIR_ROOT_DIRNAME / name
        pointer = pair_root / CURRENT_POINTER
        if pointer.exists() or pointer.is_symlink():
            version = _current_version(pair_root)
            if version is None:
                problems.append(f"{name}: pair pointer is broken")
                continue
            vres = pair_root / version / "results" / name
            vweb = pair_root / version / "web" / name
            if not vres.exists() or not vweb.exists():
                problems.append(f"{name}: current pair version is incomplete")
                continue
            current_bytes = rp.read_bytes()
            if vres.read_bytes() != current_bytes or vweb.read_bytes() != current_bytes:
                problems.append(f"{name}: visible copy does not match current pair version")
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
