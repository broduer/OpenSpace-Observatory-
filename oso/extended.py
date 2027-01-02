"""Extended lower-threshold validation on more real sectors, noise levels and durations.

The pinned 10-sector grid decides which threshold variant is selected. This
broader grid checks that the selected variant still passes the same rule on
16 real cached sectors (the 10 pinned sectors plus 6 extra sectors spanning
quiet, medium and noisy residual scatter), 6 durations (1.92-12 h) and 5
depths (150-2400 ppm). It runs the baseline and the selected variant only.
"""

from __future__ import annotations

import logging
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

import numpy as np

from . import longsearch
from .utils import robust_sigma

log = logging.getLogger("oso")

EXTRA_VALIDATION_SECTORS = (
    (108, 80275988),
    (106, 610232),
    (107, 153210624),
    (108, 22533480),
    (4, 44897584),
    (107, 423831579),
)
EXTRA_VALIDATION_DURATIONS = (0.12, 0.25)
EXTENDED_DEPTHS = (150e-6, 300e-6, 600e-6, 1200e-6, 2400e-6)
DEPTHS_FOR_GAIN_PPM = (300.0, 600.0, 1200.0)
NOISE_TIERS = ("quiet", "medium", "noisy")


def _noise_ppm(path: Any) -> float | None:
    data = longsearch._load_sector(path)
    if data is None:
        return None
    resid = np.asarray(data.get("resid"), dtype=float)
    resid = resid[np.isfinite(resid)]
    if len(resid) == 0:
        return None
    return round(float(robust_sigma(resid)) * 1e6, 1)


def extended_grid() -> dict[str, Any]:
    """Return the selected sectors, duration and depth grid, and noise tiers."""
    selected: list[tuple[int, int, Any]] = []
    seen: set[tuple[int, int]] = set()
    for sector, tic, path in longsearch._pick_injection_sectors():
        key = (int(sector), int(tic))
        if key not in seen:
            seen.add(key)
            selected.append((int(sector), int(tic), path))
    for sector, tic in EXTRA_VALIDATION_SECTORS:
        path = Path(longsearch.PROC_DIR) / f"tic_{int(tic)}_s{int(sector)}.npz"
        if path.exists() and (int(sector), int(tic)) not in seen:
            seen.add((int(sector), int(tic)))
            selected.append((int(sector), int(tic), path))
    rows: list[dict[str, Any]] = []
    for sector, tic, path in selected:
        noise = _noise_ppm(path)
        rows.append({
            "sector": int(sector), "tic": int(tic), "noise_ppm": noise,
            "key": f"{int(sector)}:{int(tic)}",
        })
    known = [r for r in rows if r["noise_ppm"] is not None]
    ordered = sorted(known, key=lambda r: (float(r["noise_ppm"]), r["key"]))
    n = len(ordered)
    if n:
        q1 = max(1, n // 3)
        q2 = max(q1 + 1, (2 * n) // 3)
        tier_by_key: dict[str, str] = {}
        for idx, row in enumerate(ordered):
            tier = "quiet" if idx < q1 else ("medium" if idx < q2 else "noisy")
            tier_by_key[row["key"]] = tier
        for row in rows:
            row["noise_tier"] = tier_by_key.get(row["key"], "unknown")
    else:
        for row in rows:
            row["noise_tier"] = "unknown"
    durations = tuple(sorted(set(longsearch.INJECTION_DURATIONS) | set(EXTRA_VALIDATION_DURATIONS)))
    depths = tuple(sorted(set(longsearch.INJECTION_DEPTHS) | set(EXTENDED_DEPTHS)))
    positions = tuple(longsearch.INJECTION_POSITIONS)
    return {
        "selected": selected,
        "rows": rows,
        "durations": durations,
        "depths": depths,
        "positions": positions,
    }


def _run_extended_variant(args: tuple[Any, ...]) -> tuple[str, dict[str, Any], dict[str, Any], dict[str, Any]]:
    name, cfg, selected, durations, depths, positions = args
    out = longsearch._injection_recovery(
        search_cfg=cfg, include_attenuation=False, selected=selected,
        durations=durations, depths=depths, positions=positions, per_sector=True,
    )
    return name, cfg, out, {
        "summary": out["summary"],
        "n_sectors": out["n_sectors"],
        "method": out["method"],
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


def run_extended_validation(
    base_config: dict[str, Any],
    selected_name: str | None,
    selected_config: dict[str, Any] | None,
    selected: list[tuple[int, int, Any]] | None = None,
    grid: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Validate the selected variant against baseline on the extended grid."""
    t0 = time.time()
    grid = grid or extended_grid()
    grid_rows = grid["rows"]
    selected = grid["selected"] if selected is None else selected
    method = (
        "Extended robustness validation of the selected lower-threshold variant against the "
        "baseline on more real cached sectors, including quiet, medium and noisy residual "
        "scatter, 6 durations (1.92-12 h) and 5 depths (150-2400 ppm). The same acceptance "
        "rule is applied: no rise in background coincidences or background sites at any "
        "depth, no fall in 300, 600 or 1200 ppm recovery, and a recovery gain at one of "
        "those depths."
    )
    grid_block = {
        "n_sectors": len(selected),
        "sectors": grid_rows,
        "positions_fraction": list(grid["positions"]),
        "durations_hours": [round(float(d) * 24.0, 2) for d in grid["durations"]],
        "depths_ppm": [float(d) * 1e6 for d in grid["depths"]],
        "n_injections_per_config": (
            len(selected) * len(grid["positions"]) * len(grid["durations"]) * len(grid["depths"])
        ),
        "noise_tiers": {
            "quiet": "lowest third of measured residual scatter",
            "medium": "middle third of measured residual scatter",
            "noisy": "highest third of measured residual scatter",
        },
    }
    if not selected_name or selected_config is None:
        return {
            "method": method, "grid": grid_block, "selected": selected_name,
            "accepted": False, "error": "No lower-threshold variant was selected on the pinned grid.",
            "comparison": {"decision": "skipped", "reason": "no selected variant", "gain": 0},
            "runtime_s": float(time.time() - t0),
        }
    base_cfg = longsearch._normalise_search_config(base_config)
    var_cfg = longsearch._normalise_search_config(selected_config)
    configs = [("baseline", base_cfg), (selected_name, var_cfg)]
    args = [
        (name, cfg, selected, grid["durations"], grid["depths"], grid["positions"])
        for name, cfg in configs
    ]
    error = None
    results: dict[str, dict[str, Any]] = {}
    try:
        log.info("  secondlook: extended validation over %d sectors (%d injections per config)",
                 len(selected), grid_block["n_injections_per_config"])
        with ProcessPoolExecutor(max_workers=2) as pool:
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
            "runtime_s": float(time.time() - t0),
        }
    base_result = results["baseline"]
    var_result = results[selected_name]
    decision, reason = longsearch._sensitivity_decision(
        base_result["summary"], var_result["summary"]
    )
    return {
        "method": method,
        "grid": grid_block,
        "selected": selected_name,
        "selected_config": var_cfg,
        "baseline_config": base_cfg,
        "baseline": base_result,
        "variant": var_result,
        "comparison": {
            "decision": decision,
            "reason": reason,
            "gain": _gain(var_result["summary"]) - _gain(base_result["summary"]),
        },
        "accepted": bool(decision == "accepted"),
        "error": None,
        "runtime_s": float(time.time() - t0),
    }
