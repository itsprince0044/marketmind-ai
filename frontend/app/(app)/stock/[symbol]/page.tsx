import Link from "next/link";
import { Suspense } from "react";
import PriceChart from "@/components/PriceChart";
import { Notice, Panel } from "@/components/ui";
import { api, type Daily, type FactorBoard, type Forecast, type Horizon, type StockForecast } from "@/lib/api";
import { exchangeTime, num, pct, sessionDate, tone } from "@/lib/format";
import { HORIZON, horizonOf, modelIdea, modelName, onThousand, share } from "@/lib/models";

export default function StockPage({ params, searchParams }: PageProps<"/stock/[symbol]">) {
  return (
    <Suspense fallback={<p className="text-muted">Loading…</p>}>
      <Stock params={params} searchParams={searchParams} />
    </Suspense>
  );
}

async function Stock({ params, searchParams }: Pick<PageProps<"/stock/[symbol]">, "params" | "searchParams">) {
  const symbol = (await params).symbol.toUpperCase();
  const h: Horizon = (await searchParams).h === "1d" ? "1d" : "oc";
  const enc = encodeURIComponent(symbol);
  const [daily, fc, board] = await Promise.all([
    api<Daily>(`/api/v1/stocks/${enc}/daily?outputsize=252&market=US`),
    api<StockForecast>(`/api/v1/stocks/${enc}/forecast?market=US`),
    api<FactorBoard>("/api/v1/factors"),
  ]);
  if (!daily.ok) {
    return (
      <div className="space-y-3">
        <h1 className="text-xl font-semibold">{symbol}</h1>
        <Notice>{daily.status === 404 ? `No US data found for ${symbol}. Check the ticker.` : daily.error}</Notice>
      </div>
    );
  }
  const { meta, latest: l, bars } = daily.data;
  const f = fc.ok ? fc.data : null;
  const mine = f?.forecasts.filter((x) => horizonOf(x.model_version) === h) ?? [];
  const main = mine.find((x) => x.is_primary) ?? mine[0];

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">{meta.symbol} prediction</h1>
          {l && (
            <p className="text-sm text-muted">
              Last close <span className="num text-ink">{num(l.close)}</span>{" "}
              <span className={`num ${tone(l.change_pct)}`}>{pct(l.change_pct)}</span> on {sessionDate(l.date)} · end-of-day, not live
            </p>
          )}
        </div>
        <nav className="flex rounded-md border border-line bg-panel p-0.5 text-sm" aria-label="Prediction type">
          {(["oc", "1d"] as Horizon[]).map((k) => (
            <Link key={k} href={`/stock/${meta.symbol}${k === "oc" ? "" : "?h=1d"}`} aria-current={k === h ? "page" : undefined}
              className={`rounded px-3 py-1.5 ${k === h ? "bg-accent/15 text-accent" : "text-muted hover:text-ink"}`}>
              {HORIZON[k].short}
            </Link>
          ))}
        </nav>
      </div>

      {!f ? <Notice>{fc.ok ? "" : fc.error}</Notice> : !main ? (
        <Notice kind="info">No {HORIZON[h].long.toLowerCase()} prediction stored for {meta.symbol} yet. Predictions are made every night after the US close.</Notice>
      ) : (
        <>
          <Verdict f={main} data={f} h={h} />
          <Why f={main} board={board.ok ? board.data : null} labels={f.feature_labels} />
          <AllModels forecasts={mine} data={f} />
        </>
      )}

      <Panel title="Price over the last year"><PriceChart bars={bars} /></Panel>

      {f && f.upcoming_events.length > 0 && (
        <Panel title="Dates to be careful around">
          <ul className="divide-y divide-line/60 text-sm">
            {f.upcoming_events.map((e) => (
              <li key={`${e.kind}-${e.date}`} className="flex justify-between gap-3 px-3 py-2">
                <span>{e.kind === "earnings" ? "Earnings report" : "Ex-dividend date"}</span>
                <span className="num text-muted">{sessionDate(e.date)}</span>
              </li>
            ))}
          </ul>
          <p className="border-t border-line px-3 py-2 text-xs text-muted">
            Prices often jump on earnings days, far more than the usual range. The model doesn&apos;t know these dates.
          </p>
        </Panel>
      )}
      <p className="text-xs text-muted">{f?.disclaimer}</p>
    </div>
  );
}

function Verdict({ f, data, h }: { f: Forecast; data: StockForecast; h: Horizon }) {
  const up = f.p_up >= 0.5;
  const strength = Math.abs(f.p_up - 0.5);
  const word = strength < 0.02 ? "a coin flip" : strength < 0.05 ? "a slight lean" : strength < 0.1 ? "a lean" : "a strong lean, for this model";
  const [lo, hi] = f.range_90.unit === "pct_from_open"
    ? [f.range_90.low, f.range_90.high]
    : [(f.range_90.low / f.last_close - 1) * 100, (f.range_90.high / f.last_close - 1) * 100];
  const bt = data.backtest[f.model_version];
  const mine = bt?.this_symbol;
  return (
    <section className="rounded-md border border-line bg-panel p-4">
      <p className="text-xs uppercase tracking-wide text-muted">{HORIZON[h].long} · {sessionDate(f.target_session)}</p>
      <div className="mt-2 flex flex-wrap items-baseline gap-x-6 gap-y-2">
        <p className={`num text-5xl font-semibold ${strength < 0.02 ? "text-muted" : up ? "text-up" : "text-down"}`}>{share(f.p_up, 0)}</p>
        <p className="text-lg">
          chance it ends {h === "oc" ? "above its opening price" : "above today's close"}
          <span className="block text-sm text-muted">That is {word} towards {up ? "up" : "down"}.</span>
        </p>
      </div>
      <div className="mt-3 grid gap-3 sm:grid-cols-3">
        <Box label="On a pretend $1,000" value={`${onThousand(lo)} to ${onThousand(hi)}`}
          note={`Where the money would likely end (9 days in 10), ${h === "oc" ? "bought at the open, sold at the close" : "held one day"}.`} />
        <Box label="This model in testing" value={bt?.overall ? `${share(bt.overall.accuracy)} right` : "not tested"}
          note={bt?.overall ? `A simple guess was right ${share(bt.overall.naive_accuracy)}. ${bt.verdict.reliable ? "It beat the guess." : "It did not beat the guess."}` : "No backtest yet."} />
        <Box label={`On ${data.symbol} itself`} value={mine ? `${share(mine.accuracy)} right` : "—"}
          note={mine ? `Out of ${mine.n.toLocaleString()} past test days.` : "Not enough test days for this stock."} />
      </div>
      <p className="mt-3 text-xs text-muted">
        Made {exchangeTime(f.made_at, data.exchange_timezone)} from data up to {sessionDate(f.as_of_session)} · model: {modelName(f.model_version)}.
        {" "}This is not a buy or sell instruction: it is what a model that is often wrong thinks.
      </p>
    </section>
  );
}

function Box({ label, value, note }: { label: string; value: string; note: string }) {
  return (
    <div className="rounded border border-line p-3">
      <p className="text-xs text-muted">{label}</p>
      <p className="num text-lg">{value}</p>
      <p className="text-xs text-muted">{note}</p>
    </div>
  );
}

const fmt = (key: string, v: number | null | undefined) => {
  if (v == null) return "no data";
  if (key.startsWith("f_") && key !== "f_days_since_report") return `${Math.round(v * 100)} of 100`;
  if (key === "relative_volume") return `${num(v)}×`;
  if (key === "f_days_since_report") return `${Math.round(v)} days`;
  if (key === "rsi_14") return num(v, 0);
  if (key === "change_zscore") return `${num(v, 1)}σ`;
  return `${num(v, 2)}%`;
};

/** Every input the model used, grouped by the factor it stands for, with which way it pushed today. */
function Why({ f, board, labels }: { f: Forecast; board: FactorBoard | null; labels: Record<string, string> }) {
  const c = f.contributions ?? {};
  const biggest = Math.max(1e-9, ...Object.values(c).map(Math.abs));
  const groups = (board?.factors ?? []).filter((x) => x.inputs.length);
  if (!Object.keys(c).length) {
    return <Notice kind="info">{modelName(f.model_version)} uses no inputs: it always says the usual share of up days.</Notice>;
  }
  const total = Object.values(c).reduce((s, v) => s + v, 0);
  return (
    <Panel title="Why: every factor the model weighed">
      <p className="px-3 pt-3 text-sm text-muted">
        Each row is one number the model looked at today. Green pushed the chance up, red pushed it down; longer bars pushed harder.
        Altogether they pushed {total >= 0 ? "up" : "down"}.
      </p>
      <div className="divide-y divide-line/60">
        {groups.map((g) => (
          <div key={g.name} className="px-3 py-3">
            <p className="mb-1.5 text-sm font-medium">{g.name}</p>
            <ul className="space-y-1">
              {g.inputs.map(({ key }) => {
                const v = c[key] ?? 0;
                const w = Math.round((Math.abs(v) / biggest) * 100);
                return (
                  <li key={key} className="grid grid-cols-[1fr_auto_7rem] items-center gap-3 text-sm">
                    <span>{labels[key] ?? key}</span>
                    <span className="num text-right text-muted">{fmt(key, f.features?.[key])}</span>
                    <span className="flex h-2 items-center" aria-label={`${v >= 0 ? "pushed up" : "pushed down"}, strength ${w} of 100`}>
                      <span className={`h-2 rounded ${v >= 0 ? "bg-up" : "bg-down"}`} style={{ width: `${Math.max(2, w)}%` }} />
                    </span>
                  </li>
                );
              })}
            </ul>
          </div>
        ))}
      </div>
      <p className="border-t border-line px-3 py-2 text-xs text-muted">
        &ldquo;of 100&rdquo; ranks this company against the other S&amp;P 500 companies the same day (100 = highest). Company numbers come from SEC filings, used only after they were public.{" "}
        <Link href="/factors" className="text-accent hover:underline">Which factors help? →</Link>
      </p>
    </Panel>
  );
}

function AllModels({ forecasts, data }: { forecasts: Forecast[]; data: StockForecast }) {
  return (
    <Panel title="What each model says">
      <table className="w-full text-sm">
        <thead className="text-xs text-muted">
          <tr className="border-b border-line">
            <th scope="col" className="px-3 py-2 text-left font-normal">Model</th>
            <th scope="col" className="px-3 py-2 text-right font-normal">Chance it rises</th>
            <th scope="col" className="px-3 py-2 text-right font-normal">Right in testing</th>
          </tr>
        </thead>
        <tbody>
          {forecasts.map((x) => {
            const bt = data.backtest[x.model_version]?.overall;
            return (
              <tr key={x.model_version} className="border-b border-line/60 last:border-0">
                <td className="px-3 py-2">
                  {modelName(x.model_version)}{x.is_primary && <span className="ml-2 rounded bg-accent/15 px-1.5 text-xs text-accent">main</span>}
                  <span className="block text-xs text-muted">{modelIdea(x.model_version)}</span>
                </td>
                <td className="num px-3 py-2 text-right">{share(x.p_up)}</td>
                <td className="num px-3 py-2 text-right">{bt ? share(bt.accuracy) : "—"}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <p className="border-t border-line px-3 py-2 text-xs text-muted">The main model is the one that did best in testing. When they disagree, nobody really knows.</p>
    </Panel>
  );
}
