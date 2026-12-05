import Link from "next/link";
import type { Outlook, OutlookSignal, OutlookStock, TrackStat } from "@/lib/api";
import { num, pct, sessionDate, tone } from "@/lib/format";

const SIGNALS: OutlookSignal[] = ["model", "momentum", "reversal"];
const SHORT: Record<OutlookSignal, string> = { model: "AI model", momentum: "Momentum", reversal: "Reversal" };
const day = (d: string) => sessionDate(d).replace(/ \d{4}$/, ""); // "Thu 3 Dec"

/** Weekly outlook: what three models lean towards for the next 5 trading days, next to their 5-year record. */
export function OutlookSection({ o }: { o: Outlook }) {
  if (!o.available) {
    return (
      <Shell title="This week's outlook">
        <p className="p-3 text-sm text-muted">{o.reason}</p>
      </Shell>
    );
  }
  const tr = o.track_record;
  return (
    <Shell
      title={`This week's outlook · ${day(o.as_of)} → ${day(o.window_end)}`}
      right={<span className="text-xs text-muted">{o.horizon_sessions} trading days · US</span>}
    >
      <p className="px-3 pt-3 text-sm">
        Three models scored all {o.stocks_scored} S&amp;P 500 stocks after the close on {day(o.as_of)}. These are
        leanings for the next {o.horizon_sessions} trading days, not certainties: each list&apos;s record over the last 5
        years is shown under it.
      </p>
      {o.is_stale && (
        <p className="mx-3 mt-2 rounded border border-accent/40 bg-accent/10 px-2 py-1 text-xs">
          A newer week has closed; this list will be replaced on the next hourly run.
        </p>
      )}

      <div className="grid gap-3 p-3 md:grid-cols-3">
        <List title="Leans up" hint="Most likely of the index to beat SPY this week" side="up" rows={o.up} stat={tr.up.score} />
        <List title="Leans down" hint="Most likely of the index to trail SPY this week" side="down" rows={o.down} stat={tr.down.score} />
        <div className="rounded-md border border-line p-3">
          <h3 className="font-medium text-accent">Watch · earnings this week</h3>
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
      </div>

      <details className="group border-t border-line px-3 py-2 text-sm">
        <summary className="cursor-pointer select-none text-accent">
          💡 How we made this, and how often it was right
        </summary>
        <div className="space-y-3 py-2 text-muted">
          <ul className="list-disc space-y-1 pl-5">
            <li><span className="text-ink">AI model:</span> a gradient-boosted model (LightGBM) trained on 18 years of daily
              prices for current and former S&amp;P 500 members, plus their quarterly reports filed with the SEC. It is
              retrained each week on data that ends two weeks earlier, so it never sees the week it predicts.</li>
            <li><span className="text-ink">Momentum:</span> stocks that rose most over the past 12 months (skipping the last
              one) tend to keep going.</li>
            <li><span className="text-ink">Reversal:</span> last week&apos;s biggest losers tend to bounce, and winners to cool.</li>
            <li>Each stock gets the average of its three ranks. The dots beside a stock show how many of the three agree.</li>
          </ul>
          <p>
            <span className="text-ink">The 5-year check:</span> we rebuilt these lists for every week from {day(tr.from)}{" "}
            {tr.from.slice(0, 4)} to {day(tr.to)} {tr.to.slice(0, 4)} ({tr.up.score.periods} weeks). Each year was scored by a
            model trained only on earlier years, and every list was compared with simply holding SPY over the same 5 days.
            Leans-up results include 0.10% trading costs per buy and sell.
          </p>
          <div className="overflow-x-auto">
            <table className="num w-full min-w-[22rem] text-xs">
              <thead>
                <tr className="text-left">
                  <th className="py-1 font-normal">Leans-up list built by</th>
                  <th className="py-1 text-right font-normal">vs SPY / year</th>
                  <th className="py-1 text-right font-normal">Weeks ahead of SPY</th>
                </tr>
              </thead>
              <tbody>
                {(["score", ...SIGNALS] as const).map((k) => (
                  <tr key={k} className="border-t border-line">
                    <td className="py-1 text-ink">{k === "score" ? "All three (shown above)" : SHORT[k] + " alone"}</td>
                    <td className={`py-1 text-right ${tone(tr.up[k].net_annualized_pct)}`}>{pct(tr.up[k].net_annualized_pct, 1)}</td>
                    <td className="py-1 text-right">{Math.round(tr.up[k].periods_positive * 100)}%</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p>
            None of these results is strong enough to rule out luck. Our own tests found no list that reliably beats the
            index once trading costs are counted, which is why we show the record instead of a promise. A new list
            replaces this one after the next week&apos;s last close.{" "}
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

function List({ title, hint, side, rows, stat }: { title: string; hint: string; side: "up" | "down"; rows: OutlookStock[]; stat: TrackStat }) {
  const color = side === "up" ? "text-up" : "text-down";
  // for a leans-down list, trailing SPY is "right"
  const right = side === "up" ? stat.periods_positive : 1 - stat.periods_positive;
  return (
    <div className="rounded-md border border-line p-3">
      <h3 className={`font-medium ${color}`}>{title}</h3>
      <p className="mb-2 text-xs text-muted">{hint}</p>
      <ul className="num text-sm">
        {rows.map((r) => (
          <li key={r.symbol}>
            <Link href={`/stock/${r.symbol}`} className="flex items-center justify-between gap-2 py-0.5 hover:text-accent">
              <span className="w-14">{r.symbol}</span>
              <Agree n={r.signals_agreeing.length} names={r.signals_agreeing.map((s) => SHORT[s])} color={side === "up" ? "bg-up" : "bg-down"} />
              <span className="ml-auto text-muted">{num(r.close)}</span>
              <span className={`w-16 text-right text-xs ${tone(r.week_change_pct)}`} title="Change over the last 5 trading days">
                {pct(r.week_change_pct, 1)}
              </span>
            </Link>
          </li>
        ))}
      </ul>
      <p className="mt-2 border-t border-line pt-2 text-xs text-muted">
        Past 5 years: <span className={tone(side === "up" ? stat.net_annualized_pct : -stat.net_annualized_pct)}>
          {pct(stat.net_annualized_pct, 1)} a year vs SPY</span>, right in {Math.round(right * 100)}% of weeks.
      </p>
    </div>
  );
}

function Agree({ n, names, color }: { n: number; names: string[]; color: string }) {
  const label = `${n} of 3 models agree${names.length ? `: ${names.join(", ")}` : ""}`;
  return (
    <span className="flex gap-0.5" role="img" aria-label={label} title={label}>
      {[0, 1, 2].map((i) => <span key={i} className={`h-1.5 w-1.5 rounded-full ${i < n ? color : "bg-line"}`} />)}
    </span>
  );
}

function Shell({ title, right, children }: { title: string; right?: React.ReactNode; children: React.ReactNode }) {
  return (
    <section className="rounded-md border border-accent/50 bg-panel" aria-label="Weekly outlook">
      <header className="flex flex-wrap items-center justify-between gap-2 border-b border-line px-3 py-2">
        <h2 className="text-xs font-medium uppercase tracking-wider text-muted">{title}</h2>
        {right}
      </header>
      {children}
    </section>
  );
}
