"""SHA-256 integrity checks for cached TESS target pixel files (TPFs).

This module uses only the Python standard library so the same cache check runs
from the scientific pipeline, from Node's prebuild guard, and from CI without
installing scientific dependencies:

    python -m oso tpf-checksums --verify
    python -m oso tpf-checksums

Normal reads require a ``.fits.sha256`` sidecar beside every cached TPF. A
missing sidecar is hashed once, written atomically with a unique temporary
file, and accepted as verified (backfill on read). A mismatch fails without a
network fallback. ``--verify`` never creates or changes a sidecar; it skips
cleanly when the cache directory is absent so a fresh checkout can build.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import secrets
import sys
from pathlib import Path
from typing import Any, Callable

TPF_CHECKSUM_SUFFIX = ".sha256"
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
DEFAULT_DIR = Path(__file__).resolve().parent.parent / "data" / "cache" / "pixel" / "raw"


def tpf_checksum_path(path: Path) -> Path:
    """Return the required SHA-256 sidecar path for a cached TPF."""
    path = Path(path)
    return path.with_name(path.name + TPF_CHECKSUM_SUFFIX)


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


def write_sidecar_digest(path: Path, digest: str) -> Path:
    """Write one sidecar through a unique temp file, then atomically rename it."""
    path = Path(path)
    sidecar = tpf_checksum_path(path)
    text = f"{digest}  {path.name}\n"
    while True:
        tmp = unique_temp_path(sidecar)
        try:
            with open(tmp, "x", encoding="utf-8") as handle:
                handle.write(text)
            break
        except FileExistsError:
            continue
    try:
        tmp.replace(sidecar)
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
    return sidecar


def write_checksum(
    path: Path,
    digest: str | None = None,
    *,
    sha256_func: Callable[[Path], str] = sha256_file,
    writer: Callable[[Path, str], Path] = write_sidecar_digest,
) -> Path:
    """Hash a cached TPF once if needed and write its SHA-256 sidecar."""
    path = Path(path)
    if digest is None:
        digest = sha256_func(path)
    return writer(path, digest)


def verify_checksum(
    path: Path,
    *,
    backfill: bool = True,
    sha256_func: Callable[[Path], str] = sha256_file,
    writer: Callable[[Path, str], Path] = write_sidecar_digest,
) -> str:
    """Verify a cached TPF on read and optionally backfill a missing sidecar."""
    path = Path(path)
    sidecar = tpf_checksum_path(path)
    if sidecar.exists():
        try:
            parts = sidecar.read_text(encoding="utf-8").split()
        except OSError as exc:
            raise ValueError(f"cached TPF checksum file unreadable for {path.name}: {exc}") from exc
        expected = parts[0].lower() if parts else ""
        if not SHA256_RE.fullmatch(expected):
            raise ValueError(f"cached TPF checksum file is invalid for {path.name}")
        actual = sha256_func(path)
        if actual != expected:
            raise ValueError(
                f"cached TPF checksum mismatch for {path.name}: expected {expected}, got {actual}"
            )
        return actual
    if not backfill:
        raise ValueError(f"cached TPF {path.name} has no checksum sidecar")
    actual = sha256_func(path)
    try:
        writer(path, actual)
    except OSError as exc:
        raise ValueError(
            f"cached TPF {path.name} has no checksum sidecar and the cache is read-only or not writable: {exc}"
        ) from exc
    return actual


def scan_checksums(
    directory: Path | str | None = None,
    *,
    verify_only: bool = False,
    sha256_func: Callable[[Path], str] = sha256_file,
    writer: Callable[[Path, str], Path] = write_sidecar_digest,
) -> dict[str, Any]:
    """Verify or backfill every cached TPF sidecar in one directory."""
    target = Path(directory) if directory is not None else DEFAULT_DIR
    result: dict[str, Any] = {
        "directory": str(target),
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
        result["errors"].append({"file": str(target), "error": "TPF cache directory does not exist"})
        result["ok"] = False
        return result
    if not target.is_dir():
        result["failed"] = 1
        result["errors"].append({"file": str(target), "error": "TPF cache path is not a directory"})
        result["ok"] = False
        return result
    for path in sorted(target.glob("*-s_tp.fits")):
        result["checked"] += 1
        had_sidecar = tpf_checksum_path(path).exists()
        try:
            verify_checksum(
                path,
                backfill=not verify_only,
                sha256_func=sha256_func,
                writer=writer,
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


def backfill_checksums(
    directory: Path | str | None = None,
    *,
    sha256_func: Callable[[Path], str] = sha256_file,
    writer: Callable[[Path, str], Path] = write_sidecar_digest,
) -> dict[str, Any]:
    return scan_checksums(
        directory, verify_only=False, sha256_func=sha256_func, writer=writer,
    )


def verify_checksums(
    directory: Path | str | None = None,
    *,
    sha256_func: Callable[[Path], str] = sha256_file,
    writer: Callable[[Path, str], Path] = write_sidecar_digest,
) -> dict[str, Any]:
    return scan_checksums(
        directory, verify_only=True, sha256_func=sha256_func, writer=writer,
    )


def format_result(result: dict[str, Any]) -> str:
    directory = result.get("directory", "")
    if result.get("skipped"):
        return f"TPF checksums in {directory}: skipped (cache directory absent)"
    if result.get("mode") == "verify":
        return (
            f"TPF checksum verification in {directory}: {result.get('checked', 0)} checked, "
            f"{result.get('verified', 0)} verified, {result.get('missing', 0)} missing, "
            f"{result.get('failed', 0)} failed"
        )
    return (
        f"TPF checksums in {directory}: {result.get('checked', 0)} checked, "
        f"{result.get('created', 0)} created, {result.get('verified', 0)} verified, "
        f"{result.get('failed', 0)} failed"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m oso tpf-checksums",
        description="Backfill or verify SHA-256 sidecars for every cached TPF",
    )
    parser.add_argument("--dir", default=None, help="TPF cache directory (default: data/cache/pixel/raw)")
    parser.add_argument(
        "--verify", action="store_true",
        help="verify existing sidecars only; never create one; skip when the cache directory is absent",
    )
    parser.add_argument("--json", action="store_true", help="print JSON instead of text")
    args = parser.parse_args(argv)
    result = verify_checksums(args.dir) if args.verify else backfill_checksums(args.dir)
    if args.json:
        print(json.dumps(result, indent=2, sort_keys=True))
    else:
        print(format_result(result))
        for failure in result["errors"]:
            print(f"  - {failure['file']}: {failure['error']}", file=sys.stderr)
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
