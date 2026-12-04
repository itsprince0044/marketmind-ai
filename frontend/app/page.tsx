import Link from "next/link";
import { Suspense } from "react";
import { MarketSummary } from "@/components/MarketSummary";
import { EventList, HeadlineList } from "@/components/Headlines";
import { COLUMNS, Notice, Panel, ScanTable, Sparkline } from "@/components/ui";
import { api, type Daily, type MarketStatus, type MarketSummary as Summary, type CalendarResponse, type HeadlinesResponse, type Scan } from "@/lib/api";
import { exchangeTime, num, pct, sessionDate, tone } from "@/lib/format";
import { marketOf, marketQuery, withMarket, type MarketCode } from "@/lib/market";

type SP = Promise<Record<string, string | string[] | undefined>>;

const BOARDS = [
  { signal: "gainers", title: "Top gainers", cols: ["close", "change_pct", "volume"] },
  { signal: "losers", title: "Top decliners", cols: ["close", "change_pct", "volume"] },
  { signal: "most_active", title: "Most active (value traded)", cols: ["close", "change_pct", "dollar_volume"] },
  { signal: "unusual_volume", title: "Unusual volume", cols: ["close", "change_pct", "relative_volume"] },
];

export default function Dashboard({ searchParams }: PageProps<"/">) {
  return (
    <Suspense fallback={<div className="h-12 rounded-md bg-panel" />}>
      <Market searchParams={searchParams} />
    </Suspense>
  );
}

async function Market({ searchParams }: { searchParams: SP }) {
  const market = marketOf(await searchParams);
  const status = await api<MarketStatus>(`/api/v1/market/status?market=${market}`);
  if (!status.ok) return <Notice>{status.error}</Notice>;
  const s = status.data;
  const benchmarks = [{ symbol: s.index_proxy, label: s.index_name },
    ...(market === "US" ? [{ symbol: "QQQ", label: "Nasdaq-100 ETF" }] : [])];

  return (
    <div className="space-y-6">
      <StatusBar s={s} />
      {s.calendar_warning && <Notice kind="warn">{s.calendar_warning}</Notice>}
      <Suspense fallback={<div className="h-40 rounded-md bg-panel" />}>
        <SummarySection market={market} />
      </Suspense>
      <div className="grid gap-4 sm:grid-cols-2">
        {benchmarks.map((b) => (
          <Suspense key={b.symbol} fallback={<div className="h-24 rounded-md bg-panel" />}>
            <BenchmarkCard {...b} market={market} />
          </Suspense>
        ))}
      </div>
      <div className="grid gap-4 lg:grid-cols-2">
        {BOARDS.map((b) => (
          <Suspense key={b.signal} fallback={<div className="h-64 rounded-md bg-panel" />}>
            <Board {...b} market={market} />
          </Suspense>
        ))}
      </div>
      <div className="grid gap-4 lg:grid-cols-2">
        <Suspense fallback={<div className="h-48 rounded-md bg-panel" />}>
          <LatestHeadlines market={market} />
        </Suspense>
        <Suspense fallback={<div className="h-48 rounded-md bg-panel" />}>
          <ComingUp market={market} />
        </Suspense>
      </div>
      <p className="text-xs text-muted">Prices: {s.data_source}. {s.note}</p>
    </div>
  );
}

async function SummarySection({ market }: { market: MarketCode }) {
  const res = await api<Summary>(`/api/v1/market/summary?market=${market}`);
  return res.ok ? <MarketSummary s={res.data} market={market} /> : <Notice>{res.error}</Notice>;
}

async function LatestHeadlines({ market }: { market: MarketCode }) {
  const res = await api<HeadlinesResponse>(`/api/v1/headlines?limit=8${marketQuery(market)}`);
  return (
    <Panel title="Latest headlines" right={<Link href={withMarket("/news", market)} className="text-xs text-muted hover:text-ink">All news →</Link>}>
      {!res.ok ? (
        <div className="p-3"><Notice>{res.error}</Notice></div>
      ) : (
        <HeadlineList items={res.data.items} market={market} empty={<>No headlines yet. Run <code>python -m app.feeds</code> in <code>backend/</code>.</>} />
      )}
    </Panel>
  );
}

async function ComingUp({ market }: { market: MarketCode }) {
  const res = await api<CalendarResponse>(`/api/v1/calendar?days_back=0&days_ahead=14${marketQuery(market)}`);
  return (
    <Panel title="Coming up · next 14 days" right={<Link href={withMarket("/calendar", market)} className="text-xs text-muted hover:text-ink">Calendar →</Link>}>
      {!res.ok ? (
        <div className="p-3"><Notice>{res.error}</Notice></div>
      ) : (
        <>
          <EventList events={res.data.events} market={market}
            empty={market === "US" ? "No earnings or ex-dividend dates for tracked stocks in the next 14 days." : "No free source for upcoming earnings or dividend dates in this market."} />
          <p className="border-t border-line px-3 py-2 text-xs text-muted">{res.data.coverage}</p>
        </>
      )}
    </Panel>
  );
}

function StatusBar({ s }: { s: MarketStatus }) {
  const next = s.is_open ? s.next_close : s.next_open;
  return (
    <div className="flex flex-wrap items-center gap-x-6 gap-y-1 rounded-md border border-line bg-panel px-4 py-3">
      <span className="font-medium">{s.name}</span>
      <span className="flex items-center gap-2">
        <span className={`h-2 w-2 rounded-full ${s.is_open ? "bg-up" : "bg-muted"}`} aria-hidden />
        {s.is_open == null ? "Session unknown" : s.is_open ? "Market open" : "Market closed"}
      </span>
      <span className="text-muted">
        Exchange time <span className="num text-ink">{exchangeTime(s.exchange_time, s.exchange_timezone)}</span>
      </span>
      {next && (
        <span className="text-muted">
          {s.is_open ? "Closes" : "Opens"} <span className="num text-ink">{exchangeTime(next, s.exchange_timezone)}</span>
        </span>
      )}
      <span className="ml-auto rounded border border-accent/40 px-2 py-0.5 text-xs text-accent">
        End-of-day data · last session {s.last_completed_session ? sessionDate(s.last_completed_session) : "unknown"}
      </span>
    </div>
  );
}

async function BenchmarkCard({ symbol, label, market }: { symbol: string; label: string; market: MarketCode }) {
  const res = await api<Daily>(`/api/v1/stocks/${symbol}/daily?outputsize=60&refresh=false${marketQuery(market)}`);
  return (
    <Link href={withMarket(`/stock/${symbol}`, market)} className="block rounded-md border border-line bg-panel p-4 hover:border-muted">
      <div className="flex items-start justify-between gap-4">
        <div>
          <div className="font-medium">{symbol}</div>
          <div className="text-xs text-muted">{label}</div>
        </div>
        {res.ok && <Sparkline values={res.data.bars.map((b) => b.close)} />}
      </div>
      {res.ok && res.data.latest ? (
        <div className="mt-2 flex items-baseline gap-3">
          <span className="num text-2xl">{num(res.data.latest.close)}</span>
          <span className={`num ${tone(res.data.latest.change_pct)}`}>{pct(res.data.latest.change_pct)}</span>
          <span className="ml-auto text-xs text-muted">
            {sessionDate(res.data.latest.date)}
            {res.data.validation.is_stale && <span className="ml-1 text-accent">· stale</span>}
          </span>
        </div>
      ) : (
        <p className="mt-2 text-xs text-muted">
          No stored data. Run <code>python -m app.ingest {market !== "US" && `--market ${market} `}{symbol}</code>.
        </p>
      )}
    </Link>
  );
}

async function Board({ signal, title, cols, market }: { signal: string; title: string; cols: string[]; market: MarketCode }) {
  const res = await api<Scan>(`/api/v1/scanner?signal=${signal}&limit=8${marketQuery(market)}`);
  return (
    <Panel title={title} right={<Link href={withMarket(`/scanner?signal=${signal}`, market)} className="text-xs text-muted hover:text-ink">Full list →</Link>}>
      {!res.ok ? (
        <div className="p-3"><Notice>{res.error}</Notice></div>
      ) : res.data.symbols_scanned === 0 && res.data.stale_symbols.length === 0 ? (
        <p className="px-3 py-4 text-muted">
          No stored data yet. Run <code>python -m app.ingest {market !== "US" && `--market ${market} `}--universe universe/{market.toLowerCase()}_core.txt</code> in <code>backend/</code>.
        </p>
      ) : (
        <>
          <ScanTable rows={res.data.results} columns={cols.map((c) => COLUMNS[c])} market={market} />
          <p className="border-t border-line px-3 py-2 text-xs text-muted">
            Session {res.data.expected_session ? sessionDate(res.data.expected_session) : "unknown"} · {res.data.symbols_scanned} {res.data.symbols_scanned === 1 ? "stock" : "stocks"} scanned
            {res.data.stale_symbols.length > 0 && ` · ${res.data.stale_symbols.length} excluded (data not current)`}
          </p>
        </>
      )}
    </Panel>
  );
}
