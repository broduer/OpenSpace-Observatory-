import type { SecondLookCommonModeMap } from "@/lib/types";
import { fmtNum } from "@/lib/format";

export function CommonModeMapCard({
  map,
  testIdPrefix = "common-mode-map",
}: {
  map: SecondLookCommonModeMap;
  testIdPrefix?: string;
}) {
  const maxAbs = Math.max(12, ...map.stars.map((s) => Math.abs(Number(s.offset_hours) || 0)));
  const label = map.kind === "excluded_similar_dip" ? "Excluded similar dip" : "New lower-threshold dip";
  return (
    <article
      className="min-w-0 rounded-xl border hairline bg-night-950/50 p-4"
      data-testid={`${testIdPrefix}-${map.key}`}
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
