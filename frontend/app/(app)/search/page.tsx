import type { Metadata } from "next";
import Link from "next/link";
import { Suspense } from "react";
import { Notice, Panel } from "@/components/ui";
import { api, type SearchHit } from "@/lib/api";
import { sessionDate } from "@/lib/format";
import { MARKETS, marketOf, withMarket, type MarketCode } from "@/lib/market";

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
  const q = typeof raw === "string" ? raw.trim().toUpperCase() : "";
  if (!/^[A-Z0-9.\-]{1,10}$/.test(q)) return <Notice kind="info">Enter a ticker symbol, e.g. AAPL.</Notice>;

  const res = await api<SearchHit[]>(`/api/v1/stocks?q=${encodeURIComponent(q)}`);
  if (!res.ok) return <Notice>{res.error}</Notice>;
  const exact = res.data.some((h) => h.symbol === q && h.market === market);

  return (
    <div className="space-y-4">
      <h1 className="text-xl font-semibold">Results for “{q}”</h1>
      <Panel title="Stored symbols">
        {res.data.length === 0 ? (
          <p className="px-3 py-4 text-muted">No stored symbols start with {q}.</p>
        ) : (
          <ul>
            {res.data.map((h) => (
              <li key={h.symbol} className="border-b border-line/60 last:border-0">
                <Link href={withMarket(`/stock/${h.symbol}`, h.market as MarketCode)} className="flex justify-between gap-4 px-3 py-2 hover:bg-raised">
                  <span className="font-medium">{h.symbol} <span className="font-normal text-muted">{MARKETS[h.market as MarketCode] ?? h.market} · {h.exchange}</span></span>
                  <span className="text-xs text-muted">{h.latest_session ? `Data to ${sessionDate(h.latest_session)}` : "No bars"}</span>
                </Link>
              </li>
            ))}
          </ul>
        )}
      </Panel>
      {!exact && (
        <p className="text-muted">
          <Link href={withMarket(`/stock/${q}`, market)} className="text-accent hover:underline">Look up {q} in {MARKETS[market]}</Link> — fetches its history from the data provider if it&apos;s listed there.
        </p>
      )}
    </div>
  );
}
