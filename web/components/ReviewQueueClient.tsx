"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { checkPayload } from "@/lib/payloadVersion";
import type { ReviewQueueEntry, ReviewQueuePayload } from "@/lib/types";
import { fmtNum } from "@/lib/format";
import { CommonModeMapCard } from "@/components/CommonModeMap";
import { ALLOWED_PIXEL_VERDICTS, FALLBACK_GUARD, sanitizeQueue } from "@/lib/reviewQueue";

function pixelVerdictText(entry: ReviewQueueEntry): string {
  const px = entry.pixel_check;
  if (!px || px.verdict === "not_applicable") {
    return px?.status === "not_a_single_transit_event"
      ? "not applicable — not a single-transit event"
      : "not applicable — not a single-transit candidate";
  }
  if (px.verdict === "not_checked") return "not checked";
  if (!ALLOWED_PIXEL_VERDICTS.has(String(px.verdict))) return "inconclusive";
  return px.verdict.replace(/_/g, " ");
}

function pixelTone(entry: ReviewQueueEntry): string {
  const verdict = entry.pixel_check?.verdict;
  if (verdict === "on_target") return "border-mint-300/40 bg-mint-300/10 text-mint-200";
  if (verdict === "off_target" || verdict === "blend") {
    return "border-coral-400/40 bg-coral-400/10 text-coral-200";
  }
  if (verdict === "not_checked") return "border-amber-400/40 bg-amber-950/40 text-amber-100";
  return "border-hairline bg-night-950/40 text-mist-300";
}

function GuardBanner({ text }: { text: string }) {
  return (
    <div
      role="note"
      data-testid="review-guard"
      className="rounded-xl border border-amber-400/40 bg-amber-950/50 px-4 py-3 text-sm leading-relaxed text-amber-100"
    >
      <p className="font-semibold">Not a planet confirmation</p>
      <p className="mt-1 text-[12px] text-amber-100/85">{text}</p>
    </div>
  );
}

function PixelVerdictBadge({ entry, testId }: { entry: ReviewQueueEntry; testId: string }) {
  return (
    <span
      data-testid={testId}
      className={`inline-flex rounded-full border px-2 py-0.5 text-[10.5px] font-semibold ${pixelTone(entry)}`}
    >
      Pixel verdict: {pixelVerdictText(entry)}
    </span>
  );
}

function ReviewEntryCard({ entry }: { entry: ReviewQueueEntry }) {
  const map = entry.common_mode_map;
  return (
    <article
      className="min-w-0 rounded-xl border hairline bg-night-950/50 p-4 sm:p-5"
      data-testid={`review-entry-${entry.key}`}
      data-promoted="false"
      data-planet-confirmation="false"
    >
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <p className="text-[10.5px] font-medium uppercase tracking-[0.16em] text-mist-500">
            {entry.classification.replace(/_/g, " ")}
            {entry.diagnostic_only ? " · diagnostic only" : ""}
          </p>
          <h3 className="mt-1 break-words font-display text-2xl text-mist-50">
            {entry.star_label ?? entry.id} · Sector {entry.sector}
          </h3>
          <p className="tnum mt-1 text-[11px] text-mist-400">
            {entry.id} · BJD {fmtNum(entry.tc_btjd, 3)} · {fmtNum(entry.depth_ppm, 0)} ppm ·{" "}
            {fmtNum(entry.duration_hours, 2)} h · SNR {fmtNum(entry.snr, 2)}
          </p>
        </div>
        <PixelVerdictBadge entry={entry} testId={`review-pixel-verdict-${entry.key}`} />
      </div>

      <div className="mt-3 flex flex-wrap gap-2 text-[10.5px]">
        <span className="rounded-full border border-amber-400/40 bg-amber-950/40 px-2 py-0.5 font-semibold text-amber-100">
          not a planet confirmation
        </span>
        <span className="rounded-full border border-hairline px-2 py-0.5 text-mist-400">
          promoted: no
        </span>
        <span className="rounded-full border border-hairline px-2 py-0.5 text-mist-400">
          planet_confirmation: no
        </span>
        {map ? (
          <span
            className={`rounded-full border px-2 py-0.5 font-semibold ${
              entry.common_mode_matches_n_coincident
                ? "border-mint-300/40 bg-mint-300/10 text-mint-200"
                : "border-coral-400/40 bg-coral-400/10 text-coral-200"
            }`}
          >
            Common-mode map: {map.n_stars_mapped} star{map.n_stars_mapped === 1 ? "" : "s"} mapped /{" "}
            {map.n_coincident} coincident
          </span>
        ) : (
          <span className="rounded-full border border-hairline px-2 py-0.5 text-mist-500">
            No common-mode map attached
          </span>
        )}
      </div>

      <p className="mt-3 text-[11px] leading-relaxed text-mist-400">
        Guard: {entry.guard}
      </p>

      <Link
        href={`/review/${encodeURIComponent(entry.key)}`}
        data-testid={`review-link-${entry.key}`}
        className="mt-3 inline-flex rounded-lg border border-signal-400/50 bg-signal-400/10 px-3 py-1.5 text-xs font-semibold text-signal-100 transition hover:bg-signal-400/20"
      >
        Open candidate review page →
      </Link>
    </article>
  );
}

function ReviewDetail({ entry, payload }: { entry: ReviewQueueEntry; payload: ReviewQueuePayload }) {
  const px = entry.pixel_check ?? { verdict: "not_checked" };
  const map = entry.common_mode_map;
  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center gap-3">
        <Link href="/review" className="text-xs font-semibold text-signal-300 hover:underline">
          ← Review queue
        </Link>
        <Link href="/changes" className="text-xs text-mist-400 hover:underline">
          Changes &amp; hashes
        </Link>
      </div>

      <header className="panel rounded-2xl p-5 sm:p-6">
        <p className="text-[11px] font-medium uppercase tracking-[0.16em] text-mist-500">
          Single-transit candidate review · {entry.classification.replace(/_/g, " ")}
          {entry.diagnostic_only ? " · diagnostic only" : ""}
        </p>
        <h1 className="mt-1 break-words font-display text-4xl text-mist-50">
          {entry.star_label ?? entry.id}
        </h1>
        <p className="tnum mt-2 break-words text-sm text-mist-300">
          {entry.id} · Sector {entry.sector} · BJD {fmtNum(entry.tc_btjd, 3)} · depth{" "}
          {fmtNum(entry.depth_ppm, 0)} ppm · duration {fmtNum(entry.duration_hours, 2)} h · SNR{" "}
          {fmtNum(entry.snr, 2)}
        </p>
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <PixelVerdictBadge entry={entry} testId="review-pixel-verdict" />
          <span
            data-testid="review-not-confirmed-badge"
            className="rounded-full border border-amber-400/40 bg-amber-950/40 px-2 py-0.5 text-[10.5px] font-semibold text-amber-100"
          >
            Not a planet confirmation
          </span>
        </div>
      </header>

      <div className="grid gap-5 lg:grid-cols-12">
        <section className="panel min-w-0 rounded-2xl p-5 sm:p-6 lg:col-span-7" data-testid="review-pixel-panel">
          <p className="text-[11px] font-medium uppercase tracking-[0.16em] text-mist-500">Pixel verdict</p>
          <h2 className="mt-1 font-display text-2xl text-mist-50" data-testid="review-pixel-verdict-heading">
            {pixelVerdictText(entry)}
          </h2>
          <p className="mt-2 text-[12px] leading-relaxed text-mist-300">
            {px.note ?? "Pixel check has not run for this entry."}
          </p>
          <dl className="mt-4 grid grid-cols-2 gap-x-4 gap-y-2 text-[11.5px] sm:grid-cols-3">
            <div>
              <dt className="text-mist-500">Verdict</dt>
              <dd className="tnum text-mist-100" data-testid="review-pixel-verdict-value">
                {ALLOWED_PIXEL_VERDICTS.has(String(px.verdict)) ? px.verdict : "inconclusive"}
              </dd>
            </div>
            <div>
              <dt className="text-mist-500">Status</dt>
              <dd className="break-words text-mist-100">{px.status ?? "—"}</dd>
            </div>
            <div>
              <dt className="text-mist-500">Amplitude (ppm)</dt>
              <dd className="tnum text-mist-100">
                {px.amplitude_ppm == null ? "—" : fmtNum(px.amplitude_ppm, 0)}
                {px.amplitude_err_ppm != null ? ` ± ${fmtNum(px.amplitude_err_ppm, 0)}` : ""}
              </dd>
            </div>
            <div>
              <dt className="text-mist-500">Amplitude SNR</dt>
              <dd className="tnum text-mist-100">{px.amplitude_snr == null ? "—" : fmtNum(px.amplitude_snr, 2)}</dd>
            </div>
            <div>
              <dt className="text-mist-500">Centroid offset (px)</dt>
              <dd className="tnum text-mist-100">
                {px.offset_px == null ? "—" : fmtNum(px.offset_px, 3)}
                {px.offset_err_px != null ? ` ± ${fmtNum(px.offset_err_px, 3)}` : ""}
              </dd>
            </div>
            <div>
              <dt className="text-mist-500">Offset SNR</dt>
              <dd className="tnum text-mist-100">{px.offset_snr == null ? "—" : fmtNum(px.offset_snr, 2)}</dd>
            </div>
            <div>
              <dt className="text-mist-500">Pixel scale (arcsec)</dt>
              <dd className="tnum text-mist-100">{px.pixel_scale_arcsec == null ? "—" : fmtNum(px.pixel_scale_arcsec, 2)}</dd>
            </div>
            <div>
              <dt className="text-mist-500">In-transit used / expected</dt>
              <dd className="tnum text-mist-100">
                {px.in_transit_used ?? "—"} / {px.in_transit_expected ?? "—"}
              </dd>
            </div>
            <div>
              <dt className="text-mist-500">Planet confirmation</dt>
              <dd className="text-mist-100">No</dd>
            </div>
          </dl>
          {px.error ? (
            <p className="mt-3 rounded-lg border border-coral-400/40 bg-coral-400/10 px-3 py-2 text-[11px] text-coral-200">
              Pixel check error: {px.error}
            </p>
          ) : null}
          <p className="mt-3 text-[11.5px] leading-relaxed text-amber-100/90">
            Even an on-target pixel verdict is a follow-up clue, not a planet confirmation.
          </p>
        </section>

        <section className="panel min-w-0 rounded-2xl p-5 sm:p-6 lg:col-span-5" data-testid="review-guard-panel">
          <p className="text-[11px] font-medium uppercase tracking-[0.16em] text-mist-500">Confirmation guard</p>
          <h2 className="mt-1 font-display text-2xl text-mist-50">Guarded follow-up target</h2>
          <dl className="mt-3 space-y-2 text-[11.5px]">
            <div className="flex justify-between gap-3 border-b hairline pb-2">
              <dt className="text-mist-500">promoted</dt>
              <dd className="tnum font-semibold text-amber-100" data-testid="review-promoted">
                false
              </dd>
            </div>
            <div className="flex justify-between gap-3 border-b hairline pb-2">
              <dt className="text-mist-500">planet_confirmation</dt>
              <dd className="tnum font-semibold text-amber-100" data-testid="review-planet-confirmation">
                false
              </dd>
            </div>
            <div className="flex justify-between gap-3 border-b hairline pb-2">
              <dt className="text-mist-500">confirmation_status</dt>
              <dd className="break-words text-right text-mist-200">
                {String(entry.confirmation_status).startsWith("off_target")
                  ? "off_target_not_a_planet_confirmation"
                  : "not_a_planet_confirmation"}
              </dd>
            </div>
            <div className="flex justify-between gap-3 border-b hairline pb-2">
              <dt className="text-mist-500">follow_up_status</dt>
              <dd className="break-words text-right text-mist-200">{entry.follow_up_status}</dd>
            </div>
            <div className="flex justify-between gap-3 border-b hairline pb-2">
              <dt className="text-mist-500">classification</dt>
              <dd className="break-words text-right text-mist-200">{entry.classification}</dd>
            </div>
            <div className="flex justify-between gap-3 border-b hairline pb-2">
              <dt className="text-mist-500">diagnostic_only</dt>
              <dd className="text-mist-200">{String(entry.diagnostic_only)}</dd>
            </div>
          </dl>
          <p className="mt-3 text-[11px] leading-relaxed text-mist-400">{payload.guard_text}</p>
        </section>
      </div>

      <section className="panel min-w-0 rounded-2xl p-5 sm:p-6" data-testid="review-event-facts">
        <p className="text-[11px] font-medium uppercase tracking-[0.16em] text-mist-500">Dip measurements</p>
        <div className="mt-3 overflow-x-auto thin-scroll">
          <table className="w-full min-w-[34rem] text-left text-[11.5px]">
            <tbody>
              <tr className="border-b hairline">
                <th className="py-1.5 pr-3 font-medium text-mist-500">Depth (ppm)</th>
                <td className="tnum py-1.5 pr-3 text-mist-100">
                  {fmtNum(entry.depth_ppm, 0)}
                  {entry.depth_err_ppm != null ? ` ± ${fmtNum(entry.depth_err_ppm, 0)}` : ""}
                </td>
                <th className="py-1.5 pr-3 font-medium text-mist-500">Duration (h)</th>
                <td className="tnum py-1.5 text-mist-100">{fmtNum(entry.duration_hours, 2)}</td>
              </tr>
              <tr className="border-b hairline">
                <th className="py-1.5 pr-3 font-medium text-mist-500">SNR</th>
                <td className="tnum py-1.5 pr-3 text-mist-100">{fmtNum(entry.snr, 2)}</td>
                <th className="py-1.5 pr-3 font-medium text-mist-500">Residual SNR</th>
                <td className="tnum py-1.5 text-mist-100">
                  {entry.resid_snr == null ? "—" : fmtNum(entry.resid_snr, 2)}
                </td>
              </tr>
              <tr className="border-b hairline">
                <th className="py-1.5 pr-3 font-medium text-mist-500">Coverage</th>
                <td className="tnum py-1.5 pr-3 text-mist-100">
                  {entry.coverage == null ? "—" : fmtNum(entry.coverage, 2)}
                </td>
                <th className="py-1.5 pr-3 font-medium text-mist-500">Coincident stars</th>
                <td className="tnum py-1.5 text-mist-100">
                  {entry.n_coincident == null ? "—" : entry.n_coincident}
                </td>
              </tr>
              <tr>
                <th className="py-1.5 pr-3 font-medium text-mist-500">Flags</th>
                <td className="break-words py-1.5 pr-3 text-mist-200" colSpan={3}>
                  {entry.flags.length ? entry.flags.join(", ") : "none"}
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>

      <section className="min-w-0" data-testid="review-common-mode-map">
        <p className="text-[11px] font-medium uppercase tracking-[0.16em] text-mist-500">Common-mode map</p>
        <h2 className="mt-1 font-display text-2xl text-mist-50">Stars near this dip time</h2>
        {map ? (
          <>
            {entry.common_mode_matches_n_coincident === false ? (
              <p className="mt-2 rounded-lg border border-coral-400/40 bg-coral-400/10 px-3 py-2 text-[11px] text-coral-200">
                Map mismatch: the attached map does not match the recorded coincident-star count. Treat the
                common-mode check as unresolved and keep this as a follow-up target only.
              </p>
            ) : null}
            <div className="mt-3">
              <CommonModeMapCard map={map} testIdPrefix="review-map" />
            </div>
          </>
        ) : (
          <p className="mt-2 rounded-xl border hairline bg-night-950/50 px-4 py-3 text-[12px] text-mist-400">
            No common-mode map is attached to this entry. The pixel verdict and the not-a-confirmation guard
            still apply.
          </p>
        )}
      </section>
    </div>
  );
}

export function ReviewQueueClient({ entryKey }: { entryKey?: string }) {
  const [payload, setPayload] = useState<ReviewQueuePayload | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let active = true;
    fetch("/data/review_queue.json", { cache: "no-store" })
      .then(async (res) => {
        if (!res.ok) throw new Error(`HTTP ${res.status} while loading review_queue.json`);
        const parsed = await res.json();
        const checked = checkPayload("review_queue.json", parsed);
        if (!checked.ok) throw new Error(checked.error);
        return sanitizeQueue(checked.data as ReviewQueuePayload);
      })
      .then((data) => {
        if (!active) return;
        setPayload(data);
        setLoading(false);
      })
      .catch((err: unknown) => {
        if (!active) return;
        setError(err instanceof Error ? err.message : String(err));
        setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  const guardText = payload?.guard_text || FALLBACK_GUARD;
  const counts = payload?.counts;

  if (entryKey) {
    let decodedKey = entryKey;
    try {
      decodedKey = decodeURIComponent(entryKey);
    } catch {
      decodedKey = entryKey;
    }
    if (loading) {
      return (
        <div className="mx-auto max-w-5xl px-5 pb-12 pt-6 sm:px-8" data-testid="review-detail">
          <div className="space-y-4">
            <GuardBanner text={guardText} />
            <p className="text-sm text-mist-400" data-testid="review-loading">
              Loading candidate review page…
            </p>
          </div>
        </div>
      );
    }
    if (error || !payload) {
      return (
        <div className="mx-auto max-w-5xl px-5 pb-12 pt-6 sm:px-8" data-testid="review-detail">
          <div className="space-y-4">
            <GuardBanner text={guardText} />
            <p className="text-sm text-coral-300" data-testid="review-error">
              Review queue unavailable: {error ?? "payload missing"}.
            </p>
          </div>
        </div>
      );
    }
    const entry =
      payload.entries.find((e) => e.key === decodedKey) ??
      payload.entries.find((e) => e.key === entryKey);
    if (!entry) {
      return (
        <div className="mx-auto max-w-5xl px-5 pb-12 pt-6 sm:px-8" data-testid="review-detail">
          <div className="space-y-4">
            <GuardBanner text={guardText} />
            <h1 className="font-display text-3xl text-mist-50">Review entry not found</h1>
            <p className="text-sm text-mist-400">
              No entry with key <code className="break-all">{decodedKey}</code> is in this review queue.
            </p>
            <Link href="/review" className="text-xs font-semibold text-signal-300 hover:underline">
              ← Back to review queue
            </Link>
          </div>
        </div>
      );
    }
    return (
      <div className="mx-auto max-w-6xl px-5 pb-12 pt-6 sm:px-8" data-testid="review-detail">
        <div className="space-y-5">
          <GuardBanner text={guardText} />
          <ReviewDetail entry={entry} payload={payload} />
        </div>
      </div>
    );
  }

  return (
    <div className="mx-auto max-w-6xl px-5 pb-12 pt-6 sm:px-8" data-testid="review-queue">
      <div className="max-w-3xl">
        <p className="text-[13px] font-medium text-signal-300">Review queue · follow-up targets only</p>
        <h1 className="mt-2 font-display text-4xl text-mist-50 sm:text-[2.7rem]">
          New dips queued for human review
        </h1>
        <p className="mt-3 text-base leading-relaxed text-mist-300">
          Every new lower-threshold dip is exported with its pixel verdict and its common-mode map. Queue
          entries are unconfirmed follow-up targets; none is promoted and none is a planet confirmation.
        </p>
      </div>

      <div className="mt-5 space-y-4">
        <GuardBanner text={guardText} />
        {loading ? (
          <p className="text-sm text-mist-400" data-testid="review-loading">
            Loading review queue…
          </p>
        ) : null}
        {error ? (
          <p className="text-sm text-coral-300" data-testid="review-error">
            Review queue unavailable: {error}
          </p>
        ) : null}
        {payload && counts ? (
          <>
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-5" data-testid="review-counts">
              <div className="rounded-xl border hairline bg-night-950/50 p-3">
                <p className="text-[10.5px] uppercase tracking-[0.14em] text-mist-500">Queued entries</p>
                <p className="tnum mt-1 font-display text-2xl text-mist-50">{counts.n_entries}</p>
              </div>
              <div className="rounded-xl border hairline bg-night-950/50 p-3">
                <p className="text-[10.5px] uppercase tracking-[0.14em] text-mist-500">Single-transit</p>
                <p className="tnum mt-1 font-display text-2xl text-mist-50">
                  {counts.n_single_transit_candidates}
                </p>
              </div>
              <div className="rounded-xl border hairline bg-night-950/50 p-3">
                <p className="text-[10.5px] uppercase tracking-[0.14em] text-mist-500">Pixel checked</p>
                <p className="tnum mt-1 font-display text-2xl text-mist-50">
                  {counts.n_single_transit_candidates_pixel_checked}
                </p>
              </div>
              <div className="rounded-xl border hairline bg-night-950/50 p-3">
                <p className="text-[10.5px] uppercase tracking-[0.14em] text-mist-500">Maps attached</p>
                <p className="tnum mt-1 font-display text-2xl text-mist-50">
                  {counts.n_entries_with_common_mode_map}
                </p>
              </div>
              <div className="rounded-xl border hairline bg-night-950/50 p-3">
                <p className="text-[10.5px] uppercase tracking-[0.14em] text-mist-500">Map mismatches</p>
                <p
                  className={`tnum mt-1 font-display text-2xl ${
                    counts.n_common_mode_map_mismatches > 0 ? "text-coral-200" : "text-mist-50"
                  }`}
                >
                  {counts.n_common_mode_map_mismatches}
                </p>
              </div>
            </div>
            <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-mist-400">
              <p data-testid="review-planet-confirmations">
                Planet confirmations in queue: {counts.n_planet_confirmations}. Pixel not checked:{" "}
                {counts.n_pixel_not_checked}. Pixel not applicable: {counts.n_pixel_not_applicable}. Maps not
                attached: {counts.n_maps_not_attached}.
              </p>
              <a
                href="/data/review_queue.json"
                download
                data-testid="review-export-json"
                className="rounded-lg border border-signal-400/50 bg-signal-400/10 px-3 py-1.5 font-semibold text-signal-100 hover:bg-signal-400/20"
              >
                Download review_queue.json
              </a>
            </div>
            {payload.entries.length === 0 ? (
              <div
                className="rounded-xl border hairline bg-night-950/50 px-4 py-4 text-sm text-mist-400"
                data-testid="review-empty"
              >
                No new dips are queued in this run. The guard still applies to every future queued dip.
              </div>
            ) : (
              <div className="space-y-4" data-testid="review-entries">
                {payload.entries.map((entry) => (
                  <ReviewEntryCard key={entry.key} entry={entry} />
                ))}
              </div>
            )}
          </>
        ) : null}
      </div>
    </div>
  );
}
