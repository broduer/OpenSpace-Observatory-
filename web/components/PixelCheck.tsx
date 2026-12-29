import Link from "next/link";
import type { PixelCandidate, PixelSector } from "@/lib/types";
import { cx, fmtNum, pixelVerdictMeta } from "@/lib/format";

const FLAG_TITLES: Record<string, string> = {
  partial_transit_coverage: "Partial transit coverage",
  sector_shift_inconsistent: "Sector centroid shifts disagree",
  sector_outlier_excluded: "Sector excluded as an outlier",
  low_pixel_snr: "Low pixel-level SNR",
  off_target_dimming: "Off-target dimming",
  centroid_unconstrained: "Centroid not constrained",
  no_pixel_data: "No pixel data",
};

function flagTitle(code: string): string {
  return FLAG_TITLES[code] ?? code.replaceAll("_", " ");
}

function statusLabel(status: string): string {
  if (status === "ok") return "Measured";
  if (status === "not_covered") return "Not covered";
  if (status === "no_data") return "No data";
  if (status === "error") return "Error";
  return status;
}

function ampText(entry: { amplitude_ppm?: number | null; amplitude_err_ppm?: number | null }): string {
  if (entry.amplitude_ppm == null) return "—";
  return entry.amplitude_err_ppm != null
    ? `${fmtNum(entry.amplitude_ppm, 0)} ± ${fmtNum(entry.amplitude_err_ppm, 0)} ppm`
    : `${fmtNum(entry.amplitude_ppm, 0)} ppm`;
}

function snrText(value: number | null | undefined): string {
  return value != null ? `${fmtNum(value, 1)}σ` : "—";
}

function ampValue(entry: { amplitude_ppm?: number | null; amplitude_err_ppm?: number | null }): string {
  if (entry.amplitude_ppm == null) return "—";
  return entry.amplitude_err_ppm != null
    ? `${fmtNum(entry.amplitude_ppm, 0)} ± ${fmtNum(entry.amplitude_err_ppm, 0)}`
    : `${fmtNum(entry.amplitude_ppm, 0)}`;
}

function offsetValue(entry: PixelCandidate): string {
  if (entry.offset_px == null) return "—";
  return entry.offset_err_px != null
    ? `${fmtNum(entry.offset_px, 2)} ± ${fmtNum(entry.offset_err_px, 2)}`
    : `${fmtNum(entry.offset_px, 2)}`;
}

function offsetArcsecText(entry: PixelCandidate): string | null {
  if (entry.offset_arcsec == null) return null;
  return entry.offset_err_arcsec != null
    ? `${fmtNum(entry.offset_arcsec, 1)}″ ± ${fmtNum(entry.offset_err_arcsec, 1)}″`
    : `${fmtNum(entry.offset_arcsec, 1)}″`;
}

export function PixelVerdictBadge({ verdict }: { verdict: string }) {
  const meta = pixelVerdictMeta(verdict);
  return (
    <span
      className={cx(
        "inline-flex shrink-0 items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-[11px] font-semibold",
        meta.chip,
      )}
    >
      <span className={cx("h-1.5 w-1.5 rounded-full", meta.dot)} aria-hidden="true" />
      {meta.label}
    </span>
  );
}

export function PixelCheckCard({ entry }: { entry: PixelCandidate }) {
  const meta = pixelVerdictMeta(entry.verdict);
  const arcsec = offsetArcsecText(entry);
  const it = entry.in_transit ?? null;
  const otherLoss = it ? it.other_quality + it.no_pointing + it.invalid_flux : 0;
  const nLost = it ? it.missing_data_gap + it.manual_exclude + otherLoss : 0;
  return (
    <article className="panel flex min-w-0 flex-col rounded-2xl p-5">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <Link
            href={`/candidates/${entry.id}`}
            className="font-display text-2xl leading-none text-mist-50 underline-offset-4 hover:text-signal-300 hover:underline"
          >
            {entry.id}
          </Link>
          <p className="tnum mt-1 text-[11px] text-mist-500">
            TIC {entry.tic} · <code>{entry.verdict}</code>
          </p>
        </div>
        <PixelVerdictBadge verdict={entry.verdict} />
      </div>

      <dl className="mt-4 grid grid-cols-2 gap-x-4 gap-y-3 border-t hairline pt-4">
        <div className="min-w-0">
          <dt className="text-[11px] text-mist-500">Pixel amplitude (ppm)</dt>
          <dd className="tnum mt-0.5 whitespace-nowrap text-sm font-semibold text-mist-50 sm:text-base">
            {ampValue(entry)}
          </dd>
        </div>
        <div className="min-w-0">
          <dt className="text-[11px] text-mist-500">Pixel SNR</dt>
          <dd className="tnum mt-0.5 text-sm font-semibold text-mist-50 sm:text-base">
            {snrText(entry.amplitude_snr)}
          </dd>
        </div>
        <div className="min-w-0">
          <dt className="text-[11px] text-mist-500">Centroid offset (px)</dt>
          <dd className="tnum mt-0.5 whitespace-nowrap text-sm font-semibold text-mist-50 sm:text-base">
            {offsetValue(entry)}
          </dd>
          {arcsec && <p className="tnum mt-0.5 break-words text-[11px] text-mist-500">{arcsec}</p>}
        </div>
        <div className="min-w-0">
          <dt className="text-[11px] text-mist-500">Sectors used</dt>
          <dd className="tnum mt-0.5 text-sm font-semibold text-mist-50 sm:text-base">
            {entry.n_sectors} / {entry.n_sectors_used}
          </dd>
          <p className="mt-0.5 text-[11px] text-mist-500">
            {entry.n_transits} transit{entry.n_transits === 1 ? "" : "s"}
          </p>
        </div>
      </dl>

      <p className="mt-4 border-t hairline pt-3 text-[11px] leading-relaxed text-mist-400">{meta.blurb}</p>
      {it && it.expected > 0 && (
        <p className="tnum mt-2 text-[11px] leading-relaxed text-mist-500">
          In-transit cadences used: {it.used} of {it.expected} ({fmtNum((it.coverage ?? 0) * 100, 1)}%)
          {nLost > 0
            ? ` · lost: ${nLost} (${it.missing_data_gap} data gap, ${it.manual_exclude} manual exclude${
                otherLoss > 0 ? `, ${otherLoss} other` : ""
              })`
            : ""}
        </p>
      )}
    </article>
  );
}

function SectorItem({ sector, excluded }: { sector: PixelSector; excluded: boolean }) {
  const ok = sector.status === "ok";
  const label =
    sector.calibration === "transit_scatter"
      ? "Transit scatter"
      : sector.calibration === "control_epochs"
        ? "Control epochs"
        : statusLabel(sector.status);
  return (
    <li className="min-w-0 rounded-xl border hairline bg-night-950/40 p-3 text-xs">
      <div className="flex flex-wrap items-center justify-between gap-x-2 gap-y-1">
        <span className="font-semibold text-mist-100">Sector {sector.sector}</span>
        <span className="flex flex-wrap items-center gap-1.5">
          {excluded && (
            <span className="rounded-full border border-coral-400/40 bg-coral-400/10 px-2 py-0.5 text-[10px] font-semibold text-coral-300">
              Excluded
            </span>
          )}
          <span className={cx("text-[11px]", ok ? "text-mist-400" : "text-mist-500")}>{label}</span>
        </span>
      </div>
      {ok ? (
        <>
          <p className="tnum mt-1.5 break-words text-sm text-mist-100">{ampText(sector)}</p>
          <p className="tnum mt-1 break-words text-[11px] text-mist-400">
            x {sector.dx_px != null ? `${fmtNum(sector.dx_px, 2)} ± ${fmtNum(sector.dx_err_px, 2)} px` : "—"} · y{" "}
            {sector.dy_px != null ? `${fmtNum(sector.dy_px, 2)} ± ${fmtNum(sector.dy_err_px, 2)} px` : "—"}
          </p>
          <p className="tnum mt-1 text-[11px] text-mist-500">
            {sector.n_transits ?? 0} transit{(sector.n_transits ?? 0) === 1 ? "" : "s"}
            {sector.in_transit_coverage != null
              ? ` · ${fmtNum(sector.in_transit_coverage * 100, 1)}% of in-transit cadences used`
              : ""}
          </p>
        </>
      ) : (
        <p className="mt-1.5 break-words text-[11px] leading-relaxed text-mist-500">
          {sector.note ?? sector.error ?? "No usable measurement in this sector."}
        </p>
      )}
    </li>
  );
}

export function PixelCheckDetail({ entry }: { entry: PixelCandidate }) {
  const meta = pixelVerdictMeta(entry.verdict);
  const arcsec = offsetArcsecText(entry);
  const excluded = new Set(entry.excluded_sectors ?? []);
  const it = entry.in_transit ?? null;
  const otherLoss = it ? it.other_quality + it.no_pointing + it.invalid_flux : 0;
  const totalLoss = it ? it.missing_data_gap + it.manual_exclude + otherLoss : 0;
  return (
    <div className="mt-4">
      <div className="flex flex-wrap items-center gap-2">
        <PixelVerdictBadge verdict={entry.verdict} />
        <code className="rounded bg-mist-100/5 px-1.5 py-0.5 text-[11px] text-mist-400">{entry.verdict}</code>
      </div>
      <p className="mt-2 max-w-3xl text-sm leading-relaxed text-mist-200">{meta.blurb}</p>

      <dl className="mt-4 grid grid-cols-2 gap-px overflow-hidden rounded-xl border hairline bg-mist-200/10 sm:grid-cols-4">
        <div className="min-w-0 bg-night-900/80 px-3.5 py-3">
          <dt className="text-[11px] text-mist-400">Pixel amplitude (ppm)</dt>
          <dd className="tnum mt-1 whitespace-nowrap text-sm font-semibold leading-tight text-mist-50 sm:text-base">
            {ampValue(entry)}
          </dd>
        </div>
        <div className="min-w-0 bg-night-900/80 px-3.5 py-3">
          <dt className="text-[11px] text-mist-400">Pixel SNR</dt>
          <dd className="tnum mt-1 text-base font-semibold leading-tight text-mist-50">
            {snrText(entry.amplitude_snr)}
          </dd>
          <p className="mt-1 text-[10.5px] text-mist-500">detection threshold 3σ</p>
        </div>
        <div className="min-w-0 bg-night-900/80 px-3.5 py-3">
          <dt className="text-[11px] text-mist-400">Centroid offset (px)</dt>
          <dd className="tnum mt-1 whitespace-nowrap text-sm font-semibold leading-tight text-mist-50 sm:text-base">
            {offsetValue(entry)}
          </dd>
          {arcsec && <p className="tnum mt-1 break-words text-[10.5px] text-mist-500">{arcsec}</p>}
        </div>
        <div className="min-w-0 bg-night-900/80 px-3.5 py-3">
          <dt className="text-[11px] text-mist-400">Sectors used</dt>
          <dd className="tnum mt-1 text-base font-semibold leading-tight text-mist-50">
            {entry.n_sectors} / {entry.n_sectors_used}
          </dd>
          <p className="mt-1 text-[10.5px] text-mist-500">
            {entry.n_transits} transit{entry.n_transits === 1 ? "" : "s"}
          </p>
        </div>
      </dl>

      {it && it.expected > 0 && (
        <p className="mt-3 text-xs leading-relaxed text-mist-400">
          <span className="font-semibold text-mist-200">In-transit cadences:</span> {it.used} of {it.expected} used (
          {fmtNum((it.coverage ?? 0) * 100, 1)}%). Lost: {totalLoss} ({it.missing_data_gap} in data gaps, {it.manual_exclude}{" "}
          flagged manual exclude, {otherLoss} other). Manual-exclude cadences have no pointing solution and stay out of the
          fit: a test recovery biased the depth and inflated the errors.
        </p>
      )}

      {entry.flags.length > 0 && (
        <ul className="mt-4 space-y-2.5">
          {entry.flags.map((flag, i) => (
            <li
              key={`${flag.code}-${i}`}
              className="flex items-start gap-2.5 border-b hairline pb-2.5 text-xs last:border-b-0 last:pb-0"
            >
              <span className="mt-0.5 shrink-0 rounded-full border border-signal-400/35 bg-signal-400/10 px-2 py-0.5 text-[10px] font-semibold text-signal-300">
                Warning
              </span>
              <div className="min-w-0">
                <p className="font-semibold text-mist-100">{flagTitle(flag.code)}</p>
                <p className="mt-0.5 break-words leading-relaxed text-mist-400">{flag.detail}</p>
              </div>
            </li>
          ))}
        </ul>
      )}

      <div className="mt-4">
        <p className="text-[11px] font-semibold text-mist-400">Per-sector measurements</p>
        <ul className="mt-2 grid gap-2 sm:grid-cols-2">
          {entry.sectors.map((sector) => (
            <SectorItem key={sector.sector} sector={sector} excluded={excluded.has(sector.sector)} />
          ))}
        </ul>
      </div>

      <p className="mt-4 text-[11px] leading-relaxed text-mist-500">
        One TESS pixel is about 21″; angular offsets use each file&rsquo;s WCS pixel scale. This is a first-pass
        localisation screen (target PSF plus gradients plus a constant), not a full point-spread-function fit.{" "}
        <Link href="/methods#pixel" className="link-underline">
          Method and limits
        </Link>
        .
      </p>
    </div>
  );
}
