// Pure comparison between the newest run-history snapshot and visible payload
// hashes. Used by the dashboard layout and by the payload-version Node test.

export type PayloadHashInfo = { sha256?: string; bytes?: number };

export type HistoryComparison = {
  in_sync: boolean;
  issues: string[];
  changed_payloads: string[];
};

export function comparePayloadHashes(
  recorded: Record<string, PayloadHashInfo | undefined> | null | undefined,
  current: Record<string, PayloadHashInfo>,
  hasSnapshot = true,
): HistoryComparison {
  const rec = recorded ?? {};
  const issues: string[] = [];
  const changed = new Set<string>();
  if (!hasSnapshot) {
    for (const name of Object.keys(current).sort()) {
      issues.push(`${name}: present on disk but no run-history snapshot exists`);
      changed.add(name);
    }
  }
  const names = Array.from(new Set([...Object.keys(current), ...Object.keys(rec)])).sort();
  for (const name of names) {
    const cur = current[name];
    const old = rec[name];
    if (!cur) {
      issues.push(`${name}: recorded in the latest snapshot but missing on disk`);
      changed.add(name);
    } else if (!old) {
      issues.push(`${name}: present on disk but missing from the latest snapshot`);
      changed.add(name);
    } else if (cur.sha256 !== old.sha256) {
      issues.push(`${name}: on-disk sha256 ${cur.sha256} differs from latest snapshot ${old.sha256}`);
      changed.add(name);
    } else if (cur.bytes !== old.bytes) {
      issues.push(`${name}: on-disk size ${cur.bytes} differs from latest snapshot ${old.bytes}`);
      changed.add(name);
    }
  }
  return {
    in_sync: issues.length === 0,
    issues,
    changed_payloads: Array.from(changed).sort(),
  };
}
