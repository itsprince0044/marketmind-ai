import type { Metadata } from "next";
import Link from "next/link";
import { Suspense } from "react";
import { Notice, Panel } from "@/components/ui";
import { api, type Practice } from "@/lib/api";
import { num, pct, sessionDate, tone } from "@/lib/format";
import { practiceReset, practiceTrade } from "@/lib/personal-actions";
import { CURRENCY, marketOf, marketQuery, withMarket, type MarketCode } from "@/lib/market";

export const metadata: Metadata = { title: "Practice" };

type SP = Promise<Record<string, string | string[] | undefined>>;

export default function PracticePage({ searchParams }: { searchParams: SP }) {
  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-xl font-semibold">Practice with pretend money</h1>
        <p className="text-muted">
          The <span className="text-ink">how</span>: buy and sell with pretend money at real closing prices, see what a normal
          day does to your money, and compare yourself with simply buying the whole market. Nothing here is real or
          connected to a broker.
        </p>
      </div>
      <Suspense fallback={<p className="text-muted">Loading…</p>}>
        <Portfolio searchParams={searchParams} />
      </Suspense>
    </div>
  );
}

async function Portfolio({ searchParams }: { searchParams: SP }) {
  const sp = await searchParams;
  const market = marketOf(sp);
  const res = await api<Practice>(`/api/v1/practice?${marketQuery(market).slice(1)}`);
  if (!res.ok) return <Notice>{res.error}</Notice>;
  const p = res.data;
  const c = CURRENCY[market];
  const money = (v: number | null) => (v == null ? "—" : `${c}${num(v)}`);
  const here = withMarket("/practice", market);
  const error = typeof sp.error === "string" ? sp.error : null;
  const beat = p.benchmark ? p.total - p.benchmark.value : null;

  return (
    <div className="space-y-4">
      {error && <Notice>{error}</Notice>}

      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <Tile label="Total value" value={money(p.total)} sub={<span className={tone(p.gain)}>{pct(p.gain_pct)} since start</span>} />
        <Tile label="Pretend cash left" value={money(p.cash)} sub={`of ${money(p.starting_cash)} to start`} />
        <Tile label="In stocks" value={money(p.invested)} sub={`${p.positions.length} position${p.positions.length === 1 ? "" : "s"}`} />
        <Tile label={p.benchmark ? `If you'd bought ${p.benchmark.symbol}` : "Market comparison"}
          value={p.benchmark ? money(p.benchmark.value) : "—"}
          sub={beat == null ? "not available" : <span className={tone(beat)}>you are {beat >= 0 ? "ahead" : "behind"} by {money(Math.abs(beat))}</span>} />
      </div>

      <div className="grid gap-4 lg:grid-cols-[1fr_20rem]">
        <Panel title="Your positions">
          {p.positions.length === 0 ? (
            <p className="px-3 py-4 text-muted">No positions yet. Try a small buy on the right, then come back after a few closes.</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead className="text-xs text-muted">
                  <tr className="text-left"><th className="px-3 py-2">Stock</th><th className="px-3 py-2 text-right">Value</th>
                    <th className="px-3 py-2 text-right">Gain</th><th className="px-3 py-2 text-right">A normal day</th><th className="px-3 py-2" /></tr>
                </thead>
                <tbody className="divide-y divide-line/60">
                  {p.positions.map((x) => (
                    <tr key={x.symbol}>
                      <td className="px-3 py-2">
                        <Link href={withMarket(`/stock/${x.symbol}`, market)} className="font-medium hover:text-accent">{x.symbol}</Link>
                        <div className="num text-xs text-muted">{num(x.shares, 4)} sh @ {num(x.avg_cost)}</div>
                      </td>
                      <td className="num px-3 py-2 text-right">{money(x.value)}</td>
                      <td className={`num px-3 py-2 text-right ${tone(x.gain)}`}>{money(x.gain)}<div className="text-xs">{pct(x.gain_pct)}</div></td>
                      <td className="num px-3 py-2 text-right text-muted" title="9 days in 10, this position moves less than this">
                        {x.normal_day_swing == null ? "—" : `± ${money(x.normal_day_swing)}`}
                      </td>
                      <td className="px-3 py-2 text-right">
                        <form action={practiceTrade}>
                          <Hidden market={market} back={here} symbol={x.symbol} side="sell" />
                          <button className="rounded border border-line px-2 py-1 text-xs hover:border-down hover:text-down">Sell all</button>
                        </form>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Panel>

        <Panel title="Buy">
          <form action={practiceTrade} className="space-y-2 p-3">
            <Hidden market={market} back={here} side="buy" />
            <label className="block text-xs text-muted" htmlFor="buy-symbol">Stock</label>
            <input id="buy-symbol" name="symbol" required placeholder="e.g. AAPL" pattern="[A-Za-z0-9.\-]{1,10}" autoComplete="off"
              className="w-full rounded border border-line bg-bg px-3 py-1.5 focus:border-accent focus:outline-none" />
            <label className="block text-xs text-muted" htmlFor="buy-amount">Pretend money to put in ({c})</label>
            <input id="buy-amount" name="amount" type="number" min="1" step="any" required defaultValue={1000}
              className="num w-full rounded border border-line bg-bg px-3 py-1.5 focus:border-accent focus:outline-none" />
            <button className="w-full rounded bg-accent px-3 py-1.5 font-medium text-bg hover:opacity-90">Buy at last close</button>
            <p className="text-xs text-muted">Fills at the latest stored close. Tip: start small and watch what a normal day does.</p>
          </form>
        </Panel>
      </div>

      <Panel title="Your trades, and what the models said then">
        {p.trades.length === 0 ? <p className="px-3 py-4 text-muted">No trades yet.</p> : (
          <ul className="divide-y divide-line/60">
            {p.trades.map((t) => (
              <li key={t.id} className="grid gap-1 px-3 py-2 sm:grid-cols-[9rem_1fr]">
                <span className="num text-xs text-muted">{sessionDate(t.session)}</span>
                <span>
                  <span className={t.side === "buy" ? "text-up" : "text-down"}>{t.side === "buy" ? "Bought" : "Sold"}</span>{" "}
                  <span className="num">{num(t.shares, 4)}</span> {t.symbol} at <span className="num">{money(t.price)}</span>
                  <span className="block text-xs text-muted">
                    {t.context.forecast ? `Daily model then: ${Math.round(t.context.forecast.p_up * 100)}% chance up for ${sessionDate(t.context.forecast.for)}, range ${num(t.context.forecast.range[0])}–${num(t.context.forecast.range[1])}. ` : "No daily forecast then. "}
                    {t.context.agents ? `Weekly agents: ${t.context.agents.bullish} up, ${t.context.agents.bearish} down.` : ""}
                  </span>
                </span>
              </li>
            ))}
          </ul>
        )}
      </Panel>

      <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-muted">
        <p>{p.note}</p>
        <form action={practiceReset}>
          <input type="hidden" name="market" value={market} />
          <input type="hidden" name="back" value={here} />
          <button className="rounded border border-line px-2 py-1 hover:border-down hover:text-down">Start over (deletes practice trades)</button>
        </form>
      </div>
    </div>
  );
}

function Tile({ label, value, sub }: { label: string; value: string; sub: React.ReactNode }) {
  return (
    <section className="mm-lift rounded-md border border-line bg-panel p-3">
      <h2 className="text-xs uppercase tracking-wider text-muted">{label}</h2>
      <p className="num mt-1 text-2xl font-semibold">{value}</p>
      <p className="text-xs text-muted">{sub}</p>
    </section>
  );
}

function Hidden({ market, back, symbol, side }: { market: MarketCode; back: string; symbol?: string; side: "buy" | "sell" }) {
  return (
    <>
      <input type="hidden" name="market" value={market} />
      <input type="hidden" name="back" value={back} />
      <input type="hidden" name="side" value={side} />
      {symbol && <input type="hidden" name="symbol" value={symbol} />}
    </>
  );
}
