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

const NAV = [["/", "Dashboard"], ["/scanner", "Scanner"], ["/news", "News"], ["/calendar", "Calendar"], ["/accuracy", "Forecasts"], ["/watchlist", "Watchlist"], ["/practice", "Practice"], ["/assistant", "Assistant"]];

/** Main navigation; keeps the selected market across pages. */
export function MainNav({ alerts = 0 }: { alerts?: number }) {
  const market = marketOf(Object.fromEntries(useSearchParams()));
  return (
    <nav className="flex flex-wrap gap-x-4 gap-y-1 text-muted">
      {NAV.map(([href, label]) => (
        <Link key={href} href={market === "US" ? href : `${href}?market=${market}`}
          className="inline-flex items-center gap-1 hover:text-ink">
          {label}
          {href === "/watchlist" && alerts > 0 && (
            <span className="mm-pulse num rounded-full bg-accent px-1.5 text-[10px] font-semibold leading-4 text-bg"
              aria-label={`${alerts} alert${alerts === 1 ? "" : "s"}`}>{alerts}</span>
          )}
        </Link>
      ))}
    </nav>
  );
}
