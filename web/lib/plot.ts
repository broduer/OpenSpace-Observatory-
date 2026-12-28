// Small numeric helpers shared by the SVG charts.

export function niceTicks(min: number, max: number, count = 5): number[] {
  const span = max - min;
  if (!(span > 0) || !Number.isFinite(span)) return [min];
  const rawStep = span / Math.max(1, count);
  const mag = Math.pow(10, Math.floor(Math.log10(rawStep)));
  const err = rawStep / mag;
  let mult = 1;
  if (err >= 7.5) mult = 10;
  else if (err >= 3.5) mult = 5;
  else if (err >= 1.5) mult = 2;
  const step = mag * mult;
  const start = Math.ceil(min / step - 1e-9) * step;
  const out: number[] = [];
  for (let v = start; v <= max + step * 1e-9; v += step) {
    out.push(Number(v.toPrecision(12)));
    if (out.length > 40) break;
  }
  return out;
}

export function niceDomain(min: number, max: number, padFrac = 0.08): [number, number] {
  if (!Number.isFinite(min) || !Number.isFinite(max)) return [-1, 1];
  if (max <= min) {
    const d = Math.max(Math.abs(min) * 0.05, 1);
    return [min - d, max + d];
  }
  const pad = (max - min) * padFrac;
  return [min - pad, max + pad];
}

export function quantile(values: number[], q: number): number {
  if (!values.length) return 0;
  const sorted = [...values].sort((a, b) => a - b);
  const pos = (sorted.length - 1) * q;
  const lo = Math.floor(pos);
  const hi = Math.ceil(pos);
  if (lo === hi) return sorted[lo];
  return sorted[lo] + (sorted[hi] - sorted[lo]) * (pos - lo);
}

export function tickLabel(v: number, stepHint?: number): string {
  const abs = Math.abs(v);
  if (abs === 0) return "0";
  if (abs >= 1000) return v.toLocaleString("en-US", { maximumFractionDigits: 0 });
  if (abs >= 100) return v.toLocaleString("en-US", { maximumFractionDigits: 0 });
  if (abs >= 10) return v.toLocaleString("en-US", { maximumFractionDigits: 1 });
  if (abs >= 1) return v.toLocaleString("en-US", { maximumFractionDigits: 2 });
  const digits = stepHint !== undefined ? Math.max(0, Math.min(6, Math.ceil(-Math.log10(stepHint)) + 1)) : 3;
  return v.toLocaleString("en-US", { maximumFractionDigits: digits });
}

export function formatRaTick(deg: number): string {
  const totalMin = Math.round((deg / 15) * 60);
  const h = Math.floor(totalMin / 60);
  const m = totalMin % 60;
  return m === 0 ? `${h}h` : `${h}h${String(m).padStart(2, "0")}m`;
}

export function formatDecTick(deg: number): string {
  const sign = deg < 0 ? "−" : "+";
  return `${sign}${Math.abs(Number(deg.toFixed(1)))}°`;
}
