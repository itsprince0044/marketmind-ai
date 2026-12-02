import type { Metadata } from "next";
import { Suspense } from "react";
import { MARKETS, marketOf } from "@/lib/market";
import { NewsList } from "@/components/NewsList";
import { Notice, Panel } from "@/components/ui";
import { api, type NewsResponse } from "@/lib/api";

export const metadata: Metadata = { title: "Company events" };

const LABELS = ["bullish", "bearish", "uncertain"];

export default function NewsPage({ searchParams }: PageProps<"/news">) {
  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-xl font-semibold">Company events</h1>
        <p className="text-muted">
          Official SEC filings for stored US stocks (SEC EDGAR covers US-listed companies only). Labels are rule-based interpretations backed by the measured price
          reaction, not predictions.
        </p>
      </div>
      <Suspense fallback={<p className="text-muted">Loading…</p>}>
        <Feed searchParams={searchParams} />
      </Suspense>
    </div>
  );
}

async function Feed({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  const sp = await searchParams;
  const market = marketOf(sp);
  if (market !== "US") {
    return <Notice kind="info">No company-events source is connected for {MARKETS[market]} yet. SEC EDGAR covers US-listed companies only.</Notice>;
  }
  const params = new URLSearchParams({ limit: "60" });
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
      <form className="flex flex-wrap items-end gap-3 rounded-md border border-line bg-panel p-3">
        <Select name="category" label="Category" value={params.get("category")}
          options={categories.ok ? Object.keys(categories.data) : []} />
        <Select name="label" label="Assessment" value={params.get("label")} options={LABELS} />
        <button type="submit" className="rounded bg-accent px-3 py-1.5 font-medium text-bg hover:bg-accent/90">Filter</button>
        <a href="/news" className="rounded border border-line px-3 py-1.5 text-muted hover:text-ink">Reset</a>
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
