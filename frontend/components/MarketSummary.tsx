import Link from "next/link";
import type { MarketSummary as Summary, Move } from "@/lib/api";
import { compact, pct, sessionDate, tone } from "@/lib/format";
import { CURRENCY, withMarket, type MarketCode } from "@/lib/market";

const WATCH_MAX = 8; // the full S&P 500 can put 40+ names on one line; the scanner has the rest

const WATCH_LABELS: Record<string, string> = {
  near_52w_high: "near a 52-week high",
  near_52w_low: "near a 52-week low",
  rsi_overbought: "overbought (RSI 70+)",
  rsi_oversold: "oversold (RSI 30 or less)",
  golden_cross: "golden cross (50-day above 200-day)",
  death_cross: "death cross (50-day below 200-day)",
  macd_bullish_cross: "short-term trend turned up (MACD)",
  macd_bearish_cross: "short-term trend turned down (MACD)",
};

/** End-of-day market summary: the first thing a phone user sees on the dashboard. */
export function MarketSummary({ s, market }: { s: Summary; market: MarketCode }) {
  const money = (v: number) => CURRENCY[market] + compact(v);
  const stock = (m: Move, extra: React.ReactNode) => (
    <Link key={m.symbol} href={withMarket(`/stock/${m.symbol}`, market)}
      className="flex justify-between py-1 hover:text-accent">
      <span>{m.symbol}</span>{extra}
    </Link>
  );

  if (!s.breadth) {
    return (
      <Card title="Market summary">
        <p className="text-muted">{s.headline}</p>
      </Card>
    );
  }
  const b = s.breadth;
  const total = b.advancers + b.decliners || 1;
  const rising = s.value_flow!.rising_share;

  return (
    <section className="space-y-3" aria-label="Market summary">
      <Card title={`Summary · ${s.session ? sessionDate(s.session) : "latest"} close`} strong>
        <p className="text-base leading-snug">{s.headline}</p>
        {s.indexes.length > 0 && (
          <p className="mt-2 flex flex-wrap gap-x-4 text-sm text-muted">
            {s.indexes.map((i) => (
              <span key={i.symbol}>
                {i.symbol} <span className={`num ${tone(i.change_pct)}`}>{pct(i.change_pct)}</span>
                {!i.is_current && <span className="text-accent"> ({sessionDate(i.date)})</span>}
              </span>
            ))}
          </p>
        )}
      </Card>

      <div className="grid gap-3 sm:grid-cols-2">
        <Card title="Stocks up vs down">
          <Split left={b.advancers / total} />
          <div className="flex justify-between text-sm">
            <span className="text-up">{b.advancers} rose</span>
            <span className="text-down">{b.decliners} fell</span>
          </div>
          {rising != null && (
            <>
              <p className="mt-3 text-xs text-muted">Where the money went</p>
              <Split left={rising} />
              <div className="flex justify-between text-sm">
                <span className="text-up">{Math.round(rising * 100)}% in rising stocks</span>
                <span className="text-down">{100 - Math.round(rising * 100)}% in falling</span>
              </div>
              <p className="mt-2 text-xs text-muted">
                Share of trading value. Every trade has a buyer and a seller, so this shows where money moved, not
                how many people bought or sold.
              </p>
            </>
          )}
        </Card>

        <Card title="Biggest moves">
          <div className="num text-sm">
            {[...s.gainers!, ...s.losers!].map((m) => stock(m, <span className={tone(m.change_pct)}>{pct(m.change_pct)}</span>))}
          </div>
        </Card>

        <Card title="Getting attention">
          <p className="text-xs text-muted">Volume compared with its 20-day average</p>
          <div className="num text-sm">
            {s.attention!.map((m) => stock(m, <span className={m.relative_volume! >= 1.5 ? "text-accent" : ""}>{m.relative_volume!.toFixed(1)}× normal</span>))}
          </div>
          <p className="mt-2 text-xs text-muted">Most traded</p>
          <div className="num text-sm">
            {s.most_traded!.map((m) => stock(m, <span>{money(m.dollar_volume)}</span>))}
          </div>
        </Card>

        <Card title="Watch next session">
          {s.watch!.length === 0 ? (
            <p className="text-sm text-muted">No stock is near a 52-week extreme, overbought, oversold, or at a fresh trend cross.</p>
          ) : (
            <ul className="space-y-1.5 text-sm">
              {s.watch!.map((w) => (
                <li key={w.signal}>
                  <span className="text-ink">{w.symbols.slice(0, WATCH_MAX).join(", ")}</span>
                  {w.symbols.length > WATCH_MAX && (
                    <Link href={withMarket(`/scanner?signal=${w.signal}`, market)} className="text-accent hover:underline">
                      {" "}+{w.symbols.length - WATCH_MAX} more
                    </Link>
                  )}{" "}
                  <span className="text-muted">{WATCH_LABELS[w.signal] ?? w.description}</span>
                </li>
              ))}
            </ul>
          )}
        </Card>

        <Card title="Model outlook">
          {s.outlook ? (
            <>
              <p className="text-sm">
                For {sessionDate(s.outlook.target_session)}, the model leans up on {s.outlook.lean_up} and down on{" "}
                {s.outlook.lean_down} of {s.outlook.forecasts} stocks.
              </p>
              <p className={`mt-2 text-xs ${s.outlook.verdict.reliable ? "text-up" : "text-accent"}`}>
                {s.outlook.verdict.reliable ? "Has beaten a coin flip out-of-sample. " : "Backtest: no edge over a coin flip. Context only. "}
                <Link href={withMarket("/accuracy", market)} className="underline">See record</Link>
              </p>
            </>
          ) : (
            <p className="text-sm text-muted">No forecasts for the next session yet. They are made after the close.</p>
          )}
        </Card>

        {s.other_markets!.length > 0 && (
          <Card title="Other markets">
            <div className="num text-sm">
              {s.other_markets!.map((o) => (
                <Link key={o.market} href={`/?market=${o.market}`} className="flex justify-between py-1 hover:text-accent">
                  <span>{o.name.split(" (")[0]} <span className="text-muted">({o.index_proxy})</span></span>
                  <span>
                    <span className={tone(o.change_pct)}>{pct(o.change_pct)}</span>
                    {o.date && <span className="ml-2 text-xs text-muted">{sessionDate(o.date).slice(0, 10)}</span>}
                  </span>
                </Link>
              ))}
            </div>
          </Card>
        )}
      </div>

      <p className="text-xs text-muted">
        Based on {s.stocks} stocks tracked in MarketMind, not the whole exchange
        {s.stale_symbols.length > 0 && ` (${s.stale_symbols.length} left out: data not current)`}. End-of-day data. Not investment advice.
      </p>
    </section>
  );
}

function Card({ title, strong, children }: { title: string; strong?: boolean; children: React.ReactNode }) {
  return (
    <div className={`rounded-md border bg-panel p-3 ${strong ? "border-accent/50" : "border-line"}`}>
      <h2 className="mb-2 text-xs font-medium uppercase tracking-wider text-muted">{title}</h2>
      {children}
    </div>
  );
}

function Split({ left }: { left: number }) {
  const l = Math.round(left * 100);
  return (
    <div className="my-1.5 flex h-2.5 overflow-hidden rounded-full" role="img" aria-label={`${l}% versus ${100 - l}%`}>
      <div className="bg-up" style={{ width: `${l}%` }} />
      <div className="bg-down" style={{ width: `${100 - l}%` }} />
    </div>
  );
}
