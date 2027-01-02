"""SHA-256 integrity checks for cached TESS target pixel files and processed light curves.

This module uses only the Python standard library so the same cache check runs
from the scientific pipeline, from Node's prebuild guard, and from CI without
installing scientific dependencies:

    python -m oso tpf-checksums --verify
    python -m oso tpf-checksums

Normal reads require a ``.sha256`` sidecar beside every cached TPF
(``*-s_tp.fits``) and every cached processed light curve (``tic_*_s*.npz``). A
missing sidecar is hashed once, written atomically with a unique temporary
file, and accepted as verified (backfill on read). A mismatch fails without a
network fallback. ``--verify`` never creates or changes a sidecar; it skips
cleanly when a cache directory is absent so a fresh checkout can build.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import secrets
import sys
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Iterator

TPF_CHECKSUM_SUFFIX = ".sha256"
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
DEFAULT_DIR = Path(__file__).resolve().parent.parent / "data" / "cache" / "pixel" / "raw"
DEFAULT_PROC_DIR = Path(__file__).resolve().parent.parent / "data" / "cache" / "proc"
TPF_PATTERN = "*-s_tp.fits"
PROC_PATTERN = "tic_*_s*.npz"


def tpf_checksum_path(path: Path) -> Path:
    """Return the required SHA-256 sidecar path for a cached file."""
    path = Path(path)
    return path.with_name(path.name + TPF_CHECKSUM_SUFFIX)


def proc_checksum_path(path: Path) -> Path:
    """Return the required SHA-256 sidecar path for a cached light curve."""
    return tpf_checksum_path(path)


def sha256_file(path: Path) -> str:
    """Hash one file once with a streaming SHA-256 read."""
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def unique_temp_path(target: Path) -> Path:
    """Return a unique temp name with process id and random suffix."""
    target = Path(target)
    while True:
        candidate = target.with_name(
            f"{target.name}.{os.getpid()}.{secrets.token_hex(6)}.tmp"
        )
        if not candidate.exists():
            return candidate


@contextmanager
def cache_dir_lock(directory: Path, *, shared: bool = False) -> Iterator[None]:
    """Lock cache file plus sidecar access across threads and processes.

    Writers take an exclusive lock; readers take a shared lock so a rewrite
    cannot swap the file and sidecar between verification and reading. The lock
    is on the directory itself so no lock file is left in the cache. Platforms
    without ``fcntl`` fall back to no inter-process lock; sidecar writes and
    temporary names are still atomic and unique.
    """
    directory = Path(directory)
    if not directory.exists():
        yield
        return
    try:
        import fcntl
    except ImportError:  # pragma: no cover - non-POSIX platforms
        yield
        return
    fd = os.open(directory, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_SH if shared else fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


def write_cache_entry(
    target: Path,
    write_func: Callable[[Any], None],
    *,
    sidecar_writer: Callable[[Path, str], Path] | None = None,
    digest: str | None = None,
) -> Path:
    """Atomically write one cache file and its sidecar under a directory lock.

    The temp file is written exclusively with a unique name. The old sidecar
    is removed before the cache file rename, so a crash after the rename leaves
    a cache file with no sidecar that the next read re-hashes and backfills
    instead of a stale sidecar mismatch.
    """
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    writer = write_sidecar_digest if sidecar_writer is None else sidecar_writer
    with cache_dir_lock(target.parent):
        tmp = None
        try:
            while True:
                tmp = unique_temp_path(target)
                try:
                    handle = open(tmp, "xb")
                    break
                except FileExistsError:
                    continue
            with handle:
                write_func(handle)
                handle.flush()
            if digest is None:
                digest = sha256_file(tmp)
            tpf_checksum_path(target).unlink(missing_ok=True)
            tmp.replace(target)
            tmp = None
            writer(target, digest)
        finally:
            if tmp is not None:
                try:
                    tmp.unlink(missing_ok=True)
                except OSError:
                    pass
    return target


def write_sidecar_digest(path: Path, digest: str) -> Path:
    """Write one sidecar through a unique temp file, then atomically rename it."""
    path = Path(path)
    sidecar = tpf_checksum_path(path)
    text = f"{digest}  {path.name}\n"
    tmp = unique_temp_path(sidecar)
    while True:
        try:
            with open(tmp, "x", encoding="utf-8") as handle:
                handle.write(text)
            break
        except FileExistsError:
            tmp = unique_temp_path(sidecar)
        except BaseException:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
            raise
    try:
        tmp.replace(sidecar)
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
    return sidecar


def _resolve_io(
    sha256_func: Callable[[Path], str] | None,
    writer: Callable[[Path, str], Path] | None,
) -> tuple[Callable[[Path], str], Callable[[Path, str], Path]]:
    return (
        sha256_file if sha256_func is None else sha256_func,
        write_sidecar_digest if writer is None else writer,
    )


def write_checksum(
    path: Path,
    digest: str | None = None,
    *,
    sha256_func: Callable[[Path], str] | None = None,
    writer: Callable[[Path, str], Path] | None = None,
) -> Path:
    """Hash a cached file once if needed and write its SHA-256 sidecar."""
    hash_file, write_sidecar = _resolve_io(sha256_func, writer)
    path = Path(path)
    if digest is None:
        digest = hash_file(path)
    return write_sidecar(path, digest)


def write_proc_checksum(
    path: Path,
    digest: str | None = None,
    *,
    sha256_func: Callable[[Path], str] | None = None,
    writer: Callable[[Path, str], Path] | None = None,
) -> Path:
    """Hash a cached processed light curve if needed and write its sidecar."""
    return write_checksum(
        path, digest, sha256_func=sha256_func, writer=writer,
    )


def verify_file_checksum(
    path: Path,
    *,
    label: str,
    backfill: bool = True,
    sha256_func: Callable[[Path], str] | None = None,
    writer: Callable[[Path, str], Path] | None = None,
) -> str:
    """Verify one cached file on read and optionally backfill a missing sidecar."""
    hash_file, write_sidecar = _resolve_io(sha256_func, writer)
    path = Path(path)
    sidecar = tpf_checksum_path(path)
    if sidecar.exists():
        try:
            parts = sidecar.read_text(encoding="utf-8").split()
        except OSError as exc:
            raise ValueError(f"{label} checksum file unreadable for {path.name}: {exc}") from exc
        expected = parts[0].lower() if parts else ""
        if not SHA256_RE.fullmatch(expected):
            raise ValueError(f"{label} checksum file is invalid for {path.name}")
        actual = hash_file(path)
        if actual != expected:
            raise ValueError(
                f"{label} checksum mismatch for {path.name}: expected {expected}, got {actual}"
            )
        return actual
    if not backfill:
        raise ValueError(f"{label} {path.name} has no checksum sidecar")
    actual = hash_file(path)
    try:
        write_sidecar(path, actual)
    except OSError as exc:
        raise ValueError(
            f"{label} {path.name} has no checksum sidecar and the cache is read-only or not writable: {exc}"
        ) from exc
    return actual


def verify_checksum(
    path: Path,
    *,
    backfill: bool = True,
    sha256_func: Callable[[Path], str] | None = None,
    writer: Callable[[Path, str], Path] | None = None,
) -> str:
    """Verify a cached TPF on read and optionally backfill a missing sidecar."""
    return verify_file_checksum(
        path, label="cached TPF", backfill=backfill,
        sha256_func=sha256_func, writer=writer,
    )


def verify_proc_checksum(
    path: Path,
    *,
    backfill: bool = True,
    sha256_func: Callable[[Path], str] | None = None,
    writer: Callable[[Path, str], Path] | None = None,
) -> str:
    """Verify a cached processed light curve on read and optionally backfill."""
    return verify_file_checksum(
        path, label="cached light curve", backfill=backfill,
        sha256_func=sha256_func, writer=writer,
    )


def _scan_cache_checksums(
    directory: Path | str | None,
    *,
    default_dir: Path,
    pattern: str,
    kind: str,
    verify_only: bool,
    sha256_func: Callable[[Path], str] | None = None,
    writer: Callable[[Path, str], Path] | None = None,
) -> dict[str, Any]:
    hash_file, write_sidecar = _resolve_io(sha256_func, writer)
    target = Path(directory) if directory is not None else default_dir
    noun = "TPF" if kind == "tpf" else "Light-curve"
    label = "cached TPF" if kind == "tpf" else "cached light curve"
    result: dict[str, Any] = {
        "directory": str(target),
        "kind": kind,
        "mode": "verify" if verify_only else "backfill",
        "checked": 0,
        "created": 0,
        "verified": 0,
        "missing": 0,
        "failed": 0,
        "skipped": False,
        "errors": [],
        "ok": True,
    }
    if not target.exists():
        if verify_only:
            result["skipped"] = True
            result["ok"] = True
            return result
        result["failed"] = 1
        result["errors"].append({
            "file": str(target),
            "error": f"{noun} cache directory does not exist",
        })
        result["ok"] = False
        return result
    if not target.is_dir():
        result["failed"] = 1
        result["errors"].append({
            "file": str(target),
            "error": f"{noun} cache path is not a directory",
        })
        result["ok"] = False
        return result
    for path in sorted(target.glob(pattern)):
        result["checked"] += 1
        had_sidecar = tpf_checksum_path(path).exists()
        try:
            verify_file_checksum(
                path,
                label=label,
                backfill=not verify_only,
                sha256_func=hash_file,
                writer=write_sidecar,
            )
        except (OSError, ValueError) as exc:
            result["failed"] += 1
            if verify_only and not had_sidecar:
                result["missing"] += 1
            result["errors"].append({"file": path.name, "error": str(exc)})
            continue
        if verify_only or had_sidecar:
            result["verified"] += 1
        else:
            result["created"] += 1
    result["ok"] = result["failed"] == 0
    return result


def scan_checksums(
    directory: Path | str | None = None,
    *,
    verify_only: bool = False,
    sha256_func: Callable[[Path], str] | None = None,
    writer: Callable[[Path, str], Path] | None = None,
) -> dict[str, Any]:
    """Verify or backfill every cached TPF sidecar in one directory."""
    return _scan_cache_checksums(
        directory, default_dir=DEFAULT_DIR, pattern=TPF_PATTERN, kind="tpf",
        verify_only=verify_only, sha256_func=sha256_func, writer=writer,
    )


def scan_proc_checksums(
    directory: Path | str | None = None,
    *,
    verify_only: bool = False,
    sha256_func: Callable[[Path], str] | None = None,
    writer: Callable[[Path, str], Path] | None = None,
) -> dict[str, Any]:
    """Verify or backfill every cached processed light-curve sidecar."""
    return _scan_cache_checksums(
        directory, default_dir=DEFAULT_PROC_DIR, pattern=PROC_PATTERN, kind="proc",
        verify_only=verify_only, sha256_func=sha256_func, writer=writer,
    )


def backfill_checksums(
    directory: Path | str | None = None,
    *,
    sha256_func: Callable[[Path], str] | None = None,
    writer: Callable[[Path, str], Path] | None = None,
) -> dict[str, Any]:
    return scan_checksums(
        directory, verify_only=False, sha256_func=sha256_func, writer=writer,
    )


def verify_checksums(
    directory: Path | str | None = None,
    *,
    sha256_func: Callable[[Path], str] | None = None,
    writer: Callable[[Path, str], Path] | None = None,
) -> dict[str, Any]:
    return scan_checksums(
        directory, verify_only=True, sha256_func=sha256_func, writer=writer,
    )


def backfill_proc_checksums(
    directory: Path | str | None = None,
    *,
    sha256_func: Callable[[Path], str] | None = None,
    writer: Callable[[Path, str], Path] | None = None,
) -> dict[str, Any]:
    return scan_proc_checksums(
        directory, verify_only=False, sha256_func=sha256_func, writer=writer,
    )


def verify_proc_checksums(
    directory: Path | str | None = None,
    *,
    sha256_func: Callable[[Path], str] | None = None,
    writer: Callable[[Path, str], Path] | None = None,
) -> dict[str, Any]:
    return scan_proc_checksums(
        directory, verify_only=True, sha256_func=sha256_func, writer=writer,
    )


def _detect_kinds(directory: Path | str | None, kind: str | None) -> tuple[str, ...]:
    if kind == "all":
        return ("tpf", "proc")
    if kind in ("tpf", "proc"):
        return (kind,)
    if directory is None:
        return ("tpf", "proc")
    target = Path(directory)
    if target.is_dir():
        has_tpf = any(target.glob(TPF_PATTERN))
        has_proc = any(target.glob(PROC_PATTERN))
        if has_proc and not has_tpf:
            return ("proc",)
        if has_tpf and has_proc:
            return ("tpf", "proc")
    return ("tpf",)


def _combine_results(results: dict[str, dict[str, Any]], verify_only: bool) -> dict[str, Any]:
    ordered = {kind: results[kind] for kind in ("tpf", "proc") if kind in results}
    return {
        "directory": "; ".join(f"{kind}={r['directory']}" for kind, r in ordered.items()),
        "directories": {kind: r["directory"] for kind, r in ordered.items()},
        "kind": "all",
        "mode": "verify" if verify_only else "backfill",
        "checked": sum(r["checked"] for r in ordered.values()),
        "created": sum(r["created"] for r in ordered.values()),
        "verified": sum(r["verified"] for r in ordered.values()),
        "missing": sum(r["missing"] for r in ordered.values()),
        "failed": sum(r["failed"] for r in ordered.values()),
        "skipped": all(r["skipped"] for r in ordered.values()),
        "ok": all(r["ok"] for r in ordered.values()),
        "errors": [
            {"cache": kind, **error}
            for kind, r in ordered.items()
            for error in r["errors"]
        ],
        "caches": ordered,
    }


def run_checks(
    directory: Path | str | None = None,
    *,
    verify_only: bool = False,
    kind: str | None = None,
) -> dict[str, Any]:
    """Verify or backfill one cache, or both caches by default."""
    kinds = _detect_kinds(directory, kind)
    results: dict[str, dict[str, Any]] = {}
    for one_kind in kinds:
        if one_kind == "tpf":
            results[one_kind] = _scan_cache_checksums(
                directory, default_dir=DEFAULT_DIR, pattern=TPF_PATTERN, kind="tpf",
                verify_only=verify_only,
            )
        else:
            results[one_kind] = _scan_cache_checksums(
                directory, default_dir=DEFAULT_PROC_DIR, pattern=PROC_PATTERN,
                kind="proc", verify_only=verify_only,
            )
    if len(kinds) == 1:
        return results[kinds[0]]
    return _combine_results(results, verify_only)


def format_result(result: dict[str, Any]) -> str:
    if "caches" in result:
        return "\n".join(format_result(one) for one in result["caches"].values())
    directory = result.get("directory", "")
    prefix = "Light-curve" if result.get("kind") == "proc" else "TPF"
    if result.get("skipped"):
        return f"{prefix} checksums in {directory}: skipped (cache directory absent)"
    if result.get("mode") == "verify":
        return (
            f"{prefix} checksum verification in {directory}: {result.get('checked', 0)} checked, "
            f"{result.get('verified', 0)} verified, {result.get('missing', 0)} missing, "
            f"{result.get('failed', 0)} failed"
        )
    return (
        f"{prefix} checksums in {directory}: {result.get('checked', 0)} checked, "
        f"{result.get('created', 0)} created, {result.get('verified', 0)} verified, "
        f"{result.get('failed', 0)} failed"
    )


def print_result(result: dict[str, Any], *, json_mode: bool = False) -> None:
    if json_mode:
        print(json.dumps(result, indent=2, sort_keys=True))
        return
    print(format_result(result))
    for failure in result["errors"]:
        prefix = f"{failure['cache']} " if failure.get("cache") else ""
        print(f"  - {prefix}{failure['file']}: {failure['error']}", file=sys.stderr)


def run_command(args: argparse.Namespace) -> int:
    result = run_checks(
        getattr(args, "dir", None),
        verify_only=bool(getattr(args, "verify", False)),
        kind=getattr(args, "kind", None),
    )
    print_result(result, json_mode=bool(getattr(args, "json", False)))
    return 0 if result["ok"] else 1


def add_tpf_checksums_arguments(parser: argparse.ArgumentParser) -> argparse.ArgumentParser:
    """Add the shared tpf-checksums options to a CLI parser."""
    parser.add_argument(
        "--dir", default=None,
        help="cache directory (default: both repository caches; detected from files when given)",
    )
    parser.add_argument(
        "--kind", choices=("all", "tpf", "proc"), default=None,
        help="cache kind: all (both caches), tpf (target pixel files), or proc (processed light curves)",
    )
    parser.add_argument(
        "--verify", action="store_true",
        help="verify existing sidecars only; never create one; skip when a cache directory is absent",
    )
    parser.add_argument("--json", action="store_true", help="print JSON instead of text")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m oso tpf-checksums",
        description=(
            "Backfill or verify SHA-256 sidecars for cached TPFs and processed "
            "light curves (both caches by default)"
        ),
    )
    add_tpf_checksums_arguments(parser)
    args = parser.parse_args(argv)
    return run_command(args)


if __name__ == "__main__":
    raise SystemExit(main())
