import type { SecondLookPayload } from "@/lib/types";
import { fmtNum } from "@/lib/format";

export function SecondLookSection({ payload }: { payload: SecondLookPayload }) {
  const validation = payload.thresholds_validation;
  const unflagged = payload.unflagged_search;
  const cfg = unflagged.config as { detection_snr?: number; pool_snr?: number };
  return (
    <section
      id="secondlook"
      className="mx-auto max-w-7xl scroll-mt-20 px-5 pb-8 pt-6 sm:px-8"
      data-testid="secondlook"
    >
      <div className="max-w-3xl">
        <p className="text-[13px] font-medium text-signal-300">
          Second look · repeat dips and a validation-gated lower-threshold search
        </p>
        <h2 className="mt-2 font-display text-4xl text-mist-50 sm:text-[2.9rem] sm:leading-tight">
          Do the single events repeat, and what is hiding just below the cut?
        </h2>
        <p className="mt-4 text-base leading-relaxed text-mist-300">
          We checked Sectors 108 and 109 around OSO-273 and OSO-045 for repeat dips, then re-searched the{" "}
          {fmtNum(unflagged.n_stars)} unflagged survey stars ({fmtNum(unflagged.n_sectors_searched)} cached sectors)
          with lower thresholds. Lower thresholds are tested
          first on the same 10 pinned sectors and injection grid. A variant is kept only if background
          coincidences and background sites do not rise at any tested depth, 300–1200 ppm recovery does not
          fall, and recovery rises at one of those depths. No row on this page is a planet confirmation.
        </p>
      </div>

      <div className="mt-6 grid gap-6 lg:grid-cols-12">
        <div className="min-w-0 lg:col-span-7">
          <div className="panel rounded-2xl p-5 sm:p-6">
            <p className="text-[11px] font-medium uppercase tracking-[0.16em] text-mist-500">Repeat-dip check</p>
            <h3 className="mt-1 font-display text-2xl text-mist-50">Sectors 108 and 109</h3>
            <div className="mt-4 space-y-4">
              {payload.repeat_checks.map((check) => {
                const notable = (check.events ?? []).filter((e) => e.similar_to_primary || e.repeat_candidate);
                return (
                  <article
                    key={check.id}
                    className="rounded-xl border hairline bg-night-950/50 p-4"
                    data-testid={`secondlook-repeat-${check.id}`}
                  >
                    <div className="flex flex-wrap items-baseline justify-between gap-2">
                      <h4 className="font-display text-xl text-mist-50">{check.id}</h4>
                      {check.primary_event && (
                        <span className="tnum text-[11px] text-mist-400">
                          Primary: Sector {check.primary_event.sector} · BJD {fmtNum(check.primary_event.tc_btjd, 3)} ·{" "}
                          {fmtNum(check.primary_event.depth_ppm, 0)} ppm · {fmtNum(check.primary_event.duration_hours, 2)} h
                        </span>
                      )}
                    </div>
                    {check.error ? (
                      <p className="mt-2 text-xs text-coral-300">{check.error}</p>
                    ) : (
                      <>
                        <p className="mt-2 text-xs leading-relaxed text-mist-300">{check.interpretation}</p>
                        <p className="tnum mt-2 text-[11px] text-mist-500">
                          {check.n_peaks_scanned ?? 0} peaks fitted · {check.n_events_snr_ge_5 ?? 0} dips at SNR ≥ 5 ·{" "}
                          {check.n_repeat_candidates ?? 0} repeat candidate(s) · {check.n_similar_sub_threshold ?? 0}{" "}
                          similar but below the validated cut
                        </p>
                        {notable.length > 0 && (
                          <ul className="mt-2 space-y-1.5 text-[11px] leading-relaxed text-mist-400">
                            {notable.map((e) => (
                              <li key={`${e.sector}-${e.tc_btjd}`} data-testid={`secondlook-repeat-dip-${check.id}-${e.sector}`}>
                                <span className="text-mist-200">
                                  Sector {e.sector} · BJD {fmtNum(e.tc_btjd, 3)}
                                </span>{" "}
                                · {fmtNum(e.depth_ppm, 0)} ppm · {fmtNum(e.duration_hours, 2)} h · SNR{" "}
                                {fmtNum(e.snr, 1)}
                                {e.repeat_candidate
                                  ? " · passes the cut as a repeat candidate"
                                  : e.common_mode
                                    ? ` · excluded: common mode (${e.n_coincident} coincident stars)`
                                    : e.centroid_hard
                                      ? " · excluded: centroid veto"
                                      : " · below the validated detection cut; not support"}
                              </li>
                            ))}
                          </ul>
                        )}
                        {check.repeat_candidates && check.repeat_candidates.length > 0 ? (
                          <p className="mt-2 rounded-lg border border-signal-400/40 bg-signal-400/10 px-3 py-2 text-[11px] text-signal-100">
                            Repeat candidate list: {check.repeat_candidates.length}. This is a follow-up target, not a
                            planet confirmation.
                          </p>
                        ) : (
                          <p className="mt-2 text-[11px] text-mist-500">
                            No dip in Sectors 108/109 qualifies as a repeat at the validated cut.
                          </p>
                        )}
                      </>
                    )}
                  </article>
                );
              })}
            </div>
          </div>
        </div>

        <div className="min-w-0 lg:col-span-5">
          <div className="panel h-full rounded-2xl p-5 sm:p-6" data-testid="secondlook-threshold-validation">
            <p className="text-[11px] font-medium uppercase tracking-[0.16em] text-mist-500">
              Lower-threshold validation
            </p>
            <h3 className="mt-1 font-display text-2xl text-mist-50">
              {validation.selected ? (
                <>
                  Validated: <code>{validation.selected}</code>
                </>
              ) : (
                "No lower threshold passed"
              )}
            </h3>
            <p className="mt-2 text-xs leading-relaxed text-mist-400">
              {validation.method}
            </p>
            <div className="mt-3 space-y-2">
              {validation.variants.map((variant) => (
                <div
                  key={variant.name}
                  className={`rounded-lg border px-3 py-2 text-[11px] leading-relaxed ${
                    variant.decision === "accepted"
                      ? "border-mint-300/40 bg-mint-300/10"
                      : "border-hairline bg-night-950/40"
                  }`}
                  data-testid={`secondlook-variant-${variant.name}`}
                >
                  <p className="flex flex-wrap items-baseline justify-between gap-2">
                    <span className="tnum font-semibold text-mist-100">{variant.name}</span>
                    <span className={variant.decision === "accepted" ? "text-mint-200" : "text-mist-500"}>
                      {variant.decision} · gain {variant.gain}
                    </span>
                  </p>
                  <p className="mt-1 text-mist-400">
                    recovery {variant.summary.map((r) => `${fmtNum(r.depth_ppm, 0)}: ${r.n_recovered}/${r.n}`).join(" · ")}
                  </p>
                  <p className="mt-1 text-mist-500">
                    background {variant.summary.map((r) => `${fmtNum(r.depth_ppm, 0)}: ${r.n_background}`).join(" · ")} ·
                    sites {variant.summary.map((r) => `${fmtNum(r.depth_ppm, 0)}: ${r.n_background_sites}`).join(" · ")}
                  </p>
                  <p className="mt-1 text-mist-400">{variant.reason}</p>
                </div>
              ))}
            </div>
            <p className="mt-3 text-[11px] text-mist-500">
              Grid: {validation.grid.n_sectors} pinned sectors · 300, 600, 1200 and 2400 ppm · 120 injections per
              depth. Baseline recovery:{" "}
              {validation.baseline.map((r) => `${fmtNum(r.depth_ppm, 0)} ppm ${r.n_recovered}/${r.n}`).join(", ")}.
            </p>
          </div>
        </div>
      </div>

      <div className="mt-6 panel rounded-2xl p-5 sm:p-6" data-testid="secondlook-unflagged">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="max-w-3xl">
            <p className="text-[11px] font-medium uppercase tracking-[0.16em] text-mist-500">
              Unflagged stars · lower-threshold search
            </p>
            <h3 className="mt-1 font-display text-2xl text-mist-50">
              {unflagged.n_stars} stars · {fmtNum(unflagged.n_sectors_searched)} sectors
            </h3>
            <p className="mt-2 text-xs leading-relaxed text-mist-300">{unflagged.note}</p>
            <p className="mt-2 text-[11px] leading-relaxed text-mist-500">{unflagged.promotion_rule}</p>
          </div>
          <span
            className={`rounded-full border px-3 py-1 text-[11px] font-semibold ${
              unflagged.validation_passed
                ? "border-mint-300/40 bg-mint-300/10 text-mint-200"
                : "border-coral-400/40 bg-coral-400/10 text-coral-200"
            }`}
            data-testid="secondlook-unflagged-status"
          >
            {unflagged.validation_passed
              ? "validated lower threshold · not promoted"
              : "diagnostic only · not validated"}
          </span>
        </div>
        <dl className="mt-4 grid grid-cols-2 gap-px overflow-hidden rounded-xl border hairline bg-mist-200/10 sm:grid-cols-4">
          {[
            { label: "Thresholds used", value: `pool ${fmtNum(cfg.pool_snr ?? 0, 2)} / det ${fmtNum(cfg.detection_snr ?? 0, 2)}`, sub: "SNR cuts" },
            { label: "Refined events", value: String(unflagged.n_refined_events), sub: `${fmtNum(unflagged.n_cadences)} cadences` },
            { label: "New dips vs canonical", value: String(unflagged.n_new_events_vs_canonical), sub: `${unflagged.n_new_single_transit_candidates} single-dip shape` },
            { label: "New long-period pairs", value: String(unflagged.n_new_long_period_candidates), sub: "not promoted" },
          ].map((item) => (
            <div key={item.label} className="bg-night-900/80 px-3.5 py-3">
              <dt className="text-[11px] text-mist-400">{item.label}</dt>
              <dd className="tnum mt-1 font-display text-xl text-mist-50">{item.value}</dd>
              <p className="tnum mt-1 text-[10.5px] text-mist-500">{item.sub}</p>
            </div>
          ))}
        </dl>
        {unflagged.new_events.length > 0 ? (
          <div className="mt-4 overflow-x-auto thin-scroll">
            <table className="w-full min-w-[640px] border-collapse text-left text-xs" data-testid="secondlook-new-events">
              <thead>
                <tr className="text-[11px] text-mist-400">
                  <th scope="col" className="py-2 pr-3 font-semibold">Star</th>
                  <th scope="col" className="px-2 py-2 font-semibold">Sector</th>
                  <th scope="col" className="px-2 py-2 font-semibold">Mid-time (BJD)</th>
                  <th scope="col" className="px-2 py-2 font-semibold">Depth (ppm)</th>
                  <th scope="col" className="px-2 py-2 font-semibold">Duration (h)</th>
                  <th scope="col" className="px-2 py-2 font-semibold">SNR / outlier-tailed SNR</th>
                  <th scope="col" className="px-2 py-2 font-semibold">Class</th>
                </tr>
              </thead>
              <tbody>
                {unflagged.new_events.slice(0, 12).map((e) => (
                  <tr key={`${e.id}-${e.sector}-${e.tc_btjd}`} className="border-t hairline text-mist-300">
                    <td className="py-1.5 pr-3 tnum text-mist-100">{e.id}</td>
                    <td className="px-2 py-1.5 tnum">{e.sector}</td>
                    <td className="px-2 py-1.5 tnum">{fmtNum(e.tc_btjd, 3)}</td>
                    <td className="px-2 py-1.5 tnum">{fmtNum(e.depth_ppm, 0)}</td>
                    <td className="px-2 py-1.5 tnum">{fmtNum(e.duration_hours, 2)}</td>
                    <td className="px-2 py-1.5 tnum">
                      {fmtNum(e.snr, 2)} / {fmtNum(e.resid_snr, 2)}
                    </td>
                    <td className="px-2 py-1.5">{String(e.classification).replace(/_/g, " ")}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="mt-2 text-[11px] leading-relaxed text-mist-500">
              Showing {Math.min(12, unflagged.new_events.length)} of {unflagged.n_new_events_vs_canonical} new dip(s)
              {unflagged.new_events_truncated > 0 ? ` (${unflagged.new_events_truncated} omitted from the payload)` : ""}.
              These are follow-up targets only. They are not in the ranking and are not planet confirmations.
            </p>
          </div>
        ) : (
          <p className="mt-4 text-xs text-mist-400">
            No new dip was found above the selected threshold in the unflagged stars.
          </p>
        )}
        {unflagged.new_long_period_candidates.length > 0 && (
          <div className="mt-4">
            <p className="text-[11px] font-medium uppercase tracking-[0.14em] text-mist-500">
              New long-period pairs (not promoted)
            </p>
            <ul className="mt-2 space-y-1 text-xs text-mist-300">
              {unflagged.new_long_period_candidates.map((c, i) => (
                <li key={i} className="tnum">
                  {String(c.id)} · P = {fmtNum(Number(c.period_days), 3)} d · status {String(c.status)} ·{" "}
                  {String(c.classification).replace(/_/g, " ")}
                </li>
              ))}
            </ul>
          </div>
        )}
        <p className="mt-3 text-[11px] text-mist-500">
          Counts at the detection cut: {Object.entries(unflagged.events_by_classification_at_detection).map(([k, v]) => `${k.replace(/_/g, " ")} ${v}`).join(" · ") || "none"}.
          {unflagged.new_events_by_classification && Object.keys(unflagged.new_events_by_classification).length > 0
            ? ` New dips: ${Object.entries(unflagged.new_events_by_classification).map(([k, v]) => `${k.replace(/_/g, " ")} ${v}`).join(" · ")}.`
            : ""}
        </p>
      </div>
    </section>
  );
}
