import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import {
  getAliasSearch,
  getCandidate,
  getCandidateIds,
  getCandidatePayload,
  getDossiers,
  getEvidencePacket,
  getLongSearch,
  getPixelCandidate,
  getReviewQueue,
  getSecondLook,
  getSingleEventPixel,
} from "@/lib/data";
import { LightCurveChart } from "@/components/LightCurveChart";
import { PixelCheckDetail } from "@/components/PixelCheck";
import { WhatWouldQualify } from "@/components/WhatWouldQualify";
import { buildWhatWouldQualify } from "@/lib/evidence";
import {
  aliasRelationLabel,
  cx,
  confidenceMeta,
  flagTitle,
  fmtCoord,
  fmtDuration,
  fmtFap,
  fmtNum,
  fmtPeriod,
  findingLabel,
  fmtPpm,
  fmtRadius,
  fmtUtcDateTime,
  labelMeta,
} from "@/lib/format";
import type { Candidate, Flag } from "@/lib/types";

type CheckTone = "bad" | "warn" | "ok" | "neutral";

type SignalCheck = { label: string; value: string; note: string; tone: CheckTone };

type KnownRow = {
  title: string;
  state: "clear" | "info" | "match" | "failed";
  summary: string;
  lines: string[];
  link?: { href: string; text: string };
};

const TONE_BOX: Record<CheckTone, string> = {
  bad: "border-coral-400/40 bg-coral-400/[0.07]",
  warn: "border-signal-400/35 bg-signal-400/[0.06]",
  ok: "border-mist-200/12 bg-night-950/40",
  neutral: "border-mist-200/12 bg-night-950/40",
};

const TONE_TEXT: Record<CheckTone, string> = {
  bad: "text-coral-300",
  warn: "text-signal-300",
  ok: "text-mist-50",
  neutral: "text-mist-100",
};

const TONE_DOT: Record<CheckTone, string> = {
  bad: "bg-coral-400",
  warn: "bg-signal-400",
  ok: "bg-mint-300/80",
  neutral: "bg-mist-500",
};

const KNOWN_DOT: Record<KnownRow["state"], string> = {
  clear: "bg-mint-300",
  info: "bg-signal-400",
  match: "bg-coral-400",
  failed: "bg-mist-500",
};

const KNOWN_LABEL: Record<KnownRow["state"], string> = {
  clear: "No match",
  info: "Check",
  match: "Match",
  failed: "Not checked",
};

const SEVERITY_STYLE: Record<string, string> = {
  hard: "border-coral-400/40 bg-coral-400/10 text-coral-300",
  warning: "border-signal-400/35 bg-signal-400/10 text-signal-300",
  info: "border-mist-300/25 bg-mist-300/10 text-mist-200",
};

function severityLabel(sev: string): string {
  if (sev === "hard") return "Flag";
  if (sev === "warning") return "Warning";
  return "Note";
}

function buildSignalChecks(c: Candidate, hard: Set<string>, warn: Set<string>): SignalCheck[] {
  const out: SignalCheck[] = [];
  const { signal, shape, secondary, centroid, keplerian } = c;
  const isVariable = c.label === "variable_candidate";

  if (isVariable) {
    // Variable-star signals carry LS numbers instead of transit numbers.
    out.push({
      label: "Variability period",
      value: fmtPeriod(signal.period_days ?? c.ls?.period),
      note: "Strongest period in the Lomb–Scargle periodogram of the binned light curve.",
      tone: "neutral",
    });
    out.push({
      label: "Amplitude",
      value: fmtPpm(signal.amplitude_ppm ?? c.ls?.amplitude_ppm),
      note: "Semi-amplitude of the periodic brightness change.",
      tone: "neutral",
    });
    out.push({
      label: "Lomb–Scargle power",
      value: fmtNum(c.ls?.power ?? signal.power, 2),
      note: "Share of binned variance explained by the period.",
      tone: "neutral",
    });
    out.push({
      label: "False-alarm probability",
      value: fmtFap(c.ls?.fap),
      note: "Chance of seeing this power by noise alone. Candidates need < 1e-6 and amplitude > 1200 ppm.",
      tone: "neutral",
    });
  } else if (signal.period_days != null) {
    if (signal.odd_even_sigma != null) {
      out.push({
        label: "Odd vs even transits",
        value: `${fmtNum(signal.odd_even_sigma, 1)}σ`,
        note: `Depth difference ${fmtNum((signal.odd_even_fraction ?? 0) * 100, 0)}% (odd ${fmtPpm(signal.odd_depth_ppm)}, even ${fmtPpm(signal.even_depth_ppm)}). Flagged above 3.5σ and 15%.`,
        tone: hard.has("odd_even_mismatch") ? "bad" : signal.odd_even_sigma > 2.5 ? "warn" : "ok",
      });
    }
    if (secondary?.snr_half != null) {
      const ratio = secondary.depth_half != null && (signal.depth_ppm ?? 0) > 0 ? secondary.depth_half / (signal.depth_ppm! * 1e-6) : null;
      out.push({
        label: "Secondary eclipse at phase 0.5",
        value: `${fmtNum(secondary.snr_half, 1)}σ`,
        note: `Depth ${fmtPpm(secondary.depth_half != null ? secondary.depth_half * 1e6 : null)}${ratio != null ? ` (${fmtNum(ratio * 100, 0)}% of primary)` : ""}. Flagged above 4σ with >5% depth ratio: a planet's thermal emission in the TESS band is only a few percent of its transit depth at most.`,
        tone: hard.has("secondary_eclipse") ? "bad" : "ok",
      });
    }
    if (secondary?.phase != null && secondary?.snr != null) {
      out.push({
        label: "Deepest off-phase dip",
        value: `phase ${fmtNum(secondary.phase, 2)} · ${fmtNum(secondary.snr, 1)}σ`,
        note: `Scan over 71 phases from 0.15 to 0.85. A dip at ≥ 8σ and ≥ 5% of the transit depth is flagged as eclipsing-binary evidence; dimmer dips stay a warning because of the look-elsewhere effect.`,
        tone: hard.has("secondary_eclipse_offphase") ? "bad" : warn.has("secondary_eclipse_scan") ? "warn" : "ok",
      });
    }
    if (shape?.ingress_frac != null) {
      out.push({
        label: "Ingress fraction (shape)",
        value: fmtNum(shape.ingress_frac, 2),
        note: "0 is a flat-bottomed transit, 1 is V-shaped. Above 0.38 at depth > 0.3% is flagged as binary-like.",
        tone: hard.has("v_shaped") ? "bad" : hard.has("not_transit_shaped") || warn.has("v_shaped_mild") ? "warn" : "ok",
      });
    }
    if (signal.shape_depth_ratio != null) {
      out.push({
        label: "Trapezoid depth vs event depth",
        value: `${fmtNum(signal.shape_depth_ratio * 100, 0)}%`,
        note: "Below 30% means the dip is not a localized, transit-shaped event.",
        tone: hard.has("not_transit_shaped") ? "bad" : "ok",
      });
    }
    if (signal.depth_chi2_red != null) {
      out.push({
        label: "Depth consistency (χ²)",
        value: fmtNum(signal.depth_chi2_red, 1),
        note: "Reduced χ² of per-transit depths. Above 5 (with at least 3 transits) means the depth changes between epochs.",
        tone: hard.has("inconsistent_transit_depths") ? "bad" : warn.has("depth_scatter") ? "warn" : "ok",
      });
    }
    if (centroid?.significance != null) {
      const shiftPx = Math.hypot(centroid.dx ?? 0, centroid.dy ?? 0);
      out.push({
        label: "Photocenter shift",
        value: `${fmtNum(centroid.significance, 1)}σ · ${shiftPx.toFixed(4)} px`,
        note: "Movement of the light centroid during transit (1 px ≈ 21″). Flagged above 4σ and 0.02 px; a > 4σ significance with a smaller offset is a warning.",
        tone: hard.has("centroid_shift") ? "bad" : warn.has("centroid_high_sigma") ? "warn" : "ok",
      });
    }
    if (keplerian?.duration_ratio != null) {
      out.push({
        label: "Duration vs circular orbit",
        value: `${fmtNum(keplerian.duration_ratio, 2)}×`,
        note: "Observed duration over the expectation from the TIC stellar radius and log g. Warned above 3× or below 0.25×.",
        tone: warn.has("duration_anomaly") ? "warn" : "ok",
      });
    }
  }
  return out;
}

function buildKnownRows(c: Candidate, hard: Set<string>, warn: Set<string>): KnownRow[] {
  const known = c.known ?? {};
  const target = known.target ?? {};
  const coord = known.coordinate_matches ?? {};
  const rows: KnownRow[] = [];

  // NASA Exoplanet Archive (TOI + confirmed planets).
  const tois = [...(target.toi ?? []), ...(coord.toi ?? [])];
  const planets = [...(target.planets ?? []), ...(coord.planets ?? [])];
  const toiSeen = new Set<string>();
  const planetSeen = new Set<string>();
  const archiveLines: string[] = [];
  for (const t of tois) {
    const key = String(t.toi ?? JSON.stringify(t));
    if (toiSeen.has(key)) continue;
    toiSeen.add(key);
    const extra = [t.tfopwg_disp ? String(t.tfopwg_disp) : null, t.pl_orbper ? fmtPeriod(Number(t.pl_orbper)) : null]
      .filter(Boolean)
      .join(" · ");
    archiveLines.push(`TOI ${key}${extra ? ` (${extra})` : ""}`);
  }
  for (const p of planets) {
    const key = String(p.pl_name ?? JSON.stringify(p));
    if (planetSeen.has(key)) continue;
    planetSeen.add(key);
    archiveLines.push(`Confirmed planet ${key}`);
  }
  rows.push({
    title: "NASA Exoplanet Archive",
    state: archiveLines.length ? "match" : "clear",
    summary: archiveLines.length
      ? "Listed as a known TOI or confirmed-planet host."
      : "Not a TOI host or confirmed-planet host in the snapshot.",
    lines: archiveLines.slice(0, 8),
  });

  // ExoFOP-TESS.
  const exo = known.exofop;
  if (!exo) {
    rows.push({
      title: "ExoFOP-TESS",
      state: "failed",
      summary: "This target was not checked against ExoFOP-TESS.",
      lines: [],
    });
  } else if (!exo.ok) {
    rows.push({
      title: "ExoFOP-TESS",
      state: "failed",
      summary: "ExoFOP-TESS lookup failed. This check could not be completed.",
      lines: exo.error ? [exo.error] : [],
      link: exo.url ? { href: exo.url, text: "Check the ExoFOP page yourself" } : undefined,
    });
  } else {
    const hasAny = Boolean((exo.tois ?? 0) > 0 || (exo.ctois ?? 0) > 0 || (exo.planets ?? 0) > 0);
    const lines: string[] = [];
    if (exo.tois) lines.push(`TOIs: ${exo.tois}`);
    if (exo.ctois) lines.push(`Community TOIs (CTOIs): ${exo.ctois}`);
    if (exo.planets) lines.push(`Planets: ${exo.planets}`);
    if (exo.stellar_companions) lines.push(`Stellar companions: ${exo.stellar_companions}`);
    rows.push({
      title: "ExoFOP-TESS",
      state: hasAny ? "match" : "clear",
      summary: hasAny
        ? "ExoFOP-TESS already lists TOI, CTOI or planet entries for this target."
        : "No TOI, CTOI or planet entry on ExoFOP-TESS.",
      lines,
      link: exo.url ? { href: exo.url, text: "Open the ExoFOP-TESS page" } : undefined,
    });
  }

  // AAVSO VSX.
  const vsx = known.vsx ?? [];
  const vsxLines = vsx.slice(0, 5).map((v) => {
    const bits = [
      v.name,
      v.type || null,
      v.period_days != null ? `P ${fmtPeriod(v.period_days)}` : null,
      v.separation_arcsec != null ? `${v.separation_arcsec.toFixed(1)}″ away` : null,
    ].filter(Boolean);
    return bits.join(" · ");
  });
  rows.push({
    title: "AAVSO VSX variables (30″)",
    state: hard.has("known_vsx") ? "match" : vsx.length ? "info" : "clear",
    summary: hard.has("known_vsx")
      ? "Target matches a catalogued variable star."
      : vsx.length
        ? `${vsx.length} catalogued variable${vsx.length > 1 ? "s" : ""} within 30″; none is the target itself.`
        : "No catalogued variable star within 30″.",
    lines: vsxLines,
  });

  // ASAS-SN.
  const asassn = known.asassn ?? [];
  const asassnLines = asassn.slice(0, 5).map((a) => {
    const bits = [
      a.name,
      a.type || null,
      a.period_days != null ? `P ${fmtPeriod(a.period_days)}` : null,
      a.tic_match ? "TIC match" : a.separation_arcsec != null ? `${a.separation_arcsec.toFixed(1)}″ away` : null,
    ].filter(Boolean);
    return bits.join(" · ");
  });
  rows.push({
    title: "ASAS-SN variables (45″)",
    state: hard.has("known_asassn") ? "match" : asassn.length ? "info" : "clear",
    summary: hard.has("known_asassn")
      ? "Target matches an ASAS-SN variable star."
      : asassn.length
        ? `${asassn.length} ASAS-SN variable${asassn.length > 1 ? "s" : ""} within 45″; no TIC match marked as the target.`
        : "No ASAS-SN variable star within 45″.",
    lines: asassnLines,
  });

  // Gaia DR3 variability.
  const gv = c.gaia_variability;
  if (gv) {
    const classes = gv.classes ?? [];
    const lines: string[] = [];
    for (const cl of classes.slice(0, 4)) {
      lines.push(`${cl.classifier ?? "Classifier"}: ${cl.class ?? "—"}${cl.score != null ? ` (score ${fmtNum(cl.score, 2)})` : ""}`);
    }
    if (gv.eclipsing_binary) lines.push("Listed in the Gaia DR3 eclipsing-binary table.");
    const flagged = classes.length > 0 || gv.eclipsing_binary;
    rows.push({
      title: "Gaia DR3 variability",
      state: hard.has("known_gaia_variable") || hard.has("known_gaia_eb") ? "match" : flagged ? "info" : "clear",
      summary: flagged
        ? "Gaia DR3 lists a variability class for this star."
        : "No Gaia DR3 variability class returned for this star.",
      lines,
    });
  } else {
    rows.push({
      title: "Gaia DR3 variability",
      state: "failed",
      summary: "Gaia variability was not checked for this star.",
      lines: [],
    });
  }

  // Gaia neighbors and crowding.
  const gn = known.gaia_neighbors;
  if (!gn || !gn.target) {
    rows.push({
      title: "Gaia DR3 neighbours",
      state: "failed",
      summary: "The Gaia neighbour (crowding) lookup did not return data. Check this star for bright neighbours yourself.",
      lines: [],
    });
  } else {
    const lines: string[] = [];
    const tgt = gn.target;
    lines.push(
      `Target: G ${fmtNum(tgt.g_mag, 2)}${tgt.ruwe != null ? ` · RUWE ${fmtNum(tgt.ruwe, 2)}` : ""} · ${gn.n_sources ?? 0} Gaia source${(gn.n_sources ?? 0) === 1 ? "" : "s"} within 40″`,
    );
    for (const nb of (gn.neighbors ?? []).slice(0, 4)) {
      lines.push(
        `Gaia DR3 ${nb.source_id} · ${nb.separation_arcsec.toFixed(1)}″ · G ${fmtNum(nb.g_mag, 2)}${nb.delta_g != null ? ` · ΔG ${nb.delta_g >= 0 ? "+" : ""}${fmtNum(nb.delta_g, 2)}` : ""}`,
      );
    }
    const bad = hard.has("close_bright_neighbor");
    const warnNeighbour = warn.has("crowded_aperture") || warn.has("high_ruwe");
    rows.push({
      title: "Gaia DR3 neighbours & crowding",
      state: bad ? "match" : warnNeighbour ? "info" : "clear",
      summary: bad
        ? `Bright neighbour inside the TESS aperture: ${gn.risk_reason ?? "see rows"}`
        : `Crowding: Gaia neighbours add about ${fmtNum((gn.crowding_ratio_21 ?? 0) * 100, 1)}% of the target's G-band flux within 21″.`,
      lines,
    });
  }

  return rows;
}

function nextSteps(c: Candidate): Array<{ title: string; text: string }> {
  if (c.label === "planet_candidate") {
    return [
      { title: "Full pixel-level PRF fit", text: "The first-pass pixel check on this page tests whether the dip is on the target star within the limits of a simple PSF fit. A full point-spread-function fit and centroid analysis would measure the source position more tightly and test faint neighbours." },
      { title: "Radial-velocity measurements", text: "Measure the companion's mass. A planet gives a small wobble; a low-mass star gives a large one." },
      { title: "Spectroscopy of the host star", text: "Tighten the effective temperature, surface gravity and radius, which sharpens the planet radius." },
      { title: "More TESS sectors", text: "Check that the period, depth and odd/even balance hold on a longer baseline." },
    ];
  }
  if (c.label === "eclipsing_binary_candidate") {
    return [
      { title: "Radial-velocity curve", text: "Measure both stars' masses and confirm that the eclipsing object is stellar, not planetary." },
      { title: "Light-curve model", text: "Fit both eclipses to get the stellar radii, temperature ratio and orbital eccentricity." },
      { title: "Catalogue and survey cross-match", text: "Compare with ZTF, ASAS-SN, Gaia and VSX under other names." },
    ];
  }
  if (c.label === "variable_candidate") {
    return [
      { title: "Longer photometric series", text: "See the full light-curve shape, its stability and any second period." },
      { title: "Spectroscopy", text: "Get the spectral type and check for emission lines or a binary signature." },
      { title: "Cross-match with Gaia variability", text: "Gaia DR3 classes and ZTF light curves can identify the variable type." },
    ];
  }
  if (c.label === "blend_candidate") {
    return [
      { title: "High-resolution imaging", text: "Resolve the nearby star and measure its brightness." },
      { title: "Difference-image centroid", text: "Test whether the dip is on the neighbour rather than the target." },
    ];
  }
  if (c.label === "reported_candidate" || c.label === "known_object") {
    return [
      { title: "Check the existing entry", text: "Follow the ExoFOP or archive links for published parameters and follow-up." },
      { title: "Compare light curves", text: "See whether the known period and ephemeris match the signal measured here." },
    ];
  }
  return [
    { title: "Pixel-level check", text: "A difference image would show where the signal comes from." },
    { title: "More data", text: "Additional sectors and a longer baseline would show whether the signal repeats cleanly." },
  ];
}

export function generateStaticParams() {
  return getCandidateIds().map((id) => ({ id }));
}

export async function generateMetadata({
  params,
}: {
  params: Promise<{ id: string }>;
}): Promise<Metadata> {
  const { id } = await params;
  const c = getCandidate(id);
  if (!c) return { title: "Candidate not found" };
  return {
    title: `${c.id} · ${labelMeta(c.label).name} · TIC ${c.tic}`,
    description: `${c.id}: ${labelMeta(c.label).name} (${confidenceMeta(c.confidence).label.toLowerCase()}) around TIC ${c.tic}. ${c.reason}`,
  };
}

export default async function CandidatePage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const c = getCandidate(id);
  if (!c) notFound();

  const meta = labelMeta(c.label);
  const conf = confidenceMeta(c.confidence);
  const hard = new Set((c.flags ?? []).filter((f) => f.severity === "hard").map((f) => f.code));
  const warn = new Set((c.flags ?? []).filter((f) => f.severity === "warning").map((f) => f.code));
  const signalChecks = buildSignalChecks(c, hard, warn);
  const knownRows = buildKnownRows(c, hard, warn);
  const steps = nextSteps(c);

  const payload = getCandidatePayload();
  const pixel = getPixelCandidate(c.id);
  const evidencePacket = getEvidencePacket(c.id);
  const qualify = buildWhatWouldQualify({
    longsearch: getLongSearch(),
    secondlook: getSecondLook(),
    reviewQueue: getReviewQueue(),
    singleEventPixel: getSingleEventPixel(),
    candidates: payload?.candidates ?? [],
    candidateId: c.id,
    availableEvidenceIds: (payload?.candidates ?? []).map((item) => item.id),
  });
  const alias = getAliasSearch()?.stars.find((s) => s.id === c.id) ?? null;
  const dossierPayload = getDossiers();
  const dossier =
    c.label === "planet_candidate"
      ? dossierPayload?.dossiers.find((d) => d.id.toLowerCase() === c.id.toLowerCase()) ?? null
      : null;
  const dossierFirst = dossier?.transits.next_observable[0] ?? null;
  const all = payload?.candidates ?? [];
  const idx = all.findIndex((x) => x.id === c.id);
  const prev = idx > 0 ? all[idx - 1] : null;
  const next = idx >= 0 && idx < all.length - 1 ? all[idx + 1] : null;

  const variable = c.label === "variable_candidate";
  const ext = c.extension ?? null;
  const extOk = ext?.status === "ok" && Boolean(ext.refined);
  const refined = ext?.refined ?? null;
  const initial = ext?.initial ?? null;
  const extCandidates = ext?.candidates_evaluated ?? [];
  const baselineYears = c.baseline_days ? c.baseline_days / 365.25 : null;
  const rp = c.planet_if_on_target ?? { radius_rearth: null, radius_rjup: null };
  const t14Hours =
    c.signal.duration_hours ?? (c.shape?.t14 != null ? c.shape.t14 * 24 : null);

  const headline: Array<{ label: string; value: string; sub?: string }> = variable
    ? [
        { label: "Period", value: fmtPeriod(c.signal.period_days ?? c.ls?.period) },
        { label: "Amplitude", value: fmtPpm(c.signal.amplitude_ppm ?? c.ls?.amplitude_ppm) },
        { label: "LS power", value: fmtNum(c.ls?.power, 2) },
        { label: "False-alarm prob.", value: fmtFap(c.ls?.fap) },
      ]
    : [
        { label: "Period", value: fmtPeriod(c.signal.period_days) },
        { label: "Mean depth", value: fmtPpm(c.signal.depth_ppm), sub: c.signal.depth_err_ppm != null ? `± ${fmtNum(c.signal.depth_err_ppm)} ppm` : undefined },
        { label: "Duration", value: fmtDuration(t14Hours) },
        { label: "BLS SNR", value: fmtNum(c.signal.snr, 1) },
        { label: "Transits found", value: c.signal.n_transits != null ? String(c.signal.n_transits) : "—", sub: c.signal.n_odd != null && c.signal.n_even != null ? `${c.signal.n_odd} odd · ${c.signal.n_even} even` : undefined },
        { label: "Implied radius", value: fmtRadius(rp.radius_rearth), sub: rp.radius_rjup != null ? `${fmtNum(rp.radius_rjup, 2)} R♃ if on the target` : "if the dip is on the target" },
      ];

  const verdictNote =
    c.label === "planet_candidate"
      ? "Not a confirmed planet. A planet candidate is a signal that passed automatic checks and needs independent follow-up."
      : c.label === "eclipsing_binary_candidate"
        ? "Likely two stars that eclipse each other. It is not a planet candidate, but it may be a newly recognised binary worth reporting."
        : c.label === "variable_candidate"
          ? "A periodically varying star, not a transit. The star itself is the likely source of the change."
          : c.label === "reported_candidate"
            ? "Already reported by someone else as a community candidate on ExoFOP-TESS. Not new."
            : c.label === "known_object"
              ? "This target already appears in a catalogue. It is not a new object."
              : c.label === "blend_candidate"
                ? "The signal may come from a nearby star inside the TESS aperture, not from the target."
                : c.label === "inconsistent_signal"
                  ? "The dip is not consistent or not transit-shaped, so it is probably variability, a blend or a systematic rather than a planet."
                  : "The signal is weak and does not meet the detection threshold.";

  const verifyUrl = `https://exofop.ipac.caltech.edu/tess/target.php?id=${c.tic}`;

  return (
    <article className="mx-auto max-w-7xl px-5 pb-20 pt-8 sm:px-8 sm:pt-10">
      <nav aria-label="Breadcrumb" className="text-sm">
        <Link href="/#candidates" className="inline-flex min-h-8 items-center gap-1 text-mist-400 transition-colors hover:text-signal-300">
          <span aria-hidden="true">←</span> All candidates
        </Link>
      </nav>

      {/* Header */}
      <header className="mt-6 grid gap-6 lg:grid-cols-12 lg:items-end">
        <div className="lg:col-span-8">
          <div className="flex flex-wrap items-center gap-2.5">
            <span className={cx("inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-semibold", meta.chip)}>
              <span className={cx("h-1.5 w-1.5 rounded-full", meta.dot)} aria-hidden="true" />
              {meta.name}
            </span>
            <span className={cx("text-xs font-semibold", conf.className)}>{conf.label} confidence</span>
            {c.flags.length > 0 && (
              <span className="text-xs text-mist-400">
                {c.flags.length} flag{c.flags.length > 1 ? "s" : ""} and warning{c.flags.length > 1 ? "s" : ""}
              </span>
            )}
          </div>
          <h1 className="mt-3 font-display text-[3.4rem] leading-none text-mist-50 sm:text-[4.2rem]">{c.id}</h1>
          <p className="mt-2 font-display text-2xl leading-snug text-mist-300 sm:text-[1.7rem]">
            {meta.name} around TIC {c.tic}
          </p>
        </div>
        <div className="lg:col-span-4 lg:text-right">
          <p className="tnum text-sm text-mist-300">{fmtCoord(c.stellar.ra, c.stellar.dec)}</p>
          <p className="mt-1 text-xs text-mist-500">
            TESS Sectors {(c.sectors_used ?? []).join(" + ")} · {fmtNum(c.n_points)} clean cadences ·{" "}
            {fmtNum(c.baseline_days, 1)} d baseline
            {baselineYears != null && baselineYears >= 0.5 ? ` (${fmtNum(baselineYears, 2)} yr)` : ""}
          </p>
          <p className="mt-2 text-xs text-mist-500">
            Report snapshot · {c.status === "ok" ? "vetting complete" : "vetting incomplete"}
          </p>
        </div>
      </header>

      {/* Verdict */}
      <section
        className="mt-7 rounded-2xl border hairline bg-night-900/50 p-5 sm:p-6"
        style={{ borderLeft: `3px solid ${meta.color}` }}
      >
        <p className="text-[11px] font-semibold text-mist-400">Automatic verdict: {conf.label}</p>
        <p className="mt-1 max-w-4xl text-[1.05rem] leading-relaxed text-mist-100">{c.reason}</p>
        <p className="mt-2 max-w-4xl text-sm leading-relaxed text-mist-400">{verdictNote}</p>
      </section>

      {/* Headline numbers */}
      <dl
        className={cx(
          "mt-6 grid gap-px overflow-hidden rounded-2xl border hairline bg-mist-200/10",
          variable ? "grid-cols-2 lg:grid-cols-4" : "grid-cols-2 md:grid-cols-3 xl:grid-cols-6",
        )}
      >
        {headline.map((h) => (
          <div key={h.label} className="bg-night-900/80 px-3.5 py-4 sm:px-4">
            <dt className="text-[11px] text-mist-400">{h.label}</dt>
            <dd className="tnum mt-1 whitespace-nowrap font-display text-[1.3rem] leading-none text-mist-50 sm:text-[1.65rem]">
              {h.value}
            </dd>
            {h.sub && <p className="tnum mt-1.5 text-[11px] text-mist-500">{h.sub}</p>}
          </div>
        ))}
      </dl>

      <div className="mt-8 grid gap-6 lg:grid-cols-12">
        {/* Left column */}
        <div className="flex min-w-0 flex-col gap-6 lg:col-span-8">
          <LightCurveChart candidate={c} />

          {/* Automated checks */}
          <section className="panel rounded-2xl p-5 sm:p-6">
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <h2 className="font-display text-2xl text-mist-50">Vetting tests</h2>
              <p className="text-[11px] text-mist-500">
                {extOk
                  ? `Measured on the stitched ${ext?.n_sectors ?? (c.sectors_used ?? []).length}-sector extended light curve`
                  : "Measured on the stitched two-sector light curve"}
              </p>
            </div>
            {signalChecks.length ? (
              <div className="mt-4 grid gap-3 sm:grid-cols-2">
                {signalChecks.map((chk) => (
                  <div key={chk.label} className={cx("rounded-xl border p-4", TONE_BOX[chk.tone])}>
                    <div className="flex items-start justify-between gap-3">
                      <p className="text-xs text-mist-400">{chk.label}</p>
                      <span className={cx("mt-1 h-2 w-2 shrink-0 rounded-full", TONE_DOT[chk.tone])} aria-hidden="true" />
                    </div>
                    <p className={cx("tnum mt-1 text-lg font-semibold leading-tight", TONE_TEXT[chk.tone])}>{chk.value}</p>
                    <p className="mt-1.5 text-[11px] leading-relaxed text-mist-500">{chk.note}</p>
                  </div>
                ))}
              </div>
            ) : (
              <p className="mt-3 text-sm text-mist-400">
                No transit tests were run for this target because no BLS peak passed the follow-up threshold.
              </p>
            )}
            {!variable && (
              <div className="mt-5 border-t hairline pt-4 text-xs leading-relaxed text-mist-400">
                <span className="font-semibold text-mist-200">How the label was reached:</span> {c.reason}{" "}
                <Link href="/methods#classification" className="link-underline">
                  Full rule set
                </Link>
              </div>
            )}
          </section>

          {/* Flags */}
          <section className="panel rounded-2xl p-5 sm:p-6">
            <h2 className="font-display text-2xl text-mist-50">Flags raised</h2>
            {c.flags.length === 0 ? (
              <p className="mt-2 text-sm text-mist-400">No automatic flags were raised for this signal.</p>
            ) : (
              <ul className="mt-4 space-y-3">
                {c.flags.map((f: Flag, i: number) => (
                  <li key={`${f.code}-${i}`} className="flex items-start gap-3 border-b hairline pb-3 last:border-b-0 last:pb-0">
                    <span
                      className={cx(
                        "mt-0.5 shrink-0 rounded-full border px-2 py-0.5 text-[10px] font-semibold",
                        SEVERITY_STYLE[f.severity] ?? SEVERITY_STYLE.info,
                      )}
                    >
                      {severityLabel(f.severity)}
                    </span>
                    <div>
                      <p className="text-sm font-semibold text-mist-100">{flagTitle(f.code)}</p>
                      <p className="mt-0.5 text-xs leading-relaxed text-mist-400">{f.detail}</p>
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </section>

          {/* Global period-alias and harmonic search */}
          {alias && (
            <section className="panel rounded-2xl p-5 sm:p-6">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h2 className="font-display text-2xl text-mist-50">Global period-alias and harmonic search</h2>
                <span className="rounded-full border border-signal-400/35 bg-signal-400/10 px-2.5 py-0.5 text-[10px] font-semibold uppercase tracking-wider text-signal-300">
                  Diagnostic · not a planet
                </span>
              </div>
              <p className="mt-2 text-xs leading-relaxed text-mist-400">
                {alias.outcome === "resolved_variability"
                  ? `Coherent periodic stellar variability at ${fmtNum(alias.variability.period_days, 4)} d explains the light curve. None of the ${alias.period_search.n_candidates} alias or harmonic periods tested gave consistent dips that capture the original dips. The stored transit-like ephemeris is not supported, the label stays ${alias.label_unchanged}, and this is not a planet.`
                  : alias.outcome === "resolved_period"
                    ? `One alias or harmonic period has consistent dips and captures the original dips (${fmtPeriod(alias.period_search.resolved_ephemerides[0]?.period_days)}). This is a diagnostic ephemeris, not a confirmed planet; the label stays ${alias.label_unchanged}.`
                    : `No alias or harmonic period passed the strict checks and the variability cuts were not met. The signal stays unresolved; the label stays ${alias.label_unchanged} and this is not a planet.`}
              </p>
              {alias.outcome === "resolved_variability" && (
                <dl className="mt-4 grid grid-cols-2 gap-px overflow-hidden rounded-xl border hairline bg-mist-200/10 sm:grid-cols-3 xl:grid-cols-6">
                  {[
                    { label: "Variability period", value: `${fmtNum(alias.variability.period_days, 4)} d` },
                    { label: "LS power", value: fmtNum(alias.variability.power_at_period, 3) },
                    { label: "Amplitude", value: fmtPpm(alias.variability.amplitude_ppm) },
                    { label: "Variation explained", value: `${fmtNum(alias.variability.variation_explained * 100, 1)}%` },
                    { label: "Phase scatter", value: alias.variability.phase_scatter_deg != null ? `${fmtNum(alias.variability.phase_scatter_deg, 1)}°` : "—" },
                    { label: "Sectors with signal", value: `${alias.variability.n_sectors_with_amplitude}/${alias.variability.n_sectors}` },
                  ].map((h) => (
                    <div key={h.label} className="bg-night-900/80 px-3.5 py-3">
                      <dt className="text-[11px] text-mist-400">{h.label}</dt>
                      <dd className="tnum mt-1 font-display text-[1.25rem] leading-none text-mist-50">{h.value}</dd>
                    </div>
                  ))}
                </dl>
              )}
              {alias.outcome === "unresolved" && alias.unresolved_reasons.length > 0 && (
                <p className="mt-3 text-xs text-mist-400">
                  Unresolved reasons: {alias.unresolved_reasons.map((r) => r.replaceAll("_", " ")).join(", ")}.
                </p>
              )}
              <p className="mt-3 text-xs text-mist-400">
                Relation to stored period: {aliasRelationLabel(alias.variability.relation_to_signal)}
                {alias.variability.p0_ratio != null ? ` (P₀ / P_var = ${fmtNum(alias.variability.p0_ratio, 3)})` : ""}.{" "}
                {alias.period_search.n_passed} of {alias.period_search.n_candidates} period candidates passed;{" "}
                {alias.period_search.n_original_ephemeris} matched the stored ephemeris.{" "}
                <Link href="/methods#aliassearch" className="link-underline">Method and limits</Link>
              </p>
            </section>
          )}

          {/* Follow-up dossier */}
          {dossier && (
            <section className="panel rounded-2xl p-5 sm:p-6">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h2 className="font-display text-2xl text-mist-50">Follow-up dossier</h2>
                <span className="rounded-full border border-signal-400/35 bg-signal-400/10 px-2.5 py-0.5 text-[10px] font-semibold uppercase tracking-wider text-signal-300">
                  Planning aid · not a confirmed planet
                </span>
              </div>
              <p className="mt-2 text-xs leading-relaxed text-mist-400">
                When transits are observable from ground-based sites, and the radial-velocity and high-resolution
                imaging work needed to test the signal. Transit times assume a constant period; visibility ignores
                weather, moonlight and telescope limits; RV and imaging goals are benchmarks, not guarantees.
              </p>
              <dl className="mt-4 grid grid-cols-1 gap-px overflow-hidden rounded-xl border hairline bg-mist-200/10 sm:grid-cols-2 xl:grid-cols-4">
                <div className="bg-night-900/80 px-3.5 py-3">
                  <dt className="text-[11px] text-mist-400">Next observable transit</dt>
                  <dd className="tnum mt-1 text-sm font-semibold text-mist-50">
                    {dossierFirst ? fmtUtcDateTime(dossierFirst.mid_utc) : "None in the window"}
                  </dd>
                  <dd className="mt-1 text-[11px] leading-relaxed text-mist-400">
                    {dossierFirst
                      ? `${dossierFirst.best_site} · ${fmtNum(dossierFirst.best_altitude_deg, 0)}° · ${dossierFirst.n_sites} site${dossierFirst.n_sites === 1 ? "" : "s"}`
                      : "No screened site meets the altitude and Sun-altitude cuts."}
                  </dd>
                </div>
                <div className="bg-night-900/80 px-3.5 py-3">
                  <dt className="text-[11px] text-mist-400">Visibility in {fmtNum(dossierPayload?.planning.window_days ?? 365, 0)} days</dt>
                  <dd className="tnum mt-1 text-sm font-semibold text-mist-50">
                    {fmtNum(dossier.transits.n_observable_in_window)} of {fmtNum(dossier.transits.n_predicted_in_window)} predicted
                  </dd>
                  <dd className="mt-1 text-[11px] leading-relaxed text-mist-400">
                    {dossier.transits.n_sites_observable} of {dossierPayload?.sites.length ?? 9} sites · best {dossier.transits.best_site?.short_name ?? "—"}
                  </dd>
                </div>
                <div className="bg-night-900/80 px-3.5 py-3">
                  <dt className="text-[11px] text-mist-400">RV benchmark (10 M⊕)</dt>
                  <dd className="tnum mt-1 text-sm font-semibold text-mist-50">
                    {dossier.rv.k_ms_10_mearth != null ? `${fmtNum(dossier.rv.k_ms_10_mearth, 2)} m/s` : "Unavailable"}
                  </dd>
                  <dd className="mt-1 text-[11px] leading-relaxed text-mist-400">
                    {dossier.rv.n_epochs_5sigma != null
                      ? `≥ ${fmtNum(dossier.rv.n_epochs_5sigma)} epochs at 1.5 m/s for 5σ; plan ${fmtNum(dossier.rv.recommended_epochs ?? 12)} spectra`
                      : "Stellar mass could not be derived from TIC values."}
                  </dd>
                </div>
                <div className="bg-night-900/80 px-3.5 py-3">
                  <dt className="text-[11px] text-mist-400">Imaging clues</dt>
                  <dd className="tnum mt-1 text-sm font-semibold text-mist-50">
                    RUWE {dossier.imaging.ruwe != null ? fmtNum(dossier.imaging.ruwe, 2) : "—"} · {dossier.imaging.n_neighbors_within_pixel} Gaia neighbour{dossier.imaging.n_neighbors_within_pixel === 1 ? "" : "s"} within {fmtNum(dossier.imaging.tess_pixel_arcsec, 0)}″
                  </dd>
                  <dd className="mt-1 text-[11px] leading-relaxed text-mist-400">
                    {dossier.imaging.findings.map(findingLabel).join(", ") || "no extra imaging warning flags"}
                  </dd>
                </div>
              </dl>
              <p className="mt-3 text-xs leading-relaxed text-mist-400">
                <Link href={`/followup#${c.id.toLowerCase()}`} className="link-underline font-semibold text-mist-100">
                  Open the full follow-up dossier
                </Link>{" "}
                for next observable transit dates, site-by-site visibility and the RV and imaging work texts ·{" "}
                <Link href="/methods#dossiers" className="link-underline">
                  Method and limits
                </Link>
                .
              </p>
            </section>
          )}

          {/* Pixel-level check */}
          {pixel && (
            <section className="panel rounded-2xl p-5 sm:p-6">
              <div className="flex flex-wrap items-baseline justify-between gap-2">
                <h2 className="font-display text-2xl text-mist-50">Pixel-level check</h2>
                <p className="text-[11px] text-mist-500">TESS SPOC 2-minute target pixel files</p>
              </div>
              <PixelCheckDetail entry={pixel} />
            </section>
          )}

          {/* Extended baseline */}
          {ext && (
            <section className="panel rounded-2xl p-5 sm:p-6">
              <div className="flex flex-wrap items-baseline justify-between gap-2">
                <h2 className="font-display text-2xl text-mist-50">Extended baseline check</h2>
                <p className="text-[11px] text-mist-500">
                  {extOk && refined
                    ? `${ext.n_sectors ?? (c.sectors_used ?? []).length} TESS sectors · ${fmtNum(c.baseline_days, 1)} d (${fmtNum(baselineYears, 2)} yr)`
                    : ext.status === "no_extra_sectors"
                      ? "No other public SPOC 2-minute sectors"
                      : ext.status === "not_covered"
                        ? "Extra sectors add no data at the predicted times"
                        : ext.status === "no_transit_candidate"
                          ? "No transit candidate to re-test"
                          : "Extended check not available"}
                </p>
              </div>

              {extOk && refined ? (
                <>
                  <p className="mt-1.5 text-xs leading-relaxed text-mist-400">
                    All other public TESS SPOC 2-minute sectors for this star were added to the survey light curve
                    (sectors {(ext.all_sectors ?? c.sectors_used ?? []).join(", ")}; {ext.n_extra_sectors ?? 0} extra
                    sector{ext.n_extra_sectors === 1 ? "" : "s"}:{" "}
                    {(ext.extra_sectors ?? []).join(", ") || "none"}). Each candidate period was refined with a local
                    BLS search on the longer baseline, and the chosen ephemeris was re-vetted with the same tests.
                    {ext.new_transits != null && ext.new_transits > 0
                      ? ` ${ext.new_transits} extra transit${ext.new_transits === 1 ? "" : "s"} were added.`
                      : ext.new_transits != null && ext.new_transits < 0
                        ? ` The refined ephemeris has ${Math.abs(ext.new_transits)} fewer covered transit${ext.new_transits === -1 ? "" : "s"} than the two-sector ephemeris.`
                        : ext.new_transits === 0
                          ? " No change in covered transits."
                          : ""}
                  </p>
                  <dl className="mt-4 grid grid-cols-2 gap-px overflow-hidden rounded-xl border hairline bg-mist-200/10 sm:grid-cols-4">
                    {[
                      {
                        label: "Two-sector period",
                        value: fmtPeriod(initial?.period_days),
                        sub: `${initial?.n_transits ?? "—"} transits · ${fmtNum(initial?.baseline_days, 0)} d`,
                      },
                      {
                        label: "Refined period",
                        value: fmtPeriod(refined.period_days),
                        sub:
                          refined.period_change_fraction != null
                            ? `${refined.period_change_fraction >= 0 ? "+" : ""}${fmtNum(refined.period_change_fraction * 100, 3)}% vs 54-day`
                            : undefined,
                      },
                      {
                        label: "Extended transits",
                        value: refined.n_transits != null ? String(refined.n_transits) : "—",
                        sub: refined.n_detections != null ? `${refined.n_detections} individually detected` : undefined,
                      },
                      {
                        label: "Extended BLS SNR",
                        value: fmtNum(refined.bls_snr, 1),
                        sub: `mean depth ${fmtPpm(refined.depth_ppm)}`,
                      },
                    ].map((h) => (
                      <div key={h.label} className="bg-night-900/80 px-3.5 py-3">
                        <dt className="text-[11px] text-mist-400">{h.label}</dt>
                        <dd className="tnum mt-1 font-display text-[1.35rem] leading-none text-mist-50">{h.value}</dd>
                        {h.sub && <p className="tnum mt-1 text-[10.5px] text-mist-500">{h.sub}</p>}
                      </div>
                    ))}
                  </dl>
                  {extCandidates.length > 0 && (
                    <div className="mt-4">
                      <p className="text-[11px] font-semibold text-mist-400">
                        Candidate periods refined on the extended baseline
                      </p>
                      <div className="mt-2 hidden overflow-x-auto thin-scroll xl:block">
                        <table className="w-full min-w-[640px] border-collapse text-left text-sm">
                          <thead>
                            <tr className="text-[11px] text-mist-400">
                              <th scope="col" className="py-2 pr-3 font-semibold">Candidate</th>
                              <th scope="col" className="px-3 py-2 font-semibold">54-day period</th>
                              <th scope="col" className="px-3 py-2 font-semibold">Refined period</th>
                              <th scope="col" className="px-3 py-2 font-semibold">BLS SNR</th>
                              <th scope="col" className="px-3 py-2 font-semibold">Mean depth</th>
                              <th scope="col" className="px-3 py-2 font-semibold">Transits (detected)</th>
                              <th scope="col" className="py-2 pl-3 pr-0 font-semibold">Used</th>
                            </tr>
                          </thead>
                          <tbody>
                            {extCandidates.map((cand, i) => (
                              <tr key={`${cand.base_period_days}-${i}`} className="border-t hairline">
                                <td className="py-2.5 pr-3 text-xs text-mist-400">{cand.source}</td>
                                <td className="tnum px-3 py-2.5 text-mist-300">{fmtPeriod(cand.base_period_days)}</td>
                                <td className="tnum px-3 py-2.5 text-mist-100">{fmtPeriod(cand.period_days)}</td>
                                <td className="tnum px-3 py-2.5 text-mist-100">{fmtNum(cand.bls_snr, 1)}</td>
                                <td className="tnum px-3 py-2.5 text-mist-100">
                                  {fmtPpm(cand.depth_ppm)}
                                  {cand.depth_err_ppm != null ? (
                                    <span className="text-mist-500"> ± {fmtNum(cand.depth_err_ppm)}</span>
                                  ) : null}
                                </td>
                                <td className="tnum px-3 py-2.5 text-mist-100">
                                  {cand.n_transits ?? "—"} ({cand.n_detections ?? 0})
                                </td>
                                <td className="py-2.5 pl-3 pr-0">
                                  {cand.chosen ? (
                                    <span className="rounded-full border border-mint-300/35 bg-mint-300/10 px-2 py-0.5 text-[10px] font-semibold text-mint-300">
                                      Used
                                    </span>
                                  ) : (
                                    <span className="text-[11px] text-mist-500">—</span>
                                  )}
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                      <ul className="mt-2 space-y-2.5 xl:hidden">
                        {extCandidates.map((cand, i) => (
                          <li key={`${cand.base_period_days}-${i}`} className="rounded-xl border hairline p-3">
                            <div className="flex flex-wrap items-center justify-between gap-x-2 gap-y-1">
                              <span className="text-xs text-mist-400">{cand.source}</span>
                              {cand.chosen ? (
                                <span className="rounded-full border border-mint-300/35 bg-mint-300/10 px-2 py-0.5 text-[10px] font-semibold text-mint-300">
                                  Used
                                </span>
                              ) : null}
                            </div>
                            <p className="tnum mt-1 text-sm text-mist-100">
                              {fmtPeriod(cand.base_period_days)} <span className="text-mist-500">→</span>{" "}
                              {fmtPeriod(cand.period_days)}
                            </p>
                            <dl className="mt-2.5 grid grid-cols-3 gap-2 border-t hairline pt-2">
                              <div>
                                <dt className="text-[10px] text-mist-500">BLS SNR</dt>
                                <dd className="tnum mt-0.5 text-xs text-mist-100">{fmtNum(cand.bls_snr, 1)}</dd>
                              </div>
                              <div>
                                <dt className="text-[10px] text-mist-500">Mean depth</dt>
                                <dd className="tnum mt-0.5 text-xs text-mist-100">{fmtPpm(cand.depth_ppm)}</dd>
                                {cand.depth_err_ppm != null && (
                                  <dd className="tnum text-[10px] text-mist-500">± {fmtNum(cand.depth_err_ppm)} ppm</dd>
                                )}
                              </div>
                              <div>
                                <dt className="text-[10px] text-mist-500">Transits (det.)</dt>
                                <dd className="tnum mt-0.5 text-xs text-mist-100">
                                  {cand.n_transits ?? "—"} ({cand.n_detections ?? 0})
                                </dd>
                              </div>
                            </dl>
                          </li>
                        ))}
                      </ul>
                      <p className="mt-2 text-[11px] leading-relaxed text-mist-500">
                        A candidate can be used only when at least two individual epochs reach 2.5σ. Transits
                        (detected) lists covered transits with usable data and how many pass that threshold. Mean
                        depth uses all covered epochs.
                      </p>
                    </div>
                  )}
                </>
              ) : (
                <p className="mt-2 text-sm leading-relaxed text-mist-300">
                  {ext.status === "no_extra_sectors"
                    ? "No public TESS SPOC 2-minute light curve exists for this star outside Sectors 108 and 109, so the result rests on the 54-day two-sector baseline."
                    : ext.status === "not_covered"
                      ? `${ext.note ?? "The extra sectors add no usable data at the predicted transit times, so the 54-day result is kept unchanged."} Extra sectors searched: ${(ext.extra_sectors_expected ?? ext.extra_sectors ?? []).join(", ") || "none"}; the star was observed in ${(ext.all_sectors ?? c.sectors_used ?? []).join(", ")}.`
                      : ext.status === "no_transit_candidate"
                        ? `This star had no transit-shaped candidate to refine, so it keeps its 54-day classification (variability or known object). Extra TESS sectors found: ${(ext.extra_sectors ?? []).join(", ") || "none"}.`
                        : ext.error ?? "The extended-baseline check failed for this target."}
                </p>
              )}
            </section>
          )}

          {/* Alternates */}
          {c.alternates && c.alternates.length > 0 && (
            <section className="panel rounded-2xl p-5 sm:p-6">
              <h2 className="font-display text-2xl text-mist-50">Other periods evaluated</h2>
              <p className="mt-1 text-xs text-mist-400">
                Other candidate periods from the follow-up, refined on the long-baseline light curve when extended
                sectors were available. SNR and depth here are measured from the individual events at each period;
                the headline numbers above are for the chosen ephemeris.
              </p>
              <div className="mt-4 hidden overflow-x-auto thin-scroll md:block">
                <table className="w-full min-w-[560px] border-collapse text-left text-sm">
                  <thead>
                    <tr className="text-[11px] text-mist-400">
                      <th scope="col" className="py-2 pr-3 font-semibold">Period</th>
                      <th scope="col" className="px-3 py-2 font-semibold">SNR</th>
                      <th scope="col" className="px-3 py-2 font-semibold">Depth</th>
                      <th scope="col" className="px-3 py-2 font-semibold">Transits</th>
                      <th scope="col" className="px-3 py-2 font-semibold">Odd/even</th>
                      <th scope="col" className="px-3 py-2 pr-0 font-semibold">Phase-0.5 secondary</th>
                    </tr>
                  </thead>
                  <tbody>
                    {c.alternates.map((a, i) => (
                      <tr key={`${a.period_days}-${i}`} className="border-t hairline">
                        <td className="tnum py-2.5 pr-3 text-mist-100">{fmtPeriod(a.period_days)}</td>
                        <td className="tnum px-3 py-2.5 text-mist-100">{fmtNum(a.snr, 1)}</td>
                        <td className="tnum px-3 py-2.5 text-mist-100">{fmtPpm(a.depth_ppm)}</td>
                        <td className="tnum px-3 py-2.5 text-mist-100">{a.n_transits ?? "—"}</td>
                        <td className="tnum px-3 py-2.5 text-mist-100">{a.odd_even_sigma != null ? `${fmtNum(a.odd_even_sigma, 1)}σ` : "—"}</td>
                        <td className="tnum px-3 py-2.5 text-mist-100">{a.secondary_snr_half != null ? `${fmtNum(a.secondary_snr_half, 1)}σ` : "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <ul className="mt-4 space-y-2.5 md:hidden">
                {c.alternates.map((a, i) => (
                  <li key={`${a.period_days}-${i}`} className="rounded-xl border hairline p-3">
                    <div className="flex flex-wrap items-baseline justify-between gap-x-2 gap-y-1 border-b hairline pb-2">
                      <span className="tnum text-sm font-semibold text-mist-100">{fmtPeriod(a.period_days)}</span>
                      <span className="tnum text-xs text-mist-300">SNR {fmtNum(a.snr, 1)}</span>
                    </div>
                    <dl className="mt-2 grid grid-cols-3 gap-x-3 gap-y-2">
                      <div>
                        <dt className="text-[10px] text-mist-500">Depth</dt>
                        <dd className="tnum mt-0.5 text-[11px] text-mist-100 sm:text-xs">{fmtPpm(a.depth_ppm)}</dd>
                      </div>
                      <div>
                        <dt className="text-[10px] text-mist-500">Transits</dt>
                        <dd className="tnum mt-0.5 text-[11px] text-mist-100 sm:text-xs">{a.n_transits ?? "—"}</dd>
                      </div>
                      <div>
                        <dt className="text-[10px] text-mist-500">Odd/even</dt>
                        <dd className="tnum mt-0.5 text-[11px] text-mist-100 sm:text-xs">
                          {a.odd_even_sigma != null ? `${fmtNum(a.odd_even_sigma, 1)}σ` : "—"}
                        </dd>
                      </div>
                      <div className="col-span-3">
                        <dt className="text-[10px] text-mist-500">Phase-0.5 secondary</dt>
                        <dd className="tnum mt-0.5 text-[11px] text-mist-100 sm:text-xs">
                          {a.secondary_snr_half != null ? `${fmtNum(a.secondary_snr_half, 1)}σ` : "—"}
                        </dd>
                      </div>
                    </dl>
                  </li>
                ))}
              </ul>
            </section>
          )}
        </div>

        {/* Right column */}
        <aside className="flex min-w-0 flex-col gap-6 lg:col-span-4">
          {/* Star card */}
          <section className="panel rounded-2xl p-5 sm:p-6">
            <h2 className="font-display text-2xl text-mist-50">The star</h2>
            <dl className="mt-3 space-y-2.5 text-sm">
              <div className="flex items-baseline justify-between gap-3 border-b hairline pb-2.5">
                <dt className="text-mist-400">TIC</dt>
                <dd className="tnum">
                  <a href={verifyUrl} target="_blank" rel="noopener noreferrer" className="link-underline text-mist-100">
                    {c.tic}
                  </a>
                </dd>
              </div>
              <div className="flex items-baseline justify-between gap-3 border-b hairline pb-2.5">
                <dt className="text-mist-400">RA / Dec</dt>
                <dd className="tnum text-right text-xs text-mist-100">{fmtCoord(c.stellar.ra, c.stellar.dec)}</dd>
              </div>
              <div className="flex items-baseline justify-between gap-3 border-b hairline pb-2.5">
                <dt className="text-mist-400">TESS magnitude</dt>
                <dd className="tnum text-mist-100">{fmtNum(c.stellar.tmag, 2)}</dd>
              </div>
              <div className="flex items-baseline justify-between gap-3 border-b hairline pb-2.5">
                <dt className="text-mist-400">Effective temperature</dt>
                <dd className="tnum text-mist-100">{c.stellar.teff != null ? `${fmtNum(c.stellar.teff, 0)} K` : "—"}</dd>
              </div>
              <div className="flex items-baseline justify-between gap-3 border-b hairline pb-2.5">
                <dt className="text-mist-400">Surface gravity (log g)</dt>
                <dd className="tnum text-mist-100">{fmtNum(c.stellar.logg, 2)}</dd>
              </div>
              <div className="flex items-baseline justify-between gap-3 border-b hairline pb-2.5">
                <dt className="text-mist-400">Stellar radius</dt>
                <dd className="tnum text-mist-100">{c.stellar.radius_rsun != null ? `${fmtNum(c.stellar.radius_rsun, 2)} R☉` : "—"}</dd>
              </div>
              <div className="flex items-baseline justify-between gap-3">
                <dt className="text-mist-400">TESS sectors</dt>
                <dd className="tnum text-mist-100">{(c.sectors_used ?? []).join(" + ") || "—"}</dd>
              </div>
            </dl>
            {c.per_sector_lightcurves && c.per_sector_lightcurves.length > 0 && (
              <div className="mt-4 border-t hairline pt-3">
                <p className="text-[11px] font-semibold text-mist-400">Light curve per sector</p>
                <ul className="mt-2 space-y-1 text-xs text-mist-400">
                  {c.per_sector_lightcurves.map((s) => (
                    <li key={s.sector} className="flex items-baseline justify-between gap-3">
                      <span>Sector {s.sector}</span>
                      <span className="tnum text-mist-300">
                        {fmtNum(s.n_clean)} pts · {fmtNum(s.flat_scatter_ppm, 0)} ppm scatter
                      </span>
                    </li>
                  ))}
                </ul>
              </div>
            )}
            <p className="mt-4 text-[11px] leading-relaxed text-mist-500">
              Stellar parameters come from the TESS Input Catalogue via the FITS header. Tmag is the TESS-band
              brightness (lower is brighter).
            </p>
          </section>

          {/* Catalogue checks */}
          <section className="panel rounded-2xl p-5 sm:p-6">
            <h2 className="font-display text-2xl text-mist-50">Is it already known?</h2>
            <div className="mt-4 space-y-5">
              {knownRows.map((row) => (
                <div key={row.title} className="border-b hairline pb-4 last:border-b-0 last:pb-0">
                  <div className="flex items-start justify-between gap-3">
                    <p className="text-sm font-semibold text-mist-100">{row.title}</p>
                    <span className="inline-flex shrink-0 items-center gap-1.5 text-[11px] text-mist-400">
                      <span className={cx("h-1.5 w-1.5 rounded-full", KNOWN_DOT[row.state])} aria-hidden="true" />
                      {KNOWN_LABEL[row.state]}
                    </span>
                  </div>
                  <p className="mt-1 text-xs leading-relaxed text-mist-400">{row.summary}</p>
                  {row.lines.length > 0 && (
                    <ul className="mt-2 space-y-1 text-[11px] leading-relaxed text-mist-300">
                      {row.lines.map((line, i) => (
                        <li key={i} className="break-words">
                          {line}
                        </li>
                      ))}
                    </ul>
                  )}
                  {row.link && (
                    <a
                      href={row.link.href}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="link-underline mt-2 inline-block text-[11px] font-semibold text-mist-200"
                    >
                      {row.link.text}
                    </a>
                  )}
                </div>
              ))}
            </div>
          </section>

          {/* Next steps */}
          <section className="panel rounded-2xl p-5 sm:p-6">
            <h2 className="font-display text-2xl text-mist-50">What would settle it</h2>
            <ol className="mt-3 space-y-3">
              {steps.map((s, i) => (
                <li key={s.title} className="flex gap-3">
                  <span className="tnum shrink-0 font-display text-lg leading-none text-signal-300">{i + 1}</span>
                  <div>
                    <p className="text-sm font-semibold text-mist-100">{s.title}</p>
                    <p className="mt-0.5 text-xs leading-relaxed text-mist-400">{s.text}</p>
                  </div>
                </li>
              ))}
            </ol>
          </section>

          {/* What would qualify */}
          {qualify && <WhatWouldQualify view={qualify} />}

          {/* Data links */}
          <section className="rounded-2xl border hairline p-5 text-xs text-mist-400 sm:p-6">
            <p className="font-semibold text-mist-200">Data for this target</p>
            <ul className="mt-2 space-y-1.5">
              {evidencePacket && (
                <li>
                  <Link href={`/candidates/${c.id}/evidence`} className="link-underline">
                    Evidence packet (readable page)
                  </Link>
                </li>
              )}
              {evidencePacket && (
                <li>
                  <a href={`/data/evidence/${c.id}.json`} download className="link-underline">
                    Evidence packet (JSON download)
                  </a>
                </li>
              )}
              <li>
                <a href="/data/candidates.csv" className="link-underline">Candidate table (CSV)</a>
              </li>
              <li>
                <a href="/data/candidates.json" className="link-underline">Full report data (JSON)</a>
              </li>
              {pixel && (
                <li>
                  <a href="/data/pixel_check.json" className="link-underline">
                    Pixel-level check data (JSON)
                  </a>
                </li>
              )}
              <li>
                <a href={verifyUrl} target="_blank" rel="noopener noreferrer" className="link-underline">
                  TIC {c.tic} on ExoFOP-TESS
                </a>
              </li>
            </ul>
            <p className="mt-3 text-[11px] leading-relaxed text-mist-500">
              Light curves: TESS SPOC 2-minute PDCSAP (Sectors 108–109 for the full sample, plus every other public
              2-minute sector for this flagged star). Coordinates, brightness, temperature and radius: TESS Input
              Catalogue. Known-object checks: NASA Exoplanet Archive, Gaia DR3, VSX, ASAS-SN and ExoFOP-TESS.
            </p>
          </section>
        </aside>
      </div>

      {/* Prev / next */}
      <nav aria-label="Candidate navigation" className="mt-12 flex flex-wrap items-center justify-between gap-4 border-t rule-strong pt-6 text-sm">
        {prev ? (
          <Link href={`/candidates/${prev.id}`} className="group max-w-[48%]">
            <span className="text-xs text-mist-500">Previous</span>
            <p className="font-display text-xl leading-tight text-mist-100 group-hover:text-signal-300">
              <span aria-hidden="true">←</span> {prev.id}
            </p>
            <p className="text-xs text-mist-400">{labelMeta(prev.label).name} · TIC {prev.tic}</p>
          </Link>
        ) : (
          <span />
        )}
        {next ? (
          <Link href={`/candidates/${next.id}`} className="group max-w-[48%] text-right">
            <span className="text-xs text-mist-500">Next</span>
            <p className="font-display text-xl leading-tight text-mist-100 group-hover:text-signal-300">
              {next.id} <span aria-hidden="true">→</span>
            </p>
            <p className="text-xs text-mist-400">{labelMeta(next.label).name} · TIC {next.tic}</p>
          </Link>
        ) : (
          <span />
        )}
      </nav>
    </article>
  );
}
