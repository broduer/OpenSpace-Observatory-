"""Transparent rule-based classification of transit and variability signals.

The classifier never confirms a planet. It separates plausible planet
candidates from eclipsing-binary, blend, known-object, and low-significance
cases using explicit, recorded thresholds. Every label carries the list of
flags that produced it.
"""

from __future__ import annotations

import math
from typing import Any

from . import config

REARTH_PER_RSUN = 109.076
RJUP_PER_REARTH = 0.08921  # 1 R_earth = 0.08921 R_jup

KNOWN_EB_TYPES = ("EA", "EB", "EW", "EL", "ELL", "ECL", "DSCUT", "RS")

# Canonical result ordering: label groups first, then confidence, then SNR.
LABEL_ORDER = {
    "planet_candidate": 0, "eclipsing_binary_candidate": 1, "reported_candidate": 2,
    "variable_candidate": 3, "blend_candidate": 4, "inconsistent_signal": 5,
    "known_object": 6, "weak_signal": 7,
}
CONF_ORDER = {"strong": 0, "moderate": 1, "low": 2, "reported": 3, "known": 4, "none": 5}


def ranking_key(rec: dict[str, Any]) -> tuple[int, int, float]:
    """Sort key for reports: planet candidates first, then confidence, then SNR."""
    return (LABEL_ORDER.get(rec.get("label", "weak_signal"), 9),
            CONF_ORDER.get(rec.get("confidence", "none"), 9),
            -(rec.get("signal", {}).get("snr") or 0))


def implied_radius(depth: float | None, radius_rsun: float | None) -> dict[str, float | None]:
    """Planet radius implied by a transit depth if the signal is on the target.

    Assumes the TIC stellar radius and no unmodeled dilution. PDCSAP fluxes
    are already crowding-corrected by the SPOC pipeline.
    """
    if depth is None or radius_rsun is None or depth <= 0 or radius_rsun <= 0:
        return {"radius_rearth": None, "radius_rjup": None}
    rearth = radius_rsun * math.sqrt(depth) * REARTH_PER_RSUN
    return {"radius_rearth": rearth, "radius_rjup": rearth * RJUP_PER_REARTH}


def _is_eb_type(text: str | None) -> bool:
    if not text:
        return False
    up = text.upper()
    return any(up.startswith(t) for t in KNOWN_EB_TYPES)


def _same_star_matches(rows: list[dict[str, Any]], radius: float = 8.0) -> list[dict[str, Any]]:
    return [r for r in rows if r.get("separation_arcsec") is not None and r["separation_arcsec"] <= radius]


EB_REASON_LABELS = {
    "deep_transit": "deep transit",
    "large_implied_radius": "large implied radius",
    "secondary_eclipse": "secondary eclipse",
    "secondary_eclipse_offphase": "off-phase secondary eclipse",
    "odd_even_mismatch": "odd/even depth mismatch",
    "v_shaped": "V-shaped eclipse",
}
EB_INCONSISTENT_SENTENCE = (" Confidence is capped at low because the signal's depth or shape is not "
                            "consistent across epochs or sectors.")


def coherence_postprocess(flags: list[dict[str, Any]], label: str, confidence: str,
                          reason: str, n_transits: int | None) -> tuple[str, str, str]:
    """Coherence rules shared by fresh classifications and unchanged records.

    Odd/even can only be independent binary evidence when the signal is coherent
    across sectors and not dominated by out-of-transit modulation. Binary
    confidence is capped at low when the depth or shape is inconsistent.
    """
    hard_now = {f["code"] for f in flags if f["severity"] == "hard"}
    warn_now = {f["code"] for f in flags if f["severity"] == "warning"}
    if "odd_even_mismatch" in hard_now and (
        "sector_inconsistent" in hard_now or "phase_curve_modulation" in warn_now
    ):
        for f in flags:
            if f["code"] == "odd_even_mismatch" and f["severity"] == "hard":
                f["severity"] = "warning"
                f["detail"] += ("; treated as a warning because the signal is not coherent across sectors "
                                "or shows out-of-transit modulation")
        hard_now.discard("odd_even_mismatch")
    if label != "eclipsing_binary_candidate":
        return label, confidence, reason
    eb_text = [txt for code, txt in EB_REASON_LABELS.items() if code in hard_now]
    if not eb_text:
        # No independent binary evidence remains once the odd/even split is
        # downgraded: stay conservative instead of claiming a binary label.
        return ("inconsistent_signal", "low",
                "The eclipsing-binary evidence was an odd/even mismatch that is not independent "
                "because the signal is incoherent across sectors or shows out-of-transit modulation; "
                "treated as an inconsistent signal.")
    eb_inconsistent = bool(hard_now & {"inconsistent_transit_depths", "sector_inconsistent",
                                       "not_transit_shaped"})
    if eb_inconsistent and confidence in ("strong", "moderate"):
        confidence = "low"
    reason = "Eclipsing-binary indicators: " + "; ".join(sorted(eb_text)) + "."
    if n_transits is not None and n_transits < 2:
        reason += " Confidence is capped at low because only one transit was observed."
    elif eb_inconsistent:
        reason += EB_INCONSISTENT_SENTENCE
    return label, confidence, reason


def _nearby_matches(rows: list[dict[str, Any]], r_inner: float = 8.0, r_outer: float = 25.0) -> list[dict[str, Any]]:
    return [r for r in rows if r.get("separation_arcsec") is not None and r_inner < r["separation_arcsec"] <= r_outer]


def _gaia_variable_summary(gaia_var: dict[str, Any] | None) -> dict[str, Any] | None:
    if not gaia_var:
        return None
    classes = gaia_var.get("classes") or []
    best = classes[0] if classes else None
    best_class = (best or {}).get("class") or ""
    score = (best or {}).get("score")
    # VizieR's copy of the Gaia classifier table has no score column; a named,
    # non-UNCLASSIFIED class is accepted when no score is available.
    significant = bool(best_class) and "UNCLASSIFIED" not in best_class.upper() and (score is None or score >= 0.5)
    eb = bool(gaia_var.get("eclipsing_binary")) or (_is_eb_type(best_class) and significant)
    return {
        "eclipsing_binary": eb,
        "variable": bool(significant or eb),
        "best_class": best_class or None,
        "best_score": score if best_class else None,
        "all_classes": classes[:4],
    }


def _summarize_known(tic: int, known: dict[str, Any], gaia_var: dict[str, Any] | None) -> dict[str, Any]:
    target = known.get("target") or {}
    coords = known.get("coordinate_matches") or {"toi": [], "planets": []}
    vsx = known.get("vsx") or []
    asassn = known.get("asassn") or []
    asassn_same = [r for r in asassn if r.get("tic_match") or (r.get("separation_arcsec") is not None and r["separation_arcsec"] <= 8.0)]
    vsx_same = _same_star_matches(vsx, 8.0)
    nearby = {
        "toi": [r for r in coords.get("toi", []) if str(r.get("tid")) != str(tic)],
        "planets": [r for r in coords.get("planets", []) if str(r.get("tic")) != str(tic)],
    }
    return {
        "target_is_toi": bool(target.get("is_toi_host")),
        "target_is_planet": bool(target.get("is_planet_host")),
        "toi_list": target.get("toi", []),
        "planet_list": target.get("planets", []),
        "vsx_same": vsx_same,
        "vsx_nearby": _nearby_matches(vsx, 8.0, 25.0),
        "asassn_same": asassn_same,
        "asassn_nearby": _nearby_matches(asassn, 8.0, 25.0),
        "nearby_toi": nearby["toi"],
        "nearby_planets": nearby["planets"],
        "gaia_var": _gaia_variable_summary(gaia_var),
        "gaia_neighbors": known.get("gaia_neighbors"),
        "exofop": known.get("exofop"),
    }


def classify_candidate(
    tic: int,
    stellar: dict[str, Any],
    peak: dict[str, Any],
    vet: dict[str, Any],
    known: dict[str, Any],
    gaia_var: dict[str, Any] | None,
    sectors_used: list[int],
    cfg: config.SurveyConfig,
    ls: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Classify one transit signal and return label, confidence, and flags."""
    flags: list[dict[str, str]] = []

    def add(code: str, severity: str, detail: str) -> None:
        flags.append({"code": code, "severity": severity, "detail": detail})

    events = vet.get("events") or {}
    secondary = vet.get("secondary") or {}
    modulation = vet.get("modulation") or {}
    shape = vet.get("shape") or {}
    centroid = vet.get("centroid") or {}
    kepler = vet.get("keplerian") or {}

    snr = float(peak.get("depth_snr") or 0.0)
    bls_depth = float(peak.get("depth") or 0.0)
    mean_depth = events.get("mean_depth")
    depth = float(mean_depth) if mean_depth is not None and mean_depth > 0 else bls_depth
    n_transits = int(events.get("n_transits") or 0)
    radius_rsun = stellar.get("radius_rsun")
    rp = implied_radius(depth, radius_rsun)

    k = _summarize_known(tic, known, gaia_var)
    exofop = k.get("exofop") or {}
    gaia_var_sum = k.get("gaia_var") or {}
    neighbors = k.get("gaia_neighbors") or {}

    # ---- Known-object checks ------------------------------------------------
    if k["target_is_toi"]:
        toi_names = ", ".join(str(t.get("toi")) for t in k["toi_list"][:4])
        add("known_toi", "hard", f"TIC {tic} is a known TOI host (TOI {toi_names})")
    if k["target_is_planet"]:
        names = ", ".join(str(p.get("pl_name")) for p in k["planet_list"][:4])
        add("known_planet", "hard", f"TIC {tic} hosts confirmed planet(s): {names}")
    if exofop.get("has_any"):
        add("exofop_listed", "warning",
            f"ExoFOP-TESS lists TOIs={exofop.get('tois')}, CTOIs={exofop.get('ctois')}, "
            f"planet params={exofop.get('planets')}")
    for row in k["nearby_toi"][:2]:
        add("nearby_toi", "warning",
            f"TOI {row.get('toi')} lies {row.get('separation_arcsec')} arcsec from the target")
    for row in k["nearby_planets"][:2]:
        add("nearby_planet", "warning",
            f"{row.get('pl_name')} lies {row.get('separation_arcsec')} arcsec from the target")

    vsx_same, vsx_near = k["vsx_same"], k["vsx_nearby"]
    as_same, as_near = k["asassn_same"], k["asassn_nearby"]
    if vsx_same:
        names = ", ".join(f"{r['name']} ({r['type']})" for r in vsx_same[:3])
        add("known_vsx", "hard", f"AAVSO VSX match within 8 arcsec: {names}")
    if as_same:
        names = ", ".join(f"{r['name']} ({r['type']})" for r in as_same[:3])
        add("known_asassn", "hard", f"ASAS-SN variable within 8 arcsec or same TIC: {names}")
    if vsx_near:
        names = ", ".join(f"{r['name']} at {r['separation_arcsec']:.1f}\"" for r in vsx_near[:2])
        add("vsx_neighbor", "warning", f"VSX variable near the TESS aperture: {names}")
    if as_near:
        names = ", ".join(f"{r['name']} at {r['separation_arcsec']:.1f}\"" for r in as_near[:2])
        add("asassn_neighbor", "warning", f"ASAS-SN variable near the TESS aperture: {names}")
    if gaia_var_sum.get("eclipsing_binary"):
        add("known_gaia_eb", "hard",
            f"Gaia DR3 classifies the source as an eclipsing/variable star ({gaia_var_sum.get('best_class')})")
    elif gaia_var_sum.get("variable"):
        g_score = gaia_var_sum.get("best_score")
        score_txt = f", score {g_score:.2f}" if isinstance(g_score, (int, float)) else ""
        add("known_gaia_variable", "hard",
            f"Gaia DR3 variable ({gaia_var_sum.get('best_class')}{score_txt})")

    known_variable = any(f["code"] in ("known_vsx", "known_asassn", "known_gaia_variable", "known_gaia_eb") for f in flags)

    # ---- Detection strength -------------------------------------------------
    if snr < cfg.detection_snr:
        add("low_snr", "warning", f"BLS depth SNR {snr:.1f} is below the {cfg.detection_snr} detection threshold")
    if n_transits < 2:
        add("few_transits", "warning", f"Only {n_transits} transit(s) have usable data")
    elif n_transits == 2:
        add("two_transits", "warning",
            "Only two transits were observed; the period may be an alias and depth consistency cannot be checked")

    # ---- Eclipsing-binary diagnostics --------------------------------------
    eb_reasons: list[str] = []
    if depth > cfg.max_planet_depth:
        add("deep_transit", "hard",
            f"Depth {depth * 100:.2f}% exceeds the {cfg.max_planet_depth * 100:.0f}% planet-candidate limit")
        eb_reasons.append("deep transit")
    if rp["radius_rjup"] is not None and rp["radius_rjup"] > cfg.max_planet_radius_rjup:
        add("large_implied_radius", "hard",
            f"Implied radius {rp['radius_rjup']:.2f} R_jup exceeds {cfg.max_planet_radius_rjup} R_jup")
        eb_reasons.append("large implied radius")

    sec_half_snr = secondary.get("snr_half") or 0.0
    sec_half_depth = secondary.get("depth_half")
    sec_best_snr = secondary.get("snr") or 0.0
    sec_best_depth = secondary.get("depth")
    sec_hard = False
    if sec_half_depth is not None and depth > 0:
        ratio = sec_half_depth / depth
        if sec_half_snr > cfg.secondary_snr_max and ratio > cfg.secondary_ratio_max:
            add("secondary_eclipse", "hard",
                f"Secondary dip at phase 0.5: {sec_half_snr:.1f} sigma, depth ratio {ratio:.2f}")
            eb_reasons.append("secondary eclipse")
            sec_hard = True
    mod_ratio = modulation.get("ratio_to_depth")
    mod_snr = modulation.get("snr")
    if mod_ratio is not None and mod_snr is not None and mod_ratio > 0.25 and mod_snr > 5.0:
        # The folded curve varies smoothly outside transit by a large fraction
        # of the dip depth: phase curve, ellipsoidal variation, pulsation or
        # spots rather than a flat-baseline transit.
        add("phase_curve_modulation", "warning",
            f"Out-of-transit folded light curve varies by half-range "
            f"{modulation.get('half_range_ppm', 0):.0f} ppm ({mod_ratio * 100:.0f}% of the transit depth, "
            f"{mod_snr:.1f} sigma over binned phases); the folded curve is modulated outside transit "
            f"rather than having a flat baseline")
    if not sec_hard and sec_best_depth is not None and depth > 0:
        best_ratio = sec_best_depth / depth
        if sec_best_snr >= cfg.secondary_scan_snr_hard and best_ratio >= cfg.secondary_ratio_max:
            # A dip this deep (>= 5% of the transit) cannot come from a planet's
            # thermal emission in the TESS band, so it is hard EB evidence even
            # though the phase scan carries a look-elsewhere penalty.
            add("secondary_eclipse_offphase", "hard",
                f"Secondary-like dip at phase {secondary.get('phase')}: {sec_best_snr:.1f} sigma, "
                f"depth {1e6 * sec_best_depth:.0f} ppm ({best_ratio * 100:.0f}% of the transit depth); "
                f"too deep for a planet's TESS-band thermal emission")
            eb_reasons.append("off-phase secondary eclipse")
        elif sec_best_snr > 5.0 and best_ratio > 0.15:
            # Dimmer off-phase dips are a look-elsewhere statistic, so they stay a warning.
            add("secondary_eclipse_scan", "warning",
                f"Deepest off-primary dip {sec_best_snr:.1f} sigma at phase {secondary.get('phase')} "
                f"(depth ratio {best_ratio:.2f}; phase-scan look-elsewhere)")

    oe_sigma = events.get("odd_even_sigma")
    oe_frac = events.get("odd_even_fraction")
    if oe_sigma is not None and oe_frac is not None:
        if oe_sigma > cfg.odd_even_sigma_max and oe_frac > cfg.odd_even_frac_max:
            add("odd_even_mismatch", "hard",
                f"Odd/even depth difference {oe_sigma:.1f} sigma ({oe_frac * 100:.0f}% of the mean depth)")
            eb_reasons.append("odd/even depth mismatch")
    ingress = shape.get("ingress_frac")
    if ingress is not None:
        if ingress > cfg.ingress_frac_max:
            if depth > 0.003:
                add("v_shaped", "hard",
                    f"Trapezoid fit is V-shaped (ingress fraction {ingress:.2f} > {cfg.ingress_frac_max})")
                eb_reasons.append("V-shaped eclipse")
            else:
                add("v_shaped_mild", "warning",
                    f"Trapezoid fit is mildly V-shaped (ingress fraction {ingress:.2f})")

    shape_depth = shape.get("depth")
    shape_depth_ratio = None
    if shape_depth is not None and depth > 0:
        shape_depth_ratio = float(shape_depth / depth)
        if shape.get("ok") and shape_depth_ratio < 0.3:
            add("not_transit_shaped", "hard",
                f"Trapezoid fit depth ({shape_depth * 1e6:.0f} ppm) is below 30% of the local event "
                f"depth ({depth * 1e6:.0f} ppm); the signal is not a localized transit-shaped dip")

    chi2_red = events.get("depth_chi2_red")
    rms_fraction = events.get("depth_rms_fraction")
    if chi2_red is not None and n_transits >= 3:
        # With long baselines (hundreds of transits) tiny fractional depth
        # changes give a large chi2, so the hard flag also needs a large
        # fractional scatter (> 25% of the mean depth).
        if chi2_red > 5.0 and (rms_fraction is None or rms_fraction > 0.25):
            frac_txt = f", RMS scatter {rms_fraction * 100:.0f}% of the mean" if rms_fraction is not None else ""
            add("inconsistent_transit_depths", "hard",
                f"Transit depths vary between epochs (reduced chi2 {chi2_red:.1f}{frac_txt})")
        elif chi2_red > 3.0:
            add("depth_scatter", "warning", f"Transit depths vary moderately (reduced chi2 {chi2_red:.1f})")

    # ---- Blend / contamination diagnostics ---------------------------------
    centroid_sig = centroid.get("significance")
    centroid_mag = None
    if centroid:
        centroid_mag = math.hypot(centroid.get("dx") or 0.0, centroid.get("dy") or 0.0)
    if centroid_sig is not None and centroid_sig > cfg.centroid_sigma_max and (centroid_mag or 0.0) > 0.02:
        add("centroid_shift", "hard",
            f"Photocenter shifts during transit by {centroid_mag:.3f} px ({centroid_sig:.1f} sigma)")
    elif centroid_sig is not None and centroid_sig > cfg.centroid_sigma_max:
        add("centroid_high_sigma", "warning",
            f"Centroid-shift significance is {centroid_sig:.1f} sigma, but the fitted offset is only "
            f"{(centroid_mag or 0.0) * 1000:.2f} millipixels (< 0.02 px); a mild blend warning, not a blend flag")
    if neighbors.get("close_neighbor_risk"):
        add("close_bright_neighbor", "hard",
            f"Bright Gaia neighbour inside the aperture: {neighbors.get('risk_reason')}")
    crowding = neighbors.get("crowding_ratio_21")
    if crowding is not None and crowding > 0.2:
        add("crowded_aperture", "warning",
            f"Gaia neighbours contribute ~{crowding * 100:.0f}% of the target's G-band flux within 21 arcsec")
    ruwe = ((neighbors.get("target") or {}).get("ruwe"))
    if ruwe is not None and ruwe > 1.4:
        add("high_ruwe", "warning", f"Gaia RUWE = {ruwe:.2f} (>1.4) suggests an unresolved companion")

    # ---- Multi-sector consistency ------------------------------------------
    per_sector = events.get("per_sector") or {}
    if len(per_sector) >= 2:
        vals = [(float(v["depth"]), float(v["depth_err"]), s) for s, v in per_sector.items()
                if v.get("depth") is not None and v.get("depth_err")]
        vals = [v for v in vals if v[1] > 0]
        if len(vals) >= 2:
            dmax = max(vals, key=lambda x: x[0])
            dmin = min(vals, key=lambda x: x[0])
            diff_sig = (dmax[0] - dmin[0]) / math.sqrt(dmax[1] ** 2 + dmin[1] ** 2)
            frac = (dmax[0] - dmin[0]) / max(depth, 1e-9)
            if diff_sig > 3.0 and frac > 0.3:
                add("sector_inconsistent", "hard",
                    f"Transit depth differs between sectors {dmax[2]} and {dmin[2]} "
                    f"({dmax[0] * 1e6:.0f} vs {dmin[0] * 1e6:.0f} ppm, {diff_sig:.1f} sigma)")

    # ---- Periodicity / context warnings ------------------------------------
    dur_ratio = kepler.get("duration_ratio")
    if dur_ratio is not None and (dur_ratio > 3.0 or dur_ratio < 0.25):
        add("duration_anomaly", "warning",
            f"Observed duration is {dur_ratio:.2f}x the circular-orbit expectation from TIC parameters")
    if len(set(sectors_used)) < 2:
        add("single_sector", "warning",
            f"Signal is measured in only one sector ({sectors_used[0] if sectors_used else 'unknown'})")
    if 0 < snr < cfg.moderate_snr:
        add("marginal_snr", "warning", f"BLS depth SNR {snr:.1f} is below the moderate threshold {cfg.moderate_snr}")
    if rp["radius_rearth"] is not None and rp["radius_rearth"] < 0.3:
        add("implausibly_small", "warning",
            f"Implied radius {rp['radius_rearth']:.2f} R_earth is below 0.3 R_earth")

    # ExoFOP entries that are not in the archive snapshot are still treated as
    # already known/reported, so they cannot be called new discoveries.
    exofop_tois = exofop.get("tois") or 0
    exofop_ctois = exofop.get("ctois") or 0
    exofop_planets = exofop.get("planets") or 0

    # ---- Decide the label ---------------------------------------------------
    hard_codes = {f["code"] for f in flags if f["severity"] == "hard"}
    warning_codes = {f["code"] for f in flags if f["severity"] == "warning"}
    # Odd/even is not independent evidence when the signal is incoherent; drop
    # it from the binary reasons before deciding the label.
    oe_downgraded = "odd_even_mismatch" in hard_codes and (
        "sector_inconsistent" in hard_codes or "phase_curve_modulation" in warning_codes)
    eb_eff = [r for r in eb_reasons if not (oe_downgraded and r == "odd/even depth mismatch")]
    confidence = "none"
    label = "weak_signal"
    reason = ""

    if k["target_is_toi"] or k["target_is_planet"] or exofop_tois > 0 or exofop_planets > 0:
        label = "known_object"
        confidence = "known"
        reason = "Target is already listed as a TOI, a confirmed planet host, or has planet parameters on ExoFOP-TESS."
    elif known_variable:
        label = "known_object"
        confidence = "known"
        reason = "Target matches a known variable/eclipsing star in VSX, ASAS-SN or Gaia DR3."
    elif exofop_ctois > 0:
        label = "reported_candidate"
        confidence = "reported"
        reason = f"ExoFOP-TESS already lists {exofop_ctois} community TOI(s) for this target, so it is not a new candidate."
    elif snr < cfg.detection_snr:
        label = "weak_signal"
        confidence = "none"
        reason = f"Signal does not reach the detection threshold (SNR {snr:.2f}, {n_transits} transit(s))."
    elif eb_eff or ("deep_transit" in hard_codes) or ("large_implied_radius" in hard_codes):
        label = "eclipsing_binary_candidate"
        if n_transits >= 2 and snr >= 15 and len(eb_eff) >= 2:
            confidence = "strong"
        elif n_transits >= 2 and snr >= 10:
            confidence = "moderate"
        else:
            confidence = "low"
        reason = "Eclipsing-binary indicators: " + "; ".join(sorted(set(eb_eff))) + "."
    elif "centroid_shift" in hard_codes or "close_bright_neighbor" in hard_codes:
        label = "blend_candidate"
        confidence = "low"
        reason = "Signal is likely offset or dominated by a nearby star."
    elif hard_codes & {"inconsistent_transit_depths", "sector_inconsistent", "not_transit_shaped"}:
        label = "inconsistent_signal"
        confidence = "low"
        reason = ("Signal is not a consistent, transit-shaped dip across epochs or sectors; "
                  "it may be stellar variability, a blend, or a systematic.")
    elif n_transits < 2:
        label = "weak_signal"
        confidence = "none"
        reason = (f"Only {n_transits} transit(s) were observed and no hard eclipsing-binary, blend or "
                  "inconsistency flag fired; a single dip cannot confirm a period.")
    else:
        label = "planet_candidate"
        clean_warnings = warning_codes - {"crowded_aperture", "high_ruwe", "duration_anomaly"}
        moderate_blockers = {"two_transits", "secondary_eclipse_scan", "vsx_neighbor", "asassn_neighbor",
                             "centroid_high_sigma", "phase_curve_modulation", "depth_scatter"}
        if snr >= cfg.strong_snr and n_transits >= 3 and len(set(sectors_used)) >= 2 and not clean_warnings:
            confidence = "strong"
        elif snr >= cfg.moderate_snr and n_transits >= 3 and not (warning_codes & moderate_blockers):
            confidence = "moderate"
        else:
            confidence = "low"
        reason = ("No hard vetting flag fired (transit-like, consistent, on-target within the tested limits); "
                  "confidence reflects the warnings listed.")

    label, confidence, reason = coherence_postprocess(flags, label, confidence, reason, n_transits)

    # Variability summary for context/plots.
    ls_summary = None
    if ls:
        ls_summary = {
            "period_days": ls.get("period"), "power": ls.get("power"),
            "fap": ls.get("fap"), "amplitude_ppm": ls.get("amplitude_ppm"),
        }

    return {
        "label": label,
        "confidence": confidence,
        "reason": reason,
        "flags": flags,
        "signal": {
            "period_days": float(peak.get("period")) if peak.get("period") is not None else None,
            "t0": float(peak.get("t0")) if peak.get("t0") is not None else None,
            "duration_hours": float(peak.get("duration")) * 24.0 if peak.get("duration") is not None else None,
            "bls_depth_ppm": bls_depth * 1e6 if bls_depth else None,
            "depth_ppm": depth * 1e6 if depth else None,
            "depth_err_ppm": (events.get("mean_depth_err") or 0.0) * 1e6 if events.get("mean_depth_err") else None,
            "snr": snr,
            "n_transits": n_transits,
            "n_odd": events.get("n_odd"), "n_even": events.get("n_even"),
            "odd_depth_ppm": events.get("odd_depth") * 1e6 if events.get("odd_depth") is not None else None,
            "even_depth_ppm": events.get("even_depth") * 1e6 if events.get("even_depth") is not None else None,
            "odd_even_sigma": events.get("odd_even_sigma"),
            "odd_even_fraction": events.get("odd_even_fraction"),
            "depth_chi2_red": events.get("depth_chi2_red"),
            "shape_depth_ratio": shape_depth_ratio,
        },
        "planet_if_on_target": rp,
        "known": k,
        "ls": ls_summary,
    }


def classify_variability(
    tic: int,
    ls: dict[str, Any] | None,
    known: dict[str, Any],
    gaia_var: dict[str, Any] | None,
    cfg: config.SurveyConfig,
    min_fap: float = 1e-6,
    min_amplitude_ppm: float = 1200.0,
) -> dict[str, Any] | None:
    """Return a variable-star candidate record, or None if not significant/known."""
    if not ls:
        return None
    k = _summarize_known(tic, known, gaia_var)
    fap = ls.get("fap")
    power = ls.get("power") or 0.0
    amp = ls.get("amplitude_ppm") or 0.0
    if fap is None or fap > min_fap or power < 0.1 or amp < min_amplitude_ppm:
        return None
    if k["target_is_toi"] or k["target_is_planet"] or k["vsx_same"] or k["asassn_same"]:
        return None
    gv = k.get("gaia_var") or {}
    if gv.get("eclipsing_binary") or gv.get("variable"):
        return None
    exofop = k.get("exofop") or {}
    flags = []
    if exofop.get("has_any"):
        flags.append({"code": "exofop_listed", "severity": "warning",
                      "detail": f"ExoFOP lists TOIs/CTOIs/planets for this target"})
    if k["vsx_nearby"] or k["asassn_nearby"]:
        flags.append({"code": "nearby_variable", "severity": "warning",
                      "detail": "A known variable star lies within 25 arcsec"})
    pmax = ls.get("pmax")
    if pmax and ls.get("period") and ls["period"] >= 0.98 * pmax:
        flags.append({"code": "period_at_boundary", "severity": "warning",
                      "detail": f"The periodogram peaks at the long-period search limit ({pmax:g} d); the true period may be longer"})
    return {
        "label": "variable_candidate",
        "confidence": "moderate" if (fap < 1e-9 and amp >= 3000.0 and not exofop.get("has_any")) else "low",
        "reason": (f"Coherent periodic variability at {ls.get('period'):.3f} d "
                   f"(LS power {power:.2f}, FAP {fap:.1e}, amplitude ~{amp:.0f} ppm)."),
        "flags": flags,
        "signal": {
            "period_days": ls.get("period"), "power": power, "fap": fap,
            "amplitude_ppm": amp, "snr": None, "n_transits": None, "depth_ppm": None,
        },
        "planet_if_on_target": {"radius_rearth": None, "radius_rjup": None},
        "known": k,
        "ls": {
            "period_days": ls.get("period"), "power": power, "fap": fap,
            "amplitude_ppm": amp,
        },
    }
