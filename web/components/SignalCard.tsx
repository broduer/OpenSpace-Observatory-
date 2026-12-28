import Link from "next/link";
import type { Candidate } from "@/lib/types";
import { fmtNum, fmtPeriod, fmtPpm, labelMeta, confidenceMeta } from "@/lib/format";
import { niceDomain, niceTicks, quantile, tickLabel } from "@/lib/plot";

const W = 560;
const H = 250;
const M = { top: 18, right: 14, bottom: 36, left: 58 };
const PW = W - M.left - M.right;
const PH = H - M.top - M.bottom;

export function SignalCard({ candidate }: { candidate: Candidate }) {
  const meta = labelMeta(candidate.label);
  const conf = confidenceMeta(candidate.confidence);
  const lc = candidate.lightcurve;
  const period = candidate.signal.period_days ?? 0;
  // Never show more than 0.45 of an orbit on each side of mid-transit.
  const zoomHalfH = lc ? Math.min(lc.zoom_half_days, 0.45 * period) * 24 : 24;

  if (!lc || !period) {
    return (
      <div className="panel rounded-2xl p-6">
        <p className="text-sm text-mist-400">This target has no folded light curve to show here.</p>
      </div>
    );
  }

  const scatZoom: Array<{ x: number; y: number }> = [];
  for (let i = 0; i < lc.scatter_phase.length; i += 1) {
    const x = lc.scatter_phase[i] * period * 24;
    if (Math.abs(x) <= zoomHalfH) scatZoom.push({ x, y: lc.scatter_ppm[i] });
  }
  const zoomBins: Array<{ x: number; y: number; err: number }> = [];
  for (let i = 0; i < lc.bins_zoom.phase.length; i += 1) {
    const x = lc.bins_zoom.phase[i] * period * 24;
    if (Math.abs(x) <= zoomHalfH) {
      zoomBins.push({ x, y: lc.bins_zoom.ppm[i], err: lc.bins_zoom.err_ppm[i] || 0 });
    }
  }
  zoomBins.sort((a, b) => a.x - b.x);

  const ys = [...scatZoom.map((p) => p.y), ...zoomBins.map((b) => b.y), 0];
  const lo = Math.min(quantile(ys, 0.01), ...zoomBins.map((b) => b.y - b.err));
  const hi = Math.max(quantile(ys, 0.99), ...zoomBins.map((b) => b.y + b.err), 0);
  const [y0, y1] = niceDomain(lo, hi, 0.14);
  const sx = (x: number) => M.left + ((x + zoomHalfH) / (2 * zoomHalfH)) * PW;
  const sy = (y: number) => M.top + ((y1 - y) / (y1 - y0)) * PH;
  // Break the binned line where phase bins are missing (for example across a data
  // gap) instead of drawing a misleading flat segment.
  const binStep = zoomBins.length > 1 ? (zoomBins[zoomBins.length - 1].x - zoomBins[0].x) / (zoomBins.length - 1) : 0;
  const maxGap = binStep * 4;
  const path = zoomBins
    .map((b, i) => {
      const cmd = i === 0 || b.x - zoomBins[i - 1].x > maxGap ? "M" : "L";
      return `${cmd}${sx(b.x).toFixed(2)},${sy(b.y).toFixed(2)}`;
    })
    .join(" ");
  const yTicks = niceTicks(y0, y1, 4);
  const xTicks = niceTicks(-zoomHalfH, zoomHalfH, 5);
  const durH = candidate.signal.duration_hours ?? 0;

  return (
    <div className="panel overflow-hidden rounded-2xl">
      <div className="flex items-start justify-between gap-3 px-5 pt-5 sm:px-6">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <span
              className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-[11px] font-semibold ${meta.chip}`}
            >
              <span className={`h-1.5 w-1.5 rounded-full ${meta.dot}`} aria-hidden="true" />
              {meta.name}
            </span>
            <span className={`text-[11px] font-semibold ${conf.className}`}>{conf.label}</span>
          </div>
          <p className="mt-2 font-display text-[1.7rem] leading-none text-mist-50">
            {candidate.id} <span className="text-mist-400">around TIC {candidate.tic}</span>
          </p>
        </div>
      </div>

      <figure className="mt-2 px-2 pb-1 sm:px-3">
        <svg
          viewBox={`0 0 ${W} ${H}`}
          className="block h-auto w-full"
          role="img"
          aria-label={`Phase-folded light curve of ${candidate.id} zoomed on the transit. Depth ${fmtPpm(candidate.signal.depth_ppm)}.`}
        >
          <rect
            x={M.left}
            y={M.top}
            width={PW}
            height={PH}
            fill="#081428"
            fillOpacity={0.55}
            stroke="rgba(185,198,221,0.14)"
          />
          {durH > 0 && Math.abs(durH / 2) < zoomHalfH && (
            <rect
              x={sx(-durH / 2)}
              y={M.top}
              width={sx(durH / 2) - sx(-durH / 2)}
              height={PH}
              fill="#FFB454"
              opacity={0.055}
            />
          )}
          {yTicks.map((v) => (
            <g key={`y-${v}`}>
              <line
                x1={M.left}
                y1={sy(v)}
                x2={M.left + PW}
                y2={sy(v)}
                stroke={v === 0 ? "rgba(238,243,251,0.3)" : "rgba(185,198,221,0.08)"}
                strokeDasharray={v === 0 ? "4 4" : undefined}
              />
              <text x={M.left - 8} y={sy(v) + 3.5} textAnchor="end" fontSize={10.5} fill="#96A6C4">
                {tickLabel(v)}
              </text>
            </g>
          ))}
          {xTicks.map((v) => (
            <g key={`x-${v}`}>
              <line
                x1={sx(v)}
                y1={M.top}
                x2={sx(v)}
                y2={M.top + PH}
                stroke="rgba(185,198,221,0.07)"
              />
              <text x={sx(v)} y={M.top + PH + 16} textAnchor="middle" fontSize={10.5} fill="#96A6C4">
                {`${tickLabel(v)} h`}
              </text>
            </g>
          ))}
          <text x={M.left} y={M.top - 5} fontSize={10} fill="#7F90AE">
            Flux change (ppm)
          </text>
          <text x={M.left + PW} y={H - 4} textAnchor="end" fontSize={10} fill="#7F90AE">
            Hours from mid-transit
          </text>

          {scatZoom.map((p, i) => (
            <circle key={`p-${i}`} cx={sx(p.x)} cy={sy(p.y)} r={1.5} fill="#B9C6DD" opacity={0.32} />
          ))}

          {zoomBins.map((b, i) => (
            <g key={`b-${i}`}>
              {b.err > 0 && (
                <line
                  x1={sx(b.x)}
                  y1={sy(b.y - b.err)}
                  x2={sx(b.x)}
                  y2={sy(b.y + b.err)}
                  stroke="#FFD08A"
                  strokeWidth={1}
                  opacity={0.6}
                />
              )}
              <circle cx={sx(b.x)} cy={sy(b.y)} r={2.3} fill="#FFD08A">
                <title>{`${tickLabel(b.x, 0.5)} h · ${Math.round(b.y)} ± ${Math.round(b.err)} ppm`}</title>
              </circle>
            </g>
          ))}
          <path
            d={path}
            fill="none"
            stroke="#FFB454"
            strokeWidth={2}
            strokeLinejoin="round"
            strokeLinecap="round"
            className="trace-line"
            style={{ ["--trace-len" as string]: "1400" }}
          />
        </svg>
        <figcaption className="px-4 pb-2 text-[11px] leading-relaxed text-mist-500 sm:px-3">
          Phase-folded TESS light curve, zoomed on the transit ({candidate.n_points.toLocaleString("en-US")}{" "}
          measurements over {fmtNum(candidate.baseline_days, 0)} days). Dots: individual cadences. Amber: binned
          medians with error bars. Shaded band: fitted transit duration.
        </figcaption>
      </figure>

      <dl className="grid grid-cols-2 gap-px border-y hairline bg-mist-200/10 sm:grid-cols-4">
        <div className="bg-night-900/80 px-3 py-3">
          <dt className="text-[11px] text-mist-500">Period</dt>
          <dd className="tnum mt-0.5 whitespace-nowrap text-base font-semibold text-mist-50">{fmtPeriod(candidate.signal.period_days)}</dd>
        </div>
        <div className="bg-night-900/80 px-3 py-3">
          <dt className="text-[11px] text-mist-500">Depth</dt>
          <dd className="tnum mt-0.5 whitespace-nowrap text-base font-semibold text-mist-50">{fmtPpm(candidate.signal.depth_ppm)}</dd>
        </div>
        <div className="bg-night-900/80 px-3 py-3">
          <dt className="text-[11px] text-mist-500">BLS SNR</dt>
          <dd className="tnum mt-0.5 whitespace-nowrap text-base font-semibold text-mist-50">{fmtNum(candidate.signal.snr, 1)}</dd>
        </div>
        <div className="bg-night-900/80 px-3 py-3">
          <dt className="text-[11px] text-mist-500">Transits</dt>
          <dd className="tnum mt-0.5 whitespace-nowrap text-base font-semibold text-mist-50">{candidate.signal.n_transits ?? "—"}</dd>
        </div>
      </dl>

      <div className="flex items-center justify-between gap-3 px-5 py-3.5 sm:px-6">
        <Link href={`/candidates/${candidate.id}`} className="link-underline text-sm font-semibold text-mist-100">
          Read the full report
        </Link>
        <span className="text-[11px] text-mist-500">Not a confirmed planet</span>
      </div>
    </div>
  );
}
