"""SHA-256 integrity, atomic writes and temp cleanup for every OSO cache.

This module uses only the Python standard library so the same cache checks run
from the scientific pipeline, from Node's prebuild guard, and from CI without
installing scientific dependencies:

    python -m oso tpf-checksums --verify
    python -m oso tpf-checksums
    python -m oso cache-clean [--json]

Normal reads require a ``.sha256`` sidecar beside every cached file. A missing
sidecar is hashed once, written atomically with a unique temporary file, and
accepted as verified (backfill on read). A mismatch fails without a network
fallback. ``--verify`` never creates or changes a sidecar; it skips cleanly
when a cache directory is absent so a fresh checkout can build.

Writers use one shared atomic writer ``write_cache_entry`` with a directory
lock, a unique temp name ``<file>.<pid>.<12 hex>.tmp`` and an old-sidecar unlink
before the cache rename. A safe automatic sweep removes only our own temp names
in the target directory at the start of each write. ``cache-clean`` removes
leftover temp files from all cache folders (or one chosen directory) and never
touches a real cache file or sidecar.
"""

from __future__ import annotations

import argparse
import errno
import hashlib
import json
import os
import re
import secrets
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator

TPF_CHECKSUM_SUFFIX = ".sha256"
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
CACHE_TEMP_RE = re.compile(r"^.+\.\d+\.[0-9a-f]{12}\.tmp$")
GAIA_NEIGHBOR_RE = re.compile(r"^ra[-0-9.]+_dec[-0-9.]+_r[-0-9.eE]+\.json$")
GAIA_VARIABILITY_RE = re.compile(r"^ra[-0-9.]+_dec[-0-9.]+\.json$")

ROOT = Path(__file__).resolve().parent.parent
CACHE_ROOT = ROOT / "data" / "cache"
DEFAULT_DIR = CACHE_ROOT / "pixel" / "raw"
DEFAULT_PROC_DIR = CACHE_ROOT / "proc"
DEFAULT_CATALOG_DIR = ROOT / "data" / "catalogs"
DEFAULT_GAIA_NEIGHBORS_DIR = CACHE_ROOT / "gaia_neighbors"
DEFAULT_GAIA_VARIABILITY_DIR = CACHE_ROOT / "gaia_variability"
DEFAULT_EXT_DIR = CACHE_ROOT / "ext"
DEFAULT_EXT_SECTORS_DIR = DEFAULT_EXT_DIR / "sectors"
DEFAULT_SURVEY_DIR = CACHE_ROOT / "survey"
DEFAULT_VET_DIR = CACHE_ROOT / "vet"

TPF_PATTERN = "*-s_tp.fits"
PROC_PATTERN = "tic_*_s*.npz"
CATALOG_PATTERN = "*"
GAIA_NEIGHBORS_PATTERN = "ra*_dec*_r*.json"
GAIA_VARIABILITY_PATTERN = "ra*_dec*.json"
EXT_PATTERN = "tic_*.json"
SURVEY_PATTERN = "**/tic_*.json"

CACHE_KIND_ORDER = (
    "tpf",
    "proc",
    "catalog",
    "gaia_neighbors",
    "gaia_variability",
    "ext",
    "ext_sectors",
    "survey",
    "vet",
)

CACHE_KINDS: dict[str, dict[str, Any]] = {
    "tpf": {
        "pattern": TPF_PATTERN, "recursive": False, "exclude_aux": False,
        "title": "TPF", "label": "cached TPF",
    },
    "proc": {
        "pattern": PROC_PATTERN, "recursive": False, "exclude_aux": False,
        "title": "Light-curve", "label": "cached light curve",
    },
    "catalog": {
        "pattern": CATALOG_PATTERN, "recursive": False, "exclude_aux": True,
        "title": "Catalog", "label": "cached catalog file",
    },
    "gaia_neighbors": {
        "pattern": GAIA_NEIGHBORS_PATTERN, "recursive": False, "exclude_aux": False,
        "title": "Gaia-neighbor", "label": "cached Gaia neighbor lookup",
    },
    "gaia_variability": {
        "pattern": GAIA_VARIABILITY_PATTERN, "recursive": False, "exclude_aux": False,
        "title": "Gaia-variability", "label": "cached Gaia variability lookup",
    },
    "ext": {
        "pattern": EXT_PATTERN, "recursive": False, "exclude_aux": False,
        "title": "Extension", "label": "cached extension file",
    },
    "ext_sectors": {
        "pattern": EXT_PATTERN, "recursive": False, "exclude_aux": False,
        "title": "Extension-sector", "label": "cached sector-list file",
    },
    "survey": {
        "pattern": SURVEY_PATTERN, "recursive": True, "exclude_aux": False,
        "title": "Survey", "label": "cached survey file",
    },
    "vet": {
        "pattern": EXT_PATTERN, "recursive": False, "exclude_aux": False,
        "title": "Vet", "label": "cached vet file",
    },
}

CACHE_LOCK_NAME = ".oso-cache.lock"
LOCK_CONTENTION_ERRNOS = {errno.EACCES, errno.EAGAIN, errno.EDEADLK, 13, 36}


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


def is_cache_temp_name(name: str) -> bool:
    """Return True only for a temp name written by this cache writer."""
    return bool(CACHE_TEMP_RE.fullmatch(name))


def _fcntl_module():
    try:
        import fcntl
    except ImportError:
        return None
    return fcntl


def _msvcrt_module():
    try:
        import msvcrt
    except ImportError:
        return None
    return msvcrt


def cache_lock_backend() -> str:
    """Return the active inter-process lock backend for a cache folder."""
    if _fcntl_module() is not None:
        return "fcntl"
    if _msvcrt_module() is not None:
        return "msvcrt"
    return "exclusive"


@contextmanager
def _msvcrt_dir_lock(directory: Path, *, shared: bool, msvcrt: Any) -> Iterator[None]:
    """Lock one byte of a hidden lock file with msvcrt (released on process death)."""
    lock_path = directory / CACHE_LOCK_NAME
    fd = os.open(lock_path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        if os.fstat(fd).st_size == 0:
            os.write(fd, b"\0")
        while True:
            os.lseek(fd, 0, os.SEEK_SET)
            try:
                msvcrt.locking(fd, msvcrt.LK_NBRLCK if shared else msvcrt.LK_NBLCK, 1)
                break
            except OSError as exc:
                if getattr(exc, "errno", None) not in LOCK_CONTENTION_ERRNOS:
                    raise
                time.sleep(0.01)
        try:
            yield
        finally:
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
    finally:
        # The lock file stays in place: removing it while another process has
        # it open would break the next msvcrt lock. It is not a cache entry.
        os.close(fd)


@contextmanager
def _exclusive_creation_lock(directory: Path) -> Iterator[None]:
    """Fallback lock using exclusive creation of a hidden lock file."""
    lock_path = directory / CACHE_LOCK_NAME
    fd = None
    while fd is None:
        try:
            fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600)
        except FileExistsError:
            time.sleep(0.01)
    try:
        os.write(fd, f"{os.getpid()}\n".encode("ascii"))
        try:
            yield
        finally:
            os.close(fd)
            fd = None
    finally:
        if fd is not None:
            os.close(fd)
        try:
            lock_path.unlink(missing_ok=True)
        except OSError:
            pass


@contextmanager
def cache_dir_lock(directory: Path, *, shared: bool = False) -> Iterator[None]:
    """Lock cache file plus sidecar access across threads and processes.

    Writers take an exclusive lock; readers take a shared lock so a rewrite
    cannot swap the file and sidecar between verification and reading. On POSIX
    the lock is on the directory itself (``fcntl.flock``) so no lock file is
    left behind. Without ``fcntl``, Windows uses ``msvcrt`` byte-range locks on
    a hidden ``.oso-cache.lock`` file, which the OS releases if a process dies.
    If neither module exists, exclusive creation of that hidden file serializes
    both readers and writers; a hard kill can leave that last-resort lock file
    for manual removal (it is never treated as a cache file or temp file).
    """
    directory = Path(directory)
    if not directory.exists():
        yield
        return
    fcntl = _fcntl_module()
    if fcntl is not None:
        fd = os.open(directory, os.O_RDONLY)
        try:
            fcntl.flock(fd, fcntl.LOCK_SH if shared else fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)
        return
    msvcrt = _msvcrt_module()
    if msvcrt is not None:
        with _msvcrt_dir_lock(directory, shared=shared, msvcrt=msvcrt):
            yield
        return
    with _exclusive_creation_lock(directory):
        yield


def stale_temp_files(directory: Path | str, *, recursive: bool = False) -> list[Path]:
    """List only temp files written by this cache writer, never real cache files."""
    directory = Path(directory)
    if not directory.is_dir():
        return []
    found: list[Path] = []
    if recursive:
        for root, dirs, files in os.walk(directory, followlinks=False):
            dirs[:] = sorted(d for d in dirs if not (Path(root) / d).is_symlink())
            for name in sorted(files):
                path = Path(root) / name
                if path.is_symlink() or not is_cache_temp_name(name):
                    continue
                try:
                    if path.is_file():
                        found.append(path)
                except OSError:
                    continue
    else:
        try:
            entries = list(os.scandir(directory))
        except OSError:
            return []
        for entry in entries:
            if not is_cache_temp_name(entry.name):
                continue
            try:
                if entry.is_file(follow_symlinks=False):
                    found.append(Path(entry.path))
            except OSError:
                continue
    found.sort()
    return found


def sweep_stale_temp_files(
    directory: Path | str,
    *,
    recursive: bool = False,
    errors: list[dict[str, str]] | None = None,
) -> list[Path]:
    """Remove our own leftover temp files in one directory; never touch real files."""
    removed: list[Path] = []
    for path in stale_temp_files(directory, recursive=recursive):
        try:
            path.unlink()
            removed.append(path)
        except FileNotFoundError:
            continue
        except OSError as exc:
            if errors is not None:
                errors.append({"file": str(path), "error": str(exc)})
    return removed


def write_cache_entry(
    target: Path,
    write_func: Callable[[Any], None],
    *,
    sidecar_writer: Callable[[Path, str], Path] | None = None,
    digest: str | None = None,
) -> Path:
    """Atomically write one cache file and its sidecar under a directory lock.

    At the start of the write, our own stale temp files in this directory are
    removed. The new temp file is written exclusively with a unique name. The
    old sidecar is removed before the cache file rename, so a crash after the
    rename leaves a cache file with no sidecar that the next read re-hashes and
    backfills instead of a stale sidecar mismatch.
    """
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    writer = write_sidecar_digest if sidecar_writer is None else sidecar_writer
    with cache_dir_lock(target.parent):
        sweep_stale_temp_files(target.parent)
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


def verify_cache_checksum(
    path: Path,
    *,
    kind: str,
    backfill: bool = True,
    sha256_func: Callable[[Path], str] | None = None,
    writer: Callable[[Path, str], Path] | None = None,
) -> str:
    """Verify any known cache kind on read and optionally backfill its sidecar."""
    spec = CACHE_KINDS[kind]
    return verify_file_checksum(
        path, label=spec["label"], backfill=backfill,
        sha256_func=sha256_func, writer=writer,
    )


def read_cached_bytes(
    path: Path | str,
    *,
    kind: str,
    backfill: bool = True,
    sha256_func: Callable[[Path], str] | None = None,
    writer: Callable[[Path, str], Path] | None = None,
) -> bytes:
    """Verify a cache file under a shared lock, then return its bytes."""
    path = Path(path)
    spec = CACHE_KINDS[kind]
    with cache_dir_lock(path.parent, shared=True):
        verify_cache_checksum(
            path, kind=kind, backfill=backfill,
            sha256_func=sha256_func, writer=writer,
        )
        try:
            return path.read_bytes()
        except OSError as exc:
            raise ValueError(f"{spec['label']} {path.name} is unreadable: {exc}") from exc


def read_existing_cache_bytes(
    paths: Iterable[Path | str],
    *,
    kind: str,
    backfill: bool = True,
    sha256_func: Callable[[Path], str] | None = None,
    writer: Callable[[Path, str], Path] | None = None,
) -> dict[Path, bytes | None]:
    """Verify and read existing cache files once under a shared lock per folder."""
    spec = CACHE_KINDS[kind]
    wanted = [Path(path) for path in paths]
    by_dir: dict[Path, list[Path]] = {}
    for path in wanted:
        by_dir.setdefault(path.parent, []).append(path)
    out: dict[Path, bytes | None] = {}
    for directory, entries in by_dir.items():
        with cache_dir_lock(directory, shared=True):
            for path in entries:
                if not path.exists():
                    out[path] = None
                    continue
                verify_cache_checksum(
                    path, kind=kind, backfill=backfill,
                    sha256_func=sha256_func, writer=writer,
                )
                try:
                    out[path] = path.read_bytes()
                except OSError as exc:
                    raise ValueError(f"{spec['label']} {path.name} is unreadable: {exc}") from exc
    return out


def read_cache_json(
    path: Path | str,
    kind: str,
    *,
    backfill: bool = True,
) -> Any:
    """Verify a JSON cache file under a shared lock, then decode it once."""
    path = Path(path)
    raw = read_cached_bytes(path, kind=kind, backfill=backfill)
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"{CACHE_KINDS[kind]['label']} {path.name} is unreadable: {exc}") from exc


def write_cache_bytes(target: Path | str, data: bytes, *, digest: str | None = None) -> Path:
    """Atomically write bytes and their sidecar under the shared cache writer."""
    return write_cache_entry(
        Path(target), lambda handle: handle.write(data), digest=digest,
    )


def write_cache_text(
    target: Path | str,
    text: str,
    *,
    encoding: str = "utf-8",
    digest: str | None = None,
) -> Path:
    """Atomically write text and its sidecar under the shared cache writer."""
    return write_cache_bytes(Path(target), text.encode(encoding), digest=digest)


def write_cache_json(
    target: Path | str,
    obj: Any,
    *,
    indent: int | None = None,
    separators: tuple[str, str] | None = None,
    default: Callable[[Any], Any] | None = None,
) -> Path:
    """Atomically write JSON and its sidecar under the shared cache writer."""
    text = json.dumps(obj, indent=indent, separators=separators, default=default)
    return write_cache_text(target, text)


def _iter_cache_files(
    target: Path,
    *,
    pattern: str,
    recursive: bool,
    exclude_aux: bool,
) -> Iterable[Path]:
    candidates = target.rglob(pattern) if recursive else target.glob(pattern)
    for path in sorted(candidates):
        if path.is_symlink():
            continue
        try:
            if not path.is_file():
                continue
        except OSError:
            continue
        name = path.name
        if name.endswith(TPF_CHECKSUM_SUFFIX) or name.endswith(".tmp"):
            continue
        if exclude_aux and name.startswith("."):
            continue
        yield path


def default_cache_dir(kind: str) -> Path:
    """Return the current default directory for one cache kind."""
    return {
        "tpf": DEFAULT_DIR,
        "proc": DEFAULT_PROC_DIR,
        "catalog": DEFAULT_CATALOG_DIR,
        "gaia_neighbors": DEFAULT_GAIA_NEIGHBORS_DIR,
        "gaia_variability": DEFAULT_GAIA_VARIABILITY_DIR,
        "ext": DEFAULT_EXT_DIR,
        "ext_sectors": DEFAULT_EXT_SECTORS_DIR,
        "survey": DEFAULT_SURVEY_DIR,
        "vet": DEFAULT_VET_DIR,
    }[kind]


def _scan_cache_checksums(
    directory: Path | str | None,
    *,
    default_dir: Path | None = None,
    pattern: str | None = None,
    kind: str,
    verify_only: bool,
    recursive: bool | None = None,
    exclude_aux: bool | None = None,
    sha256_func: Callable[[Path], str] | None = None,
    writer: Callable[[Path, str], Path] | None = None,
) -> dict[str, Any]:
    hash_file, write_sidecar = _resolve_io(sha256_func, writer)
    spec = CACHE_KINDS[kind]
    target = Path(directory) if directory is not None else (default_dir or default_cache_dir(kind))
    use_pattern = spec["pattern"] if pattern is None else pattern
    use_recursive = spec["recursive"] if recursive is None else recursive
    use_exclude_aux = spec["exclude_aux"] if exclude_aux is None else exclude_aux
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
            "error": f"{spec['title']} cache directory does not exist",
        })
        result["ok"] = False
        return result
    if not target.is_dir():
        result["failed"] = 1
        result["errors"].append({
            "file": str(target),
            "error": f"{spec['title']} cache path is not a directory",
        })
        result["ok"] = False
        return result
    for path in _iter_cache_files(
        target, pattern=use_pattern, recursive=use_recursive, exclude_aux=use_exclude_aux,
    ):
        result["checked"] += 1
        had_sidecar = tpf_checksum_path(path).exists()
        try:
            with cache_dir_lock(path.parent, shared=True):
                verify_file_checksum(
                    path,
                    label=spec["label"],
                    backfill=not verify_only,
                    sha256_func=hash_file,
                    writer=write_sidecar,
                )
        except (OSError, ValueError) as exc:
            result["failed"] += 1
            if verify_only and not had_sidecar:
                result["missing"] += 1
            result["errors"].append({
                "file": str(path.relative_to(target)),
                "error": str(exc),
            })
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
    kind: str = "tpf",
) -> dict[str, Any]:
    """Verify or backfill one cache kind's sidecars in one directory."""
    return _scan_cache_checksums(
        directory, kind=kind, verify_only=verify_only,
        sha256_func=sha256_func, writer=writer,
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


def scan_cache_checksums(
    kind: str,
    directory: Path | str | None = None,
    *,
    verify_only: bool = False,
    sha256_func: Callable[[Path], str] | None = None,
    writer: Callable[[Path, str], Path] | None = None,
) -> dict[str, Any]:
    """Verify or backfill one named cache kind (tpf, proc, catalog, Gaia, ...)."""
    return _scan_cache_checksums(
        directory, kind=kind, verify_only=verify_only,
        sha256_func=sha256_func, writer=writer,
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


def _detect_directory_kinds(target: Path) -> tuple[str, ...]:
    if not target.is_dir():
        return ("tpf",)
    found: list[str] = []
    parts = set(target.parts)
    names = {p.name for p in target.iterdir() if p.is_file()}
    if any(GAIA_NEIGHBOR_RE.match(name) for name in names) or "gaia_neighbors" in parts:
        found.append("gaia_neighbors")
    if any(GAIA_VARIABILITY_RE.match(name) for name in names) or "gaia_variability" in parts:
        found.append("gaia_variability")
    if any(name.endswith(".csv") or name.endswith(".json.gz") or
           name == "catalog_meta.json" or name.startswith("headers_S") for name in names) or \
            target.name in ("catalog", "catalogue", "catalogs"):
        found.append("catalog")
    if any(target.glob(TPF_PATTERN)):
        found.append("tpf")
    if any(target.glob(PROC_PATTERN)):
        found.append("proc")
    if "ext" in parts and "sectors" in parts:
        found.append("ext_sectors")
    elif target.name == "ext" or ("ext" in parts and any(n.startswith("tic_") and n.endswith(".json") for n in names)):
        found.append("ext")
    if "survey" in parts or any(target.glob("*/tic_*.json")):
        if any(target.rglob("tic_*.json")):
            found.append("survey")
    if "vet" in parts or target.name == "vet":
        if any(n.startswith("tic_") and n.endswith(".json") for n in names):
            found.append("vet")
    if not found and any(n.startswith("tic_") and n.endswith(".json") for n in names):
        # Unknown path with TIC JSON entries: treat as extension-style cache.
        found.append("ext")
    if not found:
        return ("tpf",)
    return tuple(k for k in CACHE_KIND_ORDER if k in found)


def _detect_kinds(directory: Path | str | None, kind: str | None) -> tuple[str, ...]:
    if kind is None:
        if directory is None:
            return CACHE_KIND_ORDER
        return _detect_directory_kinds(Path(directory))
    if kind == "all":
        if directory is None:
            return CACHE_KIND_ORDER
        return _detect_directory_kinds(Path(directory))
    if kind in ("catalog", "catalogue"):
        return ("catalog",)
    if kind == "gaia":
        return ("gaia_neighbors", "gaia_variability")
    if kind in CACHE_KINDS:
        return (kind,)
    raise ValueError(f"unknown cache kind: {kind}")


def _combine_results(
    results: dict[str, dict[str, Any]],
    verify_only: bool,
    *,
    kind_label: str = "all",
) -> dict[str, Any]:
    ordered = {kind: results[kind] for kind in CACHE_KIND_ORDER if kind in results}
    return {
        "directory": "; ".join(f"{kind}={r['directory']}" for kind, r in ordered.items()),
        "directories": {kind: r["directory"] for kind, r in ordered.items()},
        "kind": kind_label,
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
    """Verify or backfill one cache, or every cache by default."""
    kinds = _detect_kinds(directory, kind)
    results: dict[str, dict[str, Any]] = {}
    for one_kind in kinds:
        results[one_kind] = _scan_cache_checksums(
            directory, kind=one_kind, verify_only=verify_only,
        )
    if len(kinds) == 1 and kind not in ("all", "gaia"):
        return results[kinds[0]]
    label = "all" if kind in (None, "all") else str(kind)
    return _combine_results(results, verify_only, kind_label=label)


def format_result(result: dict[str, Any]) -> str:
    if "caches" in result:
        return "\n".join(format_result(one) for one in result["caches"].values())
    directory = result.get("directory", "")
    prefix = CACHE_KINDS.get(result.get("kind"), {}).get("title", "Cache")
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
        help="cache directory (default: all repository caches; detected from files when given)",
    )
    parser.add_argument(
        "--kind",
        choices=("all", "gaia", "catalogue", *CACHE_KIND_ORDER),
        default=None,
        help=(
            "cache kind: all (every cache), tpf, proc, catalog, gaia_neighbors, "
            "gaia_variability, ext, ext_sectors, survey, or vet"
        ),
    )
    parser.add_argument(
        "--verify", action="store_true",
        help="verify existing sidecars only; never create one; skip when a cache directory is absent",
    )
    parser.add_argument("--json", action="store_true", help="print JSON instead of text")
    return parser


def _clean_targets(
    directory: Path | str | None, kind: str | None,
) -> list[tuple[str | None, Path, bool]]:
    if directory is not None:
        return [(kind if kind in CACHE_KINDS else None, Path(directory), True)]
    kinds = _detect_kinds(None, kind)
    return [
        (one, Path(default_cache_dir(one)), bool(CACHE_KINDS[one]["recursive"]))
        for one in kinds
    ]


def cache_clean(
    directory: Path | str | None = None,
    *,
    kind: str | None = None,
) -> dict[str, Any]:
    """Remove only our own leftover temp files from cache folders or one directory."""
    targets = _clean_targets(directory, kind)
    directories: list[str] = []
    skipped: list[str] = []
    removed: list[str] = []
    errors: list[dict[str, str]] = []
    seen_targets: set[Path] = set()
    for _label, target, recursive in targets:
        if target in seen_targets:
            continue
        seen_targets.add(target)
        directories.append(str(target))
        if not target.exists():
            skipped.append(str(target))
            continue
        if not target.is_dir():
            errors.append({"file": str(target), "error": "cache path is not a directory"})
            continue
        for path in sweep_stale_temp_files(target, recursive=recursive, errors=errors):
            removed.append(str(path))
    removed = sorted(set(removed))
    result = {
        "ok": not errors,
        "mode": "clean",
        "directories": directories,
        "removed": removed,
        "count": len(removed),
        "removed_count": len(removed),
        "skipped": skipped,
        "errors": errors,
    }
    return result


def format_clean_result(result: dict[str, Any]) -> str:
    if result["skipped"] and len(result["skipped"]) == len(result["directories"]) and not result["removed"]:
        return "Cache temp cleanup: 0 removed (no cache directories present)"
    lines = [f"Cache temp cleanup: {result['count']} removed"]
    lines.extend(f"  - removed {path}" for path in result["removed"])
    return "\n".join(lines)


def print_clean_result(result: dict[str, Any], *, json_mode: bool = False) -> None:
    if json_mode:
        print(json.dumps(result, indent=2, sort_keys=True))
        return
    print(format_clean_result(result))
    for failure in result["errors"]:
        print(f"  - {failure['file']}: {failure['error']}", file=sys.stderr)


def run_clean_command(args: argparse.Namespace) -> int:
    result = cache_clean(
        getattr(args, "dir", None),
        kind=getattr(args, "kind", None),
    )
    print_clean_result(result, json_mode=bool(getattr(args, "json", False)))
    return 0 if result["ok"] else 1


def add_cache_clean_arguments(parser: argparse.ArgumentParser) -> argparse.ArgumentParser:
    """Add the shared cache-clean options to a CLI parser."""
    parser.add_argument(
        "--dir", default=None,
        help="scan only this directory and its subdirectories (default: every repository cache)",
    )
    parser.add_argument(
        "--kind",
        choices=("all", "gaia", "catalogue", *CACHE_KIND_ORDER),
        default=None,
        help="limit cleanup to one cache kind (default: all cache folders)",
    )
    parser.add_argument("--json", action="store_true", help="print JSON instead of text")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m oso tpf-checksums",
        description=(
            "Backfill or verify SHA-256 sidecars for every cache (TPF, processed "
            "light curves, catalogue, Gaia lookups, extension, survey and vet)"
        ),
    )
    add_tpf_checksums_arguments(parser)
    args = parser.parse_args(argv)
    return run_command(args)


def clean_main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m oso cache-clean",
        description="Remove only leftover temp files written by the cache writer",
    )
    add_cache_clean_arguments(parser)
    args = parser.parse_args(argv)
    return run_clean_command(args)


if __name__ == "__main__":
    raise SystemExit(main())
