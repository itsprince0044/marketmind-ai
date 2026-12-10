import type { Metadata } from "next";
import { Suspense } from "react";
import { Assistant } from "@/components/Assistant";
import { BriefingView, ModelsView } from "@/components/Briefing";
import { Mind, moodOf } from "@/components/Mind";
import { Notice, Panel } from "@/components/ui";
import { api, type Briefing, type Outlook, type Performance } from "@/lib/api";
import { sessionDate } from "@/lib/format";
import { MARKETS, marketOf, marketQuery } from "@/lib/market";

export const metadata: Metadata = { title: "Assistant" };

export default function AssistantPage({ searchParams }: PageProps<"/assistant">) {
  return (
    <Suspense fallback={<p className="text-muted">Loading…</p>}>
      <Content searchParams={searchParams} />
    </Suspense>
  );
}

async function Content({ searchParams }: { searchParams: PageProps<"/assistant">["searchParams"] }) {
  const market = marketOf(await searchParams);
  const [brief, outlook, perf] = await Promise.all([
    api<Briefing>(`/api/v1/briefing?${marketQuery(market).slice(1)}`),
    api<Outlook>("/api/v1/outlook"),
    api<Performance>(`/api/v1/forecasts/performance?window=90${marketQuery(market)}`),
  ]);
  const o = outlook.ok && outlook.data.available ? outlook.data : null;
  const mood = moodOf(market === "US" ? o?.market.level : null);
  const b = brief.ok && brief.data.available ? brief.data : null;

  return (
    <div className="mx-auto max-w-5xl space-y-4">
      <div className="mm-rise flex items-center gap-4">
        <Mind size={84} mood={mood} />
        <div>
          <h1 className="text-xl font-semibold">Mind · your MarketMind assistant</h1>
          <p className="text-muted">
            What the models predict for the next session, how sure they are, and a chat that can read everything in the app.
          </p>
        </div>
      </div>

      <Panel title={b ? `Today's briefing · ${MARKETS[market]} · for ${sessionDate(b.target_session)}` : "Today's briefing"}
        right={b && <span className="text-xs text-muted">from the {sessionDate(b.as_of_session)} close</span>}>
        <div className="p-3">
          {!brief.ok ? <Notice>{brief.error}</Notice>
            : !b ? <Notice kind="info">{brief.data.available ? "" : brief.data.reason}</Notice>
            : <BriefingView b={b} market={market} />}
          {b && <p className="mt-3 text-xs text-muted">{b.disclaimer}</p>}
        </div>
      </Panel>

      <Panel title="Chat with Mind">
        <div className="p-3"><Assistant mood={mood} /></div>
      </Panel>

      <Panel title="The prediction models and their records">
        <details className="p-3" open={false}>
          <summary className="cursor-pointer select-none text-accent">
            Show the 3 daily models and the {o?.agents.length ?? 11} weekly agents
          </summary>
          <div className="pt-3">
            <ModelsView perf={perf.ok ? perf.data : null} outlook={o} />
          </div>
        </details>
      </Panel>
    </div>
  );
}
