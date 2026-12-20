import Link from "next/link";
import { Suspense } from "react";
import { Notice, Panel } from "@/components/ui";
import { api, type Horizon, type MarketStatus, type PredictionRow, type Predictions } from "@/lib/api";
import { exchangeTime, sessionDate } from "@/lib/format";
import { HORIZON, modelName, onThousand, share } from "@/lib/models";

export default function PredictionsPage({ searchParams }: PageProps<"/">) {
  return (
    <Suspense fallback={<p className="text-muted">Loading predictions…</p>}>
      <Home searchParams={searchParams} />
    </Suspense>
  );
}

async function Home({ searchParams }: Pick<PageProps<"/">, "searchParams">) {
  const sp = await searchParams;
  const h: Horizon = sp.h === "1d" ? "1d" : "oc";
  const [res, status] = await Promise.all([api<Predictions>(`/api/v1/predictions?horizon=${h}`), api<MarketStatus>("/api/v1/market/status")]);
  if (!res.ok) return <Notice>{res.error}</Notice>;
  const p = res.data;
  const up = p.items.slice(0, 15);
  const down = p.items.slice(-15).reverse();

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Today&apos;s predictions</h1>
          <p className="text-sm text-muted">
            {p.target_session ? <>For the trading day of <span className="text-ink">{sessionDate(p.target_session)}</span>, US stocks</> : "No predictions yet"}
            {status.ok && !status.data.is_open && status.data.next_open && <> · market opens {exchangeTime(status.data.next_open, status.data.exchange_timezone)}</>}
          </p>
        </div>
        <nav className="flex rounded-md border border-line bg-panel p-0.5 text-sm" aria-label="Prediction type">
          {(["oc", "1d"] as Horizon[]).map((k) => (
            <Link key={k} href={k === "oc" ? "/" : "/?h=1d"} aria-current={k === h ? "page" : undefined}
              className={`rounded px-3 py-1.5 ${k === h ? "bg-accent/15 text-accent" : "text-muted hover:text-ink"}`}>
              {HORIZON[k].short}
            </Link>
          ))}
        </nav>
      </div>

      <Honesty p={p} />

      {p.items.length === 0 ? (
        <Notice kind="info">
          No {HORIZON[h].long.toLowerCase()} predictions are stored yet. They are made every night after the US close.
        </Notice>
      ) : (
        <>
          <div className="grid gap-4 lg:grid-cols-2 [&>*]:min-w-0">
            <Panel title="Most likely to rise"><Rows rows={up} h={h} /></Panel>
            <Panel title="Most likely to fall"><Rows rows={down} h={h} /></Panel>
          </div>
          <details className="rounded-md border border-line bg-panel">
            <summary className="cursor-pointer select-none px-3 py-2 text-sm text-muted hover:text-ink">
              All {p.items.length} stocks, most likely to rise first
            </summary>
            <div className="border-t border-line"><Rows rows={p.items} h={h} /></div>
          </details>
        </>
      )}

      <Panel title="How a prediction is made">
        <ol className="grid gap-3 p-3 text-sm md:grid-cols-4">
          {[
            ["1. Collect", "Every evening after the US close: each stock's prices and volume, the S&P 500, and each company's SEC filings."],
            ["2. Measure", "Turn them into 32 numbers per stock, each tied to a factor that moves prices. See Factors."],
            ["3. Weigh", "A model trained on years of past days weighs those numbers into a chance of the price ending higher."],
            ["4. Check", "Next day we compare every prediction with what really happened. See Track record."],
          ].map(([t, d]) => <li key={t}><p className="font-medium">{t}</p><p className="text-muted">{d}</p></li>)}
        </ol>
        <p className="border-t border-line px-3 py-2 text-xs text-muted">
          <Link href="/factors" className="text-accent hover:underline">Factors →</Link>{" · "}
          <Link href="/accuracy" className="text-accent hover:underline">Track record →</Link>{" · "}
          <Link href="/terms" className="text-accent hover:underline">Words we use →</Link>
        </p>
      </Panel>
      <p className="text-xs text-muted">{p.disclaimer}</p>
    </div>
  );
}

function Honesty({ p }: { p: Predictions }) {
  const b = p.backtest?.overall;
  const live = p.live_90d?.overall;
  const reliable = p.backtest?.verdict.reliable;
  return (
    <section className={`rounded-md border p-4 ${reliable ? "border-up/40 bg-up/5" : "border-accent/40 bg-accent/5"}`}>
      <p className="font-medium">
        {!b ? "This model hasn't been tested yet, so treat every chance below as unproven."
          : reliable ? `In testing, this model beat a simple guess: right ${share(b.accuracy)} of the time vs ${share(b.naive_accuracy)}.`
          : `Honest warning: in testing, this model was right ${share(b.accuracy)} of the time. Always guessing "${b.up_rate >= 0.5 ? "up" : "down"}" was right ${share(b.naive_accuracy)}.`}
      </p>
      <p className="mt-1 text-sm text-muted">
        {p.backtest && <>Tested on {p.backtest.symbols} stocks, {sessionDate(p.backtest.first_test_date)} to {sessionDate(p.backtest.last_test_date)}, on days the model never saw. </>}
        {live ? <>Last 90 days for real: right {share(live.accuracy)} of {live.n.toLocaleString()} predictions. </> : null}
        {!reliable && "So a 55% here is only a slight lean, not a sure thing. Never put in money you can't afford to lose."}
        {" "}Model: {modelName(p.model)}.
      </p>
    </section>
  );
}

function Rows({ rows, h }: { rows: PredictionRow[]; h: Horizon }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead className="text-xs text-muted">
          <tr className="border-b border-line">
            <th scope="col" className="px-3 py-2 text-left font-normal">Stock</th>
            <th scope="col" className="px-3 py-2 text-right font-normal">Chance it rises</th>
            <th scope="col" className="px-3 py-2 text-right font-normal">On a pretend $1,000</th>
            <th scope="col" className="hidden px-3 py-2 text-left font-normal sm:table-cell">Biggest reasons</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => {
            const lean = r.p_up >= 0.5;
            return (
              <tr key={r.symbol} className="border-b border-line/60 last:border-0">
                <td className="px-3 py-2"><Link href={`/stock/${r.symbol}?h=${h}`} className="font-semibold hover:text-accent">{r.symbol}</Link></td>
                <td className={`num px-3 py-2 text-right ${Math.abs(r.p_up - 0.5) < 0.02 ? "text-muted" : lean ? "text-up" : "text-down"}`}>{share(r.p_up)}</td>
                <td className="num px-3 py-2 text-right whitespace-nowrap text-muted">{onThousand(r.move_low_pct)} to {onThousand(r.move_high_pct)}</td>
                <td className="hidden px-3 py-2 text-xs text-muted sm:table-cell">
                  {(lean ? r.up_reasons : r.down_reasons).slice(0, 2).join(" · ") || "—"}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <p className="border-t border-line px-3 py-2 text-xs text-muted">
        &ldquo;On a pretend $1,000&rdquo;: {h === "oc" ? "bought at the open and sold at the close" : "held from the last close to the next close"},
        the move stays inside this range on about 9 days in 10. It is a range, not a promise, and not a suggestion to buy.
      </p>
    </div>
  );
}
