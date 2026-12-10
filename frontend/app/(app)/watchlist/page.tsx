import type { Metadata } from "next";
import Link from "next/link";
import { Suspense } from "react";
import { Notice, Panel } from "@/components/ui";
import { api, type EmailAlerts, type Watchlist } from "@/lib/api";
import { num, pct, sessionDate, tone } from "@/lib/format";
import { setEmailAlerts, toggleWatch } from "@/lib/personal-actions";
import { CURRENCY, marketOf, marketQuery, withMarket, type MarketCode } from "@/lib/market";

export const metadata: Metadata = { title: "Watchlist" };

type SP = Promise<Record<string, string | string[] | undefined>>;

const ICON: Record<string, string> = { earnings: "📣", dividend: "💵", big_move: "⚡", outside_range: "🎯" };

export default function WatchlistPage({ searchParams }: { searchParams: SP }) {
  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-xl font-semibold">Your watchlist</h1>
        <p className="text-muted">
          The <span className="text-ink">when</span>: follow stocks and MarketMind tells you when something happens to them —
          earnings coming up, an ex-dividend date, an unusually big move, or a close outside the range the model expected.
        </p>
      </div>
      <Suspense fallback={<p className="text-muted">Loading…</p>}>
        <List searchParams={searchParams} />
      </Suspense>
    </div>
  );
}

async function List({ searchParams }: { searchParams: SP }) {
  const sp = await searchParams;
  const market = marketOf(sp);
  const res = await api<Watchlist>(`/api/v1/watchlist?${marketQuery(market).slice(1)}`);
  if (!res.ok) return <Notice>{res.error}</Notice>;
  const { items, alerts } = res.data;
  const here = withMarket("/watchlist", market);
  const error = typeof sp.error === "string" ? sp.error : null;

  return (
    <div className="space-y-4">
      {error && <Notice>{error}</Notice>}
      <div className="flex flex-wrap items-start justify-between gap-3">
        <AddForm market={market} back={here} />
        <Suspense fallback={null}><EmailToggle back={here} /></Suspense>
      </div>

      <Panel title={`Alerts · ${alerts.length}`}>
        {alerts.length === 0 ? (
          <p className="px-3 py-4 text-muted">
            {items.length ? "Nothing needs your attention right now. Alerts appear here a week before earnings and dividends, and after unusual moves." : "Add a stock to start getting alerts."}
          </p>
        ) : (
          <ul className="divide-y divide-line/60">
            {alerts.map((a) => (
              <li key={a.kind + a.text} className="flex items-start gap-3 px-3 py-2.5">
                <span aria-hidden className={`mt-0.5 grid h-7 w-7 shrink-0 place-items-center rounded-full ${a.level === "watch" ? "mm-pulse bg-accent/15" : "bg-raised"}`}>{ICON[a.kind]}</span>
                <span className="flex-1 leading-relaxed">{a.text}</span>
                <span className="num shrink-0 text-xs text-muted">{sessionDate(a.date)}</span>
              </li>
            ))}
          </ul>
        )}
      </Panel>

      {items.length > 0 && (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {items.map((i) => (
            <section key={i.symbol} className="mm-lift rounded-md border border-line bg-panel p-3">
              <div className="flex items-start justify-between gap-2">
                <Link href={withMarket(`/stock/${i.symbol}`, market)} className="text-lg font-semibold hover:text-accent">{i.symbol}</Link>
                <form action={toggleWatch}>
                  <input type="hidden" name="symbol" value={i.symbol} />
                  <input type="hidden" name="market" value={market} />
                  <input type="hidden" name="watching" value="1" />
                  <input type="hidden" name="back" value={here} />
                  <button className="text-xs text-muted hover:text-down" aria-label={`Stop watching ${i.symbol}`}>Remove</button>
                </form>
              </div>
              <p className="num mt-1">
                {i.close == null ? "—" : `${CURRENCY[market]}${num(i.close)}`}{" "}
                <span className={tone(i.move?.change_pct)}>{pct(i.move?.change_pct)}</span>
                {i.session && <span className="ml-2 text-xs text-muted">close of {sessionDate(i.session)}</span>}
              </p>
              <dl className="mt-2 space-y-1 text-xs">
                {i.next && (
                  <div className="flex justify-between gap-2">
                    <dt className="text-muted">Daily model, {sessionDate(i.next.session)}</dt>
                    <dd className="num">{Math.round(i.next.p_up * 100)}% up · {num(i.next.range[0])}–{num(i.next.range[1])}</dd>
                  </div>
                )}
                {i.agents && (
                  <div className="flex justify-between gap-2">
                    <dt className="text-muted">Weekly agents</dt>
                    <dd>{i.agents.bullish} up · {i.agents.bearish} down of {i.agents.total}</dd>
                  </div>
                )}
                <div className="flex justify-between gap-2">
                  <dt className="text-muted">Alerts</dt>
                  <dd className={i.alerts ? "text-accent" : "text-muted"}>{i.alerts || "none"}</dd>
                </div>
              </dl>
            </section>
          ))}
        </div>
      )}
      <p className="text-xs text-muted">
        Alerts come from stored end-of-day data and are checked each time you open this page. The model&apos;s chance
        and range are leanings with a modest record, not instructions.
      </p>
    </div>
  );
}

async function EmailToggle({ back }: { back: string }) {
  const res = await api<EmailAlerts>("/api/v1/me/email-alerts");
  if (!res.ok) return null;
  const e = res.data;
  return (
    <form action={setEmailAlerts} className="max-w-sm rounded-md border border-line bg-panel px-3 py-2 text-sm">
      <input type="hidden" name="enabled" value={e.enabled ? "0" : "1"} />
      <input type="hidden" name="back" value={back} />
      <div className="flex items-center gap-3">
        <span className="flex-1">
          <span className="font-medium">Daily email</span>{" "}
          <span className={e.enabled ? "text-up" : "text-muted"}>{e.enabled ? "on" : "off"}</span>
        </span>
        <button className={`rounded px-2.5 py-1 text-xs ${e.enabled ? "border border-line hover:text-down" : "bg-accent font-medium text-bg hover:opacity-90"}`}>
          {e.enabled ? "Turn off" : "Email me"}
        </button>
      </div>
      <p className="mt-1 text-xs text-muted">
        {e.enabled ? `Sent to ${e.email} once a day, only when a stock you watch has an alert.` : "One email a day, only on days with an alert. Unsubscribe from any email."}
        {e.enabled && !e.configured && " Not sending yet: the server's email settings aren't filled in."}
      </p>
    </form>
  );
}

function AddForm({ market, back }: { market: MarketCode; back: string }) {
  return (
    <form action={toggleWatch} className="flex flex-wrap items-center gap-2">
      <input type="hidden" name="market" value={market} />
      <input type="hidden" name="back" value={back} />
      <label htmlFor="watch-symbol" className="sr-only">Symbol to watch</label>
      <input id="watch-symbol" name="symbol" required placeholder="Add a symbol, e.g. AAPL" pattern="[A-Za-z0-9.\-]{1,10}"
        autoComplete="off" className="w-56 rounded border border-line bg-panel px-3 py-1.5 placeholder:text-muted focus:border-accent focus:outline-none" />
      <button className="rounded bg-accent px-3 py-1.5 text-sm font-medium text-bg hover:opacity-90">Watch</button>
    </form>
  );
}
