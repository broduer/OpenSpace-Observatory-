"""Wider extended lower-threshold validation.

The 10-sector pinned grid still decides which threshold variant is selected.
This wider grid checks the selected variant, the baseline and every variant
that the pinned grid rejected on 18 real cached sectors: the 10 pinned sectors
plus 8 sectors drawn at random with a fixed seed from every valid cached sector.
It uses 4 sampled positions, 6 durations (1.92-12 h) and 5 depths
(150-2400 ppm), and it also runs a noisy-tier stress pass on every noisy sector
in the extended grid at 6 positions, all 6 durations and depths 150/300/600 ppm.

The random draw (seed, population, excluded pinned keys, drawn keys and the
algorithm) is written into the payload so the same row set can be reproduced.
All configs use the same broad acceptance rule. A rejected variant can still
pass this grid; that is reported plainly and never changes the selected variant
because selection uses the pinned grid only.
"""

from __future__ import annotations

import hashlib
import json
import logging
import random
import re
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

import numpy as np

from . import longsearch
from .utils import robust_sigma

log = logging.getLogger("oso")

EXTENDED_RANDOM_SEED = 20270102
EXTENDED_RANDOM_SECTOR_COUNT = 8
EXTENDED_POSITIONS = (0.2, 0.4, 0.6, 0.8)
EXTENDED_DEPTHS = (150e-6, 300e-6, 600e-6, 1200e-6, 2400e-6)
EXTRA_VALIDATION_DURATIONS = (0.12, 0.25)
NOISY_STRESS_POSITIONS = (0.1, 0.26, 0.42, 0.58, 0.74, 0.9)
NOISY_STRESS_DEPTHS = (150e-6, 300e-6, 600e-6)
NOISE_TIERS = ("quiet", "medium", "noisy")
DEPTHS_FOR_GAIN_PPM = (300.0, 600.0, 1200.0)
SECTOR_DRAW_ALGORITHM = (
    "random.Random(seed).shuffle on the sorted cached-sector population "
    "(sorted by sector then TIC, excluding the 10 pinned sectors); take the "
    "first requested_random_sectors rows"
)

_SECTOR_INDEX_CACHE: dict[str, list[dict[str, Any]]] = {}


def _noise_from_data(data: dict[str, Any]) -> float | None:
    resid = np.asarray(data.get("resid"), dtype=float)
    resid = resid[np.isfinite(resid)]
    if len(resid) == 0:
        return None
    return round(float(robust_sigma(resid)) * 1e6, 1)


def _noise_ppm(path: Any) -> float | None:
    data = longsearch._load_sector(path)
    if data is None:
        return None
    return _noise_from_data(data)


def _sector_index(proc_dir: Path | None = None) -> list[dict[str, Any]]:
    """Return every valid cached sector with its measured residual scatter."""
    proc_dir = Path(proc_dir or longsearch.PROC_DIR)
    paths = sorted(proc_dir.glob("tic_*_s*.npz"))
    signature = "\n".join(f"{p.name}:{p.stat().st_size}" for p in paths)
    cache_key = f"{proc_dir.resolve()}|{hashlib.sha256(signature.encode()).hexdigest()}"
    cached = _SECTOR_INDEX_CACHE.get(cache_key)
    if cached is not None:
        return cached
    rows: list[dict[str, Any]] = []
    for path in paths:
        match = re.match(r"tic_(\d+)_s(\d+)\.npz$", path.name)
        if not match:
            continue
        tic, sector = int(match.group(1)), int(match.group(2))
        data = longsearch._load_sector(path)
        if data is None:
            continue
        t = np.asarray(data.get("t"), dtype=float)
        if len(t) < 6000:
            continue
        breaks = np.where(np.diff(t) > longsearch.GAP_DAYS)[0] + 1
        segments = np.split(np.arange(len(t)), breaks)
        if not len(segments):
            continue
        longest = max(segments, key=len)
        if len(longest) < 3000:
            continue
        span = float(t[longest[-1]] - t[longest[0]])
        if span < 4.0:
            continue
        noise = _noise_from_data(data)
        if noise is None:
            continue
        rows.append({
            "sector": sector, "tic": tic, "key": f"{sector}:{tic}",
            "noise_ppm": noise, "path": path,
        })
    rows.sort(key=lambda r: (r["sector"], r["tic"]))
    _SECTOR_INDEX_CACHE[cache_key] = rows
    return rows


def reset_sector_index_cache() -> None:
    """Clear the in-process sector index cache (used by tests)."""
    _SECTOR_INDEX_CACHE.clear()


def redraw_random_keys(sector_draw: dict[str, Any]) -> list[str]:
    """Reproduce the drawn sector keys from the recorded draw block alone."""
    excluded = set(sector_draw.get("exclude_keys") or [])
    population = sector_draw.get("population") or []
    eligible = [str(row["key"]) for row in population if str(row["key"]) not in excluded]
    rng = random.Random(int(sector_draw["seed"]))
    rng.shuffle(eligible)
    return eligible[: int(sector_draw.get("requested_random_sectors") or 0)]


def extended_grid(
    seed: int = EXTENDED_RANDOM_SEED,
    random_count: int = EXTENDED_RANDOM_SECTOR_COUNT,
    proc_dir: Path | None = None,
) -> dict[str, Any]:
    """Return pinned + seeded random sectors, grid values, tiers and draw record."""
    index = _sector_index(proc_dir)
    by_key = {row["key"]: row for row in index}

    pinned: list[dict[str, Any]] = []
    for sector, tic, path in longsearch._pick_injection_sectors():
        key = f"{int(sector)}:{int(tic)}"
        row = by_key.get(key)
        if row is None:
            noise = _noise_ppm(path)
            if noise is None:
                continue
            row = {"sector": int(sector), "tic": int(tic), "key": key,
                   "noise_ppm": noise, "path": path}
        pinned.append({**row, "source": "pinned", "pinned": True})
    pinned_keys = [row["key"] for row in pinned]
    pinned_set = set(pinned_keys)

    eligible = [row for row in index if row["key"] not in pinned_set]
    rng = random.Random(int(seed))
    rng.shuffle(eligible)
    drawn = eligible[: min(int(random_count), len(eligible))]
    random_rows = [{**row, "source": "random", "pinned": False} for row in drawn]
    rows: list[dict[str, Any]] = pinned + random_rows

    population = [
        {"key": row["key"], "sector": int(row["sector"]),
         "tic": int(row["tic"]), "noise_ppm": float(row["noise_ppm"])}
        for row in index
    ]
    population_digest = hashlib.sha256(
        json.dumps([[r["key"], r["noise_ppm"]] for r in population],
                   sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    sector_draw = {
        "seed": int(seed),
        "algorithm": SECTOR_DRAW_ALGORITHM,
        "requested_random_sectors": int(random_count),
        "population_size": len(population),
        "population_sha256": population_digest,
        "population": population,
        "exclude_keys": sorted(pinned_keys),
        "drawn_keys": [row["key"] for row in drawn],
        "drawn": [
            {"key": row["key"], "sector": int(row["sector"]),
             "tic": int(row["tic"]), "noise_ppm": float(row["noise_ppm"])}
            for row in drawn
        ],
    }

    known = [row for row in rows if row.get("noise_ppm") is not None]
    ordered = sorted(known, key=lambda row: (float(row["noise_ppm"]), row["key"]))
    n = len(ordered)
    tier_by_key: dict[str, str] = {}
    if n:
        q1 = max(1, n // 3)
        q2 = max(q1 + 1, (2 * n) // 3)
        for idx, row in enumerate(ordered):
            tier = "quiet" if idx < q1 else ("medium" if idx < q2 else "noisy")
            tier_by_key[row["key"]] = tier
    for row in rows:
        row["noise_tier"] = tier_by_key.get(row["key"], "unknown")
    rows.sort(key=lambda row: (row["source"] != "pinned", row["sector"], row["tic"]))

    durations = tuple(sorted(set(longsearch.INJECTION_DURATIONS) | set(EXTRA_VALIDATION_DURATIONS)))
    depths = tuple(sorted(set(EXTENDED_DEPTHS)))
    positions = tuple(EXTENDED_POSITIONS)
    selected = [(int(row["sector"]), int(row["tic"]), Path(row["path"])) for row in rows]
    return {
        "selected": selected,
        "rows": [
            {key: value for key, value in row.items() if key != "path"}
            for row in rows
        ],
        "durations": durations,
        "depths": depths,
        "positions": positions,
        "noisy_stress_positions": tuple(NOISY_STRESS_POSITIONS),
        "noisy_stress_depths": tuple(NOISY_STRESS_DEPTHS),
        "noisy_stress_keys": [row["key"] for row in rows if row["noise_tier"] == "noisy"],
        "sector_draw": sector_draw,
    }


def _tier_rows(cells: list[dict[str, Any]], grid_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    tier_by_key = {r["key"]: r.get("noise_tier") or "unknown" for r in grid_rows}
    depths = sorted({round(float(c["depth_ppm"])) for c in cells})
    out: list[dict[str, Any]] = []
    for tier in NOISE_TIERS:
        for depth in depths:
            n = rec = bg = sites = clean = 0
            for cell in cells:
                if round(float(cell["depth_ppm"])) != depth:
                    continue
                for key, row in (cell.get("by_sector") or {}).items():
                    if tier_by_key.get(key) != tier:
                        continue
                    n += int(row.get("n") or 0)
                    rec += int(row.get("n_recovered") or 0)
                    bg += int(row.get("n_background") or 0)
                    sites += int(row.get("n_background_sites") or 0)
                    clean += int(row.get("n_clean") or 0)
            if n:
                out.append({
                    "tier": tier, "depth_ppm": float(depth), "n": n,
                    "n_recovered": rec, "n_background": bg,
                    "n_background_sites": sites, "n_clean": clean,
                    "rate": rec / n,
                })
    return out


def _duration_rows(cells: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for duration in sorted({round(float(c["duration_hours"]), 3) for c in cells}):
        rows = [c for c in cells if round(float(c["duration_hours"]), 3) == duration]
        n = sum(int(c["n"]) for c in rows)
        rec = sum(int(c["n_recovered"]) for c in rows)
        out.append({
            "duration_hours": duration, "n": n, "n_recovered": rec,
            "n_background": sum(int(c["n_background"]) for c in rows),
            "n_background_sites": sum(int(c["n_background_sites"]) for c in rows),
            "rate": rec / n if n else None,
        })
    return out


def _gain(summary: list[dict[str, Any]]) -> int:
    return sum(
        int(r["n_recovered"]) for r in summary
        if round(float(r["depth_ppm"])) in DEPTHS_FOR_GAIN_PPM
    )


def _run_extended_variant(args: tuple[Any, ...]) -> tuple[str, dict[str, Any], dict[str, Any], dict[str, Any]]:
    (
        name, cfg, selected, durations, depths, positions,
        stress_selected, stress_positions, stress_depths,
    ) = args
    out = longsearch._injection_recovery(
        search_cfg=cfg, include_attenuation=False, selected=selected,
        durations=durations, depths=depths, positions=positions, per_sector=True,
    )
    stress = None
    if stress_selected:
        sout = longsearch._injection_recovery(
            search_cfg=cfg, include_attenuation=False, selected=stress_selected,
            durations=durations, depths=stress_depths, positions=stress_positions,
            per_sector=True,
        )
        stress = {
            "summary": sout["summary"],
            "n_sectors": sout["n_sectors"],
            "sectors": sout.get("sectors") or [],
            "method": sout["method"],
            "positions_fraction": list(stress_positions),
            "durations_hours": [round(float(d) * 24.0, 2) for d in durations],
            "depths_ppm": [float(d) * 1e6 for d in stress_depths],
            "n_injections": int(sum(int(row.get("n") or 0) for row in sout.get("summary") or [])),
            "runtime_s": sout.get("runtime_s"),
        }
    slim = {
        "summary": out["summary"],
        "n_sectors": out["n_sectors"],
        "method": out["method"],
        "runtime_s": out.get("runtime_s"),
        "noisy_stress": stress,
    }
    return name, cfg, out, slim


def _variant_specs(
    selected_name: str | None,
    selected_config: dict[str, Any] | None,
    variants: list[dict[str, Any]] | None,
) -> list[dict[str, Any]]:
    specs: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in variants or []:
        if not isinstance(item, dict):
            continue
        name = item.get("name")
        cfg = item.get("config")
        if not name or cfg is None or str(name) == "baseline" or str(name) in seen:
            continue
        seen.add(str(name))
        specs.append({
            "name": str(name), "config": cfg,
            "pinned_decision": item.get("decision"),
            "pinned_reason": item.get("reason"),
            "pinned_gain": item.get("gain"),
        })
    if selected_name and selected_config is not None and selected_name not in seen:
        specs.append({
            "name": str(selected_name), "config": selected_config,
            "pinned_decision": "accepted", "pinned_reason": None, "pinned_gain": None,
        })
        seen.add(str(selected_name))
    return specs


def run_extended_validation(
    base_config: dict[str, Any],
    selected_name: str | None,
    selected_config: dict[str, Any] | None,
    selected: list[tuple[int, int, Any]] | None = None,
    grid: dict[str, Any] | None = None,
    variants: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Validate baseline, selected and rejected variants on the wider grid."""
    t0 = time.time()
    grid = grid or extended_grid()
    grid_rows = grid["rows"]
    selected = grid["selected"] if selected is None else selected
    durations = tuple(grid["durations"])
    depths = tuple(grid["depths"])
    positions = tuple(grid["positions"])
    stress_positions = tuple(grid.get("noisy_stress_positions") or NOISY_STRESS_POSITIONS)
    stress_depths = tuple(grid.get("noisy_stress_depths") or NOISY_STRESS_DEPTHS)
    selected_by_key = {f"{int(s)}:{int(t)}": (int(s), int(t), p) for s, t, p in selected}
    stress_keys = list(grid.get("noisy_stress_keys") or [
        r["key"] for r in grid_rows if r.get("noise_tier") == "noisy"
    ])
    stress_selected = [selected_by_key[k] for k in stress_keys if k in selected_by_key]
    draw = grid.get("sector_draw") or {}
    stress_depth_text = "/".join(f"{d * 1e6:.0f}" for d in stress_depths)

    method = (
        "Extended robustness validation of the selected lower-threshold variant, the baseline "
        f"and every variant rejected on the pinned grid over {len(selected)} real cached sectors ("
        f"{len([r for r in grid_rows if r.get('source') == 'pinned'])} pinned plus "
        f"{len([r for r in grid_rows if r.get('source') == 'random'])} random sectors "
        f"drawn with fixed seed {draw.get('seed')}), {len(positions)} positions, "
        f"{len(durations)} durations ({min(durations) * 24.0:.2f}-{max(durations) * 24.0:.2f} h) "
        f"and {len(depths)} depths ({min(depths) * 1e6:.0f}-{max(depths) * 1e6:.0f} ppm). "
        "A noisy-tier stress pass repeats all durations at "
        f"{len(stress_positions)} positions and depths {stress_depth_text} ppm on every noisy "
        "sector in the grid. The same "
        "acceptance rule is applied to every variant: no rise in background coincidences or "
        "background sites at 300/600/1200/2400 ppm, no fall in 300/600/1200 ppm recovery, "
        "and a recovery gain at one of those depths. The pinned grid alone selects the variant."
    )
    grid_block = {
        "n_sectors": len(selected),
        "n_pinned_sectors": len([r for r in grid_rows if r.get("source") == "pinned"]),
        "n_random_sectors": len([r for r in grid_rows if r.get("source") == "random"]),
        "sectors": grid_rows,
        "positions_fraction": list(positions),
        "durations_hours": [round(float(d) * 24.0, 2) for d in durations],
        "depths_ppm": [float(d) * 1e6 for d in depths],
        "n_injections_per_config": (
            len(selected) * len(positions) * len(durations) * len(depths)
        ),
        "noise_tiers": {
            "quiet": "lowest third of measured residual scatter",
            "medium": "middle third of measured residual scatter",
            "noisy": "highest third of measured residual scatter",
        },
        "sector_draw": draw,
        "noisy_stress": {
            "n_sectors": len(stress_selected),
            "sector_keys": stress_keys,
            "positions_fraction": list(stress_positions),
            "durations_hours": [round(float(d) * 24.0, 2) for d in durations],
            "depths_ppm": [float(d) * 1e6 for d in stress_depths],
            "n_injections_per_config": (
                len(stress_selected) * len(stress_positions) * len(durations) * len(stress_depths)
            ),
        },
    }
    if not selected_name or selected_config is None:
        return {
            "method": method, "grid": grid_block, "selected": selected_name,
            "accepted": False, "error": "No lower-threshold variant was selected on the pinned grid.",
            "comparison": {"decision": "skipped", "reason": "no selected variant", "gain": 0},
            "variants": [], "rejected_variants": [],
            "rejected_variants_passing_extended": [],
            "rejected_variant_note": "No variant was selected, so no rejected variant was retested.",
            "runtime_s": float(time.time() - t0),
        }
    base_cfg = longsearch._normalise_search_config(base_config)
    specs = _variant_specs(selected_name, selected_config, variants)
    if not any(spec["name"] == selected_name for spec in specs):
        specs.append({"name": str(selected_name),
                      "config": longsearch._normalise_search_config(selected_config),
                      "pinned_decision": "accepted", "pinned_reason": None, "pinned_gain": None})
    configs: list[tuple[str, dict[str, Any]]] = [("baseline", base_cfg)]
    for spec in specs:
        cfg = longsearch._normalise_search_config(spec["config"])
        if spec["name"] in {name for name, _ in configs}:
            continue
        configs.append((spec["name"], cfg))
    args = [
        (
            name, cfg, selected, durations, depths, positions,
            stress_selected, stress_positions, stress_depths,
        )
        for name, cfg in configs
    ]
    grid_block["n_variants_tested"] = len(configs)
    grid_block["variant_names"] = [name for name, _ in configs]
    error = None
    results: dict[str, dict[str, Any]] = {}
    try:
        log.info(
            "  secondlook: extended validation over %d sectors, %d variants, %d injections per config "
            "(plus %d noisy stress sectors)",
            len(selected), len(configs), grid_block["n_injections_per_config"], len(stress_selected),
        )
        with ProcessPoolExecutor(max_workers=min(4, max(1, len(configs)))) as pool:
            for name, cfg, full, slim in pool.map(_run_extended_variant, args):
                slim["by_noise_tier"] = _tier_rows(full.get("cells") or [], grid_rows)
                slim["by_duration"] = _duration_rows(full.get("cells") or [])
                slim["search_config"] = cfg
                results[name] = slim
    except Exception as exc:  # pragma: no cover - depends on process pool availability
        error = f"Extended validation failed: {exc}"
    if error or "baseline" not in results or selected_name not in results:
        return {
            "method": method, "grid": grid_block, "selected": selected_name,
            "accepted": False, "error": error or "Extended validation did not complete.",
            "comparison": {"decision": "error", "reason": error or "incomplete", "gain": 0},
            "variants": [], "rejected_variants": [],
            "rejected_variants_passing_extended": [],
            "rejected_variant_note": "Extended validation did not complete.",
            "runtime_s": float(time.time() - t0),
        }
    base_result = results["baseline"]
    variant_rows: list[dict[str, Any]] = []
    rejected_rows: list[dict[str, Any]] = []
    selected_result: dict[str, Any] | None = None
    selected_decision = ("error", "selected variant missing")
    selected_gain = 0
    for spec in specs:
        name = spec["name"]
        result = results.get(name)
        if result is None:
            decision, reason = "error", "variant result missing"
            item = {
                "name": name, "selected": name == selected_name,
                "pinned_decision": spec.get("pinned_decision"),
                "pinned_reason": spec.get("pinned_reason"),
                "pinned_gain": spec.get("pinned_gain"),
                "decision": decision, "reason": reason,
                "extended_gain": 0, "passed_extended": False,
                "summary": [], "by_noise_tier": [], "by_duration": [],
                "noisy_stress": None,
            }
        else:
            decision, reason = longsearch._sensitivity_decision(
                base_result["summary"], result["summary"]
            )
            extended_gain = _gain(result["summary"]) - _gain(base_result["summary"])
            item = {
                "name": name, "selected": name == selected_name,
                "pinned_decision": spec.get("pinned_decision"),
                "pinned_reason": spec.get("pinned_reason"),
                "pinned_gain": spec.get("pinned_gain"),
                "config": result.get("search_config"),
                "decision": decision, "reason": reason,
                "extended_gain": int(extended_gain),
                "passed_extended": bool(decision == "accepted"),
                "summary": result["summary"],
                "by_noise_tier": result["by_noise_tier"],
                "by_duration": result["by_duration"],
                "noisy_stress": result.get("noisy_stress"),
            }
            if name == selected_name:
                selected_result = result
                selected_decision = (decision, reason)
                selected_gain = int(extended_gain)
        variant_rows.append(item)
        if name != selected_name:
            rejected_rows.append(item)
    rejected_passing = [row["name"] for row in rejected_rows if row["passed_extended"]]
    if rejected_passing:
        rejected_note = (
            f"Rejected on the pinned grid but passing the extended grid: {', '.join(rejected_passing)}. "
            f"They stay rejected and {selected_name} stays selected because selection uses the pinned grid only."
        )
    else:
        rejected_note = (
            "No variant rejected on the pinned grid passes the extended grid; "
            f"{selected_name} is the only variant accepted on both grids."
            if selected_decision[0] == "accepted" else
            "No variant rejected on the pinned grid passes the extended grid; the selected variant "
            "does not pass the extended grid."
        )
    return {
        "method": method,
        "grid": grid_block,
        "selected": selected_name,
        "selected_config": longsearch._normalise_search_config(selected_config),
        "baseline_config": base_cfg,
        "baseline": base_result,
        "variant": selected_result,
        "comparison": {
            "decision": selected_decision[0],
            "reason": selected_decision[1],
            "gain": selected_gain,
        },
        "accepted": bool(selected_decision[0] == "accepted"),
        "variants": variant_rows,
        "rejected_variants": rejected_rows,
        "rejected_variants_passing_extended": rejected_passing,
        "rejected_variant_note": rejected_note,
        "error": None,
        "runtime_s": float(time.time() - t0),
    }
