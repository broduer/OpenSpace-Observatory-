"""Provenance manifest for the canonical results bundle.

The manifest lists every shared dashboard payload with its SHA-256 hash and
byte size, and combines them into one bundle hash. It is a sidecar file copied
to both ``results/manifest.json`` and ``web/public/data/manifest.json``. It is
not part of the versioned pair layout and does not hash itself.

The bundle hash changes when any shared payload byte changes. A missing
payload makes manifest creation and verification fail with the missing file
name instead of silently producing a shorter hash.
"""

from __future__ import annotations

import hashlib
import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from . import config, payloads

log = logging.getLogger("oso")


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

SCHEMA_VERSION = 1
PAYLOAD_NAME = "manifest.json"


def manifest_paths(
    results_dir: Path | None = None,
    web_data_dir: Path | None = None,
) -> tuple[Path, Path]:
    results_dir = Path(results_dir or config.RESULTS_DIR)
    web_data_dir = Path(web_data_dir or config.WEB_DATA_DIR)
    return results_dir / PAYLOAD_NAME, web_data_dir / PAYLOAD_NAME


def bundle_sha256(entries: Iterable[dict[str, Any]]) -> str:
    """SHA-256 over sorted (name, sha256, bytes) rows, independent of JSON layout."""
    rows = sorted(entries, key=lambda row: str(row.get("name")))
    text = "".join(
        f"{row['name']}\0{row['sha256']}\0{int(row['bytes'])}\n"
        for row in rows
    )
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def build_manifest(
    results_dir: Path | None = None,
    generated_at: str | None = None,
    names: Iterable[str] | None = None,
) -> dict[str, Any]:
    """Build the manifest from canonical results payloads.

    Raises ValueError naming every missing payload file before hashing.
    """
    results_dir = Path(results_dir or config.RESULTS_DIR)
    wanted = list(names) if names is not None else list(payloads.SHARED_PAYLOAD_NAMES)
    missing = [name for name in wanted if not (results_dir / name).is_file()]
    if missing:
        raise ValueError(
            "Cannot build provenance manifest; missing shared payload file(s) in "
            f"{results_dir}: {', '.join(sorted(missing))}"
        )
    entries: list[dict[str, Any]] = []
    for name in sorted(wanted):
        raw = (results_dir / name).read_bytes()
        entries.append({
            "name": name,
            "sha256": hashlib.sha256(raw).hexdigest(),
            "bytes": len(raw),
        })
    total_bytes = sum(int(row["bytes"]) for row in entries)
    return {
        "schema_version": SCHEMA_VERSION,
        "generated_at": generated_at or utc_now_iso(),
        "payload": "canonical results bundle (shared dashboard payloads including run history)",
        "scope": (
            "All shared dashboard payloads in results/, including run_history.json. "
            "Excludes manifest.json itself, payload pair metadata and non-shared files."
        ),
        "hash_algorithm": "sha256",
        "bundle_sha256": bundle_sha256(entries),
        "bundle_bytes": total_bytes,
        "n_files": len(entries),
        "files": entries,
    }


def manifest_text(manifest: dict[str, Any]) -> str:
    return json.dumps(manifest, indent=1) + "\n"


def verify_manifest(
    results_dir: Path | None = None,
    web_data_dir: Path | None = None,
    names: Iterable[str] | None = None,
) -> tuple[bool, list[str], dict[str, Any] | None]:
    """Verify both manifest copies, the full shared payload set and the bundle hash."""
    results_dir = Path(results_dir or config.RESULTS_DIR)
    web_data_dir = Path(web_data_dir or config.WEB_DATA_DIR)
    rp, wp = manifest_paths(results_dir, web_data_dir)
    issues: list[str] = []
    if not rp.is_file():
        issues.append(f"{PAYLOAD_NAME} is missing from {results_dir}")
    if not wp.is_file():
        issues.append(f"{PAYLOAD_NAME} is missing from {web_data_dir}")
    if issues:
        return False, issues, None
    rraw, wraw = rp.read_bytes(), wp.read_bytes()
    if rraw != wraw:
        issues.append(f"{PAYLOAD_NAME}: dashboard copy differs from canonical results copy")
    try:
        manifest = json.loads(rraw.decode("utf-8"))
    except Exception as exc:
        return False, issues + [f"{PAYLOAD_NAME} is not valid JSON: {exc}"], None
    if not isinstance(manifest, dict):
        return False, issues + [f"{PAYLOAD_NAME} is not a JSON object"], None
    if manifest.get("schema_version") != SCHEMA_VERSION:
        issues.append(f"{PAYLOAD_NAME}: unexpected schema_version {manifest.get('schema_version')!r}")
    listed = manifest.get("files")
    if not isinstance(listed, list) or not listed:
        return False, issues + [f"{PAYLOAD_NAME}: files list is missing or empty"], manifest
    expected = sorted(set(names) if names is not None else set(payloads.SHARED_PAYLOAD_NAMES))
    listed_names: list[str] = []
    listed_by_name: dict[str, dict[str, Any]] = {}
    malformed = False
    for row in listed:
        if not isinstance(row, dict) or not isinstance(row.get("name"), str):
            issues.append(f"{PAYLOAD_NAME}: malformed files entry (missing string name)")
            malformed = True
            continue
        name = row["name"]
        if (
            not isinstance(row.get("sha256"), str)
            or not isinstance(row.get("bytes"), int)
            or isinstance(row.get("bytes"), bool)
        ):
            issues.append(f"{PAYLOAD_NAME}: malformed files entry for {name} (sha256/bytes)")
            malformed = True
            continue
        listed_names.append(name)
        listed_by_name[name] = row
    duplicates = sorted({name for name in listed_names if listed_names.count(name) > 1})
    if duplicates:
        issues.append(
            f"{PAYLOAD_NAME}: duplicate files entries: " + ", ".join(duplicates)
        )
        malformed = True
    absent_from_manifest = sorted(set(expected) - set(listed_names))
    if absent_from_manifest:
        issues.append(
            f"{PAYLOAD_NAME}: missing shared payload file(s) from manifest: "
            + ", ".join(absent_from_manifest)
        )
        malformed = True
    extra_in_manifest = sorted(set(listed_names) - set(expected))
    if extra_in_manifest:
        issues.append(
            f"{PAYLOAD_NAME}: unexpected extra files in manifest: " + ", ".join(extra_in_manifest)
        )
        malformed = True
    if malformed:
        return False, issues, manifest
    missing = [name for name in listed_names if not (results_dir / name).is_file()]
    if missing:
        issues.append(
            "provenance manifest references missing payload file(s): " + ", ".join(sorted(missing))
        )
        return False, issues, manifest
    missing_expected = [name for name in expected if not (results_dir / name).is_file()]
    if missing_expected:
        issues.append(
            "provenance manifest requires missing shared payload file(s): "
            + ", ".join(sorted(missing_expected))
        )
        return False, issues, manifest
    try:
        actual = build_manifest(
            results_dir, generated_at=str(manifest.get("generated_at") or ""), names=expected,
        )
    except ValueError as exc:
        return False, issues + [str(exc)], manifest
    for row in actual["files"]:
        old = listed_by_name.get(row["name"], {})
        if old.get("sha256") != row["sha256"] or old.get("bytes") != row["bytes"]:
            issues.append(
                f"{PAYLOAD_NAME}: {row['name']} on disk (sha256={row['sha256']}, "
                f"bytes={row['bytes']}) differs from manifest "
                f"(sha256={old.get('sha256')}, bytes={old.get('bytes')})"
            )
    if manifest.get("bundle_sha256") != actual["bundle_sha256"]:
        issues.append(
            f"{PAYLOAD_NAME}: recorded bundle sha256 {manifest.get('bundle_sha256')} "
            f"differs from actual {actual['bundle_sha256']}"
        )
    if manifest.get("bundle_bytes") != actual["bundle_bytes"]:
        issues.append(
            f"{PAYLOAD_NAME}: recorded bundle bytes {manifest.get('bundle_bytes')} "
            f"differ from actual {actual['bundle_bytes']}"
        )
    if manifest.get("n_files") != actual["n_files"]:
        issues.append(
            f"{PAYLOAD_NAME}: recorded file count {manifest.get('n_files')} "
            f"differs from actual {actual['n_files']}"
        )
    return (len(issues) == 0, issues, manifest)


def write_manifest(
    results_dir: Path | None = None,
    web_data_dir: Path | None = None,
    generated_at: str | None = None,
    names: Iterable[str] | None = None,
) -> dict[str, Any]:
    """Build the manifest and write identical copies to results/ and web/data/."""
    results_dir = Path(results_dir or config.RESULTS_DIR)
    web_data_dir = Path(web_data_dir or config.WEB_DATA_DIR)
    manifest = build_manifest(results_dir, generated_at=generated_at, names=names)
    text = manifest_text(manifest)
    rp, wp = manifest_paths(results_dir, web_data_dir)
    payloads.write_text_atomic(rp, text)
    payloads.write_text_atomic(wp, text)
    return manifest


def refresh_if_present(
    results_dir: Path | None = None,
    web_data_dir: Path | None = None,
) -> dict[str, Any] | None:
    """Refresh the manifest after a payload write when the sidecar already exists."""
    results_dir = Path(results_dir or config.RESULTS_DIR)
    web_data_dir = Path(web_data_dir or config.WEB_DATA_DIR)
    rp, wp = manifest_paths(results_dir, web_data_dir)
    if not rp.exists() and not wp.exists():
        return None
    try:
        return write_manifest(results_dir, web_data_dir)
    except Exception as exc:
        log.warning("Provenance manifest not refreshed after payload write: %s", exc)
        return None
