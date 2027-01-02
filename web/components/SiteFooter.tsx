import Link from "next/link";
import { getManifestCheck } from "@/lib/data";

const SOURCES = [
  { label: "MAST — TESS light curves", href: "https://archive.stsci.edu/missions-and-data/tess" },
  { label: "NASA Exoplanet Archive", href: "https://exoplanetarchive.ipac.caltech.edu/" },
  { label: "Gaia DR3 archive", href: "https://gea.esac.esa.int/archive/" },
  { label: "ExoFOP-TESS", href: "https://exofop.ipac.caltech.edu/tess/" },
  { label: "AAVSO VSX", href: "https://www.aavso.org/vsx/" },
];

export function SiteFooter() {
  const manifestCheck = getManifestCheck();
  const bundleHash = manifestCheck.actual_bundle_sha256 ?? manifestCheck.manifest?.bundle_sha256 ?? null;
  return (
    <footer className="mt-auto border-t border-mist-200/10 bg-night-950">
      <div className="mx-auto grid max-w-7xl gap-10 px-5 py-14 sm:px-8 md:grid-cols-[1.5fr_1fr_1fr]">
        <div>
          <p className="font-display text-2xl text-mist-50">OpenSpace Observatory</p>
          <p className="mt-3 max-w-md text-sm leading-relaxed text-mist-400">
            A public-data transit search built on TESS light curves and open astronomical catalogues. It is a
            research and education project. It does not claim planet discoveries.
          </p>
          <p className="mt-4 max-w-md text-xs leading-relaxed text-mist-500">
            Nothing on this site is a confirmed planet unless it is explicitly credited to the NASA Exoplanet
            Archive. A candidate needs independent confirmation by professional astronomers.
          </p>
        </div>
        <div>
          <p className="text-sm font-semibold text-mist-200">Data archives</p>
          <ul className="mt-3 space-y-1 text-sm">
            {SOURCES.map((s) => (
              <li key={s.href}>
                <a
                  href={s.href}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-block py-1 text-mist-400 underline decoration-mist-500/40 underline-offset-4 transition-colors hover:text-signal-300 hover:decoration-signal-400/70"
                >
                  {s.label}
                </a>
              </li>
            ))}
          </ul>
        </div>
        <div>
          <p className="text-sm font-semibold text-mist-200">On this site</p>
          <ul className="mt-3 space-y-1 text-sm text-mist-400">
            <li>
              <Link href="/#candidates" className="inline-block py-1 transition-colors hover:text-signal-300">
                Candidate list
              </Link>
            </li>
            <li>
              <Link href="/followup" className="inline-block py-1 transition-colors hover:text-signal-300">
                Follow-up dossiers
              </Link>
            </li>
            <li>
              <Link href="/#field" className="inline-block py-1 transition-colors hover:text-signal-300">
                Sector field map
              </Link>
            </li>
            <li>
              <Link href="/#pixel" className="inline-block py-1 transition-colors hover:text-signal-300">
                Pixel-level check
              </Link>
            </li>
            <li>
              <Link href="/worlds" className="inline-block py-1 transition-colors hover:text-signal-300">
                Worlds confirmed in 2025–2026
              </Link>
            </li>
            <li>
              <Link href="/methods" className="inline-block py-1 transition-colors hover:text-signal-300">
                Method, validation and caveats
              </Link>
            </li>
            <li>
              <a href="/data/candidates.csv" className="inline-block py-1 transition-colors hover:text-signal-300">
                Download candidate table (CSV)
              </a>
            </li>
            <li>
              <a href="/data/pixel_check.json" className="inline-block py-1 transition-colors hover:text-signal-300">
                Download pixel-check data (JSON)
              </a>
            </li>
            <li>
              <a href="/data/single_event_pixel.json" className="inline-block py-1 transition-colors hover:text-signal-300">
                Download single-event pixel check (JSON)
              </a>
            </li>
          </ul>
        </div>
      </div>
      <div className="border-t border-mist-200/10">
        <div className="mx-auto flex max-w-7xl flex-col gap-2 px-5 py-4 text-xs text-mist-500 sm:flex-row sm:items-center sm:justify-between sm:px-8">
          <span>OpenSpace Observatory · TESS Sectors 108 + 109 · extended baseline</span>
          <div className="flex flex-col gap-1 sm:items-end">
            <span className="break-all font-mono text-[10.5px]" data-testid="footer-manifest-hash">
              Results bundle SHA-256:{" "}
              {bundleHash ? (
                <Link href="/changes#provenance-manifest" className="underline decoration-mist-500/40 underline-offset-2">
                  {bundleHash}
                </Link>
              ) : "unavailable"}
            </span>
            <a
              href="#main"
              data-testid="back-to-top"
              className="w-fit text-signal-300 underline decoration-signal-400/50 underline-offset-2 hover:text-signal-100"
            >
              Back to top ↑
            </a>
          </div>
        </div>
      </div>
    </footer>
  );
}
