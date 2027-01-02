"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { checkPayload } from "@/lib/payloadVersion";
import type { ReviewQueueEntry, ReviewQueuePayload } from "@/lib/types";
import { fmtNum } from "@/lib/format";
import { CommonModeMapCard } from "@/components/CommonModeMap";
import {
  ALLOWED_PIXEL_VERDICTS,
  FALLBACK_GUARD,
  resolveReviewQueueFixture,
  sanitizeQueue,
  type ReviewQueueFixture,
} from "@/lib/reviewQueue";
import {
  TRIAGE_GUARD_TEXT,
  TRIAGE_STATUSES,
  TRIAGE_STATUS_LABELS,
  buildTriageExport,
  defaultTriageState,
  loadTriageState,
  sanitizeTriageNote,
  saveTriageState,
  setTriageNote,
  setTriageStatus,
  triageCsvText,
  type TriageState,
  type TriageStatus,
} from "@/lib/triage";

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

function FixtureBanner({ fixture }: { fixture: ReviewQueueFixture }) {
  return (
    <div
      role="note"
      data-testid="review-fixture-banner"
      className="rounded-xl border border-signal-400/40 bg-signal-400/10 px-4 py-3 text-sm leading-relaxed text-signal-100"
    >
      <p className="font-semibold">Served test fixture · not part of the canonical review queue</p>
      <p className="mt-1 text-[12px] text-signal-100/85">
        {fixture.label}. Derived from real canonical OSO-045 records. The canonical review queue
        still has 0 single-transit candidates. Triage exports from this page use fixture data.
      </p>
    </div>
  );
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

function ReviewEntryCard({
  entry,
  triageStatus,
  fixtureId,
}: {
  entry: ReviewQueueEntry;
  triageStatus?: TriageStatus;
  fixtureId?: string;
}) {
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
        <span
          data-testid={`review-triage-status-${entry.key}`}
          className="rounded-full border border-hairline px-2 py-0.5 text-mist-300"
        >
          Triage: {TRIAGE_STATUS_LABELS[triageStatus ?? "unreviewed"]}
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
        href={`/review/${encodeURIComponent(entry.key)}${fixtureId ? `?fixture=${encodeURIComponent(fixtureId)}` : ""}`}
        data-testid={`review-link-${entry.key}`}
        className="mt-3 inline-flex rounded-lg border border-signal-400/50 bg-signal-400/10 px-3 py-1.5 text-xs font-semibold text-signal-100 transition hover:bg-signal-400/20"
      >
        Open candidate review page →
      </Link>
    </article>
  );
}

function ReviewTriagePanel({
  entry,
  state,
  onStatus,
  onNote,
  onExportJson,
  onExportCsv,
}: {
  entry: ReviewQueueEntry;
  state: TriageState;
  onStatus: (status: TriageStatus) => void;
  onNote: (note: string) => void;
  onExportJson: () => void;
  onExportCsv: () => void;
}) {
  const current = state.entries[entry.key] ?? {
    status: "unreviewed" as TriageStatus,
    note: "",
    updated_at: null,
  };
  const [draft, setDraft] = useState(current.note);
  useEffect(() => {
    setDraft(current.note);
  }, [current.note]);
  function saveNote() {
    // Show exactly what was accepted: a rejected claim note clears the draft.
    const clean = sanitizeTriageNote(draft);
    setDraft(clean);
    onNote(draft);
  }
  return (
    <section className="panel min-w-0 rounded-2xl p-5 sm:p-6" data-testid="review-triage-panel">
      <p className="text-[11px] font-medium uppercase tracking-[0.16em] text-mist-500">Follow-up triage</p>
      <h2 className="mt-1 font-display text-2xl text-mist-50">Guarded triage state</h2>
      <p className="mt-2 text-[12px] leading-relaxed text-mist-300">{TRIAGE_GUARD_TEXT}</p>
      <div className="mt-4 grid gap-3 sm:grid-cols-2">
        <label className="block text-[11px] text-mist-400">
          Status
          <select
            data-testid="triage-status-select"
            value={current.status}
            onChange={(event) => onStatus(event.target.value as TriageStatus)}
            className="mt-1 w-full rounded-lg border border-hairline bg-night-950/70 px-2.5 py-2 text-sm text-mist-100"
          >
            {TRIAGE_STATUSES.map((status) => (
              <option key={status} value={status}>
                {TRIAGE_STATUS_LABELS[status]}
              </option>
            ))}
          </select>
        </label>
        <div className="rounded-lg border hairline bg-night-950/40 px-3 py-2 text-[11.5px] text-mist-300">
          <p>
            Current status:{" "}
            <span className="font-semibold text-mist-100" data-testid="triage-status-value">
              {current.status}
            </span>
          </p>
          <p className="mt-1 break-words text-[10.5px] text-mist-500" data-testid="triage-updated-at">
            Updated: {current.updated_at ?? "not yet"}
          </p>
        </div>
      </div>
      <label className="mt-4 block text-[11px] text-mist-400">
        Follow-up note (no confirmation claims; max 1000 characters)
        <textarea
          data-testid="triage-note-input"
          value={draft}
          onChange={(event) => setDraft(event.target.value)}
          rows={3}
          className="mt-1 w-full rounded-lg border border-hairline bg-night-950/70 px-2.5 py-2 text-sm text-mist-100"
        />
      </label>
      <div className="mt-3 flex flex-wrap gap-2">
        <button
          type="button"
          data-testid="triage-note-save"
          onClick={saveNote}
          className="rounded-lg border border-signal-400/50 bg-signal-400/10 px-3 py-1.5 text-xs font-semibold text-signal-100"
        >
          Save note
        </button>
        <button
          type="button"
          data-testid="triage-note-clear"
          onClick={() => {
            setDraft("");
            onNote("");
          }}
          className="rounded-lg border border-hairline px-3 py-1.5 text-xs font-semibold text-mist-200"
        >
          Clear note
        </button>
        <button
          type="button"
          data-testid="triage-export-json"
          onClick={onExportJson}
          className="rounded-lg border border-signal-400/50 bg-signal-400/10 px-3 py-1.5 text-xs font-semibold text-signal-100"
        >
          Export triage JSON
        </button>
        <button
          type="button"
          data-testid="triage-export-csv"
          onClick={onExportCsv}
          className="rounded-lg border border-signal-400/50 bg-signal-400/10 px-3 py-1.5 text-xs font-semibold text-signal-100"
        >
          Export triage CSV
        </button>
      </div>
      <p className="mt-3 break-words text-[11.5px] text-mist-300" data-testid="triage-note-saved">
        Saved note: {current.note ? current.note : "(empty)"}
      </p>
      <p className="mt-2 text-[11px] font-semibold text-amber-100" data-testid="triage-guard">
        Not a planet confirmation. Triage cannot change the pixel verdict.
      </p>
    </section>
  );
}

function ReviewDetail({
  entry,
  payload,
  triage,
  fixtureId,
  sourceHref,
  onStatus,
  onNote,
  onExportJson,
  onExportCsv,
}: {
  entry: ReviewQueueEntry;
  payload: ReviewQueuePayload;
  triage: TriageState;
  fixtureId?: string;
  sourceHref: string;
  onStatus: (status: TriageStatus) => void;
  onNote: (note: string) => void;
  onExportJson: () => void;
  onExportCsv: () => void;
}) {
  const px = entry.pixel_check ?? { verdict: "not_checked" };
  const map = entry.common_mode_map;
  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center gap-3">
        <Link
          href={fixtureId ? `/review?fixture=${encodeURIComponent(fixtureId)}` : "/review"}
          className="text-xs font-semibold text-signal-300 hover:underline"
        >
          ← Review queue
        </Link>
        <Link href="/changes" className="text-xs text-mist-400 hover:underline">
          Changes &amp; hashes
        </Link>
        <a
          href={sourceHref}
          download
          data-testid="review-detail-source-json"
          className="text-xs text-mist-400 hover:underline"
        >
          Download review_queue.json
        </a>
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
            <div>
              <dt className="text-mist-500">TPF source</dt>
              <dd className="break-words text-mist-100" data-testid="review-tpf-source">
                {px.tpf_source ?? "—"}
              </dd>
            </div>
            <div>
              <dt className="text-mist-500">TPF file</dt>
              <dd className="break-all text-mist-100" data-testid="review-tpf-file">
                {px.tpf_file ?? "—"}
              </dd>
            </div>
          </dl>
          {px.error || px.status === "error" ? (
            <p
              data-testid="review-pixel-error"
              className="mt-3 rounded-lg border border-coral-400/40 bg-coral-400/10 px-3 py-2 text-[11px] text-coral-200"
            >
              Pixel check unavailable: {px.error ?? "the cached TPF could not be read; no pixel verdict was written."}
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

      <ReviewTriagePanel
        entry={entry}
        state={triage}
        onStatus={onStatus}
        onNote={onNote}
        onExportJson={onExportJson}
        onExportCsv={onExportCsv}
      />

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

export function ReviewQueueClient({ entryKey, fixture }: { entryKey?: string; fixture?: string }) {
  const [payload, setPayload] = useState<ReviewQueuePayload | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [triage, setTriage] = useState<TriageState>(() => defaultTriageState());
  const [triageLoaded, setTriageLoaded] = useState(false);
  const fixtureInfo = resolveReviewQueueFixture(fixture);
  const sourceHref = fixtureInfo?.href ?? "/data/review_queue.json";

  useEffect(() => {
    setTriage(loadTriageState());
    setTriageLoaded(true);
  }, []);
  useEffect(() => {
    if (triageLoaded) saveTriageState(triage);
  }, [triage, triageLoaded]);

  useEffect(() => {
    let active = true;
    setPayload(null);
    setError(null);
    setLoading(true);
    // Unknown ?fixture= values are not on the allowlist: ignore them and load
    // the canonical queue instead of fetching an arbitrary URL.
    const fetchUrl = fixtureInfo?.href ?? "/data/review_queue.json";
    fetch(fetchUrl, { cache: "no-store" })
      .then(async (res) => {
        if (!res.ok) throw new Error(`HTTP ${res.status} while loading ${fetchUrl}`);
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
  }, [fixtureInfo]);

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
            {fixtureInfo ? <FixtureBanner fixture={fixtureInfo} /> : null}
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
            {fixtureInfo ? <FixtureBanner fixture={fixtureInfo} /> : null}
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
            {fixtureInfo ? <FixtureBanner fixture={fixtureInfo} /> : null}
            <GuardBanner text={guardText} />
            <div
              role="status"
              data-testid="review-not-found"
              className="rounded-xl border border-amber-400/40 bg-amber-950/30 px-4 py-3"
            >
              <h1 className="font-display text-3xl text-mist-50">Review entry not found</h1>
              <p className="mt-1 text-sm text-mist-400">
                No entry with key <code className="break-all">{decodedKey}</code> is in this review queue.
              </p>
            </div>
            <Link
              href={fixtureInfo ? `/review?fixture=${encodeURIComponent(fixtureInfo.id)}` : "/review"}
              className="text-xs font-semibold text-signal-300 hover:underline"
            >
              ← Back to review queue
            </Link>
          </div>
        </div>
      );
    }
    const downloadText = (filename: string, text: string, contentType: string) => {
      const blob = new Blob([text], { type: contentType });
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = filename;
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    };
    return (
      <div className="mx-auto max-w-6xl px-5 pb-12 pt-6 sm:px-8" data-testid="review-detail">
        <div className="space-y-5">
          {fixtureInfo ? <FixtureBanner fixture={fixtureInfo} /> : null}
          <GuardBanner text={guardText} />
          <ReviewDetail
            entry={entry}
            payload={payload}
            triage={triage}
            fixtureId={fixtureInfo?.id}
            sourceHref={sourceHref}
            onStatus={(status) => setTriage((prev) => setTriageStatus(prev, entry.key, status))}
            onNote={(note) => setTriage((prev) => setTriageNote(prev, entry.key, note))}
            onExportJson={() => downloadText(
              "review_triage.json",
              JSON.stringify(buildTriageExport(payload, triage), null, 1) + "\n",
              "application/json",
            )}
            onExportCsv={() => downloadText(
              "review_triage.csv",
              triageCsvText(buildTriageExport(payload, triage)),
              "text/csv",
            )}
          />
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
        {fixtureInfo ? <FixtureBanner fixture={fixtureInfo} /> : null}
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
                href={sourceHref}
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
                  <ReviewEntryCard
                    key={entry.key}
                    entry={entry}
                    triageStatus={triage.entries[entry.key]?.status}
                    fixtureId={fixtureInfo?.id}
                  />
                ))}
              </div>
            )}
          </>
        ) : null}
      </div>
    </div>
  );
}
