import type { Metadata } from "next";
import Link from "next/link";
import { getAliasSearch, getDossiers, getLongSearch, getPixelCheck, getReviewQueue, getSecondLook, getSingleEventPixel, getSummary, getValidation } from "@/lib/data";
import { PixelCheckCard, PixelVerdictBadge } from "@/components/PixelCheck";
import { MultiYearValidation } from "@/components/MultiYearValidation";
import {
  LABEL_ORDER,
  PIXEL_VERDICTS,
  aliasRelationLabel,
  cx,
  findingLabel,
  fmtCompact,
  fmtNum,
  fmtPeriod,
  fmtPpm,
  fmtUtcDateTime,
  labelMeta,
} from "@/lib/format";

function floorPct(rate: number | null | undefined, digits = 0): string {
  if (rate == null) return "—";
  const scale = 10 ** digits;
  return `${Math.floor(rate * 100 * scale) / scale}%`;
}

export const metadata: Metadata = {
  title: "Method, validation and caveats",
  description:
    "How OpenSpace Observatory searches TESS light curves for transits, extends flagged stars with other TESS sectors, resolves inconsistent signals with a global alias and harmonic search, builds follow-up dossiers (transit visibility, radial velocity and imaging planning) for the planet candidates, vets and classifies candidates, validates the pipeline, and what its limits are.",
};

const STEPS: Array<{ title: string; text: string }> = [
  {
    title: "Choose the stars",
    text: "Start from the MIT TESS 2-minute target lists for Sectors 108 and 109 and keep stars observed in both. Remove stars with Tmag outside 7–11.5 and stars already listed as TOI or confirmed-planet hosts. Read the FITS header of each remaining star with an HTTP Range request, then keep FGK dwarfs with Teff 4300–6800 K, log g ≥ 3.9 and radius 0.4–1.8 R☉. The sample is all 356 stars that pass; no hand-picking.",
  },
  {
    title: "Download the light curves",
    text: "Fetch the SPOC 2-minute PDCSAP light curve of each star for both sectors from the public MAST S3 bucket. Each file holds about 27 days of measurements; together they give a 54-day baseline.",
  },
  {
    title: "Clean and flatten",
    text: "Keep cadences with QUALITY = 0 and finite flux and error, then normalise to the median. Remove positive outliers above 6 robust sigma and dips below 20% flux. A robust Savitzky–Golay filter (0.75-day window) removes slow trends per sector, masking transits and flares while it fits.",
  },
  {
    title: "Search for repeating dips",
    text: "Run a Box Least Squares (BLS) search of the primary sector over periods 0.5–13 days and 8 durations from 0.03 to 0.30 days. Follow-up targets are re-searched on the stitched two-sector curve over 0.5–20 days, with local refinement of the strongest peaks.",
  },
  {
    title: "Check for stellar variability",
    text: "Bin each light curve to 20 minutes and compute a Lomb–Scargle periodogram from 0.05 days to half the baseline. A coherent peak with false-alarm probability below 1e-6 and amplitude above 1200 ppm flags a variable-star candidate, unless a catalogue already lists the star or a transit signal takes priority.",
  },
  {
    title: "Follow up every flagged star",
    text: "Stars with a BLS peak or a strong variability signal get the full treatment: re-detect on both sectors, measure every transit depth locally, test odd/even depths, search for a second eclipse at up to 71 phases from 0.15 to 0.85 (keeping the box and its local baseline window clear of the primary eclipse), measure how much the folded out-of-transit curve varies, fit a trapezoid for shape and ingress, measure the light centroid during transit, compare the duration with a circular-orbit expectation, and compare depths between sectors.",
  },
  {
    title: "Extend the baseline with other TESS sectors",
    text: "For every flagged star, list all other public SPOC 2-minute sectors on MAST (sectors 1–107). Clean, flatten and stitch them with Sectors 108–109 into one light curve. 473 extra light curves were found for 152 of the 163 flagged stars (0–6 per star; the other 11 have no data outside Sectors 108–109); the longest baseline is about 8 years. Each 54-day candidate period — primary, 2× primary, alternates and top follow-up peaks — is refined with a local BLS search within ±1.5% in frequency: a coarse grid with step 1/(5T), then fine and ultra-fine zooms so the period holds phase to a few percent of a transit duration across the whole baseline. The best candidate with at least two individually detected epochs (≥ 2.5σ) is re-vetted with every test on the extended light curve. If no periodic signal is found, the refined old-primary ephemeris is still tested when at least two predicted transits have data: candidates whose dips do not repeat are downgraded to inconsistent signals. When the extra sectors add no data at the predicted transit times, the 54-day result is kept and marked 'not covered'.",
  },
  {
    title: "Check the catalogues",
    text: "Match each target against the NASA Exoplanet Archive TOI and confirmed-planet tables by TIC and position (25″), AAVSO VSX (30″), the ASAS-SN variable catalogue (45″), Gaia DR3 variability classes and neighbours (40″), and the ExoFOP-TESS target page for TOI, CTOI and planet counts. 'New' means none of these checks matched at run time.",
  },
  {
    title: "Label and publish",
    text: "Apply explicit rule-based labels and record every flag. The strongest survivor of each class gets an OSO number. All flags, numbers and catalogue checks are shown on each candidate page, and the full table is available as CSV and JSON.",
  },
  {
    title: "Search for single transits and long periods",
    text: "Independently of the periodic search, every cached 2-minute sector of all 356 survey stars (1,185 sectors in this run: 799 for the 163 flagged stars plus 386 Sector 108–109 sectors downloaded for the 193 unflagged stars) is detrended with a 1.8-day window and scanned with a box matched filter for 0.96–12 hour dips at matched-filter SNR ≥ 3.5. Each kept peak is fitted from every duration in the grid and the valid fit with the highest local-depth SNR is kept. Each event is compared with the main signal, the refined extension ephemeris, every extension candidate and every BLS peak, checked for common-mode coincidence, a matching dip in the standard 0.75-day flattened residual, and a centroid shift, then measured with a trapezoid fit and local baseline. Events at local SNR ≥ 7 not predicted by an existing ephemeris are reported; clean unmatched events on the same star are paired across sectors to test periods ≥ 20 days with alias and missed-epoch checks. This run found two unmatched single-transit candidates: OSO-273 (new unflagged star, Sector 108) and OSO-045 (Sector 32), and no new long-period candidate. Each event epoch was checked with the same TPF difference-image code (`oso pixel-event`): OSO-273 is off_target (offset 3.69 ± 0.36 px, 10.2σ; amplitude 3,100 ± 328 ppm, 9.45σ) and OSO-045 is on_target (offset 0.053 ± 0.082 px, 0.65σ; amplitude 3,333 ± 835 ppm, 3.99σ). Both results are shown on the dashboard and `/methods` and exported to `single_event_pixel.json`; the interactive viewer (`/events/[id]`) shows each light curve, pixel check and follow-up plan. The sensitivity pass on the detrending window and local-depth aperture tested five alternatives on the same pinned injection grid and rejected all five because background counts rose or 300–1200 ppm recovery fell; the baseline was kept.",
  },
  {
    title: "Check the pixels for planet candidates",
    text: "For the 6 planet candidates, fetch the SPOC 2-minute target pixel file of every sector in the candidate's coverage (28 files, cached under data/cache/pixel/raw/). For each predicted transit, detrend every pixel on the out-of-transit cadences with a linear time term plus the pointing corrections POS_CORR1/2, subtract the mean in-transit image from the model prediction, divide by the out-of-transit aperture flux, and fit the target PSF plus two gradients and a constant. The fit gives the dimming amplitude A and the first-order offset (−B/A, −C/A) in pixels. Errors come from 400 random control epochs (fewer than four transits) or transit-to-transit scatter (four or more), plus a formal covariance from the out-of-transit residuals. Sectors are combined by inverse variance with a √χ²_red error inflation when they disagree; an outlier sector more than 5σ away is excluded. Verdicts: on_target (amplitude SNR ≥ 3 and offset < 1 px or < 3σ), off_target (offset ≥ 1 px at ≥ 3σ), inconclusive (linear amplitude SNR < 3 or unconstrained centroid) and no_data. Only QUALITY = 0 cadences with finite pixel flux and pointing are used; the results count missing cadences (data gaps) and manual-exclude cadences (quality bit 8, no pointing solution) separately. This is a localisation screen, not a full PRF fit and not a confirmation.",
  },
  {
    title: "Build follow-up dossiers for the planet candidates",
    text: "For each of the 6 planet candidates, predict transits in a 365-day planning window from the stored ephemeris (t₀ in BTJD, converted from TDB to UTC) and screen nine approximate observatory sites: a transit counts as observable when the target is at altitude ≥ 30° and the Sun at altitude ≤ −12° at predicted mid-transit. The next 8 observable transits per candidate are listed with per-site counts and altitudes. The stellar mass is estimated from TIC log g and radius, then the radial-velocity semi-amplitude K = 28.4329 M★^(−2/3) (P/365.25)^(−1/3) m/s for 1 M♃ (circular, edge-on), scaled to 1 and 10 M⊕; epochs for a 5σ detection of 10 M⊕ at 1.5 m/s per-epoch precision are derived, with at least 12 spectra recommended. Imaging needs (Δmag ≥ 5 at 0.1–1.5″ and wide field to 21″) combine Gaia RUWE, neighbours inside the pixel, VSX/ASAS-SN variables, the centroid test and the pixel check. These dossiers are planning aids: they schedule no observations and confirm no planet.",
  },
  {
    title: "Resolve inconsistent signals with an alias and harmonic search",
    text: "The 29 stars labelled inconsistent_signal (147 cached sectors, 2.26 million cadences) are re-searched without the ±1.5% frequency limit of the extended-baseline refinement. A global Lomb–Scargle periodogram on 20-minute bins (0.05–30 d) and a per-sector Fourier series (fundamental + 4 harmonics) test coherent variability across sectors; separately, 3,458 periods built from the stored signal, the survey LS period, the global peak and the top BLS peaks — ratios ×2, ×3, ×4, ÷2, ÷3, ÷4, 3/2, 2/3 and sampling-window aliases for 1, 13.7, 27.4 and 365.25 d — are refined on 10-minute bins and measured epoch by epoch. A period passes only with at least 3 covered and 3 detected epochs, depth SNR ≥ 7, consistent depths across epochs and sectors, duration ≤ 0.45 P, no significant dip at other orbital phases, and capture of at least 80% of the original detected dips. No period passed; 12 stars are resolved as coherent periodic variability (including OSO-045 at 4.02 d) and 17 remain unresolved. This is a diagnostic stage; it does not change any label and no candidate is a confirmed planet.",
  },
];

const RULES: Array<{ test: string; limit: string; why: string }> = [
  { test: "BLS depth signal-to-noise", limit: "Planet candidate needs ≥ 7.5; 'moderate' ≥ 8.5; 'strong' ≥ 10", why: "Below 7.5 the peak is not significant enough to follow up as a planet." },
  { test: "Number of transits", limit: "Planet candidate needs ≥ 2; 'moderate' and 'strong' need ≥ 3", why: "One dip cannot repeat, so it cannot show a period; two transits cannot confirm that depths agree between epochs." },
  { test: "Mean depth", limit: "≤ 3% (30,000 ppm)", why: "Deeper dips imply a companion larger than a planet, unless the star is tiny." },
  { test: "Implied radius on the target", limit: "≤ 2.5 R♃ (0.25 R☉)", why: "Planets do not exceed about 2 Jupiter radii; a larger implied radius points to a star." },
  { test: "Secondary eclipse", limit: "Flag at phase 0.5 if > 4σ and deeper than 5% of the primary; flag an off-phase scan dip if ≥ 8σ and ≥ 5% deep (box + baseline kept 2.5 durations from the primary; none tested if the orbit is too short)", why: "A planet's thermal emission in the TESS band is at most a few percent of its transit depth; a deeper second dip points to two stars (or a blend)." },
  { test: "Out-of-transit modulation", limit: "Warn if the folded out-of-transit half-range exceeds 25% of the transit depth at > 5σ", why: "A varying out-of-transit curve means phase-curve modulation, ellipsoidal variation, pulsation or spots rather than a flat-baseline transit; it caps planet confidence at low." },
  { test: "Odd vs even depths", limit: "Flag if > 3.5σ and > 15% different; a warning if the signal is also inconsistent across sectors or shows out-of-transit modulation", why: "Alternating depths happen when the 'planet' is a star and the period is halved; only coherent signals make it independent binary evidence." },
  { test: "Trapezoid shape", limit: "Flag V-shape if ingress fraction > 0.38 at depth > 0.3%; flag if fitted depth < 30% of event depth", why: "Planet transits have flat bottoms; grazing stellar eclipses are V-shaped, and sinusoids are not localized at all." },
  { test: "Depth consistency across epochs", limit: "Flag if reduced χ² > 5 and RMS scatter > 25% of the mean depth (3+ transits); warn if χ² > 3", why: "A real transit has the same depth every time. The fractional-scatter condition stops small fractional changes on long baselines (hundreds of transits) from firing." },
  { test: "Depth consistency across sectors", limit: "Flag if > 3σ and > 30% different", why: "A signal that appears in only one sector or changes size is likely a systematic or blend." },
  { test: "Photocenter shift during transit", limit: "Flag if > 4σ and > 0.02 pixel (≈ 0.4″); warn if > 4σ with a smaller offset", why: "If the light centroid shifts, the dip is probably on a nearby star." },
  { test: "Gaia neighbour inside the aperture", limit: "Flag if a neighbour sits within 15″ and is no more than 2.5 mag fainter in G; warn if crowding > 20%", why: "A faint neighbour blended with the target can fake or dilute a transit." },
  { test: "Duration vs circular orbit", limit: "Warn if above 3× or below 0.25× the expectation", why: "An odd duration can mean an eccentric orbit or a blend; it is a warning only." },
  { test: "Extended period refinement", limit: "Local BLS within ±1.5% in frequency of each 54-day period; a candidate is used only with ≥ 2 epochs individually detected at ≥ 2.5σ", why: "Two transits can fit the wrong period in a 54-day window. A multi-year baseline breaks aliases, and non-repeating dips are downgraded." },
];

const LABEL_RULES: Array<{ label: string; rule: string }> = [
  { label: "known_object", rule: "Target is a TOI host, confirmed-planet host or planet entry on ExoFOP, or matches VSX, ASAS-SN or Gaia DR3 variability." },
  { label: "reported_candidate", rule: "ExoFOP-TESS already lists a community TOI (CTOI) for this star but the archive has no TOI or planet entry." },
  { label: "eclipsing_binary_candidate", rule: "Deep dip, large implied radius, secondary eclipse (phase 0.5, or an off-phase scan dip ≥ 8σ with depth ≥ 5% of the transit), odd/even mismatch (when coherent across sectors and without strong out-of-transit modulation), or V-shaped eclipse at depth > 0.3%. 'Strong' needs SNR ≥ 15 and two or more indicators; 'moderate' needs SNR ≥ 10; both need at least 2 transits. Single-transit events, and signals whose depth or shape is inconsistent across epochs or sectors, are capped at low." },
  { label: "blend_candidate", rule: "Photocenter shift or a close bright Gaia neighbour." },
  { label: "inconsistent_signal", rule: "Depth varies between epochs (reduced χ² > 5 with > 25% RMS scatter), differs between sectors (> 3σ and > 30%), the signal is not transit-shaped, or the refined old period does not repeat on the extended baseline." },
  { label: "planet_candidate", rule: "None of the above; SNR ≥ 7.5 and at least 2 transits. 'Strong' needs SNR ≥ 10, 3+ transits, two sectors and no warnings other than crowding, RUWE or duration anomalies. 'Moderate' needs SNR ≥ 8.5, 3+ transits and no two-transit, off-phase-dip, neighbour, centroid-significance, phase-curve-modulation or depth-scatter warning." },
  { label: "variable_candidate", rule: "No stronger transit label, but a coherent Lomb–Scargle peak (FAP < 1e-6, power > 0.1, amplitude > 1200 ppm) and no catalogue match. Outranks a weak transit result." },
  { label: "weak_signal", rule: "SNR < 7.5, or a single transit with no hard eclipsing-binary, blend or inconsistency flag and no strong variability." },
];

export default function MethodsPage() {
  const summary = getSummary();
  const validation = getValidation();
  const pixelCheck = getPixelCheck();
  const singleEventPixel = getSingleEventPixel();
  const pixelCandidates = pixelCheck?.candidates ?? [];
  const longSearch = getLongSearch();
  const secondLook = getSecondLook();
  const reviewQueue = getReviewQueue();
  const aliasSearch = getAliasSearch();
  const aliasVariability = aliasSearch?.stars.filter((s) => s.outcome === "resolved_variability") ?? [];
  const aliasUnresolved = aliasSearch?.stars.filter((s) => s.outcome === "unresolved") ?? [];
  const aliasOso045 = aliasSearch?.stars.find((s) => s.id === "OSO-045") ?? null;
  const aliasRejections = Object.entries(aliasSearch?.counts.candidate_rejection_counts ?? {}).slice(0, 8);
  const dossiers = getDossiers();
  const dossierList = dossiers?.dossiers ?? [];
  const lsInj = longSearch?.validation?.injection_recovery ?? null;
  const lsHardCentroid = longSearch?.events.filter((e) =>
    e.classification === "existing_signal" && e.flags.includes("centroid_off_target")
  ).length ?? 0;
  const singleEventCand = longSearch?.single_transit_candidates[0] ?? null;
  const singleEventPx = singleEventPixel?.candidates.find((c) => c.id === singleEventCand?.id)
    ?? singleEventPixel?.candidates[0] ?? null;
  const lsBackgroundExcluded = lsInj?.summary.reduce((acc, row) => acc + row.n_background, 0) ?? 0;
  const lsBackgroundSites = lsInj?.summary.reduce((acc, row) => acc + row.n_background_sites, 0) ?? 0;
  const lsIntegrity = longSearch?.validation?.data_integrity ?? null;
  const lsAtt = lsInj?.attenuation_check ?? null;
  const pc = validation?.positive_control;
  const pcSummary = pc?.summary ?? null;
  const inj = validation?.injection_recovery;
  const multiYear = validation?.multi_year_injection ?? null;
  const globalBlind = multiYear?.global_blind ?? null;
  const globalOverall = globalBlind?.summary?.overall ?? null;
  const global2040 = (globalBlind?.summary?.by_period ?? []).find((r) => r.period_bin === "20-40 d") ?? null;
  const globalComp = globalBlind?.summary?.comparison_3_20 ?? null;
  const nullSearch = multiYear?.null_period_search ?? null;
  const surveyNull = nullSearch?.survey_grid ?? null;
  const globalNull = nullSearch?.global_multi_year_grid ?? null;
  const realNeighbor = multiYear?.blend?.pixel_check?.real_neighbor_check ?? null;
  const realNeighborOverall = realNeighbor?.summary?.overall ?? null;
  const realNeighborControls = realNeighbor?.controls?.overall ?? null;

  const selection = summary?.survey.selection;
  const search = summary?.survey.search;

  return (
    <div className="mx-auto max-w-7xl px-5 pb-20 pt-12 sm:px-8 sm:pt-16">
      <header className="max-w-3xl">
        <p className="text-[13px] font-medium text-signal-300">OpenSpace Observatory · method</p>
        <h1 className="mt-3 font-display text-[2.65rem] leading-[1.03] text-mist-50 sm:text-6xl">
          How the search works.
        </h1>
        <p className="mt-5 text-[1.02rem] leading-relaxed text-mist-300">
          Every number on this site comes from the same Python pipeline working on public data. This page explains
          each stage, the exact rules behind each label, the tests that check the code, and the limits you should
          keep in mind.
        </p>
        <nav aria-label="On this page" className="mt-5 flex flex-wrap gap-x-4 gap-y-1 text-sm">
          <a href="#pipeline" className="link-underline inline-flex min-h-8 items-center font-semibold text-mist-100">Pipeline</a>
          <a href="#validation" className="link-underline inline-flex min-h-8 items-center font-semibold text-mist-100">Validation</a>
          <a href="#limits" className="link-underline inline-flex min-h-8 items-center font-semibold text-mist-100">Limits</a>
          <a href="#classification" className="link-underline inline-flex min-h-8 items-center font-semibold text-mist-100">Classification rules</a>
          <a href="#pixel" className="link-underline inline-flex min-h-8 items-center font-semibold text-mist-100">Pixel check</a>
          <a href="#longsearch" className="link-underline inline-flex min-h-8 items-center font-semibold text-mist-100">Single transits</a>
          <a href="#aliassearch" className="link-underline inline-flex min-h-8 items-center font-semibold text-mist-100">Alias search</a>
          <a href="#dossiers" className="link-underline inline-flex min-h-8 items-center font-semibold text-mist-100">Follow-up dossiers</a>
          <a href="#sources" className="link-underline inline-flex min-h-8 items-center font-semibold text-mist-100">Data sources</a>
          <a href="#caveats" className="link-underline inline-flex min-h-8 items-center font-semibold text-mist-100">Caveats</a>
          <a href="#reproduce" className="link-underline inline-flex min-h-8 items-center font-semibold text-mist-100">Reproduce</a>
        </nav>
      </header>

      {/* Pipeline */}
      <section id="pipeline" className="mt-14 scroll-mt-24">
        <div className="flex flex-wrap items-end justify-between gap-3 border-b rule-strong pb-4">
          <h2 className="font-display text-4xl text-mist-50">The pipeline, step by step</h2>
          {summary && (
            <p className="text-xs text-mist-500">
              Snapshot {summary.generated_at.slice(0, 10)} · survey {summary.survey.name}
            </p>
          )}
        </div>
        <ol className="mt-2">
          {STEPS.map((s, i) => (
            <li key={s.title} className="grid gap-3 border-b hairline py-6 sm:grid-cols-12 sm:gap-6">
              <div className="sm:col-span-3">
                <span className="tnum font-display text-[2rem] leading-none text-signal-300">
                  {String(i + 1).padStart(2, "0")}
                </span>
                <h3 className="mt-1.5 font-display text-[1.55rem] leading-tight text-mist-50">{s.title}</h3>
              </div>
              <p className="max-w-3xl text-sm leading-relaxed text-mist-300 sm:col-span-9 sm:pt-1.5">{s.text}</p>
            </li>
          ))}
        </ol>
        {summary?.survey.followup.extension && (() => {
          const ext = summary.survey.followup.extension;
          return (
            <div className="mt-3 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
              <div className="panel rounded-xl p-4">
                <p className="text-xs text-mist-400">Extra TESS light curves</p>
                <p className="tnum mt-1 font-display text-3xl text-mist-50">{fmtNum(ext.n_extra_light_curves)}</p>
                <p className="mt-1 text-[11px] text-mist-500">
                  {ext.n_with_extra_sectors} of {ext.n_targets} flagged stars; {ext.n_extra_light_curves_failed} failed
                </p>
              </div>
              <div className="panel rounded-xl p-4">
                <p className="text-xs text-mist-400">Longest extended baseline</p>
                <p className="tnum mt-1 font-display text-3xl text-mist-50">
                  {fmtNum(ext.max_baseline_years, 1)} <span className="text-lg text-mist-400">yr</span>
                </p>
                <p className="mt-1 text-[11px] text-mist-500">
                  median {fmtNum(ext.median_baseline_years, 1)} yr · {ext.n_targets_multi_year} stars span 1+ yr
                </p>
              </div>
              <div className="panel rounded-xl p-4">
                <p className="text-xs text-mist-400">Extra transits added</p>
                <p className="tnum mt-1 font-display text-3xl text-mist-50">{fmtNum(ext.n_new_transits)}</p>
                <p className="mt-1 text-[11px] text-mist-500">
                  {ext.n_targets_more_transits} stars gained transits · {fmtNum(ext.n_candidates_checked)} candidate periods tested
                </p>
              </div>
              <div className="panel rounded-xl p-4">
                <p className="text-xs text-mist-400">Labels after extension</p>
                <p className="tnum mt-1 font-display text-3xl text-mist-50">{fmtNum(ext.n_labels_changed)}</p>
                <p className="mt-1 text-[11px] text-mist-500">
                  {ext.n_revetted_extended} re-vetted on extended data · {ext.status_counts.not_covered ?? 0} not covered ·{" "}
                  {ext.status_counts.no_extra_sectors ?? 0} no extra sectors
                </p>
              </div>
            </div>
          );
        })()}
        {selection && search && (
          <div className="mt-8 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <div className="panel rounded-xl p-4">
              <p className="text-xs text-mist-400">Stars in final sample</p>
              <p className="tnum mt-1 font-display text-3xl text-mist-50">{fmtNum(selection.selected_sample)}</p>
              <p className="mt-1 text-[11px] text-mist-500">from {fmtNum(selection.dwarf_parent_sample)} FGK dwarfs in the overlap</p>
            </div>
            <div className="panel rounded-xl p-4">
              <p className="text-xs text-mist-400">Searched successfully</p>
              <p className="tnum mt-1 font-display text-3xl text-mist-50">{fmtNum(search.n_ok)}</p>
              <p className="mt-1 text-[11px] text-mist-500">{fmtNum(search.n_failed)} failed downloads</p>
            </div>
            <div className="panel rounded-xl p-4">
              <p className="text-xs text-mist-400">Median light-curve scatter</p>
              <p className="tnum mt-1 font-display text-3xl text-mist-50">{fmtNum(search.median_flat_scatter_ppm, 0)} ppm</p>
              <p className="mt-1 text-[11px] text-mist-500">after flattening; {fmtNum(search.median_clean_cadences, 0)} clean cadences per star</p>
            </div>
            <div className="panel rounded-xl p-4">
              <p className="text-xs text-mist-400">Flagged for follow-up</p>
              <p className="tnum mt-1 font-display text-3xl text-mist-50">{fmtNum(search.n_flagged_for_followup)}</p>
              <p className="mt-1 text-[11px] text-mist-500">
                {fmtNum(search.n_with_bls_peak_ge_followup)} with BLS peak ≥ 7.0 ·{" "}
                {fmtNum(search.n_with_ls_strong_power ?? search.n_with_ls_strong)} with strong variability
              </p>
            </div>
          </div>
        )}
      </section>

      {/* Pixel-level check */}
      {pixelCheck && pixelCandidates.length > 0 && (
        <section id="pixel" className="mt-16 scroll-mt-24">
          <div className="border-b rule-strong pb-4">
            <h2 className="font-display text-4xl text-mist-50">Pixel-level check of the planet candidates</h2>
            <p className="mt-2 max-w-3xl text-sm leading-relaxed text-mist-400">
              The light-curve tests cannot tell which star in the TESS aperture is dimming. This check builds a local
              difference image at each transit from the SPOC 2-minute target pixel files and asks whether the dimming
              centroid sits on the target star. It is a first-pass localisation screen, not a full point-spread-function
              fit, and it does not change the candidate labels.
            </p>
          </div>
          <div className="mt-5 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            {(["on_target", "off_target", "inconclusive", "no_data"] as const).map((key) => {
              const meta = PIXEL_VERDICTS[key];
              return (
                <div key={key} className="min-w-0 rounded-xl border hairline bg-night-950/40 p-4">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className={cx("h-2 w-2 shrink-0 rounded-full", meta.dot)} aria-hidden="true" />
                    <p className="text-sm font-semibold text-mist-50">{meta.label}</p>
                    <code className="text-[10.5px] text-mist-500">{key}</code>
                  </div>
                  <p className="mt-1.5 text-xs leading-relaxed text-mist-400">{meta.blurb}</p>
                </div>
              );
            })}
          </div>
          <div className="mt-6 grid gap-4 md:grid-cols-2 xl:grid-cols-3">
            {pixelCandidates.map((entry) => (
              <PixelCheckCard key={entry.id} entry={entry} />
            ))}
          </div>
          <div className="mt-6 grid gap-4 lg:grid-cols-2">
            <div className="panel rounded-2xl p-5 text-sm leading-relaxed text-mist-300 sm:p-6">
              <h3 className="font-display text-2xl text-mist-50">Data gaps and cadence flags</h3>
              <p className="mt-2">
                Only <code className="text-xs text-mist-200">QUALITY = 0</code> cadences with finite pixel flux and
                pointing corrections enter the fit. The two 2026 transits of OSO-001 lose 55 cadences (Sector 108) and 21
                cadences (Sector 109) to data gaps: the files hold placeholder rows with no time or flux (quality bit 4,
                Earth point), and the light curve has the same gaps. A further 9 and 38 in-transit cadences are present
                but flagged manual exclude (quality bit 8, value 128). Those cadences have no pointing correction.
              </p>
              <p className="mt-2">
                No cadences were recovered: the gap rows hold no data in these files, and a test recovery of the
                manual-exclude rows with interpolated pointing failed validation. The Sector 109 amplitude moved to
                8161 ± 2895 ppm against a light-curve depth of 724 ± 73 ppm, and the errors grew by an order of
                magnitude, so the check keeps the strict filter. OSO-001 uses 273 of 396 expected in-transit cadences
                (68.9%); Sectors 108 and 109 remain 51.5% and 55.3% covered, so both keep their partial-coverage
                warning.
              </p>
            </div>
            <div className="panel rounded-2xl p-5 text-sm leading-relaxed text-mist-300 sm:p-6">
              <h3 className="font-display text-2xl text-mist-50">Caching and repeatability</h3>
              <p className="mt-2">
                Downloaded target pixel files are cached under{" "}
                <code className="text-xs text-mist-200">data/cache/pixel/raw/</code> with their original SPOC names
                (for example <code className="text-xs text-mist-200">tess…-s0108-…-s_tp.fits</code>). A second{" "}
                <code className="text-xs text-mist-200">python -m oso pixel</code> run reads those files and makes no
                network request. The JSON records how many files came from the cache and how many were downloaded.
              </p>
              {pixelCheck.cache && (
                <p className="mt-2 text-xs text-mist-400">
                  At the pixel-check snapshot run: {pixelCheck.cache.tpfs_from_cache} from cache,{" "}
                  {pixelCheck.cache.tpfs_downloaded} downloaded; {pixelCheck.cache.tpfs_cached_total} target pixel files
                  were on disk in <code className="text-xs text-mist-200">{pixelCheck.cache.tpf_dir}</code>. Later
                  single-event checks add their own files to the same cache.
                </p>
              )}
              <p className="mt-2">
                Limits: the PSF fit uses the target PSF plus two gradients, so large offsets over-shoot and the
                centroid error ignores the dx–dy covariance (a few per cent); several transits fall in gaps or outside
                the covered sector window; and an <em>on_target</em> verdict only means no off-target source was found
                within this test&apos;s precision. No candidate is a confirmed planet.
              </p>
            </div>
          </div>
        </section>
      )}

      {/* Single-transit and long-period search */}
      {longSearch && (
        <section id="longsearch" className="mt-16 scroll-mt-24">
          <div className="border-b rule-strong pb-4">
            <h2 className="font-display text-4xl text-mist-50">Single-transit and long-period search</h2>
            <p className="mt-2 max-w-3xl text-sm leading-relaxed text-mist-400">
              The periodic search only finds dips that repeat many times. This stage scans every cached 2-minute sector
              of the {longSearch.scope.n_stars} flagged stars without assuming a period, measures each individual dip,
              and tests whether two clean dips could come from the same long-period object.
            </p>
          </div>

          <div className="mt-6 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            {[
              {
                label: "Sectors searched",
                value: fmtNum(longSearch.scope.n_sectors_searched),
                hint: `${fmtCompact(longSearch.scope.n_cadences)} cadences · sectors ${longSearch.scope.sectors[0]}–${longSearch.scope.sectors[longSearch.scope.sectors.length - 1]}`,
              },
              {
                label: "Events at SNR ≥ 7",
                value: fmtNum(longSearch.counts.n_events_snr_ge_7),
                hint: `${fmtNum(longSearch.counts.n_events_matched_existing_ephemeris)} predicted by existing ephemerides`,
              },
              {
                label: "Single-transit candidates",
                value: fmtNum(longSearch.counts.n_single_transit_candidates),
                hint: `${longSearch.counts.n_events_common_mode} common-mode suspects, ${longSearch.counts.n_events_trend_suspect} trend suspects, ${longSearch.counts.n_events_known_star_dip} on known stars`,
              },
              {
                label: "New long-period candidates",
                value: fmtNum(longSearch.counts.n_new_long_period_candidates),
                hint: `${longSearch.counts.n_long_period_candidates} long-period pairs in total`,
              },
            ].map((s) => (
              <div key={s.label} className="panel rounded-xl p-4">
                <p className="text-xs text-mist-400">{s.label}</p>
                <p className="tnum mt-1 font-display text-3xl text-mist-50">{s.value}</p>
                <p className="mt-1 text-[11px] leading-relaxed text-mist-500">{s.hint}</p>
              </div>
            ))}
          </div>

          <div className="mt-6 grid gap-6 lg:grid-cols-12">
            <div className="min-w-0 space-y-4 text-sm leading-relaxed text-mist-300 lg:col-span-7">
              <div>
                <h3 className="font-display text-2xl text-mist-50">How one dip is measured</h3>
                <ol className="mt-3 list-decimal space-y-2 pl-5 marker:text-mist-500">
                  <li>Each sector is detrended with a long 1.8-day masked Savitzky–Golay filter (5 passes; dips below −2σ and flares above +4σ are masked; gaps longer than 0.4 days split the curve). This keeps dips up to 12 hours long.</li>
                  <li>A box matched filter scans durations from 0.96 to 12 hours with out-of-transit sidebands on both sides. The noise comes from the scatter of the depth array itself, and a peak needs matched-filter SNR ≥ 3.5 and a positive box depth in the standard 0.75-day flattened residual.</li>
                  <li>The strongest peaks per sector (top 6) and per star (top 15) are each fitted from every duration in the 0.96–12 hour grid with a trapezoid plus a linear baseline. The valid fit with the highest local-depth SNR is kept. An event needs at least 60% in-transit coverage, both wings present and at least 10 cadences on each side.</li>
                  <li>The local depth, its error and SNR are measured on the detrended curve, and again on the standard 0.75-day residual. An event enters the reported list at local SNR ≥ 7.</li>
                </ol>
              </div>
              <div>
                <h3 className="font-display text-2xl text-mist-50">What gets rejected</h3>
                <p className="mt-2">
                  Events are classified in a fixed priority order: already predicted by an existing ephemeris
                  (primary or secondary phase of the main signal, the refined extension ephemeris, every extension
                  candidate and every BLS peak) → common-mode suspect → trend suspect → off-target blend → dip on
                  a known object → eclipsing-binary-like dip → single-transit candidate. All 356 survey stars are
                  searched in this stage: the 163 flagged stars use every cached sector, and the 193 unflagged stars
                  were downloaded and processed for Sectors 108–109 (386 sectors, 1,185 total). The unflagged stars
                  have no stored ephemerides, so only common-mode, trend, centroid and shape checks can reject them.
                </p>
                <ul className="mt-3 space-y-2">
                  <li><strong className="text-mist-100">Existing ephemeris:</strong> tolerance is max(1.2 × duration, 0.5 × (longer of ephemeris and event duration) + 0.01, 0.06) days. {longSearch.counts.n_events_matched_existing_ephemeris} of {longSearch.counts.n_events_snr_ge_7} events (on {longSearch.validation?.existing_ephemeris.n_stars_matched ?? "many"} stars) are already predicted.</li>
                  <li><strong className="text-mist-100">Common mode:</strong> shallow events (depth &lt; 2%) with SNR ≥ 5 on non-known stars form a pool; an event is flagged when at least 3 distinct stars in the same sector dim within ±0.5 days. {longSearch.counts.n_events_common_mode} events are flagged.</li>
                  <li><strong className="text-mist-100">Trend veto:</strong> the dip must have a positive, matching-duration box depth in the standard 0.75-day flattened residual. Events longer than 0.27 days also need residual SNR ≥ 2 and ratio ≥ 0.15; shorter events need residual SNR ≥ 0.5. {longSearch.counts.n_events_trend_suspect} events fail this test.</li>
                  <li><strong className="text-mist-100">Centroid:</strong> a single-event centroid shift above 4σ with an offset above 0.02 pixel (≈ 0.4″) is a hard blend rejection; above 4σ with a smaller offset is a warning. {longSearch.counts.n_events_blend_or_off_target} events end in this class because existing-ephemeris matches take priority; {lsHardCentroid} existing-signal events also carry a hard centroid flag.</li>
                </ul>
              </div>
              {longSearch.single_transit_candidates.length > 0 && (
                <div className="panel rounded-2xl p-5">
                  <p className="text-[11px] font-medium uppercase tracking-[0.16em] text-mist-500">
                    Single-transit candidate{longSearch.single_transit_candidates.length === 1 ? "" : "s"} (not confirmed)
                  </p>
                  {longSearch.single_transit_candidates.map((cand) => {
                    const px = singleEventPixel?.candidates.find((c) => c.id === cand.id) ?? null;
                    return (
                    <div key={`${cand.id}-${cand.sector}-${cand.tc_btjd}`} className="mt-2">
                      <h3 className="font-display text-2xl text-mist-50">
                        {cand.id} · Sector {cand.sector}{" "}
                        <Link
                          href={`/events/${cand.id}?sector=${cand.sector}`}
                          className="link-underline font-sans text-xs font-semibold text-signal-200"
                        >
                          Open event viewer →
                        </Link>
                      </h3>
                      <p className="tnum mt-1 text-xs text-mist-400">
                        TIC {cand.tic} · BJD {fmtNum(cand.tc_btjd, 3)} · {fmtNum(cand.duration_hours, 2)} h · depth{" "}
                        {fmtNum(cand.depth_ppm, 0)} ± {fmtNum(cand.depth_err_ppm, 0)} ppm · SNR {fmtNum(cand.snr, 1)}σ
                      </p>
                      <p className="mt-2 text-xs leading-relaxed text-mist-300">
                        Standard residual depth {fmtNum(cand.resid_depth_ppm ?? 0, 0)} ppm ({fmtNum(cand.resid_ratio ?? 0, 2)}×,{" "}
                        {fmtNum(cand.resid_snr ?? 0, 1)}σ); half ratio {fmtNum(cand.half_ratio, 2)}; ingress fraction{" "}
                        {fmtNum(cand.ingress_frac, 2)}; centroid offset {fmtNum(cand.centroid?.offset_px ?? 0, 3)} px ({" "}
                        {fmtNum(cand.centroid?.significance ?? 0, 1)}σ); {cand.n_coincident - 1} other flagged star
                        {cand.n_coincident - 1 === 1 ? "" : "s"} in the window (`n_coincident` = {cand.n_coincident},
                        including itself); implied radius {fmtNum(cand.implied_radius_rjup ?? 0, 2)} R♃ ({" "}
                        {fmtNum(cand.implied_radius_rearth ?? 0, 2)} R⊕) if the dip is on the target. Star label:{" "}
                        <code>{cand.star_label}</code>; flags: {cand.flags.length ? cand.flags.join(", ") : "none"}.{" "}
                        {cand.flags.includes("v_shaped_mild")
                          ? "The mild V-shape is a warning, not a rejection at this depth. "
                          : ""}
                        Follow-up is needed; this is not a planet.
                      </p>
                      {px && (
                        <div className="mt-3 rounded-xl border hairline bg-night-950/40 p-3">
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <p className="text-[11px] font-medium uppercase tracking-[0.16em] text-mist-500">
                              Pixel-level difference image · one Sector {px.sector} epoch
                            </p>
                            <PixelVerdictBadge verdict={px.verdict} />
                          </div>
                          <dl className="mt-2 grid grid-cols-2 gap-x-4 gap-y-2 sm:grid-cols-4">
                            <div>
                              <dt className="text-[11px] text-mist-500">Pixel amplitude</dt>
                              <dd className="tnum mt-0.5 text-xs font-semibold text-mist-50">
                                {px.amplitude_ppm != null
                                  ? `${fmtNum(px.amplitude_ppm, 0)} ± ${fmtNum(px.amplitude_err_ppm ?? 0, 0)} ppm`
                                  : "—"}
                              </dd>
                            </div>
                            <div>
                              <dt className="text-[11px] text-mist-500">Pixel SNR</dt>
                              <dd className="tnum mt-0.5 text-xs font-semibold text-mist-50">
                                {px.amplitude_snr != null ? `${fmtNum(px.amplitude_snr, 1)}σ` : "—"}
                              </dd>
                            </div>
                            <div>
                              <dt className="text-[11px] text-mist-500">Centroid offset</dt>
                              <dd className="tnum mt-0.5 text-xs font-semibold text-mist-50">
                                {px.offset_px != null
                                  ? `${fmtNum(px.offset_px, 2)} ± ${fmtNum(px.offset_err_px ?? 0, 2)} px`
                                  : "—"}
                              </dd>
                              {px.offset_arcsec != null && (
                                <p className="tnum mt-0.5 text-[11px] text-mist-500">
                                  {fmtNum(px.offset_arcsec, 1)}″ ± {fmtNum(px.offset_err_arcsec ?? 0, 1)}″ ({
                                    fmtNum(px.offset_snr ?? 0, 1)
                                  }σ)
                                </p>
                              )}
                            </div>
                            <div>
                              <dt className="text-[11px] text-mist-500">Cadences · controls</dt>
                              <dd className="tnum mt-0.5 text-xs font-semibold text-mist-50">
                                {px.in_transit ? `${px.in_transit.used} / ${px.in_transit.expected}` : "—"} ·{" "}
                                {px.sectors[0]?.n_controls ?? "—"}
                              </dd>
                              {px.in_transit?.coverage != null && (
                                <p className="tnum mt-0.5 text-[11px] text-mist-500">
                                  {fmtNum(px.in_transit.coverage * 100, 1)}% in-transit used
                                </p>
                              )}
                            </div>
                          </dl>
                          <p className="mt-2 text-xs leading-relaxed text-mist-300">
                            The same per-pixel linear time + POS_CORR1/2 detrending and PSF + gradients + background
                            fit used for the periodic candidates was run at the single event epoch (period fixed to one
                            epoch). {px.verdict === "inconclusive"
                              ? "The fitted amplitude is below the 3σ detection threshold, so this screen cannot confirm that the dip is on the target star; it is not evidence for an off-target source."
                              : px.verdict === "off_target"
                                ? "The fitted dimming source is offset from the target star."
                                : "The fitted dimming source agrees with the target star within this test's precision, which does not confirm a planet."}{" "}
                            The {px.sectors[0]?.n_controls ?? 0} random control epochs give a{" "}
                            {fmtNum(px.amplitude_err_ppm ?? 0, 0)} ppm amplitude error, compared with the{" "}
                            {fmtNum(px.sectors[0]?.formal_amplitude_err_ppm ?? 0, 0)} ppm formal out-of-transit error; the
                            control-epoch calibration is the larger, more conservative error and sets the verdict. The
                            light-curve event has SNR {fmtNum(cand.snr, 1)}σ at one {fmtNum(cand.duration_hours, 2)}-hour epoch,
                            and the centroid offset is {fmtNum(px.offset_px ?? 0, 2)} ± {fmtNum(px.offset_err_px ?? 0, 2)} px
                            ({fmtNum(px.offset_snr ?? 0, 1)}σ) on a {fmtNum(px.pixel_scale_arcsec ?? 0, 2)}″ pixel scale. Only
                            `QUALITY == 0` cadences with finite flux and pointing are used; {px.in_transit?.manual_exclude ?? 0}{" "}
                            manual-exclude (quality bit 8) and {px.in_transit?.other_quality ?? 0} other-quality cadences are
                            counted but not fitted. Sector {px.sector} TPF{" "}
                            <code>{px.sectors[0]?.tpf_file ?? "—"}</code> ({px.sectors[0]?.tpf_source ?? "—"}); data are in{" "}
                            <a href="/data/single_event_pixel.json" className="link-underline">single_event_pixel.json</a>.
                          </p>
                        </div>
                      )}
                    </div>
                    );
                  })}
                </div>
              )}
            </div>

            <div className="min-w-0 space-y-6 lg:col-span-5">
              <div>
                <h3 className="font-display text-2xl text-mist-50">Long-period pairing</h3>
                <p className="mt-2 text-sm leading-relaxed text-mist-300">
                  Two clean events (SNR ≥ 7, residual and centroid checks passed, no existing-ephemeris match) on the
                  same star with Δt ≥ {fmtNum(Number(longSearch.settings.long_period_min_days), 0)} days are paired when
                  their durations agree within a factor {fmtNum(Number(longSearch.settings.duration_ratio_for_pair), 1)}{" "}
                  and their depths within max(3σ, 35%). Every alias P = Δt / n ≥ 20 days is tested: the epoch is
                  measured whenever it falls inside observed data. A covered epoch must show a dip with SNR ≥ 2 and a
                  depth between 0.33× the pair mean minus 2σ and 2.5× the pair mean plus 3σ. One missing covered
                  epoch refutes the alias; at least one extra consistent epoch makes it “supported”; otherwise it
                  stays “pair only”. Up to three supported periods are kept per star, or one pair-only period with its
                  aliases.
                </p>
                <p className="mt-3 text-sm leading-relaxed text-mist-400">
                  {longSearch.counts.n_long_period_candidates === 0
                    ? "Result: no long-period candidate survived the pairing and covered-epoch checks."
                    : `Result: ${longSearch.counts.n_long_period_candidates} long-period pairs; ${longSearch.counts.n_new_long_period_candidates} are not predicted by an existing ephemeris. ${longSearch.counts.n_new_long_period_candidates === 0 ? `All pairs are on known objects (${longSearch.long_period_candidates.map((c) => `${c.id}: ${c.status}`).join(", ")}); no new long-period candidate survives.` : ""}`}{" "}
                  Events already matched to a known ephemeris are not paired, because any long period built from them
                  would be an alias of the known signal.
                </p>
              </div>
              {lsInj && (
                <div className="panel rounded-2xl p-5">
                  <h3 className="font-display text-2xl text-mist-50">Injection–recovery of single dips</h3>
                  <p className="mt-1.5 text-xs leading-relaxed text-mist-400">
                    Box dips injected at {lsInj.positions_fraction.length} positions in each of {lsInj.n_sectors} real
                    cached sectors ({lsInj.n_sectors * lsInj.positions_fraction.length} trials per depth and
                    duration, {lsInj.n_sectors * lsInj.positions_fraction.length * lsInj.durations_hours.length}{" "}
                    per depth). Every matched-filter peak is fitted from every duration in the 0.96–12 h grid and
                    the highest-SNR valid fit is kept. Recovery needs the right time, a fitted duration within 0.5–1.8×
                    and SNR ≥ 7. A recovery is excluded as a background coincidence when the un-injected sector at the
                    same time and duration also has SNR ≥ 7 and at least half the recovered depth. Clean also needs
                    the residual and real centroid tests to pass.
                  </p>
                  <div className="mt-4 overflow-x-auto thin-scroll">
                    <table className="w-full min-w-[420px] border-collapse text-left text-sm">
                      <thead>
                        <tr className="text-[11px] text-mist-400">
                          <th scope="col" className="py-2 pr-3 font-semibold">Depth</th>
                          <th scope="col" className="px-3 py-2 font-semibold">Recovered</th>
                          <th scope="col" className="py-2 pl-3 font-semibold">Clean</th>
                        </tr>
                      </thead>
                      <tbody>
                        {lsInj.summary.map((row) => (
                          <tr key={row.depth_ppm} className="border-t hairline">
                            <td className="tnum py-2 pr-3 text-mist-100">{fmtNum(row.depth_ppm, 0)} ppm</td>
                            <td className="tnum px-3 py-2 text-mist-100">
                              {row.n_recovered} / {row.n} ({floorPct(row.rate, 1)})
                            </td>
                            <td className="tnum py-2 pl-3 text-mist-300">
                              {row.n_clean} / {row.n} ({floorPct(row.clean_rate, 1)})
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                  <p className="mt-3 text-[11px] leading-relaxed text-mist-500">
                    Single-dip sensitivity is still limited: the 10 sampled sectors have median noise near 1000 ppm per
                    2-minute cadence. In this run {lsBackgroundExcluded} recoveries already present in the un-injected
                    baseline were excluded as background coincidences, and {lsBackgroundSites} pre-existing background
                    sites were counted at the true injected time and duration before any detection cut and independent of
                    the peak scan (still using the same detrending and local-depth thresholds).{" "}
                    {lsAtt && lsAtt.rows.length === 3
                      ? `A direct 12-hour injection check (${lsAtt.depths_ppm.join("/")} ppm, n = ${lsAtt.rows[0].n} per window) gives median recovered depth fractions of ${fmtNum(lsAtt.rows[0].median_depth_fraction ?? 0, 2)} at 1.8 d, ${fmtNum(lsAtt.rows[1].median_depth_fraction ?? 0, 2)} at 2.4 d and ${fmtNum(lsAtt.rows[2].median_depth_fraction ?? 0, 2)} at 3.0 d, while matched-filter peaks at the injected time are ${lsAtt.rows[0].n_peak}/${lsAtt.rows[0].n}, ${lsAtt.rows[1].n_peak}/${lsAtt.rows[1].n} and ${lsAtt.rows[2].n_peak}/${lsAtt.rows[2].n}. Wider windows preserve more depth but recover no more peaks, so the 1.8-day window is kept.`
                      : ""}{" "}
                    This search does not replace the stacked periodic pipeline.
                  </p>
                </div>
              )}
              <div className="panel rounded-2xl p-5">
                <h3 className="font-display text-2xl text-mist-50">Multi-sector combining and candidate ranking</h3>
                <p className="mt-2 text-sm leading-relaxed text-mist-300">
                  Every star is searched in all of its cached sectors. For a single-transit candidate, the other
                  sectors of the same star are checked for a dip with matching depth and duration; the candidate
                  payload records the sectors searched, matching sectors, whether another sector covers the event
                  time, and a plain false-alarm statement. A clean matching dip in k other independent sectors lowers
                  the false-alarm probability roughly from p to p^(k+1); a missing dip does not lower it when the other
                  sector does not cover the event time. Dips already matched to an existing ephemeris, and flagged or
                  trend-vetoed matches, are recorded separately and are not counted as independent support. Candidate
                  scores run from 0 to 100 and add points for local SNR, residual consistency, an on-target centroid,
                  planet-like shape and multi-sector matches; for pairs a weak extra epoch (SNR below 5 or depth below
                  half the pair mean) earns 3 points instead of 10. Each score has a per-candidate range from plus or
                  minus one sigma measurement uncertainty in local SNR and residual SNR (single transits) or extra-epoch
                  depth and SNR (pairs); flags, centroid status, multi-sector counts and labels stay fixed. The range is
                  a ranking aid, not a probability. A duplicate row for the same event (same sector and mid-time) is
                  skipped, and expected sectors with no searched light curve are listed as missing rather than counted
                  as no support. The multi-sector check sees only the events kept per star by the search (up to 15
                  strongest peaks), so a faint matching dip in another sector could be dropped before the check.
                </p>
                <p className="mt-3 text-xs leading-relaxed text-mist-400">
                  {longSearch?.candidate_ranking?.length
                    ? longSearch.candidate_ranking.map((r) =>
                        `#${r.rank} ${r.id} (${r.kind === "single_transit" ? `Sector ${r.sector}` : `trial P ${fmtNum(r.period_days ?? 0, 3)} d, dip gap ${fmtNum(r.dt_days ?? 0, 2)} d`}, score ${fmtNum(r.score, 1)} [${fmtNum(r.score_low, 1)}–${fmtNum(r.score_high, 1)}]): ${r.survives_reason} Main risk: ${r.main_risk}`
                      ).join(" ")
                    : "No candidate survived to rank in this run."}
                </p>
                <p className="mt-3 text-xs leading-relaxed text-mist-500">
                  The score is a transparent ranking aid, not a probability and not a planet confirmation. It does not
                  use the candidate label. Every single-transit and long-period candidate appears in the dashboard
                  ranking with its score range, the reason it survives and the main reason it could be wrong. Ranked
                  single-transit candidates link to an interactive event viewer with the light curve, dip marker,
                  pixel-centroid check and follow-up plan (pixel-centroid priority first, radial velocity second).
                </p>
              </div>
              <div className="panel rounded-2xl p-5">
                <h3 className="font-display text-2xl text-mist-50">Data integrity pass</h3>
                <p className="mt-2 text-sm leading-relaxed text-mist-300">
                  Risks checked: an injected test signal must be found by the search and classification path; the
                  background count must not become zero through a filtering bug; stored scores must match a fresh
                  recompute for every candidate; multi-sector checks must not count one event twice and must report a
                  missing expected sector as missing, not as no support; and a payload write must not drop a candidate
                  or change its evidence. Fixes: a strong 5000 ppm injection in a sector with no existing ephemeris is
                  run through scan, multi-duration refinement, the SNR cut, the background check, existing-ephemeris
                  matching, residual and centroid flags and classification; background sites are counted before any
                  detection cut and independent of the peak scan (still using the same detrending and local-depth
                  thresholds); a pre-existing injected dip probes the background gate; every ranking row is recomputed
                  from candidate fields and compared with stored scores, ranges and reasons; an evidence fingerprint
                  (SHA-256 of every candidate field except derived ranking fields), a pre-write snapshot of the
                  candidate set, evidence, events, counts and ranking, and internal count checks run before every
                  payload write, which refuses a dropped candidate or changed evidence, events or counts; multi-sector
                  matching skips duplicate sector and mid-time rows, derives expected sectors for flagged stars from
                  `sectors_used` plus `extension.extra_sectors_expected`, and carries explicit `missing_sectors` plus a
                  `single_sector_missing_data` support value; the sensitivity pass records its alternatives and
                  keeps the baseline unless background counts do not rise and 300–1200 ppm recovery improves; the
                  selected config is wired into the search before the star scan and drives detrending and aperture,
                  with a regression test that a chosen window or aperture changes the output; every candidate has a
                  sector-by-sector coverage map that marks missing and short sectors (under 60% of a normal cadence
                  count or under 75% of a 27.4-day span); every shared payload is written into a versioned pair
                  folder and switched with one atomic `current` pointer, so a hard kill leaves the old pair or the
                  new pair, never a mismatched pair, and `rollback_pair` returns to the previous pair; every CLI
                  command checks that canonical and dashboard copies match byte for byte. The off-target single event can never
                  show as a planet confirmation: the viewer, follow-up plan and dashboard set
                  `planet_confirmation: false`, use status `off_target_not_a_planet_confirmation`, and state that it
                  is not a planet confirmation. OSO-273 (off target) puts imaging first and holds radial velocity; the
                  follow-up plan and viewer checks are covered by `npm run test:viewer`.
                  The payload flag covers only the strong-injection and background-gate probes; score recompute, write
                  guard, multi-sector dedupe, coverage maps, config wiring, second-look checks and reload determinism
                  are checked by the tests.
                </p>
                <p className="mt-3 text-xs leading-relaxed text-mist-400">
                  {lsIntegrity
                    ? `Probe result: strong injection ${lsIntegrity.strong_injection_probe.n_found}/${lsIntegrity.strong_injection_probe.n_probes} found in Sector ${lsIntegrity.strong_injection_probe.sector ?? "—"} (TIC ${lsIntegrity.strong_injection_probe.tic ?? "—"}); background gate ${lsIntegrity.background_gate_probe.passed ? "passed" : "failed"}; overall ${lsIntegrity.passed ? "passed" : "failed"}.`
                    : "Probe result is unavailable in this build."}
                </p>
                {longSearch?.validation?.sensitivity_pass && (
                  <p className="mt-2 text-xs leading-relaxed text-mist-400">
                    Sensitivity pass: selected {longSearch.validation.sensitivity_pass.selected}. Variants:{" "}
                    {longSearch.validation.sensitivity_pass.variants.map((v) => `${v.name} (${v.decision}: ${v.reason})`).join("; ")}.
                    A variant is kept only if its background count and background sites do not rise at any tested
                    depth, 300–1200 ppm recovery does not fall, and it raises recovery at one of those depths. The
                    accepted variant becomes the active search config for the next scan; this round only `det_6.75`
                    (pool 3.5σ, detection 6.75σ) passed, with recovery 2 / 17 / 54 / 70 per 120 injections at
                    300 / 600 / 1200 / 2400 ppm and unchanged background counts (5 / 7 / 6 / 7), while all five
                    variants that lowered the pool cut raised background counts and were rejected.
                  </p>
                )}
                {secondLook && (
                  <p className="mt-2 text-xs leading-relaxed text-mist-400">
                    Second-event follow-up: Sectors 108 and 109 were re-searched for repeats of OSO-273 and OSO-045
                    with the baseline cuts. Repeat candidates: {secondLook.repeat_checks.map((c) => `${c.id} ${c.n_repeat_candidates}`).join(", ")}.
                    A similar dip near OSO-273 (BJD 4305.06) and a sub-threshold dip near OSO-045 (BJD 4296.54)
                    coincide with many stars and are flagged as common mode, so neither counts as a repeat and
                    neither candidate is confirmed. The validated `{secondLook.thresholds_validation.selected}` config
                    was used to re-search the {secondLook.unflagged_search.n_stars} unflagged stars in their{" "}
                    {secondLook.unflagged_search.n_sectors_searched} cached sectors; it found{" "}
                    {secondLook.unflagged_search.n_new_events_vs_canonical} new events between the 6.75 and 7.0 SNR
                    cuts (all common-mode suspects, with 0 new single-transit candidates). These are reported as
                    lower-threshold follow-up targets with `promoted: false` and are not added to the canonical
                    ranking or counts.
                  </p>
                )}
                {secondLook && secondLook.extended_validation && (
                  <p className="mt-2 text-xs leading-relaxed text-mist-400">
                    This round: pair writes use a versioned pair folder and one `current` pointer, tested with a
                    hard kill between copies and at the pointer switch, rollback, legacy migration and mismatch
                    repair (untested: real power loss, non-atomic filesystems, a Windows checkout without symlink
                    permission and two racing writers). `oso rollback &lt;payload&gt;` switches one payload pair back
                    one version, verifies the pair, appends a run history snapshot for the rolled-back state, and
                    restores the old pair if any step fails; `run_history.json` is append-only and cannot be rolled
                    back. `oso changes` prints the SHA-256 hash of every payload, what changed since the previous
                    snapshot, and an out-of-step warning; the dashboard layout shows a history alert when a payload
                    hash differs from the newest snapshot. Cross-star common-mode maps:{" "}
                    {secondLook.common_mode_maps.length} maps (10 new lower-threshold dips and 2 excluded similar
                    dips), all matching the reported coincidence count; a count match does not prove a physical
                    common source. Review queue: `review_queue.json` exports{" "}
                    {reviewQueue?.counts.n_entries ?? 0} new dip(s), {" "}
                    {reviewQueue?.counts.n_single_transit_candidates ?? 0} single-transit candidate(s), with{" "}
                    {reviewQueue?.counts.n_entries_with_common_mode_map ?? 0} attached common-mode map(s); every row
                    forces `promoted: false`, `planet_confirmation: false`, a guard, and a pixel verdict block.
                    Widened extended validation: {secondLook.extended_validation.grid.n_sectors} real cached sectors
                    (10 pinned plus {secondLook.extended_validation.grid.n_random_sectors ?? "random"} drawn with
                    fixed seed {secondLook.extended_validation.grid.sector_draw?.seed ?? "—"}),{" "}
                    {secondLook.extended_validation.grid.positions_fraction.length} positions, {" "}
                    {secondLook.extended_validation.grid.durations_hours.length} durations, {" "}
                    {secondLook.extended_validation.grid.depths_ppm.length} depths and{" "}
                    {secondLook.extended_validation.grid.n_variants_tested ?? "all"} variants (baseline, selected and
                    rejected), plus a noisy-tier stress pass over{" "}
                    {secondLook.extended_validation.grid.noisy_stress?.n_sectors ?? 0} noisy sectors at{" "}
                    {secondLook.extended_validation.grid.noisy_stress?.positions_fraction?.length ?? 0} positions and{" "}
                    {secondLook.extended_validation.grid.noisy_stress?.depths_ppm?.join("/") ?? "150/300/600"} ppm.
                    The pinned grid alone selects the variant; rejected variants passing the wider grid:{" "}
                    {(secondLook.extended_validation.rejected_variants_passing_extended ?? []).join(", ") || "none"}.
                    Accepted: {secondLook.extended_validation.accepted ? "yes" : "no"} ({" "}
                    {secondLook.extended_validation.comparison.decision}:{" "}
                    {secondLook.extended_validation.comparison.reason}). The draw (seed, population SHA-256, drawn
                    keys and rows) is stored in the payload and in each run history snapshot so the same row set can
                    be redrawn. Every new event has `planet_confirmation: false`, `promoted: false` and a pixel
                    verdict: single-transit candidates run the single-event pixel check and open a separate guarded
                    review page (`/review`, `/review/[key]`) that always shows the pixel verdict and the
                    not-a-confirmation guard; other events show `not_applicable`. The real TPF pixel path for a new
                    single-transit candidate was mocked in tests because this run found none. The review page was
                    checked in a browser with a route-mocked candidate and a malformed confirmation payload. Payload
                    schema checks (`web/lib/payloadVersion.ts`) make an old or malformed payload fail with a clear
                    `payload-error-banner` instead of showing a wrong number; only top-level keys are checked, and
                    old secondlook payloads (v2 and older) must be regenerated to v3. Browser tests save a
                    full-page failure screenshot to `web/test-results/`, uploaded by CI with the server log; GitHub
                    Actions itself was not run here.
                  </p>
                )}
                {lsIntegrity && (
                  <p className="mt-2 text-[11px] leading-relaxed text-mist-500">
                    Could not test: {lsIntegrity.not_tested.join(" ")}
                  </p>
                )}
                <p className="mt-2 text-[11px] leading-relaxed text-mist-500">
                  Could not test in the data-integrity pass: the write guard checks candidates, evidence, events and
                  counts inside one process; the pair pointer survives a simulated hard kill between copies and at
                  the pointer switch, but real power loss, non-atomic filesystems, Windows symlinks and racing
                  writers are not tested; it cannot detect a candidate missing before its snapshot (upstream data
                  loss); multi-sector dedupe and expected-sector reporting are tested on synthetic rows because the
                  canonical cache has every expected sector and no duplicate event; the phone-width browser test
                  checks the ranking panel layout, coverage chips, score range and the `/changes` page, and
                  `npm run test:viewer` checks both viewer pages in desktop Chromium, but no other browsers or very
                  small screens; the pinned lower-threshold validation covers 10 pinned sectors and its injection
                  grid, while widened extended validation covers 18 real cached sectors (10 pinned plus 8 drawn with
                  a fixed seed, recorded for redraw), 4 positions, 6 durations and 5 depths, all pinned variants
                  (including rejected ones) and a noisy-tier stress pass, with low recovery expected in the noisy
                  tier and at 150 ppm; the flagged and unflagged candidate pixel path was tested with a mocked
                  checker because no new single-transit candidate was found, rollback was tested with simulated
                  failures but not a real disk fault, the review page was tested in Chromium with a mocked queue
                  payload, the payload-error banner was not viewed against a corrupt payload in a browser, and the
                  CI screenshot upload was checked by workflow content only.
                </p>
              </div>
            </div>
          </div>
        </section>
      )}

      {/* Global period-alias and harmonic search */}
      {aliasSearch && (
        <section id="aliassearch" className="mt-16 scroll-mt-24">
          <div className="border-b rule-strong pb-4">
            <h2 className="font-display text-4xl text-mist-50">Global period-alias and harmonic search</h2>
            <p className="mt-2 max-w-3xl text-sm leading-relaxed text-mist-400">
              The extended-baseline stage refines each 54-day period only within ±1.5% in frequency, so a signal at a
              harmonic, submultiple or sampling-window alias stays out of reach. This diagnostic stage re-searches
              every star labelled <code>inconsistent_signal</code> over all its cached sectors without that restriction,
              to resolve signals such as OSO-045 (TIC 78055898). It does not change any label.
            </p>
          </div>

          <div className="mt-6 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            {[
              {
                label: "Inconsistent signals searched",
                value: fmtNum(aliasSearch.counts.n_stars),
                hint: `${fmtNum(aliasSearch.scope.n_sectors_searched)} sectors · ${fmtCompact(aliasSearch.scope.n_cadences)} cadences · baselines ${fmtNum(aliasSearch.scope.baseline_min_days ?? 0, 0)}–${fmtNum(aliasSearch.scope.baseline_max_days ?? 0, 0)} d`,
              },
              {
                label: "Alias and harmonic periods",
                value: fmtNum(aliasSearch.counts.n_candidates_tested),
                hint: `${aliasSearch.counts.n_original_ephemeris_candidates} match the stored ephemeris within 0.5% and are excluded`,
              },
              {
                label: "Consistent new periods",
                value: fmtNum(aliasSearch.counts.n_resolved_period),
                hint: "strict epoch, sector, off-phase and original-dip capture cuts",
              },
              {
                label: "Resolved variability · unresolved",
                value: `${fmtNum(aliasSearch.counts.n_resolved_variability)} · ${fmtNum(aliasSearch.counts.n_unresolved)}`,
                hint: "coherent smooth variability · neither test passed; labels unchanged",
              },
            ].map((s) => (
              <div key={s.label} className="panel rounded-xl p-4">
                <p className="text-xs text-mist-400">{s.label}</p>
                <p className="tnum mt-1 font-display text-3xl text-mist-50">{s.value}</p>
                <p className="mt-1 text-[11px] leading-relaxed text-mist-500">{s.hint}</p>
              </div>
            ))}
          </div>

          <div className="mt-6 grid gap-6 lg:grid-cols-12">
            <div className="min-w-0 space-y-4 text-sm leading-relaxed text-mist-300 lg:col-span-7">
              <div>
                <h3 className="font-display text-2xl text-mist-50">How the search works</h3>
                <ol className="mt-3 list-decimal space-y-2 pl-5 marker:text-mist-500">
                  <li>
                    <strong className="text-mist-100">Coherent variability.</strong> Every cached sector is stitched and
                    the raw flux is binned to 20 minutes. A global Lomb–Scargle periodogram over 0.05–30 days with
                    frequency step 1/(5 × baseline) finds the top peak; a 61-point fine grid refines it to P_var. In each
                    sector a Fourier series at P_var (fundamental + 4 harmonics, 4σ clipped) measures the fundamental
                    amplitude and phase. A star counts as coherent variability only when the power at P_var is ≥{" "}
                    {fmtNum(Number(aliasSearch.settings.var_min_power), 2)}, the median sector amplitude is ≥{" "}
                    {fmtNum(Number(aliasSearch.settings.var_min_amplitude_ppm), 0)} ppm, the fit explains ≥{" "}
                    {fmtNum(Number(aliasSearch.settings.var_min_explained) * 100, 0)}% of the raw scatter, the phase
                    scatter is ≤ {fmtNum(Number(aliasSearch.settings.var_max_phase_scatter_deg), 0)}°, and at least 60% of
                    sectors (minimum 2) show the amplitude.
                  </li>
                  <li>
                    <strong className="text-mist-100">Alias and harmonic family.</strong> Base periods are the stored
                    signal, the survey Lomb–Scargle period, the global peak and up to five BLS peaks. Each base yields
                    itself, the ratios ×2, ×3, ×4, ÷2, ÷3, ÷4, 3/2 and 2/3, and sampling-window aliases |1/P ± m/T|
                    for T = 1, 13.7, 27.4 and 365.25 days (m = 1, 2). Periods below 1.3 signal durations (or 0.2 days)
                    and above baseline/2.05 are dropped; near-duplicates within 0.4% are removed.
                  </li>
                  <li>
                    <strong className="text-mist-100">Refine and measure dips.</strong> Each period is refined with a
                    phase-coherent local BLS (±1.5% in frequency) on 10-minute binned residuals, with the trial duration
                    capped at min(signal duration, 0.3 P). Every predicted epoch is measured with a local linear baseline
                    and counted as detected at depth ≥ 2.5σ. A period needs ≥ 3 covered and ≥ 3 detected epochs
                    (detection fraction ≥ {fmtNum(Number(aliasSearch.settings.min_detected_fraction), 2)}), depth SNR ≥{" "}
                    {fmtNum(Number(aliasSearch.settings.min_depth_snr), 0)}, no depth scatter (reduced χ² &gt; 5 with RMS
                    &gt; 25% of the mean), no odd/even mismatch (&gt; 3.5σ and &gt; 15%), no sector mismatch (&gt; 3σ and
                    &gt; 30%) and duration ≤ 0.45 P.
                  </li>
                  <li>
                    <strong className="text-mist-100">Reject harmonic subsets.</strong> The folded residuals are scanned
                    from 2.5 durations after the primary to 2.5 durations before it, skipping 1.5 durations around phase
                    0.5, where the wings of a secondary would bias a box; any dip at SNR ≥{" "}
                    {fmtNum(Number(aliasSearch.settings.off_phase_min_snr), 1)} and depth ≥ 15% of the primary rejects the
                    period. A dip at phase 0.5 is allowed as a secondary eclipse and recorded; it is measured when
                    duration/P &lt; 0.2. A candidate too wide for both tests (duration/P ≥ 0.2) fails as unverifiable.
                    At least 80% of the original detected dips (depth SNR ≥ 3 at the stored ephemeris) must line up with
                    the candidate's primary or secondary phase. Candidates within 0.5% of the stored period are marked as
                    the original ephemeris and never count as a resolution.
                  </li>
                </ol>
              </div>
              <div>
                <h3 className="font-display text-2xl text-mist-50">What was rejected</h3>
                <p className="mt-2">
                  No alias or harmonic period survived: {aliasSearch.counts.n_resolved_period} resolved as a consistent
                  period. The strict off-phase scan and original-dip capture removed the harmonic subsets that had
                  looked locally consistent (for example multiples of the stored period in OSO-041 and OSO-048).
                  The rest fail the base checks: depth scatter or sector consistency, depth SNR, detection fraction,
                  epoch coverage, odd/even mismatch, or match the stored ephemeris itself. Counts per reason (a
                  candidate can have more than one):
                </p>
                <ul className="mt-3 grid gap-x-6 gap-y-1 text-xs sm:grid-cols-2">
                  {aliasRejections.map(([reason, count]) => (
                    <li key={reason} className="flex justify-between gap-2 border-b hairline py-1.5">
                      <span className="text-mist-400">{reason.replaceAll("_", " ")}</span>
                      <span className="tnum font-semibold text-mist-100">{fmtNum(count)}</span>
                    </li>
                  ))}
                </ul>
                <p className="mt-3 text-xs leading-relaxed text-mist-400">
                  Resolved variability: {aliasVariability.map((s) => s.id).join(", ")}. Unresolved:{" "}
                  {aliasUnresolved.map((s) => s.id).join(", ")}. The {aliasUnresolved.length} unresolved stars fail at
                  least one variability cut and have no consistent period; the {aliasVariability.length} variability
                  stars pass every variability cut above. The label <code>inconsistent_signal</code> is unchanged for
                  all {aliasSearch.counts.n_stars} stars.
                </p>
              </div>
            </div>

            <div className="min-w-0 space-y-4 lg:col-span-5">
              {aliasOso045 && (
                <div className="panel rounded-2xl p-5">
                  <p className="text-[11px] font-medium uppercase tracking-[0.16em] text-mist-500">
                    Worked example · resolved as coherent variability, not a planet
                  </p>
                  <h3 className="mt-1 font-display text-2xl text-mist-50">
                    {aliasOso045.id} · TIC {aliasOso045.tic}
                  </h3>
                  <p className="mt-2 text-xs leading-relaxed text-mist-300">
                    The stored signal is a {fmtNum(aliasOso045.signal.period_days, 4)}-day BLS ephemeris with hard flags{" "}
                    {aliasOso045.signal.hard_flags.join(", ")}. All {aliasOso045.n_sectors} cached sectors ({" "}
                    {aliasOso045.sectors.join(", ")}; baseline {fmtNum(aliasOso045.baseline_days, 0)} d) show a coherent
                    smooth signal at {fmtNum(aliasOso045.variability.period_days, 4)} d: Lomb–Scargle power{" "}
                    {fmtNum(aliasOso045.variability.power_at_period, 3)}, median sector amplitude{" "}
                    {fmtNum(aliasOso045.variability.amplitude_ppm, 0)} ppm, {fmtNum(aliasOso045.variability.variation_explained * 100, 1)}%
                    of the raw scatter explained, phase scatter {fmtNum(aliasOso045.variability.phase_scatter_deg ?? 0, 1)}°
                    and amplitude in {aliasOso045.variability.n_sectors_with_amplitude} of{" "}
                    {aliasOso045.variability.n_sectors} sectors (median sector scatter drops from{" "}
                    {fmtNum(aliasOso045.variability.median_sector_rms_before_ppm ?? 0, 0)} to{" "}
                    {fmtNum(aliasOso045.variability.median_sector_rms_after_ppm ?? 0, 0)} ppm).
                  </p>
                  <p className="mt-2 text-xs leading-relaxed text-mist-300">
                    None of the {aliasOso045.period_search.n_candidates} alias or harmonic periods tested (including the
                    ±1.5% refinement window around the stored period) passed. The closest failed candidate at{" "}
                    {fmtNum(aliasOso045.period_search.best_failed?.period_days ?? 0, 3)} d fails depth scatter, and P₀ /
                    P_var = {fmtNum(aliasOso045.variability.p0_ratio ?? 0, 2)} is unrelated to a harmonic. The 12.99-day
                    transit-like dips are therefore not supported: the signal is stellar variability (spots,
                    pulsation or a close binary can all look like this). This is not a planet and the star keeps its
                    original label.
                  </p>
                  <Link href="/candidates/OSO-045" className="link-underline mt-3 inline-flex min-h-8 items-center text-xs font-semibold text-mist-100">
                    Candidate page
                  </Link>
                </div>
              )}
              <div className="panel rounded-2xl p-5">
                <h3 className="font-display text-2xl text-mist-50">Resolved as coherent variability</h3>
                <div className="mt-3 overflow-x-auto thin-scroll">
                  <table className="w-full min-w-[380px] border-collapse text-left text-xs">
                    <thead>
                      <tr className="text-[11px] text-mist-400">
                        <th scope="col" className="py-2 pr-2 font-semibold">Star</th>
                        <th scope="col" className="px-2 py-2 font-semibold">P₀ (d)</th>
                        <th scope="col" className="px-2 py-2 font-semibold">P_var (d)</th>
                        <th scope="col" className="px-2 py-2 font-semibold">Relation</th>
                        <th scope="col" className="py-2 pl-2 font-semibold">Amplitude</th>
                      </tr>
                    </thead>
                    <tbody>
                      {aliasVariability.map((s) => (
                        <tr key={s.id} className="border-t hairline">
                          <td className="py-2 pr-2">
                            <Link href={`/candidates/${s.id}`} className="tnum font-semibold text-mist-100 hover:text-signal-300">
                              {s.id}
                            </Link>
                          </td>
                          <td className="tnum px-2 py-2 text-mist-300">{fmtNum(s.signal.period_days, 4)}</td>
                          <td className="tnum px-2 py-2 font-semibold text-mist-50">{fmtNum(s.variability.period_days, 4)}</td>
                          <td className="px-2 py-2 text-mist-400">{aliasRelationLabel(s.variability.relation_to_signal)}</td>
                          <td className="tnum py-2 pl-2 text-mist-300">{fmtNum(s.variability.amplitude_ppm, 0)} ppm</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                <p className="mt-3 text-[11px] leading-relaxed text-mist-500">
                  Note: P₀ is the stored transit-like period and P_var the fitted smooth-variability period.
                  Variability is not identified physically; no candidate is a confirmed planet.
                </p>
              </div>
            </div>
          </div>
        </section>
      )}

      {/* Follow-up dossiers */}
      {dossiers && dossierList.length > 0 && (
        <section id="dossiers" className="mt-16 scroll-mt-24">
          <div className="border-b rule-strong pb-4">
            <h2 className="font-display text-4xl text-mist-50">Follow-up dossiers for the planet candidates</h2>
            <p className="mt-2 max-w-3xl text-sm leading-relaxed text-mist-400">
              A dossier states what would be needed to test each of the {fmtNum(dossiers.counts.n_candidates)} planet
              candidates: when its transits can be observed from the ground in the next{" "}
              {fmtNum(dossiers.planning.window_days, 0)} days, which observatories can see them, and what
              radial-velocity and high-resolution imaging work is needed. It is a planning aid. It schedules no
              observations, takes no measurements and confirms no planet.
            </p>
          </div>
          <div className="mt-5 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            {[
              { label: "Candidates with a dossier", value: fmtNum(dossiers.counts.n_candidates), hint: "all current planet candidates; no candidate is a confirmed planet" },
              { label: "Observable transits in window", value: fmtNum(dossiers.counts.n_transits_observable_in_window), hint: `of ${fmtNum(dossiers.counts.n_transits_predicted_in_window)} predicted; target altitude ≥ ${fmtNum(dossiers.planning.min_target_altitude_deg, 0)}° and Sun ≤ ${fmtNum(dossiers.planning.max_sun_altitude_deg, 0)}° at mid-transit` },
              { label: "High Gaia RUWE", value: fmtNum(dossiers.counts.n_candidates_with_high_ruwe), hint: `RUWE above ${fmtNum(Number(dossiers.settings.gaia_ruwe_warn), 1)} hints at an unresolved companion` },
              { label: "Gaia neighbour inside the pixel", value: fmtNum(dossiers.counts.n_candidates_with_neighbor_within_pixel), hint: `at least one neighbour within ${fmtNum(Number(dossiers.settings.tess_pixel_arcsec), 0)}″; ${fmtNum(dossiers.counts.n_candidates_with_pixel_warning)} candidates have a non-on-target pixel verdict` },
            ].map((s) => (
              <div key={s.label} className="panel rounded-xl p-4">
                <p className="text-xs text-mist-400">{s.label}</p>
                <p className="tnum mt-1 font-display text-3xl text-mist-50">{s.value}</p>
                <p className="mt-1 text-[11px] leading-relaxed text-mist-500">{s.hint}</p>
              </div>
            ))}
          </div>

          <div className="mt-6 grid gap-6 lg:grid-cols-12">
            <div className="min-w-0 space-y-4 text-sm leading-relaxed text-mist-300 lg:col-span-7">
              <div>
                <h3 className="font-display text-2xl text-mist-50">How the dossier is built</h3>
                <ol className="mt-3 list-decimal space-y-2.5 pl-5 marker:text-mist-500">
                  <li>
                    <strong className="text-mist-100">Transits and visibility.</strong> Predicted mid-transit times are
                    t₀ + E·P, with t₀ stored in BTJD (BJD − 2457000, TDB) and converted to UTC. Transit windows run from
                    mid-transit − half the stored duration to mid-transit + half. Each site uses approximate coordinates
                    and a standard atmosphere refraction model. A transit is observable when the target altitude is ≥{" "}
                    {fmtNum(dossiers.planning.min_target_altitude_deg, 0)}° and the Sun altitude is ≤{" "}
                    {fmtNum(dossiers.planning.max_sun_altitude_deg, 0)}° at predicted mid-transit. Up to{" "}
                    {dossiers.planning.max_transits_listed} next observable transits are listed per candidate, with
                    altitude, airmass and Sun altitude at every site that passes. Weather, moonlight, pointing limits,
                    aperture, instrument availability and telescope time are ignored. Dates assume a constant period;
                    they drift if the period is slightly off or if transit-timing variations exist.
                  </li>
                  <li>
                    <strong className="text-mist-100">Radial velocity.</strong> The stellar mass is estimated from TIC
                    values as M★ = 10^(log g − log10 27400) · R★² in solar units. For a circular, edge-on orbit and a
                    companion much lighter than the star, the velocity semi-amplitude is K = 28.4329 · M★^(−2/3) ·
                    (P/365.25)^(−1/3) m/s for 1 M♃, scaled to 1 and 10 M⊕. The epoch estimate N = ceil[2 · (5 · σ / K₁₀)²]
                    gives a 5σ detection of a 10 M⊕ companion at σ = 1.5 m/s per-epoch precision; the recommendation is
                    max(12, 2N) spectra spread over at least three orbits, including in-transit and out-of-transit
                    points. This needs a high-resolution optical spectrograph with about 1.5 m/s stability (for example
                    ESPRESSO, EXPRES, NEID or MAROON-X). Activity indicators and line bisectors are needed to rule out
                    stellar activity. Stellar mass, activity, rotation and instrument systematics limit real precision:
                    the epoch counts are benchmarks, not guarantees.
                  </li>
                  <li>
                    <strong className="text-mist-100">High-resolution imaging.</strong> The screening benchmark is to
                    detect companions Δmag ≥ {fmtNum(Number(dossiers.settings.imaging_contrast_mag), 0)} at 0.1–1.5″ with
                    speckle or adaptive optics, plus wide-field imaging out to the TESS pixel size (about{" "}
                    {fmtNum(Number(dossiers.settings.tess_pixel_arcsec), 0)}″). Flags combine Gaia RUWE above{" "}
                    {fmtNum(Number(dossiers.settings.gaia_ruwe_warn), 1)}, Gaia neighbours inside{" "}
                    {fmtNum(Number(dossiers.settings.tess_pixel_arcsec), 0)}″ (ΔG &lt;{" "}
                    {fmtNum(Number(dossiers.settings.bright_neighbor_delta_g), 0)} counted as a blend concern), VSX or
                    ASAS-SN variable neighbours inside the pixel, a centroid-shift warning and a non-on-target
                    pixel-level verdict. A neighbour inside the pixel can dilute the transit or cause it; high RUWE
                    hints at an unresolved companion. Real contrast and inner-working-angle requirements depend on the
                    instrument, the star and the conditions.
                  </li>
                </ol>
              </div>
              <p className="text-[11px] leading-relaxed text-mist-500">
                Visibility uses the IERS tables bundled with astropy (no network): predicted UT1 − UTC (about −0.12 s
                in this window) is applied, and polar motion falls back to the table average outside the bundled
                range. The effect on altitude is far below a degree and does not change the screen. It is a rough
                screen for planning, not a scheduling tool. The dossier always recomputes on each run because the
                dates depend on the planning start time.
              </p>
            </div>
            <div className="min-w-0 lg:col-span-5">
              <h3 className="font-display text-2xl text-mist-50">Observatory sites screened</h3>
              <p className="mt-1.5 text-xs leading-relaxed text-mist-400">
                Approximate site coordinates used for the altitude and Sun-altitude screen. Telescope apertures and
                instrument availability are not modelled.
              </p>
              <div className="mt-3 overflow-x-auto thin-scroll">
                <table className="w-full min-w-[380px] border-collapse text-left text-xs">
                  <thead>
                    <tr className="text-[11px] text-mist-400">
                      <th scope="col" className="py-2 pr-3 font-semibold">Site</th>
                      <th scope="col" className="px-3 py-2 font-semibold">Country</th>
                      <th scope="col" className="px-3 py-2 text-right font-semibold">Lat.</th>
                      <th scope="col" className="px-3 py-2 text-right font-semibold">Lon.</th>
                      <th scope="col" className="py-2 pl-3 text-right font-semibold">Elev. (m)</th>
                    </tr>
                  </thead>
                  <tbody>
                    {dossiers.sites.map((s) => (
                      <tr key={s.id} className="border-t hairline">
                        <td className="py-2 pr-3 font-medium text-mist-100">{s.short_name}</td>
                        <td className="px-3 py-2 text-mist-400">{s.country}</td>
                        <td className="tnum px-3 py-2 text-right text-mist-300">{fmtNum(s.latitude_deg, 2)}°</td>
                        <td className="tnum px-3 py-2 text-right text-mist-300">{fmtNum(s.longitude_deg, 2)}°</td>
                        <td className="tnum py-2 pl-3 text-right text-mist-300">{fmtNum(s.elevation_m, 0)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          </div>

          <div className="mt-6 overflow-x-auto thin-scroll">
            <table className="w-full min-w-[980px] border-collapse text-left text-sm">
              <thead>
                <tr className="text-[11px] text-mist-400">
                  <th scope="col" className="py-2 pr-3 font-semibold">Candidate</th>
                  <th scope="col" className="px-3 py-2 font-semibold">Period · depth</th>
                  <th scope="col" className="px-3 py-2 font-semibold">Next observable transit (UTC)</th>
                  <th scope="col" className="px-3 py-2 font-semibold">Observable / predicted</th>
                  <th scope="col" className="px-3 py-2 font-semibold">Best site</th>
                  <th scope="col" className="px-3 py-2 font-semibold">RV K (10 M⊕) · epochs</th>
                  <th scope="col" className="py-2 pl-3 font-semibold">Imaging findings</th>
                </tr>
              </thead>
              <tbody>
                {dossierList.map((d) => {
                  const first = d.transits.next_observable[0] ?? null;
                  return (
                    <tr key={d.id} className="border-t hairline align-top">
                      <td className="py-3 pr-3">
                        <Link href={`/followup#${d.id.toLowerCase()}`} className="tnum font-semibold text-mist-100 hover:text-signal-300">
                          {d.id}
                        </Link>
                        <span className="block text-[11px] text-mist-500">TIC {d.tic}</span>
                      </td>
                      <td className="tnum px-3 py-3 text-mist-300">
                        {fmtPeriod(d.ephemeris.period_days)}
                        <span className="block text-[11px] text-mist-500">{fmtNum(d.ephemeris.depth_ppm, 0)} ppm</span>
                      </td>
                      <td className="px-3 py-3">
                        {first ? (
                          <>
                            <span className="tnum block font-semibold text-mist-50">{fmtUtcDateTime(first.mid_utc)}</span>
                            <span className="block text-[11px] text-mist-400">
                              {first.best_site} · {fmtNum(first.best_altitude_deg, 0)}° · {first.n_sites} site{first.n_sites === 1 ? "" : "s"}
                            </span>
                          </>
                        ) : (
                          <span className="text-mist-500">None in window</span>
                        )}
                      </td>
                      <td className="tnum px-3 py-3 text-mist-300">
                        {fmtNum(d.transits.n_observable_in_window)} / {fmtNum(d.transits.n_predicted_in_window)}
                        <span className="block text-[11px] text-mist-500">{d.transits.n_sites_observable} of {dossiers.sites.length} sites</span>
                      </td>
                      <td className="px-3 py-3 text-mist-300">{d.transits.best_site?.short_name ?? "—"}</td>
                      <td className="tnum px-3 py-3 text-mist-300">
                        {d.rv.k_ms_10_mearth != null ? `${fmtNum(d.rv.k_ms_10_mearth, 2)} m/s` : "—"}
                        <span className="block text-[11px] text-mist-500">
                          ≥ {d.rv.n_epochs_5sigma != null ? fmtNum(d.rv.n_epochs_5sigma) : "—"} epochs at 1.5 m/s for 5σ
                        </span>
                      </td>
                      <td className="px-3 py-3 text-[11px] leading-relaxed text-mist-400">
                        {d.imaging.findings.map(findingLabel).join(", ") || "no extra imaging warning flags"}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <p className="mt-3 text-xs leading-relaxed text-mist-400">
            Planning window: {fmtUtcDateTime(dossiers.planning.start_utc)} → {fmtUtcDateTime(dossiers.planning.end_utc)}. Full
            per-candidate tables, the RV and imaging work texts and all limits are on the{" "}
            <Link href="/followup" className="link-underline">follow-up dossiers page</Link>. The committed payload was
            built with <code className="text-xs text-mist-200">python -m oso dossier --start {dossiers.planning.start_utc}</code>;
            a plain run starts the window at the current time, and <code className="text-xs text-mist-200">--limit N</code>{" "}
            writes a debug copy (<code className="text-xs text-mist-200">results/dossiers.limitN.json</code>) without
            touching the canonical files.
          </p>
        </section>
      )}

      {/* Validation */}
      <section id="validation" className="mt-16 scroll-mt-24">
        <div className="border-b rule-strong pb-4">
          <h2 className="font-display text-4xl text-mist-50">Validation</h2>
          <p className="mt-2 max-w-3xl text-sm leading-relaxed text-mist-400">
            Positive-control and injection tests check that the search and vetting code recovers signals it
            should find and rejects false positives. The multi-year block injects known ephemerides into real
            multi-year light curves and reports rates by depth, period and transit count. A 12-case subset reruns
            54-day blind period discovery plus multi-year local refinement at 600 ppm in the 3-20 d bins; a separate
            16-case coarse global multi-year BLS grid covers 0.5-40 d including 20-40 d; and a full-grid null period
            search runs the real search on unmodified weak-signal survey curves and the 4 quiet multi-year curves.
            The blend card also repeats the pixel channel with shot noise and with a continuous real-neighbour
            source that has its own out-of-transit flux and shot noise, and reports offset-SNR and fixed-ephemeris
            null calibration; binary diagnostics replay alternate odd/even and V-shape conditions without
            changing rules. These tests check the pipeline, not the nature of any individual candidate. The main
            weak spots are summarised under
            <a href="#limits" className="link-underline ml-1 text-mist-100">Limits at a glance</a> below.
          </p>
        </div>

        <div className="mt-7 grid gap-6 lg:grid-cols-12">
          <div className="panel min-w-0 rounded-2xl p-5 sm:p-6 lg:col-span-7">
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <h3 className="font-display text-2xl text-mist-50">Positive control: known TOIs</h3>
              {pcSummary && (
                <p className="tnum text-sm text-mist-300">
                  <span className="font-semibold text-mint-300">{pcSummary.recovered}</span> of {pcSummary.total} recovered
                </p>
              )}
            </div>
            <p className="mt-1.5 text-xs leading-relaxed text-mist-400">
              {pc?.method ?? "Known TOIs are run through the identical primary-sector search."}
            </p>
            {pc && pc.cases.length > 0 ? (
              <>
              <div className="mt-4 hidden overflow-x-auto thin-scroll xl:block">
                <table className="w-full min-w-[520px] border-collapse text-left text-sm">
                  <thead>
                    <tr className="text-[11px] text-mist-400">
                      <th scope="col" className="py-2 pr-3 font-semibold">TOI</th>
                      <th scope="col" className="px-3 py-2 font-semibold">TIC</th>
                      <th scope="col" className="px-3 py-2 font-semibold">TOI period</th>
                      <th scope="col" className="px-3 py-2 font-semibold">Found</th>
                      <th scope="col" className="px-3 py-2 font-semibold">SNR</th>
                      <th scope="col" className="py-2 pl-3 pr-0 font-semibold">Result</th>
                    </tr>
                  </thead>
                  <tbody>
                    {pc.cases.map((cs) => (
                      <tr key={cs.tic} className="border-t hairline">
                        <td className="py-2.5 pr-3 text-mist-100">{cs.toi ?? "—"}</td>
                        <td className="tnum px-3 py-2.5 text-mist-300">{cs.tic}</td>
                        <td className="tnum px-3 py-2.5 text-mist-100">{fmtNum(cs.toi_period_days, 3)} d</td>
                        <td className="tnum px-3 py-2.5 text-mist-100">
                          {cs.matched_period_days != null ? `${fmtNum(cs.matched_period_days, 3)} d` : "—"}
                        </td>
                        <td className="tnum px-3 py-2.5 text-mist-100">{cs.matched_snr != null ? fmtNum(cs.matched_snr, 1) : "—"}</td>
                        <td className="py-2.5 pl-3 pr-0">
                          <span className={cs.recovered ? "font-semibold text-mint-300" : "font-semibold text-coral-300"}>
                            {cs.recovered ? "Recovered" : "Missed"}
                          </span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <ul className="mt-4 space-y-2.5 xl:hidden">
                {pc.cases.map((cs) => (
                  <li key={cs.tic} className="rounded-xl border hairline p-3">
                    <div className="flex flex-wrap items-baseline justify-between gap-x-2 gap-y-1">
                      <span className="text-sm font-semibold text-mist-100">TOI {cs.toi ?? "—"}</span>
                      <span className={cs.recovered ? "text-xs font-semibold text-mint-300" : "text-xs font-semibold text-coral-300"}>
                        {cs.recovered ? "Recovered" : "Missed"}
                      </span>
                    </div>
                    <p className="tnum mt-0.5 text-[11px] text-mist-500">TIC {cs.tic}</p>
                    <dl className="mt-2.5 grid grid-cols-3 gap-2 border-t hairline pt-2">
                      <div>
                        <dt className="text-[10px] text-mist-500">TOI period</dt>
                        <dd className="tnum mt-0.5 text-xs text-mist-100">{fmtNum(cs.toi_period_days, 3)} d</dd>
                      </div>
                      <div>
                        <dt className="text-[10px] text-mist-500">Found</dt>
                        <dd className="tnum mt-0.5 text-xs text-mist-100">
                          {cs.matched_period_days != null ? `${fmtNum(cs.matched_period_days, 3)} d` : "—"}
                        </dd>
                      </div>
                      <div>
                        <dt className="text-[10px] text-mist-500">SNR</dt>
                        <dd className="tnum mt-0.5 text-xs text-mist-100">
                          {cs.matched_snr != null ? fmtNum(cs.matched_snr, 1) : "—"}
                        </dd>
                      </div>
                    </dl>
                  </li>
                ))}
              </ul>
              </>
            ) : (
              <p className="mt-4 text-sm text-mist-400">The validation run has not produced results yet.</p>
            )}
          </div>

          <div className="panel min-w-0 rounded-2xl p-5 sm:p-6 lg:col-span-5">
            <h3 className="font-display text-2xl text-mist-50">Injection–recovery</h3>
            <p className="mt-1.5 text-xs leading-relaxed text-mist-400">
              {inj?.method ?? "Synthetic transits are injected into real survey light curves."}
            </p>
            {inj && inj.summary.length > 0 ? (
              <div className="mt-5 space-y-5">
                {inj.summary.map((row) => (
                  <div key={row.depth_ppm}>
                    <div className="flex items-baseline justify-between gap-3 text-sm">
                      <span className="tnum font-semibold text-mist-100">{fmtNum(row.depth_ppm)} ppm</span>
                      <span className="tnum text-mist-300">
                        {row.recovered} / {row.n} recovered
                      </span>
                    </div>
                    <div className="mt-2 h-2 w-full overflow-hidden rounded-full bg-mist-100/8">
                      <div
                        className="h-full rounded-full bg-signal-400"
                        style={{ width: `${Math.floor((row.rate ?? 0) * 100)}%` }}
                      />
                    </div>
                    <p className="tnum mt-1.5 text-[11px] text-mist-500">
                      {floorPct(row.rate)}
                    </p>
                  </div>
                ))}
                <p className="border-t hairline pt-4 text-[11px] leading-relaxed text-mist-500">
                  Eight real survey stars with low scatter; periods drawn at random from 1.5–8 days; physical
                  durations. Recovery requires a BLS peak within 2% of the injected period at SNR ≥ 7.5.
                  {inj.runtime_s ? ` Runtime: ${Math.round(inj.runtime_s)} s.` : ""}
                </p>
              </div>
            ) : (
              <p className="mt-4 text-sm text-mist-400">The injection test has not produced results yet.</p>
            )}
          </div>
        </div>

        <div className="mt-10 border-t rule-strong pt-8">
          <h3 className="font-display text-3xl text-mist-50">Multi-year baseline and false-positive injections</h3>
          <p className="mt-2 max-w-3xl text-sm leading-relaxed text-mist-400">
            The quietest four weak-signal stars with four cached sectors each (5.8&ndash;8.0 year baselines) had
            synthetic signals added to their real light curves, which were then re-flattened per sector and
            vetted and classified at the known injected ephemeris with the extended-baseline code. A 12-case
            subset (600 ppm, 3-20 d bins) searches blindly with 54-day BLS then multi-year local refinement; a
            separate 16-case coarse full multi-year global BLS grid covers 0.5-40 d including the 20-40 d bin
            (30-minute bins, one fixed 0.15-day duration, frequency factor 200, top-peak refinement; a
            full-resolution factor-2 multi-year global BLS grid is not run, and labels are not rerun in either
            search subset). A separate full-grid null period search runs the real search on 48 unmodified
            weak-signal single-sector curves and 4 unmodified multi-year curves. Each block below gives the
            recovery rate (correct label) and sample size by injected depth, period bin and covered transit
            count, plus the not-labelled-planet and detected rates for every slice and the final label counts;
            the overall cards also show the signal-detection rate for planets and the not-labelled-planet rate for
            binary and blend false positives. For blends, the pixel-level difference-image channel on a 64-case
            single-sector TPF subset is shown next to the old light-curve centroid rate on the same cases, with 48
            on-target planet controls; the card repeats it with injected-component shot noise and with a
            continuous real-neighbour source with its own out-of-transit flux and shot noise, and reports
            offset-SNR and fixed-ephemeris null calibration. Binary diagnostics replay alternate odd/even and
            V-shape conditions on the measured cases; rules and labels stay unchanged. The centroid rate is kept
            for comparison.
          </p>
          <div className="mt-6">
            <MultiYearValidation data={multiYear ?? {}} />
          </div>
        </div>
      </section>

      {/* Limits */}
      <section id="limits" className="mt-16 scroll-mt-24">
        <div className="border-b rule-strong pb-4">
          <h2 className="font-display text-4xl text-mist-50">Limits at a glance</h2>
          <p className="mt-2 max-w-3xl text-sm leading-relaxed text-mist-400">
            Three weak spots to keep in mind when reading the validation numbers and the candidate list.
          </p>
        </div>
        <ul className="mt-6 grid gap-4 lg:grid-cols-3">
          <li className="panel min-w-0 rounded-2xl p-5">
            <p className="font-display text-xl text-mist-50">Shallow blends</p>
            <p className="mt-2 text-sm leading-relaxed text-mist-300">
              Shallow blends (3000-6000 ppm) fall below the 0.02 px centroid threshold: the injected shift
              is 0.009-0.018 px, so the light-curve centroid channel recovers 0/32 of these cases (all 32
              are labelled planet candidates). The pixel-level difference-image channel recovers 64/64 on
              its 64-case single-sector subset, a noisy repeat that adds shot noise to the injected component
              gives the same 64/64, and a real-neighbour repeat that adds a continuous source with its own
              out-of-transit flux and shot noise (flux ratio 2, shifted target PSF; the added source dims by
              depth &times; (1 + ratio) / ratio so the total aperture dip matches the labeled depth) gives{" "}
              {realNeighborOverall ? `${realNeighborOverall.pixel_recovered}/${realNeighborOverall.n}` : "64/64"}{" "}
              off-target with {realNeighborControls ? `${realNeighborControls.off_target_flags}/${realNeighborControls.n}` : "0/48"}{" "}
              on-target controls flagged ({realNeighborControls ? `${realNeighborControls.detected}/${realNeighborControls.n}` : "48/48"}{" "}
              detected). The noisy repeat has 0/48 on-target controls flagged and 48/48 detected. Off-target
              offset is median 2.86 px against nominal 3.0 px (bias -0.143 px; median formal error 0.003 px):
              offset SNR median 867 but pull within 2&sigma; 0/64, so offset SNR is not an absolute error
              calibration. The 16 fixed-ephemeris null trials flag 0/16 off-target (|depth SNR| &ge; 3 for
              0/16) and do not measure a period-search false-alarm rate. Formal pixel errors ignore
              covariance, this is still a synthetic-neighbour test (a shifted target PSF with an assumed flux
              ratio, not a measured neighbour PSF), and none of this confirms real candidates. A separate full-grid null period search runs the real
              search with no injection on {surveyNull ? `${surveyNull.n_curves} unmodified weak-signal survey curves` : "unmodified weak-signal survey curves"}{" "}
              and 4 quiet multi-year curves; it is not the full 356-star survey, covers only{" "}
              {surveyNull ? `${surveyNull.grid?.pmin_days ?? 0.5}-${surveyNull.grid?.pmax_days ?? 13} d` : "0.5-13 d"}{" "}
              on the single-sector grid and 30-minute/factor-200 sampling on the 4-curve multi-year grid, and
              cannot separate real weak astrophysical signals from algorithmic false alarms. The survey subset
              was cut to cached weak-signal sectors because a full 356-star run at ~4 s per curve would take
              roughly 25 minutes, above the ~10-minute stage cap; the multi-year null grid uses only the 4 quiet
              multi-year curves available to the multi-year block.
            </p>
          </li>
          <li className="panel min-w-0 rounded-2xl p-5">
            <p className="font-display text-xl text-mist-50">Odd/even and V-shape</p>
            <p className="mt-2 text-sm leading-relaxed text-mist-300">
              Odd/even and V-shape recovery is low: odd/even 31/48 (64.5%, truncated) and V-shape 22/48
              (45.8%), including V-shape 0/16 at 3000 ppm and 6/16 at 6000 ppm. Secondary eclipses recover
              48/48. A post-hoc diagnostic replay (rules and labels unchanged) that drops the
              sector-coherence downgrade flags odd/even 48/48 vs 31/48 current (17/17 current misses
              caught), and dropping the depth &gt; 0.3% cut flags V-shape 48/48 vs 22/48 current (26/26
              misses caught); both flag 0/144 injected controls. These alternates are not adopted
              classifiers or confirmation rules and do not prove low false-flag rates on real variable stars.
            </p>
          </li>
          <li className="panel min-w-0 rounded-2xl p-5">
            <p className="font-display text-xl text-mist-50">Known ephemeris</p>
            <p className="mt-2 text-sm leading-relaxed text-mist-300">
              The main 256 multi-year cases test a known ephemeris, not period discovery: signals are vetted
              and classified at the known injected ephemeris. A separate 12-case blind subset at 600 ppm in
              the 3-5, 5-10 and 10-20 d bins runs 54-day BLS plus multi-year local refinement and recovers the
              injected period within 2% for 12/12 (100.0%), next to known-ephemeris label recovery 11/12
              (91.6%, truncated) on the same cases; the 20-40 d bin is excluded from that 54-day subset. A
              separate 16-case coarse full multi-year global BLS grid covers 0.5-40 d including 20-40 d and
              finds{" "}
              {globalOverall ? `${globalOverall.recovered}/${globalOverall.n} (${Math.floor((globalOverall.rate ?? 0) * 100)}%)` : "the coarse-grid rate"}{" "}
              within 2%, including 20-40 d{" "}
              {global2040 ? `${global2040.recovered}/${global2040.n} (${Math.floor((global2040.rate ?? 0) * 100)}%)` : "—"}; on the same 12 cases in 3-20 d it finds{" "}
              {globalComp ? `${globalComp.recovered}/${globalComp.n}` : "—"} next to the 54-day result{" "}
              {globalComp ? `${globalComp.previous_recovered}/${globalComp.previous_n}` : "—"}. That global grid
              uses 30-minute bins, one fixed 0.15-day duration, frequency factor 200 and top-peak-only
              refinement, so a full-resolution factor-2 multi-year global BLS search is not run, only 600 ppm
              is tested, and labels are not rerun. The full-grid null period search calibrates false alarms on a
              weak-signal subset, not the full 356-star survey.
            </p>
          </li>
        </ul>
        <p className="mt-4 max-w-3xl text-xs leading-relaxed text-mist-400">
          {singleEventPx && singleEventCand ? (
            <>
              Single-event pixel check: the same TPF difference-image code run at the {singleEventCand.id} Sector{" "}
              {singleEventCand.sector} epoch gives {fmtNum(singleEventPx.amplitude_ppm ?? 0, 0)} ±{" "}
              {fmtNum(singleEventPx.amplitude_err_ppm ?? 0, 0)} ppm ({fmtNum(singleEventPx.amplitude_snr ?? 0, 1)}σ) with{" "}
              {singleEventPx.sectors[0]?.n_controls ?? 0} random control epochs and an offset of{" "}
              {fmtNum(singleEventPx.offset_px ?? 0, 2)} ± {fmtNum(singleEventPx.offset_err_px ?? 0, 2)} px ({" "}
              {fmtNum(singleEventPx.offset_snr ?? 0, 1)}σ), so the verdict is {singleEventPx.verdict}. The formal
              out-of-transit error ({fmtNum(singleEventPx.sectors[0]?.formal_amplitude_err_ppm ?? 0, 0)} ppm) is much
              smaller than the control-epoch error, which is why the conservative control calibration sets the verdict.
              The light-curve event itself has SNR {fmtNum(singleEventCand.snr, 1)}σ at one{" "}
              {fmtNum(singleEventCand.duration_hours, 2)}-hour epoch; an on_target difference image only places the
              dimming within the pixel scale and does not confirm a planet, and no signal in this repository is confirmed.
            </>
          ) : (
            "Single-event pixel check unavailable."
          )}
        </p>
      </section>

      {/* Classification */}
      <section id="classification" className="mt-16 scroll-mt-24">
        <div className="border-b rule-strong pb-4">
          <h2 className="font-display text-4xl text-mist-50">Classification rules</h2>
          <p className="mt-2 max-w-3xl text-sm leading-relaxed text-mist-400">
            Labels come from fixed rules, applied in order. The first matching rule wins. Every test that fires adds
            a recorded flag with its measured value, so you can always see why a label was chosen.
          </p>
        </div>

        <div className="mt-7 grid gap-8 lg:grid-cols-12">
          <div className="min-w-0 lg:col-span-5">
            <h3 className="font-display text-2xl text-mist-50">Labels, in priority order</h3>
            <ol className="mt-4 space-y-4">
              {LABEL_ORDER.map((key) => {
                const meta = labelMeta(key);
                const rule = LABEL_RULES.find((r) => r.label === key)?.rule;
                return (
                  <li key={key} className="flex gap-3">
                    <span className="mt-1.5 h-2.5 w-2.5 shrink-0 rounded-full" style={{ backgroundColor: meta.color }} aria-hidden="true" />
                    <div>
                      <p className="text-sm font-semibold text-mist-100">{meta.name}</p>
                      <p className="mt-0.5 text-xs leading-relaxed text-mist-400">{rule ?? meta.blurb}</p>
                    </div>
                  </li>
                );
              })}
            </ol>
          </div>

          <div className="min-w-0 lg:col-span-7">
            <h3 className="font-display text-2xl text-mist-50">Quantitative thresholds</h3>
            <div className="mt-4 hidden overflow-x-auto thin-scroll xl:block">
              <table className="w-full min-w-[560px] border-collapse text-left text-sm">
                <thead>
                  <tr className="text-[11px] text-mist-400">
                    <th scope="col" className="py-2 pr-4 font-semibold">Test</th>
                    <th scope="col" className="px-3 py-2 font-semibold">Threshold</th>
                    <th scope="col" className="py-2 pl-3 font-semibold">Reason</th>
                  </tr>
                </thead>
                <tbody>
                  {RULES.map((r) => (
                    <tr key={r.test} className="border-t hairline align-top">
                      <td className="py-3 pr-4 font-medium text-mist-100">{r.test}</td>
                      <td className="tnum px-3 py-3 text-xs text-signal-300">{r.limit}</td>
                      <td className="py-3 pl-3 text-xs leading-relaxed text-mist-400">{r.why}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <ul className="mt-4 space-y-2.5 xl:hidden">
              {RULES.map((r) => (
                <li key={r.test} className="rounded-xl border hairline p-3">
                  <p className="text-sm font-semibold text-mist-100">{r.test}</p>
                  <p className="tnum mt-1 text-xs text-signal-300">{r.limit}</p>
                  <p className="mt-1.5 border-t hairline pt-2 text-xs leading-relaxed text-mist-400">{r.why}</p>
                </li>
              ))}
            </ul>
            <p className="mt-3 text-[11px] leading-relaxed text-mist-500">
              Thresholds live in <code className="text-mist-300">oso/config.py</code> and are covered by unit tests in{" "}
              <code className="text-mist-300">tests/test_oso.py</code>.
            </p>
          </div>
        </div>
      </section>

      {/* Sources */}
      {summary && summary.data_sources.length > 0 && (
        <section id="sources" className="mt-16 scroll-mt-24">
          <div className="border-b rule-strong pb-4">
            <h2 className="font-display text-4xl text-mist-50">Data sources</h2>
            <p className="mt-2 max-w-3xl text-sm leading-relaxed text-mist-400">
              All inputs are public. No proprietary data or credentials were used.
            </p>
          </div>
          <div className="mt-5 hidden overflow-x-auto thin-scroll md:block">
            <table className="w-full min-w-[640px] border-collapse text-left text-sm">
              <thead>
                <tr className="text-[11px] text-mist-400">
                  <th scope="col" className="py-2 pr-4 font-semibold">Dataset</th>
                  <th scope="col" className="px-3 py-2 font-semibold">Archive</th>
                  <th scope="col" className="py-2 pl-3 font-semibold">Used for</th>
                </tr>
              </thead>
              <tbody>
                {summary.data_sources.map((src) => (
                  <tr key={src.name} className="border-t hairline align-top">
                    <td className="py-3 pr-4">
                      <a
                        href={src.url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="link-underline font-medium text-mist-100"
                      >
                        {src.name}
                      </a>
                    </td>
                    <td className="px-3 py-3 text-xs text-mist-300">{src.archive}</td>
                    <td className="py-3 pl-3 text-xs leading-relaxed text-mist-400">{src.use}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <ul className="mt-5 space-y-2.5 md:hidden">
            {summary.data_sources.map((src) => (
              <li key={src.name} className="rounded-xl border hairline p-3">
                <a
                  href={src.url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="link-underline inline-block py-1 text-sm font-semibold text-mist-100"
                >
                  {src.name}
                </a>
                <p className="mt-1 text-xs text-mist-300">{src.archive}</p>
                <p className="mt-1.5 border-t hairline pt-2 text-xs leading-relaxed text-mist-400">{src.use}</p>
              </li>
            ))}
          </ul>
        </section>
      )}

      {/* Caveats */}
      {summary && (
        <section id="caveats" className="mt-16 scroll-mt-24">
          <div className="border-b rule-strong pb-4">
            <h2 className="font-display text-4xl text-mist-50">Caveats and honest limits</h2>
          </div>
          <div className="mt-6 grid gap-6 lg:grid-cols-12">
            <ul className="space-y-3.5 lg:col-span-8">
              {summary.caveats.map((c, i) => (
                <li key={i} className="flex gap-3 text-sm leading-relaxed text-mist-300">
                  <span className="mt-2 h-1.5 w-1.5 shrink-0 rounded-full bg-signal-400" aria-hidden="true" />
                  <span>{c}</span>
                </li>
              ))}
            </ul>
            <aside className="panel rounded-2xl p-5 sm:p-6 lg:col-span-4">
              <p className="font-display text-2xl text-mist-50">In one sentence</p>
              <p className="mt-3 text-sm leading-relaxed text-mist-200">{summary.disclaimer}</p>
              <div className="mt-4 border-t hairline pt-4 text-xs leading-relaxed text-mist-400">
                <p className="font-semibold text-mist-200">What was not searched here</p>
                <p className="mt-1.5">
                  TESS full-frame-image light curves (QLP), 20-second or 200-second cadences, Kepler and K2 data, and
                  ground-based surveys. Flagged stars were extended only with other public SPOC 2-minute sectors, and
                  11 of them have none outside Sectors 108–109. A signal absent from this list may still exist in
                  data we did not open.
                </p>
              </div>
              <p className="mt-4 text-xs text-mist-500">
                Recent confirmed planets shown on the{" "}
                <Link href="/worlds" className="link-underline">
                  New worlds page
                </Link>{" "}
                come from the NASA Exoplanet Archive and are credited to their discoverers.
              </p>
            </aside>
          </div>
        </section>
      )}

      {/* Reproduce */}
      <section id="reproduce" className="mt-16 scroll-mt-24">
        <div className="border-b rule-strong pb-4">
          <h2 className="font-display text-4xl text-mist-50">Reproduce it</h2>
          <p className="mt-2 max-w-3xl text-sm leading-relaxed text-mist-400">
            The repository contains the full pipeline and this dashboard. A run needs Python 3.11+, Node 20+ and an
            internet connection. Catalogue snapshots are stored with the results, so labels can be checked later.
          </p>
        </div>
        <div className="mt-6 grid gap-6 lg:grid-cols-12">
          <div className="panel min-w-0 overflow-x-auto rounded-2xl p-5 thin-scroll sm:p-6 lg:col-span-7">
            <pre className="min-w-0 whitespace-pre-wrap break-words text-xs leading-relaxed text-mist-200 sm:min-w-[420px] sm:whitespace-pre sm:break-normal">
              <code>{`# 1. Python environment
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

# 2. Pipeline: sample -> survey -> vet -> extend -> validate -> report -> pixel
.venv/bin/python -m oso all
#    or re-run just the long-baseline stage:
.venv/bin/python -m oso extend
#    pixel-level check for the 6 planet candidates (cached in data/cache/pixel/raw):
.venv/bin/python -m oso pixel
#    single-transit and long-period search over all cached 2-minute sectors:
.venv/bin/python -m oso longsearch
#    single-event pixel-level check for both single-transit candidates (uses the TPF cache):
.venv/bin/python -m oso pixel-event
#    interactive viewer payloads for ranked single-transit candidates:
.venv/bin/python -m oso eventviewer
#    repeat check for OSO-273/OSO-045 and lower-threshold re-search of unflagged stars:
.venv/bin/python -m oso secondlook
#    global period-alias and harmonic search for inconsistent signals:
.venv/bin/python -m oso aliassearch
#    follow-up dossiers for the planet candidates (--start gives a reproducible window):
.venv/bin/python -m oso dossier --start 2026-12-30T00:00:00Z
#    debug run on the first N candidates (writes results/dossiers.limitN.json only):
.venv/bin/python -m oso dossier --limit 2

# 3. Dashboard
cd web
npm install
npm run build
npm run start      # http://localhost:3000
npm run test:phone   # ranking panel and coverage chips at 390x844
npm run test:viewer  # both viewer pages: hover, toggles, pixel verdict, priorities

# 4. Unit tests
.venv/bin/python -m unittest discover -s tests -v`}</code>
            </pre>
          </div>
          <div className="min-w-0 space-y-4 text-sm leading-relaxed text-mist-300 lg:col-span-5">
            <p>
              <span className="font-semibold text-mist-100">Caches make reruns cheap.</span> Processed light curves,
              survey results, follow-up results, Gaia neighbour queries and TESS target pixel files are cached under{" "}
              <code className="text-xs text-mist-300">data/cache/</code> (target pixel files in{" "}
              <code className="text-xs text-mist-300">data/cache/pixel/raw/</code>). Delete that folder to start clean, or pass{" "}
              <code className="text-xs text-mist-300">--force</code> to a stage.
            </p>
            <p>
              <span className="font-semibold text-mist-100">Data update.</span> A later run sees newer TESS sectors
              and updated catalogues. Snapshot dates on the pages tell you which vintage the numbers come from. The
              dashboard reads the JSON files in{" "}
              <code className="text-xs text-mist-300">web/public/data/</code>; rerun{" "}
              <code className="text-xs text-mist-300">python -m oso report</code> and restart the dev server (or
              rebuild) after a new pipeline run.
            </p>
            <p>
              <span className="font-semibold text-mist-100">Runtime.</span>{" "}
              {search
                ? `The survey of ${fmtNum(search.n_ok)} stars took about ${Math.max(1, Math.round(search.n_ok * 1.1 / 60))} minutes on two CPU cores. `
                : ""}
              Follow-up of {summary ? summary.survey.followup.n_vetted_ok : "each"} flagged stars is network-bound and
              takes roughly 15–25 minutes. The extended-baseline stage adds a few minutes of local computation (the
              extra light curves are cached under data/cache/proc). Validation takes a few minutes. The follow-up
              dossier stage takes a few seconds, always recomputes (dates move with the start time), and writes both{" "}
              <code className="text-xs text-mist-300">results/dossiers.json</code> and{" "}
              <code className="text-xs text-mist-300">web/public/data/dossiers.json</code>.
            </p>
            <p className="text-xs text-mist-500">
              Snapshot counts: {selection ? `${fmtNum(selection.dwarf_parent_sample)} FGK dwarfs selected` : "—"}
              {search ? `, ${fmtNum(search.n_ok)} searched, ${fmtNum(search.n_flagged_for_followup)} followed up` : ""}
              {summary ? `, ${fmtNum(summary.survey.followup.n_vetted_ok)} vetted` : ""}
              {summary?.survey.followup.extension
                ? `, extended with ${fmtNum(summary.survey.followup.extension.n_extra_light_curves)} extra light curves across up to ${fmtNum(summary.survey.followup.extension.max_baseline_years, 1)} yr`
                : ""}
              . TOI catalogue:{" "}
              {summary ? `${fmtNum(summary.catalogues.snapshot.toi_count)} rows, newest release ${summary.catalogues.snapshot.toi_max_release_date ?? "—"}` : "—"}
              .
            </p>
            <p className="text-[11px] text-mist-500">
              Median BLS SNR of the first-pass search: {search ? fmtNum(search.median_bls_snr, 1) : "—"} · highest:{" "}
              {search ? fmtNum(search.max_bls_snr, 1) : "—"} · median raw scatter:{" "}
              {search ? fmtPpm(search.median_raw_scatter_ppm) : "—"}.
            </p>
          </div>
        </div>
      </section>
    </div>
  );
}
