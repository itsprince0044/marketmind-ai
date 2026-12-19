import type { Metadata } from "next";
import Link from "next/link";
import { Suspense } from "react";
import { Notice, Panel } from "@/components/ui";
import { api, type SearchHit } from "@/lib/api";
import { sessionDate } from "@/lib/format";
import { ENABLED, MARKETS, marketOf, withMarket, type MarketCode } from "@/lib/market";

export const metadata: Metadata = { title: "Search" };

export default function SearchPage({ searchParams }: PageProps<"/search">) {
  return (
    <Suspense fallback={<p className="text-muted">Searching…</p>}>
      <Results searchParams={searchParams} />
    </Suspense>
  );
}

async function Results({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  const sp = await searchParams;
  const market = marketOf(sp);
  const raw = sp.q;
  const q = typeof raw === "string" ? raw.trim().replace(/\s+/g, " ") : "";
  if (!/^[A-Za-z0-9.&' \-]{1,40}$/.test(q)) return <Notice kind="info">Enter a ticker symbol or company name, e.g. AAPL or Tesco.</Notice>;
  const ticker = q.toUpperCase();
  const isTicker = /^[A-Z0-9.\-]{1,10}$/.test(ticker);

  const res = await api<SearchHit[]>(`/api/v1/stocks?q=${encodeURIComponent(q)}${ENABLED.length === 1 ? `&market=${ENABLED[0]}` : ""}`);
  if (!res.ok) return <Notice>{res.error}</Notice>;
  const exact = res.data.some((h) => h.symbol === ticker && h.market === market);
  const named = res.data.some((h) => h.name?.toLowerCase().includes(q.toLowerCase()));

  return (
    <div className="space-y-4">
      <h1 className="text-xl font-semibold">Results for “{q}”</h1>
      <Panel title="Stocks we track">
        {res.data.length === 0 ? (
          <p className="px-3 py-4 text-muted">No tracked stock has a symbol or name matching “{q}”.</p>
        ) : (
          <ul>
            {res.data.map((h) => (
              <li key={`${h.symbol}-${h.market}`} className="border-b border-line/60 last:border-0">
                <Link href={withMarket(`/stock/${h.symbol}`, h.market as MarketCode)} className="flex justify-between gap-4 px-3 py-2 hover:bg-raised">
                  <span className="font-medium">{h.symbol} {h.name && <span className="font-normal">{h.name} </span>}<span className="font-normal text-muted">{MARKETS[h.market as MarketCode] ?? h.market} · {h.exchange}</span></span>
                  <span className="text-xs text-muted">{h.latest_session ? `Data to ${sessionDate(h.latest_session)}` : "No bars"}</span>
                </Link>
              </li>
            ))}
          </ul>
        )}
      </Panel>
      {isTicker && !exact && !named && (
        <p className="text-muted">
          <Link href={withMarket(`/stock/${ticker}`, market)} className="text-accent hover:underline">Look up {ticker} in {MARKETS[market]}</Link> — fetches its history from the data provider if it&apos;s listed there.
        </p>
      )}
    </div>
  );
}
