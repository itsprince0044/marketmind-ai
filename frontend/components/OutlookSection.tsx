import { Titled } from "@/components/Hint";
import Link from "next/link";
import type { Agent, AgentRecord, MarketAgent, Outlook, OutlookStock } from "@/lib/api";
import { num, pct, sessionDate, tone } from "@/lib/format";

const day = (d: string) => sessionDate(d).replace(/ \d{4}$/, ""); // "Fri 4 Dec"
const share = (v: number) => `${Math.round(v * 100)}%`;

/** Weekly outlook from 11 prediction agents and a judge, each shown next to its 5-year record. */
export function OutlookSection({ o }: { o: Outlook }) {
  if (!o.available) {
    return (
      <Shell title="This week's outlook">
        <p className="p-3 text-sm text-muted">{o.reason}</p>
      </Shell>
    );
  }
  const n = o.agents.length;
  const top = [...o.agents].sort((a, b) => b.weight - a.weight).filter((a) => a.weight >= 0.05).slice(0, 4);
  return (
    <Shell
      title={`This week's outlook · ${day(o.as_of)} → ${day(o.window_end)}`}
      right={<span className="text-xs text-muted">{n} agents + judge · {o.horizon_sessions} trading days · US</span>}
    >
      <p className="px-3 pt-3 text-sm">
        {n} prediction agents, each a different way of reading the market, scored all {o.stocks_scored} S&amp;P 500
        stocks after the close on {day(o.as_of)}. A judge combines them, listening most to the agents that have been
        right lately{top.length > 0 && <> (now: {top.map((a) => `${a.name} ${share(a.weight)}`).join(", ")})</>}.
        These are leanings, not certainties.
      </p>
      {o.is_stale && (
        <p className="mx-3 mt-2 rounded border border-accent/40 bg-accent/10 px-2 py-1 text-xs">
          A newer week has closed; this outlook will be replaced on the next hourly run.
        </p>
      )}

      <MarketStrip m={o.market} />

      <div className="grid gap-3 p-3 md:grid-cols-3">
        <List title="Leans up" hint="The judge's 10 most likely to beat SPY this week" side="up" rows={o.up} stat={o.judge.up} n={n} />
        <List title="Leans down" hint="The judge's 10 most likely to trail SPY this week" side="down" rows={o.down} stat={o.judge.down} n={n} />
        <Watch o={o} />
      </div>

      <details className="border-t border-line px-3 py-2 text-sm">
        <summary className="cursor-pointer select-none text-accent">
          The {n} agents: what each one believes, and its 5-year record
        </summary>
        <AgentTable agents={o.agents} from={o.track_from} to={o.track_to} />
      </details>
      <details className="border-t border-line px-3 py-2 text-sm">
        <summary className="cursor-pointer select-none text-accent">💡 How we made this, and how often it was right</summary>
        <div className="space-y-2 py-2 text-muted">
          <p>
            <span className="text-ink">The agents</span> are statistical models, each a different school of thought:
            trend, momentum, value, earnings surprises, an AI model (LightGBM) that learns from 30+ price and
            company-report features at once, and more. They rank every stock from best to worst outlook.
          </p>
          <p>
            <span className="text-ink">The judge</span> combines their rankings. Each week it checks how well every agent
            ranked the past 52 weeks (only weeks whose result was already known) and gives more say to those that were
            right. Agents that stop working lose their say automatically.
          </p>
          <p>
            <span className="text-ink">The 5-year check:</span> every agent, the judge and the market agent were
            re-run for every week from {day(o.track_from)} {o.track_from.slice(0, 4)} to {day(o.track_to)}{" "}
            {o.track_to.slice(0, 4)} ({o.judge.up.weeks} weeks), each using only data available at the time, and
            compared with simply holding SPY for the same 5 days. Leans-up results include 0.10% trading costs.
          </p>
          <p>
            <span className="text-ink">Why not a chatbot?</span> Language models have read news from those same years,
            so their record on them could not be honest. These models can be tested fairly.
          </p>
          <p>
            <span className="text-ink">What we found:</span> no agent, and not the judge, beats the index reliably week
            to week. A record with t of 2 or more is rarely luck on its own, but with {n * 2} lists tested, one or two
            would reach it by chance. That is why we show the record instead of a promise.{" "}
            <Link href="/accuracy" className="underline">Daily model record</Link>
          </p>
        </div>
      </details>
      <p className="border-t border-line px-3 py-2 text-xs text-muted">
        {o.disclaimer} Prices: end of day, {sessionDate(o.as_of)} close.
      </p>
    </Shell>
  );
}

function MarketStrip({ m }: { m: MarketAgent }) {
  const risk = m.level >= 3 ? "risk-on" : m.level === 2 ? "mixed" : "risk-off";
  const on = m.record[0], off = m.record[2];
  return (
    <div className="mx-3 mt-3 rounded-md border border-line px-3 py-2 text-sm">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <span className="font-medium">Market agent: {m.level} of 4 checks risk-on ({risk})</span>
        {Object.entries(m.checks).map(([k, ok]) => (
          <span key={k} className={`text-xs ${ok ? "text-up" : "text-down"}`}>
            {ok ? "✓" : "✗"} {m.labels[k]}
          </span>
        ))}
      </div>
      {on.spy_up_share != null && off.spy_up_share != null && (
        <p className="mt-1 text-xs text-muted">
          Past 5 years: SPY rose in {share(on.spy_up_share)} of risk-on weeks and {share(off.spy_up_share)} of risk-off
          weeks ({share(m.spy_up_share_all)} of all weeks). {Math.abs(on.spy_up_share - off.spy_up_share) < 0.1
            ? "Not a reliable signal for the next week: it describes the market, it doesn't predict it."
            : "The difference is shown as it was; it is not proof."}
        </p>
      )}
    </div>
  );
}

function List({ title, hint, side, rows, stat, n }: { title: string; hint: string; side: "up" | "down"; rows: OutlookStock[]; stat: AgentRecord; n: number }) {
  const color = side === "up" ? "text-up" : "text-down";
  return (
    <div className="rounded-md border border-line p-3">
      <Titled as="h3" title={title} className={`font-medium ${color}`} />
      <p className="mb-2 text-xs text-muted">{hint}</p>
      <ul className="num text-sm">
        {rows.map((r) => {
          const agree = (side === "up" ? r.bullish : r.bearish).length;
          return (
            <li key={r.symbol}>
              <Link href={`/stock/${r.symbol}`} className="flex items-center justify-between gap-2 py-0.5 hover:text-accent">
                <span className="w-14">{r.symbol}</span>
                <span className={`text-xs ${color}`} title={`${agree} of ${n} agents strongly agree`}>{agree}/{n}</span>
                <span className="ml-auto text-muted">{num(r.close)}</span>
                <span className={`w-16 text-right text-xs ${tone(r.week_change_pct)}`} title="Change over the last 5 trading days">
                  {pct(r.week_change_pct, 1)}
                </span>
              </Link>
            </li>
          );
        })}
      </ul>
      <p className="mt-2 border-t border-line pt-2 text-xs text-muted">
        x/{n} = agents that strongly agree. Past 5 years:{" "}
        <span className={tone(side === "up" ? stat.per_year_pct : -stat.per_year_pct)}>{pct(stat.per_year_pct, 1)} a year vs SPY</span>,
        right in {share(stat.weeks_right)} of weeks.
      </p>
    </div>
  );
}

function Watch({ o }: { o: Extract<Outlook, { available: true }> }) {
  return (
    <div className="rounded-md border border-line p-3">
      <Titled as="h3" title="Watch · earnings this week" className="font-medium text-accent" />
      <p className="mb-2 text-xs text-muted">Reports can move a stock sharply either way. No prediction.</p>
      {o.watch.length === 0 ? (
        <p className="text-sm text-muted">No S&amp;P 500 earnings reports announced for this window.</p>
      ) : (
        <ul className="num space-y-1 text-sm">
          {o.watch.map((w) => (
            <li key={w.symbol} className="flex justify-between gap-2">
              <Link href={`/stock/${w.symbol}`} className="hover:text-accent">
                {w.symbol}
                {w.on_list && <span className={`ml-1 whitespace-nowrap text-xs ${w.on_list === "up" ? "text-up" : "text-down"}`}>{w.on_list === "up" ? "↑" : "↓"} list</span>}
              </Link>
              <span className="text-muted">{day(w.earnings_date)}{w.timing ? `, ${w.timing}` : ""}</span>
            </li>
          ))}
          {o.watch_total > o.watch.length && <li className="text-xs text-muted">+{o.watch_total - o.watch.length} more</li>}
        </ul>
      )}
    </div>
  );
}

export function AgentTable({ agents, from, to, votes }: { agents: Pick<Agent, "key" | "name" | "idea" | "weight" | "up">[]; from?: string; to?: string; votes?: Record<string, number> }) {
  return (
    <div className="overflow-x-auto py-2">
      <table className="num w-full min-w-[34rem] text-xs">
        <thead>
          <tr className="text-left text-muted">
            <th className="py-1 font-normal">Agent</th>
            {votes && <th className="py-1 font-normal">Says about this stock</th>}
            <th className="py-1 pl-3 text-right font-normal">Judge&apos;s weight</th>
            <th className="py-1 pl-3 text-right font-normal" title="Its own top 10 each week vs SPY, after costs">Its top 10 vs SPY / yr</th>
            <th className="py-1 pl-3 text-right font-normal">Weeks ahead</th>
            <th className="py-1 pl-3 text-right font-normal" title="2 or more: unlikely to be luck on its own">t</th>
          </tr>
        </thead>
        <tbody>
          {agents.map((a) => {
            const v = votes?.[a.key];
            return (
              <tr key={a.key} className="border-t border-line align-top">
                <td className="py-1.5 pr-2">
                  <div className="text-ink">{a.name}</div>
                  <div className="font-sans text-muted">{a.idea}</div>
                </td>
                {votes && (
                  <td className={`py-1.5 pr-2 ${v == null ? "text-muted" : v >= 0.7 ? "text-up" : v <= 0.3 ? "text-down" : "text-muted"}`}>
                    {v == null ? "no data" : `${v >= 0.7 ? "Bullish" : v <= 0.3 ? "Bearish" : "Neutral"} · better than ${share(v)}`}
                  </td>
                )}
                <td className="py-1.5 pl-3 text-right">{a.weight > 0 ? share(a.weight) : "0 (benched)"}</td>
                <td className={`py-1.5 pl-3 text-right ${tone(a.up.per_year_pct)}`}>{pct(a.up.per_year_pct, 1)}</td>
                <td className="py-1.5 pl-3 text-right">{share(a.up.weeks_right)}</td>
                <td className={`py-1.5 pl-3 text-right ${Math.abs(a.up.t_stat) >= 2 ? "text-accent" : ""}`}>{a.up.t_stat.toFixed(1)}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
      {from && to && (
        <p className="pt-1 text-xs text-muted">
          Record: every week {from} to {to}, each agent&apos;s own top 10 held 5 trading days. Benched agents ranked the
          last 52 weeks worse than chance, so the judge ignores them for now.
        </p>
      )}
    </div>
  );
}

function Shell({ title, right, children }: { title: string; right?: React.ReactNode; children: React.ReactNode }) {
  return (
    <section className="rounded-md border border-accent/50 bg-panel" aria-label="Weekly outlook">
      <header className="flex flex-wrap items-center justify-between gap-2 border-b border-line px-3 py-2">
        <Titled title={title} className="text-xs font-medium uppercase tracking-wider text-muted" />
        {right}
      </header>
      {children}
    </section>
  );
}
