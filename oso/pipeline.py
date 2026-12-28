"""End-to-end survey orchestration: prepare -> survey -> vet -> validate -> report."""

from __future__ import annotations

import csv
import json
import logging
import math
import random
import time
import traceback
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

import numpy as np

from . import catalog, classify, config, followup, report, tess, transit, validate, variability
from .utils import json_clean, robust_sigma, utc_now_iso

log = logging.getLogger("oso")

SURVEY_CACHE = config.CACHE_DIR / "survey"
VET_CACHE = config.CACHE_DIR / "vet"
SAMPLE_PATH = config.RESULTS_DIR / "survey_targets.csv"
RAW_PATH = config.RESULTS_DIR / "survey_raw.json"


def _write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(json_clean(obj), indent=1))


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text())


# ---------------------------------------------------------------------------
# Stage 1: prepare sample
# ---------------------------------------------------------------------------

def prepare_survey(cfg: config.SurveyConfig, refresh_catalogs: bool = False) -> dict[str, Any]:
    """Fetch catalogues and select the FGK-dwarf sample in the primary sector."""
    config.ensure_dirs()
    log.info("Fetching NASA Exoplanet Archive catalogues ...")
    cats = catalog.fetch_catalogs(refresh=refresh_catalogs)
    index = catalog.CatalogIndex(cats["toi"], cats["planets"])
    toi_tids = set(index.toi_by_tid.keys())
    planet_tics = set(index.planets_by_tic.keys())
    log.info("Catalogues: %d TOIs, %d confirmed planets (TOI snapshot release %s)",
             len(cats["toi"]), len(cats["planets"]), cats["meta"].get("toi_max_release_date"))

    log.info("Loading TESS sector %d/%d target lists and bulk scripts ...", cfg.primary_sector, cfg.companion_sector)
    primary = catalog.ensure_sector_resources(cfg.primary_sector)
    companion = catalog.ensure_sector_resources(cfg.companion_sector)
    files_primary = {f["tic"]: f["filename"] for f in primary["files"]}
    files_companion = {f["tic"]: f["filename"] for f in companion["files"]}
    targets_primary = {t["tic"]: t for t in primary["targets"]}
    overlap = set(files_primary) & set(files_companion)

    pre = []
    for tic in sorted(overlap):
        t = targets_primary.get(tic)
        if not t:
            continue
        if not (cfg.tmag_min <= t["tmag"] <= cfg.tmag_max):
            continue
        if cfg.exclude_known_toi and tic in toi_tids:
            continue
        if cfg.exclude_known_planets and tic in planet_tics:
            continue
        pre.append(t)
    log.info("Overlap targets %d; after Tmag/known-object cuts: %d", len(overlap), len(pre))

    # Fetch primary FITS headers (Range requests) to apply stellar cuts.
    header_cache_path = config.CATALOG_DIR / f"headers_S{cfg.primary_sector:03d}.json"
    header_cache: dict[str, Any] = {}
    if header_cache_path.exists():
        try:
            header_cache = _read_json(header_cache_path)
        except Exception:
            header_cache = {}

    to_fetch = [t for t in pre if str(t["tic"]) not in header_cache]
    if to_fetch:
        log.info("Fetching %d FITS headers (HTTP Range) ...", len(to_fetch))
        t0 = time.time()

        def fetch_one(t: dict[str, Any]) -> tuple[str, dict[str, Any] | None]:
            url = tess.s3_url_for(files_primary[t["tic"]])
            return str(t["tic"]), tess.fetch_primary_header(url)

        with ThreadPoolExecutor(max_workers=16) as pool:
            futures = [pool.submit(fetch_one, t) for t in to_fetch]
            done = 0
            for fut in as_completed(futures):
                key, header = fut.result()
                header_cache[key] = header
                done += 1
                if done % 200 == 0:
                    log.info("  headers %d/%d", done, len(to_fetch))
        log.info("Header fetch done in %.0f s", time.time() - t0)
        header_cache_path.write_text(json.dumps(header_cache, separators=(",", ":")))

    parent: list[dict[str, Any]] = []
    for t in pre:
        header = header_cache.get(str(t["tic"]))
        if not header:
            continue
        teff, logg, radius = header.get("teff"), header.get("logg"), header.get("radius")
        if teff is None or logg is None or radius is None:
            continue
        if not (cfg.teff_min <= teff <= cfg.teff_max):
            continue
        if logg < cfg.logg_min:
            continue
        if not (cfg.radius_min <= radius <= cfg.radius_max):
            continue
        parent.append({
            "tic": int(t["tic"]), "ra": float(t["ra"]), "dec": float(t["dec"]),
            "tmag_list": float(t["tmag"]),
            "filename_s109": files_primary[t["tic"]],
            "filename_s108": files_companion[t["tic"]],
            "teff": float(teff), "logg": float(logg), "radius_rsun": float(radius),
            "tmag_header": header.get("tessmag"),
            "crowdsap": header.get("crowdsap"), "flfrcsap": header.get("flfrcsap"),
        })

    rng = random.Random(cfg.selection_seed)
    rng.shuffle(parent)
    selected = parent[: cfg.sample_size]
    # Order the survey sample by TIC for deterministic caching.
    selected.sort(key=lambda r: r["tic"])

    # Write the target table (selected + remaining parent for transparency).
    config.ensure_dirs()
    selected_tics = {r["tic"] for r in selected}
    with SAMPLE_PATH.open("w", newline="") as fh:
        fields = ["tic", "selected", "ra", "dec", "tmag_list", "tmag_header", "teff", "logg",
                  "radius_rsun", "crowdsap", "flfrcsap", "filename_s109", "filename_s108"]
        writer = csv.DictWriter(fh, fieldnames=fields)
        writer.writeheader()
        for r in sorted(parent, key=lambda x: x["tic"]):
            row = {k: r.get(k) for k in fields if k != "selected"}
            row["selected"] = int(r["tic"] in selected_tics)
            writer.writerow(row)

    summary = {
        "created_at": utc_now_iso(),
        "primary_sector": cfg.primary_sector,
        "companion_sector": cfg.companion_sector,
        "target_list_primary": len(primary["targets"]),
        "lc_files_primary": len(files_primary),
        "target_list_companion": len(companion["targets"]),
        "lc_files_companion": len(files_companion),
        "overlap_targets": len(overlap),
        "excluded_known_toi_hosts_present": len(overlap & toi_tids),
        "excluded_known_planet_hosts_present": len(overlap & planet_tics),
        "after_tmag_and_known_cuts": len(pre),
        "headers_fetched": sum(1 for t in pre if header_cache.get(str(t["tic"]))),
        "dwarf_parent_sample": len(parent),
        "selected_sample": len(selected),
        "selection_seed": cfg.selection_seed,
        "cuts": {
            "tmag_range": [cfg.tmag_min, cfg.tmag_max],
            "teff_range_k": [cfg.teff_min, cfg.teff_max],
            "logg_min": cfg.logg_min,
            "radius_rsun_range": [cfg.radius_min, cfg.radius_max],
        },
        "catalogues": cats["meta"],
    }
    _write_json(config.RESULTS_DIR / "selection_summary.json", summary)
    log.info("Parent FGK sample: %d; selected for survey: %d", len(parent), len(selected))
    return summary


def load_sample(only_selected: bool = True) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with SAMPLE_PATH.open(newline="") as fh:
        for row in csv.DictReader(fh):
            if only_selected and int(row["selected"]) != 1:
                continue
            rows.append({
                "tic": int(row["tic"]), "ra": float(row["ra"]), "dec": float(row["dec"]),
                "tmag_list": float(row["tmag_list"]),
                "tmag_header": float(row["tmag_header"]) if row.get("tmag_header") not in (None, "", "None") else None,
                "teff": float(row["teff"]), "logg": float(row["logg"]),
                "radius_rsun": float(row["radius_rsun"]),
                "filename_s109": row["filename_s109"], "filename_s108": row["filename_s108"],
            })
    return rows


# ---------------------------------------------------------------------------
# Stage 2: survey search
# ---------------------------------------------------------------------------

def _survey_one(args: tuple[dict[str, Any], dict[str, Any]]) -> dict[str, Any]:
    """Worker: search one target's primary-sector light curve."""
    target, cfg_dict = args
    cfg = config.SurveyConfig(**cfg_dict)
    tic = int(target["tic"])
    cache_file = SURVEY_CACHE / f"S{cfg.primary_sector:03d}" / f"tic_{tic}.json"
    if cache_file.exists():
        try:
            cached = _read_json(cache_file)
            if cached.get("status") == "ok":
                return cached
        except Exception:
            pass
    base = {
        "tic": tic, "sector": cfg.primary_sector, "filename": target["filename_s109"],
        "ra": target["ra"], "dec": target["dec"],
        "stellar": {"teff": target["teff"], "logg": target["logg"],
                    "radius_rsun": target["radius_rsun"],
                    "tmag": target["tmag_header"] if target.get("tmag_header") is not None else target["tmag_list"]},
    }
    try:
        lc = tess.download_lc(tic, cfg.primary_sector, target["filename_s109"])
        proc = tess.process_single_sector(lc, cfg)
        if proc is None:
            rec = {**base, "status": "error", "error": "too few clean cadences"}
        else:
            meta = proc["meta"]
            stellar = {
                "teff": meta.get("teff") or target["teff"],
                "logg": meta.get("logg") or target["logg"],
                "radius_rsun": meta.get("radius") or target["radius_rsun"],
                "tmag": meta.get("tessmag") or target.get("tmag_header") or target["tmag_list"],
            }
            bls = transit.find_bls_peaks(
                proc["time"], proc["flat"], cfg.pmin, cfg.pmax, cfg.durations,
                frequency_factor=cfg.frequency_factor, oversample=cfg.oversample,
                min_power=cfg.peak_min_snr, max_peaks=5, refine_top=1,
            )
            var = variability.variability_metrics(proc["time"], proc["flux"])
            rec = {
                **base, "stellar": stellar, "status": "ok",
                "n_raw": proc["n_raw"], "n_clean": proc["n_clean"],
                "baseline_days": proc["baseline_days"],
                "raw_scatter_ppm": proc["raw_scatter"] * 1e6,
                "flat_scatter_ppm": proc["flat_scatter"] * 1e6,
                "bls": {
                    "n_periods": bls["n_periods"], "sigma_ppm": (bls["sigma"] or 0) * 1e6,
                    "runtime_s": bls["runtime_s"],
                    "peaks": [p.as_dict() for p in bls["peaks"]],
                },
                "ls": var.get("ls"),
                "variability": {k: v for k, v in var.items() if k != "ls"},
            }
    except Exception as exc:
        rec = {**base, "status": "error", "error": f"{type(exc).__name__}: {exc}"}
        log.warning("Survey target TIC %d failed: %s", tic, rec["error"])
    try:
        cache_file.parent.mkdir(parents=True, exist_ok=True)
        cache_file.write_text(json.dumps(json_clean(rec), separators=(",", ":")))
    except Exception:
        pass
    return rec


def run_survey(
    cfg: config.SurveyConfig,
    limit: int | None = None,
    force: bool = False,
    workers: int | None = None,
) -> list[dict[str, Any]]:
    """Run the transit/variability search over the selected sample."""
    config.ensure_dirs()
    SURVEY_CACHE.mkdir(parents=True, exist_ok=True)
    sample = load_sample(only_selected=True)
    if limit:
        sample = sample[:limit]
    if force:
        for t in sample:
            f = SURVEY_CACHE / f"S{cfg.primary_sector:03d}" / f"tic_{t['tic']}.json"
            if f.exists():
                f.unlink()
    workers = workers or cfg.max_workers
    log.info("Survey: %d targets, %d worker(s), sector %d", len(sample), workers, cfg.primary_sector)
    args = [(t, cfg.as_dict()) for t in sample]
    records: list[dict[str, Any]] = []
    t_start = time.time()
    completed = 0
    if workers <= 1:
        for a in args:
            records.append(_survey_one(a))
            completed += 1
            if completed % 10 == 0:
                rate = (time.time() - t_start) / completed
                log.info("  %d/%d done (%.1f s/target, ETA %.0f s)", completed, len(args), rate, rate * (len(args) - completed))
    else:
        with ProcessPoolExecutor(max_workers=workers) as pool:
            futures = {pool.submit(_survey_one, a): a[0]["tic"] for a in args}
            for fut in as_completed(futures):
                try:
                    records.append(fut.result())
                except Exception as exc:
                    tic = futures[fut]
                    records.append({"tic": tic, "status": "error", "error": f"worker failure: {exc}"})
                    log.exception("Worker failure for TIC %s", tic)
                completed += 1
                if completed % 10 == 0 or completed == len(args):
                    rate = (time.time() - t_start) / max(completed, 1)
                    log.info("  %d/%d done (%.1f s/target, ETA %.0f s)", completed, len(args), rate, rate * (len(args) - completed))
    records.sort(key=lambda r: int(r.get("tic") or 0))
    _write_json(RAW_PATH, records)
    return records


def survey_stats(records: list[dict[str, Any]], cfg: config.SurveyConfig) -> dict[str, Any]:
    ok = [r for r in records if r.get("status") == "ok"]
    err = [r for r in records if r.get("status") != "ok"]
    peaks = [r["bls"]["peaks"][0]["depth_snr"] for r in ok if r.get("bls", {}).get("peaks")]
    ls_strong = 0
    for r in ok:
        ls = r.get("ls") or {}
        if (ls.get("fap") is not None and ls["fap"] < 1e-6 and (ls.get("power") or 0) > 0.1
                and (ls.get("amplitude_ppm") or 0) > 1200):
            ls_strong += 1
    ls_strong_power = ls_strong
    bls_followup = sum(
        1 for r in ok
        if ((r.get("bls") or {}).get("peaks") or [{}])[0].get("depth_snr") is not None
        and r["bls"]["peaks"][0]["depth_snr"] >= cfg.followup_min_snr
    )
    flagged = 0
    for r in ok:
        pk = (r.get("bls") or {}).get("peaks") or []
        ls = r.get("ls") or {}
        if (pk and pk[0]["depth_snr"] >= cfg.followup_min_snr) or (
            ls.get("fap") is not None and ls["fap"] < 1e-6 and (ls.get("power") or 0) > 0.1
            and (ls.get("amplitude_ppm") or 0) > 1200
        ):
            flagged += 1
    arr = np.array([p for p in peaks if p is not None], dtype=float)
    return {
        "n_targets": len(records), "n_ok": len(ok), "n_failed": len(err),
        "n_with_bls_peak_ge_threshold": int(np.sum(arr >= cfg.detection_snr)) if arr.size else 0,
        "n_with_bls_peak_ge_followup": int(bls_followup),
        "n_with_ls_strong": ls_strong,
        "n_with_ls_strong_power": int(ls_strong_power),
        "n_flagged_for_followup": flagged,
        "max_bls_snr": float(arr.max()) if arr.size else None,
        "median_bls_snr": float(np.median(arr)) if arr.size else None,
        "median_clean_cadences": float(np.median([r.get("n_clean") or 0 for r in ok])) if ok else None,
        "median_raw_scatter_ppm": float(np.median([r.get("raw_scatter_ppm") or 0 for r in ok])) if ok else None,
        "median_flat_scatter_ppm": float(np.median([r.get("flat_scatter_ppm") or 0 for r in ok])) if ok else None,
        "errors": [{"tic": r.get("tic"), "error": r.get("error")} for r in err][:20],
    }


# ---------------------------------------------------------------------------
# Stage 3: follow-up vetting
# ---------------------------------------------------------------------------

def select_followup(records: list[dict[str, Any]], cfg: config.SurveyConfig, max_variability: int = 40) -> list[dict[str, Any]]:
    """Pick targets with a promising transit signal or strong periodic variability."""
    selected: dict[int, dict[str, Any]] = {}
    for r in records:
        if r.get("status") != "ok":
            continue
        peaks = (r.get("bls") or {}).get("peaks") or []
        if peaks and peaks[0]["depth_snr"] >= cfg.followup_min_snr:
            selected[int(r["tic"])] = {"tic": int(r["tic"]), "reason": "bls", "survey_snr": peaks[0]["depth_snr"]}
    var_pool = []
    for r in records:
        if r.get("status") != "ok" or int(r["tic"]) in selected:
            continue
        ls = r.get("ls") or {}
        if (ls.get("fap") is not None and ls["fap"] < 1e-6 and (ls.get("power") or 0) > 0.1
                and (ls.get("amplitude_ppm") or 0) > 1200):
            var_pool.append((ls.get("amplitude_ppm") or 0, int(r["tic"]), ls.get("period")))
    var_pool.sort(reverse=True)
    for amp, tic, period in var_pool[:max_variability]:
        selected[tic] = {"tic": tic, "reason": "variability", "ls_period": period, "ls_amplitude_ppm": amp}
    return sorted(selected.values(), key=lambda s: s["tic"])


def _vet_one(
    task: dict[str, Any],
    cfg: config.SurveyConfig,
    catalog_index: catalog.CatalogIndex,
    force: bool = False,
) -> dict[str, Any]:
    """Follow up one flagged target across both TESS sectors and catalogues."""
    tic = int(task["tic"])
    cache_file = VET_CACHE / f"tic_{tic}.json"
    if cache_file.exists() and not force:
        try:
            cached = _read_json(cache_file)
            if cached.get("status") == "ok":
                return cached
        except Exception:
            pass
    sample_map = {int(t["tic"]): t for t in load_sample(only_selected=True)}
    tgt = sample_map.get(tic)
    base: dict[str, Any] = {
        "tic": tic, "ra": tgt.get("ra") if tgt else None, "dec": tgt.get("dec") if tgt else None,
        "survey_snr": float(task.get("survey_snr") or 0.0), "survey_reason": task.get("reason"),
    }
    if tgt is None:
        return {**base, "status": "error", "error": "target not in survey sample"}

    def _save(rec: dict[str, Any]) -> dict[str, Any]:
        try:
            cache_file.parent.mkdir(parents=True, exist_ok=True)
            cache_file.write_text(json.dumps(json_clean(rec), separators=(",", ":")))
        except Exception:
            pass
        return rec

    try:
        sectors = [cfg.companion_sector, cfg.primary_sector]
        got = tess.get_tic_lightcurves(tic, cfg, sectors=sectors, max_sectors=2)
        processed = got["processed"]
        if not processed:
            return _save({**base, "status": "error",
                          "error": "no usable light curves: " + "; ".join(got["errors"])})
        stitched = tess.stitch_sectors(processed)
        t = stitched["time"]
        flux = stitched["flux"]
        sector_arr = stitched["sector"]
        resid_ppm = stitched["resid"] * 1e6
        baseline = stitched["baseline_days"]
        stellar = {
            "ra": target_ra(tgt), "dec": target_dec(tgt),
            "tmag": target_tmag(tgt), "teff": target_teff(tgt),
            "logg": target_logg(tgt), "radius_rsun": target_radius(tgt),
            "parallax_mas": target_plx(tgt),
        }
        pmax = min(cfg.pmax_followup, baseline / 2.05)
        bls = transit.find_bls_peaks(
            t, flux, cfg.pmin, pmax, cfg.followup_durations,
            frequency_factor=cfg.followup_frequency_factor, oversample=cfg.oversample,
            min_power=cfg.peak_min_snr, max_peaks=5, refine_top=2,
        )
        peaks = bls["peaks"]

        # Evaluate the strongest combined peaks plus the single-sector peak and
        # the 2P/P harmonics of the best peak (a period-alias safety net).
        eval_peaks: list[transit.BlsPeak] = []
        if peaks:
            eval_peaks.extend(peaks[:3])
            top = peaks[0]
            for mult in (2.0, 0.5):
                p2 = top.period * mult
                if cfg.pmin <= p2 <= pmax * 1.15:
                    eval_peaks.append(transit.BlsPeak(
                        period=p2, t0=top.t0, duration=top.duration,
                        depth=top.depth, depth_snr=top.depth_snr, power=top.power,
                    ))
        for sp in (task.get("survey_peaks") or [])[:1]:
            try:
                eval_peaks.append(transit.BlsPeak(**sp))
            except TypeError:
                pass
        uniq_peaks: list[transit.BlsPeak] = []
        for pk in eval_peaks:
            if all(abs(pk.period - u.period) / u.period > 0.015 for u in uniq_peaks):
                uniq_peaks.append(pk)

        vetted: list[dict[str, Any]] = []
        for pk in uniq_peaks:
            vet = transit.vet_transit_signal(
                t, flux, pk.period, pk.t0, pk.duration, pk.depth,
                stellar=stellar, sector=sector_arr,
                cent1=stitched["cent1"], cent2=stitched["cent2"],
                sigma=bls.get("sigma"),
            )
            vetted.append({"peak": pk.as_dict(), "vet": vet})

        if vetted:
            primary_idx = int(np.argmax([v["peak"]["depth_snr"] for v in vetted]))
            primary = vetted[primary_idx]
            peak_dict = dict(primary["peak"])
            vet = primary["vet"]
        else:
            primary_idx = -1
            primary = None
            peak_dict = {"period": None, "t0": None, "duration": None, "depth": 0.0,
                         "depth_snr": 0.0, "power": 0.0}
            vet = {"events": {"n_transits": 0}}

        known = followup.merge_known_checks(
            tic, stellar["ra"], stellar["dec"], catalog_index, tmag=stellar["tmag"],
        )
        neighbours = known.get("gaia_neighbors") or {}
        target_gaia = neighbours.get("target") or {}
        gaia_id = target_gaia.get("source_id")
        gaia_var = followup.gaia_variability_for_target(
            stellar["ra"], stellar["dec"], gaia_id=gaia_id,
        )
        sectors_used = stitched["sectors"]

        cls = classify.classify_candidate(
            tic, stellar, peak_dict, vet, known, gaia_var, sectors_used, cfg, ls=task.get("ls"),
        )
        vcls = None
        if cls["label"] not in ("planet_candidate", "eclipsing_binary_candidate", "known_object", "reported_candidate"):
            vcls = classify.classify_variability(tic, task.get("ls"), known, gaia_var, cfg)

        label, confidence, reason, flags = cls["label"], cls["confidence"], cls["reason"], cls["flags"]
        signal, rp = cls["signal"], cls["planet_if_on_target"]
        # Priority: a significant transit label (including single-transit hard
        # flags) wins. Otherwise strong periodic variability makes the star a
        # variable candidate instead of a weak signal.
        if vcls is not None and label == "weak_signal":
            label, confidence, reason, flags = vcls["label"], vcls["confidence"], vcls["reason"], vcls["flags"]
            signal, rp = vcls["signal"], vcls["planet_if_on_target"]
        is_variable = label == "variable_candidate"

        lc_export = None
        if primary is not None and not is_variable and peak_dict.get("period"):
            try:
                lc_export = transit.phase_export(t, resid_ppm, peak_dict["period"], peak_dict["t0"],
                                                 peak_dict["duration"])
            except Exception:
                lc_export = None

        # Measured depth and significance at every other evaluated ephemeris
        # (follow-up BLS peaks and the P/2, 2P harmonics).
        alternates = []
        for j, v in enumerate(vetted):
            if j == primary_idx:
                continue
            ev = v["vet"].get("events") or {}
            md, me = ev.get("mean_depth"), ev.get("mean_depth_err")
            alternates.append({
                "period_days": v["peak"]["period"],
                "snr": (md / me) if (md is not None and me) else None,
                "depth_ppm": (md * 1e6) if md is not None else None,
                "n_transits": ev.get("n_transits"),
                "odd_even_sigma": ev.get("odd_even_sigma"),
                "secondary_snr_half": (v["vet"].get("secondary") or {}).get("snr_half"),
                "ingress_frac": (v["vet"].get("shape") or {}).get("ingress_frac"),
            })

        log.info("Follow-up TIC %d: %s (%s), P=%s d, SNR=%.1f, %d transits",
                 tic, label, confidence,
                 f"{peak_dict['period']:.4f}" if peak_dict.get("period") else "n/a",
                 float(peak_dict.get("depth_snr") or 0.0),
                 int((vet.get("events") or {}).get("n_transits") or 0))
        rec = {
            **base, "status": "ok",
            "label": label, "confidence": confidence, "reason": reason, "flags": flags,
            "signal": signal,
            "shape": vet.get("shape") if (primary and not is_variable) else None,
            "secondary": vet.get("secondary") if (primary and not is_variable) else None,
            "centroid": vet.get("centroid") if (primary and not is_variable) else None,
            "keplerian": vet.get("keplerian") if (primary and not is_variable) else None,
            "planet_if_on_target": rp,
            "known": known,
            "gaia_variability": gaia_var,
            "stellar": stellar,
            "sectors_used": sectors_used,
            "per_sector_lightcurves": stitched["per_sector"],
            "baseline_days": baseline,
            "n_points": stitched["n_points"],
            "bls": {"n_periods": bls["n_periods"], "sigma_ppm": (bls.get("sigma") or 0) * 1e6,
                    "peaks": [p.as_dict() for p in peaks]},
            "alternates": alternates,
            "variability": task.get("variability"),
            "ls": task.get("ls"),
            "variability_candidate": vcls,
            "lightcurve": lc_export,
            "data_sources": [
                f"TESS SPOC 2-minute PDCSAP light curves, sectors {', '.join(str(s) for s in sectors_used)} (MAST)",
                "NASA Exoplanet Archive TOI and pscomppars tables",
                "Gaia DR3 via VizieR (I/355/gaiadr3 neighbours; I/358 variability and eclipsing binaries; ESA TAP fallback)",
                "AAVSO VSX and ASAS-SN variable-star catalogues via VizieR (CfA mirror)",
                "ExoFOP-TESS target pages",
            ],
        }
        return _save(rec)
    except Exception as exc:
        log.exception("Follow-up failed for TIC %d", tic)
        return _save({**base, "status": "error", "error": f"{type(exc).__name__}: {exc}",
                      "traceback": traceback.format_exc()[-1500:]})


# Small accessors keep the worker robust when optional fields are missing.
def target_ra(t: dict[str, Any]) -> float:
    return float(t["ra"])


def target_dec(t: dict[str, Any]) -> float:
    return float(t["dec"])


def target_tmag(t: dict[str, Any]) -> float | None:
    return t.get("tmag_header") if t.get("tmag_header") is not None else t.get("tmag_list")


def target_teff(t: dict[str, Any]) -> float:
    return float(t["teff"])


def target_logg(t: dict[str, Any]) -> float:
    return float(t["logg"])


def target_radius(t: dict[str, Any]) -> float:
    return float(t["radius_rsun"])


def target_plx(t: dict[str, Any]) -> float | None:
    return t.get("parallax_mas")


def vet_followup(
    cfg: config.SurveyConfig,
    records: list[dict[str, Any]],
    limit: int | None = None,
    force: bool = False,
    workers: int | None = None,
) -> list[dict[str, Any]]:
    """Vet all flagged targets (threads; network-bound catalogue checks)."""
    config.ensure_dirs()
    VET_CACHE.mkdir(parents=True, exist_ok=True)
    cats = catalog.fetch_catalogs()
    index = catalog.CatalogIndex(cats["toi"], cats["planets"])
    tasks = select_followup(records, cfg)
    by_tic = {int(r["tic"]): r for r in records if r.get("status") == "ok"}
    for task in tasks:
        r = by_tic.get(int(task["tic"]))
        if r:
            task["ls"] = r.get("ls")
            task["variability"] = r.get("variability")
            task["survey_peaks"] = (r.get("bls") or {}).get("peaks") or []
    if limit:
        tasks = tasks[:limit]
    log.info("Follow-up: %d targets flagged", len(tasks))
    results: list[dict[str, Any]] = []
    workers = workers or cfg.max_vet_workers
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(_vet_one, task, cfg, index, force): task["tic"] for task in tasks}
        done = 0
        for fut in as_completed(futures):
            try:
                results.append(fut.result())
            except Exception as exc:
                results.append({"tic": futures[fut], "status": "error", "error": str(exc)})
            done += 1
            if done % 5 == 0 or done == len(tasks):
                log.info("  follow-up %d/%d done in %.0f s", done, len(tasks), time.time() - t0)
    results.sort(key=classify.ranking_key)
    for i, rec in enumerate(results, start=1):
        rec["id"] = f"OSO-{i:03d}"
    _write_json(config.RESULTS_DIR / "vetted_raw.json", results)
    if limit is None:
        # The 54-day backup has one owner: a full vetting run refreshes it, so
        # `oso extend` always starts from a 54-day baseline.
        _write_json(config.RESULTS_DIR / "vetted_54d.json", results)
    return results


# ---------------------------------------------------------------------------
# Stage 4/5 helpers
# ---------------------------------------------------------------------------

def build_and_write_report(cfg: config.SurveyConfig) -> dict[str, Any]:
    selection = _read_json(config.RESULTS_DIR / "selection_summary.json") if (config.RESULTS_DIR / "selection_summary.json").exists() else {}
    records = _read_json(RAW_PATH) if RAW_PATH.exists() else []
    vetted = _read_json(config.RESULTS_DIR / "vetted_raw.json") if (config.RESULTS_DIR / "vetted_raw.json").exists() else []
    validation = _read_json(config.RESULTS_DIR / "validation.json") if (config.RESULTS_DIR / "validation.json").exists() else None
    stats = survey_stats(records, cfg)
    cats = catalog.fetch_catalogs()
    summary = report.write_report(cfg, selection, records, stats, vetted, validation, cats)
    return summary
