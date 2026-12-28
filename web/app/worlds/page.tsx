import type { Metadata } from "next";
import Link from "next/link";
import { getRecentPlanets, getSummary } from "@/lib/data";
import { WorldsExplorer } from "@/components/WorldsExplorer";
import { fmtCompact, fmtDist, fmtMass, fmtNum, fmtPeriod, fmtRadius } from "@/lib/format";
import type { RecentPlanet } from "@/lib/types";

export const metadata: Metadata = {
  title: "New worlds confirmed in 2025–2026",
  description:
    "A reference catalogue of planets confirmed in 2025–2026 and listed in the NASA Exoplanet Archive. None were discovered by OpenSpace Observatory.",
};

function pick(planets: RecentPlanet[], fn: (p: RecentPlanet) => number | null, mode: "min" | "max") {
  let best: RecentPlanet | null = null;
  let bestVal: number | null = null;
  for (const p of planets) {
    const v = fn(p);
    if (v === null || !Number.isFinite(v)) continue;
    if (bestVal === null || (mode === "min" ? v < bestVal : v > bestVal)) {
      bestVal = v;
      best = p;
    }
  }
  return { planet: best, value: bestVal };
}

export default function WorldsPage() {
  const recent = getRecentPlanets();
  const summary = getSummary();

  if (!recent || !recent.planets.length) {
    return (
      <div className="paper-section min-h-[60vh]">
        <div className="mx-auto max-w-3xl px-5 py-24 sm:px-8">
          <h1 className="font-display text-5xl text-paper-ink">Catalogue not built yet.</h1>
          <p className="mt-4 text-paper-muted">Run the report stage to fetch the recent confirmed planets.</p>
        </div>
      </div>
    );
  }

  const planets = [...recent.planets].sort((a, b) =>
    String(b.disc_pubdate ?? "").localeCompare(String(a.disc_pubdate ?? "")),
  );
  const totalArchive = summary?.catalogues.confirmed_planets_total ?? null;
  const latest = planets[0];
  const nearest = pick(planets, (p) => (p.sy_dist && p.sy_dist > 0 ? p.sy_dist : null), "min");
  const smallest = pick(planets, (p) => (p.pl_rade && p.pl_rade > 0 ? p.pl_rade : null), "min");
  const mostMassive = pick(planets, (p) => (p.pl_bmasse && p.pl_bmasse > 0 ? p.pl_bmasse : null), "max");

  const facilityBars = recent.by_facility.slice(0, 8);
  const methodBars = recent.by_method.slice(0, 8);
  const maxFacility = Math.max(1, ...facilityBars.map((f) => f.count));
  const maxMethod = Math.max(1, ...methodBars.map((m) => m.count));

  const years = recent.by_year.map((y) => `${fmtNum(y.count)} in ${y.year}`).join(" · ");

  const highlights: Array<{
    kicker: string;
    planet: RecentPlanet | null;
    stat: string;
    detail: string;
  }> = [
    {
      kicker: "Latest addition",
      planet: latest,
      stat: latest?.disc_pubdate ?? "—",
      detail: latest ? `${latest.discoverymethod ?? "Method unknown"} · ${latest.disc_facility ?? "Facility unknown"}` : "",
    },
    {
      kicker: "Nearest to Earth",
      planet: nearest.planet,
      stat: nearest.value !== null ? fmtDist(nearest.value) : "—",
      detail: nearest.planet ? `${nearest.planet.pl_name} around ${nearest.planet.hostname ?? "its star"}` : "",
    },
    {
      kicker: "Smallest radius",
      planet: smallest.planet,
      stat: smallest.planet ? fmtRadius(smallest.planet.pl_rade) : "—",
      detail: smallest.planet
        ? `${smallest.planet.pl_name} · orbit ${fmtPeriod(smallest.planet.pl_orbper)}`
        : "",
    },
    {
      kicker: "Highest mass",
      planet: mostMassive.planet,
      stat: mostMassive.planet ? fmtMass(mostMassive.planet.pl_bmasse) : "—",
      detail: mostMassive.planet
        ? `${mostMassive.planet.pl_name} · ${fmtDist(mostMassive.planet.sy_dist)} away`
        : "",
    },
  ];

  return (
    <div className="paper-section border-b border-night-950/15">
      <div className="mx-auto max-w-7xl px-5 py-14 sm:px-8 sm:py-16">
        {/* Title */}
        <div className="grid gap-8 lg:grid-cols-12">
          <div className="lg:col-span-7">
            <p className="text-[13px] font-semibold text-[#8a4d00]">
              NASA Exoplanet Archive · confirmed planets only
            </p>
            <h1 className="mt-3 font-display text-[2.65rem] leading-[1.03] text-paper-ink sm:text-6xl">
              New worlds, confirmed by others.
            </h1>
            <p className="mt-5 max-w-2xl text-[1.02rem] leading-relaxed text-paper-muted">
              With discovery years 2025 and 2026, the NASA Exoplanet Archive lists{" "}
              <strong className="text-paper-ink">{fmtNum(recent.count)}</strong> confirmed planets from teams using
              TESS, Gaia, JWST, ground-based telescopes and other facilities. They are listed here as context for
              our own search. <strong className="text-paper-ink">None of them were discovered by OpenSpace
              Observatory</strong>, and our candidates are not part of this count.
            </p>
            <p className="mt-3 text-sm text-paper-muted">
              {years}
              {totalArchive ? ` · ${fmtNum(totalArchive)} confirmed planets in the full archive` : ""}
            </p>
          </div>

          <div className="lg:col-span-5">
            <div className="rounded-2xl border border-paper-ink/15 bg-paper-50/70 p-5 sm:p-6">
              <p className="font-display text-2xl text-paper-ink">How to read this list</p>
              <ul className="mt-3 space-y-2.5 text-sm leading-relaxed text-paper-muted">
                <li>
                  A planet enters this list when the archive gives it a discovery year of 2025 or 2026 and records
                  it as confirmed. Candidates and unconfirmed signals are not included.
                </li>
                <li>
                  Discovery year and publication date come from the archive. Dates shown in the table are
                  publication dates.
                </li>
                <li>
                  Radius, mass and distance are shown only when the archive has a published value. Many planets
                  have no measured mass.
                </li>
              </ul>
              <a
                href="https://exoplanetarchive.ipac.caltech.edu/"
                target="_blank"
                rel="noopener noreferrer"
                className="mt-4 inline-block text-sm font-semibold text-paper-ink underline decoration-paper-ink/30 underline-offset-4 hover:decoration-paper-ink"
              >
                Open the NASA Exoplanet Archive
              </a>
            </div>
          </div>
        </div>

        {/* Highlights */}
        <div className="mt-10 grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
          {highlights.map((h) => (
            <div key={h.kicker} className="rounded-2xl border border-paper-ink/15 bg-paper-50/60 p-5">
              <p className="text-xs font-semibold text-paper-muted">{h.kicker}</p>
              {h.planet ? (
                <>
                  <p className="tnum mt-2 font-display text-[1.9rem] leading-none text-paper-ink">{h.stat}</p>
                  <a
                    href={h.planet.archive_url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="mt-3 inline-block font-semibold text-paper-ink underline decoration-paper-ink/25 underline-offset-4 hover:decoration-paper-ink"
                  >
                    {h.planet.pl_name}
                  </a>
                  <p className="mt-1 text-xs leading-relaxed text-paper-muted">{h.detail}</p>
                </>
              ) : (
                <p className="mt-2 text-sm text-paper-muted">No value in the archive.</p>
              )}
            </div>
          ))}
        </div>

        {/* Who found them */}
        <div className="mt-12 grid gap-8 lg:grid-cols-2">
          <div>
            <h2 className="font-display text-[1.8rem] text-paper-ink">Who confirmed them</h2>
            <p className="mt-1 text-sm text-paper-muted">Top discovery facilities, 2025–2026 additions.</p>
            <ul className="mt-4 space-y-3">
              {facilityBars.map((f) => (
                <li key={f.facility}>
                  <div className="flex items-baseline justify-between gap-3 text-sm">
                    <span className="text-paper-ink">{f.facility}</span>
                    <span className="tnum text-paper-muted">{f.count}</span>
                  </div>
                  <div className="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-paper-ink/10">
                    <div
                      className="h-full rounded-full bg-paper-ink"
                      style={{ width: `${Math.max(3, (f.count / maxFacility) * 100)}%` }}
                    />
                  </div>
                </li>
              ))}
            </ul>
          </div>
          <div>
            <h2 className="font-display text-[1.8rem] text-paper-ink">How they were found</h2>
            <p className="mt-1 text-sm text-paper-muted">Discovery methods, 2025–2026 additions.</p>
            <ul className="mt-4 space-y-3">
              {methodBars.map((m) => (
                <li key={m.method}>
                  <div className="flex items-baseline justify-between gap-3 text-sm">
                    <span className="text-paper-ink">{m.method}</span>
                    <span className="tnum text-paper-muted">{m.count}</span>
                  </div>
                  <div className="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-paper-ink/10">
                    <div
                      className="h-full rounded-full bg-[#9a5a05]"
                      style={{ width: `${Math.max(3, (m.count / maxMethod) * 100)}%` }}
                    />
                  </div>
                </li>
              ))}
            </ul>
          </div>
        </div>

        {/* Full explorer */}
        <div className="mt-14">
          <div className="flex flex-wrap items-end justify-between gap-3">
            <div>
              <h2 className="font-display text-4xl text-paper-ink sm:text-[2.6rem]">Browse the catalogue</h2>
              <p className="mt-2 max-w-2xl text-sm leading-relaxed text-paper-muted">
                Every 2025–2026 confirmed planet in the snapshot. Select any planet name to open its page on the
                NASA Exoplanet Archive.
              </p>
            </div>
            <p className="text-xs text-paper-muted">
              Snapshot built {recent.generated_at.slice(0, 10)} · Source: {recent.source}
            </p>
          </div>
          <div className="mt-6">
            <WorldsExplorer planets={planets} />
          </div>
        </div>

        <div className="mt-10 flex flex-wrap items-center justify-between gap-4 border-t border-paper-ink/15 pt-6 text-sm text-paper-muted">
          <p>
            Looking for signals that are <em>not</em> confirmed yet?{" "}
            <Link href="/#candidates" className="font-semibold text-paper-ink underline decoration-paper-ink/30 underline-offset-4">
              Browse the OSO candidate list
            </Link>
            .
          </p>
          <p className="text-xs">
            Radius in Earth radii · mass in Earth or Jupiter masses · orbit in days · distance in parsecs.
          </p>
        </div>
      </div>
    </div>
  );
}
