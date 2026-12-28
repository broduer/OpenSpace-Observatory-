"use client";

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import type { CandidateSlim } from "@/lib/types";
import { cx, confidenceMeta, flagTitle, fmtNum, fmtPeriod, fmtPpm, fmtRadius, labelMeta } from "@/lib/format";

type GroupKey = "all" | "planet_candidate" | "eclipsing_binary_candidate" | "variable_candidate" | "other";

const GROUPS: Array<{
  key: GroupKey;
  label: string;
  dot: string;
  match: (c: CandidateSlim) => boolean;
}> = [
  { key: "all", label: "All signals", dot: "#EEF3FB", match: () => true },
  {
    key: "planet_candidate",
    label: "Planet candidates",
    dot: "#8CE3B4",
    match: (c) => c.label === "planet_candidate",
  },
  {
    key: "eclipsing_binary_candidate",
    label: "Eclipsing binaries",
    dot: "#FF8172",
    match: (c) => c.label === "eclipsing_binary_candidate",
  },
  {
    key: "variable_candidate",
    label: "Variable stars",
    dot: "#C0AEFF",
    match: (c) => c.label === "variable_candidate",
  },
  {
    key: "other",
    label: "Blends, rejects & known",
    dot: "#B9C6DD",
    match: (c) =>
      !["planet_candidate", "eclipsing_binary_candidate", "variable_candidate"].includes(c.label),
  },
];

function depthText(c: CandidateSlim): { text: string; hint: string } {
  if (c.signal.depth_ppm != null) return { text: fmtPpm(c.signal.depth_ppm), hint: "Mean depth of the dip" };
  if (c.ls_amplitude_ppm != null) {
    return { text: `± ${fmtNum(c.ls_amplitude_ppm)} ppm`, hint: "Semi-amplitude of the periodic brightness change" };
  }
  return { text: "—", hint: "" };
}

function FlagSummary({ c }: { c: CandidateSlim }) {
  const hard = c.flags.filter((f) => f.severity === "hard");
  const warn = c.flags.filter((f) => f.severity === "warning");
  if (!hard.length && !warn.length) {
    return <span className="text-mist-400">No flags</span>;
  }
  return (
    <span className="block space-y-0.5">
      {hard.slice(0, 2).map((f) => (
        <span key={f.code} className="flex items-start gap-1.5">
          <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-coral-400" aria-hidden="true" />
          <span className="text-mist-200">{flagTitle(f.code)}</span>
        </span>
      ))}
      {hard.length > 2 && <span className="block pl-3 text-mist-500">+{hard.length - 2} more flags</span>}
      {warn.length > 0 && (
        <span className="flex items-start gap-1.5">
          <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-signal-400" aria-hidden="true" />
          <span className="text-mist-400">
            {warn.length} warning{warn.length > 1 ? "s" : ""}
            {hard.length === 0 ? `: ${warn.slice(0, 1).map((f) => flagTitle(f.code)).join("")}` : ""}
          </span>
        </span>
      )}
    </span>
  );
}

const PAGE = 20;

export function CandidateExplorer({ candidates }: { candidates: CandidateSlim[] }) {
  const [group, setGroup] = useState<GroupKey>("all");
  const [query, setQuery] = useState("");
  const [limit, setLimit] = useState(PAGE);

  // A new filter or search starts from the first page again.
  useEffect(() => {
    setLimit(PAGE);
  }, [group, query]);

  const counts = useMemo(() => {
    const out = {} as Record<GroupKey, number>;
    for (const g of GROUPS) out[g.key] = candidates.filter(g.match).length;
    return out;
  }, [candidates]);

  const activeGroup = GROUPS.find((g) => g.key === group) ?? GROUPS[0];
  const q = query.trim().toLowerCase();
  const filtered = useMemo(() => {
    return candidates.filter((c) => {
      if (!activeGroup.match(c)) return false;
      if (!q) return true;
      return String(c.tic).includes(q) || c.id.toLowerCase().includes(q);
    });
  }, [candidates, activeGroup, q]);

  const groupBlurb =
    group === "all"
      ? "Every target that passed the first search threshold and received full follow-up. Sorted by class, then by signal-to-noise."
      : group === "other"
        ? "Blend candidates, inconsistent signals, already-reported candidates and known objects — kept for transparency."
        : labelMeta(group).blurb;

  return (
    <div>
      <div className="flex flex-col gap-4 lg:flex-row lg:items-center lg:justify-between">
        <div className="flex flex-wrap gap-2" role="group" aria-label="Filter by class">
          {GROUPS.map((g) => {
            const active = group === g.key;
            return (
              <button
                key={g.key}
                type="button"
                onClick={() => setGroup(g.key)}
                aria-pressed={active}
                className={cx(
                  "inline-flex items-center gap-2 rounded-full border px-3.5 py-1.5 text-[13px] transition-colors",
                  active
                    ? "border-mist-100/45 bg-mist-100/10 text-mist-50"
                    : "border-mist-200/12 text-mist-300 hover:border-mist-200/25 hover:text-mist-50",
                )}
              >
                <span className="h-2 w-2 rounded-full" style={{ backgroundColor: g.dot }} aria-hidden="true" />
                {g.label}
                <span className="tnum text-mist-500">{counts[g.key]}</span>
              </button>
            );
          })}
        </div>
        <div className="relative w-full lg:w-72">
          <label htmlFor="candidate-search" className="sr-only">
            Search candidates by OSO ID or TIC number
          </label>
          <svg
            viewBox="0 0 20 20"
            className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-mist-500"
            aria-hidden="true"
            fill="none"
            stroke="currentColor"
            strokeWidth="1.6"
          >
            <circle cx="8.5" cy="8.5" r="5.5" />
            <path d="M13 13l4.5 4.5" strokeLinecap="round" />
          </svg>
          <input
            id="candidate-search"
            type="search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search OSO ID or TIC"
            className="w-full rounded-full border border-mist-200/15 bg-night-900/70 py-2 pl-9 pr-4 text-sm text-mist-100 placeholder:text-mist-500 focus:border-signal-400/60 focus:outline-none"
          />
        </div>
      </div>

      <p className="mt-4 max-w-3xl text-sm leading-relaxed text-mist-400">{groupBlurb}</p>

      <div className="mt-4 overflow-hidden rounded-2xl border hairline bg-night-900/45">
        {filtered.length === 0 ? (
          <div className="px-6 py-14 text-center">
            <p className="font-display text-2xl text-mist-100">No signals match this search.</p>
            <p className="mt-2 text-sm text-mist-400">Try a different class, or clear the search.</p>
            <button
              type="button"
              onClick={() => {
                setQuery("");
                setGroup("all");
              }}
              className="mt-5 rounded-full border border-signal-400/40 px-4 py-2 text-sm font-semibold text-signal-300 transition-colors hover:bg-signal-400/10"
            >
              Clear filters
            </button>
          </div>
        ) : (
          <>
          <div className="hidden overflow-x-auto thin-scroll lg:block">
            <table className="w-full min-w-[720px] border-collapse text-left">
              <caption className="sr-only">
                Vetted signals. Each row links to a full candidate report.
              </caption>
              <thead>
                <tr className="text-[11px] font-semibold text-mist-400">
                  <th scope="col" className="py-3 pl-5 pr-3 font-semibold">
                    Candidate
                  </th>
                  <th scope="col" className="px-3 py-3 font-semibold">
                    Class
                  </th>
                  <th scope="col" className="px-3 py-3 font-semibold">
                    Period
                  </th>
                  <th scope="col" className="px-3 py-3 font-semibold">
                    Depth
                  </th>
                  <th scope="col" className="px-3 py-3 font-semibold">
                    BLS SNR
                  </th>
                  <th scope="col" className="hidden px-3 py-3 font-semibold xl:table-cell">
                    Implied radius
                  </th>
                  <th scope="col" className="hidden px-3 py-3 pr-5 font-semibold md:table-cell">
                    Vet notes
                  </th>
                </tr>
              </thead>
              <tbody>
                {filtered.slice(0, limit).map((c) => {
                  const meta = labelMeta(c.label);
                  const conf = confidenceMeta(c.confidence);
                  const period = c.signal.period_days ?? c.ls_period;
                  const depth = depthText(c);
                  const isVariable = c.label === "variable_candidate";
                  return (
                    <tr
                      key={c.id}
                      className="border-t hairline align-top transition-colors hover:bg-mist-100/[0.035]"
                    >
                      <td className="py-3.5 pl-5 pr-3">
                        <Link
                          href={`/candidates/${c.id}`}
                          className="font-display text-[1.2rem] leading-none text-mist-50 underline-offset-4 transition-colors hover:text-signal-300 hover:underline"
                        >
                          {c.id}
                        </Link>
                        <p className="tnum mt-1.5 text-[11px] text-mist-500">TIC {c.tic}</p>
                        {c.n_sectors > 2 && c.baseline_years != null && (
                          <p className="tnum mt-0.5 text-[11px] text-mist-500">
                            {c.n_sectors} sectors · {fmtNum(c.baseline_years, 1)} yr
                          </p>
                        )}
                      </td>
                      <td className="px-3 py-3.5">
                        <span
                          className={cx(
                            "inline-flex whitespace-nowrap rounded-full border px-2 py-0.5 text-[11px] font-semibold",
                            meta.chip,
                          )}
                        >
                          {meta.name}
                        </span>
                        <p className={cx("mt-1 text-[11px] font-semibold", conf.className)}>{conf.label}</p>
                      </td>
                      <td className="tnum px-3 py-3.5 text-sm text-mist-100">{fmtPeriod(period)}</td>
                      <td className="tnum px-3 py-3.5 text-sm text-mist-100" title={depth.hint}>
                        {depth.text}
                      </td>
                      <td className="tnum px-3 py-3.5 text-sm text-mist-100">
                        {isVariable || c.signal.snr == null ? "—" : fmtNum(c.signal.snr, 1)}
                      </td>
                      <td className="tnum hidden px-3 py-3.5 text-sm text-mist-100 xl:table-cell">
                        {isVariable ? "—" : fmtRadius(c.planet_if_on_target.radius_rearth)}
                      </td>
                      <td className="hidden px-3 py-3.5 pr-5 text-xs leading-relaxed md:table-cell">
                        <FlagSummary c={c} />
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <ul className="lg:hidden">
            {filtered.slice(0, limit).map((c) => {
              const meta = labelMeta(c.label);
              const conf = confidenceMeta(c.confidence);
              const period = c.signal.period_days ?? c.ls_period;
              const depth = depthText(c);
              const isVariable = c.label === "variable_candidate";
              return (
                <li key={c.id} className="border-t hairline first:border-t-0">
                  <Link href={`/candidates/${c.id}`} className="block px-4 py-4 transition-colors hover:bg-mist-100/[0.035]">
                    <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                      <span
                        className={cx(
                          "inline-flex whitespace-nowrap rounded-full border px-2 py-0.5 text-[11px] font-semibold",
                          meta.chip,
                        )}
                      >
                        {meta.name}
                      </span>
                      <span className={cx("text-[11px] font-semibold", conf.className)}>{conf.label}</span>
                    </div>
                    <div className="mt-2 flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
                      <span className="font-display text-[1.25rem] leading-none text-mist-50">{c.id}</span>
                      <span className="tnum text-[11px] text-mist-500">TIC {c.tic}</span>
                    </div>
                    {c.n_sectors > 2 && c.baseline_years != null && (
                      <p className="tnum mt-1.5 text-[11px] text-mist-500">
                        {c.n_sectors} sectors · {fmtNum(c.baseline_years, 1)} yr
                      </p>
                    )}
                    <dl className="mt-3 grid grid-cols-3 gap-2 border-t hairline pt-2.5">
                      <div>
                        <dt className="text-[10px] text-mist-500">Period</dt>
                        <dd className="tnum mt-0.5 text-sm text-mist-100">{fmtPeriod(period)}</dd>
                      </div>
                      <div>
                        <dt className="text-[10px] text-mist-500">Depth</dt>
                        <dd className="tnum mt-0.5 text-sm text-mist-100" title={depth.hint}>
                          {depth.text}
                        </dd>
                      </div>
                      <div>
                        <dt className="text-[10px] text-mist-500">BLS SNR</dt>
                        <dd className="tnum mt-0.5 text-sm text-mist-100">
                          {isVariable || c.signal.snr == null ? "—" : fmtNum(c.signal.snr, 1)}
                        </dd>
                      </div>
                    </dl>
                    <div className="mt-2.5 text-[11px] leading-relaxed">
                      <FlagSummary c={c} />
                    </div>
                  </Link>
                </li>
              );
            })}
          </ul>
          </>
        )}
        {filtered.length > limit && (
          <div className="border-t hairline px-5 py-4 text-center">
            <button
              type="button"
              onClick={() => setLimit((n) => n + PAGE)}
              className="rounded-full border border-mist-200/20 px-4 py-2 text-sm font-semibold text-mist-100 transition-colors hover:border-signal-400/50 hover:text-signal-300"
            >
              Show {Math.min(PAGE, filtered.length - limit)} more of {filtered.length - limit} remaining
            </button>
          </div>
        )}
      </div>

      <p className="mt-3 text-xs text-mist-500">
        Showing {Math.min(limit, filtered.length)} of {filtered.length} matching signals ({candidates.length} in total).
        &ldquo;Strong&rdquo; or &ldquo;moderate&rdquo; describes the automatic checks, not confirmation. Every
        candidate needs independent follow-up.
      </p>
    </div>
  );
}
