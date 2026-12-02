import Link from "next/link";
import { Suspense } from "react";
import { NewsList } from "@/components/NewsList";
import { COLUMNS, Notice, Panel, ScanTable, Sparkline } from "@/components/ui";
import { api, type Daily, type MarketStatus, type NewsResponse, type Scan } from "@/lib/api";
import { exchangeTime, num, pct, sessionDate, tone } from "@/lib/format";

const BENCHMARKS = [
  { symbol: "SPY", label: "S&P 500 ETF" },
  { symbol: "QQQ", label: "Nasdaq-100 ETF" },
];

const BOARDS = [
  { signal: "gainers", title: "Top gainers", cols: ["close", "change_pct", "volume"] },
  { signal: "losers", title: "Top decliners", cols: ["close", "change_pct", "volume"] },
  { signal: "most_active", title: "Most active ($ volume)", cols: ["close", "change_pct", "dollar_volume"] },
  { signal: "unusual_volume", title: "Unusual volume", cols: ["close", "change_pct", "relative_volume"] },
];

export default function Dashboard() {
  return (
    <div className="space-y-6">
      <Suspense fallback={<div className="h-12 rounded-md bg-panel" />}>
        <StatusBar />
      </Suspense>
      <div className="grid gap-4 sm:grid-cols-2">
        {BENCHMARKS.map((b) => (
          <Suspense key={b.symbol} fallback={<div className="h-24 rounded-md bg-panel" />}>
            <BenchmarkCard {...b} />
          </Suspense>
        ))}
      </div>
      <div className="grid gap-4 lg:grid-cols-2">
        {BOARDS.map((b) => (
          <Suspense key={b.signal} fallback={<div className="h-64 rounded-md bg-panel" />}>
            <Board {...b} />
          </Suspense>
        ))}
      </div>
      <Suspense fallback={<div className="h-48 rounded-md bg-panel" />}>
        <LatestEvents />
      </Suspense>
    </div>
  );
}

async function LatestEvents() {
  const res = await api<NewsResponse>("/api/v1/news?limit=6");
  return (
    <Panel title="Latest company events (SEC filings)" right={<Link href="/news" className="text-xs text-muted hover:text-ink">All events →</Link>}>
      {!res.ok ? (
        <div className="p-3"><Notice>{res.error}</Notice></div>
      ) : (
        <NewsList items={res.data.items} empty={<>No stored events. Run <code>python -m app.ingest --news AAPL</code> in <code>backend/</code> (needs SEC_USER_AGENT).</>} />
      )}
    </Panel>
  );
}

async function StatusBar() {
  const res = await api<MarketStatus>("/api/v1/market/status");
  if (!res.ok) return <Notice>{res.error}</Notice>;
  const s = res.data;
  return (
    <div className="flex flex-wrap items-center gap-x-6 gap-y-1 rounded-md border border-line bg-panel px-4 py-3">
      <span className="font-medium">US · NYSE / Nasdaq</span>
      <span className="flex items-center gap-2">
        <span className={`h-2 w-2 rounded-full ${s.is_open ? "bg-up" : "bg-muted"}`} aria-hidden />
        {s.is_open ? "Market open" : "Market closed"}
      </span>
      <span className="text-muted">
        Exchange time <span className="num text-ink">{exchangeTime(s.exchange_time, s.exchange_timezone)}</span>
      </span>
      <span className="text-muted">
        {s.is_open ? "Closes" : "Opens"}{" "}
        <span className="num text-ink">{exchangeTime(s.is_open ? s.next_close : s.next_open, s.exchange_timezone)}</span>
      </span>
      <span className="ml-auto rounded border border-accent/40 px-2 py-0.5 text-xs text-accent">
        End-of-day data · last session {sessionDate(s.last_completed_session)}
      </span>
    </div>
  );
}

async function BenchmarkCard({ symbol, label }: { symbol: string; label: string }) {
  const res = await api<Daily>(`/api/v1/stocks/${symbol}/daily?outputsize=60&refresh=false`);
  return (
    <Link href={`/stock/${symbol}`} className="block rounded-md border border-line bg-panel p-4 hover:border-muted">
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
        <p className="mt-2 text-xs text-muted">No stored data. Run <code>python -m app.ingest {symbol}</code>.</p>
      )}
    </Link>
  );
}

async function Board({ signal, title, cols }: { signal: string; title: string; cols: string[] }) {
  const res = await api<Scan>(`/api/v1/scanner?signal=${signal}&limit=8`);
  return (
    <Panel title={title} right={<Link href={`/scanner?signal=${signal}`} className="text-xs text-muted hover:text-ink">Full list →</Link>}>
      {!res.ok ? (
        <div className="p-3"><Notice>{res.error}</Notice></div>
      ) : res.data.symbols_scanned === 0 && res.data.stale_symbols.length === 0 ? (
        <p className="px-3 py-4 text-muted">
          No stored data yet. Run <code>python -m app.ingest --universe universe/us_core.txt</code> in <code>backend/</code>.
        </p>
      ) : (
        <>
          <ScanTable rows={res.data.results} columns={cols.map((c) => COLUMNS[c])} />
          <p className="border-t border-line px-3 py-2 text-xs text-muted">
            Session {sessionDate(res.data.expected_session)} · {res.data.symbols_scanned} {res.data.symbols_scanned === 1 ? "stock" : "stocks"} scanned
            {res.data.stale_symbols.length > 0 && ` · ${res.data.stale_symbols.length} excluded (data not current)`}
          </p>
        </>
      )}
    </Panel>
  );
}
