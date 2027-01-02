import Link from "next/link";
import {
  getAliasSearch,
  getCandidatePayload,
  getDossiers,
  getLongSearch,
  getPixelCheck,
  getRecentPlanets,
  getSecondLook,
  getSingleEventPixel,
  getSingleEventViewer,
  getSummary,
  getTargets,
  getValidation,
  slimCandidate,
} from "@/lib/data";
import { SkyMap } from "@/components/SkyMap";
import { SignalCard } from "@/components/SignalCard";
import { CandidateExplorer } from "@/components/CandidateExplorer";
import { PixelCheckCard, PixelVerdictBadge } from "@/components/PixelCheck";
import { MultiYearValidation } from "@/components/MultiYearValidation";
import { SecondLookSection } from "@/components/SecondLook";
import type { SectorCoverageRow } from "@/lib/types";
import {
  LABEL_ORDER,
  aliasRelationLabel,
  findingLabel,
  fmtCompact,
  fmtDist,
  fmtNum,
  fmtRadius,
  fmtUtcDateTime,
  labelMeta,
} from "@/lib/format";

function SectorCoverage({
  candidateId,
  rows,
  eventSectors,
  definingSectors,
}: {
  candidateId: string;
  rows: SectorCoverageRow[];
  eventSectors: number[];
  definingSectors: number[];
}) {
  const missing = rows.filter((r) => r.missing);
  const short = rows.filter((r) => r.short);
  const present = rows.filter((r) => r.present);
  return (
    <div className="mt-3" data-testid={`ranking-coverage-${candidateId}`}>
      <p className="text-[11px] leading-relaxed text-mist-400">
        <span className="font-medium text-mist-200">Sector coverage:</span> {present.length} present, {missing.length}{" "}
        missing, {short.length} short. A sector is missing when no searched light curve exists. A sector is short when its
        span is under 75% of 27.4 days or it has under 60% of the expected 2-minute cadences.
      </p>
      <div className="mt-1.5 flex flex-wrap gap-1.5">
        {rows.map((row) => {
          const state = row.missing ? "missing" : row.short ? "short" : "covered";
          const width = row.missing ? 100 : Math.max(6, Math.min(100, Math.round(row.span_fraction * 100)));
          const isEvent = eventSectors.includes(row.sector);
          const defines = definingSectors.includes(row.sector);
          const tooltip = row.missing
            ? `Sector ${row.sector}: missing (expected but no searched light curve)`
            : `Sector ${row.sector}: ${row.present ? "present" : "missing"}; span ${fmtNum(row.span_days, 1)} d; ${row.n_cadences} cadences; max gap ${fmtNum(row.max_gap_days ?? 0, 1)} d; span fraction ${fmtNum(row.span_fraction, 2)}; cadence fraction ${fmtNum(row.cadence_fraction, 2)}${row.short_reason ? `; ${row.short_reason}` : ""}`;
          return (
            <div
              key={row.sector}
              data-testid={`coverage-chip-${candidateId}-s${row.sector}`}
              data-coverage-state={state}
              title={tooltip}
              className={`min-w-[86px] max-w-full overflow-hidden rounded-lg border px-2 py-1.5 ${
                state === "missing"
                  ? "border-coral-400/50 bg-coral-400/10"
                  : state === "short"
                    ? "border-signal-400/50 bg-signal-400/10"
                    : "border-mint-300/30 bg-night-950/60"
              }`}
            >
              <div className="flex items-baseline justify-between gap-2 text-[10px] leading-none">
                <span className="tnum font-semibold text-mist-100">S{row.sector}</span>
                <span className={`tnum ${state === "missing" ? "text-coral-300" : state === "short" ? "text-signal-200" : "text-mist-400"}`}>
                  {state === "missing" ? "missing" : state === "short" ? "short" : `${fmtNum(row.span_days, 1)} d`}
                </span>
              </div>
              <div className="mt-1 h-1 w-full overflow-hidden rounded-full bg-mist-500/20">
                <div
                  className={`h-full rounded-full ${state === "missing" ? "bg-coral-300" : state === "short" ? "bg-signal-300" : "bg-mint-300"}`}
                  style={{ width: `${width}%` }}
                />
              </div>
              <p className="tnum mt-1 truncate text-[9.5px] text-mist-500">
                {row.missing ? "not searched" : `${row.n_cadences.toLocaleString("en-US")} cad · gap ${fmtNum(row.max_gap_days ?? 0, 1)} d`}
              </p>
              {(isEvent || defines) && (
                <p className={`text-[9.5px] ${defines ? "text-signal-200" : "text-mint-200"}`}>
                  {defines ? "defines pair" : "event sector"}
                </p>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}

function floorPct(rate: number | null | undefined, digits = 0): string {
  if (rate == null) return "—";
  const scale = 10 ** digits;
  return `${Math.floor(rate * 100 * scale) / scale}%`;
}

export const metadata = {
  title: "A TESS transit search",
  description:
    "A public-data search of 356 FGK stars in TESS Sectors 108–109, with every flagged star re-tested on all other public TESS sectors, for new planet candidates, eclipsing binaries and variable stars, plus a catalogue of worlds confirmed in 2025–2026.",
};

export default function HomePage() {
  const summary = getSummary();
  const payload = getCandidatePayload();
  const targets = getTargets();
  const validation = getValidation();
  const recent = getRecentPlanets();
  const pixelCheck = getPixelCheck();
  const singleEventPixel = getSingleEventPixel();
  const longSearch = getLongSearch();
  const eventViewer = getSingleEventViewer();
  const secondLook = getSecondLook();
  const longSearchAtt = longSearch?.validation?.injection_recovery.attenuation_check ?? null;
  const longSearchSensitivity = longSearch?.validation?.sensitivity_pass ?? null;
  const aliasSearch = getAliasSearch();
  const followupDossiers = getDossiers();
  const aliasVariability = aliasSearch?.stars.filter((s) => s.outcome === "resolved_variability") ?? [];
  const aliasUnresolved = aliasSearch?.stars.filter((s) => s.outcome === "unresolved") ?? [];
  const aliasPeriods = aliasSearch?.stars.filter((s) => s.outcome === "resolved_period") ?? [];
  const oso045 = aliasSearch?.stars.find((s) => s.id === "OSO-045") ?? null;

  if (!summary || !payload) {
    return (
      <div className="mx-auto max-w-3xl px-5 py-24 sm:px-8">
        <h1 className="font-display text-5xl text-mist-50">The survey report is not built yet.</h1>
        <p className="mt-4 text-mist-300">
          Run the pipeline and report stages first, then reload this page.
        </p>
      </div>
    );
  }

  const vetted = payload.candidates.filter((c) => c.status === "ok");
  const slim = vetted.map(slimCandidate);
  const pixelCandidates = pixelCheck?.candidates ?? [];
  const leadPixel = pixelCandidates.find((p) => p.id === "OSO-001");
  const leadGapSectors = (leadPixel?.sectors ?? []).filter((s) => (s.in_transit_missing ?? 0) > 0).length;
  const selection = summary.survey.selection;
  const search = summary.survey.search;
  const follow = summary.survey.followup;
  const ext = follow.extension;

  const nStars = search.n_ok;
  const nVetted = follow.n_vetted_ok || vetted.length;
  const nPlanets = follow.n_planet_candidates;
  const nEbs = follow.n_eclipsing_binary_candidates;
  const nVars = follow.n_variable_candidates;
  const nExtraLc = ext?.n_extra_light_curves ?? 0;
  const nExtStars = ext?.n_with_extra_sectors ?? 0;
  const nLcTotal = ext?.total_light_curves ?? nStars * 2;
  const maxBase = ext?.max_baseline_years ?? 0;
  const nNewTr = ext?.n_new_transits ?? 0;
  const nClassChanges = (ext?.label_changes ?? []).filter((c) => c.from !== c.to);
  const nLabelsMoved = ext?.n_labels_changed ?? 0;

  const topSignal =
    vetted.find((c) => c.label === "planet_candidate" && c.lightcurve && c.confidence === "strong") ??
    vetted.find((c) => c.label === "planet_candidate" && c.lightcurve) ??
    (nPlanets === 0 ? vetted.find((c) => c.lightcurve) ?? null : null);

  const labelRows = LABEL_ORDER.map((key) => ({
    key,
    count: follow.label_counts[key] ?? 0,
    ...labelMeta(key),
  })).filter((row) => row.count > 0);
  const maxLabel = Math.max(1, ...labelRows.map((r) => r.count));

  const pc = validation?.positive_control?.summary ?? null;
  const pcCases = validation?.positive_control?.cases ?? [];
  const inj = validation?.injection_recovery?.summary ?? null;
  const multiYear = validation?.multi_year_injection ?? null;

  const recentPlanets = [...(recent?.planets ?? [])].sort((a, b) =>
    String(b.disc_pubdate ?? "").localeCompare(String(a.disc_pubdate ?? "")),
  );
  const recentTop = recentPlanets.slice(0, 6);
  const byYear = recent?.by_year ?? [];

  return (
    <>
      {/* Hero */}
      <section className="relative mx-auto max-w-7xl px-5 pb-12 pt-12 sm:px-8 sm:pt-16">
        <div className="grid items-start gap-10 lg:grid-cols-12 lg:gap-8">
          <div className="rise lg:col-span-7">
            <p className="text-[13px] font-medium text-signal-300">
              TESS Sectors 108 + 109 · re-tested on every other public TESS sector
            </p>
            <h1 className="mt-4 font-display text-[2.65rem] leading-[1.03] tracking-[-0.01em] text-mist-50 sm:text-6xl xl:text-[4.1rem]">
              A planet hunt in two sectors of TESS, checked over years.
            </h1>
            <p className="mt-5 max-w-xl text-[1.02rem] leading-relaxed text-mist-300">
              We searched {nStars} nearby FGK stars in Sectors 108 and 109 for repeating dips and periodic
              brightness changes. {fmtNum(nVetted)} flagged stars received full follow-up, and each was then
              re-tested on every other public TESS sector — up to {fmtNum(maxBase, 1)} years of data — to add
              transits and check that the periods hold. {nPlanets} planet candidate{nPlanets === 1 ? "" : "s"},{" "}
              {nEbs} eclipsing-binary candidate{nEbs === 1 ? "" : "s"} and {nVars} variable-star candidate
              {nVars === 1 ? "" : "s"} survived the checks. None of them is a confirmed planet.
            </p>
            <div className="mt-7 flex flex-wrap items-center gap-x-6 gap-y-3">
              <Link
                href="#candidates"
                className="rounded-full bg-signal-400 px-5 py-2.5 text-sm font-bold text-night-950 transition-colors hover:bg-signal-300"
              >
                Explore the candidates
              </Link>
              <Link href="/worlds" className="link-underline text-sm font-semibold text-mist-100">
                Worlds confirmed by others in 2025–2026
              </Link>
            </div>

            <dl className="mt-10 grid max-w-2xl grid-cols-2 gap-x-6 gap-y-5 border-t rule-strong pt-6 sm:grid-cols-4">
              <div>
                <dt className="text-xs text-mist-400">Stars searched</dt>
                <dd className="tnum mt-1 font-display text-[2.1rem] leading-none text-mist-50">{nStars}</dd>
              </div>
              <div>
                <dt className="text-xs text-mist-400">Light curves</dt>
                <dd className="tnum mt-1 font-display text-[2.1rem] leading-none text-mist-50">{fmtNum(nLcTotal)}</dd>
                <p className="tnum mt-1 text-[10.5px] text-mist-500">
                  {nStars * 2} survey + {fmtNum(nExtraLc)} extended
                </p>
              </div>
              <div>
                <dt className="text-xs text-mist-400">Stars vetted</dt>
                <dd className="tnum mt-1 font-display text-[2.1rem] leading-none text-mist-50">{nVetted}</dd>
                <p className="tnum mt-1 text-[10.5px] text-mist-500">{nExtStars} with extra sectors</p>
              </div>
              <div>
                <dt className="text-xs text-mist-400">Planet candidates</dt>
                <dd className="tnum mt-1 font-display text-[2.1rem] leading-none text-mint-300">{nPlanets}</dd>
              </div>
            </dl>
          </div>

          <div className="rise-late lg:col-span-5">
            {topSignal ? (
              <SignalCard candidate={topSignal} />
            ) : (
              <div className="panel rounded-2xl p-7">
                <p className="font-display text-2xl text-mist-50">No candidate to highlight yet.</p>
                <p className="mt-2 text-sm text-mist-400">
                  {nVetted === 0
                    ? "Run the follow-up stage to vet the flagged stars."
                    : "The vetted signals are listed below."}
                </p>
              </div>
            )}
          </div>
        </div>
        <p className="mt-9 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs leading-relaxed text-mist-400">
          <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-signal-400" aria-hidden="true" />
          <span>
            A candidate is a signal that passed automatic checks, not a discovery.{" "}
            <Link href="/methods#caveats" className="link-underline">
              Read what we can and cannot claim.
            </Link>
          </span>
        </p>
      </section>

      {/* Extended baseline */}
      {ext && (
        <section id="baseline" className="mx-auto max-w-7xl scroll-mt-20 px-5 pb-4 pt-2 sm:px-8">
          <div className="panel rounded-2xl p-6 sm:p-8">
            <div className="grid gap-8 lg:grid-cols-12">
              <div className="lg:col-span-5">
                <p className="text-[13px] font-medium text-signal-300">Extended baseline</p>
                <h2 className="mt-2 font-display text-3xl leading-tight text-mist-50 sm:text-4xl">
                  Two sectors find a period. Years of data test it.
                </h2>
                <p className="mt-3 text-sm leading-relaxed text-mist-400">
                  A 54-day baseline can only see a few transits of a long-period signal, and two transits can line
                  up at the wrong period by chance. So after the two-sector follow-up we looked up every flagged
                  star on MAST and added every other public TESS SPOC 2-minute sector. {fmtNum(nExtraLc)} extra
                  light curves were available for {nExtStars} of the {nVetted} flagged stars (the other{" "}
                  {nVetted - nExtStars} have no data outside Sectors 108–109). Each candidate period was then
                  refined locally on the longer curve and re-vetted with the same tests.
                </p>
                <p className="mt-3 text-sm leading-relaxed text-mist-400">
                  The longer baseline added {fmtNum(nNewTr)} covered transits across {ext.n_targets_more_transits}{" "}
                  stars ({(ext.n_targets_fewer_transits ?? 0)} stars have fewer at their corrected period). It also
                  broke some 54-day candidates: dips that did not repeat, depths that changed between epochs or
                  sectors, or curves that turned out to be smooth modulation rather than a flat-baseline transit.
                </p>
              </div>
              <div className="lg:col-span-7">
                <dl className="grid grid-cols-2 gap-px overflow-hidden rounded-xl border hairline bg-mist-200/10 sm:grid-cols-4">
                  {[
                    { label: "Extra light curves", value: fmtNum(nExtraLc), sub: `${ext.extra_sectors.length} extra sectors` },
                    { label: "Stars re-vetted", value: String(ext.n_revetted_extended), sub: `${nExtStars} had extra sectors` },
                    { label: "Extra transits", value: fmtNum(nNewTr), sub: `${ext.n_targets_more_transits} stars gained transits` },
                    { label: "Longest baseline", value: `${fmtNum(maxBase, 1)} yr`, sub: `${ext.n_targets_multi_year} stars span 1+ yr` },
                  ].map((s) => (
                    <div key={s.label} className="bg-night-900/80 px-3.5 py-4 sm:px-4">
                      <dt className="text-[11px] text-mist-400">{s.label}</dt>
                      <dd className="tnum mt-1 font-display text-[1.9rem] leading-none text-mist-50">{s.value}</dd>
                      <p className="tnum mt-1.5 text-[10.5px] text-mist-500">{s.sub}</p>
                    </div>
                  ))}
                </dl>
                {nClassChanges.length > 0 && (
                  <div className="mt-4">
                    <p className="text-[11px] font-semibold text-mist-400">
                      {nClassChanges.length} signal{nClassChanges.length === 1 ? "" : "s"} changed class after the
                      long-baseline check{nLabelsMoved > nClassChanges.length ? ` (${nLabelsMoved} including confidence changes)` : ""}
                    </p>
                    <ul className="mt-2 grid gap-x-6 gap-y-1.5 text-xs sm:grid-cols-2">
                      {nClassChanges.slice(0, 8).map((ch) => (
                        <li key={`${ch.id}-${ch.from}`} className="flex items-baseline justify-between gap-2 border-b hairline pb-1.5">
                          <Link href={`/candidates/${ch.id}`} className="tnum text-mist-200 underline-offset-4 hover:text-signal-300 hover:underline">
                            {ch.id} <span className="text-mist-500">· TIC {ch.tic}</span>
                          </Link>
                          <span className="shrink-0 text-mist-400">
                            {labelMeta(ch.from).short} <span aria-hidden="true">→</span> {labelMeta(ch.to).short}
                          </span>
                        </li>
                      ))}
                    </ul>
                    {nClassChanges.length > 8 && (
                      <p className="mt-2 text-[11px] text-mist-500">
                        + {nClassChanges.length - 8} more in the candidate explorer below.
                      </p>
                    )}
                  </div>
                )}
              </div>
            </div>
          </div>
        </section>
      )}

      {/* Field map + label summary */}
      <section id="field" className="mx-auto max-w-7xl scroll-mt-20 px-5 py-12 sm:px-8">
        <div className="max-w-3xl">
          <h2 className="font-display text-4xl text-mist-50 sm:text-[2.9rem] sm:leading-tight">Where we looked</h2>
          <p className="mt-4 text-base leading-relaxed text-mist-300">
            The sample comes from stars observed at 2-minute cadence in both TESS Sectors 108 and 109 (a 54-day
            baseline in late 2026). We read each star&rsquo;s FITS header, kept FGK dwarfs with TESS magnitudes
            7&ndash;11.5, and removed stars already listed as TOI or confirmed-planet hosts. The map shows this
            survey field; the stars flagged here were then extended with every other public TESS sector.
          </p>
        </div>

        <div className="mt-8 grid gap-6 lg:grid-cols-12">
          <div className="min-w-0 lg:col-span-8">
            <SkyMap targets={targets} />
          </div>
          <aside className="flex min-w-0 flex-col gap-6 lg:col-span-4">
            <div className="panel rounded-2xl p-5 sm:p-6">
              <h3 className="font-display text-2xl text-mist-50">From {fmtNum(selection.overlap_targets)} stars to {nStars}</h3>
              <ol className="mt-4 space-y-3 text-sm">
                <li className="flex items-baseline justify-between gap-3 border-b hairline pb-3">
                  <span className="text-mist-400">Observed in both sectors</span>
                  <span className="tnum text-mist-100">{fmtNum(selection.overlap_targets)}</span>
                </li>
                <li className="flex items-baseline justify-between gap-3 border-b hairline pb-3">
                  <span className="text-mist-400">After brightness and known-object cuts</span>
                  <span className="tnum text-mist-100">{fmtNum(selection.after_tmag_and_known_cuts)}</span>
                </li>
                <li className="flex items-baseline justify-between gap-3 border-b hairline pb-3">
                  <span className="text-mist-400">FGK dwarfs in FITS headers</span>
                  <span className="tnum text-mist-100">{fmtNum(selection.dwarf_parent_sample)}</span>
                </li>
                <li className="flex items-baseline justify-between gap-3">
                  <span className="text-mist-200">Searched in this run</span>
                  <span className="tnum font-semibold text-signal-300">{nStars}</span>
                </li>
              </ol>
              <p className="mt-4 text-xs leading-relaxed text-mist-500">
                Header cuts: T<sub>eff</sub> 4300&ndash;6800 K, log g &ge; 3.9, radius 0.4&ndash;1.8 R<sub>☉</sub>.
              </p>
            </div>

            <div className="panel rounded-2xl p-5 sm:p-6">
              <h3 className="font-display text-2xl text-mist-50">Vetted signals by class</h3>
              <ul className="mt-4 space-y-3.5">
                {labelRows.map((row) => (
                  <li key={row.key}>
                    <div className="flex items-baseline justify-between gap-3 text-sm">
                      <span className="flex items-center gap-2 text-mist-200">
                        <span
                          className="h-2 w-2 shrink-0 rounded-full"
                          style={{ backgroundColor: row.color }}
                          aria-hidden="true"
                        />
                        {row.name}
                      </span>
                      <span className="tnum text-mist-100">{row.count}</span>
                    </div>
                    <div className="mt-1.5 h-1 w-full overflow-hidden rounded-full bg-mist-100/8">
                      <div
                        className="h-full rounded-full"
                        style={{ width: `${Math.max(3, (row.count / maxLabel) * 100)}%`, backgroundColor: row.color }}
                      />
                    </div>
                  </li>
                ))}
              </ul>
              <p className="mt-5 border-t hairline pt-4 text-xs leading-relaxed text-mist-400">
                <span className="font-semibold text-mist-200">What &ldquo;new&rdquo; means here:</span> not found in
                the TOI and confirmed-planet lists, AAVSO VSX, ASAS-SN, Gaia DR3 variability, or ExoFOP-TESS
                TOI/CTOI/planet pages when checked. Unpublished work can still exist.{" "}
                <Link href="/methods" className="link-underline">
                  How vetting works
                </Link>
              </p>
            </div>
          </aside>
        </div>
      </section>

      {/* Candidate explorer */}
      <section id="candidates" className="mx-auto max-w-7xl scroll-mt-20 px-5 py-12 sm:px-8">
        <div className="max-w-3xl">
          <h2 className="font-display text-4xl text-mist-50 sm:text-[2.9rem] sm:leading-tight">
            What the pipeline found
          </h2>
          <p className="mt-4 text-base leading-relaxed text-mist-300">
            {fmtNum(search.n_with_bls_peak_ge_followup ?? search.n_with_bls_peak_ge_threshold)} stars had a
            box-least-squares peak at SNR ≥ 7.0 and {fmtNum(search.n_with_ls_strong_power ?? search.n_with_ls_strong)}{" "}
            had strong periodic variability. Together, {fmtNum(search.n_flagged_for_followup)} unique stars were
            flagged, and all of them received two-sector follow-up, catalogue checks and the extended-baseline
            re-test. These are the {nVetted} vetted results.
          </p>
        </div>
        <div className="mt-8">
          <CandidateExplorer candidates={slim} />
        </div>
      </section>

      {/* Pixel-level check */}
      {pixelCheck && pixelCandidates.length > 0 && (
        <section id="pixel" className="mx-auto max-w-7xl scroll-mt-20 px-5 pb-4 pt-2 sm:px-8">
          <div className="max-w-3xl">
            <p className="text-[13px] font-medium text-signal-300">
              Pixel-level check · {pixelCandidates.length} planet candidates
            </p>
            <h2 className="mt-2 font-display text-4xl text-mist-50 sm:text-[2.9rem] sm:leading-tight">
              Do the dimming signals come from the target stars?
            </h2>
            <p className="mt-4 text-base leading-relaxed text-mist-300">
              A light curve cannot show which star in the TESS aperture is dimming. For each planet candidate we used
              the SPOC 2-minute target pixel files to build a difference image at every transit and fit the target
              star&rsquo;s point-spread function. The fit gives the dimming amplitude and how far the dimming source
              sits from the target star (one TESS pixel is about 21″).
            </p>
            <p className="mt-3 text-sm leading-relaxed text-mist-400">
              <span className="font-semibold text-mist-200">
                On target means no off-target source was found within the limits of this test. It is not a confirmed
                planet.
              </span>{" "}
              {pixelCheck.counts.on_target} of {pixelCheck.counts.checked} candidates are on target,{" "}
              {pixelCheck.counts.off_target} are off target, and{" "}
              {pixelCheck.counts.inconclusive + pixelCheck.counts.no_data} are inconclusive or lack data.
              {leadPixel?.verdict === "inconclusive"
                ? ` OSO-001, the strongest candidate, is inconclusive: data gaps cut ${leadGapSectors} of its transits and the pixel-level signal is below 3σ.`
                : ""}{" "}
              <Link href="/methods#pixel" className="link-underline">
                Method, coverage and limits
              </Link>
              .
            </p>
          </div>
          <div className="mt-7 grid gap-4 md:grid-cols-2 xl:grid-cols-3">
            {pixelCandidates.map((entry) => (
              <PixelCheckCard key={entry.id} entry={entry} />
            ))}
          </div>
        </section>
      )}

      {/* Follow-up dossiers */}
      {followupDossiers && followupDossiers.dossiers.length > 0 && (
        <section id="followup" className="mx-auto max-w-7xl scroll-mt-20 px-5 pb-8 pt-6 sm:px-8">
          <div className="max-w-3xl">
            <p className="text-[13px] font-medium text-signal-300">
              Follow-up dossiers · {fmtNum(followupDossiers.counts.n_candidates)} planet candidates
            </p>
            <h2 className="mt-2 font-display text-4xl text-mist-50 sm:text-[2.9rem] sm:leading-tight">
              When can we see them, and what would it take to confirm them?
            </h2>
            <p className="mt-4 text-base leading-relaxed text-mist-300">
              Each planet candidate now has a follow-up dossier. For each one we predict the next observable transit
              dates from nine ground-based observatory sites, list which sites can see the transits in the next{" "}
              {fmtNum(followupDossiers.planning.window_days, 0)} days ({fmtNum(followupDossiers.counts.n_transits_observable_in_window)}{" "}
              of {fmtNum(followupDossiers.counts.n_transits_predicted_in_window)} predicted transits pass the altitude and
              darkness screen), and state the radial-velocity and high-resolution imaging work still needed.
            </p>
            <p className="mt-3 text-sm leading-relaxed text-mist-400">
              <span className="font-semibold text-mist-200">
                These are planning aids, not observations. No candidate is a confirmed planet.
              </span>{" "}
              Transit times assume a constant period; visibility ignores weather, moonlight and telescope limits; RV and
              imaging goals are benchmarks, not guarantees.{" "}
              <Link href="/followup" className="link-underline">
                All follow-up dossiers
              </Link>{" "}
              ·{" "}
              <Link href="/methods#dossiers" className="link-underline">
                Method and limits
              </Link>
              .
            </p>
          </div>
          <div className="panel mt-6 overflow-x-auto rounded-2xl p-4 thin-scroll sm:p-5">
            <table className="w-full min-w-[880px] border-collapse text-left text-sm">
              <thead>
                <tr className="text-[11px] text-mist-400">
                  <th scope="col" className="py-2 pr-3 font-semibold">Candidate</th>
                  <th scope="col" className="px-3 py-2 font-semibold">Next observable transit (UTC)</th>
                  <th scope="col" className="px-3 py-2 font-semibold">Best site</th>
                  <th scope="col" className="px-3 py-2 font-semibold">RV K (10 M⊕) · epochs</th>
                  <th scope="col" className="py-2 pl-3 font-semibold">Imaging focus</th>
                </tr>
              </thead>
              <tbody>
                {followupDossiers.dossiers.map((d) => {
                  const first = d.transits.next_observable[0] ?? null;
                  const im = d.imaging;
                  const focus: string[] = [];
                  if (im.high_ruwe)
                    focus.push(im.ruwe != null ? `High RUWE (${fmtNum(im.ruwe, 2)})` : findingLabel("high_ruwe"));
                  if (im.n_neighbors_within_pixel > 0)
                    focus.push(`${im.n_neighbors_within_pixel} Gaia neighbour${im.n_neighbors_within_pixel === 1 ? "" : "s"} within ${fmtNum(im.tess_pixel_arcsec, 0)}″`);
                  for (const f of im.findings) {
                    if (f === "high_ruwe" || f === "bright_neighbor_inside_pixel" || f === "faint_neighbor_inside_pixel") continue;
                    focus.push(findingLabel(f));
                  }
                  return (
                    <tr key={d.id} className="border-t hairline align-top">
                      <td className="py-3 pr-3">
                        <Link href={`/followup#${d.id.toLowerCase()}`} className="tnum font-semibold text-mist-100 hover:text-signal-300">
                          {d.id}
                        </Link>
                        <span className="block text-[11px] text-mist-500">TIC {d.tic}</span>
                      </td>
                      <td className="px-3 py-3">
                        {first ? (
                          <>
                            <span className="tnum block font-semibold text-mist-50">{fmtUtcDateTime(first.mid_utc)}</span>
                            <span className="block text-[11px] text-mist-400">
                              {fmtNum(d.transits.n_observable_in_window)} of {fmtNum(d.transits.n_predicted_in_window)} predicted transits observable
                            </span>
                          </>
                        ) : (
                          <span className="text-mist-500">None in window</span>
                        )}
                      </td>
                      <td className="px-3 py-3 text-mist-300">
                        {first ? (
                          <>
                            <span className="block">{first.best_site}</span>
                            <span className="block text-[11px] text-mist-500">
                              {fmtNum(first.best_altitude_deg, 0)}° · {first.n_sites} site{first.n_sites === 1 ? "" : "s"}
                            </span>
                          </>
                        ) : (
                          "—"
                        )}
                      </td>
                      <td className="tnum px-3 py-3 text-mist-300">
                        {d.rv.k_ms_10_mearth != null ? `${fmtNum(d.rv.k_ms_10_mearth, 2)} m/s` : "—"}
                        <span className="block text-[11px] text-mist-500">
                          ≥ {d.rv.n_epochs_5sigma != null ? fmtNum(d.rv.n_epochs_5sigma) : "—"} epochs at 1.5 m/s
                        </span>
                      </td>
                      <td className="px-3 py-3 text-xs leading-relaxed text-mist-400">{focus.join(" · ") || "Check for faint companions"}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {/* Single-transit and long-period search */}
      {longSearch && (
        <section id="longsearch" className="mx-auto max-w-7xl scroll-mt-20 px-5 pb-4 pt-2 sm:px-8">
          <div className="max-w-3xl">
            <p className="text-[13px] font-medium text-signal-300">
              Single-transit and long-period search · {fmtNum(longSearch.scope.n_sectors_searched)} sectors
            </p>
            <h2 className="mt-2 font-display text-4xl text-mist-50 sm:text-[2.9rem] sm:leading-tight">
              What about dips that do not repeat?
            </h2>
            <p className="mt-4 text-base leading-relaxed text-mist-300">
              A periodic search misses a star that dims only once or twice in the archive. We scanned all{" "}
              {fmtNum(longSearch.scope.n_sectors_searched)} cached 2-minute sectors of all {longSearch.scope.n_stars}{" "}
              survey stars ({longSearch.scope.n_flagged_stars ?? longSearch.scope.n_stars - (longSearch.scope.n_unflagged_stars ?? 0)}{" "}
              flagged and {longSearch.scope.n_unflagged_stars ?? 0} unflagged, with Sectors 108–109 downloaded for the
              unflagged stars) with a long 1.8-day detrending window and a box matched filter, and kept events with local depth SNR ≥{" "}
              {fmtNum(Number(longSearch.settings.detection_snr), 1)}. Each event was compared with the main signal,
              the refined extension ephemeris, every extension candidate and every BLS peak at primary and secondary
              phase, and tested for common-mode coincidence, trends in the standard flattened residual, and an
              off-target light-curve centroid shift. Each kept peak is fitted from every duration in the 0.96–12 h
              grid and the valid fit with the highest local-depth SNR is kept.{" "}
              {longSearch.counts.n_single_transit_candidates === 0
                ? "No unmatched candidate survived."
                : `The unmatched candidate${longSearch.counts.n_single_transit_candidates === 1 ? "" : "s"} ${
                    longSearch.single_transit_candidates.map((s) => `${s.id} (Sector ${s.sector})`).join(", ")
                  } ${longSearch.counts.n_single_transit_candidates === 1 ? "was" : "were"} then checked at the event epoch with the same TPF difference-image code used for the planet candidates.`}{" "}
              Every star is searched in all its cached sectors, and each candidate is combined with the other sectors:
              a clean matching dip in k other independent sectors lowers the false-alarm probability roughly from p to
              p^(k+1), one factor of p per confirming sector; a missing dip does not lower it when that sector does
              not cover the event time.
            </p>
            <p className="mt-3 text-sm leading-relaxed text-mist-400">
              {fmtNum(longSearch.counts.n_events_snr_ge_7)} events passed the SNR cut.{" "}
              {fmtNum(longSearch.counts.n_events_matched_existing_ephemeris)} are predicted by an existing ephemeris,{" "}
              {longSearch.counts.n_events_common_mode} are common-mode suspects, {longSearch.counts.n_events_trend_suspect}{" "}
              are trend suspects, and {longSearch.counts.n_events_known_star_dip} fall on known objects.{" "}
              {longSearch.counts.n_single_transit_candidates === 0
                ? "No unmatched single-transit candidate survived."
                : `${longSearch.counts.n_single_transit_candidates} unmatched single-transit candidate survived: ${longSearch.single_transit_candidates.map((s) => s.id).join(", ")}.`}{" "}
              Pairing clean unmatched events for P ≥ {fmtNum(Number(longSearch.settings.long_period_min_days), 0)} days{" "}
              {longSearch.counts.n_long_period_candidates === 0
                ? "found no surviving period."
                : `found ${longSearch.counts.n_long_period_candidates} pairs (${longSearch.counts.n_new_long_period_candidates} not predicted by an existing ephemeris; ${longSearch.long_period_candidates.map((c) => `${c.id}: ${c.status}`).join(", ")}).`}{" "}
              <Link href="/methods#longsearch" className="link-underline">
                Method, validation and limits
              </Link>
              .
            </p>
          </div>
          {longSearch.single_transit_candidates.map((cand) => {
            const px = singleEventPixel?.candidates.find((c) => c.id === cand.id) ?? null;
            return (
            <article key={`${cand.id}-${cand.sector}-${cand.tc_btjd}`} className="panel mt-6 rounded-2xl p-5 sm:p-6">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <p className="text-[11px] font-medium uppercase tracking-[0.16em] text-mist-500">
                    Single-transit candidate (not confirmed)
                    {cand.rank != null ? ` · rank #${cand.rank} of ${longSearch.counts.n_ranked_candidates}` : ""}
                  </p>
                  <h3 className="mt-1 font-display text-3xl text-mist-50">{cand.id}</h3>
                  <p className="tnum mt-1 text-xs text-mist-400">
                    TIC {cand.tic} · Sector {cand.sector} · BJD {fmtNum(cand.tc_btjd, 3)} · star label{" "}
                    <code>{cand.star_label}</code>
                  </p>
                </div>
                <div className="flex flex-wrap items-center gap-4">
                  {eventViewer?.events.some((e) => e.id === cand.id && e.sector === cand.sector) && (
                    <Link
                      href={`/events/${cand.id}?sector=${cand.sector}`}
                      className="link-underline inline-flex min-h-8 items-center text-sm font-semibold text-signal-200"
                      data-testid={`event-viewer-link-${cand.id}`}
                    >
                      Open event viewer
                    </Link>
                  )}
                  <Link
                    href={`/candidates/${cand.id}`}
                    className="link-underline inline-flex min-h-8 items-center text-sm font-semibold text-mist-100"
                  >
                    Candidate page
                  </Link>
                </div>
              </div>
              <dl className="mt-4 grid grid-cols-2 gap-x-4 gap-y-3 border-t hairline pt-4 sm:grid-cols-3 lg:grid-cols-6">
                <div>
                  <dt className="text-[11px] text-mist-500">Local depth</dt>
                  <dd className="tnum mt-0.5 text-sm font-semibold text-mist-50">
                    {fmtNum(cand.depth_ppm, 0)} ± {fmtNum(cand.depth_err_ppm, 0)} ppm
                  </dd>
                </div>
                <div>
                  <dt className="text-[11px] text-mist-500">Duration</dt>
                  <dd className="tnum mt-0.5 text-sm font-semibold text-mist-50">{fmtNum(cand.duration_hours, 1)} h</dd>
                </div>
                <div>
                  <dt className="text-[11px] text-mist-500">Local SNR</dt>
                  <dd className="tnum mt-0.5 text-sm font-semibold text-mist-50">{fmtNum(cand.snr, 1)}σ</dd>
                </div>
                <div>
                  <dt className="text-[11px] text-mist-500">Standard residual</dt>
                  <dd className="tnum mt-0.5 text-sm font-semibold text-mist-50">
                    {cand.resid_depth_ppm != null ? `${fmtNum(cand.resid_depth_ppm, 0)} ppm` : "—"}
                    {cand.resid_ratio != null ? ` (${fmtNum(cand.resid_ratio, 2)}×)` : ""}
                  </dd>
                </div>
                <div>
                  <dt className="text-[11px] text-mist-500">Implied radius if on target</dt>
                  <dd className="tnum mt-0.5 text-sm font-semibold text-mist-50">
                    {cand.implied_radius_rjup != null ? `${fmtNum(cand.implied_radius_rjup, 2)} R♃` : "—"}
                  </dd>
                </div>
                <div>
                  <dt className="text-[11px] text-mist-500">Centroid offset</dt>
                  <dd className="tnum mt-0.5 text-sm font-semibold text-mist-50">
                    {cand.centroid
                      ? `${fmtNum(cand.centroid.offset_px, 3)} px (${fmtNum(cand.centroid.significance, 1)}σ)`
                      : "—"}
                  </dd>
                </div>
              </dl>
              {cand.rank != null && (
                <div className="mt-4 grid gap-3 rounded-xl border hairline bg-night-950/50 p-4 sm:grid-cols-2">
                  <div>
                    <p className="text-[11px] font-medium uppercase tracking-[0.14em] text-mint-300">
                      Why it is still a candidate
                    </p>
                    <p className="mt-1 text-xs leading-relaxed text-mist-300">{cand.survives_reason}</p>
                  </div>
                  <div>
                    <p className="text-[11px] font-medium uppercase tracking-[0.14em] text-coral-300">
                      Main reason it could be wrong
                    </p>
                    <p className="mt-1 text-xs leading-relaxed text-mist-300">{cand.main_risk}</p>
                  </div>
                  {cand.explain_away_score != null && (
                    <p className="tnum text-[11px] text-mist-500 sm:col-span-2">
                      Explain-away score {fmtNum(cand.explain_away_score, 1)} / 100
                      {cand.explain_away_score_low != null && cand.explain_away_score_high != null
                        ? ` · range ${fmtNum(cand.explain_away_score_low, 1)}–${fmtNum(cand.explain_away_score_high, 1)}`
                        : ""}{" "}
                      (higher is harder to explain away)
                    </p>
                  )}
                </div>
              )}
              {cand.multi_sector && (
                <p className="mt-3 text-xs leading-relaxed text-mist-400">
                  <strong className="text-mist-200">Multi-sector check:</strong>{" "}
                  {cand.multi_sector.n_sectors_searched} sectors searched for this star ({" "}
                  {cand.multi_sector.sectors_searched.join(", ")}). {cand.multi_sector.false_alarm_effect}
                </p>
              )}
              <p className="mt-4 text-xs leading-relaxed text-mist-400">
                One dip in Sector {cand.sector} that no existing ephemeris predicts. The standard 0.75-day residual
                confirms the dip, {px?.verdict === "off_target"
                  ? "but the single-event pixel check places the dimming source off target. This is not a planet confirmation: imaging must rule out the blend first, and radial-velocity monitoring is on hold until then."
                  : "the centroid agrees with the target, and radial-velocity monitoring is still needed to tell a transit from a blend or a stellar event."}{" "}
                {cand.n_coincident > 1
                  ? `It shares its window with ${cand.n_coincident - 1} other flagged star${cand.n_coincident - 1 === 1 ? "" : "s"}, below the common-mode threshold of ${Number(longSearch.settings.coincidence_min_stars)}.`
                  : `No other flagged star dims in the same window (common-mode threshold ${Number(longSearch.settings.coincidence_min_stars)}).`}{" "}
                {cand.flags.length > 0 ? `Flags: ${cand.flags.join(", ")}. ` : "No warning flags. "}
              </p>
              {px && (
                <div className="mt-4 rounded-xl border hairline bg-night-950/50 p-4">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <p className="text-[11px] font-medium uppercase tracking-[0.16em] text-mist-500">
                      Pixel-level difference image · Sector {px.sector}
                    </p>
                    <PixelVerdictBadge verdict={px.verdict} />
                  </div>
                  <dl className="mt-3 grid grid-cols-2 gap-x-4 gap-y-3 sm:grid-cols-4">
                    <div>
                      <dt className="text-[11px] text-mist-500">Pixel amplitude</dt>
                      <dd className="tnum mt-0.5 text-sm font-semibold text-mist-50">
                        {px.amplitude_ppm != null
                          ? `${fmtNum(px.amplitude_ppm, 0)} ± ${fmtNum(px.amplitude_err_ppm ?? 0, 0)} ppm`
                          : "—"}
                      </dd>
                    </div>
                    <div>
                      <dt className="text-[11px] text-mist-500">Pixel SNR</dt>
                      <dd className="tnum mt-0.5 text-sm font-semibold text-mist-50">
                        {px.amplitude_snr != null ? `${fmtNum(px.amplitude_snr, 1)}σ` : "—"}
                      </dd>
                    </div>
                    <div>
                      <dt className="text-[11px] text-mist-500">Centroid offset</dt>
                      <dd className="tnum mt-0.5 text-sm font-semibold text-mist-50">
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
                      <dt className="text-[11px] text-mist-500">In-transit cadences</dt>
                      <dd className="tnum mt-0.5 text-sm font-semibold text-mist-50">
                        {px.in_transit ? `${px.in_transit.used} / ${px.in_transit.expected}` : "—"}
                      </dd>
                      {px.in_transit?.coverage != null && (
                        <p className="tnum mt-0.5 text-[11px] text-mist-500">
                          {fmtNum(px.in_transit.coverage * 100, 1)}% used
                        </p>
                      )}
                    </div>
                  </dl>
                  <p className="mt-3 text-xs leading-relaxed text-mist-400">
                    {px.verdict === "inconclusive"
                      ? "The single-epoch difference image does not detect the dip at 3σ, so this test cannot confirm whether the dip is on the target star; it is not evidence for an off-target source."
                      : px.verdict === "off_target"
                        ? "The difference image places the dimming source off the target star."
                        : "The difference image places the dimming source on the target star within this test's precision; that does not confirm a transit or planet."}{" "}
                    The {px.sectors[0]?.n_controls ?? 0}-control-epoch calibration gives a {" "}
                    {fmtNum(px.amplitude_err_ppm ?? 0, 0)} ppm amplitude error, compared with the {" "}
                    {fmtNum(px.sectors[0]?.formal_amplitude_err_ppm ?? 0, 0)} ppm formal out-of-transit error; the
                    control-epoch calibration is the larger, more conservative error and sets the verdict. The centroid
                    offset is {fmtNum(px.offset_px ?? 0, 2)} ± {fmtNum(px.offset_err_px ?? 0, 2)} px ({" "}
                    {fmtNum(px.offset_snr ?? 0, 1)}σ) on a {fmtNum(px.pixel_scale_arcsec ?? 0, 2)}″ pixel scale. The
                    light-curve depth of {fmtNum(cand.depth_ppm, 0)} ± {fmtNum(cand.depth_err_ppm, 0)} ppm is measured on
                    the detrended light curve, not on raw pixels; the light-curve event itself has SNR {fmtNum(cand.snr, 1)}σ.{" "}
                    {(px.in_transit?.manual_exclude ?? 0) + (px.in_transit?.other_quality ?? 0) > 0
                      ? `${px.in_transit?.manual_exclude ?? 0} manual-exclude and ${px.in_transit?.other_quality ?? 0} other quality cadences were not fitted. `
                      : ""}
                    Sector {px.sector} TPF <code>{px.sectors[0]?.tpf_file ?? "—"}</code> ({" "}
                    <code>{px.sectors[0]?.tpf_source ?? "—"}</code>).
                  </p>
                </div>
              )}
            </article>
            );
          })}
          {longSearch.candidate_ranking && longSearch.candidate_ranking.length > 0 && (
            <div
              id="candidate-ranking"
              className="mt-6 rounded-2xl border hairline bg-night-950/40 p-5 sm:p-6"
              data-testid="candidate-ranking"
            >
              <p className="text-[11px] font-medium uppercase tracking-[0.16em] text-signal-300">
                Candidate ranking · hardest to explain away first
              </p>
              <h3 className="mt-1 font-display text-2xl text-mist-50">
                Every surviving candidate, with its reason and its main risk
              </h3>
              <p className="mt-2 max-w-3xl text-xs leading-relaxed text-mist-400">
                The explain-away score adds points for local SNR, residual consistency, an on-target centroid,
                planet-like shape and matching dips in other sectors. For pairs, a weak extra epoch (SNR below 5 or
                depth below half the pair mean) earns 3 points instead of 10. The range beside each point score comes
                from plus or minus one sigma measurement uncertainty in those inputs; flags and counts stay fixed.
                It is a transparent ranking aid, not a probability and not a planet confirmation. Scores do not use the
                candidate label. Each row lists every expected and searched sector of that star; a missing or short
                sector is marked so it cannot be hidden by the word "searched".
              </p>
              <div className="mt-4 space-y-3">
                {longSearch.candidate_ranking.map((r) => {
                  const detail = r.kind === "single_transit"
                    ? longSearch.single_transit_candidates.find((s) => s.id === r.id && s.sector === r.sector)
                    : longSearch.long_period_candidates.find((c) => c.id === r.id);
                  const ms = detail?.multi_sector;
                  const hasViewer = r.kind === "single_transit" && eventViewer?.events.some(
                    (e) => e.id === r.id && e.sector === r.sector,
                  );
                  const pxEvent = r.kind === "single_transit"
                    ? singleEventPixel?.candidates.find((p) => p.id === r.id && p.sector === r.sector) ?? null
                    : null;
                  const coverageRows = ms?.coverage_map ?? [];
                  const eventSectors = r.kind === "single_transit" && r.sector != null ? [r.sector] : [];
                  const definingSectors = detail && "defining_events" in detail
                    ? detail.defining_events.map((e) => e.sector)
                    : [];
                  return (
                    <article
                      key={`${r.kind}-${r.id}-${r.sector ?? r.period_days ?? 0}`}
                      className="rounded-xl border hairline bg-night-950/50 p-4"
                      data-testid="ranking-row"
                      data-rank={r.rank}
                      data-candidate-id={r.id}
                    >
                      <div className="flex flex-wrap items-start justify-between gap-2">
                        <div className="min-w-0">
                          <p className="tnum text-[11px] text-mist-500">
                            Rank #{r.rank} · {r.kind === "single_transit" ? "single transit" : "long period"}
                            {r.sector != null ? ` · Sector ${r.sector}` : ""}
                            {r.period_days != null ? ` · trial P = ${fmtNum(r.period_days, 3)} d` : ""}
                            {r.dt_days != null ? ` · dip gap ${fmtNum(r.dt_days, 2)} d` : ""}
                          </p>
                          <h4 className="mt-0.5 break-words font-display text-xl text-mist-50">
                            {r.id}{" "}
                            <span className="font-sans text-xs font-normal text-mist-400">
                              {r.classification.replace(/_/g, " ")}
                              {r.planet_like ? " · planet-like" : ""}
                            </span>
                          </h4>
                        </div>
                        <div className="flex flex-wrap items-center gap-2">
                          <span
                            className="tnum rounded-full border hairline px-2.5 py-1 text-xs font-semibold text-mist-200"
                            data-testid="ranking-score"
                          >
                            score {fmtNum(r.score, 1)}
                          </span>
                          {r.score_low != null && r.score_high != null && (
                            <span
                              className="tnum rounded-full border hairline px-2.5 py-1 text-[11px] text-mist-400"
                              data-testid="ranking-score-range"
                            >
                              range {fmtNum(r.score_low, 1)}–{fmtNum(r.score_high, 1)}
                            </span>
                          )}
                        </div>
                      </div>
                      <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-2">
                        {hasViewer && (
                          <Link
                            href={`/events/${r.id}?sector=${r.sector}`}
                            className="link-underline inline-flex min-h-8 items-center text-xs font-semibold text-signal-200"
                            data-testid={`ranking-viewer-link-${r.id}`}
                          >
                            Open interactive single-event viewer →
                          </Link>
                        )}
                        {pxEvent && (
                          <span
                            className={`tnum text-[11px] ${pxEvent.verdict === "off_target" ? "text-coral-300" : "text-mist-400"}`}
                            data-testid={`ranking-pixel-verdict-${r.id}`}
                          >
                            Single-event pixel check: {pxEvent.verdict.replace(/_/g, " ")}
                            {pxEvent.offset_px != null ? ` (offset ${fmtNum(pxEvent.offset_px, 2)} px)` : ""}
                            {pxEvent.verdict === "off_target" ? " · not a planet confirmation" : ""} · not used in score
                          </span>
                        )}
                      </div>
                      <div className="mt-3 grid gap-3 sm:grid-cols-2">
                        <div>
                          <p className="text-[11px] font-medium uppercase tracking-[0.14em] text-mint-300">
                            Why it is still a candidate
                          </p>
                          <p className="mt-1 text-xs leading-relaxed text-mist-300">{r.survives_reason}</p>
                        </div>
                        <div>
                          <p className="text-[11px] font-medium uppercase tracking-[0.14em] text-coral-300">
                            Main reason it could be wrong
                          </p>
                          <p className="mt-1 text-xs leading-relaxed text-mist-300">{r.main_risk}</p>
                        </div>
                      </div>
                      {r.rank_factors?.length > 0 && (
                        <p className="mt-2 text-[11px] leading-relaxed text-mist-500">
                          Rank factors: {r.rank_factors.join("; ")}
                        </p>
                      )}
                      {coverageRows.length > 0 && (
                        <SectorCoverage
                          candidateId={r.id}
                          rows={coverageRows}
                          eventSectors={eventSectors}
                          definingSectors={definingSectors}
                        />
                      )}
                      {ms && (
                        <p className="mt-3 text-[11px] leading-relaxed text-mist-500">
                          Multi-sector: {ms.false_alarm_effect}
                        </p>
                      )}
                    </article>
                  );
                })}
              </div>
            </div>
          )}
          {longSearch.validation && (
            <div className="mt-6 rounded-2xl border hairline bg-night-950/40 p-5 sm:p-6">
              <div className="grid gap-5 lg:grid-cols-12">
                <div className="lg:col-span-4">
                  <p className="font-display text-2xl text-mist-50">Can the single-event search be trusted?</p>
                  <p className="mt-2 text-xs leading-relaxed text-mist-400">
                    We injected single box dips at three positions in 10 real cached sectors and ran the same search.
                    Each matched-filter peak is fitted from every duration in the 0.96–12 h grid and the highest-SNR
                    valid fit is kept. Recovery requires the right time, a fitted duration within 0.5–1.8× and SNR ≥ 7;
                    an event already present in the un-injected sector at SNR ≥ 7 and at least half the recovered depth
                    is excluded as a background coincidence. A single dip is much harder than a stacked periodic
                    signal: these light curves have median noise around 1000 ppm per 2-minute cadence.
                  </p>
                </div>
                <div className="lg:col-span-8">
                  <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
                    {longSearch.validation.injection_recovery.summary.map((row) => (
                      <div key={row.depth_ppm} className="rounded-xl border hairline bg-night-950/50 p-4">
                        <p className="tnum text-xs text-mist-400">{fmtNum(row.depth_ppm, 0)} ppm · 1.9–12 h</p>
                        <p className="tnum mt-1 font-display text-3xl text-mist-50">
                          {floorPct(row.rate, 1)}
                        </p>
                        <p className="tnum mt-1 text-[11px] text-mist-500">
                          {row.n_recovered} of {row.n} recovered · {row.n_clean} clean · {row.n_background} background excluded
                          {row.n_background_sites != null ? ` · ${row.n_background_sites} background sites` : ""}
                        </p>
                      </div>
                    ))}
                  </div>
                  <p className="mt-3 text-[11px] leading-relaxed text-mist-500">
                    Single dips remain incomplete because of noise, red-noise trends and detrending attenuation of long
                    events.{" "}
                    {longSearchAtt && longSearchAtt.rows.length === 3
                      ? `A direct 12-hour injection check gives median recovered depth fractions of ${fmtNum(longSearchAtt.rows[0].median_depth_fraction ?? 0, 2)} at 1.8 d, ${fmtNum(longSearchAtt.rows[1].median_depth_fraction ?? 0, 2)} at 2.4 d and ${fmtNum(longSearchAtt.rows[2].median_depth_fraction ?? 0, 2)} at 3.0 d, while matched-filter peaks at the injected time are ${longSearchAtt.rows[0].n_peak}/${longSearchAtt.rows[0].n}, ${longSearchAtt.rows[1].n_peak}/${longSearchAtt.rows[1].n} and ${longSearchAtt.rows[2].n_peak}/${longSearchAtt.rows[2].n}. Wider windows preserve more depth but recover no more peaks, so the 1.8-day window is kept.`
                      : ""}{" "}
                    Shallow single transits below about 1000 ppm are therefore incomplete; the periodic pipeline remains
                    the main way to find them.{" "}
                    {longSearchSensitivity && (
                      <>
                        {" "}Sensitivity pass: kept {longSearchSensitivity.selected === "baseline" ? "the baseline 1.8-day detrending and aperture" : longSearchSensitivity.selected} after testing{" "}
                        {longSearchSensitivity.variants.length} alternatives on the same injection grid and background check ({
                          longSearchSensitivity.variants.map((v) => `${v.name}: ${v.decision}`).join(", ")
                        }). A variant is kept only if background counts do not rise and 300–1200 ppm recovery improves.
                      </>
                    )}{" "}
                    {longSearch.validation.data_integrity && (
                      <>
                        Integrity probes: strong injection {
                          longSearch.validation.data_integrity.strong_injection_probe.n_found}/{
                          longSearch.validation.data_integrity.strong_injection_probe.n_probes} found;
                        background gate {longSearch.validation.data_integrity.background_gate_probe.passed ? "passed" : "failed"}.
                      </>
                    )}
                  </p>
                </div>
              </div>
            </div>
          )}
        </section>
      )}

      {secondLook && <SecondLookSection payload={secondLook} />}

      {/* Global period-alias and harmonic search */}
      {aliasSearch && (
        <section id="aliassearch" className="mx-auto max-w-7xl scroll-mt-20 px-5 pb-8 pt-6 sm:px-8">
          <div className="max-w-3xl">
            <p className="text-[13px] font-medium text-signal-300">
              Global period-alias and harmonic search · {fmtNum(aliasSearch.counts.n_stars)} inconsistent signals
            </p>
            <h2 className="mt-2 font-display text-4xl text-mist-50 sm:text-[2.9rem] sm:leading-tight">
              Can another period explain the inconsistent signals?
            </h2>
            <p className="mt-4 text-base leading-relaxed text-mist-300">
              The extended-baseline stage refines each 54-day period only within ±1.5% in frequency. A signal at a
              harmonic, submultiple or sampling-window alias would stay out of reach. This stage stitches every cached
              sector of the {fmtNum(aliasSearch.counts.n_stars)} stars labelled <code>inconsistent_signal</code> ({" "}
              {fmtNum(aliasSearch.scope.n_sectors_searched)} sectors, {fmtCompact(aliasSearch.scope.n_cadences)} cadences)
              and checks {fmtNum(aliasSearch.counts.n_candidates_tested)} periods built from the stored signal, the
              survey Lomb–Scargle period, the global peak and the top BLS peaks.
            </p>
            <p className="mt-3 text-sm leading-relaxed text-mist-400">
              {aliasSearch.counts.n_resolved_period === 0
                ? "No alias or harmonic period gave consistent dips that also capture the original dips."
                : `${aliasSearch.counts.n_resolved_period} stars have a consistent new period.`}{" "}
              {aliasSearch.counts.n_resolved_variability} stars are resolved as coherent periodic stellar variability,
              and {aliasSearch.counts.n_unresolved} remain unresolved. A variability outcome means the smooth signal
              explains the light curve and no consistent dip ephemeris was found; it does not identify the physical
              cause. No star label changed and no candidate is a confirmed planet.{" "}
              <Link href="/methods#aliassearch" className="link-underline">
                Method, thresholds and limits
              </Link>
              .
            </p>
          </div>

          <div className="mt-6 grid gap-6 lg:grid-cols-12">
            {oso045 && (
              <article className="panel min-w-0 rounded-2xl p-5 sm:p-6 lg:col-span-5">
                <p className="text-[11px] font-medium uppercase tracking-[0.16em] text-mist-500">
                  Resolved as coherent variability · not a planet
                </p>
                <div className="mt-1 flex flex-wrap items-baseline justify-between gap-2">
                  <h3 className="font-display text-3xl text-mist-50">{oso045.id}</h3>
                  <span className="tnum text-xs text-mist-400">TIC {oso045.tic}</span>
                </div>
                <p className="mt-3 text-sm leading-relaxed text-mist-300">
                  The stored BLS ephemeris at {fmtNum(oso045.signal.period_days, 4)} d carries hard flags{" "}
                  {oso045.signal.hard_flags.join(", ")}. Across all {oso045.n_sectors} cached sectors, a coherent signal
                  at <strong className="text-mist-100">{fmtNum(oso045.variability.period_days, 4)} d</strong> explains{" "}
                  {fmtNum(oso045.variability.variation_explained * 100, 1)}% of the raw scatter. None of the{" "}
                  {oso045.period_search.n_candidates} alias or harmonic periods tested passed. The 12.99-day dips are
                  not supported: the smooth signal is consistent with stellar variability, and this is not a planet.
                </p>
                <dl className="mt-4 grid grid-cols-2 gap-x-4 gap-y-3 border-t hairline pt-4 sm:grid-cols-3">
                  <div>
                    <dt className="text-[11px] text-mist-500">Variability period</dt>
                    <dd className="tnum mt-0.5 text-sm font-semibold text-mist-50">
                      {fmtNum(oso045.variability.period_days, 4)} d
                    </dd>
                  </div>
                  <div>
                    <dt className="text-[11px] text-mist-500">LS power</dt>
                    <dd className="tnum mt-0.5 text-sm font-semibold text-mist-50">
                      {fmtNum(oso045.variability.power_at_period, 3)}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-[11px] text-mist-500">Amplitude</dt>
                    <dd className="tnum mt-0.5 text-sm font-semibold text-mist-50">
                      {fmtNum(oso045.variability.amplitude_ppm, 0)} ppm
                    </dd>
                  </div>
                  <div>
                    <dt className="text-[11px] text-mist-500">Variation explained</dt>
                    <dd className="tnum mt-0.5 text-sm font-semibold text-mist-50">
                      {fmtNum(oso045.variability.variation_explained * 100, 1)}%
                    </dd>
                  </div>
                  <div>
                    <dt className="text-[11px] text-mist-500">Phase scatter</dt>
                    <dd className="tnum mt-0.5 text-sm font-semibold text-mist-50">
                      {fmtNum(oso045.variability.phase_scatter_deg ?? 0, 1)}°
                    </dd>
                  </div>
                  <div>
                    <dt className="text-[11px] text-mist-500">Sectors with signal</dt>
                    <dd className="tnum mt-0.5 text-sm font-semibold text-mist-50">
                      {oso045.variability.n_sectors_with_amplitude}/{oso045.variability.n_sectors}
                    </dd>
                  </div>
                </dl>
                <p className="tnum mt-4 text-xs text-mist-400">
                  {oso045.period_search.n_candidates} alias/harmonic periods checked · {oso045.period_search.n_passed}{" "}
                  passed · P₀ / P_var = {fmtNum(oso045.variability.p0_ratio ?? 0, 2)}
                </p>
                <Link
                  href={`/candidates/${oso045.id}`}
                  className="link-underline mt-3 inline-flex min-h-8 items-center text-sm font-semibold text-mist-100"
                >
                  OSO-045 candidate page
                </Link>
              </article>
            )}

            <div className="min-w-0 lg:col-span-7">
              <div className="panel rounded-2xl p-5 sm:p-6">
                <h3 className="font-display text-2xl text-mist-50">Resolved as coherent variability</h3>
                <p className="mt-1.5 text-xs leading-relaxed text-mist-400">
                  These {aliasVariability.length} stars pass every variability cut and have no consistent alias or
                  harmonic dip period. P₀ is the stored transit period; P_var is the dominant period of the smooth
                  signal. The label stays <code>inconsistent_signal</code>.
                </p>
                <div className="mt-4 overflow-x-auto thin-scroll">
                  <table className="w-full min-w-[520px] border-collapse text-left text-sm">
                    <thead>
                      <tr className="text-[11px] text-mist-400">
                        <th scope="col" className="py-2 pr-3 font-semibold">Star</th>
                        <th scope="col" className="px-3 py-2 font-semibold">P₀ (d)</th>
                        <th scope="col" className="px-3 py-2 font-semibold">P_var (d)</th>
                        <th scope="col" className="px-3 py-2 font-semibold">Relation</th>
                        <th scope="col" className="px-3 py-2 font-semibold">Amplitude</th>
                        <th scope="col" className="py-2 pl-3 font-semibold">Explained</th>
                      </tr>
                    </thead>
                    <tbody>
                      {aliasVariability.map((s) => (
                        <tr key={s.id} className="border-t hairline">
                          <td className="py-2 pr-3">
                            <Link
                              href={`/candidates/${s.id}`}
                              className="tnum font-semibold text-mist-100 hover:text-signal-300"
                            >
                              {s.id}
                            </Link>
                          </td>
                          <td className="tnum px-3 py-2 text-mist-300">{fmtNum(s.signal.period_days, 4)}</td>
                          <td className="tnum px-3 py-2 font-semibold text-mist-50">
                            {fmtNum(s.variability.period_days, 4)}
                          </td>
                          <td className="px-3 py-2 text-xs text-mist-400">
                            {aliasRelationLabel(s.variability.relation_to_signal)}
                          </td>
                          <td className="tnum px-3 py-2 text-mist-300">
                            {fmtNum(s.variability.amplitude_ppm, 0)} ppm
                          </td>
                          <td className="tnum py-2 pl-3 text-mist-300">
                            {fmtNum(s.variability.variation_explained * 100, 0)}%
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                {aliasPeriods.length > 0 && (
                  <p className="mt-3 text-xs text-mist-300">
                    Stars with a consistent new period:{" "}
                    {aliasPeriods
                      .map((s) => `${s.id} (${fmtNum(s.resolution?.period_days ?? 0, 4)} d)`)
                      .join(", ")}
                    .
                  </p>
                )}
                <p className="mt-3 text-xs leading-relaxed text-mist-400">
                  <strong className="text-mist-200">Unresolved ({aliasUnresolved.length}):</strong>{" "}
                  {aliasUnresolved.map((s) => s.id).join(", ")}. These show neither coherent variability that passes
                  every cut nor a consistent alias or harmonic dip period.
                </p>
              </div>
            </div>
          </div>
        </section>
      )}

      {/* Validation summary */}
      <section className="mx-auto max-w-7xl px-5 pb-16 pt-6 sm:px-8">
        <div className="panel rounded-2xl p-6 sm:p-8">
          <div className="grid gap-8 lg:grid-cols-12">
            <div className="lg:col-span-4">
              <h2 className="font-display text-3xl text-mist-50 sm:text-4xl">Does the search work?</h2>
              <p className="mt-3 text-sm leading-relaxed text-mist-400">
                Before trusting the list, we ran the same search code on known planets and on real light curves
                with fake transits added. Single-sector recovery means finding the right period within 2% at the
                detection threshold. The multi-year test injects planets, binaries and blends into four real
                multi-year light curves and publishes recovery rates by depth, period and transit count.
              </p>
              <p className="mt-3 text-sm leading-relaxed text-mist-400">
                Weak spots are stated plainly: shallow blends (3000-6000 ppm) fall below the 0.02 px
                centroid threshold, odd/even and V-shape recovery is low under the current rules, and the
                main multi-year cases use a known ephemeris. A 12-case blind subset tests 54-day period
                discovery in 3-20 d, and a separate 16-case coarse global multi-year BLS grid covers 0.5-40 d
                including 20-40 d with 30-minute bins, one duration, frequency factor 200 and top-peak refinement;
                a full-resolution factor-2 multi-year grid is not run. A full-grid null period search checks
                unmodified weak-signal survey curves and the 4 quiet multi-year curves.
              </p>
              <div className="mt-4 flex flex-wrap gap-x-5 gap-y-2 text-sm font-semibold">
                <Link href="/methods#validation" className="link-underline inline-block text-mist-100">
                  See the validation detail
                </Link>
                <Link href="/methods#limits" className="link-underline inline-block text-mist-100">
                  Limits at a glance
                </Link>
              </div>
            </div>

            <div className="grid gap-5 sm:col-span-2 sm:grid-cols-2 lg:col-span-8">
              <div className="rounded-xl border hairline bg-night-950/40 p-5">
                <p className="text-xs text-mist-400">Known TOIs recovered</p>
                {pc ? (
                  <>
                    <p className="tnum mt-1 font-display text-4xl text-mist-50">
                      {pc.recovered} <span className="text-2xl text-mist-400">of {pc.total}</span>
                    </p>
                    <p className="mt-1.5 text-[11px] leading-relaxed text-mist-500">
                      The one miss, TOI 880.02, had a stronger 6.4-day signal in the same aperture that took the top
                      peaks.
                    </p>
                    <ul className="mt-3 space-y-1.5">
                      {pcCases.map((c) => (
                        <li key={c.tic} className="flex items-center justify-between gap-2 text-xs">
                          <span className="tnum text-mist-300">
                            TIC {c.tic} <span className="text-mist-500">· TOI {c.toi ?? "—"}</span>
                          </span>
                          <span
                            className={
                              c.recovered ? "font-semibold text-mint-300" : "font-semibold text-coral-300"
                            }
                          >
                            {c.recovered ? "recovered" : "missed"}
                          </span>
                        </li>
                      ))}
                    </ul>
                  </>
                ) : (
                  <p className="mt-2 text-sm text-mist-400">Validation run pending.</p>
                )}
              </div>

              <div className="rounded-xl border hairline bg-night-950/40 p-5">
                <p className="text-xs text-mist-400">Fake transits recovered</p>
                {inj && inj.length > 0 ? (
                  <>
                    <ul className="mt-3 space-y-3.5">
                      {inj.map((row) => (
                        <li key={row.depth_ppm}>
                          <div className="flex items-baseline justify-between gap-2 text-sm">
                            <span className="tnum text-mist-200">{fmtNum(row.depth_ppm)} ppm</span>
                            <span className="tnum text-xs text-mist-400">
                              {row.recovered} / {row.n}
                            </span>
                          </div>
                          <div className="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-mist-100/8">
                            <div
                              className="h-full rounded-full bg-signal-400"
                              style={{ width: `${Math.floor((row.rate ?? 0) * 100)}%` }}
                            />
                          </div>
                        </li>
                      ))}
                    </ul>
                    <p className="mt-4 text-xs leading-relaxed text-mist-500">
                      Synthetic transits injected into real survey light curves. Shallower transits are harder, as
                      expected.
                    </p>
                  </>
                ) : (
                  <p className="mt-2 text-sm text-mist-400">Validation run pending.</p>
                )}
              </div>
            </div>

            <div className="border-t hairline pt-6 lg:col-span-12">
              <div className="flex flex-wrap items-baseline justify-between gap-2">
                <h3 className="font-display text-2xl text-mist-50">Multi-year baseline and false positives</h3>
                <Link href="/methods#validation" className="link-underline text-xs font-semibold text-mist-300">
                  Full breakdowns and method
                </Link>
              </div>
              <p className="mb-4 mt-1.5 max-w-3xl text-sm leading-relaxed text-mist-400">
                Planets, eclipsing binaries and blends were injected into real four-sector light curves with
                baselines of 5.8&ndash;8.0 years and vetted and classified at the known injected ephemeris with
                the extended-baseline code. A 12-case blind subset at 600 ppm in 3-20 d tests period discovery:
                12/12 periods within 2%, next to 11/12 known-ephemeris labels on the same cases. A separate
                16-case coarse full multi-year global BLS grid covers 0.5-40 d including 20-40 d (30-minute bins,
                one duration, frequency factor 200, top-peak refinement; full-resolution factor-2 grid not run).
                A full-grid null period search runs the real search on 48 unmodified weak-signal survey curves
                and 4 quiet multi-year curves. Rates below are recovered / injected. For blends, a pixel-level
                difference-image rate on real TPF pixels sits next to the old centroid rate (same cases), with a
                noisy shot-noise repeat, a real-neighbour source repeat with its own out-of-transit flux and shot
                noise, and offset-SNR/null calibration. Binary diagnostics replay alternate odd/even and V-shape
                conditions without changing rules. The weak spots are listed under Limits at a glance on the
                Methods page; its tables also show, for every slice, the not-labelled-planet rate, the detected
                rate and the final label counts.
              </p>
              <MultiYearValidation data={multiYear ?? {}} compact />
            </div>
          </div>
        </div>
      </section>

      {/* New worlds teaser on a pale atlas leaf */}
      {recent && recentTop.length > 0 && (
        <section className="paper-section border-y border-night-950/15">
          <div className="mx-auto max-w-7xl px-5 py-16 sm:px-8">
            <div className="grid gap-8 lg:grid-cols-12">
              <div className="min-w-0 lg:col-span-5">
                <p className="text-[13px] font-semibold text-[#8a4d00]">
                  Confirmed by other teams, not by this project
                </p>
                <h2 className="mt-3 font-display text-4xl leading-tight text-paper-ink sm:text-[2.9rem]">
                  While we searched, others confirmed {recent.count} planets.
                </h2>
                <p className="mt-4 max-w-lg text-[0.98rem] leading-relaxed text-paper-muted">
                  These are confirmed planets with discovery year 2025 or 2026 in the NASA Exoplanet Archive. They
                  come from TESS, Gaia, JWST, ground-based surveys and other facilities. We list them for context —
                  they are not OSO discoveries.
                </p>
                <div className="mt-6 flex flex-wrap gap-x-8 gap-y-3">
                  {byYear.map((y) => (
                    <div key={y.year}>
                      <p className="tnum font-display text-3xl leading-none text-paper-ink">{fmtNum(y.count)}</p>
                      <p className="mt-1 text-xs text-paper-muted">confirmed in {y.year}</p>
                    </div>
                  ))}
                </div>
                <Link
                  href="/worlds"
                  className="mt-7 inline-flex items-center gap-2 rounded-full bg-paper-ink px-5 py-2.5 text-sm font-bold text-paper-50 transition-colors hover:bg-[#1b3458]"
                >
                  Open the 2025&ndash;2026 catalogue
                  <span aria-hidden="true">→</span>
                </Link>
              </div>

              <div className="min-w-0 lg:col-span-7">
                <div className="overflow-hidden rounded-2xl border border-paper-ink/15 bg-paper-50/70">
                  <ul className="divide-y divide-paper-ink/10 xl:hidden">
                    {recentTop.map((p) => (
                      <li key={`${p.pl_name}-${p.disc_pubdate}`} className="px-4 py-3.5">
                        <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
                          <a
                            href={p.archive_url}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="font-semibold text-paper-ink underline decoration-paper-ink/25 underline-offset-4 hover:decoration-paper-ink"
                          >
                            {p.pl_name}
                          </a>
                          <span className="tnum text-xs text-paper-ink">{p.disc_pubdate ?? "—"}</span>
                        </div>
                        <p className="mt-0.5 text-xs text-paper-muted">{p.hostname ?? "—"}</p>
                        <p className="mt-1.5 text-xs leading-relaxed text-paper-ink">
                          {p.discoverymethod ?? "—"} · {p.disc_facility ?? "—"} · {fmtRadius(p.pl_rade)}
                        </p>
                      </li>
                    ))}
                  </ul>
                  <div className="hidden overflow-x-auto thin-scroll xl:block">
                    <table className="w-full min-w-[560px] border-collapse text-left">
                      <caption className="sr-only">
                        The six most recently published confirmed planets in the archive snapshot.
                      </caption>
                      <thead>
                        <tr className="text-[11px] font-semibold text-paper-muted">
                          <th scope="col" className="px-4 py-3 sm:px-5">Planet</th>
                          <th scope="col" className="px-3 py-3">Published</th>
                          <th scope="col" className="px-3 py-3">Method</th>
                          <th scope="col" className="px-3 py-3">Facility</th>
                          <th scope="col" className="px-4 py-3 sm:px-5">Radius</th>
                        </tr>
                      </thead>
                      <tbody>
                        {recentTop.map((p) => (
                          <tr key={`${p.pl_name}-${p.disc_pubdate}`} className="border-t border-paper-ink/10">
                            <td className="px-4 py-3 sm:px-5">
                              <a
                                href={p.archive_url}
                                target="_blank"
                                rel="noopener noreferrer"
                                className="font-semibold text-paper-ink underline decoration-paper-ink/25 underline-offset-4 hover:decoration-paper-ink"
                              >
                                {p.pl_name}
                              </a>
                              <p className="mt-0.5 text-xs text-paper-muted">{p.hostname ?? "—"}</p>
                            </td>
                            <td className="tnum whitespace-nowrap px-3 py-3 text-sm text-paper-ink">{p.disc_pubdate ?? "—"}</td>
                            <td className="px-3 py-3 text-sm text-paper-ink">{p.discoverymethod ?? "—"}</td>
                            <td className="px-3 py-3 text-sm text-paper-ink">{p.disc_facility ?? "—"}</td>
                            <td className="tnum whitespace-nowrap px-4 py-3 text-sm text-paper-ink sm:px-5">
                              {fmtRadius(p.pl_rade)}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
                <p className="mt-3 text-xs text-paper-muted">
                  Source: NASA Exoplanet Archive, <span className="font-medium">pscomppars</span> table, snapshot of{" "}
                  {recent.generated_at.slice(0, 10)}. Distances are in parsecs in the full catalogue.
                </p>
              </div>
            </div>
          </div>
        </section>
      )}

      {/* Limits strip */}
      <section className="mx-auto max-w-7xl px-5 py-14 sm:px-8">
        <div className="grid gap-8 sm:grid-cols-3">
          <div>
            <h3 className="font-display text-2xl text-mist-50">What we can say</h3>
            <p className="mt-2 text-sm leading-relaxed text-mist-400">
              After the two-sector search and the multi-year re-test, {nPlanets ? `${nPlanets} signal${nPlanets === 1 ? "" : "s"}` : "no signal"} passed
              every automatic planet check, and {nVetted} stars show something worth a closer look. We also list
              signals that look like binaries, variable stars or blends, because they are useful either way.
            </p>
          </div>
          <div>
            <h3 className="font-display text-2xl text-mist-50">What we cannot say</h3>
            <p className="mt-2 text-sm leading-relaxed text-mist-400">
              We cannot call any of them a planet. Confirmation needs a stronger check that the dip is on the target star,
              a measured mass, and a published orbit. We did not use full-frame-image light curves, Kepler or K2
              data. TESS sectors are separated by gaps, so a long-baseline check only covers predicted transits
              that fall in observed sectors.
            </p>
          </div>
          <div>
            <h3 className="font-display text-2xl text-mist-50">What comes next</h3>
            <p className="mt-2 text-sm leading-relaxed text-mist-400">
              The strongest planet candidates are the ones to watch. A full pixel-level point-spread-function fit and
              radial-velocity measurements would settle them. All light-curve data, pixel checks, flags and catalogue
              checks are on each candidate page.{" "}
              <Link href="/methods" className="link-underline">
                Method and caveats
              </Link>
            </p>
          </div>
        </div>
      </section>
    </>
  );
}
