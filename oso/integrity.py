"""CI integrity checks for the canonical results bundle.

This module uses only the Python standard library plus ``oso.config`` and
``oso.payloads``, so CI can run it with the system Python before installing
scientific dependencies:

    python3 -m oso.integrity

Checks:
1. The random-sector draw reproduces from its recorded seed and population,
   and matches the draw block stored in the newest run-history snapshot.
2. Every shared payload has both visible copies, a complete pair pointer, and
   a newest history snapshot that matches the bytes in results/ and web/.
3. The provenance manifest exists in both copies and matches the current
   payload hashes (a missing payload is an error that names the file).
4. Review queue and triage exports carry no positive confirmation claim and
   no truthy confirmation/promoted flag.

Exit code is 1 when any check fails. Each check function returns a list of
problem strings; an empty list means the check passed.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import random
from pathlib import Path
from typing import Any, Iterable

from . import config, manifest, payloads
from .claims import ALLOWED_PIXEL_VERDICTS, find_confirmation_claims, text_has_confirmation_claim

EXPORT_JSON_PATTERNS = ("review_queue.json", "review_queue*.json", "review_triage*.json")
EXPORT_CSV_PATTERNS = ("review_queue*.csv", "review_triage*.csv")


def _load_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


# ---------------------------------------------------------------------------
# 1. Random-sector draw reproduction
# ---------------------------------------------------------------------------

def redraw_from_draw_block(draw: dict[str, Any]) -> list[str]:
    """Stdlib redraw that mirrors oso.extended.redraw_random_keys."""
    excluded = set(str(k) for k in (draw.get("exclude_keys") or []))
    population = draw.get("population") or []
    eligible = [str(row["key"]) for row in population if str(row["key"]) not in excluded]
    rng = random.Random(int(draw["seed"]))
    rng.shuffle(eligible)
    return eligible[: int(draw.get("requested_random_sectors") or 0)]


def check_sector_draw(
    results_dir: Path | None = None,
    shared_names: Iterable[str] | None = None,
) -> list[str]:
    """Check the recorded random draw reproduces, and matches run history."""
    results_dir = Path(results_dir or config.RESULTS_DIR)
    issues: list[str] = []
    second = _load_json(results_dir / "secondlook.json")
    if not isinstance(second, dict):
        return ["secondlook.json is missing or invalid; cannot verify the random-sector draw"]
    grid = ((second.get("extended_validation") or {}).get("grid") or {})
    draw = grid.get("sector_draw")
    if not isinstance(draw, dict):
        return ["secondlook.json has no extended_validation.grid.sector_draw record"]
    try:
        seed = int(draw["seed"])
        requested = int(draw["requested_random_sectors"])
    except Exception:
        return ["sector_draw is missing an integer seed or requested_random_sectors"]
    population = draw.get("population")
    if not isinstance(population, list) or not population:
        return ["sector_draw has no population list"]
    if draw.get("population_size") not in (None, len(population)):
        issues.append(
            f"sector_draw population_size {draw.get('population_size')} != actual {len(population)}"
        )
    digest = hashlib.sha256(
        json.dumps(
            [[row.get("key"), row.get("noise_ppm")] for row in population],
            sort_keys=True, separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()
    if draw.get("population_sha256") and draw.get("population_sha256") != digest:
        issues.append("sector_draw population_sha256 does not match the recorded population rows")
    drawn_keys = [str(k) for k in (draw.get("drawn_keys") or [])]
    try:
        redrawn = redraw_from_draw_block(draw)
    except Exception as exc:
        issues.append(f"random-sector draw redraw failed: {exc}")
        redrawn = []
    if redrawn != drawn_keys:
        issues.append(
            f"random-sector draw does not reproduce from seed {seed}: recorded {drawn_keys}, "
            f"redrawn {redrawn}"
        )
    if len(drawn_keys) != requested:
        issues.append(f"sector_draw requested {requested} random sectors but recorded {len(drawn_keys)}")
    drawn_rows = draw.get("drawn") or []
    if [str(row.get("key")) for row in drawn_rows] != drawn_keys:
        issues.append("sector_draw drawn rows do not match drawn_keys")
    excluded = set(str(k) for k in (draw.get("exclude_keys") or []))
    if any(key in excluded for key in drawn_keys):
        issues.append("sector_draw drew a pinned/excluded sector key")
    history = _load_json(results_dir / "run_history.json")
    runs = history.get("runs") if isinstance(history, dict) else None
    if isinstance(runs, list) and runs:
        recorded = (runs[-1] or {}).get("extended_sector_draw")
        if not isinstance(recorded, dict):
            issues.append("newest run-history snapshot has no extended_sector_draw block")
        else:
            for key in ("seed", "drawn_keys", "population_sha256", "requested_random_sectors"):
                if recorded.get(key) != draw.get(key):
                    issues.append(
                        f"newest run-history extended_sector_draw.{key} differs from secondlook.json"
                    )
    return issues


# ---------------------------------------------------------------------------
# 2. Pointer and history consistency on both copies
# ---------------------------------------------------------------------------

def _pair_issue(results_dir: Path, name: str) -> str | None:
    pair_root = results_dir / payloads.PAIR_ROOT_DIRNAME / name
    pointer = pair_root / payloads.CURRENT_POINTER
    if not pointer.is_symlink():
        return f"{name}: current pair pointer is missing or not a symlink"
    try:
        target = pointer.resolve(strict=True)
    except OSError:
        return f"{name}: current pair pointer is broken"
    if not target.is_dir() or target.parent != pair_root.resolve():
        return f"{name}: current pair pointer does not resolve to a version folder"
    rp = target / "results" / name
    wp = target / "web" / name
    if not rp.is_file() or not wp.is_file():
        return f"{name}: current pair version is incomplete"
    if rp.read_bytes() != wp.read_bytes():
        return f"{name}: pair version copies differ"
    for visible in (results_dir / name,):
        if not visible.exists():
            return f"{name}: visible results copy is missing"
    return None


def check_pointers_and_history(
    results_dir: Path | None = None,
    web_data_dir: Path | None = None,
    shared_names: Iterable[str] | None = None,
) -> list[str]:
    """Check both visible copies, pair pointers, and newest history snapshot."""
    results_dir = Path(results_dir or config.RESULTS_DIR)
    web_data_dir = Path(web_data_dir or config.WEB_DATA_DIR)
    names = list(shared_names) if shared_names is not None else list(payloads.SHARED_PAYLOAD_NAMES)
    issues: list[str] = []
    for name in names:
        rp, wp = results_dir / name, web_data_dir / name
        if not rp.exists():
            issues.append(f"{name}: missing canonical results copy")
            continue
        if not wp.exists():
            issues.append(f"{name}: missing dashboard web copy")
            continue
        if rp.read_bytes() != wp.read_bytes():
            issues.append(f"{name}: web copy differs from canonical results copy")
        pair_problem = _pair_issue(results_dir, name)
        if pair_problem:
            issues.append(pair_problem)
    # Existing shared-payload verifier catches dangling symlinks and extra pair details.
    try:
        mismatches = payloads.shared_payload_mismatches(results_dir, web_data_dir, names)
    except Exception as exc:
        mismatches = [f"pair verifier error: {exc}"]
    for problem in mismatches:
        if problem not in issues and not any(problem.split(":", 1)[0] in i for i in issues):
            issues.append(problem)
    rp_hist, wp_hist = results_dir / "run_history.json", web_data_dir / "run_history.json"
    if not rp_hist.exists() or not wp_hist.exists():
        issues.append("run_history.json: missing canonical results or web copy")
        return issues
    history = _load_json(rp_hist)
    runs = history.get("runs") if isinstance(history, dict) else None
    if not isinstance(runs, list) or not runs:
        issues.append("run_history.json has no snapshots")
        return issues
    latest = runs[-1] if isinstance(runs[-1], dict) else {}
    recorded = latest.get("payload_hashes")
    if not isinstance(recorded, dict) or not recorded:
        issues.append("run_history.json newest snapshot has no payload_hashes")
        return issues
    expected_snapshot = set(names) - {"run_history.json"}
    for name in sorted(expected_snapshot | set(recorded)):
        rec = recorded.get(name)
        path = results_dir / name
        if rec is None:
            issues.append(f"{name}: present in bundle but missing from newest history snapshot")
            continue
        if not path.exists():
            issues.append(f"{name}: recorded in newest history snapshot but missing from disk")
            continue
        raw = path.read_bytes()
        sha = hashlib.sha256(raw).hexdigest()
        if rec.get("sha256") != sha:
            issues.append(
                f"{name}: on-disk sha256 {sha} differs from newest history snapshot {rec.get('sha256')}"
            )
        if rec.get("bytes") != len(raw):
            issues.append(
                f"{name}: on-disk bytes {len(raw)} differs from newest history snapshot {rec.get('bytes')}"
            )
    return issues


# ---------------------------------------------------------------------------
# 3. Provenance manifest
# ---------------------------------------------------------------------------

def check_manifest(
    results_dir: Path | None = None,
    web_data_dir: Path | None = None,
) -> list[str]:
    ok, issues, _ = manifest.verify_manifest(results_dir, web_data_dir)
    return [] if ok else issues


# ---------------------------------------------------------------------------
# 4. Confirmation-claim scan for exports
# ---------------------------------------------------------------------------

def _scan_csv_text(text: str, label: str) -> list[str]:
    issues: list[str] = []
    try:
        rows = list(csv.reader(io.StringIO(text)))
    except Exception as exc:
        return [f"{label}: cannot parse CSV: {exc}"]
    for row_idx, row in enumerate(rows):
        for col_idx, cell in enumerate(row):
            if row_idx > 0:
                stripped = cell.lstrip()
                parsed = None
                if stripped[:1] in ("{", "["):
                    try:
                        parsed = json.loads(cell)
                    except Exception:
                        parsed = None
                if parsed is not None:
                    for problem in find_confirmation_claims(parsed):
                        issues.append(
                            f"{label} row {row_idx + 1} column {col_idx + 1}: {problem}"
                        )
                elif text_has_confirmation_claim(cell):
                    issues.append(
                        f"{label} row {row_idx + 1} column {col_idx + 1}: "
                        f"positive confirmation claim in {cell!r}"
                    )
            if cell.lstrip(" \u00a0")[:1] in ("=", "+", "-", "@", "\t", "\r", "\n"):
                issues.append(
                    f"{label} row {row_idx + 1} column {col_idx + 1}: "
                    f"cell starts with a spreadsheet formula character: {cell!r}"
                )
    return issues


def served_fixture_exports() -> list[Path]:
    """Return served review/triage fixture files under web/public/fixtures."""
    root = config.ROOT / "web" / "public" / "fixtures"
    if not root.is_dir():
        return []
    found: list[Path] = []
    seen: set[Path] = set()
    for pattern in EXPORT_JSON_PATTERNS + EXPORT_CSV_PATTERNS:
        for path in sorted(root.rglob(pattern)):
            if path.is_file() and path.resolve() not in seen:
                seen.add(path.resolve())
                found.append(path)
    return found


def export_files(results_dir: Path, web_data_dir: Path) -> list[Path]:
    found: list[Path] = []
    for directory in (results_dir, web_data_dir):
        if not directory.is_dir():
            continue
        seen: set[Path] = set()
        for pattern in EXPORT_JSON_PATTERNS + EXPORT_CSV_PATTERNS:
            for path in sorted(directory.glob(pattern)):
                if path.is_file() and path.resolve() not in seen:
                    seen.add(path.resolve())
                    found.append(path)
    return found


def check_evidence_packets(results_dir: Path, web_data_dir: Path) -> list[str]:
    """Validate every candidate evidence packet and check results/web/schema copies."""
    from . import evidence

    return evidence.verify_packets(results_dir, web_data_dir)


def scan_export_claims(
    results_dir: Path | None = None,
    web_data_dir: Path | None = None,
    extra_paths: Iterable[Path] | None = None,
) -> list[str]:
    """Scan review/triage export files for confirmation claims and formula cells."""
    results_dir = Path(results_dir or config.RESULTS_DIR)
    web_data_dir = Path(web_data_dir or config.WEB_DATA_DIR)
    paths = export_files(results_dir, web_data_dir)
    if extra_paths:
        paths.extend(Path(p) for p in extra_paths if Path(p).is_file())
    issues: list[str] = []
    for path in paths:
        label = str(path)
        try:
            text = path.read_text(encoding="utf-8")
        except Exception as exc:
            issues.append(f"{label}: cannot read export: {exc}")
            continue
        if path.suffix.lower() == ".json":
            try:
                parsed = json.loads(text)
            except Exception as exc:
                issues.append(f"{label}: invalid JSON: {exc}")
                continue
            for problem in find_confirmation_claims(parsed):
                issues.append(f"{label}: {problem}")
        elif path.suffix.lower() == ".csv":
            issues.extend(_scan_csv_text(text, label))
    return issues


# ---------------------------------------------------------------------------
# Run all checks
# ---------------------------------------------------------------------------

def run_checks(
    results_dir: Path | None = None,
    web_data_dir: Path | None = None,
    shared_names: Iterable[str] | None = None,
) -> dict[str, Any]:
    results_dir = Path(results_dir or config.RESULTS_DIR)
    web_data_dir = Path(web_data_dir or config.WEB_DATA_DIR)
    checks = {
        "random_sector_draw": check_sector_draw(results_dir, shared_names=shared_names),
        "pointers_and_history": check_pointers_and_history(
            results_dir, web_data_dir, shared_names=shared_names,
        ),
        "provenance_manifest": check_manifest(results_dir, web_data_dir),
        "export_claims": scan_export_claims(
            results_dir, web_data_dir, extra_paths=served_fixture_exports(),
        ),
        "evidence_packets": check_evidence_packets(results_dir, web_data_dir),
    }
    errors = [problem for problems in checks.values() for problem in problems]
    return {
        "ok": not errors,
        "results_dir": str(results_dir),
        "web_data_dir": str(web_data_dir),
        "checks": {name: ([] if not problems else problems) for name, problems in checks.items()},
        "errors": errors,
    }


def main(argv: list[str] | None = None) -> int:
    import argparse
    parser = argparse.ArgumentParser(
        prog="python -m oso.integrity", description="Run OSO data-integrity checks",
    )
    parser.add_argument("--results-dir", default=None)
    parser.add_argument("--web-dir", default=None)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    report = run_checks(
        Path(args.results_dir) if args.results_dir else None,
        Path(args.web_dir) if args.web_dir else None,
    )
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        for name, problems in report["checks"].items():
            status = "OK" if not problems else f"FAILED ({len(problems)})"
            print(f"{name}: {status}")
            for problem in problems:
                print(f"  - {problem}")
        print("Integrity checks passed" if report["ok"] else "Integrity checks failed")
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
