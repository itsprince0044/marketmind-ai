import type { Metadata } from "next";
import { Suspense } from "react";
import { EventList } from "@/components/Headlines";
import { Notice, Panel } from "@/components/ui";
import { api, type CalendarResponse } from "@/lib/api";
import { ago } from "@/lib/format";
import { MARKETS, marketOf, marketQuery, type MarketCode } from "@/lib/market";

export const metadata: Metadata = { title: "Earnings & dividends" };

type SP = Promise<Record<string, string | string[] | undefined>>;

export default function CalendarPage({ searchParams }: { searchParams: SP }) {
  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-xl font-semibold">Earnings &amp; dividends</h1>
        <p className="text-muted">
          Scheduled results and ex-dividend dates for the stocks tracked in MarketMind. Shares bought on or after the
          ex-dividend date don&apos;t receive that dividend, and the price usually drops by about the dividend that day.
        </p>
      </div>
      <Suspense fallback={<p className="text-muted">Loading…</p>}>
        <Calendar searchParams={searchParams} />
      </Suspense>
    </div>
  );
}

async function Calendar({ searchParams }: { searchParams: SP }) {
  const market = marketOf(await searchParams);
  const res = await api<CalendarResponse>(`/api/v1/calendar?days_back=60&days_ahead=30${marketQuery(market)}`);
  if (!res.ok) return <Notice>{res.error}</Notice>;
  const { events, coverage, refreshed_at } = res.data;
  const today = new Date().toISOString().slice(0, 10);
  const upcoming = events.filter((e) => e.date >= today);
  const recent = events.filter((e) => e.date < today).reverse();

  return (
    <div className="space-y-4">
      <Notice kind="info">
        {coverage} Updated {refreshed_at ? ago(refreshed_at) : "never: run python -m app.feeds in backend/"}.
      </Notice>
      <Panel title={`Coming up · next 30 days · ${MARKETS[market]}`}>
        <EventList events={upcoming} market={market}
          empty={market === "US" ? "No earnings or ex-dividend dates for tracked stocks in the next 30 days." : "No upcoming dates: there is no free source for this market."} />
      </Panel>
      <Panel title="Recent · last 60 days">
        <EventList events={recent} market={market} empty="No earnings or ex-dividend dates in the last 60 days." />
      </Panel>
      <Disclaimer market={market} />
    </div>
  );
}

function Disclaimer({ market }: { market: MarketCode }) {
  return (
    <p className="text-xs text-muted">
      Dates as published by the source and can change; check the company&apos;s own announcement before acting.
      {market === "US" && " Earnings timing and EPS forecasts are the source's consensus figures."} Not investment advice.
    </p>
  );
}
