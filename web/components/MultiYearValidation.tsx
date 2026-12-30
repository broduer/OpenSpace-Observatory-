import type {
  ValidationBlockSummary,
  ValidationMultiYearCompact,
  ValidationRateRow,
} from "@/lib/types";

type MultiYearData = Pick<
  ValidationMultiYearCompact,
  "stars" | "planet" | "binary" | "blend" | "method" | "runtime_s"
>;

const KINDS = [
  {
    key: "planet" as const,
    title: "Multi-year planets",
    blurb:
      "Trapezoidal planets injected into real four-sector multi-year light curves; recovered means labelled planet candidate.",
    metric: "detected" as const,
    metricLabel: "Signal detected",
  },
  {
    key: "binary" as const,
    title: "Binary false positives",
    blurb:
      "Secondary-eclipse, odd/even and V-shaped binaries; recovered means labelled eclipsing-binary candidate.",
    metric: "rejected" as const,
    metricLabel: "Not labelled planet",
  },
  {
    key: "blend" as const,
    title: "Blend false positives",
    blurb:
      "Diluted dips with a depth x 3 px in-transit centroid shift; recovered means labelled blend candidate (light-curve centroid channel). A separate pixel-level difference-image channel is shown next to it.",
    metric: "rejected" as const,
    metricLabel: "Not labelled planet",
  },
];

function pct(rate: number | null | undefined): string {
  // Truncate, never round up.
  return rate == null ? "—" : `${Math.floor(rate * 100)}%`;
}

function sliceLabel(row: ValidationRateRow): string {
  if (row.depth_ppm != null) return `${row.depth_ppm} ppm`;
  if (row.period_bin != null) return row.period_bin;
  if (row.transits_bin != null) return `${row.transits_bin} transits`;
  if (row.subtype != null) {
    return row.subtype === "secondary_eclipse"
      ? "secondary eclipse"
      : row.subtype === "odd_even"
        ? "odd/even"
        : row.subtype === "v_shape"
          ? "V-shape"
          : row.subtype;
  }
  return "—";
}

function RateRows({ rows, compact = false }: { rows: ValidationRateRow[]; compact?: boolean }) {
  if (compact) {
    return (
      <dl className="mt-2 space-y-1.5">
        {rows.map((row) => (
          <div key={sliceLabel(row)} className="flex items-center justify-between gap-2 text-xs">
            <dt className="tnum text-mist-400">{sliceLabel(row)}</dt>
            <dd className="tnum whitespace-nowrap text-mist-200">
              {row.recovered}/{row.n} <span className="text-mist-500">({pct(row.rate)})</span>
            </dd>
          </div>
        ))}
      </dl>
    );
  }
  return (
    <table className="w-full border-collapse text-left text-[10px] sm:text-xs">
      <thead>
        <tr className="text-[10px] text-mist-400 sm:text-[11px]">
          <th scope="col" className="py-1.5 pr-1 font-semibold sm:pr-2">Slice</th>
          <th scope="col" className="hidden px-1 py-1.5 text-right font-semibold sm:table-cell sm:px-2">n</th>
          <th scope="col" className="px-1 py-1.5 text-right font-semibold sm:px-2">Recovered</th>
          <th scope="col" className="px-1 py-1.5 text-right font-semibold sm:px-2" title="Not labelled planet candidate">Not planet</th>
          <th scope="col" className="py-1.5 pl-1 text-right font-semibold sm:pl-2">Detected</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((row) => {
          const notPlanet = row.not_planet_candidate ?? row.rejected;
          const notPlanetRate = row.not_planet_candidate_rate ?? row.rejection_rate;
          return (
            <tr key={sliceLabel(row)} className="border-t hairline">
              <td className="break-words py-2 pr-1 text-mist-200 sm:pr-2">{sliceLabel(row)}</td>
              <td className="tnum hidden px-1 py-2 text-right text-mist-400 sm:table-cell sm:px-2">{row.n}</td>
              <td className="tnum px-1 py-2 text-right align-top text-mist-100 sm:px-2">
                <span className="whitespace-nowrap">{row.recovered}/{row.n}</span>
                <span className="block text-[10px] text-mist-500 sm:inline sm:pl-1">({pct(row.rate)})</span>
              </td>
              <td className="tnum px-1 py-2 text-right align-top text-mist-200 sm:px-2">
                <span className="whitespace-nowrap">{notPlanet ?? "—"}/{row.n}</span>
                <span className="block text-[10px] text-mist-500 sm:inline sm:pl-1">({pct(notPlanetRate)})</span>
              </td>
              <td className="tnum py-2 pl-1 text-right align-top text-mist-200 sm:pl-2">
                <span className="whitespace-nowrap">{row.detected ?? "—"}/{row.n}</span>
                <span className="block text-[10px] text-mist-500 sm:inline sm:pl-1">({pct(row.detection_rate)})</span>
              </td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

function OverallCard({ block, kind }: { block: ValidationBlockSummary | null | undefined; kind: (typeof KINDS)[number] }) {
  const overall = block?.summary?.overall;
  if (!overall) return null;
  const metricValue = kind.metric === "detected"
    ? overall.detected
    : (overall.not_planet_candidate ?? overall.rejected);
  const metricRate = kind.metric === "detected"
    ? overall.detection_rate
    : (overall.not_planet_candidate_rate ?? overall.rejection_rate);
  return (
    <div className="rounded-xl border hairline bg-night-950/40 p-4">
      <p className="text-xs text-mist-400">{kind.title}</p>
      <p className="tnum mt-1 font-display text-3xl text-mist-50">
        {overall.recovered} <span className="text-xl text-mist-400">of {overall.n}</span>
      </p>
      <p className="tnum mt-1 text-xs text-mint-300">{pct(overall.rate)} recovered</p>
      <p className="tnum mt-2 border-t hairline pt-2 text-[11px] leading-relaxed text-mist-400">
        {kind.metricLabel}: {metricValue ?? "—"}/{overall.n} ({pct(metricRate)})
      </p>
      {kind.key === "blend" && block?.pixel_check?.summary?.overall?.n ? (
        <p className="tnum mt-1 text-[11px] leading-relaxed text-mist-300">
          Pixel difference image (Sector {block.pixel_check.sector ?? "—"}, n={block.pixel_check.summary.overall.n}):{" "}
          {block.pixel_check.summary.overall.pixel_recovered}/{block.pixel_check.summary.overall.n} (
          {pct(block.pixel_check.summary.overall.pixel_rate)}) off-target
        </p>
      ) : null}
    </div>
  );
}

function PixelChannelBlock({ pixelCheck }: { pixelCheck: ValidationBlockSummary["pixel_check"] }) {
  if (!pixelCheck) return null;
  const summary = pixelCheck.summary;
  const overall = summary?.overall;
  const status = pixelCheck.status && pixelCheck.status !== "ok" ? pixelCheck.status : null;
  const errors = pixelCheck.errors ?? [];
  if (!overall || !overall.n) {
    return (
      <div className="mt-3 min-w-0 border-t hairline pt-3">
        <h4 className="text-[11px] font-semibold uppercase tracking-wide text-mist-400">
          Pixel-level difference-image channel
        </h4>
        <p className="mt-1 text-[11px] leading-relaxed text-mist-400">
          Pixel subset not run ({pixelCheck.status ?? "unavailable"}
          {errors.length > 0 ? `: ${errors.join("; ")}` : ""}). Rates are not available.
        </p>
      </div>
    );
  }
  const rows = [overall, ...(summary?.by_depth ?? [])];
  const controls = pixelCheck.controls;
  return (
    <div className="mt-3 min-w-0 border-t hairline pt-3">
      <h4 className="text-[11px] font-semibold uppercase tracking-wide text-mist-400">
        Pixel-level difference-image channel (same cases)
      </h4>
      <p className="mt-1 text-[11px] leading-relaxed text-mist-400">
        {pixelCheck.method ?? "Real TPF pixels with a shifted neighbour PSF."}
      </p>
      {status && (
        <p className="mt-2 rounded-lg border hairline bg-night-950/60 px-3 py-2 text-[11px] leading-relaxed text-coral-300">
          Pixel subset status: {status}
          {pixelCheck.n_cases != null ? ` (${pixelCheck.n_cases} cases)` : ""}
          {errors.length > 0 ? ` · ${errors.join("; ")}` : ""}. Rates cover only the cases with a loaded TPF.
        </p>
      )}
      <div className="mt-2">
        <table className="w-full border-collapse text-left text-[10px] sm:text-xs">
          <thead>
            <tr className="align-bottom text-[10px] text-mist-400 sm:text-[11px]">
              <th scope="col" className="py-1 pr-1 font-semibold sm:pr-2">Slice</th>
              <th scope="col" className="px-1 py-1 text-right font-semibold sm:px-2">Centroid (label)</th>
              <th scope="col" className="py-1 pl-1 text-right font-semibold sm:pl-2">Pixel difference image</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row, idx) => {
              const label = row.depth_ppm != null ? `${row.depth_ppm} ppm` : "All cases";
              return (
                <tr key={`${label}-${idx}`} className={idx === 0 ? "border-t-2 hairline" : "border-t hairline"}>
                  <td className="whitespace-nowrap py-1.5 pr-1 text-mist-200 sm:pr-2">{label}</td>
                  <td className="tnum whitespace-nowrap px-1 py-1.5 text-right text-mist-200 sm:px-2">
                    {row.centroid_recovered}/{row.n} <span className="text-mist-500">({pct(row.centroid_rate)})</span>
                  </td>
                  <td className="tnum whitespace-nowrap py-1.5 pl-1 text-right text-mint-200 sm:pl-2">
                    {row.pixel_recovered}/{row.n} <span className="text-mist-500">({pct(row.pixel_rate)})</span>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {controls?.overall && controls.overall.n > 0 && (
        <p className="tnum mt-2 text-[11px] leading-relaxed text-mist-400">
          <span className="font-semibold text-mist-300">On-target planet controls:</span>{" "}
          {controls.overall.off_target_flags}/{controls.overall.n} flagged off-target (
          {pct(controls.overall.off_target_rate)}); {controls.overall.detected}/{controls.overall.n} detected at pixel
          level ({pct(controls.overall.detection_rate)}).
        </p>
      )}
      <p className="mt-1 text-[11px] leading-relaxed text-mist-500">
        Percentages are truncated, never rounded up. One real TPF sector per star (Sector {pixelCheck.sector ?? "—"}),
        with a shifted target PSF added to real pixels as the neighbour (no extra neighbour photon noise); this is a
        validation subset, not the candidate pixel screen, and it does not confirm any candidate.
      </p>
    </div>
  );
}

function DetailBlock({ block, kind }: { block: ValidationBlockSummary | null | undefined; kind: (typeof KINDS)[number] }) {
  const summary = block?.summary;
  if (!summary) return null;
  const overall = summary.overall;
  const labelEntries = Object.entries(overall.label_counts ?? {});
  return (
    <section className="min-w-0 rounded-xl border hairline bg-night-950/30 p-4 sm:p-5" aria-label={kind.title}>
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h3 className="font-display text-xl text-mist-50">{kind.title}</h3>
        <p className="tnum text-xs text-mist-300">
          <span className="font-semibold text-mint-300">{pct(overall.rate)}</span> recovered ({overall.recovered}/{overall.n})
        </p>
      </div>
      <p className="mt-1.5 text-xs leading-relaxed text-mist-400">{block?.method ?? kind.blurb}</p>
      <div className="mt-3 grid gap-4 lg:grid-cols-3">
        <div className="min-w-0">
          <h4 className="text-[11px] font-semibold uppercase tracking-wide text-mist-400">By depth</h4>
          <RateRows rows={summary.by_depth} />
        </div>
        <div className="min-w-0">
          <h4 className="text-[11px] font-semibold uppercase tracking-wide text-mist-400">By period</h4>
          <RateRows rows={summary.by_period} />
        </div>
        <div className="min-w-0">
          <h4 className="text-[11px] font-semibold uppercase tracking-wide text-mist-400">By transit count</h4>
          <RateRows rows={summary.by_transits} />
        </div>
      </div>
      {summary.by_subtype && summary.by_subtype.length > 0 && (
        <div className="mt-3 border-t hairline pt-3">
          <h4 className="text-[11px] font-semibold uppercase tracking-wide text-mist-400">By binary channel</h4>
          <RateRows rows={summary.by_subtype} />
        </div>
      )}
      {labelEntries.length > 0 && (
        <p className="mt-3 border-t hairline pt-3 text-[11px] leading-relaxed text-mist-400">
          <span className="font-semibold text-mist-300">Final labels:</span>{" "}
          {labelEntries.map(([label, count]) => `${label} ${count}`).join(" · ")}
        </p>
      )}
      {kind.key === "blend" && <PixelChannelBlock pixelCheck={block?.pixel_check} />}
      {block?.runtime_s != null && (
        <p className="tnum mt-2 text-[11px] text-mist-500">Runtime: {Math.round(block.runtime_s)} s</p>
      )}
    </section>
  );
}

export function MultiYearValidation({ data, compact = false }: { data: MultiYearData; compact?: boolean }) {
  const hasAny = KINDS.some((kind) => data[kind.key]?.summary?.overall?.n);
  if (!hasAny) {
    return (
      <p className="text-sm text-mist-400">
        The multi-year and false-positive injection validation has not been run yet.
      </p>
    );
  }
  const stars = data.stars ?? [];
  return (
    <div className="space-y-4">
      <div className="grid gap-4 sm:grid-cols-3">
        {KINDS.map((kind) => (
          <OverallCard key={kind.key} block={data[kind.key]} kind={kind} />
        ))}
      </div>
      {compact ? (
        <div className="grid gap-4 lg:grid-cols-3">
          {KINDS.map((kind) => {
            const summary = data[kind.key]?.summary;
            if (!summary) return null;
            return (
              <div key={kind.key} className="rounded-xl border hairline bg-night-950/30 p-4">
                <h3 className="font-display text-lg text-mist-50">{kind.title}</h3>
                <p className="mt-1 text-[11px] leading-relaxed text-mist-500">{kind.blurb}</p>
                <p className="mt-3 text-[11px] font-semibold uppercase tracking-wide text-mist-400">By depth</p>
                <RateRows rows={summary.by_depth} compact />
                <p className="mt-3 text-[11px] font-semibold uppercase tracking-wide text-mist-400">By period</p>
                <RateRows rows={summary.by_period} compact />
                <p className="mt-3 text-[11px] font-semibold uppercase tracking-wide text-mist-400">By transit count</p>
                <RateRows rows={summary.by_transits} compact />
              </div>
            );
          })}
        </div>
      ) : (
        <>
          <p className="rounded-xl border hairline bg-night-950/30 px-4 py-3 text-[11px] leading-relaxed text-mist-400">
            All multi-year cases are vetted and classified at the known injected ephemeris. Blind period
            discovery is covered by the single-sector injection test; extended-baseline period refinement is
            not tested here.
          </p>
          <div className="space-y-4">
            {KINDS.map((kind) => (
              <DetailBlock key={kind.key} block={data[kind.key]} kind={kind} />
            ))}
          </div>
        </>
      )}
      {!compact && stars.length > 0 && (
        <p className="text-[11px] leading-relaxed text-mist-500">
          Multi-year test stars:{" "}
          {stars.map((s) => `${s.id} (TIC ${s.tic}, ${s.n_sectors ?? s.sectors?.length ?? 0} sectors, ${s.baseline_years ?? "—"} yr)`).join("; ")}.
          {data.method ? ` ${data.method}` : ""}
          {data.runtime_s != null ? ` Runtime: ${Math.round(data.runtime_s)} s.` : ""}
        </p>
      )}
      {compact && (
        <p className="text-[11px] leading-relaxed text-mist-500">
          Rates by depth, period and covered-transit count for planets, binaries and blends injected into real
          multi-year light curves. Signals are vetted and classified at the known injected ephemeris; blind
          period discovery is covered by the single-sector test and extended-baseline period refinement is not
          tested here. The blend card also shows the pixel-level difference-image subset on real TPF pixels (one
          sector per star), with the old centroid rate kept next to it. Full tables on the Methods page show the
          not-labelled-planet and detected rates for every slice, plus the final label mixes and the limits
          (also at /methods#limits).
        </p>
      )}
    </div>
  );
}
