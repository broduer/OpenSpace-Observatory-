import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { getCandidate, getCandidateIds, getEvidencePacket } from "@/lib/data";
import type {
  EvidenceArchiveComparison,
  EvidenceInputs,
  EvidenceLightCurveSummary,
  EvidencePacket,
  EvidencePixelCheck,
  EvidenceTriage,
  EvidenceValidation,
} from "@/lib/evidence";
import { labelMeta } from "@/lib/format";

export function generateStaticParams() {
  return getCandidateIds().map((id) => ({ id }));
}

export async function generateMetadata({
  params,
}: {
  params: Promise<{ id: string }>;
}): Promise<Metadata> {
  const { id } = await params;
  const packet = getEvidencePacket(id);
  if (!packet) return { title: "Evidence packet not found" };
  return {
    title: `${packet.candidate.id} evidence packet · TIC ${packet.candidate.tic}`,
    description: `Recorded evidence packet for ${packet.candidate.id}: inputs, light-curve summary, pixel check, validation, triage and archive comparison. Not a planet confirmation.`,
  };
}

function text(value: string | number | boolean | null | undefined): string {
  if (value === null || value === undefined) return "missing";
  return String(value);
}

function num(value: number | null | undefined, digits = 4): string {
  if (value === null || value === undefined) return "missing";
  if (Number.isInteger(value)) return String(value);
  return Number(value.toFixed(digits)).toString();
}

function Section({
  title,
  testId,
  children,
}: {
  title: string;
  testId: string;
  children: React.ReactNode;
}) {
  return (
    <section data-testid={testId} className="panel min-w-0 rounded-2xl p-5 sm:p-6">
      <h2 className="font-display text-2xl text-mist-50">{title}</h2>
      <div className="mt-3 space-y-3 text-sm text-mist-300">{children}</div>
    </section>
  );
}

function Field({ label, value, mono = false }: { label: string; value: string; mono?: boolean }) {
  const missing = value === "missing";
  return (
    <div className="min-w-0">
      <dt className="text-[10px] uppercase tracking-wide text-mist-500">{label}</dt>
      <dd
        className={`mt-0.5 break-words text-xs ${
          missing ? "italic text-mist-500" : mono ? "font-mono text-mist-200" : "text-mist-100"
        }`}
      >
        {value}
      </dd>
    </div>
  );
}

function MissingList({ items }: { items: string[] }) {
  if (!items.length) return <p className="text-xs text-mist-400">No missing fields in this section.</p>;
  return (
    <ul className="space-y-1 text-xs text-mist-400">
      {items.map((item) => (
        <li key={item} className="break-words">
          <span className="font-mono text-signal-300">{item}</span>{" "}
          <span className="italic text-mist-500">missing</span>
        </li>
      ))}
    </ul>
  );
}

function InputsSection({ inputs, packet }: { inputs: EvidenceInputs; packet: EvidencePacket }) {
  return (
    <Section title="Exact inputs" testId="evidence-inputs">
      <div className="flex flex-wrap gap-2 text-xs">
        <a
          href={`/data/evidence/${packet.candidate.id}.json`}
          download
          data-testid="evidence-json-download"
          className="inline-flex min-h-9 items-center rounded-full border border-signal-400/40 bg-signal-400/10 px-4 font-semibold text-signal-200 transition-colors hover:bg-signal-400/20"
        >
          Download packet JSON
        </a>
        <a
          href="/data/evidence_packet.schema.json"
          data-testid="evidence-schema-link"
          className="inline-flex min-h-9 items-center rounded-full border hairline px-4 text-mist-200 transition-colors hover:text-signal-300"
        >
          Packet schema (JSON Schema)
        </a>
        <Link
          href={`/candidates/${packet.candidate.id}`}
          className="inline-flex min-h-9 items-center rounded-full border hairline px-4 text-mist-200 transition-colors hover:text-signal-300"
        >
          Candidate page
        </Link>
      </div>
      <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <Field label="Target" value={inputs.target.id} mono />
        <Field label="TIC" value={text(inputs.target.tic)} mono />
        <Field label="RA (deg)" value={num(inputs.target.ra_deg, 6)} mono />
        <Field label="Dec (deg)" value={num(inputs.target.dec_deg, 6)} mono />
        <Field label="Sector primary" value={text(inputs.sector.primary)} />
        <Field label="Sector companion" value={text(inputs.sector.companion)} />
        <Field label="Sectors used" value={inputs.sector.used.length ? inputs.sector.used.join(", ") : "missing"} />
        <Field
          label="Sectors pixel checked"
          value={inputs.sector.pixel_checked.length ? inputs.sector.pixel_checked.join(", ") : "missing"}
        />
        <Field label="Light-curve cadence (s)" value={text(inputs.cadence.light_curve_seconds)} />
        <Field label="Pixel cadence (s)" value={text(inputs.cadence.pixel_seconds)} />
        <Field label="Cadence source" value={inputs.cadence.source} />
        <Field label="Input commit" value={inputs.commit} mono />
      </dl>
      <div>
        <p className="text-xs font-semibold text-mist-200">Light-curve file names</p>
        {inputs.file_names.light_curves.length ? (
          <ul className="mt-1 space-y-1 text-xs">
            {inputs.file_names.light_curves.map((row) => (
              <li key={`${row.sector}-${row.filename}`} className="break-all font-mono text-mist-300">
                Sector {row.sector}: {row.filename}{" "}
                <span className="font-sans text-mist-500">({row.source})</span>
              </li>
            ))}
          </ul>
        ) : (
          <p className="mt-1 text-xs italic text-mist-500">missing</p>
        )}
        {inputs.file_names.unresolved_light_curve_sectors.length > 0 && (
          <p className="mt-2 break-words text-xs text-mist-400">
            Recorded sectors with no stored survey file name for this packet:{" "}
            <span className="font-mono text-signal-300">
              {inputs.file_names.unresolved_light_curve_sectors.join(", ")}
            </span>{" "}
            <span className="italic text-mist-500">(missing)</span>
          </p>
        )}
      </div>
      <div>
        <p className="text-xs font-semibold text-mist-200">Target pixel files (TPF) and checksums</p>
        {inputs.file_names.tpfs.length ? (
          <ul className="mt-1 space-y-2 text-xs">
            {inputs.file_names.tpfs.map((row) => (
              <li key={`${row.sector}-${row.filename ?? "missing"}`} className="min-w-0 break-words">
                <p className="font-mono text-mist-300">
                  Sector {row.sector}: {text(row.filename)}
                </p>
                <p className="text-mist-400">
                  TPF source: {text(row.source)} · checksum status:{" "}
                  <span className={row.checksum.status === "recorded" ? "text-mist-200" : "italic text-mist-500"}>
                    {row.checksum.status}
                  </span>
                </p>
                <p className="break-all font-mono text-[11px] text-mist-500">
                  {row.checksum.status === "recorded"
                    ? `${row.checksum.algorithm} ${row.checksum.sha256} (${row.checksum.sidecar_file})`
                    : "missing checksum sidecar"}
                </p>
              </li>
            ))}
          </ul>
        ) : (
          <p className="mt-1 text-xs italic text-mist-500">No pixel-check TPF recorded for this candidate (missing).</p>
        )}
      </div>
      <MissingList items={inputs.missing} />
    </Section>
  );
}

function LightCurveSection({ summary }: { summary: EvidenceLightCurveSummary }) {
  const labels: Record<string, string> = {
    period_days: "Period (days)",
    t0: "t0 (BTJD)",
    duration_hours: "Duration (hours)",
    depth_ppm: "Depth (ppm)",
    depth_err_ppm: "Depth error (ppm)",
    bls_depth_ppm: "BLS depth (ppm)",
    snr: "SNR",
    n_transits: "Transits found",
    n_odd: "Odd transits",
    n_even: "Even transits",
    odd_depth_ppm: "Odd depth (ppm)",
    even_depth_ppm: "Even depth (ppm)",
    odd_even_sigma: "Odd-even sigma",
    odd_even_fraction: "Odd-even fraction",
    depth_chi2_red: "Depth chi2 reduced",
    shape_depth_ratio: "Shape depth ratio",
    amplitude_ppm: "Amplitude (ppm)",
    power: "LS power",
    fap: "False-alarm probability",
  };
  return (
    <Section title="Light-curve summary" testId="evidence-lightcurve">
      <p className="text-xs text-mist-400">
        Stored status: <span className="font-mono text-mist-200">{summary.status}</span>
      </p>
      <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <Field label="Baseline (days)" value={num(summary.baseline_days, 2)} />
        <Field label="Points" value={text(summary.n_points)} />
        {Object.entries(summary.signal).map(([key, value]) => (
          <Field key={key} label={labels[key] ?? key} value={num(value)} />
        ))}
      </dl>
      {(["shape", "secondary", "centroid", "keplerian", "ls"] as const).map((block) => (
        <div key={block}>
          <p className="text-xs font-semibold text-mist-200">{block === "ls" ? "Lomb-Scargle variability" : block}</p>
          <dl className="mt-1 grid grid-cols-2 gap-3 sm:grid-cols-4">
            {Object.entries(summary[block]).map(([key, value]) => (
              <Field key={key} label={key} value={num(value)} />
            ))}
          </dl>
        </div>
      ))}
      <div>
        <p className="text-xs font-semibold text-mist-200">Per-sector light curves</p>
        {summary.per_sector.length ? (
          <ul className="mt-1 space-y-1 text-xs">
            {summary.per_sector.map((row) => (
              <li key={row.sector} className="break-words text-mist-300">
                <span className="font-mono">Sector {row.sector}</span>: clean {text(row.n_clean)} · raw scatter{" "}
                {num(row.raw_scatter_ppm, 1)} ppm · flat scatter {num(row.flat_scatter_ppm, 1)} ppm · baseline{" "}
                {num(row.baseline_days, 2)} d
              </li>
            ))}
          </ul>
        ) : (
          <p className="mt-1 text-xs italic text-mist-500">missing</p>
        )}
      </div>
      <div>
        <p className="text-xs font-semibold text-mist-200">Data sources</p>
        <p className="mt-1 break-words text-xs text-mist-300">
          {summary.data_sources.length ? summary.data_sources.join("; ") : "missing"}
        </p>
      </div>
      <MissingList items={summary.missing} />
    </Section>
  );
}

function PixelSection({ pixel }: { pixel: EvidencePixelCheck }) {
  if (pixel.status === "missing") {
    return (
      <Section title="Pixel check" testId="evidence-pixel">
        <p data-testid="evidence-pixel-missing" className="text-sm text-mist-300">
          Pixel check status: <span className="font-mono text-signal-300">missing</span>. No stored pixel-level
          check result or TPF checksum is recorded for this candidate.
        </p>
        <MissingList items={pixel.missing} />
      </Section>
    );
  }
  return (
    <Section title="Pixel check" testId="evidence-pixel">
      <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <Field label="Stored verdict" value={text(pixel.verdict)} />
        <Field label="Check status" value={text(pixel.check_status)} />
        <Field label="Source payload" value={text(pixel.source_payload)} mono />
        <Field label="Label" value={text(pixel.label)} />
        <Field label="Confidence" value={text(pixel.confidence)} />
        <Field label="Amplitude (ppm)" value={num(pixel.amplitude_ppm, 1)} />
        <Field label="Amplitude error (ppm)" value={num(pixel.amplitude_err_ppm, 1)} />
        <Field label="Amplitude SNR" value={num(pixel.amplitude_snr, 2)} />
        <Field label="Offset (px)" value={num(pixel.offset_px, 3)} />
        <Field label="Offset error (px)" value={num(pixel.offset_err_px, 3)} />
        <Field label="Offset (arcsec)" value={num(pixel.offset_arcsec, 2)} />
        <Field label="Offset SNR" value={num(pixel.offset_snr, 2)} />
        <Field label="Sectors" value={`${text(pixel.n_sectors_used)} used / ${text(pixel.n_sectors)} total`} />
        <Field label="Transits" value={text(pixel.n_transits)} />
        <Field label="Quality policy" value={text(pixel.quality_policy)} />
      </dl>
      <div>
        <p className="text-xs font-semibold text-mist-200">TPF source and checksum</p>
        {pixel.sectors.length ? (
          <ul className="mt-1 space-y-2 text-xs">
            {pixel.sectors.map((row) => (
              <li key={row.sector} className="min-w-0 break-words">
                <p className="font-mono text-mist-300">
                  Sector {row.sector}: {text(row.tpf_file)}
                </p>
                <p className="text-mist-400">TPF source: {text(row.tpf_source)}</p>
                <p className="break-all font-mono text-[11px] text-mist-500">
                  {row.tpf_checksum.status === "recorded"
                    ? `${row.tpf_checksum.algorithm} ${row.tpf_checksum.sha256} (${row.tpf_checksum.sidecar_file})`
                    : "missing checksum sidecar"}
                </p>
              </li>
            ))}
          </ul>
        ) : (
          <p className="mt-1 text-xs italic text-mist-500">missing</p>
        )}
      </div>
      <div>
        <p className="text-xs font-semibold text-mist-200">Stored thresholds</p>
        <dl className="mt-1 grid grid-cols-2 gap-2 text-xs sm:grid-cols-4">
          {Object.entries(pixel.thresholds).map(([key, value]) => (
            <Field key={key} label={key} value={num(value)} />
          ))}
        </dl>
      </div>
      {pixel.flags.length > 0 && (
        <div>
          <p className="text-xs font-semibold text-mist-200">Pixel flags</p>
          <ul className="mt-1 space-y-1 text-xs text-mist-300">
            {pixel.flags.map((flag, index) => (
              <li key={`${flag.code}-${index}`} className="break-words">
                <span className="font-mono text-signal-300">{flag.code}</span> ({flag.severity}
                {flag.sector != null ? `, sector ${flag.sector}` : ""}): {text(flag.detail)}
              </li>
            ))}
          </ul>
        </div>
      )}
      <MissingList items={pixel.missing} />
    </Section>
  );
}

function ValidationSection({ validation }: { validation: EvidenceValidation }) {
  return (
    <Section title="Validation stage and reasons" testId="evidence-validation">
      <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <Field label="Validation stage" value={validation.stage} />
        <Field label="Stage source" value={validation.stage_source} />
        <Field label="Stored status" value={text(validation.status)} />
        <Field label="Stored label" value={text(validation.label)} />
        <Field label="Stored confidence" value={text(validation.confidence)} />
        <Field label="Survey SNR" value={num(validation.survey_snr, 2)} />
        <Field label="Survey reason" value={text(validation.survey_reason)} />
        <Field label="Reason" value={text(validation.reason)} />
      </dl>
      <div>
        <p className="text-xs font-semibold text-mist-200">Reasons</p>
        {validation.reasons.length ? (
          <ul className="mt-1 list-disc space-y-1 pl-5 text-xs text-mist-300">
            {validation.reasons.map((reason, index) => (
              <li key={`${index}-${reason}`} className="break-words">
                {reason}
              </li>
            ))}
          </ul>
        ) : (
          <p className="mt-1 text-xs italic text-mist-500">missing</p>
        )}
      </div>
      <div>
        <p className="text-xs font-semibold text-mist-200">Flags</p>
        {validation.flags.length ? (
          <ul className="mt-1 space-y-1 text-xs text-mist-300">
            {validation.flags.map((flag, index) => (
              <li key={`${flag.code}-${index}`} className="break-words">
                <span className="font-mono text-signal-300">{flag.code}</span> ({flag.severity}): {flag.detail}
              </li>
            ))}
          </ul>
        ) : (
          <p className="mt-1 text-xs italic text-mist-500">none recorded</p>
        )}
      </div>
      <MissingList items={validation.missing} />
    </Section>
  );
}

function TriageSection({ triage }: { triage: EvidenceTriage }) {
  return (
    <Section title="Triage notes" testId="evidence-triage">
      <p className="text-xs text-mist-300">
        Triage status: <span className="font-mono text-mist-100">{triage.status}</span>. {triage.why}
      </p>
      {triage.entries.length > 0 && (
        <ul className="space-y-2 text-xs">
          {triage.entries.map((entry) => (
            <li key={entry.key} className="min-w-0 break-words rounded-xl border hairline bg-night-950/40 p-3">
              <p className="font-mono text-mist-200">{entry.key}</p>
              <p className="text-mist-400">
                Status: <span className={entry.status == null ? "italic text-mist-500" : "text-mist-200"}>{text(entry.status)}</span>{" "}
                · Updated: <span className={entry.updated_at == null ? "italic text-mist-500" : "text-mist-200"}>{text(entry.updated_at)}</span>
              </p>
              <p className="mt-1 whitespace-pre-wrap text-mist-300">
                Note:{" "}
                {entry.note == null || entry.note === "" ? (
                  <span className="italic text-mist-500">missing</span>
                ) : (
                  entry.note
                )}
              </p>
            </li>
          ))}
        </ul>
      )}
      <MissingList items={triage.missing} />
    </Section>
  );
}

function ArchiveSection({ archive }: { archive: EvidenceArchiveComparison }) {
  const nasa = archive.nasa_exoplanet_archive;
  return (
    <Section title="Archive comparison" testId="evidence-archive">
      <p className="text-xs text-mist-400">
        Stored status: <span className="font-mono text-mist-200">{archive.status}</span>
      </p>
      <div>
        <p className="text-xs font-semibold text-mist-200">NASA Exoplanet Archive</p>
        <dl className="mt-1 grid grid-cols-2 gap-3 sm:grid-cols-4">
          <Field label="Status" value={nasa.status} />
          <Field label="TOI host" value={text(nasa.is_toi_host)} />
          <Field label="Planet host" value={text(nasa.is_planet_host)} />
          <Field label="TOI target rows" value={text(nasa.toi_target_count)} />
          <Field label="Planet target rows" value={text(nasa.planet_target_count)} />
          <Field label="TOI coordinate matches" value={text(nasa.toi_coordinate_match_count)} />
          <Field label="Planet coordinate matches" value={text(nasa.planet_coordinate_match_count)} />
        </dl>
        <p className="mt-1 break-words text-xs text-mist-400">
          TOI rows: {nasa.toi_matches.length ? nasa.toi_matches.map((row) => `${text(row.toi)} (${text(row.tfopwg_disp)})`).join("; ") : "none"}.
          Planet rows: {nasa.planet_matches.length ? nasa.planet_matches.map((row) => `${text(row.pl_name)} (${text(row.disc_year)})`).join("; ") : "none"}.
        </p>
      </div>
      <div>
        <p className="text-xs font-semibold text-mist-200">VSX and ASAS-SN</p>
        <p className="mt-1 break-words text-xs text-mist-300">
          VSX: {archive.vsx.status}, {text(archive.vsx.n_matches)} match(es)
          {archive.vsx.matches.length
            ? ` — ${archive.vsx.matches.map((row) => `${text(row.name)} (${text(row.type)})`).join("; ")}`
            : ""}
          .
        </p>
        <p className="mt-1 break-words text-xs text-mist-300">
          ASAS-SN: {archive.asassn.status}, {text(archive.asassn.n_matches)} match(es)
          {archive.asassn.matches.length
            ? ` — ${archive.asassn.matches.map((row) => `${text(row.name)} (${text(row.type)}, TIC match ${text(row.tic_match)})`).join("; ")}`
            : ""}
          .
        </p>
      </div>
      <div>
        <p className="text-xs font-semibold text-mist-200">Gaia neighbours</p>
        <dl className="mt-1 grid grid-cols-2 gap-3 sm:grid-cols-4">
          <Field label="Status" value={archive.gaia_neighbors.status} />
          <Field label="Sources" value={text(archive.gaia_neighbors.n_sources)} />
          <Field label="Crowding ratio 2.1" value={num(archive.gaia_neighbors.crowding_ratio_21, 3)} />
          <Field label="Close-neighbour risk" value={text(archive.gaia_neighbors.close_neighbor_risk)} />
          <Field label="Risk reason" value={text(archive.gaia_neighbors.risk_reason)} />
          <Field label="Target source ID" value={text(archive.gaia_neighbors.target.source_id)} mono />
          <Field label="Target RUWE" value={num(archive.gaia_neighbors.target.ruwe, 3)} />
          <Field label="Target separation (arcsec)" value={num(archive.gaia_neighbors.target.separation_arcsec, 3)} />
        </dl>
        {archive.gaia_neighbors.neighbors.length > 0 && (
          <p className="mt-1 break-words text-xs text-mist-400">
            {archive.gaia_neighbors.neighbors.length} listed neighbour(s):{" "}
            {archive.gaia_neighbors.neighbors
              .map((row) => `${text(row.source_id)} (${num(row.separation_arcsec, 2)} arcsec, delta G ${num(row.delta_g, 2)})`)
              .join("; ")}
          </p>
        )}
      </div>
      <div>
        <p className="text-xs font-semibold text-mist-200">ExoFOP-TESS</p>
        <dl className="mt-1 grid grid-cols-2 gap-3 sm:grid-cols-4">
          <Field label="Status" value={archive.exofop.status} />
          <Field label="OK" value={text(archive.exofop.ok)} />
          <Field label="TOIs" value={text(archive.exofop.tois)} />
          <Field label="CTOIs" value={text(archive.exofop.ctois)} />
          <Field label="Planets" value={text(archive.exofop.planets)} />
          <Field label="Stellar companions" value={text(archive.exofop.stellar_companions)} />
          <Field label="Has any" value={text(archive.exofop.has_any)} />
          <Field label="Error" value={text(archive.exofop.error)} />
        </dl>
        {archive.exofop.url && (
          <a
            href={archive.exofop.url}
            target="_blank"
            rel="noopener noreferrer"
            className="link-underline mt-1 inline-block break-all text-xs text-mist-300"
          >
            {archive.exofop.url}
          </a>
        )}
      </div>
      <MissingList items={archive.missing} />
    </Section>
  );
}

export default async function EvidencePacketPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const packet = getEvidencePacket(id);
  const candidate = getCandidate(id);
  if (!packet || !candidate) notFound();
  const meta = labelMeta(candidate.label);

  return (
    <article
      data-testid="evidence-page"
      className="mx-auto max-w-5xl px-5 pb-20 pt-8 sm:px-8 sm:pt-10"
    >
      <nav aria-label="Breadcrumb" className="flex flex-wrap gap-x-4 gap-y-1 text-sm">
        <Link href={`/candidates/${candidate.id}`} className="link-underline text-mist-400 hover:text-signal-300">
          ← {candidate.id} candidate page
        </Link>
        <Link href="/#candidates" className="link-underline text-mist-400 hover:text-signal-300">
          All candidates
        </Link>
      </nav>

      <header className="mt-5">
        <p className="text-[11px] font-semibold uppercase tracking-[0.18em] text-signal-300">
          Evidence packet · TIC {packet.candidate.tic}
        </p>
        <h1 className="mt-1 break-words font-display text-4xl text-mist-50 sm:text-5xl">
          {packet.candidate.id}
        </h1>
        <p className="mt-2 text-sm text-mist-400">
          {meta.name} · stored packet generated {packet.generated_at} · schema version {packet.schema_version} · commit{" "}
          <span className="font-mono">{packet.inputs.commit}</span>
        </p>
      </header>

      <section
        data-testid="evidence-guard"
        className="mt-5 min-w-0 rounded-2xl border border-signal-400/35 bg-signal-400/[0.06] p-4 text-sm leading-relaxed text-mist-200"
      >
        <p className="font-semibold text-mist-50">Not a planet confirmation</p>
        <p className="mt-1 break-words">{packet.not_confirmed_note}</p>
        <p className="mt-1 text-xs text-mist-400">
          Recorded flag: <span className="font-mono">planet_confirmation: {String(packet.planet_confirmation)}</span>.
          Missing values are marked missing. This page only shows stored records.
        </p>
      </section>

      <section className="mt-5 panel min-w-0 rounded-2xl p-5 sm:p-6">
        <h2 className="font-display text-2xl text-mist-50">Stored candidate record</h2>
        <dl className="mt-3 grid grid-cols-2 gap-3 sm:grid-cols-4">
          <Field label="Candidate" value={packet.candidate.id} mono />
          <Field label="TIC" value={text(packet.candidate.tic)} mono />
          <Field label="Label" value={text(packet.candidate.label)} />
          <Field label="Confidence" value={text(packet.candidate.confidence)} />
          <Field label="Status" value={text(packet.candidate.status)} />
          <Field label="Survey SNR" value={num(packet.candidate.survey_snr, 2)} />
          <Field label="Survey reason" value={text(packet.candidate.survey_reason)} />
          <Field label="Reason" value={text(packet.candidate.reason)} />
        </dl>
        {packet.candidate.flags.length > 0 && (
          <ul className="mt-3 space-y-1 text-xs text-mist-300">
            {packet.candidate.flags.map((flag, index) => (
              <li key={`${flag.code}-${index}`} className="break-words">
                <span className="font-mono text-signal-300">{flag.code}</span> ({flag.severity}): {flag.detail}
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="mt-5 panel min-w-0 rounded-2xl p-5 sm:p-6">
        <h2 className="font-display text-2xl text-mist-50">Missing markers</h2>
        <p className="mt-2 text-xs text-mist-400">
          {packet.missing.length
            ? `${packet.missing.length} field(s) or section(s) are missing in this packet:`
            : "No missing fields in this packet."}
        </p>
        {packet.missing.length > 0 && (
          <ul data-testid="evidence-missing" className="mt-2 grid gap-1 text-xs sm:grid-cols-2">
            {packet.missing.map((item) => (
              <li key={item} className="break-words font-mono text-signal-300">
                {item} <span className="font-sans italic text-mist-500">missing</span>
              </li>
            ))}
          </ul>
        )}
      </section>

      <div className="mt-5 space-y-5">
        <InputsSection inputs={packet.inputs} packet={packet} />
        <LightCurveSection summary={packet.light_curve_summary} />
        <PixelSection pixel={packet.pixel_check} />
        <ValidationSection validation={packet.validation} />
        <TriageSection triage={packet.triage} />
        <ArchiveSection archive={packet.archive_comparison} />
      </div>

      <footer className="mt-8 flex flex-wrap gap-2 border-t rule-strong pt-5 text-xs text-mist-400">
        <a
          href={`/data/evidence/${packet.candidate.id}.json`}
          download
          className="link-underline"
          data-testid="evidence-json-download-bottom"
        >
          Download {packet.candidate.id} packet JSON
        </a>
        <a href="/data/evidence_packet.schema.json" className="link-underline">
          JSON Schema
        </a>
        <Link href={`/candidates/${packet.candidate.id}`} className="link-underline">
          Back to {packet.candidate.id}
        </Link>
      </footer>
    </article>
  );
}
