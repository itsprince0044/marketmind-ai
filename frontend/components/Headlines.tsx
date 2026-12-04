import Link from "next/link";
import type { CorporateEvent, Headline } from "@/lib/api";
import { ago, exchangeTime, sessionDate } from "@/lib/format";
import { CURRENCY, withMarket, type MarketCode } from "@/lib/market";

const SOURCES: Record<string, string> = { yahoo_rss: "Yahoo Finance", google_news: "Google News", nasdaq: "Nasdaq", yahoo: "Yahoo Finance" };

/** News headlines linking out to the publisher. Titles only: MarketMind doesn't copy or rate the articles. */
export function HeadlineList({ items, market, showSymbol = true, empty }: {
  items: Headline[]; market: MarketCode; showSymbol?: boolean; empty: React.ReactNode;
}) {
  if (!items.length) return <p className="px-3 py-4 text-muted">{empty}</p>;
  return (
    <ul>
      {items.map((h) => (
        <li key={h.id} className="border-b border-line/60 px-3 py-2.5 last:border-0">
          <a href={h.url} target="_blank" rel="noopener noreferrer nofollow" className="leading-snug hover:text-accent">
            {h.title}
          </a>
          <div className="mt-1 flex flex-wrap items-center gap-x-2 text-xs text-muted">
            {showSymbol && h.symbol && (
              <Link href={withMarket(`/stock/${h.symbol}`, market)} className="font-medium text-ink hover:text-accent">{h.symbol}</Link>
            )}
            {showSymbol && !h.symbol && <span className="rounded bg-raised px-1.5">Market</span>}
            <span>{h.publisher}</span>
            <time dateTime={h.published_at} title={exchangeTime(h.published_at, "UTC")}>{ago(h.published_at)}</time>
            <span>via {SOURCES[h.source] ?? h.source}</span>
          </div>
        </li>
      ))}
    </ul>
  );
}

/** Earnings and ex-dividend dates. Only dates a source published: nothing is estimated. */
export function EventList({ events, market, showSymbol = true, empty }: {
  events: CorporateEvent[]; market: MarketCode; showSymbol?: boolean; empty: React.ReactNode;
}) {
  if (!events.length) return <p className="px-3 py-4 text-muted">{empty}</p>;
  return (
    <ul>
      {events.map((e) => (
        <li key={`${e.symbol}-${e.kind}-${e.date}`} className="flex flex-wrap items-baseline gap-x-3 gap-y-1 border-b border-line/60 px-3 py-2 last:border-0">
          <span className="num w-28 shrink-0 text-muted">{sessionDate(e.date).slice(0, -5)}</span>
          {showSymbol && (
            <Link href={withMarket(`/stock/${e.symbol}`, market)} className="w-20 font-medium hover:text-accent">{e.symbol}</Link>
          )}
          <span className={`rounded border px-1.5 text-xs ${e.kind === "earnings" ? "border-accent/50 text-accent" : "border-line text-ink"}`}>
            {e.kind === "earnings" ? "Earnings" : "Ex-dividend"}
          </span>
          <span className="text-sm text-muted">{describe(e, market)}</span>
        </li>
      ))}
    </ul>
  );
}

function describe(e: CorporateEvent, market: MarketCode): string {
  const d = e.details;
  if (e.kind === "earnings") {
    return [d.timing && `Reports ${d.timing}`, d.fiscal_quarter && `quarter ending ${d.fiscal_quarter}`,
      d.eps_forecast && `EPS forecast ${d.eps_forecast}${d.analysts ? ` (${d.analysts} analysts)` : ""}`,
      `via ${SOURCES[e.source] ?? e.source}`].filter(Boolean).join(" · ");
  }
  const cur = d.currency === "GBP" ? "£" : d.currency === "INR" ? "₹" : d.currency === "USD" ? "$" : CURRENCY[market];
  return [e.amount != null && `${cur}${e.amount.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 4 })} per share`,
    d.payment_date && `paid ${sessionDate(d.payment_date).slice(0, -5)}`, `via ${SOURCES[e.source] ?? e.source}`]
    .filter(Boolean).join(" · ");
}
