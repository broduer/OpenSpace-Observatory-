"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import type { Candidate } from "@/lib/types";
import { niceDomain, niceTicks, quantile, tickLabel } from "@/lib/plot";

type TabKey = "zoom" | "orbit" | "time";

const W = 820;
const H = 350;
const M = { top: 24, right: 22, bottom: 48, left: 66 };
const PW = W - M.left - M.right;
const PH = H - M.top - M.bottom;

type Scatter = { x: number; y: number };
type Point = { x: number; y: number; err: number };

export function LightCurveChart({ candidate }: { candidate: Candidate }) {
  const lc = candidate.lightcurve;
  const tabs = useMemo<TabKey[]>(() => {
    if (!lc) return [];
    const out: TabKey[] = ["zoom", "orbit"];
    if (lc.time_days.length > 10) out.push("time");
    return out;
  }, [lc]);
  const [tab, setTab] = useState<TabKey>("zoom");
  const scrollRef = useRef<HTMLDivElement | null>(null);
  const wasPanning = useRef(false);
  const [canPan, setCanPan] = useState(false);
  const activeMode: TabKey = tabs.includes(tab) ? tab : "zoom";
  useEffect(() => {
    const el = scrollRef.current;
    if (!el) return;
    const pan = el.scrollWidth > el.clientWidth + 1;
    setCanPan(pan);
    if (pan) {
      // On narrow layouts the chart pans sideways: start centred on the transit
      // for the folded views and at the start for the time series.
      el.scrollLeft = activeMode === "time" ? 0 : (el.scrollWidth - el.clientWidth) / 2;
    }
    wasPanning.current = pan;
    const ro = new ResizeObserver(() => {
      const node = scrollRef.current;
      if (!node) return;
      const over = node.scrollWidth > node.clientWidth + 1;
      // If the layout just became narrower than the chart, bring the transit back into view.
      if (over && !wasPanning.current && activeMode !== "time") {
        node.scrollLeft = (node.scrollWidth - node.clientWidth) / 2;
      }
      wasPanning.current = over;
      setCanPan(over);
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, [tab, activeMode, candidate.id]);

  const chart = useMemo(() => {
    if (!lc || !tabs.length) return null;
    const activeTab = tabs.includes(tab) ? tab : "zoom";
    const P = candidate.signal.period_days ?? 0;
    const durH = candidate.signal.duration_hours ?? 0;

    let xLabel = "Hours from mid-transit";
    let scatter: Scatter[] = [];
    let points: Point[] = [];
    let band: [number, number] | null = null;
    let showZero = false;
    let mode: "transit" | "orbit" | "time" = "transit";

    if (activeTab === "zoom") {
      const half = Math.min(lc.zoom_half_days, 0.45 * (P || lc.zoom_half_days)) * 24;
      mode = "transit";
      xLabel = "Hours from mid-transit";
      for (let i = 0; i < lc.scatter_phase.length; i += 1) {
        const x = lc.scatter_phase[i] * P * 24;
        if (Math.abs(x) <= half) scatter.push({ x, y: lc.scatter_ppm[i] });
      }
      for (let i = 0; i < lc.bins_zoom.phase.length; i += 1) {
        const x = lc.bins_zoom.phase[i] * P * 24;
        if (Math.abs(x) <= half) {
          points.push({ x, y: lc.bins_zoom.ppm[i], err: lc.bins_zoom.err_ppm[i] || 0 });
        }
      }
      points.sort((a, b) => a.x - b.x);
      if (durH > 0) band = [-durH / 2, durH / 2];
    } else if (activeTab === "orbit") {
      mode = "orbit";
      xLabel = "Orbital phase (mid-transit at 0)";
      for (let i = 0; i < lc.scatter_phase.length; i += 1) {
        scatter.push({ x: lc.scatter_phase[i], y: lc.scatter_ppm[i] });
      }
      for (let i = 0; i < lc.bins_full.phase.length; i += 1) {
        points.push({
          x: lc.bins_full.phase[i],
          y: lc.bins_full.ppm[i],
          err: lc.bins_full.err_ppm[i] || 0,
        });
      }
      points.sort((a, b) => a.x - b.x);
      showZero = true;
    } else {
      mode = "time";
      xLabel = "Time since start of light curve (days)";
      for (let i = 0; i < lc.time_days.length; i += 1) {
        points.push({ x: lc.time_days[i], y: lc.time_ppm[i], err: 0 });
      }
      points.sort((a, b) => a.x - b.x);
      showZero = true;
    }

    const xs = points.map((p) => p.x).concat(scatter.map((s) => s.x));
    if (xs.length) {
      const xmin = Math.min(...xs);
      const xmax = Math.max(...xs);
      const allY = points.map((p) => p.y).concat(scatter.map((s) => s.y), [0]);
      const qLo = quantile(allY, 0.01);
      const qHi = quantile(allY, 0.99);
      let lo = Math.min(qLo, ...points.map((p) => p.y - p.err), 0);
      let hi = Math.max(qHi, ...points.map((p) => p.y + p.err), 0);
      if (mode === "transit") {
        // Keep the dip visible: the lowest bin matters more than a few wild cadences.
        const binLo = Math.min(...points.map((p) => p.y - p.err));
        lo = Math.min(binLo, qLo * 0.85, 0);
      }
      const [y0, y1] = niceDomain(lo, hi, 0.12);
      return { activeTab, xLabel, mode, scatter, points, band, showZero, xmin, xmax, y0, y1 };
    }
    return null;
  }, [lc, tabs, tab, candidate.signal.period_days, candidate.signal.duration_hours]);

  if (!lc || !tabs.length || !chart) {
    return (
      <div className="panel rounded-2xl p-6 sm:p-8">
        <h3 className="font-display text-2xl text-mist-50">Light curve</h3>
        <p className="mt-2 max-w-2xl text-sm leading-relaxed text-mist-400">
          This target has no transit-shaped dip to fold, so there is no folded light curve. The variability was
          measured with a Lomb–Scargle periodogram on binned data instead. See the variability numbers and
          flags below.
        </p>
      </div>
    );
  }

  const { xLabel, mode, scatter, points, band, showZero, xmin, xmax, y0, y1 } = chart;
  const sx = (x: number) => M.left + ((x - xmin) / (xmax - xmin || 1)) * PW;
  const sy = (y: number) => M.top + ((y1 - y) / (y1 - y0 || 1)) * PH;
  const xTicks = niceTicks(xmin, xmax, 6);
  const yTicks = niceTicks(y0, y1, 5);
  const accent = mode === "transit" ? "#FFD08A" : "#7ADBE8";
  const lineColor = mode === "transit" ? "#FFB454" : "#7ADBE8";
  // Break the binned line across gaps in phase or time coverage rather than
  // connecting the points on either side with a straight segment.
  const gaps = points.slice(1).map((p, i) => p.x - points[i].x).sort((a, b) => a - b);
  const medianGap = gaps.length ? gaps[Math.floor(gaps.length / 2)] : 0;
  const maxGap = medianGap * 4;
  const buildPath = (pts: Point[]) => {
    let d = "";
    for (let i = 0; i < pts.length; i += 1) {
      const cmd = i === 0 || pts[i].x - pts[i - 1].x > maxGap ? "M" : "L";
      d += `${cmd}${sx(pts[i].x).toFixed(2)},${sy(pts[i].y).toFixed(2)} `;
    }
    return d.trim();
  };
  const path = mode === "transit" ? buildPath(points) : "";
  const linePath = mode !== "transit" ? buildPath(points) : "";
  const bandVisible = band && band[1] - band[0] > (xmax - xmin) * 0.004;
  const xFormatter = (v: number) => {
    if (mode === "transit") return `${tickLabel(v)} h`;
    if (mode === "orbit") return tickLabel(v, 0.1);
    return tickLabel(v, 1);
  };

  const captions: Record<TabKey, string> = {
    zoom: `Zoomed on the transit. Amber dots are binned medians with error bars; pale dots are individual 2-minute measurements. The shaded band marks the fitted duration (${candidate.signal.duration_hours ? candidate.signal.duration_hours.toFixed(2) : "—"} h).`,
    orbit: "The whole orbit, folded on the candidate period. A second dip near phase ±0.5 would suggest an eclipsing binary. Error bars show the uncertainty of each phase bin.",
    time: "Binned 30-minute light curve across both TESS sectors, flattened per sector. This view shows whether the signal is stable over the full baseline and where data gaps fall.",
  };

  return (
    <div className="panel overflow-hidden rounded-2xl">
      <div className="flex flex-wrap items-end justify-between gap-3 px-5 pt-5 sm:px-6">
        <div>
          <h3 className="font-display text-2xl text-mist-50">Light curve</h3>
          <p className="mt-0.5 text-xs text-mist-400">
            {candidate.n_points.toLocaleString("en-US")} clean measurements · {candidate.baseline_days.toFixed(1)} d
            baseline
          </p>
        </div>
        <div
          role="tablist"
          aria-label="Light curve view"
          className="flex max-w-full rounded-full border hairline p-0.5 text-xs"
          onKeyDown={(e) => {
            if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
            e.preventDefault();
            const idx = tabs.indexOf(tab);
            const next = tabs[(idx + (e.key === "ArrowRight" ? 1 : -1) + tabs.length) % tabs.length];
            setTab(next);
            document.getElementById(`lc-tab-${next}`)?.focus();
          }}
        >
          {tabs.map((t) => (
            <button
              key={t}
              type="button"
              role="tab"
              id={`lc-tab-${t}`}
              aria-selected={tab === t}
              aria-controls="lc-panel"
              tabIndex={tab === t ? 0 : -1}
              onClick={() => setTab(t)}
              className={`whitespace-nowrap rounded-full px-2.5 py-2 transition-colors sm:px-3 sm:py-1.5 ${
                tab === t ? "bg-mist-100/12 text-mist-50" : "text-mist-400 hover:text-mist-100"
              }`}
            >
              <span className="sm:hidden">{t === "zoom" ? "Transit" : t === "orbit" ? "Orbit" : "Time"}</span>
              <span className="hidden sm:inline">
                {t === "zoom" ? "Transit zoom" : t === "orbit" ? "Full orbit" : "Time series"}
              </span>
            </button>
          ))}
        </div>
      </div>

      <div
        id="lc-panel"
        ref={scrollRef}
        role="tabpanel"
        aria-labelledby={`lc-tab-${tab === "time" && !tabs.includes("time") ? "zoom" : tab}`}
        className="mt-2 overflow-x-auto px-1 thin-scroll sm:px-2"
      >
        <div className="min-w-[620px]">
          <svg
            viewBox={`0 0 ${W} ${H}`}
            className="block h-auto w-full"
            role="img"
            aria-label={`${candidate.id} light curve: ${captions[tab]}`}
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
            {band && bandVisible && band && (
              <g>
                <rect
                  x={sx(band[0])}
                  y={M.top}
                  width={sx(band[1]) - sx(band[0])}
                  height={PH}
                  fill="#FFB454"
                  opacity={0.06}
                />
                <line
                  x1={sx(band[0])}
                  y1={M.top}
                  x2={sx(band[0])}
                  y2={M.top + PH}
                  stroke="#FFB454"
                  strokeOpacity={0.4}
                  strokeDasharray="4 4"
                />
                <line
                  x1={sx(band[1])}
                  y1={M.top}
                  x2={sx(band[1])}
                  y2={M.top + PH}
                  stroke="#FFB454"
                  strokeOpacity={0.4}
                  strokeDasharray="4 4"
                />
                {sx(band[1]) - sx(band[0]) > 54 && (
                  <text
                    x={(sx(band[0]) + sx(band[1])) / 2}
                    y={M.top + 14}
                    textAnchor="middle"
                    fontSize={10}
                    fill="#FFD08A"
                  >
                    fitted duration
                  </text>
                )}
              </g>
            )}
            {yTicks.map((v) => (
              <g key={`y-${v}`}>
                <line
                  x1={M.left}
                  y1={sy(v)}
                  x2={M.left + PW}
                  y2={sy(v)}
                  stroke={v === 0 ? "rgba(238,243,251,0.26)" : "rgba(185,198,221,0.08)"}
                  strokeDasharray={v === 0 ? "4 4" : undefined}
                />
                <text x={M.left - 9} y={sy(v) + 3.5} textAnchor="end" fontSize={10.5} fill="#96A6C4">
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
                <line
                  x1={sx(v)}
                  y1={M.top + PH}
                  x2={sx(v)}
                  y2={M.top + PH + 5}
                  stroke="rgba(185,198,221,0.4)"
                />
                <text x={sx(v)} y={M.top + PH + 19} textAnchor="middle" fontSize={10.5} fill="#96A6C4">
                  {xFormatter(v)}
                </text>
              </g>
            ))}
            {showZero && y0 < 0 && y1 > 0 && (
              <line
                x1={M.left}
                y1={sy(0)}
                x2={M.left + PW}
                y2={sy(0)}
                stroke="rgba(238,243,251,0.24)"
                strokeDasharray="4 4"
              />
            )}
            <text
              x={17}
              y={M.top + PH / 2}
              textAnchor="middle"
              fontSize={10.5}
              fill="#7F90AE"
              transform={`rotate(-90 17 ${M.top + PH / 2})`}
            >
              Flux change (ppm)
            </text>
            <text x={M.left + PW / 2} y={H - 7} textAnchor="middle" fontSize={10.5} fill="#7F90AE">
              {xLabel}
            </text>

            {scatter.map((p, i) => (
              <circle key={`sc-${i}`} cx={sx(p.x)} cy={sy(p.y)} r={1.5} fill="#B9C6DD" opacity={0.28} />
            ))}
            {linePath && mode !== "transit" && (
              <path d={linePath} fill="none" stroke={lineColor} strokeWidth={1.4} opacity={0.8} />
            )}
            {points.map((p, i) => (
              <g key={`pt-${i}`}>
                {p.err > 0 && mode !== "time" && (
                  <line
                    x1={sx(p.x)}
                    y1={sy(p.y - p.err)}
                    x2={sx(p.x)}
                    y2={sy(p.y + p.err)}
                    stroke={accent}
                    strokeWidth={1}
                    opacity={0.6}
                  />
                )}
                <circle cx={sx(p.x)} cy={sy(p.y)} r={mode === "orbit" || mode === "time" ? 2 : 2.3} fill={accent}>
                  <title>
                    {`${mode === "orbit" ? "Phase" : mode === "time" ? "Day" : "Hour"} ${p.x.toFixed(3)} · ${Math.round(p.y)}${p.err > 0 ? ` ± ${Math.round(p.err)}` : ""} ppm`}
                  </title>
                </circle>
              </g>
            ))}
            {path && (
              <path
                d={path}
                fill="none"
                stroke={lineColor}
                strokeWidth={2}
                strokeLinejoin="round"
                strokeLinecap="round"
              />
            )}
          </svg>
        </div>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2 px-5 pb-4 pt-1 sm:px-6">
        <p className="max-w-2xl text-[11px] leading-relaxed text-mist-500">
          {captions[tab]}
          {canPan && <span> Swipe the chart sideways to pan.</span>}
        </p>
        <div className="flex shrink-0 items-center gap-4 text-[11px] text-mist-400">
          <span className="inline-flex items-center gap-1.5">
            <span className="h-2 w-2 rounded-full" style={{ backgroundColor: accent }} aria-hidden="true" />
            {mode === "transit" ? "Binned median" : mode === "orbit" ? "Phase bins" : "30-minute bins"}
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="h-1.5 w-1.5 rounded-full bg-mist-300/50" aria-hidden="true" />
            Individual cadences
          </span>
        </div>
      </div>
    </div>
  );
}
