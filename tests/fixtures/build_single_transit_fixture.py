#!/usr/bin/env python3
"""Build or check the served single-transit review fixture.

The fixture is derived from the real canonical OSO-045 records in
results/longsearch.json, results/single_event_pixel.json and
results/single_event_viewer.json. It is not a canonical queue entry and it
never changes a pixel verdict.

Usage:
    python tests/fixtures/build_single_transit_fixture.py          # write
    python tests/fixtures/build_single_transit_fixture.py --check  # verify
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from oso import reviewqueue  # noqa: E402

FIXTURE_PATH = ROOT / "web" / "public" / "fixtures" / "single_transit" / "review_queue.json"
GENERATED_AT = "2027-01-02T12:00:00Z"
TPF_FILENAME = "tess2020324010417-s0032-0000000078055898-0200-s_tp.fits"
TPF_SHA256 = "0c762519d64508459d021b65428bfadf2ebd70edb13b8579ca8497249cdb1607"
SOURCE_FILES = ("longsearch.json", "single_event_pixel.json", "single_event_viewer.json")


def _file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build_fixture() -> dict[str, Any]:
    """Return the guarded fixture payload from the real canonical OSO-045 records."""
    results = ROOT / "results"
    long = json.loads((results / "longsearch.json").read_text(encoding="utf-8"))
    viewer = json.loads((results / "single_event_viewer.json").read_text(encoding="utf-8"))
    pixel = json.loads((results / "single_event_pixel.json").read_text(encoding="utf-8"))
    cand = next(x for x in long["single_transit_candidates"] if x["id"] == "OSO-045")
    ev = next(x for x in viewer["events"] if x["id"] == "OSO-045")
    pxview = dict(ev["pixel_check"])
    pxcand = next(x for x in pixel["candidates"] if x["id"] == "OSO-045")
    pxview["status"] = pxcand["sectors"][0].get("status", "ok")
    pxview["note"] = "Single-event pixel check; this candidate is not a planet confirmation."
    event = {
        "id": cand["id"], "tic": cand["tic"], "star_label": cand["star_label"],
        "sector": cand["sector"], "tc_btjd": cand["tc_btjd"],
        "duration_hours": cand["duration_hours"], "t14_days": cand["t14_days"],
        "depth_ppm": cand["depth_ppm"], "depth_err_ppm": cand["depth_err_ppm"],
        "snr": cand["snr"], "resid_snr": cand["resid_snr"],
        "coverage": cand.get("coverage"), "n_coincident": cand.get("n_coincident"),
        "flags": cand.get("flags") or [], "classification": cand["classification"],
        "diagnostic_only": False, "pixel_check": pxview,
    }
    wrapper = {
        "fixture": "single_transit_oso045",
        "source_canonical": [f"results/{name}" for name in SOURCE_FILES],
        "unflagged_search": {"new_events": [event], "new_long_period_candidates": []},
        "common_mode_maps": [],
    }
    queue = reviewqueue.build_queue(
        json.loads(json.dumps(wrapper, sort_keys=True)),
        generated_at=GENERATED_AT,
        source_sha256=None,
    )
    queue["source_payload"] = "fixture:canonical_oso045_records"
    queue["source_generated_at"] = None
    queue["source_secondlook_sha256"] = None
    queue["method"] = (
        "Served test fixture built with reviewqueue.build_queue from real canonical OSO-045 "
        "records (longsearch.json, single_event_pixel.json, single_event_viewer.json). "
        "Not a canonical queue export and not a planet confirmation."
    )
    queue["fixture"] = {
        "id": "single-transit",
        "canonical_queue": False,
        "note": (
            "Served test fixture derived from real canonical OSO-045 Sector 32 records. "
            "It is not an entry in the canonical review queue."
        ),
        "source_target": "TIC 78055898 (OSO-045)",
        "source_sector": 32,
        "source_records": [f"results/{name}" for name in SOURCE_FILES],
        "source_sha256": {name: _file_sha256(results / name) for name in SOURCE_FILES},
        "tpf_file": TPF_FILENAME,
        "tpf_sha256": TPF_SHA256,
    }
    return queue


def fixture_text(fixture: dict[str, Any] | None = None) -> str:
    return json.dumps(build_fixture() if fixture is None else fixture, indent=1) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="fail if the served fixture is stale")
    args = parser.parse_args(argv)
    text = fixture_text()
    if args.check:
        try:
            current = FIXTURE_PATH.read_text(encoding="utf-8")
        except FileNotFoundError:
            print(f"FAIL: {FIXTURE_PATH} is missing", file=sys.stderr)
            return 1
        if current != text:
            print(
                f"FAIL: {FIXTURE_PATH} is stale; run python tests/fixtures/build_single_transit_fixture.py",
                file=sys.stderr,
            )
            return 1
        print(f"OK: {FIXTURE_PATH} matches the canonical OSO-045 records")
        return 0
    FIXTURE_PATH.parent.mkdir(parents=True, exist_ok=True)
    FIXTURE_PATH.write_text(text, encoding="utf-8")
    print(f"Wrote {FIXTURE_PATH} ({len(text.encode('utf-8'))} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
