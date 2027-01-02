import type { Metadata } from "next";
import Link from "next/link";
import { getManifestCheck, getRunHistory } from "@/lib/data";
import type { RunHistoryRankingRow } from "@/lib/types";

export const metadata: Metadata = {
  title: "What changed since last run",
  description:
    "Compare the two newest OpenSpace Observatory runs: ranking moves, count changes and payload hashes.",
};

type CountChange = { key: string; before: number | null; after: number | null };
type HashChange = {
  name: string;
  before: string | null;
  after: string | null;
  beforeBytes: number | null;
  afterBytes: number | null;
};

function rankingByKey(rows: RunHistoryRankingRow[] | undefined): Map<string, RunHistoryRankingRow> {
  const map = new Map<string, RunHistoryRankingRow>();
  for (const row of rows ?? []) {
    const key = String(row.id ?? `rank-${row.rank}`);
    if (!map.has(key)) map.set(key, row);
  }
  return map;
}

function fmt(value: number | null | undefined): string {
  if (value === null || value === undefined) return "—";
  if (Number.isInteger(value)) return value.toLocaleString("en-US");
  return value.toLocaleString("en-US", { maximumFractionDigits: 4 });
}

function fmtScore(value: number | null | undefined): string {
  if (value === null || value === undefined) return "—";
  return value.toFixed(3);
}

function deltaText(before: number | null, after: number | null): string {
  if (before === null || after === null) return before === after ? "0" : "new/missing";
  const delta = after - before;
  const sign = delta > 0 ? "+" : "";
  return `${sign}${fmt(delta)}`;
}

function shortHash(hash: string | null): string {
  if (!hash) return "—";
  return hash.slice(0, 12);
}

export default function ChangesPage() {
  const history = getRunHistory();
  const manifestCheck = getManifestCheck();
  const manifest = manifestCheck.manifest;
  const bundleHash = manifestCheck.actual_bundle_sha256 ?? manifest?.bundle_sha256 ?? null;
  const runs = history?.runs ?? [];
  const latest = runs.length ? runs[runs.length - 1] : null;
  const previous = runs.length > 1 ? runs[runs.length - 2] : null;

  const prevRanking = rankingByKey(previous?.ranking);
  const nextRanking = rankingByKey(latest?.ranking);
  const rankingAdded: RunHistoryRankingRow[] = [];
  const rankingRemoved: RunHistoryRankingRow[] = [];
  const rankingMoves: Array<{
    id: string;
    before: RunHistoryRankingRow;
    after: RunHistoryRankingRow;
    rankBefore: number | null;
    rankAfter: number | null;
    scoreBefore: number | null;
    scoreAfter: number | null;
  }> = [];
  for (const [id, after] of nextRanking) {
    const before = prevRanking.get(id);
    if (!before) {
      rankingAdded.push(after);
      continue;
    }
    const moved = before.rank !== after.rank;
    const scoreChanged =
      (before.score ?? null) !== (after.score ?? null) ||
      (before.score_low ?? null) !== (after.score_low ?? null) ||
      (before.score_high ?? null) !== (after.score_high ?? null) ||
      (before.kind ?? null) !== (after.kind ?? null) ||
      (before.evidence_fingerprint ?? null) !== (after.evidence_fingerprint ?? null) ||
      (before.period_days ?? null) !== (after.period_days ?? null);
    if (moved || scoreChanged) {
      rankingMoves.push({
        id,
        before,
        after,
        rankBefore: before.rank ?? null,
        rankAfter: after.rank ?? null,
        scoreBefore: before.score ?? null,
        scoreAfter: after.score ?? null,
      });
    }
  }
  for (const [id, before] of prevRanking) {
    if (!nextRanking.has(id)) rankingRemoved.push(before);
  }
  rankingMoves.sort((a, b) => (a.rankAfter ?? 999) - (b.rankAfter ?? 999));

  const prevCounts = previous?.counts ?? {};
  const nextCounts = latest?.counts ?? {};
  const countKeys = Array.from(new Set([...Object.keys(prevCounts), ...Object.keys(nextCounts)])).sort();
  const countChanges: CountChange[] = [];
  for (const key of countKeys) {
    const before = key in prevCounts ? prevCounts[key] : null;
    const after = key in nextCounts ? nextCounts[key] : null;
    if (before !== after) countChanges.push({ key, before, after });
  }

  const prevHashes = previous?.payload_hashes ?? {};
  const nextHashes = latest?.payload_hashes ?? {};
  const hashNames = Array.from(new Set([...Object.keys(prevHashes), ...Object.keys(nextHashes)])).sort();
  const hashChanges: HashChange[] = [];
  for (const name of hashNames) {
    const b = prevHashes[name];
    const a = nextHashes[name];
    const bHash = b?.sha256 ?? null;
    const aHash = a?.sha256 ?? null;
    if (bHash !== aHash) {
      hashChanges.push({
        name,
        before: bHash,
        after: aHash,
        beforeBytes: b?.bytes ?? null,
        afterBytes: a?.bytes ?? null,
      });
    }
  }
  const unchangedHashes = hashNames.length - hashChanges.length;

  const hasComparison = Boolean(previous && latest);
  const nothingChanged =
    hasComparison &&
    !rankingAdded.length &&
    !rankingRemoved.length &&
    !rankingMoves.length &&
    !countChanges.length &&
    !hashChanges.length;

  return (
    <div className="mx-auto max-w-7xl px-5 py-10 sm:px-8">
      <p className="eyebrow text-signal-300">Run history</p>
      <h1 className="mt-2 font-display text-4xl text-mist-50 sm:text-5xl">What changed since last run</h1>
      <p className="mt-3 max-w-3xl text-sm leading-relaxed text-mist-300">
        Each pipeline run that changes a shared payload appends one snapshot: the candidate ranking,
        numeric counts and SHA-256 hashes of every shared payload. This page compares the two newest
        snapshots. A changed hash means the bytes of a payload changed, even when a displayed count
        stayed the same. No entry is a planet confirmation.
      </p>

      <section
        id="provenance-manifest"
        className="card mt-8 scroll-mt-24 p-5"
        data-testid="provenance-manifest"
      >
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <p className="eyebrow text-signal-300">Provenance manifest</p>
            <h2 className="mt-1 font-display text-2xl text-mist-50">One hash for the results bundle</h2>
          </div>
          <span
            data-testid="manifest-status"
            className={`rounded-full border px-2.5 py-0.5 text-[11px] font-semibold ${
              manifestCheck.matches
                ? "border-mint-300/40 bg-mint-300/10 text-mint-200"
                : "border-coral-400/40 bg-coral-400/10 text-coral-200"
            }`}
          >
            {manifestCheck.matches ? "Manifest matches visible payloads" : "Manifest check failed"}
          </span>
        </div>
        <p className="mt-2 text-sm leading-relaxed text-mist-300">
          The bundle hash covers every shared results payload, including the run history. Any payload
          change changes this one hash. A missing payload or a changed byte is shown as a mismatch,
          not hidden.
        </p>
        {bundleHash ? (
          <p className="mt-3 break-all rounded-lg border hairline bg-night-950/50 px-3 py-2 font-mono text-xs text-mist-100">
            Bundle SHA-256:{" "}
            <span data-testid="manifest-bundle-hash">{bundleHash}</span>
          </p>
        ) : (
          <p className="mt-3 text-sm text-coral-200" data-testid="manifest-missing">
            manifest.json is missing or failed the payload check. Run <code>oso manifest --write</code>.
          </p>
        )}
        {manifest ? (
          <p className="mt-2 text-xs text-mist-400" data-testid="manifest-meta">
            Generated {manifest.generated_at} · {manifest.n_files} files · {" "}
            {fmt(manifest.bundle_bytes)} bytes · sorted name + SHA-256 + byte size
          </p>
        ) : null}
        {manifestCheck.issues.length > 0 ? (
          <ul className="mt-3 list-disc space-y-1 pl-5 text-xs text-coral-200" data-testid="manifest-issues">
            {manifestCheck.issues.map((issue, idx) => (
              <li key={idx} className="break-words">{issue}</li>
            ))}
          </ul>
        ) : null}
        {manifest ? (
          <details className="mt-4 rounded-lg border hairline bg-night-950/40 p-3" data-testid="manifest-files">
            <summary className="cursor-pointer text-sm font-semibold text-mist-100">
              Manifest files ({manifest.files.length})
            </summary>
            <ul className="mt-2 space-y-1 text-xs text-mist-200">
              {[...manifest.files].sort((a, b) => a.name.localeCompare(b.name)).map((row) => (
                <li key={row.name} className="break-all font-mono">
                  {row.name}: {row.sha256} · {fmt(row.bytes)} bytes
                </li>
              ))}
            </ul>
          </details>
        ) : null}
      </section>

      {!history || !latest ? (
        <section className="card mt-8 p-5" data-testid="changes-empty">
          <h2 className="text-lg font-semibold text-mist-100">No run history yet</h2>
          <p className="mt-2 text-sm text-mist-300">
            The run history payload is missing or has no snapshots. Run the pipeline again to write{" "}
            <code>run_history.json</code>. The payload check banner above gives the exact error if the
            file is invalid.
          </p>
        </section>
      ) : (
        <>
          <section className="mt-8 grid gap-3 sm:grid-cols-2" data-testid="changes-meta">
            <div className="card p-4">
              <p className="text-xs uppercase tracking-wide text-mist-400">Current snapshot</p>
              <p className="mt-1 break-words text-sm text-mist-100">{latest.recorded_at}</p>
              <p className="mt-1 text-xs text-mist-400">schema v{latest.schema_version}</p>
            </div>
            <div className="card p-4">
              <p className="text-xs uppercase tracking-wide text-mist-400">Previous snapshot</p>
              <p className="mt-1 break-words text-sm text-mist-100">
                {previous ? previous.recorded_at : "No earlier snapshot recorded"}
              </p>
              <p className="mt-1 text-xs text-mist-400">
                {previous ? `schema v${previous.schema_version}` : "Run the pipeline again to compare"}
              </p>
            </div>
          </section>

          {!hasComparison ? (
            <section className="card mt-6 p-5" data-testid="changes-first-run">
              <h2 className="text-lg font-semibold text-mist-100">First snapshot recorded</h2>
              <p className="mt-2 text-sm text-mist-300">
                There is only one snapshot in <code>run_history.json</code>, so there is nothing to
                compare yet. The next run that changes a shared payload adds a second snapshot.
              </p>
            </section>
          ) : nothingChanged ? (
            <section className="card mt-6 p-5" data-testid="changes-no-diff">
              <h2 className="text-lg font-semibold text-mist-100">No differences between the two newest snapshots</h2>
              <p className="mt-2 text-sm text-mist-300">
                Ranking, counts and all {hashNames.length} payload hashes match the previous snapshot.
              </p>
            </section>
          ) : null}

          <section className="mt-8" data-testid="changes-ranking">
            <h2 className="font-display text-2xl text-mist-50">Ranking</h2>
            {!hasComparison ? (
              <p className="mt-2 text-sm text-mist-300">
                Latest ranking has {latest.ranking.length} row{latest.ranking.length === 1 ? "" : "s"}. No
                previous snapshot is available for a difference.
              </p>
            ) : (
              <>
                <p className="mt-2 text-sm text-mist-300">
                  Added: {rankingAdded.length} · Removed: {rankingRemoved.length} · Moved or rescored:{" "}
                  {rankingMoves.length} · Unchanged:{" "}
                  {Math.max(0, nextRanking.size - rankingAdded.length - rankingMoves.length)}
                </p>
                {rankingAdded.length > 0 ? (
                  <div className="card mt-4 overflow-x-auto p-4">
                    <h3 className="text-sm font-semibold text-emerald-200">Added to the ranking</h3>
                    <ul className="mt-2 space-y-1 text-sm text-mist-200">
                      {rankingAdded.map((row) => (
                        <li key={String(row.id)} className="break-words">
                          <Link href={`/events/${row.id}`} className="underline decoration-mist-500 underline-offset-2">
                            {row.id}
                          </Link>{" "}
                          at rank {fmt(row.rank)} · score {fmtScore(row.score)} · {row.kind ?? "unknown kind"}
                        </li>
                      ))}
                    </ul>
                  </div>
                ) : null}
                {rankingRemoved.length > 0 ? (
                  <div className="card mt-4 overflow-x-auto p-4">
                    <h3 className="text-sm font-semibold text-red-200">Removed from the ranking</h3>
                    <ul className="mt-2 space-y-1 text-sm text-mist-200">
                      {rankingRemoved.map((row) => (
                        <li key={String(row.id)} className="break-words">
                          {row.id} (was rank {fmt(row.rank)}, score {fmtScore(row.score)})
                        </li>
                      ))}
                    </ul>
                  </div>
                ) : null}
                {rankingMoves.length > 0 ? (
                  <div className="card mt-4 overflow-x-auto p-4">
                    <h3 className="text-sm font-semibold text-amber-200">Moved or rescored</h3>
                    <table className="mt-2 w-full min-w-[34rem] text-left text-sm">
                      <thead className="text-xs uppercase tracking-wide text-mist-400">
                        <tr>
                          <th className="py-1 pr-3">Star</th>
                          <th className="py-1 pr-3">Rank</th>
                          <th className="py-1 pr-3">Score</th>
                          <th className="py-1 pr-3">Score band</th>
                        </tr>
                      </thead>
                      <tbody>
                        {rankingMoves.map((row) => (
                          <tr key={row.id} className="border-t border-mist-200/10 align-top">
                            <td className="py-1.5 pr-3 break-words">
                              <Link href={`/events/${row.id}`} className="underline decoration-mist-500 underline-offset-2">
                                {row.id}
                              </Link>
                            </td>
                            <td className="py-1.5 pr-3 whitespace-nowrap">
                              {fmt(row.rankBefore)} → {fmt(row.rankAfter)}
                            </td>
                            <td className="py-1.5 pr-3 whitespace-nowrap">
                              {fmtScore(row.scoreBefore)} → {fmtScore(row.scoreAfter)}
                            </td>
                            <td className="py-1.5 pr-3 whitespace-nowrap text-mist-300">
                              {fmtScore(row.before.score_low)}–{fmtScore(row.before.score_high)} →{" "}
                              {fmtScore(row.after.score_low)}–{fmtScore(row.after.score_high)}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                ) : null}
                {rankingAdded.length + rankingRemoved.length + rankingMoves.length === 0 ? (
                  <p className="mt-2 text-sm text-mist-400">No ranking changes.</p>
                ) : null}
              </>
            )}
          </section>

          <section className="mt-10" data-testid="changes-counts">
            <h2 className="font-display text-2xl text-mist-50">Counts</h2>
            {!hasComparison ? (
              <p className="mt-2 text-sm text-mist-300">No previous snapshot is available for a difference.</p>
            ) : countChanges.length === 0 ? (
              <p className="mt-2 text-sm text-mist-300">No numeric count changes.</p>
            ) : (
              <div className="card mt-4 overflow-x-auto p-4">
                <table className="w-full min-w-[28rem] text-left text-sm">
                  <thead className="text-xs uppercase tracking-wide text-mist-400">
                    <tr>
                      <th className="py-1 pr-3">Count</th>
                      <th className="py-1 pr-3">Before</th>
                      <th className="py-1 pr-3">After</th>
                      <th className="py-1 pr-3">Change</th>
                    </tr>
                  </thead>
                  <tbody>
                    {countChanges.map((row) => (
                      <tr key={row.key} className="border-t border-mist-200/10 align-top">
                        <td className="py-1.5 pr-3 break-all font-mono text-xs text-mist-200">{row.key}</td>
                        <td className="py-1.5 pr-3 whitespace-nowrap">{fmt(row.before)}</td>
                        <td className="py-1.5 pr-3 whitespace-nowrap">{fmt(row.after)}</td>
                        <td className="py-1.5 pr-3 whitespace-nowrap">{deltaText(row.before, row.after)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          <section className="mt-10" data-testid="changes-hashes">
            <h2 className="font-display text-2xl text-mist-50">Payload hashes</h2>
            {!hasComparison ? (
              <div className="card mt-4 p-4">
                <p className="text-sm text-mist-300">
                  Latest snapshot hashes {Object.keys(latest.payload_hashes).length} shared payloads.
                </p>
                <ul className="mt-2 space-y-1 text-xs text-mist-200">
                  {Object.entries(latest.payload_hashes).sort(([a], [b]) => a.localeCompare(b)).map(([name, info]) => (
                    <li key={name} className="break-all font-mono">
                      {name}: {info.sha256} · {fmt(info.bytes)} bytes
                    </li>
                  ))}
                </ul>
              </div>
            ) : (
              <>
                <p className="mt-2 text-sm text-mist-300">
                  Changed or added or removed: {hashChanges.length} · Unchanged: {unchangedHashes}
                </p>
                {hashChanges.length === 0 ? (
                  <p className="mt-2 text-sm text-mist-300">All payload hashes match the previous snapshot.</p>
                ) : (
                  <div className="card mt-4 overflow-x-auto p-4">
                    <table className="w-full min-w-[36rem] text-left text-sm">
                      <thead className="text-xs uppercase tracking-wide text-mist-400">
                        <tr>
                          <th className="py-1 pr-3">Payload</th>
                          <th className="py-1 pr-3">Before SHA-256</th>
                          <th className="py-1 pr-3">After SHA-256</th>
                          <th className="py-1 pr-3">Bytes</th>
                        </tr>
                      </thead>
                      <tbody>
                        {hashChanges.map((row) => (
                          <tr key={row.name} className="border-t border-mist-200/10 align-top">
                            <td className="py-1.5 pr-3 break-all font-mono text-xs text-mist-200">{row.name}</td>
                            <td className="py-1.5 pr-3 break-all font-mono text-xs text-mist-300" title={row.before ?? undefined}>
                              {shortHash(row.before)}
                            </td>
                            <td className="py-1.5 pr-3 break-all font-mono text-xs text-mist-100" title={row.after ?? undefined}>
                              {shortHash(row.after)}
                            </td>
                            <td className="py-1.5 pr-3 whitespace-nowrap text-xs">
                              {fmt(row.beforeBytes)} → {fmt(row.afterBytes)}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
                <details className="card mt-4 p-4" data-testid="changes-all-hashes">
                  <summary className="cursor-pointer text-sm font-semibold text-mist-100">
                    All {Object.keys(latest.payload_hashes).length} payload hashes in the latest snapshot
                  </summary>
                  <ul className="mt-2 space-y-1 text-xs text-mist-200">
                    {Object.entries(latest.payload_hashes).sort(([a], [b]) => a.localeCompare(b)).map(([name, info]) => (
                      <li key={name} className="break-all font-mono">
                        {name}:{" "}
                        <span data-testid={`changes-hash-${name}`}>{info.sha256}</span> · {fmt(info.bytes)} bytes
                      </li>
                    ))}
                  </ul>
                </details>
              </>
            )}
          </section>
        </>
      )}
    </div>
  );
}
