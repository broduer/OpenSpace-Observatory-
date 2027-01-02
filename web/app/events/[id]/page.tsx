import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { getSingleEventViewer } from "@/lib/data";
import { SingleEventViewer } from "@/components/SingleEventViewer";
import { PixelVerdictBadge } from "@/components/PixelCheck";
import { fmtNum } from "@/lib/format";

export function generateStaticParams() {
  const payload = getSingleEventViewer();
  return Array.from(new Set((payload?.events ?? []).map((e) => e.id))).map((id) => ({ id }));
}

export async function generateMetadata({
  params,
}: {
  params: Promise<{ id: string }>;
}): Promise<Metadata> {
  const { id } = await params;
  return { title: `${id} single-event viewer | OpenSpace Observatory` };
}

export default async function EventViewerPage({
  params,
  searchParams,
}: {
  params: Promise<{ id: string }>;
  searchParams: Promise<{ sector?: string }>;
}) {
  const { id } = await params;
  const { sector } = await searchParams;
  const payload = getSingleEventViewer();
  const matches = (payload?.events ?? []).filter(
    (e) => e.id.toLowerCase() === id.toLowerCase(),
  );
  const event = sector ? matches.find((e) => String(e.sector) === String(sector)) ?? matches[0] : matches[0];
  if (!event) notFound();
  const px = event.pixel_check;
  const plan = event.follow_up_plan;
  const offTarget = (event.confirmation_status ?? "").startsWith("off_target") || px?.verdict === "off_target";
  const hasRange = event.score_low != null && event.score_high != null;

  return (
    <div className="mx-auto max-w-5xl px-4 py-8 sm:px-8 sm:py-12" data-testid="event-viewer-page">
      <Link href="/#candidate-ranking" className="link-underline inline-flex min-h-8 items-center text-sm text-mist-300">
        ← Back to the candidate ranking
      </Link>
      <header className="mt-4">
        <p
          className={`text-[11px] font-medium uppercase tracking-[0.16em] ${offTarget ? "text-coral-300" : "text-signal-300"}`}
          data-testid="viewer-status"
        >
          {offTarget
            ? "Single-event viewer · off target · not a planet confirmation"
            : "Single-event viewer · candidate, not confirmed"}
        </p>
        <div className="mt-1 flex flex-wrap items-end justify-between gap-3">
          <div>
            <h1 className="font-display text-4xl text-mist-50 sm:text-5xl">{event.id}</h1>
            <p className="tnum mt-1 text-xs text-mist-400">
              TIC {event.tic} · Sector {event.sector} · star label <code>{event.star_label ?? "—"}</code>
              {event.rank != null ? ` · rank #${event.rank}` : ""}
            </p>
          </div>
          {event.score != null && (
            <div className="tnum rounded-xl border hairline bg-night-950/60 px-4 py-2 text-right">
              <p className="text-[11px] uppercase tracking-[0.14em] text-mist-500">Explain-away score</p>
              <p className="mt-0.5 text-lg font-semibold text-mist-50">
                {fmtNum(event.score, 1)}
                {hasRange && (
                  <span className="ml-2 text-xs font-normal text-mist-300" data-testid="viewer-score-range">
                    range {fmtNum(event.score_low, 1)}–{fmtNum(event.score_high, 1)}
                  </span>
                )}
              </p>
            </div>
          )}
        </div>
        <p className="mt-3 max-w-3xl text-sm leading-relaxed text-mist-300">{payload?.not_confirmed_note}</p>
        {payload?.score_uncertainty_method && (
          <p className="mt-2 max-w-3xl text-[11px] leading-relaxed text-mist-500">
            Score range method: {payload.score_uncertainty_method}
          </p>
        )}
      </header>

      <dl className="mt-5 grid grid-cols-2 gap-x-4 gap-y-3 rounded-2xl border hairline bg-night-950/40 p-4 sm:grid-cols-4 sm:p-5">
        <div>
          <dt className="text-[11px] text-mist-500">Local depth</dt>
          <dd className="tnum mt-0.5 text-sm font-semibold text-mist-50">
            {fmtNum(event.depth_ppm, 0)} ± {fmtNum(event.depth_err_ppm, 0)} ppm
          </dd>
        </div>
        <div>
          <dt className="text-[11px] text-mist-500">Duration</dt>
          <dd className="tnum mt-0.5 text-sm font-semibold text-mist-50">{fmtNum(event.duration_hours, 2)} h</dd>
        </div>
        <div>
          <dt className="text-[11px] text-mist-500">Local SNR / residual SNR</dt>
          <dd className="tnum mt-0.5 text-sm font-semibold text-mist-50">
            {fmtNum(event.snr, 1)}σ / {fmtNum(event.resid_snr, 1)}σ
          </dd>
        </div>
        <div>
          <dt className="text-[11px] text-mist-500">Implied radius if on target</dt>
          <dd className="tnum mt-0.5 text-sm font-semibold text-mist-50">
            {event.implied_radius_rjup != null ? `${fmtNum(event.implied_radius_rjup, 2)} R♃` : "—"}
          </dd>
        </div>
      </dl>

      <section className="mt-5 grid gap-3 sm:grid-cols-2">
        <div className="rounded-xl border hairline bg-night-950/50 p-4">
          <p className="text-[11px] font-medium uppercase tracking-[0.14em] text-mint-300">
            Why it is still a candidate
          </p>
          <p className="mt-1 text-xs leading-relaxed text-mist-300">{event.survives_reason}</p>
        </div>
        <div className="rounded-xl border hairline bg-night-950/50 p-4">
          <p className="text-[11px] font-medium uppercase tracking-[0.14em] text-coral-300">
            Main reason it could be wrong
          </p>
          <p className="mt-1 text-xs leading-relaxed text-mist-300">{event.main_risk}</p>
        </div>
      </section>

      <div className="mt-5">
        <SingleEventViewer event={event} />
      </div>

      <section className="mt-5 rounded-2xl border hairline bg-night-950/40 p-4 sm:p-6" data-testid="viewer-pixel-check">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <p className="text-[11px] font-medium uppercase tracking-[0.16em] text-mist-500">
              Pixel-centroid check · Sector {event.sector}
            </p>
            <h2 className="mt-0.5 font-display text-2xl text-mist-50">Difference-image result</h2>
          </div>
          <div data-testid="viewer-pixel-verdict">{px ? <PixelVerdictBadge verdict={px.verdict} /> : null}</div>
        </div>
        {px ? (
          <>
            <dl className="mt-4 grid grid-cols-2 gap-x-4 gap-y-3 sm:grid-cols-4">
              <div>
                <dt className="text-[11px] text-mist-500">Pixel amplitude</dt>
                <dd className="tnum mt-0.5 text-sm font-semibold text-mist-50">
                  {fmtNum(px.amplitude_ppm, 0)} ± {fmtNum(px.amplitude_err_ppm, 0)} ppm
                </dd>
              </div>
              <div>
                <dt className="text-[11px] text-mist-500">Pixel SNR</dt>
                <dd className="tnum mt-0.5 text-sm font-semibold text-mist-50">
                  {px.amplitude_snr != null ? `${fmtNum(px.amplitude_snr, 2)}σ` : "—"}
                </dd>
              </div>
              <div>
                <dt className="text-[11px] text-mist-500">Centroid offset</dt>
                <dd className="tnum mt-0.5 text-sm font-semibold text-mist-50">
                  {fmtNum(px.offset_px, 3)} ± {fmtNum(px.offset_err_px, 3)} px
                </dd>
                <p className="tnum mt-0.5 text-[11px] text-mist-500">
                  {fmtNum(px.offset_arcsec, 2)}″ · {fmtNum(px.offset_snr, 2)}σ
                </p>
              </div>
              <div>
                <dt className="text-[11px] text-mist-500">In-transit cadences</dt>
                <dd className="tnum mt-0.5 text-sm font-semibold text-mist-50">
                  {px.in_transit_used ?? "—"} / {px.in_transit_expected ?? "—"}
                </dd>
                <p className="tnum mt-0.5 text-[11px] text-mist-500">
                  {px.pixel_scale_arcsec != null ? `${fmtNum(px.pixel_scale_arcsec, 2)}″ pixel scale` : ""}
                </p>
              </div>
            </dl>
            <p className="mt-3 text-xs leading-relaxed text-mist-400">
              {px.verdict === "on_target"
                ? "The single-epoch difference image places the dimming source on the target within the test precision. That does not confirm a transit or planet."
                : px.verdict === "off_target"
                  ? "The difference image places the dimming source off the target star. This candidate is not a planet confirmation; imaging must rule out the blend before any planet claim."
                  : "The difference image does not detect the dip at 3σ, so this test cannot say whether the source is on the target."}{" "}
              The verdict uses {px.n_controls ?? "—"} control epochs for calibration; the control-epoch amplitude error is{" "}
              {fmtNum(px.amplitude_err_ppm, 0)} ppm versus the formal error of{" "}
              {fmtNum(px.formal_amplitude_err_ppm, 0)} ppm. TPF{" "}
              <code>{px.tpf_file ?? "—"}</code> ({px.tpf_source ?? "—"}). One sector and one event were checked.
            </p>
          </>
        ) : (
          <p className="mt-3 text-sm text-mist-400">
            No single-event pixel-centroid check is stored for this candidate yet. That check is still needed before
            radial-velocity follow-up.
          </p>
        )}
      </section>

      <section className="mt-5 rounded-2xl border hairline bg-night-950/40 p-4 sm:p-6" data-testid="viewer-follow-up">
        <p className="text-[11px] font-medium uppercase tracking-[0.16em] text-signal-300">Follow-up plan</p>
        <h2 className="mt-0.5 font-display text-2xl text-mist-50">Pixel-centroid first, then radial velocity</h2>
        <p className="mt-2 max-w-3xl text-xs leading-relaxed text-mist-400" data-testid="followup-order-note">
          {plan.order_note}
        </p>
        {plan.confirmation_note && (
          <p
            className={`mt-2 max-w-3xl text-xs leading-relaxed ${offTarget ? "text-coral-300" : "text-mist-300"}`}
            data-testid="followup-confirmation-note"
          >
            {plan.confirmation_note}
          </p>
        )}
        <div className="mt-4 grid gap-4 md:grid-cols-2">
          <article className="rounded-xl border hairline bg-night-950/50 p-4" data-testid="followup-pixel-centroid">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="font-display text-xl text-mist-50">1 · Pixel-centroid check</h3>
              <span
                className="tnum rounded-full border hairline px-2.5 py-1 text-xs font-semibold text-mist-200"
                data-testid="followup-pixel-priority"
              >
                priority: {plan.pixel_centroid.priority}
              </span>
            </div>
            <p className="mt-2 text-xs leading-relaxed text-mist-300" data-testid="followup-pixel-reason">
              {plan.pixel_centroid.reason}
            </p>
            <ul className="mt-3 list-disc space-y-1 pl-5 text-xs leading-relaxed text-mist-400">
              {plan.pixel_centroid.actions.map((a) => (
                <li key={a}>{a}</li>
              ))}
            </ul>
          </article>
          <article className="rounded-xl border hairline bg-night-950/50 p-4" data-testid="followup-radial-velocity">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="font-display text-xl text-mist-50">2 · Radial velocity</h3>
              <span
                className="tnum rounded-full border hairline px-2.5 py-1 text-xs font-semibold text-mist-200"
                data-testid="followup-rv-priority"
              >
                priority: {plan.radial_velocity.priority}
              </span>
            </div>
            <p className="mt-2 text-xs leading-relaxed text-mist-300" data-testid="followup-rv-reason">
              {plan.radial_velocity.reason}
            </p>
            <ul className="mt-3 list-disc space-y-1 pl-5 text-xs leading-relaxed text-mist-400">
              {plan.radial_velocity.actions.map((a) => (
                <li key={a}>{a}</li>
              ))}
            </ul>
          </article>
        </div>
        <div className="mt-4 rounded-xl border hairline bg-night-950/50 p-4">
          <p className="text-[11px] font-medium uppercase tracking-[0.14em] text-mist-500">Also check</p>
          <ul className="mt-2 list-disc space-y-1 pl-5 text-xs leading-relaxed text-mist-400">
            {plan.other.map((a) => (
              <li key={a}>{a}</li>
            ))}
          </ul>
        </div>
        {event.multi_sector && (
          <p className="mt-4 text-xs leading-relaxed text-mist-400">
            <strong className="text-mist-200">Multi-sector check:</strong> {event.multi_sector.n_sectors_searched} sector(s)
            searched ({event.multi_sector.sectors_searched.join(", ")}). {event.multi_sector.false_alarm_effect}
          </p>
        )}
        {event.rank_factors.length > 0 && (
          <p className="mt-3 text-[11px] leading-relaxed text-mist-500">
            Rank factors: {event.rank_factors.join("; ")}
          </p>
        )}
      </section>
    </div>
  );
}
