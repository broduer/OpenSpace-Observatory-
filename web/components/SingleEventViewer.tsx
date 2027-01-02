"use client";

import { useMemo, useState } from "react";
import type { EventViewerEvent } from "@/lib/types";
import { fmtNum } from "@/lib/format";

type Mode = "detrended" | "residual";
type Zoom = "full" | "medium" | "close";

const W = 860;
const H = 360;
const M = { top: 22, right: 18, bottom: 46, left: 62 };
const PW = W - M.left - M.right;
const PH = H - M.top - M.bottom;

function fmtPpm(value: number): string {
  return `${Math.round(value).toLocaleString("en-US")} ppm`;
}

function fitLine(points: { x: number; y: number }[]): { a: number; b: number } {
  const n = points.length;
  let sx = 0;
  let sy = 0;
  for (const p of points) {
    sx += p.x;
    sy += p.y;
  }
  const mx = sx / n;
  const my = sy / n;
  let num = 0;
  let den = 0;
  for (const p of points) {
    num += (p.x - mx) * (p.y - my);
    den += (p.x - mx) * (p.x - mx);
  }
  const b = den > 0 ? num / den : 0;
  return { a: my - b * mx, b };
}

function median(values: number[]): number {
  if (!values.length) return 0;
  const s = [...values].sort((a, b) => a - b);
  const mid = Math.floor(s.length / 2);
  return s.length % 2 ? s[mid] : 0.5 * (s[mid - 1] + s[mid]);
}

// Robust linear baseline from the out-of-transit wings, as in the search local-depth step.
function robustBaseline(points: { x: number; y: number }[]): { a: number; b: number } {
  if (points.length < 4) return { a: 0, b: 0 };
  let coef = fitLine(points);
  const resid = points.map((p) => p.y - (coef.a + coef.b * p.x));
  const med = median(resid);
  const sigma = 1.4826 * median(resid.map((r) => Math.abs(r - med)));
  if (Number.isFinite(sigma) && sigma > 0) {
    const keep = points.filter((_, i) => Math.abs(resid[i] - med) < 3.5 * sigma);
    if (keep.length >= 4) coef = fitLine(keep);
  }
  return coef;
}

export function SingleEventViewer({ event }: { event: EventViewerEvent }) {
  const [mode, setMode] = useState<Mode>("detrended");
  const [zoom, setZoom] = useState<Zoom>("close");
  const [showScatter, setShowScatter] = useState(true);
  const [showResidual, setShowResidual] = useState(false);
  const [hoverIndex, setHoverIndex] = useState<number | null>(null);

  const lc = event.light_curve;
  const chart = useMemo(() => {
    const halfHours = event.window_half_days * 24;
    const durationHours = Math.max(event.duration_hours, 0.25);
    const closeHalf = Math.max(durationHours * 1.8, 2.2);
    const mediumHalf = Math.max(durationHours * 3.5, 5.0);
    const xHalf = zoom === "close" ? Math.min(halfHours, closeHalf)
      : zoom === "medium" ? Math.min(halfHours, mediumHalf) : halfHours;
    const y = mode === "detrended" ? lc.detrended_ppm : lc.residual_ppm;
    const binned = mode === "detrended" ? lc.binned_detrended : lc.binned_residual;
    const xs = lc.t_btjd;
    const durH = Math.max(event.duration_hours, 0.25);
    const wingLo = 0.65 * durH;
    const wingHi = 2.0 * durH;
    const rawScatter: { x: number; y: number; t: number }[] = [];
    for (let i = 0; i < xs.length; i += 1) {
      const xH = (xs[i] - event.tc_btjd) * 24;
      if (Math.abs(xH) <= xHalf) rawScatter.push({ x: xH, y: y[i], t: xs[i] });
    }
    const wingPts = rawScatter.filter((p) => {
      const ax = Math.abs(p.x);
      return ax >= wingLo && ax <= wingHi;
    });
    const baseline = robustBaseline(wingPts);
    const baseAt = (xH: number) => baseline.a + baseline.b * xH;
    const scatter = rawScatter.map((p) => ({ ...p, y: p.y - baseAt(p.x) }));
    const bins: { x: number; y: number; err: number }[] = [];
    for (let i = 0; i < binned.t.length; i += 1) {
      const xH = (binned.t[i] - event.tc_btjd) * 24;
      if (Math.abs(xH) <= xHalf) bins.push({ x: xH, y: binned.ppm[i] - baseAt(xH), err: binned.err_ppm[i] || 0 });
    }
    bins.sort((a, b) => a.x - b.x);
    const vals = scatter.map((p) => p.y).sort((a, b) => a - b);
    if (!vals.length) return null;
    const q = (f: number) => vals[Math.min(vals.length - 1, Math.max(0, Math.floor(f * (vals.length - 1))))];
    const q01 = q(0.01);
    const q99 = q(0.99);
    const depth = Math.max(0, Number(event.depth_ppm ?? 0));
    let lo = Math.min(q01, -depth * 1.1, 0);
    let hi = Math.max(q99, 0);
    const pad = Math.max((hi - lo) * 0.12, 50);
    lo -= pad;
    hi += pad;
    return { xHalf, scatter, bins, lo, hi, xMin: -xHalf, xMax: xHalf };
  }, [event, lc, mode, zoom]);

  if (!chart) {
    return <p className="text-sm text-mist-400">No light-curve points are stored around this event.</p>;
  }

  const { xHalf, scatter, bins, lo, hi } = chart;
  const sx = (x: number) => M.left + ((x + xHalf) / (2 * xHalf || 1)) * PW;
  const sy = (y: number) => M.top + ((hi - y) / (hi - lo || 1)) * PH;
  const xTicks = [-xHalf, -xHalf / 2, 0, xHalf / 2, xHalf];
  const yTicks = [0, 0.25, 0.5, 0.75, 1].map((f) => lo + f * (hi - lo));
  const bandHalf = event.duration_hours / 2;
  const bandVisible = bandHalf <= xHalf * 1.2;
  const path = bins.map((p, i) => `${i === 0 ? "M" : "L"}${sx(p.x).toFixed(1)},${sy(p.y).toFixed(1)}`).join(" ");
  const hover = hoverIndex != null && hoverIndex < scatter.length ? scatter[hoverIndex] : null;

  const handleMove = (clientX: number, target: SVGSVGElement) => {
    const rect = target.getBoundingClientRect();
    const px = ((clientX - rect.left) / rect.width) * W;
    const xH = ((px - M.left) / PW) * 2 * xHalf - xHalf;
    let best = 0;
    let bestD = Infinity;
    for (let i = 0; i < scatter.length; i += 1) {
      const d = Math.abs(scatter[i].x - xH);
      if (d < bestD) {
        bestD = d;
        best = i;
      }
    }
    setHoverIndex(scatter.length ? best : null);
  };

  return (
    <div className="panel overflow-hidden rounded-2xl" data-testid="single-event-viewer">
      <div className="flex flex-wrap items-end justify-between gap-3 px-4 pt-5 sm:px-6">
        <div>
          <h2 className="font-display text-2xl text-mist-50">Light curve with the dip marked</h2>
          <p className="mt-1 text-xs text-mist-400">
            {event.id} · Sector {event.sector} · BJD {fmtNum(event.tc_btjd, 3)} · fitted duration{" "}
            {fmtNum(event.duration_hours, 2)} h · {scatter.length} cadences in view
          </p>
        </div>
        <div className="flex flex-wrap gap-2 text-xs">
          <div className="flex rounded-full border hairline p-0.5" role="group" aria-label="Curve type">
            <button
              type="button"
              aria-pressed={mode === "detrended"}
              onClick={() => setMode("detrended")}
              className={`min-h-8 rounded-full px-3 ${mode === "detrended" ? "bg-mist-100 text-night-950" : "text-mist-300"}`}
            >
              Long detrended (1.8 d)
            </button>
            <button
              type="button"
              aria-pressed={mode === "residual"}
              onClick={() => setMode("residual")}
              className={`min-h-8 rounded-full px-3 ${mode === "residual" ? "bg-mist-100 text-night-950" : "text-mist-300"}`}
            >
              Standard residual (0.75 d)
            </button>
          </div>
        </div>
      </div>
      <div className="flex flex-wrap gap-2 px-4 pt-3 text-xs sm:px-6">
        {(["close", "medium", "full"] as Zoom[]).map((z) => (
          <button
            key={z}
            type="button"
            aria-pressed={zoom === z}
            onClick={() => setZoom(z)}
            className={`min-h-8 rounded-full border hairline px-3 ${zoom === z ? "border-mint-300/60 text-mint-200" : "text-mist-400"}`}
          >
            {z === "close" ? "Close" : z === "medium" ? "Medium" : "Full window"}
          </button>
        ))}
        <button
          type="button"
          aria-pressed={showScatter}
          onClick={() => setShowScatter((v) => !v)}
          className={`min-h-8 rounded-full border hairline px-3 ${showScatter ? "border-mint-300/60 text-mint-200" : "text-mist-400"}`}
        >
          {showScatter ? "Hide 2-min points" : "Show 2-min points"}
        </button>
        <button
          type="button"
          aria-pressed={showResidual}
          onClick={() => setShowResidual((v) => !v)}
          className={`min-h-8 rounded-full border hairline px-3 ${showResidual ? "border-mint-300/60 text-mint-200" : "text-mist-400"}`}
        >
          {showResidual ? "Hide other detrending" : "Compare other detrending"}
        </button>
      </div>
      <div className="px-2 pb-2 pt-2 sm:px-4">
        <svg
          viewBox={`0 0 ${W} ${H}`}
          className="h-auto w-full touch-none select-none"
          role="img"
          aria-label={`Light curve around the ${event.id} dip in Sector ${event.sector}`}
          onPointerMove={(e) => handleMove(e.clientX, e.currentTarget)}
          onPointerDown={(e) => handleMove(e.clientX, e.currentTarget)}
          onPointerLeave={() => setHoverIndex(null)}
        >
          <rect x={M.left} y={M.top} width={PW} height={PH} fill="#070b18" stroke="#253248" />
          {bandVisible && (
            <rect
              x={sx(-bandHalf)}
              y={M.top}
              width={Math.max(1, sx(bandHalf) - sx(-bandHalf))}
              height={PH}
              fill="#FFB454"
              opacity={0.14}
            />
          )}
          {bandVisible && (
            <line x1={sx(0)} x2={sx(0)} y1={M.top} y2={M.top + PH} stroke="#FFB454" strokeDasharray="4 4" />
          )}
          <line x1={M.left} x2={M.left + PW} y1={sy(0)} y2={sy(0)} stroke="#41506a" strokeDasharray="2 4" />
          {yTicks.map((v) => (
            <g key={v}>
              <line x1={M.left} x2={M.left + PW} y1={sy(v)} y2={sy(v)} stroke="#172235" />
              <text x={M.left - 8} y={sy(v) + 4} textAnchor="end" className="fill-mist-400" fontSize="11">
                {Math.round(v).toLocaleString("en-US")}
              </text>
            </g>
          ))}
          {xTicks.map((v) => (
            <g key={v}>
              <line x1={sx(v)} x2={sx(v)} y1={M.top + PH} y2={M.top + PH + 5} stroke="#41506a" />
              <text x={sx(v)} y={M.top + PH + 20} textAnchor="middle" className="fill-mist-400" fontSize="11">
                {v.toFixed(2)} h
              </text>
            </g>
          ))}
          <text x={M.left + PW / 2} y={H - 7} textAnchor="middle" className="fill-mist-500" fontSize="11">
            Hours from mid-dip
          </text>
          <text
            x={14}
            y={M.top + PH / 2}
            textAnchor="middle"
            transform={`rotate(-90 14 ${M.top + PH / 2})`}
            className="fill-mist-500"
            fontSize="11"
          >
            Flux residual (ppm)
          </text>
          {showScatter &&
            scatter.map((p, i) => (
              <circle
                key={i}
                cx={sx(p.x)}
                cy={sy(p.y)}
                r={1.15}
                fill={showResidual ? "#8fa3bf" : "#f4f7fb"}
                opacity={showResidual ? 0.22 : 0.36}
              />
            ))}
          {showResidual && (
            <ResidualOverlay event={event} xHalf={xHalf} lo={lo} hi={hi} sx={sx} sy={sy} />
          )}
          {bins.length > 1 && (
            <path d={path} fill="none" stroke={mode === "detrended" ? "#FFB454" : "#7ADBE8"} strokeWidth={1.4} />
          )}
          {bins.map((p, i) => (
            <g key={i}>
              {p.err > 0 && (
                <line
                  x1={sx(p.x)}
                  x2={sx(p.x)}
                  y1={sy(p.y - p.err)}
                  y2={sy(p.y + p.err)}
                  stroke={mode === "detrended" ? "#FFB454" : "#7ADBE8"}
                  strokeWidth={0.7}
                  opacity={0.5}
                />
              )}
              <circle cx={sx(p.x)} cy={sy(p.y)} r={2.1} fill={mode === "detrended" ? "#FFB454" : "#7ADBE8"} />
            </g>
          ))}
          {bandVisible && (
            <text
              x={sx(0)}
              y={M.top + 15}
              textAnchor="middle"
              className="fill-signal-200"
              fontSize="11"
            >
              dip window {fmtNum(event.duration_hours, 2)} h
            </text>
          )}
          {hover && (
            <g>
              <line
                x1={sx(hover.x)}
                x2={sx(hover.x)}
                y1={M.top}
                y2={M.top + PH}
                stroke="#7ADBE8"
                strokeDasharray="2 3"
              />
              <circle cx={sx(hover.x)} cy={sy(hover.y)} r={3.5} fill="#7ADBE8" />
            </g>
          )}
        </svg>
      </div>
      <div className="px-4 pb-5 sm:px-6">
        <p className="tnum min-h-5 text-xs text-mist-300" data-testid="viewer-readout">
          {hover
            ? `Hover: t = ${(hover.x / 24).toFixed(4)} d (${hover.x.toFixed(2)} h from mid-dip) · ${mode === "detrended" ? "long detrended" : "standard residual"} (local baseline removed) = ${fmtPpm(hover.y)} · standard residual at this time = ${fmtPpm(lc.residual_ppm[lc.t_btjd.indexOf(hover.t)] ?? 0)}`
            : `Move the pointer over the light curve to read a cadence. Amber band marks the fitted dip duration (${fmtNum(event.duration_hours, 2)} h); zero is the local baseline.`}
        </p>
        <p className="mt-2 text-[11px] leading-relaxed text-mist-500">
          The amber band marks the fitted trapezoid duration {fmtNum(event.duration_hours, 2)} h and the dashed line marks
          the fitted mid-time BJD {fmtNum(event.tc_btjd, 4)}. The long-detrended curve uses the search 1.8-day masked
          window; the standard residual uses the 0.75-day flattening. Both are shown after subtracting a robust linear
          baseline fitted to the out-of-transit wings (0.65–2.0 fitted durations), the same local-baseline step used by
          the search, so the dip is visible against nearby stellar variability. Flux residuals are in ppm, so a dip is
          negative. This is a single dip, not a confirmed planet.
        </p>
      </div>
    </div>
  );
}

function ResidualOverlay({
  event,
  xHalf,
  lo,
  hi,
  sx,
  sy,
}: {
  event: EventViewerEvent;
  xHalf: number;
  lo: number;
  hi: number;
  sx: (x: number) => number;
  sy: (y: number) => number;
}) {
  const lc = event.light_curve;
  const pts: { x: number; y: number }[] = [];
  for (let i = 0; i < lc.t_btjd.length; i += 1) {
    const xH = (lc.t_btjd[i] - event.tc_btjd) * 24;
    if (Math.abs(xH) <= xHalf) pts.push({ x: xH, y: lc.residual_ppm[i] });
  }
  const d = pts.map((p, i) => `${i === 0 ? "M" : "L"}${sx(p.x).toFixed(1)},${sy(Math.min(hi, Math.max(lo, p.y))).toFixed(1)}`).join(" ");
  return <path d={d} fill="none" stroke="#7ADBE8" strokeWidth={0.8} opacity={0.6} />;
}
