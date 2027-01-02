import Link from "next/link";
import type { WhatWouldQualifyView } from "@/lib/evidence";

function fmt(value: number | null): string {
  return value == null ? "missing" : String(value);
}

function ClassificationList({ rows }: { rows: Array<{ classification: string; count: number }> }) {
  if (!rows.length) return <span>none</span>;
  return (
    <>
      {rows.map((row, index) => (
        <span key={row.classification}>
          {index > 0 ? ", " : ""}
          <span className="font-mono text-mist-200">{row.count}</span> {row.classification}
        </span>
      ))}
    </>
  );
}

export function WhatWouldQualify({ view }: { view: WhatWouldQualifyView }) {
  return (
    <section
      data-testid="what-would-qualify"
      className="panel min-w-0 rounded-2xl p-5 sm:p-6"
    >
      <p className="text-[11px] font-semibold uppercase tracking-[0.16em] text-signal-300">
        Rule, not a promise
      </p>
      <h2 className="mt-1 font-display text-2xl text-mist-50">What would qualify</h2>
      <p
        data-testid="qualify-rule-text"
        className="mt-3 break-words text-sm leading-relaxed text-mist-200"
      >
        {view.ruleText}
      </p>

      <div className="mt-4 grid grid-cols-2 gap-2 sm:grid-cols-4">
        <div className="min-w-0 rounded-xl border hairline bg-night-950/40 p-3">
          <p className="text-[10px] uppercase tracking-wide text-mist-500">Queue entries</p>
          <p data-testid="qualify-queue-entries" className="tnum mt-0.5 font-display text-2xl text-mist-50">
            {view.queueEntries}
          </p>
          <p className="text-[11px] text-mist-400">review_queue.json entries</p>
        </div>
        <div className="min-w-0 rounded-xl border hairline bg-night-950/40 p-3">
          <p className="text-[10px] uppercase tracking-wide text-mist-500">Queue single-transit</p>
          <p data-testid="qualify-queue-single" className="tnum mt-0.5 font-display text-2xl text-mist-50">
            {view.queueSingleTransit}
          </p>
          <p className="text-[11px] text-mist-400">classification single_transit_candidate</p>
        </div>
        <div className="min-w-0 rounded-xl border hairline bg-night-950/40 p-3">
          <p className="text-[10px] uppercase tracking-wide text-mist-500">New lower-threshold dips</p>
          <p data-testid="qualify-new-dips" className="tnum mt-0.5 font-display text-2xl text-mist-50">
            {view.newDips}
          </p>
          <p className="text-[11px] text-mist-400">secondlook.json new_events</p>
        </div>
        <div className="min-w-0 rounded-xl border hairline bg-night-950/40 p-3">
          <p className="text-[10px] uppercase tracking-wide text-mist-500">New single-transit dips</p>
          <p data-testid="qualify-new-single" className="tnum mt-0.5 font-display text-2xl text-mist-50">
            {view.newSingleDips}
          </p>
          <p className="text-[11px] text-mist-400">secondlook.json count</p>
        </div>
      </div>

      <div className="mt-3 space-y-1 break-words text-xs leading-relaxed text-mist-400">
        <p>
          <span className="font-semibold text-mist-300">Queue entries by classification:</span>{" "}
          <ClassificationList rows={view.queueClassifications} />
        </p>
        <p>
          <span className="font-semibold text-mist-300">New dips by classification:</span>{" "}
          <ClassificationList rows={view.newDipClassifications} />
        </p>
      </div>

      {view.rows.length > 0 && (
        <div className="mt-4">
          <p className="text-xs font-semibold text-mist-200">
            Ranked single-transit candidates in longsearch.json
          </p>
          <ul className="mt-2 space-y-2">
            {view.rows.map((row) => (
              <li
                key={`${row.id}-${row.sector ?? "none"}`}
                data-testid={`qualify-row-${row.id}`}
                className="min-w-0 rounded-xl border hairline bg-night-950/40 p-3 text-xs"
              >
                <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                  {row.evidenceAvailable ? (
                    <Link
                      href={`/candidates/${row.id}/evidence`}
                      className="link-underline font-mono font-semibold text-mist-100"
                    >
                      {row.id}
                    </Link>
                  ) : (
                    <span className="font-mono font-semibold text-mist-100">{row.id}</span>
                  )}
                  <span className="text-mist-400">Sector {fmt(row.sector)}</span>
                  <span className="text-mist-400">Rank {fmt(row.rank)}</span>
                  <span className="rounded-full border hairline px-2 py-0.5 font-mono text-[10px] text-mist-300">
                    {row.classification}
                  </span>
                  {row.pixelVerdict && (
                    <span className="rounded-full border hairline px-2 py-0.5 font-mono text-[10px] text-mist-300">
                      pixel {row.pixelVerdict}
                    </span>
                  )}
                  {!row.evidenceAvailable && (
                    <span className="text-[10px] text-mist-500">no candidate evidence page</span>
                  )}
                </div>
                <p
                  data-testid={`qualify-shortfall-${row.id}`}
                  className="mt-1.5 break-words leading-relaxed text-mist-300"
                >
                  {row.shortfall}
                </p>
              </li>
            ))}
          </ul>
        </div>
      )}

      {view.thisCandidate && (
        <div
          data-testid="qualify-this-candidate"
          className="mt-4 min-w-0 rounded-xl border hairline bg-night-950/40 p-3 text-xs"
        >
          <p className="font-semibold text-mist-200">
            This candidate:{" "}
            <span className="font-mono">{view.thisCandidate.id}</span>{" "}
            <span className="font-normal text-mist-400">({view.thisCandidate.label})</span>
          </p>
          <p data-testid="qualify-this-shortfall" className="mt-1 break-words leading-relaxed text-mist-300">
            {view.thisCandidate.shortfall}
          </p>
        </div>
      )}

      <p
        data-testid="qualify-not-promise"
        className="mt-4 break-words text-xs font-semibold leading-relaxed text-mist-200"
      >
        {view.notPromise}
      </p>
      <p className="mt-1 break-words text-[11px] leading-relaxed text-mist-500">{view.sourceNote}</p>
    </section>
  );
}
