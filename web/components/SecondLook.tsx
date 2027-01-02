import type { SecondLookCommonModeMap, SecondLookPayload } from "@/lib/types";
import { fmtNum } from "@/lib/format";

function pixelVerdictText(verdict: string | undefined, status?: string | null): string {
  if (!verdict || verdict === "not_applicable") {
    return status === "not_a_single_transit_event"
      ? "not applicable — not a single-transit event"
      : "not applicable — not a single-transit candidate";
  }
  if (verdict === "not_checked") return "not checked";
  return verdict.replace(/_/g, " ");
}

function CommonModeMapCard({ map }: { map: SecondLookCommonModeMap }) {
  const maxAbs = Math.max(12, ...map.stars.map((s) => Math.abs(Number(s.offset_hours) || 0)));
  const label = map.kind === "excluded_similar_dip" ? "Excluded similar dip" : "New lower-threshold dip";
  return (
    <article
      className="min-w-0 rounded-xl border hairline bg-night-950/50 p-4"
      data-testid={`common-mode-map-${map.key}`}
      data-matches={map.matches_n_coincident ? "true" : "false"}
    >
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h4 className="font-display text-lg text-mist-50">
          {map.id} · Sector {map.sector} · BJD {fmtNum(map.tc_btjd, 3)}
        </h4>
        <span
          className={`rounded-full border px-2 py-0.5 text-[10.5px] font-semibold ${
            map.matches_n_coincident
              ? "border-mint-300/40 bg-mint-300/10 text-mint-200"
              : "border-coral-400/40 bg-coral-400/10 text-coral-200"
          }`}
        >
          {map.n_stars_mapped} star{map.n_stars_mapped === 1 ? "" : "s"} mapped / {map.n_coincident} coincident
        </span>
      </div>
      <p className="mt-1 text-[11px] text-mist-400">
        {label} · {fmtNum(map.depth_ppm, 0)} ppm · SNR {fmtNum(map.snr, 2)} · ±{fmtNum(map.window_days, 1)} d window ·
        common-mode threshold {map.min_stars} stars
      </p>
      <svg
        viewBox="0 0 480 76"
        className="mt-3 h-auto w-full"
        role="img"
        aria-label={`Cross-star offsets in hours for ${map.id} in Sector ${map.sector}: ${map.n_stars_mapped} stars within the window`}
      >
        <line x1="20" y1="64" x2="460" y2="64" stroke="#94a3b8" strokeOpacity="0.35" strokeWidth="1" />
        <line x1="240" y1="6" x2="240" y2="64" stroke="#FFB454" strokeOpacity="0.6" strokeWidth="1" strokeDasharray="3 3" />
        {map.stars.map((s, idx) => {
          const x = 20 + ((Number(s.offset_hours) + maxAbs) / (2 * maxAbs)) * 440;
          const y = 12 + ((idx * 11) % 44);
          return (
            <circle
              key={`${s.id}-${s.tc_btjd}-${idx}`}
              cx={x}
              cy={y}
              r={s.is_target ? 5 : 3.5}
              fill={s.is_target ? "#FFB454" : "#7ADBE8"}
              fillOpacity={s.is_target ? 0.95 : 0.8}
            >
              <title>
                {`${s.id} · ${fmtNum(s.offset_hours, 2)} h · ${fmtNum(s.depth_ppm, 0)} ppm · SNR ${fmtNum(s.snr, 2)}${s.is_target ? " · target dip" : ""}`}
              </title>
            </circle>
          );
        })}
        <text x="20" y="74" fontSize="9" fill="#94a3b8">-{fmtNum(maxAbs, 1)} h</text>
        <text x="240" y="74" fontSize="9" fill="#FFB454" textAnchor="middle">0 h</text>
        <text x="460" y="74" fontSize="9" fill="#94a3b8" textAnchor="end">+{fmtNum(maxAbs, 1)} h</text>
      </svg>
      <p className="text-[10.5px] leading-relaxed text-mist-500">{map.summary}</p>
      <details className="mt-2">
        <summary className="cursor-pointer text-[11px] text-mist-300">
          Mapped stars ({map.stars.length}) and pool
        </summary>
        <p className="mt-1 break-all text-[10.5px] text-mist-500">Pool: {map.pool}</p>
        <div className="mt-1 overflow-x-auto thin-scroll">
          <table className="w-full min-w-[26rem] text-left text-[11px]">
            <thead className="text-mist-400">
              <tr>
                <th className="py-1 pr-2">Star</th>
                <th className="py-1 pr-2">Offset (h)</th>
                <th className="py-1 pr-2">Depth (ppm)</th>
                <th className="py-1 pr-2">SNR</th>
                <th className="py-1 pr-2">Origin</th>
              </tr>
            </thead>
            <tbody>
              {map.stars.map((s, idx) => (
                <tr key={`${s.id}-${s.tc_btjd}-${idx}`} className="border-t hairline text-mist-300">
                  <td className="py-1 pr-2 tnum text-mist-100">
                    {s.id}
                    {s.is_target ? " (target)" : ""}
                  </td>
                  <td className="py-1 pr-2 tnum">{fmtNum(s.offset_hours, 2)}</td>
                  <td className="py-1 pr-2 tnum">{fmtNum(s.depth_ppm, 0)}</td>
                  <td className="py-1 pr-2 tnum">{fmtNum(s.snr, 2)}</td>
                  <td className="py-1 pr-2 text-[10px] text-mist-500">{s.event_origin.replace(/_/g, " ")}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </article>
  );
}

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
          fall, and recovery rises at one of those depths. The selected variant is then re-tested on 16 real
          sectors spanning quiet to noisy scatter, 6 durations (1.92–12 h) and 5 depths (150–2400 ppm). The
          two excluded similar dips and every new lower-threshold dip also get a cross-star common-mode map.
          No row on this page is a planet confirmation.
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
            <div className="mt-4 border-t hairline pt-3" data-testid="secondlook-extended-validation">
              <p className="text-[11px] font-medium uppercase tracking-[0.16em] text-mist-500">
                Extended validation · more sectors, noise levels and durations
              </p>
              <p className="mt-1 text-sm font-semibold text-mist-100">
                {payload.extended_validation.accepted
                  ? `Passed: ${payload.extended_validation.selected ?? "selected variant"}`
                  : "Not passed: extended check failed or did not run"}
              </p>
              <p className="mt-1 text-[11px] leading-relaxed text-mist-400">
                {payload.extended_validation.grid.n_sectors} sectors (quiet, medium and noisy residual scatter) ·{" "}
                {payload.extended_validation.grid.durations_hours.map((d) => fmtNum(d, 2)).join(", ")} h ·{" "}
                {payload.extended_validation.grid.depths_ppm.map((d) => fmtNum(d, 0)).join(", ")} ppm ·{" "}
                {fmtNum(payload.extended_validation.grid.n_injections_per_config)} injections per config.
              </p>
              <p className="mt-1 text-[11px] leading-relaxed text-mist-400">
                Decision: {payload.extended_validation.comparison.decision} · gain{" "}
                {payload.extended_validation.comparison.gain} recovery(s). {payload.extended_validation.comparison.reason}
              </p>
              {payload.extended_validation.error ? (
                <p className="mt-1 text-[11px] text-coral-300">{payload.extended_validation.error}</p>
              ) : null}
              {payload.extended_validation.baseline && payload.extended_validation.variant ? (
                <div className="mt-2 overflow-x-auto thin-scroll">
                  <table className="w-full min-w-[28rem] text-left text-[11px]" data-testid="secondlook-extended-table">
                    <thead className="text-mist-400">
                      <tr>
                        <th className="py-1 pr-2">Noise tier</th>
                        <th className="py-1 pr-2">Depth (ppm)</th>
                        <th className="py-1 pr-2">Baseline recovery</th>
                        <th className="py-1 pr-2">Selected recovery</th>
                        <th className="py-1 pr-2">Background (base/selected)</th>
                      </tr>
                    </thead>
                    <tbody>
                      {payload.extended_validation.variant.by_noise_tier.map((row) => {
                        const base = payload.extended_validation.baseline!.by_noise_tier.find(
                          (r) => r.tier === row.tier && r.depth_ppm === row.depth_ppm,
                        );
                        return (
                          <tr key={`${row.tier}-${row.depth_ppm}`} className="border-t hairline text-mist-300">
                            <td className="py-1 pr-2">{row.tier}</td>
                            <td className="py-1 pr-2 tnum">{fmtNum(row.depth_ppm, 0)}</td>
                            <td className="py-1 pr-2 tnum">{base ? `${base.n_recovered}/${base.n}` : "—"}</td>
                            <td className="py-1 pr-2 tnum">{row.n_recovered}/{row.n}</td>
                            <td className="py-1 pr-2 tnum">
                              {base ? base.n_background : "—"} / {row.n_background}
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              ) : null}
              {payload.extended_validation.variant ? (
                <p className="mt-2 text-[10.5px] leading-relaxed text-mist-500">
                  By duration (selected, all depths):{" "}
                  {payload.extended_validation.variant.by_duration
                    .map((d) => `${fmtNum(d.duration_hours, 2)} h ${d.n_recovered}/${d.n}`)
                    .join(" · ")}.
                </p>
              ) : null}
              <p className="mt-1 text-[10.5px] leading-relaxed text-mist-500">
                Sector noise scatter (ppm):{" "}
                {payload.extended_validation.grid.sectors
                  .map((s) => `S${s.sector}/${s.tic} ${fmtNum(s.noise_ppm, 0)} (${s.noise_tier})`)
                  .join(" · ")}.
              </p>
            </div>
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
            <table className="w-full min-w-[820px] border-collapse text-left text-xs" data-testid="secondlook-new-events">
              <thead>
                <tr className="text-[11px] text-mist-400">
                  <th scope="col" className="py-2 pr-3 font-semibold">Star</th>
                  <th scope="col" className="px-2 py-2 font-semibold">Sector</th>
                  <th scope="col" className="px-2 py-2 font-semibold">Mid-time (BJD)</th>
                  <th scope="col" className="px-2 py-2 font-semibold">Depth (ppm)</th>
                  <th scope="col" className="px-2 py-2 font-semibold">Duration (h)</th>
                  <th scope="col" className="px-2 py-2 font-semibold">SNR / outlier-tailed SNR</th>
                  <th scope="col" className="px-2 py-2 font-semibold">Class</th>
                  <th scope="col" className="px-2 py-2 font-semibold">Pixel verdict</th>
                </tr>
              </thead>
              <tbody>
                {unflagged.new_events.map((e) => {
                  const px = e.pixel_check;
                  const verdict = pixelVerdictText(px?.verdict, px?.status);
                  const offTarget = px?.verdict === "off_target" || e.confirmation_status === "off_target_not_a_planet_confirmation";
                  return (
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
                      <td className="px-2 py-1.5" data-testid={`secondlook-pixel-${e.id}-${e.sector}-${e.tc_btjd}`}>
                        <span
                          className={`rounded-full border px-2 py-0.5 text-[10.5px] font-semibold ${
                            offTarget
                              ? "border-coral-400/40 bg-coral-400/10 text-coral-200"
                              : px?.verdict === "on_target"
                                ? "border-mint-300/40 bg-mint-300/10 text-mint-200"
                                : "border-hairline bg-night-950/40 text-mist-300"
                          }`}
                        >
                          {verdict}
                        </span>
                        {px?.amplitude_ppm != null ? (
                          <span className="mt-1 block text-[10px] text-mist-400">
                            amplitude {fmtNum(px.amplitude_ppm, 0)} ppm · offset {fmtNum(px.offset_px, 3)} px (SNR{" "}
                            {fmtNum(px.offset_snr, 1)})
                          </span>
                        ) : null}
                        <span className="mt-0.5 block text-[10px] text-mist-500">
                          {offTarget ? "off target — not a planet confirmation" : "not a planet confirmation"}
                        </span>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
            <p className="mt-2 text-[11px] leading-relaxed text-mist-500">
              Showing all {unflagged.new_events.length} of {unflagged.n_new_events_vs_canonical} new dip(s)
              {unflagged.new_events_truncated > 0 ? ` (${unflagged.new_events_truncated} omitted from the payload before rendering)` : ""}.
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
          {` Single-transit dips sent to the pixel-event check: ${unflagged.n_new_single_dips_pixel_checked ?? 0}.`}
        </p>
      </div>

      <div className="mt-6 panel rounded-2xl p-5 sm:p-6" data-testid="secondlook-common-mode-maps">
        <div className="max-w-3xl">
          <p className="text-[11px] font-medium uppercase tracking-[0.16em] text-mist-500">
            Cross-star common-mode maps
          </p>
          <h3 className="mt-1 font-display text-2xl text-mist-50">
            {payload.common_mode_maps.length} dip{payload.common_mode_maps.length === 1 ? "" : "s"} checked against every
            shallow star in the same sector
          </h3>
          <p className="mt-2 text-xs leading-relaxed text-mist-300">
            For each of the 10 new lower-threshold dips and the 2 excluded similar dips, the map lists every
            non-known star in the same sector with a shallow event (depth under 2%, local SNR at least 5)
            within ±0.5 days. Each marker is one star, positioned by its time offset from the target dip; orange
            marks the target dip. A dip is common mode when at least 3 stars coincide. The mapped star count is
            compared with the reported coincidence count on every card. These maps show shared systematics; no
            dip here is a planet confirmation.
          </p>
          <p className="mt-1 text-[11px] text-mist-500" data-testid="secondlook-common-mode-summary">
            Maps: {payload.common_mode_maps.length} · star-count mismatches:{" "}
            {payload.common_mode_maps.filter((m) => !m.matches_n_coincident).length}
          </p>
        </div>
        <div className="mt-4 grid gap-4 lg:grid-cols-2">
          {payload.common_mode_maps.map((map) => (
            <CommonModeMapCard key={map.key} map={map} />
          ))}
        </div>
        {payload.common_mode_maps.length === 0 ? (
          <p className="mt-3 text-xs text-mist-400">No cross-star common-mode maps were produced for this run.</p>
        ) : null}
      </div>
    </section>
  );
}
