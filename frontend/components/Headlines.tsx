import Link from "next/link";
import type { CorporateEvent, Headline } from "@/lib/api";
import { ago, exchangeTime, pct, sessionDate, tone } from "@/lib/format";
import { CURRENCY, withMarket, type MarketCode } from "@/lib/market";

const SOURCES: Record<string, string> = { yahoo_rss: "Yahoo Finance", google_news: "Google News", nasdaq: "Nasdaq", yahoo: "Yahoo Finance" };

/** Smart news list: each story with its picture, the stock it is about, that stock's last move, what the
 * prediction agents say and any earnings nearby. Titles only: MarketMind doesn't copy or rate the articles. */
export function HeadlineList({ items, market, showSymbol = true, empty }: {
  items: Headline[]; market: MarketCode; showSymbol?: boolean; empty: React.ReactNode;
}) {
  if (!items.length) return <p className="px-3 py-4 text-muted">{empty}</p>;
  return (
    <ul>
      {items.map((h) => (
        <li key={h.id} className="flex gap-3 border-b border-line/60 px-3 py-3 last:border-0">
          <a href={h.url} target="_blank" rel="noopener noreferrer nofollow" tabIndex={-1} aria-hidden="true" className="shrink-0">
            <Thumb h={h} />
          </a>
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-x-1.5 text-xs text-muted">
              <span className="font-medium text-ink/80">{h.publisher ?? SOURCES[h.source] ?? h.source}</span>
              <span aria-hidden="true">·</span>
              <time dateTime={h.published_at} title={exchangeTime(h.published_at, "UTC")}>{ago(h.published_at)}</time>
            </div>
            <a href={h.url} target="_blank" rel="noopener noreferrer nofollow"
              className="mt-0.5 line-clamp-2 font-medium leading-snug hover:text-accent">
              {h.title}
            </a>
            <Chips h={h} market={market} showSymbol={showSymbol} />
          </div>
        </li>
      ))}
    </ul>
  );
}

function Thumb({ h }: { h: Headline }) {
  const box = "h-[62px] w-[88px] rounded-md";
  if (h.image_url) {
    // eslint-disable-next-line @next/next/no-img-element -- publishers' images from any host; no-referrer keeps the page private
    return <img src={h.image_url} alt="" loading="lazy" referrerPolicy="no-referrer" className={`${box} bg-raised object-cover`} />;
  }
  const name = h.publisher ?? SOURCES[h.source] ?? h.source;
  let hue = 0;
  for (const c of name) hue = (hue * 31 + c.charCodeAt(0)) % 360;
  return (
    <div className={`${box} flex flex-col items-center justify-center gap-0.5 border border-line`}
      style={{ background: `hsl(${hue} 45% 50% / 0.14)` }}>
      <span className="text-lg font-semibold" style={{ color: `hsl(${hue} 55% 45%)` }}>{name.replace(/^www\./, "")[0]?.toUpperCase()}</span>
      <span className="max-w-[80px] truncate text-[10px] text-muted">{name.replace(/^www\./, "")}</span>
    </div>
  );
}

const chip = "rounded px-1.5 py-0.5 text-xs";

function Chips({ h, market, showSymbol }: { h: Headline; market: MarketCode; showSymbol: boolean }) {
  const weekday = (d: string) => sessionDate(d).split(" ")[0];
  const m = h.move, a = h.agents;
  if (!h.symbol && !showSymbol) return null;
  return (
    <div className="num mt-1.5 flex flex-wrap items-center gap-1.5">
      {!h.symbol ? (
        <span className={`${chip} bg-raised text-muted`}>Market</span>
      ) : (
        <Link href={withMarket(`/stock/${h.symbol}`, market)}
          className={`${chip} border border-line font-medium hover:border-accent hover:text-accent`}
          title={m ? `${h.symbol} close-to-close change on ${sessionDate(m.session)}` : `Open ${h.symbol}`}>
          {showSymbol && h.symbol}
          {m && <span className={`${showSymbol ? "ml-1" : ""} ${tone(m.change_pct)}`}>{pct(m.change_pct, 1)} {weekday(m.session)}</span>}
          {!showSymbol && !m && h.symbol}
        </Link>
      )}
      {a && (a.bullish > 0 || a.bearish > 0) && (
        <span className={`${chip} bg-raised text-muted`}
          title={`Of the ${a.total} prediction agents in the week-ending ${sessionDate(a.as_of)} outlook: how many lean up or down on this stock. Leanings, not advice.`}>
          Agents: <span className="text-up">{a.bullish} up</span> · <span className="text-down">{a.bearish} down</span>
        </span>
      )}
      {h.earnings && (
        <span className={`${chip} border border-accent/50 text-accent`} title="Earnings report date (from the Nasdaq calendar)">
          Earnings {sessionDate(h.earnings).slice(0, -5)}
        </span>
      )}
    </div>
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
