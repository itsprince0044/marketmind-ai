import Link from "next/link";
import { Suspense } from "react";
import { MarketSummary } from "@/components/MarketSummary";
import { EventList, HeadlineList } from "@/components/Headlines";
import { Notice, Panel } from "@/components/ui";
import { OutlookSection } from "@/components/OutlookSection";
import { api, type MarketStatus, type MarketSummary as Summary, type CalendarResponse, type HeadlinesResponse, type Heatmap, type Outlook } from "@/lib/api";
import { MarketMap } from "@/components/Insights";
import { exchangeTime, sessionDate } from "@/lib/format";
import { marketOf, marketQuery, withMarket, type MarketCode } from "@/lib/market";

type SP = Promise<Record<string, string | string[] | undefined>>;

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

  return (
    <div className="space-y-6">
      <StatusBar s={s} />
      {s.calendar_warning && <Notice kind="warn">{s.calendar_warning}</Notice>}
      <Suspense fallback={<div className="h-40 rounded-md bg-panel" />}>
        <SummarySection market={market} />
      </Suspense>
      <Suspense fallback={<div className="h-40 rounded-md bg-panel" />}>
        <MapSection market={market} />
      </Suspense>
      <div className="grid gap-4 lg:grid-cols-2">
        <Suspense fallback={<div className="h-48 rounded-md bg-panel" />}>
          <LatestHeadlines market={market} />
        </Suspense>
        <Suspense fallback={<div className="h-48 rounded-md bg-panel" />}>
          <ComingUp market={market} />
        </Suspense>
      </div>
      <p className="text-xs text-muted">
        More: <Link href={withMarket("/scanner", market)} className="underline hover:text-ink">gainers, decliners, most active and unusual volume</Link>.
        Prices: {s.data_source}. {s.note}
      </p>
    </div>
  );
}

async function MapSection({ market }: { market: MarketCode }) {
  const res = await api<Heatmap>(`/api/v1/market/heatmap?market=${market}`);
  return res.ok ? <MarketMap h={res.data} market={market} /> : null;
}

async function SummarySection({ market }: { market: MarketCode }) {
  const res = await api<Summary>(`/api/v1/market/summary?market=${market}`);
  const outlook = market === "US" && (
    <Suspense fallback={<div className="h-72 rounded-md bg-panel" />}>
      <WeeklyOutlook />
    </Suspense>
  );
  return res.ok ? <MarketSummary s={res.data} market={market}>{outlook}</MarketSummary> : <><Notice>{res.error}</Notice>{outlook}</>;
}

async function WeeklyOutlook() {
  const res = await api<Outlook>("/api/v1/outlook");
  return res.ok ? <OutlookSection o={res.data} /> : <Notice>{res.error}</Notice>;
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
