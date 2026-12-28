"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

const NAV = [
  { href: "/#candidates", label: "Survey", match: "/#candidates" },
  { href: "/#field", label: "Field map", match: "/#field" },
  { href: "/worlds", label: "New worlds", match: "/worlds" },
  { href: "/methods", label: "Method", match: "/methods" },
];

export function SiteHeader() {
  const pathname = usePathname();
  return (
    <header className="sticky top-0 z-50 border-b border-mist-200/10 bg-night-950/80 backdrop-blur-md">
      <div className="mx-auto flex max-w-7xl flex-wrap items-center gap-x-6 gap-y-2 px-5 py-3 sm:px-8">
        <Link href="/" className="group flex items-center gap-2.5" aria-label="OpenSpace Observatory home">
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
        <nav aria-label="Main" className="ml-auto flex items-center gap-1 text-[0.84rem] sm:gap-2">
          {NAV.map((item) => {
            const active = item.match.startsWith("/") && !item.match.includes("#") && pathname.startsWith(item.match);
            return (
              <Link
                key={item.href}
                href={item.href}
                aria-current={active ? "page" : undefined}
                className={`rounded-full px-3 py-1.5 transition-colors ${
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
