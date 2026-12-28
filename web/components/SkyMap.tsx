"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import type { MapTarget } from "@/lib/types";
import { LABEL_ORDER, fmtNum, fmtPeriod, fmtPpm, labelMeta } from "@/lib/format";
import { formatDecTick, formatRaTick, niceTicks } from "@/lib/plot";

const W = 860;
const H = 520;
const M = { top: 26, right: 26, bottom: 52, left: 64 };
const PW = W - M.left - M.right;
const PH = H - M.top - M.bottom;

export function SkyMap({ targets }: { targets: MapTarget[] }) {
  const [onlyVetted, setOnlyVetted] = useState(false);
  const [active, setActive] = useState<MapTarget | null>(null);
  const mapRef = useRef<HTMLDivElement | null>(null);
  const [canPan, setCanPan] = useState(false);

  useEffect(() => {
    const el = mapRef.current;
    if (!el) return;
    const update = () => setCanPan(el.scrollWidth > el.clientWidth + 1);
    update();
    const ro = new ResizeObserver(update);
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  const prepared = useMemo(() => {
    if (!targets.length) return null;
    let raMin = Infinity;
    let raMax = -Infinity;
    let decMin = Infinity;
    let decMax = -Infinity;
    for (const t of targets) {
      if (!Number.isFinite(t.ra) || !Number.isFinite(t.dec)) continue;
      raMin = Math.min(raMin, t.ra);
      raMax = Math.max(raMax, t.ra);
      decMin = Math.min(decMin, t.dec);
      decMax = Math.max(decMax, t.dec);
    }
    if (!Number.isFinite(raMin)) return null;
    const raPad = (raMax - raMin) * 0.05 + 0.25;
    const decPad = (decMax - decMin) * 0.07 + 0.25;
    const b = {
      raMin: raMin - raPad,
      raMax: raMax + raPad,
      decMin: decMin - decPad,
      decMax: decMax + decPad,
    };
    const x = (ra: number) => M.left + ((b.raMax - ra) / (b.raMax - b.raMin)) * PW;
    const y = (dec: number) => M.top + ((b.decMax - dec) / (b.decMax - b.decMin)) * PH;
    const raTicks = niceTicks(b.raMin, b.raMax, 5).filter((v) => v >= 0 && v <= 360);
    const decTicks = niceTicks(b.decMin, b.decMax, 5);
    const points = targets
      .filter((t) => Number.isFinite(t.ra) && Number.isFinite(t.dec))
      .map((t) => ({
        t,
        x: x(t.ra),
        y: y(t.dec),
        r: Math.max(1.5, Math.min(3.4, 1.7 + (11.5 - (t.tmag ?? 9.5)) * 0.3)),
      }));
    return { b, raTicks, decTicks, points };
  }, [targets]);

  const vetted = useMemo(() => targets.filter((t) => t.vetted), [targets]);
  const counts = useMemo(() => {
    const c: Record<string, number> = {};
    for (const t of vetted) {
      const k = t.label ?? "weak_signal";
      c[k] = (c[k] ?? 0) + 1;
    }
    return c;
  }, [vetted]);

  if (!prepared) {
    return (
      <div className="panel rounded-2xl p-8 text-sm text-mist-400">
        The field map appears after the survey report is built.
      </div>
    );
  }

  const { raTicks, decTicks, points } = prepared;
  const sorted = [...points].sort((a, b) => Number(a.t.vetted) - Number(b.t.vetted));
  const quiet = sorted.filter((p) => !p.t.vetted);
  const signals = sorted.filter((p) => p.t.vetted);
  const legend = LABEL_ORDER.filter((l) => (counts[l] ?? 0) > 0).map((l) => ({
    key: l,
    count: counts[l],
    ...labelMeta(l),
  }));

  return (
    <div className="panel overflow-hidden rounded-2xl">
      <div className="flex flex-wrap items-end justify-between gap-4 border-b hairline px-5 py-4 sm:px-6">
        <div>
          <h3 className="font-display text-2xl text-mist-50">TESS Sectors 108 + 109 field</h3>
          <p className="mt-1 max-w-xl text-xs leading-relaxed text-mist-400">
            Sky positions of the {targets.length} stars in the sample. North is up and east is left. Larger dots
            are brighter stars. Stars with a vetted signal are highlighted; hover or focus one to see its numbers.
            {canPan && <span> Swipe the map sideways to see the full field.</span>}
          </p>
        </div>
        <div role="group" aria-label="Stars shown" className="flex shrink-0 rounded-full border hairline p-0.5 text-xs">
          <button
            type="button"
            onClick={() => setOnlyVetted(false)}
            aria-pressed={!onlyVetted}
            className={`rounded-full px-3 py-1.5 transition-colors ${
              !onlyVetted ? "bg-mist-100/12 text-mist-50" : "text-mist-400 hover:text-mist-100"
            }`}
          >
            All {targets.length}
          </button>
          <button
            type="button"
            onClick={() => setOnlyVetted(true)}
            aria-pressed={onlyVetted}
            className={`rounded-full px-3 py-1.5 transition-colors ${
              onlyVetted ? "bg-signal-400/15 text-signal-300" : "text-mist-400 hover:text-mist-100"
            }`}
          >
            With signals {vetted.length}
          </button>
        </div>
      </div>

      <div ref={mapRef} className="relative overflow-x-auto thin-scroll">
        <div className="relative min-w-[680px]">
          <svg
            viewBox={`0 0 ${W} ${H}`}
            className="block h-auto w-full"
            role="img"
            aria-label={`Sky map of ${targets.length} survey stars with ${vetted.length} vetted signals highlighted.`}
            onMouseLeave={() => setActive(null)}
          >
            <rect
              x={M.left}
              y={M.top}
              width={PW}
              height={PH}
              fill="#081428"
              fillOpacity={0.6}
              stroke="rgba(185,198,221,0.2)"
            />
            {raTicks.map((ra) => {
              const x = M.left + ((prepared.b.raMax - ra) / (prepared.b.raMax - prepared.b.raMin)) * PW;
              return (
                <g key={`ra-${ra}`}>
                  <line x1={x} y1={M.top} x2={x} y2={M.top + PH} stroke="rgba(185,198,221,0.08)" strokeWidth={1} />
                  <line x1={x} y1={M.top + PH} x2={x} y2={M.top + PH + 5} stroke="rgba(185,198,221,0.4)" strokeWidth={1} />
                  <text x={x} y={M.top + PH + 20} textAnchor="middle" fontSize={11} fill="#96A6C4">
                    {formatRaTick(ra)}
                  </text>
                </g>
              );
            })}
            {decTicks.map((dec) => {
              const y = M.top + ((prepared.b.decMax - dec) / (prepared.b.decMax - prepared.b.decMin)) * PH;
              return (
                <g key={`dec-${dec}`}>
                  <line x1={M.left} y1={y} x2={M.left + PW} y2={y} stroke="rgba(185,198,221,0.08)" strokeWidth={1} />
                  <line x1={M.left - 5} y1={y} x2={M.left} y2={y} stroke="rgba(185,198,221,0.4)" strokeWidth={1} />
                  <text x={M.left - 10} y={y + 4} textAnchor="end" fontSize={11} fill="#96A6C4">
                    {formatDecTick(dec)}
                  </text>
                </g>
              );
            })}
            <text x={M.left + PW / 2} y={H - 8} textAnchor="middle" fontSize={11} fill="#7F90AE">
              Right ascension
            </text>
            <text
              x={16}
              y={M.top + PH / 2}
              textAnchor="middle"
              fontSize={11}
              fill="#7F90AE"
              transform={`rotate(-90 16 ${M.top + PH / 2})`}
            >
              Declination
            </text>

            {quiet.map((p) => (
              <circle
                key={`q-${p.t.tic}`}
                cx={p.x}
                cy={p.y}
                r={p.r}
                fill="#B9C6DD"
                opacity={onlyVetted ? 0.08 : 0.42}
              >
                <title>
                  TIC {p.t.tic} · Tmag {fmtNum(p.t.tmag, 2)} · no signal above threshold
                </title>
              </circle>
            ))}

            {signals.map((p) => {
              const meta = labelMeta(p.t.label);
              const isActive = active?.tic === p.t.tic;
              return (
                <a
                  key={`s-${p.t.tic}`}
                  href={`/candidates/${p.t.id}`}
                  tabIndex={0}
                  aria-label={`${p.t.id}: ${meta.name} around TIC ${p.t.tic}`}
                  className="cursor-pointer outline-none"
                  onMouseEnter={() => setActive(p.t)}
                  onMouseLeave={() => setActive(null)}
                  onFocus={() => setActive(p.t)}
                  onBlur={() => setActive(null)}
                >
                  <circle cx={p.x} cy={p.y} r={isActive ? 17 : 15} fill={meta.color} opacity={isActive ? 0.28 : 0.1} />
                  <circle
                    cx={p.x}
                    cy={p.y}
                    r={isActive ? 6.6 : 5.5}
                    fill={meta.color}
                    stroke="#071222"
                    strokeWidth={1.4}
                  />
                  {p.t.label === "planet_candidate" && (
                    <text
                      x={p.x + 9}
                      y={p.y - 7}
                      fontSize={11}
                      fontWeight={700}
                      fill={meta.color}
                      pointerEvents="none"
                    >
                      {p.t.id}
                    </text>
                  )}
                </a>
              );
            })}
          </svg>

          {active && (
            <div
              className="pointer-events-none absolute right-4 top-4 max-w-[18rem] rounded-xl border border-mist-200/15 bg-night-950/95 px-4 py-3 shadow-2xl"
              role="status"
            >
              <div className="flex items-center gap-2">
                <span
                  className="h-2 w-2 rounded-full"
                  style={{ backgroundColor: labelMeta(active.label).color }}
                  aria-hidden="true"
                />
                <span className="text-xs font-semibold text-mist-100">{labelMeta(active.label).name}</span>
              </div>
              <p className="mt-1 font-display text-xl leading-tight text-mist-50">
                {active.id} <span className="text-mist-400">· TIC {active.tic}</span>
              </p>
              <dl className="mt-2 grid grid-cols-2 gap-x-3 gap-y-1 text-[11px] text-mist-300">
                <div>
                  <dt className="text-mist-500">Period</dt>
                  <dd className="tnum">{fmtPeriod(active.top_period_days)}</dd>
                </div>
                <div>
                  <dt className="text-mist-500">BLS SNR</dt>
                  <dd className="tnum">{fmtNum(active.top_snr, 1)}</dd>
                </div>
                <div>
                  <dt className="text-mist-500">Depth</dt>
                  <dd className="tnum">{fmtPpm(active.top_depth_ppm)}</dd>
                </div>
                <div>
                  <dt className="text-mist-500">Tmag</dt>
                  <dd className="tnum">{fmtNum(active.tmag, 2)}</dd>
                </div>
              </dl>
              <p className="mt-2 text-[11px] text-signal-300">Open the report</p>
            </div>
          )}
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-x-5 gap-y-2 border-t hairline px-5 py-3.5 text-xs text-mist-300 sm:px-6">
        <span className="inline-flex items-center gap-2">
          <span className="h-2 w-2 rounded-full bg-mist-300/50" aria-hidden="true" />
          No signal above threshold ({quiet.length})
        </span>
        {legend.map((item) => (
          <span key={item.key} className="inline-flex items-center gap-2">
            <span className="h-2.5 w-2.5 rounded-full" style={{ backgroundColor: item.color }} aria-hidden="true" />
            {item.name} ({item.count})
          </span>
        ))}
      </div>
    </div>
  );
}
