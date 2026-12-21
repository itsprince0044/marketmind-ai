import type { Metadata } from "next";
import Link from "next/link";
import { Suspense } from "react";
import { MindSays } from "@/components/Mind";
import { Notice, Panel } from "@/components/ui";
import { api, type Paper, type PaperResponse } from "@/lib/api";
import { sessionDate } from "@/lib/format";
import { modelName, share } from "@/lib/models";

export const metadata: Metadata = { title: "Paper portfolio" };

const money = (v: number) => `$${Math.round(v).toLocaleString("en-US")}`;
const change = (v: number) => `${v >= 0 ? "+" : ""}${v.toFixed(1)}%`;

export default function PaperPage() {
  return (
    <div className="mx-auto max-w-4xl space-y-10 pb-10 pt-4">
      <h1 className="text-3xl font-semibold leading-tight tracking-tight sm:text-4xl">The model&apos;s paper portfolio</h1>
      <MindSays>
        <p>
          Talk is cheap, so I keep a pretend <b>$100,000</b>. Every trading day I &ldquo;buy&rdquo; the stocks I rate most likely to rise and
          &ldquo;sell&rdquo; them at the close, paying a small cost each time, exactly as a real person would. Every trade is listed, wins and losses.
        </p>
        <p className="text-sm text-muted">It&apos;s pretend money and it follows my own guesses. It is a report card, not a suggestion to copy.</p>
      </MindSays>
      <Suspense fallback={<p className="text-muted">Loading…</p>}>
        <Body />
      </Suspense>
    </div>
  );
}

async function Body() {
  const res = await api<PaperResponse>("/api/v1/paper");
  if (!res.ok) return <Notice>{res.error}</Notice>;
  const { live, backtest, trades, rules, model, disclaimer } = res.data;
  return (
    <>
      <p className="text-sm text-muted">Rules: {rules} Model: {modelName(model)}.</p>

      <Panel title="Real days so far">
        {live ? <Summary x={live} /> : (
          <p className="p-3 text-sm text-muted">
            No checked days yet. The first trades are scored after the first US trading day with this model&apos;s predictions closes, then every trading day.
          </p>
        )}
        {live && live.current_drawdown_pct <= -10 && (
          <p className="border-t border-line bg-down/10 px-3 py-2 text-sm">
            <b>Drawdown alert:</b> the portfolio is {Math.abs(live.current_drawdown_pct).toFixed(1)}% below its best value. Real traders cut back or stop when a strategy falls this far.
          </p>
        )}
      </Panel>

      {trades.length > 0 && (
        <Panel title="Every trade, newest first">
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="text-xs text-muted">
                <tr className="border-b border-line">
                  {["Day", "Stock", "Chance it rises", "Open → close", "After cost"].map((t, i) => (
                    <th key={t} scope="col" className={`px-3 py-2 font-normal ${i > 1 ? "text-right" : "text-left"}`}>{t}</th>
                  ))}
                </tr>
              </thead>
              <tbody className="num">
                {trades.map((t) => (
                  <tr key={`${t.date}-${t.symbol}`} className="border-b border-line/60 last:border-0">
                    <td className="px-3 py-1.5">{sessionDate(t.date)}</td>
                    <td className="px-3 py-1.5"><Link href={`/stock/${t.symbol}`} className="hover:text-accent"><b>{t.symbol}</b> <span className="text-xs text-muted">{t.name}</span></Link></td>
                    <td className="px-3 py-1.5 text-right">{share(t.p_up)}</td>
                    <td className={`px-3 py-1.5 text-right ${t.return_pct >= 0 ? "text-up" : "text-down"}`}>{change(t.return_pct)}</td>
                    <td className={`px-3 py-1.5 text-right ${t.after_cost_pct >= 0 ? "text-up" : "text-down"}`}>{change(t.after_cost_pct)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Panel>
      )}

      <Panel title="The same rules on past years (backtest)">
        {backtest ? (
          <>
            <Summary x={backtest} />
            <Curve x={backtest} />
            <Years x={backtest} />
          </>
        ) : <p className="p-3 text-sm text-muted">Not tested yet.</p>}
      </Panel>
      <p className="text-xs text-muted">{disclaimer}</p>
    </>
  );
}

function Summary({ x }: { x: Paper }) {
  const gain = (x.final / x.start_cash - 1) * 100, market = (x.market_final / x.start_cash - 1) * 100;
  const tiles: [string, string, string][] = [
    ["$100,000 became", money(x.final), `${change(gain)} from ${sessionDate(x.first_date)} to ${sessionDate(x.last_date)}`],
    ["Buying every stock instead", money(x.market_final), `${change(market)}: the same money split over all stocks each day, same cost`],
    ["Worst fall from a high", `${x.max_drawdown_pct.toFixed(1)}%`, "The biggest drop from a peak along the way (max drawdown)"],
    ["Winning days", x.win_days == null ? "—" : share(x.win_days), `${x.days_traded.toLocaleString()} days with trades of ${x.days.toLocaleString()}`],
  ];
  return (
    <div className="grid gap-px bg-line sm:grid-cols-2 lg:grid-cols-4">
      {tiles.map(([t, v, n]) => (
        <div key={t} className="bg-panel px-3 py-3">
          <p className="text-xs text-muted">{t}</p>
          <p className="num text-xl font-semibold">{v}</p>
          <p className="text-xs text-muted">{n}</p>
        </div>
      ))}
    </div>
  );
}

/** Month-end value of the model's portfolio against buying everything, on a log scale. */
function Curve({ x }: { x: Paper }) {
  if (x.curve.length < 2) return null;
  const W = 800, H = 220, pad = 4;
  const vals = x.curve.flatMap((c) => [c.model, c.market]).map(Math.log);
  const lo = Math.min(...vals), hi = Math.max(...vals);
  const pt = (i: number, v: number) => `${pad + (i / (x.curve.length - 1)) * (W - 2 * pad)},${H - pad - ((Math.log(v) - lo) / (hi - lo || 1)) * (H - 2 * pad)}`;
  const line = (k: "model" | "market") => x.curve.map((c, i) => pt(i, c[k])).join(" ");
  return (
    <figure className="border-t border-line p-3">
      <svg viewBox={`0 0 ${W} ${H}`} className="h-56 w-full" preserveAspectRatio="none" role="img"
        aria-label={`Portfolio value from ${x.curve[0].date} to ${x.curve[x.curve.length - 1].date}: model ${money(x.final)}, buying everything ${money(x.market_final)}`}>
        <polyline points={line("market")} fill="none" stroke="currentColor" strokeOpacity="0.35" strokeWidth="2" vectorEffect="non-scaling-stroke" />
        <polyline points={line("model")} fill="none" className="stroke-accent" strokeWidth="2" vectorEffect="non-scaling-stroke" />
      </svg>
      <figcaption className="mt-1 flex flex-wrap gap-4 text-xs text-muted">
        <span><span className="mr-1 inline-block h-0.5 w-4 bg-accent align-middle" />The model&apos;s picks</span>
        <span><span className="mr-1 inline-block h-0.5 w-4 bg-muted align-middle" />Buying every stock</span>
        <span>Month-end values, {x.curve[0].date.slice(0, 4)}–{x.curve[x.curve.length - 1].date.slice(0, 4)}, log scale</span>
      </figcaption>
    </figure>
  );
}

function Years({ x }: { x: Paper }) {
  return (
    <details className="border-t border-line">
      <summary className="cursor-pointer select-none px-3 py-2 text-sm text-accent hover:underline">Year by year</summary>
      <table className="w-full text-sm">
        <thead className="text-xs text-muted">
          <tr className="border-b border-line">
            {["Year", "Model's picks", "Buying every stock"].map((t, i) => <th key={t} scope="col" className={`px-3 py-2 font-normal ${i ? "text-right" : "text-left"}`}>{t}</th>)}
          </tr>
        </thead>
        <tbody className="num">
          {Object.entries(x.by_year).map(([y, r]) => (
            <tr key={y} className="border-b border-line/60 last:border-0">
              <td className="px-3 py-1.5">{y}</td>
              <td className={`px-3 py-1.5 text-right ${r.model_pct >= 0 ? "text-up" : "text-down"}`}>{change(r.model_pct)}</td>
              <td className={`px-3 py-1.5 text-right ${r.market_pct >= 0 ? "text-up" : "text-down"}`}>{change(r.market_pct)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="border-t border-line px-3 py-2 text-xs text-muted">
        Both pay {x.cost_pct_round_trip}% per day for buying and selling. Trading every day is expensive: that cost alone is about a fifth of the money each year.
      </p>
    </details>
  );
}
