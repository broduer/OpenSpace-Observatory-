export type LabelMeta = {
  name: string;
  short: string;
  color: string;
  chip: string;
  dot: string;
  bar: string;
  blurb: string;
};

export const LABELS: Record<string, LabelMeta> = {
  planet_candidate: {
    name: "Planet candidate",
    short: "Planet",
    color: "#8CE3B4",
    chip: "border-mint-300/35 bg-mint-300/10 text-mint-300",
    dot: "bg-mint-300",
    bar: "bg-mint-300",
    blurb:
      "A repeating, transit-shaped dip that passed the automatic checks. It is not a confirmed planet and needs independent follow-up.",
  },
  eclipsing_binary_candidate: {
    name: "Eclipsing binary candidate",
    short: "Binary",
    color: "#FF8172",
    chip: "border-coral-400/40 bg-coral-400/10 text-coral-300",
    dot: "bg-coral-400",
    bar: "bg-coral-400",
    blurb:
      "A dip with eclipse-like clues such as a V shape, a second dip, uneven odd/even depths or a very large implied radius. Two stars are the likely cause.",
  },
  variable_candidate: {
    name: "Variable star candidate",
    short: "Variable",
    color: "#C0AEFF",
    chip: "border-lilac-300/35 bg-lilac-300/10 text-lilac-300",
    dot: "bg-lilac-300",
    bar: "bg-lilac-300",
    blurb:
      "Brightness changes smoothly and periodically. This is common for spotted rotating stars and pulsators; it is not a transit.",
  },
  reported_candidate: {
    name: "Already reported",
    short: "Reported",
    color: "#7ADBE8",
    chip: "border-ice-300/35 bg-ice-300/10 text-ice-300",
    dot: "bg-ice-300",
    bar: "bg-ice-300",
    blurb:
      "ExoFOP-TESS already lists a community TOI or planet entry for this star. We keep it for transparency but do not count it as new.",
  },
  blend_candidate: {
    name: "Blend candidate",
    short: "Blend",
    color: "#FFB454",
    chip: "border-signal-400/35 bg-signal-400/10 text-signal-300",
    dot: "bg-signal-400",
    bar: "bg-signal-400",
    blurb:
      "The light centroid moves during the dip, or a bright star sits inside the aperture. The signal may come from a neighbouring star.",
  },
  inconsistent_signal: {
    name: "Inconsistent signal",
    short: "Inconsistent",
    color: "#B9C6DD",
    chip: "border-mist-300/30 bg-mist-300/10 text-mist-200",
    dot: "bg-mist-300",
    bar: "bg-mist-300",
    blurb:
      "The dip changes shape or depth, or is absent in one sector. Stellar variability, a blend or a systematic is more likely than a planet.",
  },
  known_object: {
    name: "Known object",
    short: "Known",
    color: "#7F90AE",
    chip: "border-mist-500/35 bg-mist-500/10 text-mist-300",
    dot: "bg-mist-500",
    bar: "bg-mist-500",
    blurb: "Matches a known TOI, confirmed planet or catalogued variable star.",
  },
  weak_signal: {
    name: "Weak signal",
    short: "Weak",
    color: "#7F90AE",
    chip: "border-mist-500/35 bg-mist-500/10 text-mist-400",
    dot: "bg-mist-500",
    bar: "bg-mist-500",
    blurb: "Below the detection threshold, or a single dip with no hard eclipse, blend or inconsistency flag.",
  },
};

export const LABEL_ORDER = [
  "planet_candidate",
  "eclipsing_binary_candidate",
  "variable_candidate",
  "blend_candidate",
  "inconsistent_signal",
  "reported_candidate",
  "known_object",
  "weak_signal",
] as const;

export function labelMeta(label: string | null | undefined): LabelMeta {
  return LABELS[label ?? ""] ?? LABELS.weak_signal;
}

export const CONFIDENCE: Record<string, { label: string; hint: string; className: string }> = {
  strong: {
    label: "Strong",
    hint: "High signal-to-noise, at least three transits, at least two sectors, and no warning flags other than crowding, RUWE or duration anomalies.",
    className: "text-mint-300",
  },
  moderate: {
    label: "Moderate",
    hint: "Passes the main vetting checks (planet: 3+ transits; binary: 2+ transits) with no major warning flag.",
    className: "text-signal-300",
  },
  low: {
    label: "Low",
    hint: "Passes only basic checks, or carries warnings that lower confidence.",
    className: "text-mist-300",
  },
  reported: {
    label: "Already reported",
    hint: "Listed as a community candidate on ExoFOP-TESS.",
    className: "text-ice-300",
  },
  known: { label: "Known", hint: "Matches a catalogued object.", className: "text-mist-400" },
  none: { label: "None", hint: "No candidate.", className: "text-mist-500" },
};

export function confidenceMeta(c: string | null | undefined) {
  return CONFIDENCE[c ?? ""] ?? CONFIDENCE.none;
}

export function fmtNum(v: number | null | undefined, digits = 0): string {
  if (v === null || v === undefined || !Number.isFinite(v)) return "—";
  return v.toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits });
}

export function fmtPpm(v: number | null | undefined, digits = 0): string {
  if (v === null || v === undefined || !Number.isFinite(v)) return "—";
  return `${fmtNum(v, digits)} ppm`;
}

export function fmtPeriod(v: number | null | undefined): string {
  if (v === null || v === undefined || !Number.isFinite(v)) return "—";
  if (v < 1) return `${fmtNum(v * 24, 1)} h`;
  return `${fmtNum(v, v < 10 ? 3 : 2)} d`;
}

export function fmtDuration(hours: number | null | undefined): string {
  if (hours === null || hours === undefined || !Number.isFinite(hours)) return "—";
  if (hours < 1) return `${fmtNum(hours * 60, 0)} min`;
  return `${fmtNum(hours, 2)} h`;
}

export function fmtRadius(r: number | null | undefined, unit: "earth" | "jup" = "earth"): string {
  if (r === null || r === undefined || !Number.isFinite(r)) return "—";
  if (unit === "earth" && r >= 25) return `${fmtNum(r / 11.209, 2)} R♃`;
  return `${fmtNum(r, r < 10 ? 2 : 1)} ${unit === "earth" ? "R⊕" : "R♃"}`;
}

export function fmtDist(pc: number | null | undefined): string {
  if (pc === null || pc === undefined || !Number.isFinite(pc)) return "—";
  if (pc >= 1000) return `${fmtNum(pc / 1000, 2)} kpc`;
  return `${fmtNum(pc, pc < 100 ? 1 : 0)} pc`;
}

export function fmtMass(me: number | null | undefined): string {
  if (me === null || me === undefined || !Number.isFinite(me)) return "—";
  if (me >= 100) return `${fmtNum(me / 317.8, 2)} M♃`;
  return `${fmtNum(me, me < 10 ? 1 : 0)} M⊕`;
}

export function fmtCoord(ra: number | null | undefined, dec: number | null | undefined): string {
  if (ra === null || ra === undefined || dec === null || dec === undefined) return "—";
  const raH = ra / 15;
  const h = Math.floor(raH);
  const m = Math.floor((raH - h) * 60);
  const s = Math.round((((raH - h) * 60) - m) * 60);
  const sign = dec < 0 ? "−" : "+";
  const ad = Math.abs(dec);
  const deg = Math.floor(ad);
  const amin = Math.floor((ad - deg) * 60);
  return `${String(h).padStart(2, "0")}h ${String(m).padStart(2, "0")}m ${String(s).padStart(2, "0")}s  ·  ${sign}${String(deg).padStart(2, "0")}° ${String(amin).padStart(2, "0")}′`;
}

export function fmtDate(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleDateString("en-US", { year: "numeric", month: "short", day: "numeric", timeZone: "UTC" });
}

const UTC_MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

// Compact, locale-independent UTC date-time for planning tables: "Jan 1, 2027 · 13:16 UTC".
export function fmtUtcDateTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  const s = d.toISOString();
  const year = s.slice(0, 4);
  const month = UTC_MONTHS[Number(s.slice(5, 7)) - 1] ?? s.slice(5, 7);
  const day = Number(s.slice(8, 10));
  const hour = s.slice(11, 13);
  const minute = s.slice(14, 16);
  return `${month} ${day}, ${year} · ${hour}:${minute} UTC`;
}

export function fmtCompact(v: number | null | undefined): string {
  if (v === null || v === undefined || !Number.isFinite(v)) return "—";
  return Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 1 }).format(v);
}

export function fmtFap(v: number | null | undefined): string {
  if (v === null || v === undefined || !Number.isFinite(v)) return "—";
  if (v === 0) return "< 1e−300";
  if (v < 0.001) return v.toExponential(1).replace("e-", " × 10⁻");
  return fmtNum(v, 3);
}

export type PixelVerdictMeta = {
  label: string;
  chip: string;
  dot: string;
  blurb: string;
};

export const PIXEL_VERDICTS: Record<string, PixelVerdictMeta> = {
  on_target: {
    label: "On target",
    chip: "border-mint-300/35 bg-mint-300/10 text-mint-300",
    dot: "bg-mint-300",
    blurb:
      "No off-target source found. The dimming centroid agrees with the target star within this test's precision. This does not confirm a transit or a planet.",
  },
  off_target: {
    label: "Off target",
    chip: "border-coral-400/40 bg-coral-400/10 text-coral-300",
    dot: "bg-coral-400",
    blurb:
      "The dimming centroid is offset from the target star, so the signal likely comes from a nearby source. This is not a confirmed planet.",
  },
  inconclusive: {
    label: "Inconclusive",
    chip: "border-signal-400/35 bg-signal-400/10 text-signal-300",
    dot: "bg-signal-400",
    blurb:
      "The pixel data do not reach a 3σ detection with a constrained centroid, so this test neither confirms nor rules out an on-target source. This is not a confirmed planet.",
  },
  no_data: {
    label: "No data",
    chip: "border-mist-300/30 bg-mist-300/10 text-mist-200",
    dot: "bg-mist-500",
    blurb: "No target pixel file sector gave a usable measurement. This is not a confirmed planet.",
  },
};

export function pixelVerdictMeta(verdict: string | null | undefined): PixelVerdictMeta {
  return PIXEL_VERDICTS[verdict ?? ""] ?? PIXEL_VERDICTS.no_data;
}

export const FINDING_LABELS: Record<string, string> = {
  high_ruwe: "High Gaia RUWE (unresolved companion hint)",
  bright_neighbor_inside_pixel: "Gaia neighbour inside the TESS pixel",
  faint_neighbor_inside_pixel: "Faint Gaia neighbour inside the TESS pixel",
  vsx_neighbor_inside_pixel: "VSX variable neighbour inside the pixel",
  asassn_neighbor_inside_pixel: "ASAS-SN variable neighbour inside the pixel",
  pixel_check_inconclusive: "Pixel-level check inconclusive",
  pixel_check_off_target: "Pixel-level check off target",
  pixel_check_on_target: "Pixel-level check on target",
  pixel_check_no_data: "Pixel-level check had no data",
  centroid_warning: "Centroid-shift warning",
};

export function findingLabel(code: string): string {
  return FINDING_LABELS[code] ?? code.replaceAll("_", " ");
}

export function cx(...parts: Array<string | false | null | undefined>): string {
  return parts.filter(Boolean).join(" ");
}

export function flagTitle(code: string): string {
  const titles: Record<string, string> = {
    known_toi: "Known TOI host",
    known_planet: "Known planet host",
    exofop_listed: "ExoFOP entry",
    exofop_ctoi: "ExoFOP community TOI",
    already_reported: "Already reported",
    nearby_toi: "Nearby TOI",
    nearby_planet: "Nearby planet",
    known_vsx: "AAVSO VSX match",
    known_asassn: "ASAS-SN match",
    vsx_neighbor: "VSX neighbour",
    asassn_neighbor: "ASAS-SN neighbour",
    known_gaia_eb: "Gaia eclipsing binary",
    known_gaia_variable: "Gaia variable",
    low_snr: "Low signal-to-noise",
    few_transits: "Few transits",
    deep_transit: "Deep dip",
    large_implied_radius: "Large implied radius",
    secondary_eclipse: "Secondary eclipse",
    secondary_eclipse_offphase: "Off-phase secondary eclipse",
    secondary_eclipse_scan: "Off-phase dip",
    two_transits: "Only two transits",
    centroid_high_sigma: "Centroid significance",
    period_at_boundary: "Period at search limit",
    odd_even_mismatch: "Odd/even mismatch",
    v_shaped: "V-shaped eclipse",
    v_shaped_mild: "Mildly V-shaped",
    not_transit_shaped: "Not transit-shaped",
    inconsistent_transit_depths: "Depth varies by epoch",
    depth_scatter: "Depth scatter",
    phase_curve_modulation: "Phase-curve modulation",
    centroid_shift: "Centroid shift",
    close_bright_neighbor: "Close bright neighbour",
    crowded_aperture: "Crowded aperture",
    high_ruwe: "High Gaia RUWE",
    sector_inconsistent: "Inconsistent across sectors",
    duration_anomaly: "Unusual duration",
    single_sector: "One sector only",
    marginal_snr: "Marginal signal-to-noise",
    implausibly_small: "Implausibly small",
    nearby_variable: "Nearby variable",
  };
  return titles[code] ?? code.replaceAll("_", " ");
}

export function aliasRelationLabel(relation: string): string {
  if (relation === "same_period") return "same period";
  if (relation === "half_period_alias") return "P₀ = P_var / 2";
  if (relation === "harmonic_2x") return "P₀ = 2 × P_var";
  if (relation === "harmonic_3x") return "P₀ = 3 × P_var";
  return "unrelated";
}
