import Link from "next/link";
import { Suspense } from "react";
import { ForecastPanel } from "@/components/ForecastPanel";
import { EventList, HeadlineList } from "@/components/Headlines";
import { NewsList } from "@/components/NewsList";
import { AgentTable } from "@/components/OutlookSection";
import PriceChart from "@/components/PriceChart";
import { Notice, Panel } from "@/components/ui";
import { api, type Bar, type Daily, type CalendarResponse, type HeadlinesResponse, type NewsResponse, type StockAgents, type StockForecast, type StockNote, type Watchlist, type Health } from "@/lib/api";
import { HealthPanel } from "@/components/Insights";
import { practiceTrade, toggleWatch } from "@/lib/personal-actions";
import { compact, num, pct, sessionDate, tone } from "@/lib/format";
import { MARKETS, marketOf, marketQuery, withMarket, type MarketCode } from "@/lib/market";

const SOURCES: Record<string, string> = { yahoo: "Yahoo Finance", twelvedata: "Twelve Data" };
const RANGES = { "3M": 63, "6M": 126, "1Y": 252, "5Y": 1260, Max: 5000 } as const;
type Range = keyof typeof RANGES;

export default function StockPage({ params, searchParams }: PageProps<"/stock/[symbol]">) {
  return (
    <Suspense fallback={<p className="text-muted">Loading… (first visit to a symbol fetches its history from the provider)</p>}>
      <Stock params={params} searchParams={searchParams} />
    </Suspense>
  );
}

async function Stock({ params, searchParams }: Pick<PageProps<"/stock/[symbol]">, "params" | "searchParams">) {
  const symbol = (await params).symbol.toUpperCase();
  const sp = await searchParams;
  const market = marketOf(sp);
  const range: Range = typeof sp.range === "string" && sp.range in RANGES ? (sp.range as Range) : "1Y";
  const res = await api<Daily>(
    `/api/v1/stocks/${encodeURIComponent(symbol)}/daily?outputsize=${RANGES[range]}${marketQuery(market)}`);

  if (!res.ok) {
    return (
      <div className="space-y-3">
        <h1 className="text-xl font-semibold">{symbol}</h1>
        <Notice>{res.status === 404 ? `No ${MARKETS[market]} daily data found for ${symbol}.` : res.error}</Notice>
        {res.status === 404 && <p className="text-sm text-muted">Check the ticker, or switch market at the top (BP in the UK is a different listing from BP in the US).</p>}
      </div>
    );
  }
  const { meta, validation: v, latest: l, bars } = res.data;
  if (!l) return <Notice>No valid bars stored for {symbol}.</Notice>;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end gap-x-6 gap-y-2">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">{meta.symbol}</h1>
          <p className="text-xs text-muted">{[MARKETS[market], meta.exchange, meta.mic_code, meta.currency].filter(Boolean).join(" · ")}</p>
        </div>
        <div className="flex items-baseline gap-3">
          <span className="num text-3xl">{num(l.close)}</span>
          <span className={`num text-lg ${tone(l.change)}`}>{l.change != null && l.change > 0 ? "+" : ""}{num(l.change)}</span>
          <span className={`num text-lg ${tone(l.change_pct)}`}>{pct(l.change_pct)}</span>
        </div>
        <p className="text-xs text-muted sm:ml-auto sm:text-right">
          Close of {sessionDate(l.date)} · end-of-day, not live
          <br />
          Source: {(meta.source && SOURCES[meta.source]) ?? meta.source} · {meta.price_adjustment}-adjusted · times in {meta.exchange_timezone}
        </p>
      </div>

      <Suspense fallback={<div className="h-9" />}>
        <StockActions symbol={meta.symbol} market={market} error={typeof sp.error === "string" ? sp.error : null} />
      </Suspense>

      {v.calendar_warning && <Notice kind="warn">{v.calendar_warning}</Notice>}
      {(v.is_stale || meta.refresh_error) && !v.calendar_warning && (
        <Notice kind="warn">
          Data may be out of date: latest stored session is {sessionDate(l.date)}
          {v.last_completed_session && `, latest completed session is ${sessionDate(v.last_completed_session)}`}.
          {meta.refresh_error && <> Refresh failed: {meta.refresh_error}</>}
        </Notice>
      )}

      <Panel
        title="Daily price"
        right={
          <nav className="flex gap-1" aria-label="Chart range">
            {(Object.keys(RANGES) as Range[]).map((r) => (
              <Link
                key={r}
                href={withMarket(`/stock/${meta.symbol}?range=${r}`, market)}
                aria-current={r === range ? "page" : undefined}
                className={`rounded px-2 py-0.5 text-xs ${r === range ? "bg-raised text-ink" : "text-muted hover:text-ink"}`}
              >
                {r}
              </Link>
            ))}
          </nav>
        }
      >
        <PriceChart bars={bars} />
      </Panel>

      <Suspense fallback={<Panel title="Today in plain words"><p className="px-3 py-4 text-muted">Reading the day…</p></Panel>}>
        <StockNotePanel symbol={meta.symbol} market={market} />
      </Suspense>

      <Suspense fallback={<Panel title="Company health"><p className="px-3 py-4 text-muted">Reading the filings…</p></Panel>}>
        <StockHealth symbol={meta.symbol} market={market} />
      </Suspense>

      <div className="grid gap-4 lg:grid-cols-2">
        <Panel title="Key statistics">
          <dl className="grid grid-cols-2 gap-x-4 gap-y-2 p-3">
            <Stat label="Open" value={num(l.open)} />
            <Stat label="Day range" value={`${num(l.low)} – ${num(l.high)}`} />
            <Stat label="Volume" value={compact(l.volume)} />
            <Stat label="Avg volume (20d)" value={compact(l.avg_volume_20)} />
            <Stat label="Relative volume" value={l.relative_volume == null ? "—" : `${num(l.relative_volume)}×`} />
            <Stat label="20-day return" value={pct(l.return_20d)} className={tone(l.return_20d)} />
            <Stat label="52-week range" value={`${num(l.low_52w)} – ${num(l.high_52w)}`} />
            <Stat label="Volatility (20d, ann.)" value={l.volatility_20d == null ? "—" : `${num(l.volatility_20d, 1)}%`} />
          </dl>
          {l.high_52w != null && l.low_52w != null && <RangeBar low={l.low_52w} high={l.high_52w} value={l.close} />}
          <details className="border-t border-line px-3 py-2 text-xs text-muted">
            <summary className="cursor-pointer hover:text-ink">What do these numbers mean?</summary>
            <dl className="mt-2 space-y-1.5">
              {EXPLAIN.map(([k, v]) => <div key={k}><dt className="inline font-medium text-ink">{k}: </dt><dd className="inline">{v}</dd></div>)}
            </dl>
          </details>
        </Panel>

        <Panel title="What the numbers say">
          <ul className="space-y-1.5 p-3">
            {readings(l).map((r) => <li key={r}>{r}</li>)}
          </ul>
          <p className="border-t border-line px-3 py-2 text-xs text-muted">
            These describe what already happened, not what happens next.
          </p>
        </Panel>
      </div>

      {market === "US" && (
        <Suspense fallback={<Panel title="Prediction agents"><p className="px-3 py-4 text-muted">Loading agents…</p></Panel>}>
          <StockAgentsPanel symbol={meta.symbol} />
        </Suspense>
      )}

      <Suspense fallback={<Panel title="Next-session outlook"><p className="px-3 py-4 text-muted">Loading forecast…</p></Panel>}>
        <StockForecastPanel symbol={meta.symbol} market={market} />
      </Suspense>

      <Suspense fallback={<Panel title="Headlines"><p className="px-3 py-4 text-muted">Loading news…</p></Panel>}>
        <StockNews symbol={meta.symbol} market={market} />
      </Suspense>

      <details className="group rounded-md border border-line bg-panel">
        <summary className="cursor-pointer select-none px-3 py-2 text-sm text-muted hover:text-ink">
          Technical details: indicators, recent sessions, data quality
        </summary>
      <div className="grid gap-4 border-t border-line p-3 lg:grid-cols-3 [&>*]:min-w-0">
        <Panel title="Indicators">
          <dl className="grid grid-cols-2 gap-x-4 gap-y-2 p-3">
            <Stat label="RSI 14" value={num(l.rsi_14, 1)} />
            <Stat label="MACD (12,26,9)" value={num(l.macd)} />
            <Stat label="MACD signal" value={num(l.macd_signal)} />
            <Stat label="MACD histogram" value={num(l.macd_hist)} className={tone(l.macd_hist)} />
            <Stat label="SMA 20" value={num(l.sma_20)} />
            <Stat label="SMA 50" value={num(l.sma_50)} />
            <Stat label="SMA 200" value={num(l.sma_200)} />
            <Stat label="Move vs typical" value={l.change_zscore == null ? "—" : `${num(l.change_zscore, 1)}σ`} />
          </dl>
        </Panel>

        <div className="lg:col-span-2">
          <Panel title="Recent sessions">
            <div className="overflow-x-auto">
              <table className="w-full">
                <thead className="text-xs text-muted">
                  <tr className="border-b border-line">
                    {["Date", "Open", "High", "Low", "Close", "Chg %", "Volume", "Rel vol"].map((h, i) => (
                      <th key={h} scope="col" className={`px-3 py-2 font-normal ${i ? "text-right" : "text-left"}`}>{h}</th>
                    ))}
                  </tr>
                </thead>
                <tbody className="num">
                  {bars.slice(-10).reverse().map((b) => (
                    <tr key={b.date} className="border-b border-line/60 last:border-0">
                      <td className="px-3 py-1.5 whitespace-nowrap">{b.date}</td>
                      <td className="px-3 py-1.5 text-right">{num(b.open)}</td>
                      <td className="px-3 py-1.5 text-right">{num(b.high)}</td>
                      <td className="px-3 py-1.5 text-right">{num(b.low)}</td>
                      <td className="px-3 py-1.5 text-right">{num(b.close)}</td>
                      <td className={`px-3 py-1.5 text-right ${tone(b.change_pct)}`}>{pct(b.change_pct)}</td>
                      <td className="px-3 py-1.5 text-right">{compact(b.volume)}</td>
                      <td className="px-3 py-1.5 text-right">{b.relative_volume == null ? "—" : `${num(b.relative_volume)}×`}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Panel>
        </div>

        <Panel title="Data quality">
          <dl className="space-y-2 p-3">
            <Row label="Sessions stored" value={`${v.rows_accepted.toLocaleString()} (${v.calendar} calendar)`} />
            <Row label="Missing sessions" value={v.missing_sessions.length ? `${v.missing_sessions.length} (latest ${v.missing_sessions.at(-1)})` : "None"} />
            <Row label="Rejected rows (last fetch)" value={String(meta.last_ingestion?.rows_rejected ?? "—")} />
            <Row label="Last fetch" value={meta.last_ingestion ? `${meta.last_ingestion.status}, ${meta.last_ingestion.mode}, ${new Date(meta.last_ingestion.finished_at).toISOString().slice(0, 16).replace("T", " ")} UTC` : "—"} />
            <Row label="Status" value={v.is_stale ? "Stale" : "Current"} />
          </dl>
          <p className="border-t border-line px-3 py-2 text-xs text-muted">
            Company fundamentals (revenue, EPS, P/E, dividends) aren&apos;t connected yet.
          </p>
        </Panel>
      </div>
      </details>
    </div>
  );
}

/** Follow the stock (alerts) or try it with pretend money, right where the user is looking. */
async function StockActions({ symbol, market, error }: { symbol: string; market: MarketCode; error: string | null }) {
  const w = await api<Watchlist>(`/api/v1/watchlist?${marketQuery(market).slice(1)}`);
  const watching = w.ok && w.data.items.some((i) => i.symbol === symbol);
  const back = withMarket(`/stock/${symbol}`, market);
  return (
    <div className="space-y-2">
      {error && <Notice>{error}</Notice>}
      <div className="flex flex-wrap items-center gap-2">
        <form action={toggleWatch}>
          <input type="hidden" name="symbol" value={symbol} />
          <input type="hidden" name="market" value={market} />
          <input type="hidden" name="watching" value={watching ? "1" : "0"} />
          <input type="hidden" name="back" value={back} />
          <button className={`rounded border px-3 py-1.5 text-sm ${watching ? "border-accent bg-accent/10 text-accent" : "border-line hover:border-accent hover:text-accent"}`}>
            {watching ? "★ Watching" : "☆ Watch for alerts"}
          </button>
        </form>
        <form action={practiceTrade} className="flex items-center gap-1">
          <input type="hidden" name="symbol" value={symbol} />
          <input type="hidden" name="market" value={market} />
          <input type="hidden" name="side" value="buy" />
          <input type="hidden" name="back" value={withMarket("/practice", market)} />
          <label htmlFor="pr-amt" className="sr-only">Pretend amount</label>
          <input id="pr-amt" name="amount" type="number" min="1" step="any" defaultValue={1000}
            className="num w-24 rounded border border-line bg-panel px-2 py-1.5 text-sm focus:border-accent focus:outline-none" />
          <button className="rounded border border-line px-3 py-1.5 text-sm hover:border-up hover:text-up">Practice buy</button>
        </form>
        <span className="text-xs text-muted">Pretend money only · <Link href={withMarket("/practice", market)} className="hover:text-ink">your practice →</Link></span>
      </div>
    </div>
  );
}

const EXPLAIN = [
  ["Open", "the first trade price of the day."],
  ["Day range", "the lowest and highest prices traded that day."],
  ["Volume", "how many shares changed hands. More than usual often means news."],
  ["Relative volume", "today's volume divided by the 20-day average: 2× means twice as busy as normal."],
  ["20-day return", "how much the price changed over about one month of trading days."],
  ["52-week range", "the lowest and highest closes over the past year; the bar shows where today sits."],
  ["Volatility", "how much the price typically swings in a year. 20% is calm for a stock; 50% is bumpy."],
];

async function StockHealth({ symbol, market }: { symbol: string; market: MarketCode }) {
  const res = await api<Health>(`/api/v1/stocks/${encodeURIComponent(symbol)}/health?${marketQuery(market).slice(1)}`);
  return res.ok ? <HealthPanel h={res.data} /> : null;
}

const NOTE_LABEL: Record<string, [string, string]> = {
  what: ["What happened", "text-ink"], why: ["Why it may have moved", "text-ink"], history: ["Past 5 years", "text-ink"], model: ["What the models say", "text-accent"],
  money: ["What it means in money", "text-ink"], when: ["When to watch", "text-accent"],
};

async function StockNotePanel({ symbol, market }: { symbol: string; market: MarketCode }) {
  const res = await api<StockNote>(`/api/v1/stocks/${encodeURIComponent(symbol)}/note?${marketQuery(market)}`);
  if (!res.ok || !res.data.available) return null;
  const n = res.data;
  return (
    <Panel title="Today in plain words" right={<Link href="/assistant" className="text-xs text-accent hover:underline">Ask Mind →</Link>}>
      <dl className="divide-y divide-line/60">
        {n.lines.map((l) => (
          <div key={l.text} className="grid gap-1 px-3 py-2.5 sm:grid-cols-[11rem_1fr]">
            <dt className={`text-xs font-medium uppercase tracking-wide ${NOTE_LABEL[l.kind][1]}`}>{NOTE_LABEL[l.kind][0]}</dt>
            <dd className="leading-relaxed">
              {l.text}
              {l.links && (
                <ul className="mt-1 space-y-0.5 text-sm">
                  {l.links.map((n) => (
                    <li key={n.url}>
                      <a href={n.url} target="_blank" rel="noopener noreferrer" className="text-accent hover:underline">{n.title}</a>
                      <span className="text-xs text-muted"> · {n.source}</span>
                    </li>
                  ))}
                </ul>
              )}
            </dd>
          </div>
        ))}
      </dl>
      <p className="border-t border-line px-3 py-2 text-xs text-muted">{n.disclaimer}</p>
    </Panel>
  );
}

async function StockForecastPanel({ symbol, market }: { symbol: string; market: MarketCode }) {
  const res = await api<StockForecast>(`/api/v1/stocks/${encodeURIComponent(symbol)}/forecast?${marketQuery(market)}`);
  return res.ok ? <ForecastPanel data={res.data} market={market} /> : <Notice>{res.error}</Notice>;
}

async function StockAgentsPanel({ symbol }: { symbol: string }) {
  const res = await api<StockAgents>(`/api/v1/outlook/stock/${encodeURIComponent(symbol)}`);
  if (!res.ok) return <Notice>{res.error}</Notice>;
  const a = res.data;
  if (!a.available) return null; // only S&P 500 members are scored
  const day = (d: string) => sessionDate(d).replace(/ \d{4}$/, "");
  const lean = a.rank <= 50 ? "text-up" : a.rank > a.stocks_scored - 50 ? "text-down" : "text-ink";
  return (
    <Panel title={`Prediction agents · ${day(a.as_of)} → ${day(a.window_end)}`}>
      <div className="space-y-1 p-3 text-sm">
        <p>
          The judge ranks {symbol} <span className={`num ${lean}`}>#{a.rank} of {a.stocks_scored}</span> S&amp;P 500 stocks
          for the next 5 trading days. <span className="text-up">{a.bullish.length} agents bullish</span>,{" "}
          <span className="text-down">{a.bearish.length} bearish</span>, {a.agents.length - a.bullish.length - a.bearish.length} neutral.
        </p>
        <p className="text-xs text-muted">
          Each agent ranks every stock; &ldquo;better than 80%&rdquo; means it rates {symbol} above 80% of the index.
          The judge&apos;s own top 10 did {pct(a.judge.up.per_year_pct, 1)} a year vs SPY over the past 5 years.
        </p>
      </div>
      <div className="border-t border-line px-3">
        <AgentTable agents={a.agents} votes={a.votes} />
      </div>
      <p className="border-t border-line px-3 py-2 text-xs text-muted">{a.disclaimer}</p>
    </Panel>
  );
}

async function StockNews({ symbol, market }: { symbol: string; market: MarketCode }) {
  const q = `symbol=${encodeURIComponent(symbol)}${marketQuery(market)}`;
  const [heads, cal] = await Promise.all([
    api<HeadlinesResponse>(`/api/v1/headlines?limit=12&${q}`),
    api<CalendarResponse>(`/api/v1/calendar?days_back=400&days_ahead=60&${q}`),
  ]);
  const today = new Date().toISOString().slice(0, 10);
  return (
    <div className="grid gap-4 lg:grid-cols-2 [&>*]:min-w-0">
      <Panel title="Headlines" right={<Link href={withMarket("/news", market)} className="text-xs text-muted hover:text-ink">All news →</Link>}>
        {!heads.ok ? (
          <div className="p-3"><Notice>{heads.error}</Notice></div>
        ) : (
          <>
            {heads.data.refresh_error && (
              <div className="p-3 pb-0"><Notice kind="warn">Couldn&apos;t check for new headlines: {heads.data.refresh_error}</Notice></div>
            )}
            <HeadlineList items={heads.data.items} market={market} showSymbol={false} empty={`No recent headlines for ${symbol}.`} />
          </>
        )}
      </Panel>
      <Panel title="Earnings & dividends" right={<Link href={withMarket("/calendar", market)} className="text-xs text-muted hover:text-ink">Calendar →</Link>}>
        {!cal.ok ? (
          <div className="p-3"><Notice>{cal.error}</Notice></div>
        ) : (
          <>
            <EventList market={market} showSymbol={false}
              events={[...cal.data.events.filter((e) => e.date >= today), ...cal.data.events.filter((e) => e.date < today).reverse()]}
              empty={`No earnings or dividend dates found for ${symbol}.`} />
            <p className="border-t border-line px-3 py-2 text-xs text-muted">{cal.data.coverage}</p>
          </>
        )}
      </Panel>
      {market === "US" && (
        <div className="lg:col-span-2">
          <Suspense fallback={<Panel title="Company filings (SEC)"><p className="px-3 py-4 text-muted">Checking SEC EDGAR for new filings…</p></Panel>}>
            <SecFilings symbol={symbol} />
          </Suspense>
        </div>
      )}
    </div>
  );
}

async function SecFilings({ symbol }: { symbol: string }) {
  const res = await api<NewsResponse>(`/api/v1/stocks/${encodeURIComponent(symbol)}/news?limit=15`);
  return (
    <Panel
      title="Company filings (SEC)"
      right={<Link href="/news?tab=filings" className="text-xs text-muted hover:text-ink">All filings →</Link>}
    >
      {!res.ok ? (
        <div className="p-3"><Notice>{res.error}</Notice></div>
      ) : (
        <>
          {res.data.refresh_error && (
            <div className="p-3 pb-0"><Notice kind="warn">Couldn&apos;t check for new filings: {res.data.refresh_error}</Notice></div>
          )}
          <NewsList items={res.data.items} showSymbol={false} empty={`No stored SEC filings for ${symbol}.`} />
        </>
      )}
    </Panel>
  );
}

function readings(l: Bar): string[] {
  const out: string[] = [];
  for (const [key, label] of [["sma_20", "SMA 20"], ["sma_50", "SMA 50"], ["sma_200", "SMA 200"]] as const) {
    const sma = l[key];
    if (sma != null) out.push(`Price is ${num(Math.abs((l.close / sma - 1) * 100), 1)}% ${l.close >= sma ? "above" : "below"} its ${label.slice(4)}-day average (${label}).`);
  }
  if (l.rsi_14 != null) {
    const zone = l.rsi_14 >= 70 ? "it has risen fast lately (70+ is usually called overbought)" : l.rsi_14 <= 30 ? "it has fallen fast lately (30 or less is usually called oversold)" : "momentum is neither stretched up nor down";
    out.push(`Momentum (RSI) is ${num(l.rsi_14, 0)}: ${zone}.`);
  }
  if (l.macd != null && l.macd_signal != null) {
    const cross = l.macd_cross === 1 ? " It crossed above on this session." : l.macd_cross === -1 ? " It crossed below on this session." : "";
    out.push(`Short-term trend (MACD) is ${l.macd >= l.macd_signal ? "pointing up" : "pointing down"}.${cross}`);
  }
  if (l.sma_50_200_cross === 1) out.push("SMA 50 crossed above SMA 200 on this session (golden cross).");
  if (l.sma_50_200_cross === -1) out.push("SMA 50 crossed below SMA 200 on this session (death cross).");
  if (l.relative_volume != null) out.push(`Trading was ${l.relative_volume >= 1.5 ? "busier than usual" : l.relative_volume <= 0.7 ? "quieter than usual" : "about normal"}: ${num(l.relative_volume)}× its 20-day average volume.`);
  if (l.pct_from_52w_high != null) out.push(l.pct_from_52w_high === 0 ? "Price closed at a 52-week high." : `Price is ${num(Math.abs(l.pct_from_52w_high), 1)}% below its 52-week high.`);
  return out;
}

function Stat({ label, value, className = "" }: { label: string; value: string; className?: string }) {
  return (
    <div>
      <dt className="text-xs text-muted">{label}</dt>
      <dd className={`num ${className}`}>{value}</dd>
    </div>
  );
}

function Row({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex justify-between gap-4">
      <dt className="text-muted">{label}</dt>
      <dd className="text-right">{value}</dd>
    </div>
  );
}

function RangeBar({ low, high, value }: { low: number; high: number; value: number }) {
  const pos = Math.min(100, Math.max(0, ((value - low) / (high - low || 1)) * 100));
  return (
    <div className="px-3 pb-3">
      <div className="relative h-1.5 rounded bg-raised" role="img" aria-label={`Close is at ${pos.toFixed(0)}% of the 52-week range`}>
        <div className="absolute top-1/2 h-3 w-1 -translate-y-1/2 rounded bg-accent" style={{ left: `calc(${pos}% - 2px)` }} />
      </div>
      <div className="num mt-1 flex justify-between text-xs text-muted">
        <span>52w low</span>
        <span>52w high</span>
      </div>
    </div>
  );
}
