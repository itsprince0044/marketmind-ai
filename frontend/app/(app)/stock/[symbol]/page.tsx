import Link from "next/link";
import { Suspense } from "react";
import { MindSays, moodOfChance } from "@/components/Mind";
import PriceChart from "@/components/PriceChart";
import { Notice, Panel } from "@/components/ui";
import { api, type Company, type Daily, type FactorBoard, type Forecast, type Horizon, type StockForecast } from "@/lib/api";
import { compact, exchangeTime, num, pct, sessionDate, tone } from "@/lib/format";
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
          <h1 className="text-2xl font-semibold tracking-tight">{f?.name || meta.symbol} <span className="text-muted">({meta.symbol})</span></h1>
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

      {f && <About c={f.company} symbol={meta.symbol} earnings={f.upcoming_events.find((e) => e.kind === "earnings")?.date} />}

      {!f ? <Notice>{fc.ok ? "" : fc.error}</Notice> : !main ? (
        <Notice kind="info">No {HORIZON[h].long.toLowerCase()} prediction stored for {meta.symbol} yet. Predictions are made every night after the US close.</Notice>
      ) : (
        <>
          <Explain f={main} data={f} h={h} />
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

const rangeOf = (f: Forecast) => f.range_90.unit === "pct_from_open"
  ? [f.range_90.low, f.range_90.high]
  : [(f.range_90.low / f.last_close - 1) * 100, (f.range_90.high / f.last_close - 1) * 100];

const leanWord = (p: number) => {
  const s = Math.abs(p - 0.5);
  return s < 0.02 ? "a coin flip" : s < 0.05 ? "a slight lean" : s < 0.1 ? "a lean" : "a strong lean, for this model";
};

/** What really happened on past test days when this model gave a similar chance (the nearest of its 5 groups). */
function pastLikeThis(f: Forecast, data: StockForecast) {
  const cal = data.backtest[f.model_version]?.calibration ?? [];
  if (!cal.length) return null;
  return cal.reduce((a, b) => (Math.abs(b.mean_forecast - f.p_up) < Math.abs(a.mean_forecast - f.p_up) ? b : a));
}

const marketWord = (p: number) => {
  const s = Math.abs(p - 0.5);
  if (s < 0.02) return "neutral (no real lean either way)";
  return `${s < 0.05 ? "slightly " : ""}${p > 0.5 ? "bullish (expecting up)" : "bearish (expecting down)"}`;
};

/** Mind's plain-words summary of one prediction, written from the numbers below it. */
function Explain({ f, data, h }: { f: Forecast; data: StockForecast; h: Horizon }) {
  const who = data.name || data.symbol;
  const up = f.p_up >= 0.5;
  const [lo, hi] = rangeOf(f);
  const c = Object.entries(f.contributions ?? {}).sort((a, b) => Math.abs(b[1]) - Math.abs(a[1]));
  const label = (k: string) => (data.feature_labels[k] ?? k).replace(/ \((%|rank|× normal|×|yearly %|% of price|RSI)\)$/, "").replace(", 0 to 100", "");
  const lower = (k: string) => { const t = label(k); return /^[A-Z]{2}|^S&P/.test(t) ? t : t[0].toLowerCase() + t.slice(1); };
  const pro = c.find(([, v]) => (up ? v > 0 : v < 0));
  const con = c.find(([, v]) => (up ? v < 0 : v > 0));
  const bt = data.backtest[f.model_version];
  const earnings = data.upcoming_events.find((e) => e.kind === "earnings" && e.date <= f.target_session);
  const past = pastLikeThis(f, data);
  return (
    <MindSays mood={moodOfChance(f.p_up)}>
      <p>
        For <b>{sessionDate(f.target_session)}</b>, I give {who} a <b>{share(f.p_up, 0)}</b> chance of ending{" "}
        {h === "oc" ? "above the price it opens at" : "above its last closing price"}. That&apos;s {leanWord(f.p_up)}
        {Math.abs(f.p_up - 0.5) >= 0.02 && <> towards {up ? "up" : "down"}</>}. In market words, I&apos;m {marketWord(f.p_up)}.
      </p>
      {past && (
        <p>
          On past days when I gave a chance like this (about {share(past.mean_forecast)}), the price really ended higher{" "}
          <b>{share(past.observed_up_rate)}</b> of the time.
        </p>
      )}
      <p>
        If you had a pretend $1,000 in it {h === "oc" ? "from the open to the close" : "for one day"}, on 9 days out of 10
        you&apos;d end somewhere between <b>{onThousand(lo)}</b> and <b>{onThousand(hi)}</b>.
      </p>
      {pro && (
        <p>
          The biggest thing pushing me {up ? "up" : "down"} is <b>{lower(pro[0])}</b>
          {con && <>; the biggest pushing the other way is <b>{lower(con[0])}</b></>}. Every factor is listed below.
        </p>
      )}
      {earnings && <p className="text-down">Careful: {who} reports earnings around {sessionDate(earnings.date)}. Prices often jump far more than usual then, and I don&apos;t take that into account.</p>}
      <p className="text-sm text-muted">
        {bt?.overall && !bt.verdict.reliable
          ? <>In testing I was right {share(bt.overall.accuracy)} of the time, about the same as a simple guess. Treat this as a lesson, not a tip.</>
          : "This is a guess from a model, not advice to buy or sell."}
      </p>
    </MindSays>
  );
}

function Verdict({ f, data, h }: { f: Forecast; data: StockForecast; h: Horizon }) {
  const up = f.p_up >= 0.5;
  const strength = Math.abs(f.p_up - 0.5);
  const word = leanWord(f.p_up);
  const [lo, hi] = rangeOf(f);
  const bt = data.backtest[f.model_version];
  const mine = bt?.this_symbol;
  return (
    <section className="rounded-md border border-line bg-panel p-4">
      <p className="text-xs uppercase tracking-wide text-muted">{HORIZON[h].long} · {sessionDate(f.target_session)}</p>
      <div className="mt-2 flex flex-wrap items-baseline gap-x-6 gap-y-2">
        <p className={`num text-5xl font-semibold ${strength < 0.02 ? "text-muted" : up ? "text-up" : "text-down"}`}>{share(f.p_up, 0)}</p>
        <p className="text-lg">
          chance it ends {h === "oc" ? "above its opening price" : "above today's close"}
          <span className="block text-sm text-muted">That is {word}{strength >= 0.02 ? ` towards ${up ? "up" : "down"}` : ""}.</span>
        </p>
      </div>
      <div className="mt-3 grid gap-3 sm:grid-cols-3">
        <Box label="On a pretend $1,000" value={`${onThousand(lo)} to ${onThousand(hi)}`}
          note={`Where the money would likely end (9 days in 10), ${h === "oc" ? "bought at the open, sold at the close" : "held one day"}, before fees and the buy/sell price gap.`} />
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

const RISK = {
  Calm: "Moves less than most stocks. Smaller wins and smaller losses.",
  Normal: "Moves about as much as a typical big US stock.",
  Wild: "Moves a lot. Big swings both ways, so the pretend $1,000 range is wide.",
};

/** Facts about the company itself, before any prediction: what it does, how big, how jumpy. */
function About({ c, symbol, earnings }: { c: Company; symbol: string; earnings?: string }) {
  const move = c.daily_move_pct;
  return (
    <Panel title={`About ${c.name || symbol}`}>
      <div className="grid gap-3 p-3 sm:grid-cols-2 lg:grid-cols-4">
        <Box text label="What it does" value={c.industry ?? "Not on file"} note={c.group ? `Part of: ${c.group}` : "Industry from SEC records."} />
        <Box text label="How big" value={c.size ? `${c.size} company` : "Not known"}
          note={c.market_cap ? `Worth about $${compact(c.market_cap)} (all its shares × the last price).` : "No recent share count in its SEC filings."} />
        <Box label="A normal day" value={move != null ? `±${num(move, 1)}%` : "—"}
          note={move != null ? `${c.risk}: ${RISK[c.risk ?? "Normal"]} On $1,000 that is about ±$${Math.round(move * 10)}.` : "Not enough recent prices."} />
        <Box text label="Next earnings report" value={earnings ? sessionDate(earnings) : "None in 2 weeks"}
          note={earnings ? "Prices often jump much more than normal on this day." : "No company results due soon, so fewer surprise jumps."} />
      </div>
    </Panel>
  );
}

function Box({ label, value, note, text }: { label: string; value: string; note: string; text?: boolean }) {
  return (
    <div className="rounded border border-line p-3">
      <p className="text-xs text-muted">{label}</p>
      <p className={`${text ? "font-medium" : "num"} text-lg leading-snug`}>{value}</p>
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
  if (key === "change_zscore") return `${num(v, 1)}× normal`;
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
  const top = Object.keys(c).sort((a, b) => Math.abs(c[b]) - Math.abs(c[a])).slice(0, 5);
  const row = (key: string) => {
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
  };
  return (
    <Panel title="Why: the reasons behind this guess">
      <p className="px-3 pt-3 text-sm text-muted">
        Green bars pushed the chance up, red bars pushed it down. Longer bars pushed harder. All together they pushed {total >= 0 ? "up" : "down"}.
      </p>
      <div className="px-3 py-3">
        <p className="mb-1.5 text-sm font-medium">The 5 biggest reasons today</p>
        <ul className="space-y-1">{top.map(row)}</ul>
      </div>
      <details className="border-t border-line">
        <summary className="cursor-pointer select-none px-3 py-2 text-sm text-accent hover:underline">
          Show all {Object.keys(c).length} numbers, grouped by reason
        </summary>
      <div className="divide-y divide-line/60 border-t border-line">
        {groups.map((g) => (
          <div key={g.name} className="px-3 py-3">
            <p className="mb-1.5 text-sm font-medium">{g.name}</p>
            <ul className="space-y-1">{g.inputs.map(({ key }) => row(key))}</ul>
          </div>
        ))}
      </div>
      </details>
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
