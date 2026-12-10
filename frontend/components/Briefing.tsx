import Link from "next/link";
import { AgentTable } from "@/components/OutlookSection";
import type { Briefing, BriefingStock, Outlook, Performance } from "@/lib/api";
import { num, pct, sessionDate, tone } from "@/lib/format";
import { withMarket, type MarketCode } from "@/lib/market";

const share = (v: number) => `${Math.round(v * 100)}%`;
const day = (d: string) => sessionDate(d).replace(/ \d{4}$/, "");
const leanTone = (p: number) => (Math.abs(p - 0.5) < 0.03 ? "text-muted" : p > 0.5 ? "text-up" : "text-down");
export const MODEL_NAMES: Record<string, [string, string]> = {
  "base_rate-v1": ["Base rate", "Always says the usual share of up days. The bar every other model must beat."],
  "logistic-v1": ["Logistic model", "Weighs 15 price and market signals (trend, RSI, recent moves) into a probability."],
  "lightgbm-v1": ["LightGBM (AI)", "A machine-learning model of hundreds of decision trees on the same signals."],
};

/** Today's briefing from the stored daily forecasts and the weekly outlook. Every claim carries its record. */
export function BriefingView({ b, market }: { b: Extract<Briefing, { available: true }>; market: MarketCode }) {
  const r = b.record;
  return (
    <div className="space-y-3">
      <ul className="space-y-1.5 text-[15px] leading-relaxed">
        {b.summary.map((s) => <li key={s} className="flex gap-2"><span className="text-accent" aria-hidden="true">•</span><span>{s}</span></li>)}
      </ul>

      <div className="grid gap-3 md:grid-cols-3">
        {b.index && <IndexCard i={b.index} target={b.target_session} />}
        <LeanList title="Daily model · highest chance up" rows={b.leans_up} market={market} />
        <LeanList title="Daily model · lowest chance up" rows={b.leans_down} market={market} />
      </div>

      {b.weekly && (
        <div className="rounded-md border border-line p-3">
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <h3 className="font-medium">This week · {b.weekly.agents} agents + judge, to {day(b.weekly.window_end)}</h3>
            <Link href="/" className="text-xs text-accent hover:underline">Full outlook →</Link>
          </div>
          <div className="mt-2 grid gap-3 sm:grid-cols-3">
            <WeekList title="Leans up" side="up" rows={b.weekly.up} n={b.weekly.agents} />
            <WeekList title="Leans down" side="down" rows={b.weekly.down} n={b.weekly.agents} />
            <div>
              <h4 className="text-sm font-medium">Market mood: {b.weekly.market_level} of 4 risk checks</h4>
              <ul className="mt-1 space-y-0.5 text-xs">
                {Object.entries(b.weekly.market_checks).map(([k, ok]) => (
                  <li key={k} className={ok ? "text-up" : "text-down"}>{ok ? "✓" : "✗"} {b.weekly!.market_labels[k]}</li>
                ))}
              </ul>
            </div>
          </div>
          <p className="mt-2 text-xs text-muted">
            The judge&apos;s lean-up list over 5 years: {pct(b.weekly.judge_up_per_year_pct, 1)} a year vs SPY, right in{" "}
            {share(b.weekly.judge_up_weeks_right)} of weeks. Not reliably better than the index.
          </p>
        </div>
      )}

      {b.earnings.length > 0 && (
        <div className="flex flex-wrap items-center gap-1.5 text-sm">
          <span className="text-muted">Earnings in the next sessions:</span>
          {b.earnings.map((e) => (
            <Link key={`${e.symbol}${e.date}`} href={withMarket(`/stock/${e.symbol}`, market)}
              className="rounded border border-accent/50 px-1.5 py-0.5 text-xs text-accent hover:bg-accent/10">
              {e.symbol} · {day(e.date)}{e.details.timing ? `, ${e.details.timing}` : ""}
            </Link>
          ))}
        </div>
      )}

      <div className="num flex flex-wrap gap-x-4 gap-y-1 rounded-md bg-raised px-3 py-2 text-xs text-muted">
        <span>Direction right: <b className="text-ink">{share(r.backtest_accuracy)}</b> (saying &quot;up&quot; every day: {share(r.always_up_accuracy)})</span>
        <span>90% ranges held: <b className="text-ink">{share(r.range_coverage_90)}</b></span>
        {r.live_90d_accuracy != null && <span>Live, last 90 days: {share(r.live_90d_accuracy)} of {r.live_90d_n?.toLocaleString()} calls</span>}
        <Link href={withMarket("/accuracy", market)} className="text-accent hover:underline">Full record →</Link>
      </div>
    </div>
  );
}

function IndexCard({ i, target }: { i: NonNullable<Extract<Briefing, { available: true }>["index"]>; target: string }) {
  return (
    <div className="rounded-md border border-accent/50 p-3">
      <p className="text-xs text-muted">{i.name} · {day(target)}</p>
      <p className={`mt-1 text-2xl font-semibold ${leanTone(i.p_up)}`}>{share(i.p_up)} <span className="text-sm font-normal">chance of closing higher</span></p>
      <div className="mt-2 h-2 overflow-hidden rounded-full bg-down/30" aria-hidden="true">
        <div className="h-full rounded-full bg-up" style={{ width: share(i.p_up) }} />
      </div>
      <p className="mt-1 text-xs text-muted">{i.lean}</p>
      <p className="num mt-2 text-sm">
        Likely range <b>{num(i.range_90[0])} – {num(i.range_90[1])}</b>
        <span className="text-muted"> · about ±{i.typical_move_pct}% · last close {num(i.last_close)}</span>
      </p>
      {i.last_move && <p className="num text-xs text-muted">Last session: <span className={tone(i.last_move.change_pct)}>{pct(i.last_move.change_pct)}</span></p>}
    </div>
  );
}

function LeanList({ title, rows, market }: { title: string; rows: BriefingStock[]; market: MarketCode }) {
  return (
    <div className="rounded-md border border-line p-3">
      <h3 className="text-sm font-medium">{title}</h3>
      <ul className="num mt-1 text-sm">
        {rows.map((s) => (
          <li key={s.symbol}>
            <Link href={withMarket(`/stock/${s.symbol}`, market)} className="flex items-center justify-between gap-2 py-0.5 hover:text-accent"
              title={`${s.lean}. 9 days in 10 it closes between ${num(s.range_90[0])} and ${num(s.range_90[1])}.`}>
              <span className="w-14">{s.symbol}</span>
              <span className={`text-xs ${leanTone(s.p_up)}`}>{share(s.p_up)} up</span>
              <span className="ml-auto text-xs text-muted">±{s.typical_move_pct}%</span>
            </Link>
          </li>
        ))}
      </ul>
      <p className="mt-1 text-xs text-muted">Strongest leanings of the day; still close to a coin flip. ± = typical range.</p>
    </div>
  );
}

function WeekList({ title, side, rows, n }: { title: string; side: "up" | "down"; rows: { symbol: string; week_change_pct: number; agree: number }[]; n: number }) {
  return (
    <div>
      <h4 className={`text-sm font-medium ${side === "up" ? "text-up" : "text-down"}`}>{title}</h4>
      <ul className="num mt-1 text-sm">
        {rows.map((s) => (
          <li key={s.symbol}>
            <Link href={`/stock/${s.symbol}`} className="flex justify-between gap-2 py-0.5 hover:text-accent">
              <span>{s.symbol}</span>
              <span className="text-xs text-muted" title={`${s.agree} of ${n} agents strongly agree`}>{s.agree}/{n} agree</span>
            </Link>
          </li>
        ))}
      </ul>
    </div>
  );
}

/** The prediction models behind the briefing: 3 daily models and the 11 weekly agents, each with its record. */
export function ModelsView({ perf, outlook }: { perf: Performance | null; outlook: Outlook | null }) {
  return (
    <div className="space-y-4">
      {perf && (
        <div>
          <h3 className="font-medium">Every night: next-day forecasts for every stock</h3>
          <p className="text-sm text-muted">Three models say how likely each stock is to close higher tomorrow, plus a 90% price range.</p>
          <div className="overflow-x-auto">
            <table className="num mt-2 w-full min-w-[30rem] text-sm">
              <thead><tr className="text-left text-xs text-muted">
                <th className="py-1 font-normal">Model</th><th className="py-1 pl-3 text-right font-normal">Right (backtest)</th>
                <th className="py-1 pl-3 text-right font-normal">Ranges held</th><th className="py-1 pl-3 font-normal">Verdict</th>
              </tr></thead>
              <tbody>
                {Object.entries(perf.backtest).map(([v, b]) => (
                  <tr key={v} className="border-t border-line align-top">
                    <td className="py-1.5 pr-2"><div>{MODEL_NAMES[v]?.[0] ?? v}</div><div className="font-sans text-xs text-muted">{MODEL_NAMES[v]?.[1]}</div></td>
                    <td className="py-1.5 pl-3 text-right">{b.overall ? share(b.overall.accuracy) : "—"}</td>
                    <td className="py-1.5 pl-3 text-right">{b.overall ? share(b.overall.range_coverage_90) : "—"}</td>
                    <td className={`py-1.5 pl-3 font-sans text-xs ${b.verdict.reliable ? "text-up" : "text-muted"}`}>{b.verdict.reason}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
      {outlook?.available && (
        <div>
          <h3 className="font-medium">Every week: {outlook.agents.length} agents and a judge</h3>
          <p className="text-sm text-muted">Each agent is a different school of thought. The judge listens most to the ones that have been right lately.</p>
          <AgentTable agents={outlook.agents} from={outlook.track_from} to={outlook.track_to} />
        </div>
      )}
    </div>
  );
}
