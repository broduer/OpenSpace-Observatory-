"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

const NAV = [
  { href: "/#candidates", label: "Survey", match: "/#candidates" },
  { href: "/followup", label: "Follow-up", match: "/followup" },
  { href: "/#field", label: "Field map", match: "/#field" },
  { href: "/worlds", label: "New worlds", match: "/worlds" },
  { href: "/review", label: "Review", match: "/review" },
  { href: "/changes", label: "Changes", match: "/changes" },
  { href: "/methods", label: "Method", match: "/methods" },
];

export function SiteHeader() {
  const pathname = usePathname();
  return (
    <header className="sticky top-0 z-50 border-b border-mist-200/10 bg-night-950/80 backdrop-blur-md">
      <div className="mx-auto flex max-w-7xl flex-col gap-1.5 px-5 py-3 sm:flex-row sm:flex-wrap sm:items-center sm:gap-x-6 sm:gap-y-2 sm:px-8">
        <Link href="/" className="group flex items-center gap-2.5 self-center sm:self-auto" aria-label="OpenSpace Observatory home">
          <svg viewBox="0 0 32 32" className="h-8 w-8 shrink-0" aria-hidden="true">
            <circle cx="16" cy="16" r="11.2" fill="none" stroke="#EEF3FB" strokeWidth="1.5" opacity="0.85" />
            <path
              d="M2.5 20.5 C9.5 20.5 11.5 11 16 11 C20.5 11 22.5 20.5 29.5 20.5"
              fill="none"
              stroke="#FFB454"
              strokeWidth="2"
              strokeLinecap="round"
            />
            <circle cx="23.2" cy="8.2" r="1.5" fill="#7ADBE8" />
          </svg>
          <span className="font-display text-[1.45rem] leading-none tracking-tight text-mist-50">
            OpenSpace <span className="italic text-mist-300 group-hover:text-mist-100">Observatory</span>
          </span>
        </Link>
        <nav aria-label="Main" className="flex w-full flex-wrap items-center justify-between gap-x-1 gap-y-0.5 text-[0.7rem] sm:ml-auto sm:w-auto sm:flex-nowrap sm:justify-end sm:gap-1 sm:text-[0.84rem]">
          {NAV.map((item) => {
            const active = item.match.startsWith("/") && !item.match.includes("#") && pathname.startsWith(item.match);
            return (
              <Link
                key={item.href}
                href={item.href}
                aria-current={active ? "page" : undefined}
                className={`whitespace-nowrap rounded-full px-1.5 py-2 transition-colors sm:px-3 sm:py-1.5 ${
                  active ? "bg-mist-100/10 text-signal-300" : "text-mist-300 hover:bg-mist-100/5 hover:text-mist-50"
                }`}
              >
                {item.label}
              </Link>
            );
          })}
        </nav>
      </div>
    </header>
  );
}
