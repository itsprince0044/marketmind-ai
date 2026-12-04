import type { Metadata } from "next";
import Link from "next/link";
import { Suspense } from "react";
import { HeadlineList } from "@/components/Headlines";
import { MARKETS, marketOf, marketQuery, withMarket, type MarketCode } from "@/lib/market";
import { NewsList } from "@/components/NewsList";
import { Notice, Panel } from "@/components/ui";
import { api, type HeadlinesResponse, type NewsResponse } from "@/lib/api";
import { ago } from "@/lib/format";

export const metadata: Metadata = { title: "News" };

const LABELS = ["bullish", "bearish", "uncertain"];
type SP = Promise<Record<string, string | string[] | undefined>>;

export default function NewsPage({ searchParams }: PageProps<"/news">) {
  return (
    <div className="space-y-4">
      <h1 className="text-xl font-semibold">News</h1>
      <Suspense fallback={<p className="text-muted">Loading…</p>}>
        <Tabs searchParams={searchParams} />
      </Suspense>
    </div>
  );
}

async function Tabs({ searchParams }: { searchParams: SP }) {
  const sp = await searchParams;
  const market = marketOf(sp);
  const filings = sp.tab === "filings";
  const tab = (on: boolean) => `border-b-2 px-1 pb-1.5 ${on ? "border-accent text-ink" : "border-transparent text-muted hover:text-ink"}`;
  return (
    <div className="space-y-3">
      <nav className="flex gap-5 border-b border-line" aria-label="News type">
        <Link href={withMarket("/news", market)} className={tab(!filings)} aria-current={!filings ? "page" : undefined}>Headlines</Link>
        <Link href={withMarket("/news?tab=filings", market)} className={tab(filings)} aria-current={filings ? "page" : undefined}>
          Company filings (SEC)
        </Link>
      </nav>
      {filings ? <Feed searchParams={searchParams} /> : <Headlines market={market} />}
    </div>
  );
}

async function Headlines({ market }: { market: MarketCode }) {
  const res = await api<HeadlinesResponse>(`/api/v1/headlines?limit=100${marketQuery(market)}`);
  if (!res.ok) return <Notice>{res.error}</Notice>;
  const d = res.data;
  return (
    <>
      {d.refresh_error && <Notice kind="warn">Couldn&apos;t check for new headlines: {d.refresh_error}</Notice>}
      <Panel title={`Latest headlines · ${MARKETS[market]} market and tracked stocks`}
        right={<span className="text-xs text-muted">{d.refreshed_at ? `updated ${ago(d.refreshed_at)}` : "not fetched yet"}</span>}>
        <HeadlineList items={d.items} market={market}
          empty={<>No headlines stored. Run <code>python -m app.feeds</code> in <code>backend/</code>.</>} />
      </Panel>
      <p className="text-xs text-muted">{d.note} Stock headlines refresh hourly; market headlines every 15 minutes while you browse.</p>
    </>
  );
}

async function Feed({ searchParams }: { searchParams: SP }) {
  const sp = await searchParams;
  const market = marketOf(sp);
  if (market !== "US") {
    return <Notice kind="info">No company-events source is connected for {MARKETS[market]} yet. SEC EDGAR covers US-listed companies only.</Notice>;
  }
  const params = new URLSearchParams({ limit: "60" });
  const intro = (
    <p className="text-muted">
      Official SEC filings for stored US stocks. Labels are rule-based interpretations backed by the measured price
      reaction, not predictions.
    </p>
  );
  for (const k of ["category", "label"]) {
    const v = sp[k];
    if (typeof v === "string" && v) params.set(k, v);
  }
  const [categories, feed] = await Promise.all([
    api<Record<string, string>>("/api/v1/news/categories"),
    api<NewsResponse>(`/api/v1/news?${params}`),
  ]);

  return (
    <div className="space-y-3">
      {intro}
      <form className="flex flex-wrap items-end gap-3 rounded-md border border-line bg-panel p-3">
        <input type="hidden" name="tab" value="filings" />
        <Select name="category" label="Category" value={params.get("category")}
          options={categories.ok ? Object.keys(categories.data) : []} />
        <Select name="label" label="Assessment" value={params.get("label")} options={LABELS} />
        <button type="submit" className="rounded bg-accent px-3 py-1.5 font-medium text-on-accent hover:bg-accent/90">Filter</button>
        <a href="/news?tab=filings" className="rounded border border-line px-3 py-1.5 text-muted hover:text-ink">Reset</a>
      </form>
      {!feed.ok ? (
        <Notice>{feed.error}</Notice>
      ) : (
        <Panel title={`${feed.data.items.length} events · source: ${feed.data.source}`}>
          <NewsList
            items={feed.data.items}
            empty={<>No stored events. Run <code>python -m app.ingest --news --universe universe/us_core.txt</code> in <code>backend/</code> (needs SEC_USER_AGENT).</>}
          />
        </Panel>
      )}
    </div>
  );
}

function Select({ name, label, value, options }: { name: string; label: string; value: string | null; options: string[] }) {
  return (
    <div className="space-y-1">
      <label htmlFor={name} className="block text-xs text-muted">{label}</label>
      <select id={name} name={name} defaultValue={value ?? ""}
        className="rounded border border-line bg-raised px-2 py-1.5 focus:border-accent focus:outline-none">
        <option value="">All</option>
        {options.map((o) => <option key={o} value={o}>{o.replaceAll("_", " ")}</option>)}
      </select>
    </div>
  );
}
