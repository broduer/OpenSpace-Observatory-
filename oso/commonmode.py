"""Cross-star common-mode maps for low-threshold and excluded repeat dips.

The maps list every shallow event in the same sector within the coincidence
window, using the exact pool rules of the common-mode count: shallow depth
(< 2%), local SNR >= 5, non-known stars, +/- 0.5 days. Each map states the
pool it used so the dashboard can show why a dip is flagged as common mode.
"""

from __future__ import annotations

from typing import Any

from . import longsearch


def _event_row(
    star_id: str, tic: int | None, sector: int, tc: float, target_tc: float,
    depth_ppm: float, snr: float, origin: str, is_target: bool,
) -> dict[str, Any]:
    return {
        "id": star_id,
        "tic": int(tic) if tic is not None else None,
        "sector": int(sector),
        "tc_btjd": round(float(tc), 4),
        "offset_hours": round((float(tc) - float(target_tc)) * 24.0, 2),
        "depth_ppm": round(float(depth_ppm), 1),
        "snr": round(float(snr), 2),
        "event_origin": origin,
        "is_target": bool(is_target),
    }


def _summarize(
    target_id: str, kind: str, target_tic: int | None, sector: int, target_tc: float,
    depth_ppm: float, snr: float, n_coincident: int, stars: list[dict[str, Any]],
    pool: str, extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    stars.sort(key=lambda r: (abs(float(r["offset_hours"])), str(r["id"])))
    entry: dict[str, Any] = {
        "key": f"{target_id}-{int(sector)}-{float(target_tc):.3f}",
        "id": target_id,
        "kind": kind,
        "tic": int(target_tic) if target_tic is not None else None,
        "sector": int(sector),
        "tc_btjd": round(float(target_tc), 4),
        "depth_ppm": round(float(depth_ppm), 1),
        "snr": round(float(snr), 2),
        "n_coincident": int(n_coincident),
        "n_stars_mapped": len(stars),
        "matches_n_coincident": len(stars) == int(n_coincident),
        "window_days": longsearch.COINCIDENCE_WINDOW_DAYS,
        "min_stars": longsearch.COINCIDENCE_MIN_STARS,
        "max_depth_fraction": longsearch.COINCIDENCE_MAX_DEPTH,
        "pool": pool,
        "stars": stars,
        "summary": (
            f"{len(stars)} stars in Sector {int(sector)} have shallow events within "
            f"+/- {longsearch.COINCIDENCE_WINDOW_DAYS:g} d of BJD {float(target_tc):.3f}; "
            f"the common-mode threshold is {longsearch.COINCIDENCE_MIN_STARS} stars."
        ),
    }
    if extra:
        entry.update(extra)
    return entry


def unflagged_maps(
    events_by_id: dict[str, list[dict[str, Any]]],
    records: dict[str, dict[str, Any]],
    target_events: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Build maps for new lower-threshold dips from the unflagged scan pool."""
    maps: list[dict[str, Any]] = []
    for target in target_events:
        target_id = str(target.get("id"))
        sector = int(target["sector"])
        target_tc = float(target["tc"])
        nearest: dict[str, dict[str, Any]] = {}
        for oid, events in events_by_id.items():
            rec = records.get(oid) or {}
            if rec.get("label") == "known_object":
                continue
            for ev in events:
                if int(ev["sector"]) != sector:
                    continue
                if float(ev["snr"]) < 5.0 or float(ev["depth"]) >= longsearch.COINCIDENCE_MAX_DEPTH:
                    continue
                if abs(float(ev["tc"]) - target_tc) > longsearch.COINCIDENCE_WINDOW_DAYS:
                    continue
                row = _event_row(
                    oid, rec.get("tic"), sector, float(ev["tc"]), target_tc,
                    float(ev["depth"]) * 1e6, float(ev["snr"]),
                    "unflagged_secondlook_refined_events", oid == target_id,
                )
                prev = nearest.get(oid)
                if prev is None or (abs(float(row["offset_hours"])), -float(row["snr"])) < (
                    abs(float(prev["offset_hours"])), -float(prev["snr"])
                ):
                    nearest[oid] = row
        if float(target["depth"]) < longsearch.COINCIDENCE_MAX_DEPTH and target_id not in nearest:
            nearest[target_id] = _event_row(
                target_id, target.get("tic"), sector, target_tc, target_tc,
                float(target["depth"]) * 1e6, float(target["snr"]),
                "target_dip", True,
            )
        maps.append(_summarize(
            target_id, "new_lower_threshold_dip", target.get("tic"), sector, target_tc,
            float(target["depth"]) * 1e6, float(target["snr"]),
            int(target.get("n_coincident") or 0), list(nearest.values()),
            "unflagged_secondlook_refined_events",
        ))
    return maps


def canonical_map(
    target_id: str, target_tic: int | None, target_row: dict[str, Any],
    canonical_events: list[dict[str, Any]],
) -> dict[str, Any]:
    """Build a map for an excluded similar dip from the canonical event pool."""
    sector = int(target_row["sector"])
    target_tc = float(target_row["tc_btjd"])
    target_depth = float(target_row.get("depth_ppm") or 0.0)
    target_snr = float(target_row.get("snr") or 0.0)
    nearest: dict[str, dict[str, Any]] = {}
    for other in canonical_events:
        if other.get("star_label") == "known_object":
            continue
        if int(other.get("sector", -1)) != sector:
            continue
        depth_ppm = float(other.get("depth_ppm") or 0.0)
        snr = float(other.get("snr") or 0.0)
        if snr < 5.0 or depth_ppm * 1e-6 >= longsearch.COINCIDENCE_MAX_DEPTH:
            continue
        tc = float(other.get("tc_btjd") or 0.0)
        if abs(tc - target_tc) > longsearch.COINCIDENCE_WINDOW_DAYS:
            continue
        oid = str(other.get("id"))
        row = _event_row(
            oid, other.get("tic"), sector, tc, target_tc, depth_ppm, snr,
            "canonical_reported_events", oid == str(target_id),
        )
        prev = nearest.get(oid)
        if prev is None or (abs(float(row["offset_hours"])), -float(row["snr"])) < (
            abs(float(prev["offset_hours"])), -float(prev["snr"])
        ):
            nearest[oid] = row
    if target_depth * 1e-6 < longsearch.COINCIDENCE_MAX_DEPTH:
        nearest[str(target_id)] = _event_row(
            str(target_id), target_tic, sector, target_tc, target_tc,
            target_depth, target_snr, "target_excluded_similar_dip", True,
        )
    return _summarize(
        str(target_id), "excluded_similar_dip", target_tic, sector, target_tc,
        target_depth, target_snr, int(target_row.get("n_coincident") or 0),
        list(nearest.values()), "canonical_reported_events",
        extra={"event_key": f"{target_id}-{sector}-{target_tc:.3f}"},
    )
