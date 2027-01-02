import type { Metadata } from "next";
import Link from "next/link";
import { Instrument_Serif, Manrope } from "next/font/google";
import "./globals.css";
import { SiteHeader } from "@/components/SiteHeader";
import { SiteFooter } from "@/components/SiteFooter";
import { getHistoryAlert, getPayloadHealth } from "@/lib/data";

export const dynamic = "force-dynamic";

const display = Instrument_Serif({
  subsets: ["latin"],
  weight: "400",
  style: ["normal", "italic"],
  variable: "--font-instrument-serif",
  display: "swap",
});

const body = Manrope({
  subsets: ["latin"],
  variable: "--font-manrope",
  display: "swap",
});

export const metadata: Metadata = {
  title: {
    default: "OpenSpace Observatory — a TESS transit search",
    template: "%s · OpenSpace Observatory",
  },
  description:
    "A public-data search of nearby FGK stars in TESS Sectors 108–109, with flagged stars re-tested on all other public TESS sectors, for new planet candidates, eclipsing binaries and variable stars, plus a catalogue of worlds confirmed in 2025–2026.",
  applicationName: "OpenSpace Observatory",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  const payloadHealth = getPayloadHealth();
  const historyAlert = getHistoryAlert();
  return (
    <html lang="en" className={`${display.variable} ${body.variable}`}>
      <body className="min-h-screen antialiased">
        <a className="skip-link" href="#main">
          Skip to content
        </a>
        <div className="sky-field" aria-hidden="true" />
        <SiteHeader />
        <main id="main">
          {payloadHealth.errors.length > 0 ? (
            <div
              role="alert"
              data-testid="payload-error-banner"
              className="payload-error-banner mx-auto max-w-7xl px-5 pt-4 sm:px-8"
            >
              <div className="rounded-lg border border-red-400/40 bg-red-950/60 px-4 py-3 text-sm text-red-100">
                <p className="font-semibold">
                  Data payload problem: {payloadHealth.errors.length} file
                  {payloadHealth.errors.length === 1 ? "" : "s"} failed the version or shape check.
                  Affected sections show no data instead of a wrong number.
                </p>
                <ul className="mt-2 list-disc space-y-1 pl-5 break-words">
                  {payloadHealth.errors.map((err) => (
                    <li key={err.name}>{err.error}</li>
                  ))}
                </ul>
              </div>
            </div>
          ) : null}
          {historyAlert.changed_payloads.length > 0 ? (
            <div
              role="alert"
              data-testid="history-alert"
              className="history-alert mx-auto max-w-7xl px-5 pt-4 sm:px-8"
            >
              <div className="rounded-lg border border-amber-400/40 bg-amber-950/60 px-4 py-3 text-sm text-amber-100">
                <p className="font-semibold">
                  Payload hash changed without a run-history snapshot:{" "}
                  {historyAlert.changed_payloads.join(", ")}.
                </p>
                <p className="mt-1 text-xs text-amber-100/80 break-words">
                  The visible payload bytes do not match the newest snapshot recorded in{" "}
                  <code>run_history.json</code>. Run <code>oso changes --record</code> after a verified
                  pipeline result so the dashboard and history stay in step.{" "}
                  <Link href="/changes" className="underline underline-offset-2">View changes</Link>.
                </p>
              </div>
            </div>
          ) : null}
          {children}
        </main>
        <SiteFooter />
      </body>
    </html>
  );
}
