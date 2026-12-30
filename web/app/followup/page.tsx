import type { Metadata } from "next";
import Link from "next/link";
import { getDossiers } from "@/lib/data";
import {
  confidenceMeta,
  cx,
  fmtNum,
  fmtPeriod,
  fmtUtcDateTime,
  labelMeta,
  pixelVerdictMeta,
} from "@/lib/format";
import type { Dossier, DossierTransit } from "@/lib/types";

export const metadata: Metadata = {
  title: "Follow-up dossiers",
  description:
    "Follow-up planning dossiers for the six OpenSpace Observatory planet candidates: next observable transit dates, observatory visibility, needed radial-velocity measurements and high-resolution imaging. Not confirmed planets.",
};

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

function findingLabel(code: string): string {
  return FINDING_LABELS[code] ?? code.replaceAll("_", " ");
}

function transitSitesLabel(t: DossierTransit): string {
  return t.sites.map((s) => `${s.name} (${fmtNum(s.altitude_deg, 0)}°)`).join(", ");
}

function DossierSection({ d, windowDays }: { d: Dossier; windowDays: number }) {
  const tr = d.transits;
  const next = tr.next_transit;
  const firstObs = tr.next_observable[0] ?? null;
  const rv = d.rv;
  const im = d.imaging;
  const pv = pixelVerdictMeta(im.pixel_verdict);
  const conf = confidenceMeta(d.confidence);
  const lbl = labelMeta(d.label);
  const anchor = d.id.toLowerCase();

  return (
    <article id={anchor} className="panel mt-8 scroll-mt-24 rounded-2xl p-5 sm:p-6 lg:p-8">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <p className="text-[11px] font-medium uppercase tracking-[0.16em] text-mist-500">
            Follow-up dossier · {lbl.short.toLowerCase()} candidate · confidence {conf.label.toLowerCase()}
          </p>
          <div className="mt-1.5 flex flex-wrap items-baseline gap-x-3 gap-y-1">
            <h2 className="font-display text-4xl text-mist-50">{d.id}</h2>
            <span className="tnum text-sm text-mist-400">TIC {d.tic}</span>
            <span className="rounded-full border border-signal-400/35 bg-signal-400/10 px-2.5 py-0.5 text-[10px] font-semibold uppercase tracking-wider text-signal-300">
              Not a confirmed planet
            </span>
          </div>
          <p className="mt-2 text-xs leading-relaxed text-mist-400">
            P = {fmtNum(d.ephemeris.period_days, 5)} d · t₀ = {fmtNum(d.ephemeris.t0_btjd, 5)} BTJD · duration{" "}
            {fmtNum(d.ephemeris.duration_hours, 2)} h · depth {fmtNum(d.ephemeris.depth_ppm, 0)} ppm ·{" "}
            {d.radius_rearth != null ? `${fmtNum(d.radius_rearth, 2)} R⊕ if on the target` : "radius unavailable"} ·{" "}
            {d.distance_pc != null ? `${fmtNum(d.distance_pc, 1)} pc` : "distance unavailable"}
          </p>
        </div>
        <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs sm:text-sm">
          <Link href={`/candidates/${d.id}`} className="link-underline inline-flex min-h-8 items-center font-semibold text-mist-100">
            Candidate page
          </Link>
          <a href="#top" className="link-underline inline-flex min-h-8 items-center text-mist-400">
            Back to top
          </a>
        </div>
      </div>

      <dl className="mt-5 grid grid-cols-2 gap-px overflow-hidden rounded-xl border hairline bg-mist-200/10 xl:grid-cols-4">
        <div className="bg-night-900/80 px-3.5 py-3">
          <dt className="text-[11px] text-mist-400">Next observable transit</dt>
          <dd className="tnum mt-1 text-base font-semibold leading-snug text-mist-50">
            {firstObs ? fmtUtcDateTime(firstObs.mid_utc) : "None in the window"}
          </dd>
          <dd className="mt-1 text-[11px] leading-relaxed text-mist-400">
            {firstObs
              ? `${firstObs.best_site} · altitude ${fmtNum(firstObs.best_altitude_deg, 0)}° at mid-transit · ${firstObs.n_sites} site${firstObs.n_sites === 1 ? "" : "s"}`
              : "No site meets the screen at any predicted transit in this window."}
          </dd>
        </div>
        <div className="bg-night-900/80 px-3.5 py-3">
          <dt className="text-[11px] text-mist-400">Observable transits in window</dt>
          <dd className="tnum mt-1 text-base font-semibold leading-snug text-mist-50">
            {fmtNum(tr.n_observable_in_window)} of {fmtNum(tr.n_predicted_in_window)} predicted
          </dd>
          <dd className="mt-1 text-[11px] leading-relaxed text-mist-400">
            {tr.n_sites_observable} of 9 sites see at least one; best site{" "}
            {tr.best_site ? tr.best_site.short_name : "—"}
          </dd>
        </div>
        <div className="bg-night-900/80 px-3.5 py-3">
          <dt className="text-[11px] text-mist-400">Radial-velocity benchmark (10 M⊕)</dt>
          <dd className="tnum mt-1 text-base font-semibold leading-snug text-mist-50">
            {rv.k_ms_10_mearth != null ? `K = ${fmtNum(rv.k_ms_10_mearth, 2)} m/s` : "K unavailable"}
          </dd>
          <dd className="mt-1 text-[11px] leading-relaxed text-mist-400">
            {rv.n_epochs_5sigma != null
              ? `≥ ${fmtNum(rv.n_epochs_5sigma)} epochs at 1.5 m/s for 5σ; plan ${fmtNum(rv.recommended_epochs ?? 12)}`
              : "Stellar mass could not be derived from TIC values."}
          </dd>
        </div>
        <div className="bg-night-900/80 px-3.5 py-3">
          <dt className="text-[11px] text-mist-400">Imaging and pixel status</dt>
          <dd className={cx("mt-1 text-base font-semibold leading-snug", im.pixel_verdict === "on_target" ? "text-mint-300" : im.pixel_verdict === "off_target" ? "text-coral-300" : "text-signal-300")}>
            Pixel check: {im.pixel_verdict ? pv.label.toLowerCase() : "not run"}
          </dd>
          <dd className="mt-1 text-[11px] leading-relaxed text-mist-400">
            RUWE {im.ruwe != null ? fmtNum(im.ruwe, 2) : "—"} · crowding {im.crowding_ratio_21 != null ? fmtNum(im.crowding_ratio_21, 3) : "—"} ·{" "}
            {im.n_neighbors_within_pixel} Gaia neighbour{im.n_neighbors_within_pixel === 1 ? "" : "s"} within 21″
          </dd>
        </div>
      </dl>

      <div className="mt-6 grid gap-6 lg:grid-cols-12">
        {/* Next observable transits */}
        <section className="min-w-0 lg:col-span-7">
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <h3 className="font-display text-2xl text-mist-50">Next observable transits</h3>
            <p className="text-[11px] text-mist-500">
              {tr.next_observable.length > 0
                ? `Showing ${tr.next_observable.length} of ${fmtNum(tr.n_observable_in_window)} observable in the window`
                : "No observable transits in the window"}
            </p>
          </div>
          <p className="mt-1.5 text-xs leading-relaxed text-mist-400">
            {next ? (
              <>
                Next predicted transit (epoch {next.epoch}):{" "}
                <span className="tnum text-mist-200">{fmtUtcDateTime(next.mid_utc)}</span> —{" "}
                {next.observable
                  ? `observable at ${next.best_site} (altitude ${fmtNum(next.best_altitude_deg, 0)}°) and ${next.n_sites - 1} other site${next.n_sites === 2 ? "" : "s"}.`
                  : "no screened site meets the altitude and Sun-altitude cuts. The first observable transit is listed below."}
              </>
            ) : (
              "No predicted transit falls inside the planning window."
            )}
          </p>
          {tr.next_observable.length > 0 && (
            <div className="mt-3 overflow-x-auto thin-scroll">
              <table className="w-full min-w-[620px] border-collapse text-left text-xs">
                <thead>
                  <tr className="text-[11px] text-mist-400">
                    <th scope="col" className="py-2 pr-3 font-semibold">Mid-transit (UTC)</th>
                    <th scope="col" className="px-3 py-2 font-semibold">Transit window (UTC)</th>
                    <th scope="col" className="px-3 py-2 font-semibold">Sites meeting the cut</th>
                    <th scope="col" className="py-2 pl-3 font-semibold">Best alt.</th>
                  </tr>
                </thead>
                <tbody>
                  {tr.next_observable.map((t) => (
                    <tr key={`${t.epoch}-${t.mid_utc}`} className="border-t hairline align-top">
                      <td className="py-2.5 pr-3">
                        <span className="tnum block font-semibold text-mist-100">{fmtUtcDateTime(t.mid_utc)}</span>
                        <span className="tnum text-[10.5px] text-mist-500">epoch {t.epoch}</span>
                      </td>
                      <td className="tnum px-3 py-2.5 text-mist-300">
                        {fmtUtcDateTime(t.start_utc)}
                        <span className="block text-mist-500">to {fmtUtcDateTime(t.end_utc)}</span>
                      </td>
                      <td className="px-3 py-2.5 text-mist-300">{transitSitesLabel(t)}</td>
                      <td className="tnum py-2.5 pl-3 font-semibold text-mist-50">
                        {fmtNum(t.best_altitude_deg, 0)}°
                        <span className="block text-[10.5px] font-normal text-mist-500">{t.best_site}</span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <p className="mt-2 text-[11px] leading-relaxed text-mist-500">
            A transit is counted as observable when the target is at altitude ≥ 30° and the Sun is at altitude ≤ −12°
            at predicted mid-transit from the approximate site coordinates. Weather, moonlight, pointing limits and
            telescope time are not included. The transit window is mid-transit ± half the stored duration.
          </p>
        </section>

        {/* Observatory visibility */}
        <section className="min-w-0 lg:col-span-5">
          <h3 className="font-display text-2xl text-mist-50">Observatory visibility</h3>
          <p className="mt-1.5 text-xs leading-relaxed text-mist-400">
            Observable transits per site over {fmtNum(windowDays, 0)} days ({tr.n_sites_observable} of 9 sites see at
            least one). Best site: {tr.best_site ? tr.best_site.name : "none"}.
          </p>
          <div className="mt-3 overflow-x-auto thin-scroll">
            <table className="w-full min-w-[420px] border-collapse text-left text-xs">
              <thead>
                <tr className="text-[11px] text-mist-400">
                  <th scope="col" className="py-2 pr-3 font-semibold">Site</th>
                  <th scope="col" className="px-3 py-2 text-right font-semibold">Obs.</th>
                  <th scope="col" className="px-3 py-2 font-semibold">Next observable (UTC)</th>
                  <th scope="col" className="py-2 pl-3 text-right font-semibold">Max alt.</th>
                </tr>
              </thead>
              <tbody>
                {tr.sites.map((s) => (
                  <tr key={s.id} className={cx("border-t hairline", s.n_observable === 0 && "text-mist-500")}>
                    <td className="py-2 pr-3">
                      <span className="block font-medium text-mist-100">{s.short_name}</span>
                      <span className="block text-[10.5px] text-mist-500">{s.country}</span>
                    </td>
                    <td className="tnum px-3 py-2 text-right font-semibold text-mist-50">{fmtNum(s.n_observable)}</td>
                    <td className="tnum px-3 py-2 text-mist-300">{s.n_observable > 0 ? fmtUtcDateTime(s.next_observable_utc) : "—"}</td>
                    <td className="tnum py-2 pl-3 text-right text-mist-300">
                      {s.max_altitude_deg != null ? `${fmtNum(s.max_altitude_deg, 0)}°` : "—"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      </div>

      <div className="mt-6 grid gap-4 lg:grid-cols-2">
        {/* Radial velocity */}
        <section className="rounded-xl border hairline bg-night-950/40 p-4 sm:p-5">
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <h3 className="font-display text-2xl text-mist-50">Radial-velocity work</h3>
            <span className="text-[11px] text-mist-500">
              M★ {rv.stellar_mass_msun != null ? `${fmtNum(rv.stellar_mass_msun, 2)} M☉` : "unavailable"}
            </span>
          </div>
          <div className="mt-3 flex flex-wrap gap-2 text-[11px]">
            <span className="rounded-full border hairline px-2.5 py-1 text-mist-300">
              K(1 M⊕) {rv.k_ms_1_mearth != null ? `${fmtNum(rv.k_ms_1_mearth, 2)} m/s` : "—"}
            </span>
            <span className="rounded-full border border-signal-400/35 bg-signal-400/10 px-2.5 py-1 font-semibold text-signal-300">
              K(10 M⊕) {rv.k_ms_10_mearth != null ? `${fmtNum(rv.k_ms_10_mearth, 2)} m/s` : "—"}
            </span>
            <span className="rounded-full border hairline px-2.5 py-1 text-mist-300">
              K(1 M♃) {rv.k_ms_1_mjup != null ? `${fmtNum(rv.k_ms_1_mjup, 1)} m/s` : "—"}
            </span>
            <span className="rounded-full border hairline px-2.5 py-1 text-mist-300">
              {fmtNum(rv.benchmark_precision_ms, 1)} m/s per epoch
            </span>
          </div>
          <p className="mt-3 text-sm leading-relaxed text-mist-300">{rv.needed}</p>
          <p className="mt-3 text-[11px] leading-relaxed text-mist-500">
            Assumptions: {rv.assumptions}. Epoch counts assume 5σ detection of a 10 M⊕ companion at 1.5 m/s per-epoch
            precision and scale with K⁻²; at least 12 spectra are recommended even when few epochs are needed.
          </p>
        </section>

        {/* Imaging */}
        <section className="rounded-xl border hairline bg-night-950/40 p-4 sm:p-5">
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <h3 className="font-display text-2xl text-mist-50">High-resolution imaging work</h3>
            <span className="text-[11px] text-mist-500">
              Benchmark Δmag ≥ {fmtNum(im.benchmark_contrast_mag, 0)} at{" "}
              {im.benchmark_separation_range_arcsec[0]}–{im.benchmark_separation_range_arcsec[1]}″ and to {fmtNum(im.tess_pixel_arcsec, 0)}″
            </span>
          </div>
          <div className="mt-3 flex flex-wrap gap-2 text-[11px]">
            <span
              className={cx(
                "rounded-full border px-2.5 py-1",
                im.high_ruwe
                  ? "border-signal-400/35 bg-signal-400/10 font-semibold text-signal-300"
                  : "hairline text-mist-300",
              )}
            >
              Gaia RUWE {im.ruwe != null ? fmtNum(im.ruwe, 2) : "—"}
            </span>
            <span
              className={cx(
                "rounded-full border px-2.5 py-1",
                im.n_neighbors_within_pixel > 0
                  ? "border-signal-400/35 bg-signal-400/10 font-semibold text-signal-300"
                  : "hairline text-mist-300",
              )}
            >
              {im.n_neighbors_within_pixel} Gaia neighbour{im.n_neighbors_within_pixel === 1 ? "" : "s"} within 21″
            </span>
            <span className="rounded-full border hairline px-2.5 py-1 text-mist-300">
              Crowding 21″ {im.crowding_ratio_21 != null ? fmtNum(im.crowding_ratio_21, 3) : "—"}
            </span>
            <span className={cx("rounded-full border px-2.5 py-1", pv.chip)}>Pixel check: {pv.label}</span>
          </div>
          {im.findings.length > 0 && (
            <ul className="mt-3 flex flex-wrap gap-1.5">
              {im.findings.map((f) => (
                <li key={f} className="rounded-md border hairline bg-night-900/70 px-2 py-0.5 text-[10.5px] text-mist-300">
                  {findingLabel(f)}
                </li>
              ))}
            </ul>
          )}
          <p className="mt-3 text-sm leading-relaxed text-mist-300">{im.needed}</p>
          <p className="mt-3 text-[11px] leading-relaxed text-mist-500">
            Imaging goals are screening benchmarks, not guarantees; the needed contrast and inner working angle depend on
            the instrument, the star and the conditions. The pixel-level check is a localisation screen, not a
            confirmation.
          </p>
        </section>
      </div>

      <p className="mt-5 text-xs text-mist-400">
        Dossier built from the stored ephemeris and catalogue checks.{" "}
        <Link href={`/candidates/${d.id}`} className="link-underline">
          Full candidate page
        </Link>{" "}
        ·{" "}
        <Link href="/methods#dossiers" className="link-underline">
          Method, formulas and limits
        </Link>
      </p>
    </article>
  );
}

export default function FollowUpPage() {
  const payload = getDossiers();
  if (!payload) {
    return (
      <div className="mx-auto max-w-3xl px-5 py-24 sm:px-8">
        <h1 className="font-display text-5xl text-mist-50">The follow-up dossiers are not built yet.</h1>
        <p className="mt-4 text-mist-300">
          Run <code className="text-mist-100">python -m oso dossier</code> and reload this page.
        </p>
      </div>
    );
  }

  const ds = payload.dossiers;
  const counts = payload.counts;
  const planning = payload.planning;

  return (
    <div id="top" className="mx-auto max-w-7xl px-5 pb-20 pt-12 sm:px-8 sm:pt-16">
      <header className="max-w-4xl">
        <p className="text-[13px] font-medium text-signal-300">
          Follow-up planning · {fmtNum(counts.n_candidates)} planet candidates
        </p>
        <h1 className="mt-3 font-display text-[2.65rem] leading-[1.03] text-mist-50 sm:text-6xl">
          What would it take to confirm them?
        </h1>
        <p className="mt-5 text-[1.02rem] leading-relaxed text-mist-300">
          Each planet candidate gets a follow-up dossier: when its transits are observable from ground-based
          observatories in the next {fmtNum(planning.window_days, 0)} days, which sites can see them, and what
          radial-velocity and high-resolution imaging work is needed to test the signal. Across the six candidates
          there are {fmtNum(counts.n_transits_predicted_in_window)} predicted transits in the window, and{" "}
          {fmtNum(counts.n_transits_observable_in_window)} pass the altitude and darkness screen.
        </p>
        <p className="mt-4 rounded-xl border border-signal-400/30 bg-signal-400/[0.06] px-4 py-3 text-sm leading-relaxed text-mist-200">
          <span className="font-semibold text-signal-300">Planning aid only.</span> No observations are scheduled or
          taken, and no candidate is a confirmed planet. Transit times assume a constant period. Visibility ignores
          weather, moonlight and telescope limits. Radial-velocity and imaging targets are benchmarks, not guarantees.
        </p>
        <p className="tnum mt-4 text-xs text-mist-500">
          Planning window: {fmtUtcDateTime(planning.start_utc)} → {fmtUtcDateTime(planning.end_utc)} ·{" "}
          {fmtNum(counts.n_candidates_with_observable_transit)} of {fmtNum(counts.n_candidates)} candidates have at
          least one observable transit · {fmtNum(counts.n_candidates_with_high_ruwe)} have high Gaia RUWE ·{" "}
          {fmtNum(counts.n_candidates_with_neighbor_within_pixel)} have a Gaia neighbour inside the TESS pixel ·{" "}
          {fmtNum(counts.n_candidates_with_pixel_warning)} have a pixel-level warning.
        </p>
        <nav aria-label="Candidates on this page" className="mt-5 flex flex-wrap gap-2 text-sm">
          {ds.map((d) => (
            <a
              key={d.id}
              href={`#${d.id.toLowerCase()}`}
              className="link-underline inline-flex min-h-8 items-center font-semibold text-mist-100"
            >
              {d.id}
            </a>
          ))}
          <Link href="/methods#dossiers" className="link-underline inline-flex min-h-8 items-center text-mist-400">
            Method and limits
          </Link>
        </nav>
      </header>

      <section className="mt-10 grid gap-3 sm:grid-cols-3">
        <div className="panel rounded-xl p-4">
          <p className="text-xs font-semibold text-mist-100">Transits and visibility</p>
          <p className="mt-1.5 text-xs leading-relaxed text-mist-400">
            Predicted from the stored BTJD mid-transit time and period. A transit counts as observable when the target
            altitude is ≥ {fmtNum(planning.min_target_altitude_deg, 0)}° and the Sun altitude is ≤{" "}
            {fmtNum(planning.max_sun_altitude_deg, 0)}° at mid-transit. Up to {planning.max_transits_listed} observable
            transits are listed per candidate.
          </p>
        </div>
        <div className="panel rounded-xl p-4">
          <p className="text-xs font-semibold text-mist-100">Radial velocity</p>
          <p className="mt-1.5 text-xs leading-relaxed text-mist-400">
            Velocity semi-amplitude K for a circular, edge-on orbit around a stellar mass estimated from TIC log g and
            radius. Benchmarks: {fmtNum(Number(payload.settings.rv_benchmark_precision_ms), 1)} m/s per-epoch precision,
            5σ detection of a {fmtNum(Number(payload.settings.rv_benchmark_mass_mearth), 0)} M⊕ companion, at least{" "}
            {fmtNum(Number(payload.settings.rv_min_recommended_epochs), 0)} spectra.
          </p>
        </div>
        <div className="panel rounded-xl p-4">
          <p className="text-xs font-semibold text-mist-100">High-resolution imaging</p>
          <p className="mt-1.5 text-xs leading-relaxed text-mist-400">
            Benchmark goal: detect companions Δmag ≥{" "}
            {fmtNum(Number(payload.settings.imaging_contrast_mag), 0)} at 0.1–1.5″ plus wide-field imaging out to 21″
            (about one TESS pixel). Flags combine Gaia RUWE, neighbours inside the pixel, VSX/ASAS-SN variables, the
            centroid test and the pixel-level check.
          </p>
        </div>
      </section>

      <section className="mt-10">
        <div className="flex flex-wrap items-end justify-between gap-3 border-b rule-strong pb-4">
          <h2 className="font-display text-4xl text-mist-50">Summary table</h2>
          <p className="text-xs text-mist-500">
            All times UTC · window {fmtUtcDateTime(planning.start_utc)} → {fmtUtcDateTime(planning.end_utc)}
          </p>
        </div>
        <div className="mt-4 overflow-x-auto thin-scroll">
          <table className="w-full min-w-[1080px] border-collapse text-left text-sm">
            <thead>
              <tr className="text-[11px] text-mist-400">
                <th scope="col" className="py-2 pr-3 font-semibold">Candidate</th>
                <th scope="col" className="px-3 py-2 font-semibold">Period · depth</th>
                <th scope="col" className="px-3 py-2 font-semibold">Next observable transit</th>
                <th scope="col" className="px-3 py-2 font-semibold">Observable / predicted</th>
                <th scope="col" className="px-3 py-2 font-semibold">Best site</th>
                <th scope="col" className="px-3 py-2 font-semibold">RV K(10 M⊕) · epochs</th>
                <th scope="col" className="py-2 pl-3 font-semibold">Imaging focus</th>
              </tr>
            </thead>
            <tbody>
              {ds.map((d) => {
                const first = d.transits.next_observable[0] ?? null;
                const im = d.imaging;
                const findings = im.findings.filter((f) => f !== "pixel_check_inconclusive" && f !== "high_ruwe");
                return (
                  <tr key={d.id} className="border-t hairline align-top">
                    <td className="py-3 pr-3">
                      <a href={`#${d.id.toLowerCase()}`} className="tnum font-semibold text-mist-100 hover:text-signal-300">
                        {d.id}
                      </a>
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
                      <span className="block text-[11px] text-mist-500">{d.transits.n_sites_observable} of 9 sites</span>
                    </td>
                    <td className="px-3 py-3 text-mist-300">
                      {d.transits.best_site ? d.transits.best_site.short_name : "—"}
                      <span className="block text-[11px] text-mist-500">by observable count</span>
                    </td>
                    <td className="tnum px-3 py-3 text-mist-300">
                      {d.rv.k_ms_10_mearth != null ? `${fmtNum(d.rv.k_ms_10_mearth, 2)} m/s` : "—"}
                      <span className="block text-[11px] text-mist-500">
                        ≥ {d.rv.n_epochs_5sigma != null ? fmtNum(d.rv.n_epochs_5sigma) : "—"} epochs · plan {d.rv.recommended_epochs != null ? fmtNum(d.rv.recommended_epochs) : "—"}
                      </span>
                    </td>
                    <td className="px-3 py-3 text-[12px] leading-relaxed text-mist-300">
                      {im.high_ruwe && <span className="block">RUWE {im.ruwe != null ? fmtNum(im.ruwe, 2) : "—"}</span>}
                      {findings.length > 0 ? (
                        <span className="block text-mist-400">{findings.map(findingLabel).join("; ")}</span>
                      ) : (
                        <span className="block text-mist-500">{im.n_neighbors_within_pixel === 0 ? "No Gaia neighbour inside the pixel" : "Check inner working angle"}</span>
                      )}
                      <span className="mt-0.5 block text-[11px] text-mist-500">
                        {im.pixel_verdict ? `Pixel check: ${pvShort(im.pixel_verdict)}` : "Pixel check not run"}
                      </span>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </section>

      <section className="mt-12">
        <div className="flex flex-wrap items-end justify-between gap-3 border-b rule-strong pb-4">
          <h2 className="font-display text-4xl text-mist-50">Dossiers by candidate</h2>
          <p className="text-xs text-mist-500">
            Planning window: {fmtUtcDateTime(planning.start_utc)} → {fmtUtcDateTime(planning.end_utc)}
          </p>
        </div>
        {ds.map((d) => (
          <DossierSection key={d.id} d={d} windowDays={planning.window_days} />
        ))}
      </section>

      <section className="panel mt-10 rounded-2xl p-5 sm:p-6">
        <h2 className="font-display text-2xl text-mist-50">Limits of these dossiers</h2>
        <ul className="mt-3 space-y-2.5">
          {payload.notes.map((n, i) => (
            <li key={i} className="flex gap-3 text-sm leading-relaxed text-mist-300">
              <span className="mt-2 h-1.5 w-1.5 shrink-0 rounded-full bg-signal-400" aria-hidden="true" />
              <span>{n}</span>
            </li>
          ))}
        </ul>
        <p className="mt-4 text-xs leading-relaxed text-mist-500">
          Dossiers are recomputed on every run from the stored ephemerides, the pixel-level check and public catalogue
          data. Dates move with the planning start time; the committed snapshot used{" "}
          <code className="text-mist-300">--start {planning.start_utc}</code>.{" "}
          <Link href="/methods#dossiers" className="link-underline">
            Method, formulas and reproducer command
          </Link>
          .
        </p>
      </section>
    </div>
  );
}

function pvShort(verdict: string): string {
  return pixelVerdictMeta(verdict).label.toLowerCase();
}
