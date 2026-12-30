import type {
  ValidationBinaryDiagnostics,
  ValidationBlindDiscovery,
  ValidationBlockSummary,
  ValidationMultiYearCompact,
  ValidationRateRow,
} from "@/lib/types";

type MultiYearData = Pick<
  ValidationMultiYearCompact,
  "stars" | "planet" | "binary" | "blend" | "method" | "runtime_s" | "blind_discovery" | "binary_diagnostics"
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

function num(value: number | null | undefined, digits = 2): string {
  return value == null ? "—" : Number(value).toFixed(digits);
}

function signed(value: number | null | undefined, digits = 1): string {
  if (value == null) return "—";
  const fixed = Number(value).toFixed(digits);
  return Number(value) > 0 ? `+${fixed}` : fixed;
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
  const noisy = block?.pixel_check?.noisy_check?.summary?.overall;
  const nullCal = block?.pixel_check?.calibration?.null;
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
      {kind.key === "blend" && noisy?.n ? (
        <p className="tnum mt-1 text-[11px] leading-relaxed text-mist-300">
          Noisy shot-noise repeat: {noisy.pixel_recovered}/{noisy.n} ({pct(noisy.pixel_rate)}) off-target; null
          calibration {nullCal?.off_target_flags ?? "—"}/{nullCal?.n ?? "—"} flagged.
        </p>
      ) : null}
    </div>
  );
}

function BlindDiscoveryBlock({ blind }: { blind?: ValidationBlindDiscovery | null }) {
  const overall = blind?.summary?.overall;
  if (!blind || !overall?.n) return null;
  const rows = [overall, ...(blind.summary?.by_period ?? [])];
  return (
    <div className="mt-4 min-w-0 border-t hairline pt-3">
      <h4 className="text-[11px] font-semibold uppercase tracking-wide text-mist-400">
        Blind period discovery subset
      </h4>
      <p className="mt-1 text-[11px] leading-relaxed text-mist-400">
        {blind.method ?? "Blind BLS search on a subset of multi-year planet injections."}
      </p>
      <div className="mt-2">
        <table className="w-full border-collapse text-left text-[10px] sm:text-xs">
          <thead>
            <tr className="align-bottom text-[10px] text-mist-400 sm:text-[11px]">
              <th scope="col" className="py-1 pr-1 font-semibold sm:pr-2">Slice</th>
              <th scope="col" className="px-1 py-1 text-right font-semibold sm:px-2">Known ephemeris</th>
              <th scope="col" className="py-1 pl-1 text-right font-semibold sm:pl-2">Blind period ≤2%</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row, idx) => (
              <tr key={`${row.period_bin ?? "all"}-${idx}`} className={idx === 0 ? "border-t-2 hairline" : "border-t hairline"}>
                <td className="whitespace-nowrap py-1.5 pr-1 text-mist-200 sm:pr-2">{row.period_bin ?? "All cases"}</td>
                <td className="tnum whitespace-nowrap px-1 py-1.5 text-right text-mist-200 sm:px-2">
                  {row.known_ephemeris_recovered}/{row.n}{" "}
                  <span className="text-mist-500">({pct(row.known_ephemeris_rate)})</span>
                </td>
                <td className="tnum whitespace-nowrap py-1.5 pl-1 text-right text-mint-200 sm:pl-2">
                  {row.blind_period_recovered}/{row.n}{" "}
                  <span className="text-mist-500">({pct(row.blind_period_rate)})</span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="tnum mt-2 text-[11px] leading-relaxed text-mist-500">
        Count: {blind.n_cases}; stars: {blind.n_stars}; depth: {(blind.depths_ppm ?? []).join(", ")} ppm.
        The known-ephemeris column is label recovery for the same {overall.n} cases; the full 48-case
        known-ephemeris rate is in the planet header above.{" "}
        {blind.excluded_period_bins?.length ? `Excluded bins: ${blind.excluded_period_bins.join(", ")}.` : ""}{" "}
        This subset checks period recovery only; labels are not rerun.
      </p>
    </div>
  );
}

function BinaryDiagnosticsBlock({ diagnostics }: { diagnostics?: ValidationBinaryDiagnostics | null }) {
  if (!diagnostics?.odd_even || !diagnostics.v_shape) return null;
  const pairs = [
    { key: "odd_even", name: "Odd/even", row: diagnostics.odd_even },
    { key: "v_shape", name: "V-shape", row: diagnostics.v_shape },
  ];
  return (
    <div className="mt-4 min-w-0 border-t hairline pt-3">
      <h4 className="text-[11px] font-semibold uppercase tracking-wide text-mist-400">
        Binary diagnostic replay (rules unchanged)
      </h4>
      <p className="mt-1 text-[11px] leading-relaxed text-mist-400">
        {diagnostics.method ?? "Diagnostic replay on measured binary and planet cases; labels are unchanged."}
      </p>
      <p className="mt-1 text-[11px] leading-relaxed text-mist-500">
        Odd/even condition: {diagnostics.odd_even.condition}. V-shape condition: {diagnostics.v_shape.condition}.
      </p>
      <div className="mt-2">
        <table className="w-full border-collapse text-left text-[10px] sm:text-xs">
          <thead>
            <tr className="align-bottom text-[10px] text-mist-400 sm:text-[11px]">
              <th scope="col" className="py-1 pr-1 font-semibold sm:pr-2">Slice</th>
              <th scope="col" className="px-1 py-1 text-right font-semibold sm:px-2">Current → diagnostic</th>
              <th scope="col" className="py-1 pl-1 text-right font-semibold sm:pl-2">Controls flagged</th>
            </tr>
          </thead>
          <tbody>
            {pairs.flatMap(({ key, name, row }) => [
              <tr key={`${key}-all`} className="border-t-2 hairline">
                <td className="py-1.5 pr-1 text-mist-200 sm:pr-2">{name} · all</td>
                <td className="tnum px-1 py-1.5 text-right align-top text-mist-100 sm:px-2">
                  <span className="block whitespace-nowrap">{row.current_recovered}/{row.n} → {row.diagnostic_flagged}/{row.n}</span>
                  <span className="block text-[10px] text-mist-500">({pct(row.current_rate)}) → ({pct(row.diagnostic_rate)})</span>
                </td>
                <td className="tnum py-1.5 pl-1 text-right align-top text-mist-200 sm:pl-2">
                  <span className="block whitespace-nowrap">{row.controls.total_flags}/{row.controls.total_n}</span>
                  <span className="block text-[10px] text-mist-500">({pct(row.controls.total_n ? row.controls.total_flags / row.controls.total_n : null)})</span>
                </td>
              </tr>,
              ...row.by_depth.map((d) => (
                <tr key={`${key}-${d.depth_ppm}`} className="border-t hairline">
                  <td className="py-1.5 pr-1 text-mist-300 sm:pr-2">{name} · {d.depth_ppm} ppm</td>
                  <td className="tnum px-1 py-1.5 text-right align-top text-mist-200 sm:px-2">
                    <span className="block whitespace-nowrap">{d.current_recovered}/{d.n} → {d.diagnostic_flagged}/{d.n}</span>
                    <span className="block text-[10px] text-mist-500">({pct(d.n ? d.current_recovered / d.n : null)}) → ({pct(d.n ? d.diagnostic_flagged / d.n : null)})</span>
                  </td>
                  <td className="tnum py-1.5 pl-1 text-right align-top text-mist-500 sm:pl-2">—</td>
                </tr>
              )),
            ])}
          </tbody>
        </table>
      </div>
      <p className="tnum mt-2 text-[11px] leading-relaxed text-mist-500">
        Current = published eclipsing-binary labels. Diagnostic = replay of the alternate condition above; rules
        and labels did not change. Controls = the other binary injections plus the 48 planet injections. For
        odd/even: {diagnostics.odd_even.controls.other_binary_flags}/{diagnostics.odd_even.controls.other_binary_n}{" "}
        other binary and {diagnostics.odd_even.controls.planet_flags}/{diagnostics.odd_even.controls.planet_n}{" "}
        planet injections flagged; for V-shape: {diagnostics.v_shape.controls.other_binary_flags}/{diagnostics.v_shape.controls.other_binary_n}{" "}
        other binary and {diagnostics.v_shape.controls.planet_flags}/{diagnostics.v_shape.controls.planet_n}{" "}
        planet injections flagged. Percentages are truncated.
      </p>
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
  const noisyCheck = pixelCheck.noisy_check;
  const noisyOverall = noisyCheck?.summary?.overall;
  const noisyControls = noisyCheck?.controls?.overall;
  const calibration = pixelCheck.calibration;
  const offsetStats = calibration?.offset_snr;
  const nullCal = calibration?.null;
  const offsetRows = offsetStats ? [
    { label: "Off-target ideal", stats: offsetStats.off_target_idealized },
    { label: "Off-target noisy", stats: offsetStats.off_target_noisy },
    { label: "On-target ideal", stats: offsetStats.on_target_idealized },
    { label: "On-target noisy", stats: offsetStats.on_target_noisy },
  ] : [];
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
      {noisyCheck && (
        <div className="mt-4 min-w-0 border-t hairline pt-3">
          <h4 className="text-[11px] font-semibold uppercase tracking-wide text-mist-400">
            Noisy shot-noise repeat (same cases)
          </h4>
          <p className="mt-1 text-[11px] leading-relaxed text-mist-400">
            {noisyCheck.method ?? "Same blend cases with shot noise added to the injected component."}
          </p>
          {noisyCheck.status && noisyCheck.status !== "ok" && (
            <p className="mt-2 rounded-lg border hairline bg-night-950/60 px-3 py-2 text-[11px] leading-relaxed text-coral-300">
              Noisy repeat status: {noisyCheck.status}
              {noisyCheck.errors?.length ? ` · ${noisyCheck.errors.join("; ")}` : ""}. Noisy rates cover only cases with a loaded TPF.
            </p>
          )}
          {noisyOverall?.n ? (
            <>
              <div className="mt-2">
                <table className="w-full border-collapse text-left text-[10px] sm:text-xs">
                  <thead>
                    <tr className="align-bottom text-[10px] text-mist-400 sm:text-[11px]">
                      <th scope="col" className="py-1 pr-1 font-semibold sm:pr-2">Slice</th>
                      <th scope="col" className="px-1 py-1 text-right font-semibold sm:px-2">Idealized</th>
                      <th scope="col" className="py-1 pl-1 text-right font-semibold sm:pl-2">Noisy shot noise</th>
                    </tr>
                  </thead>
                  <tbody>
                    {[
                      { label: "All cases", ideal: summary.overall, noisy: noisyOverall },
                      ...(noisyCheck.summary?.by_depth ?? []).map((nrow) => ({
                        label: `${nrow.depth_ppm} ppm`,
                        ideal: (summary.by_depth ?? []).find((r) => r.depth_ppm === nrow.depth_ppm),
                        noisy: nrow,
                      })),
                    ].map((row, idx) => (
                      <tr key={`${row.label}-${idx}`} className={idx === 0 ? "border-t-2 hairline" : "border-t hairline"}>
                        <td className="whitespace-nowrap py-1.5 pr-1 text-mist-200 sm:pr-2">{row.label}</td>
                        <td className="tnum whitespace-nowrap px-1 py-1.5 text-right text-mist-200 sm:px-2">
                          {row.ideal ? `${row.ideal.pixel_recovered}/${row.ideal.n} (${pct(row.ideal.pixel_rate)})` : "—"}
                        </td>
                        <td className="tnum whitespace-nowrap py-1.5 pl-1 text-right text-mint-200 sm:pl-2">
                          {row.noisy.pixel_recovered}/{row.noisy.n} ({pct(row.noisy.pixel_rate)})
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              {noisyControls?.n ? (
                <p className="tnum mt-2 text-[11px] leading-relaxed text-mist-400">
                  <span className="font-semibold text-mist-300">Noisy on-target controls:</span>{" "}
                  {noisyControls.off_target_flags}/{noisyControls.n} flagged off-target (
                  {pct(noisyControls.off_target_rate)}); {noisyControls.detected}/{noisyControls.n} detected at pixel
                  level ({pct(noisyControls.detection_rate)}). Max offset {num(noisyControls.offset_px_max)} px; min
                  depth SNR {num(noisyControls.depth_snr_min, 1)}.
                </p>
              ) : null}
            </>
          ) : null}
        </div>
      )}
      {calibration && (
        <div className="mt-4 min-w-0 border-t hairline pt-3">
          <h4 className="text-[11px] font-semibold uppercase tracking-wide text-mist-400">
            Offset-SNR and null calibration
          </h4>
          <p className="mt-1 text-[11px] leading-relaxed text-mist-400">
            {calibration.method ?? "Offset-SNR and null checks on the pixel channel."}
          </p>
          {offsetRows.length > 0 && (
            <div className="mt-2">
              <table className="w-full border-collapse text-left text-[10px] sm:text-xs">
                <thead>
                  <tr className="align-bottom text-[10px] text-mist-400 sm:text-[11px]">
                    <th scope="col" className="py-1 pr-1 font-semibold sm:pr-2">Slice</th>
                    <th scope="col" className="px-1 py-1 text-right font-semibold sm:px-2">Offset</th>
                    <th scope="col" className="px-1 py-1 text-right font-semibold sm:px-2">Offset SNR</th>
                    <th scope="col" className="py-1 pl-1 text-right font-semibold sm:pl-2">Pull ≤2σ</th>
                  </tr>
                </thead>
                <tbody>
                  {offsetRows.map(({ label, stats }) => (
                    <tr key={label} className="border-t hairline">
                      <td className="whitespace-nowrap py-1.5 pr-1 text-mist-200 sm:pr-2">{label}</td>
                      <td className="tnum whitespace-nowrap px-1 py-1.5 text-right text-mist-200 sm:px-2">{num(stats.offset_px_median, 3)} px</td>
                      <td className="tnum whitespace-nowrap px-1 py-1.5 text-right text-mist-200 sm:px-2">{num(stats.offset_snr_median, 0)}</td>
                      <td className="tnum whitespace-nowrap py-1.5 pl-1 text-right text-mist-300 sm:pl-2">
                        {stats.pull_within_2sigma}/{stats.n} ({pct(stats.pull_within_2sigma_rate)})
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {offsetStats?.off_target_idealized && (
            <p className="tnum mt-2 text-[11px] leading-relaxed text-mist-500">
              Pull = (measured offset - nominal offset) / offset_err_px; nominal is {" "}
              {num(offsetStats.off_target_idealized.nominal_offset_px)} px off-target and 0 px on-target. Median
              off-target bias {signed(offsetStats.off_target_idealized.offset_bias_px, 4)} px; median formal error{" "}
              {num(offsetStats.off_target_idealized.offset_err_px_median, 3)} px; pull within 2σ is {" "}
              {offsetStats.off_target_idealized.pull_within_2sigma}/{offsetStats.off_target_idealized.n}{" "}
              ({pct(offsetStats.off_target_idealized.pull_within_2sigma_rate)}) for idealized and{" "}
              {offsetStats.off_target_noisy.pull_within_2sigma}/{offsetStats.off_target_noisy.n}{" "}
              ({pct(offsetStats.off_target_noisy.pull_within_2sigma_rate)}) for noisy off-target cases. High offset
              SNR is a noise-scale significance, not an absolute error calibration.
            </p>
          )}
          {nullCal && (
            <p className="tnum mt-2 text-[11px] leading-relaxed text-mist-400">
              <span className="font-semibold text-mist-300">Null (no injection, {nullCal.n} fixed ephemerides):</span>{" "}
              {nullCal.off_target_flags}/{nullCal.n} flagged off-target ({pct(nullCal.off_target_rate)}); |depth SNR| ≥ 3
              for {nullCal.abs_depth_snr_ge_3}/{nullCal.n}; depth SNR {signed(nullCal.depth_snr_min)} to{" "}
              {signed(nullCal.depth_snr_max)}, median {signed(nullCal.depth_snr_median)}; offset SNR median{" "}
              {num(nullCal.offset_snr_median, 1)}, max {num(nullCal.offset_snr_max, 1)}.
            </p>
          )}
          {calibration.caveat ? (
            <p className="mt-1 text-[11px] leading-relaxed text-mist-500">{calibration.caveat}</p>
          ) : null}
        </div>
      )}
      <p className="mt-2 text-[11px] leading-relaxed text-mist-500">
        Percentages are truncated, never rounded up. One real TPF sector per star (Sector {pixelCheck.sector ?? "—"}),
        with a shifted target PSF added to real pixels as the neighbour; the idealized channel adds no extra neighbour
        photon noise and the noisy repeat adds shot noise only to the injected component. Formal pixel variances
        ignore pixel covariance; the null check covers fixed ephemerides only and does not measure a period-search
        false-alarm rate. This is a validation subset, not the candidate pixel screen, and it does not confirm any
        candidate.
      </p>
    </div>
  );
}

function DetailBlock({
  block, kind, blind, diagnostics,
}: {
  block: ValidationBlockSummary | null | undefined;
  kind: (typeof KINDS)[number];
  blind?: ValidationBlindDiscovery | null;
  diagnostics?: ValidationBinaryDiagnostics | null;
}) {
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
      {kind.key === "planet" && <BlindDiscoveryBlock blind={blind} />}
      {kind.key === "binary" && <BinaryDiagnosticsBlock diagnostics={diagnostics} />}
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
  const blindOverall = data.blind_discovery?.summary?.overall;
  const diag = data.binary_diagnostics;
  return (
    <div className="space-y-4">
      <div className="grid gap-4 sm:grid-cols-3">
        {KINDS.map((kind) => (
          <OverallCard key={kind.key} block={data[kind.key]} kind={kind} />
        ))}
      </div>
      {compact ? (
        <>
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
          {(blindOverall?.n || diag?.odd_even) && (
            <div className="rounded-xl border hairline bg-night-950/30 p-4 text-[11px] leading-relaxed text-mist-400">
              {blindOverall?.n ? (
                <p className="tnum">
                  <span className="font-semibold text-mist-300">
                    Blind period subset (n={blindOverall.n}, {(data.blind_discovery?.depths_ppm ?? []).join(", ")} ppm):
                  </span>{" "}
                  {blindOverall.blind_period_recovered}/{blindOverall.n} ({pct(blindOverall.blind_period_rate)}) within
                  2%, next to known-ephemeris {blindOverall.known_ephemeris_recovered}/{blindOverall.n}{" "}
                  ({pct(blindOverall.known_ephemeris_rate)}) on the same cases. Excluded bins:{" "}
                  {(data.blind_discovery?.excluded_period_bins ?? []).join(", ")}; labels not rerun.
                </p>
              ) : null}
              {diag?.odd_even && diag?.v_shape ? (
                <p className="tnum mt-1.5">
                  <span className="font-semibold text-mist-300">Binary diagnostic replay (rules unchanged):</span>{" "}
                  odd/even {diag.odd_even.diagnostic_flagged}/{diag.odd_even.n} vs{" "}
                  {diag.odd_even.current_recovered}/{diag.odd_even.n} current; V-shape{" "}
                  {diag.v_shape.diagnostic_flagged}/{diag.v_shape.n} vs {diag.v_shape.current_recovered}/{diag.v_shape.n}{" "}
                  current; controls {diag.odd_even.controls.total_flags}/{diag.odd_even.controls.total_n} and{" "}
                  {diag.v_shape.controls.total_flags}/{diag.v_shape.controls.total_n} with labels unchanged.
                </p>
              ) : null}
            </div>
          )}
        </>
      ) : (
        <>
          <p className="rounded-xl border hairline bg-night-950/30 px-4 py-3 text-[11px] leading-relaxed text-mist-400">
            All 256 main multi-year cases are vetted and classified at the known injected ephemeris. A separate
            12-case subset (600 ppm, 3-20 d bins) checks blind period discovery with 54-day BLS plus multi-year
            local refinement; the 20-40 d bin and a full multi-year global BLS search are not tested, and labels
            are not rerun in that subset.
          </p>
          <div className="space-y-4">
            {KINDS.map((kind) => (
              <DetailBlock
                key={kind.key}
                block={data[kind.key]}
                kind={kind}
                blind={data.blind_discovery}
                diagnostics={data.binary_diagnostics}
              />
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
          multi-year light curves. Main cases are vetted and classified at the known injected ephemeris; a
          limited blind subset (12 cases, 600 ppm, 3-20 d bins) reruns period discovery, and the 20-40 d bin is
          not covered. The blend card also shows the pixel-level difference-image subset on real TPF pixels, its
          noisy shot-noise repeat and offset-SNR/null calibration, with the old centroid rate kept next to it.
          Binary diagnostics replay alternate odd/even and V-shape conditions without changing rules. Full
          tables on the Methods page show the not-labelled-planet and detected rates for every slice, the
          label mixes and the limits (also at /methods#limits).
        </p>
      )}
    </div>
  );
}
