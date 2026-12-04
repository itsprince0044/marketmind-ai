"use client";

import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";
import { MARKETS, marketOf, type MarketCode } from "@/lib/market";

// A stock page is one listing, so switching market from it goes to that market's dashboard instead.
export function MarketSwitcher() {
  const pathname = usePathname();
  const current = marketOf(Object.fromEntries(useSearchParams()));
  const base = pathname.startsWith("/stock/") ? "/" : pathname;

  return (
    <nav className="flex gap-1 rounded border border-line p-0.5" aria-label="Market">
      {(Object.keys(MARKETS) as MarketCode[]).map((m) => (
        <Link key={m} href={m === "US" ? base : `${base}?market=${m}`} aria-current={m === current ? "page" : undefined}
          className={`rounded px-2 py-0.5 text-xs ${m === current ? "bg-raised text-ink" : "text-muted hover:text-ink"}`}>
          {MARKETS[m]}
        </Link>
      ))}
    </nav>
  );
}

const NAV = [["/", "Dashboard"], ["/scanner", "Scanner"], ["/news", "News"], ["/calendar", "Calendar"], ["/accuracy", "Forecasts"], ["/assistant", "Assistant"]];

/** Main navigation; keeps the selected market across pages. */
export function MainNav() {
  const market = marketOf(Object.fromEntries(useSearchParams()));
  return (
    <nav className="flex flex-wrap gap-x-4 gap-y-1 text-muted">
      {NAV.map(([href, label]) => (
        <Link key={href} href={market === "US" || href === "/assistant" ? href : `${href}?market=${market}`}
          className="hover:text-ink">{label}</Link>
      ))}
    </nav>
  );
}
