"use client";

import { useMemo, useState } from "react";
import type { RecentPlanet } from "@/lib/types";
import { cx, fmtDist, fmtMass, fmtNum, fmtPeriod, fmtRadius } from "@/lib/format";

const PAGE = 40;

function uniqueSorted(values: Array<string | null>): string[] {
  return Array.from(new Set(values.filter((v): v is string => Boolean(v) && v !== "—"))).sort();
}

export function WorldsExplorer({ planets }: { planets: RecentPlanet[] }) {
  const [query, setQuery] = useState("");
  const [year, setYear] = useState<"all" | "2025" | "2026">("all");
  const [method, setMethod] = useState("all");
  const [facility, setFacility] = useState("all");
  const [limit, setLimit] = useState(PAGE);

  const methods = useMemo(() => uniqueSorted(planets.map((p) => p.discoverymethod)), [planets]);
  const facilities = useMemo(() => uniqueSorted(planets.map((p) => p.disc_facility)), [planets]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return planets.filter((p) => {
      if (year !== "all" && String(p.disc_year) !== year) return false;
      if (method !== "all" && p.discoverymethod !== method) return false;
      if (facility !== "all" && p.disc_facility !== facility) return false;
      if (
        q &&
        !p.pl_name.toLowerCase().includes(q) &&
        !(p.hostname ?? "").toLowerCase().includes(q) &&
        !String(p.tic ?? "").includes(q)
      ) {
        return false;
      }
      return true;
    });
  }, [planets, query, year, method, facility]);

  const shown = filtered.slice(0, limit);
  const hasFilters = Boolean(query.trim()) || year !== "all" || method !== "all" || facility !== "all";

  return (
    <div>
      <div className="flex flex-col gap-4">
        <div className="flex flex-wrap items-end gap-3">
          <div className="relative min-w-[220px] flex-1 sm:max-w-xs">
            <label htmlFor="world-search" className="sr-only">
              Search confirmed planets by planet name, star name or TIC number
            </label>
            <input
              id="world-search"
              type="search"
              value={query}
              onChange={(e) => {
                setQuery(e.target.value);
                setLimit(PAGE);
              }}
              placeholder="Search planet, star or TIC"
              className="w-full rounded-full border border-paper-ink/20 bg-paper-50/80 py-2 pl-4 pr-4 text-sm text-paper-ink placeholder:text-paper-muted/80 focus:border-paper-ink/60 focus:outline-none"
            />
          </div>

          <fieldset className="flex items-center gap-1 rounded-full border border-paper-ink/20 p-0.5 text-xs">
            <legend className="sr-only">Discovery year</legend>
            {(["all", "2025", "2026"] as const).map((y) => (
              <button
                key={y}
                type="button"
                onClick={() => {
                  setYear(y);
                  setLimit(PAGE);
                }}
                aria-pressed={year === y}
                className={cx(
                  "rounded-full px-3 py-1.5 transition-colors",
                  year === y ? "bg-paper-ink text-paper-50" : "text-paper-ink/70 hover:text-paper-ink",
                )}
              >
                {y === "all" ? "Both years" : y}
              </button>
            ))}
          </fieldset>

          <div>
            <label htmlFor="world-method" className="sr-only">
              Discovery method
            </label>
            <select
              id="world-method"
              value={method}
              onChange={(e) => {
                setMethod(e.target.value);
                setLimit(PAGE);
              }}
              className="rounded-full border border-paper-ink/20 bg-paper-50/80 py-2 pl-3.5 pr-8 text-sm text-paper-ink focus:border-paper-ink/60 focus:outline-none"
            >
              <option value="all">All methods</option>
              {methods.map((m) => (
                <option key={m} value={m}>
                  {m}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label htmlFor="world-facility" className="sr-only">
              Discovery facility
            </label>
            <select
              id="world-facility"
              value={facility}
              onChange={(e) => {
                setFacility(e.target.value);
                setLimit(PAGE);
              }}
              className="max-w-[220px] rounded-full border border-paper-ink/20 bg-paper-50/80 py-2 pl-3.5 pr-8 text-sm text-paper-ink focus:border-paper-ink/60 focus:outline-none"
            >
              <option value="all">All facilities</option>
              {facilities.map((f) => (
                <option key={f} value={f}>
                  {f}
                </option>
              ))}
            </select>
          </div>

          {hasFilters && (
            <button
              type="button"
              onClick={() => {
                setQuery("");
                setYear("all");
                setMethod("all");
                setFacility("all");
                setLimit(PAGE);
              }}
              className="text-sm font-semibold text-paper-ink underline decoration-paper-ink/30 underline-offset-4 hover:decoration-paper-ink"
            >
              Clear filters
            </button>
          )}
        </div>
        <p className="text-sm text-paper-muted" role="status">
          Showing {shown.length} of {filtered.length} planets
          {hasFilters ? ` (filtered from ${planets.length})` : ""}, newest first.
        </p>
      </div>

      <div className="mt-5 overflow-hidden rounded-2xl border border-paper-ink/15 bg-paper-50/70">
        {filtered.length === 0 ? (
          <div className="px-6 py-14 text-center">
            <p className="font-display text-2xl text-paper-ink">No planets match these filters.</p>
            <button
              type="button"
              onClick={() => {
                setQuery("");
                setYear("all");
                setMethod("all");
                setFacility("all");
                setLimit(PAGE);
              }}
              className="mt-5 rounded-full bg-paper-ink px-4 py-2 text-sm font-semibold text-paper-50"
            >
              Clear filters
            </button>
          </div>
        ) : (
          <div className="overflow-x-auto thin-scroll">
            <table className="w-full min-w-[880px] border-collapse text-left">
              <caption className="sr-only">
                Confirmed planets from the NASA Exoplanet Archive, discovery years 2025 to 2026.
              </caption>
              <thead>
                <tr className="text-[11px] font-semibold text-paper-muted">
                  <th scope="col" className="px-4 py-3 sm:px-5">Planet</th>
                  <th scope="col" className="px-3 py-3">Published</th>
                  <th scope="col" className="px-3 py-3">Method</th>
                  <th scope="col" className="px-3 py-3">Facility</th>
                  <th scope="col" className="px-3 py-3">Radius</th>
                  <th scope="col" className="px-3 py-3">Mass</th>
                  <th scope="col" className="px-3 py-3">Orbit</th>
                  <th scope="col" className="px-4 py-3 sm:px-5">Distance</th>
                </tr>
              </thead>
              <tbody>
                {shown.map((p, i) => (
                  <tr key={`${p.pl_name}-${p.disc_pubdate}-${i}`} className="border-t border-paper-ink/10 align-top">
                    <td className="px-4 py-3 sm:px-5">
                      <a
                        href={p.archive_url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="font-semibold text-paper-ink underline decoration-paper-ink/25 underline-offset-4 hover:decoration-paper-ink"
                      >
                        {p.pl_name}
                      </a>
                      <p className="mt-0.5 text-xs text-paper-muted">
                        {p.hostname ?? "—"}
                        {p.tic ? ` · TIC ${p.tic}` : ""}
                      </p>
                    </td>
                    <td className="tnum whitespace-nowrap px-3 py-3 text-sm text-paper-ink">
                      {p.disc_pubdate ?? "—"}
                    </td>
                    <td className="px-3 py-3 text-sm text-paper-ink">{p.discoverymethod ?? "—"}</td>
                    <td className="px-3 py-3 text-sm text-paper-ink">{p.disc_facility ?? "—"}</td>
                    <td className="tnum whitespace-nowrap px-3 py-3 text-sm text-paper-ink">{fmtRadius(p.pl_rade)}</td>
                    <td className="tnum whitespace-nowrap px-3 py-3 text-sm text-paper-ink">{fmtMass(p.pl_bmasse)}</td>
                    <td className="tnum whitespace-nowrap px-3 py-3 text-sm text-paper-ink">
                      {fmtPeriod(p.pl_orbper)}
                    </td>
                    <td className="tnum whitespace-nowrap px-4 py-3 text-sm text-paper-ink sm:px-5">
                      {fmtDist(p.sy_dist)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {shown.length < filtered.length && (
        <div className="mt-5 flex justify-center">
          <button
            type="button"
            onClick={() => setLimit((v) => v + PAGE)}
            className="rounded-full border border-paper-ink/25 px-5 py-2.5 text-sm font-semibold text-paper-ink transition-colors hover:bg-paper-ink/8"
          >
            Show {Math.min(PAGE, filtered.length - shown.length)} more of {filtered.length - shown.length} remaining
          </button>
        </div>
      )}
    </div>
  );
}
