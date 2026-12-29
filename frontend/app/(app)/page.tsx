import Link from "next/link";
import { Suspense } from "react";
import { LocalTime } from "@/components/LocalTime";
import { moodOfChance } from "@/components/Mind";
import { MindDock } from "@/components/MindDock";
import { Scoreboard } from "@/components/Scoreboard";
import { StockBrowser } from "@/components/StockBrowser";
import { DayTag, TrendTag } from "@/components/Tags";
import { Notice } from "@/components/ui";
import { api, type Horizon, type LongTerm, type MarketStatus, type PredictionRow, type Predictions, type Trend } from "@/lib/api";
import { sessionDate } from "@/lib/format";
import { HORIZON, HORIZONS, RISE, asHorizon, onThousand, share } from "@/lib/models";
import { reason } from "@/lib/reasons";

export default function PredictionsPage({ searchParams }: PageProps<"/">) {
  return (
    <Suspense fallback={<p className="text-muted">Loading predictions…</p>}>
      <Home searchParams={searchParams} />
    </Suspense>
  );
}

async function Home({ searchParams }: Pick<PageProps<"/">, "searchParams">) {
  const sp = await searchParams;
  const h = asHorizon(sp.h);
  const [res, status] = await Promise.all([api<Predictions>(`/api/v1/predictions?horizon=${h}`), api<MarketStatus>("/api/v1/market/status")]);
  if (!res.ok) return <Notice>{res.error}</Notice>;
  const p = res.data;
  const rising = p.items.filter((x) => x.p_up > 0.5).slice(0, CALLS);

  return (
    <div className="mx-auto max-w-4xl space-y-12 pb-10">
      <Briefing p={p} h={h} rising={rising} />

      {p.items.length === 0 ? (
        <Notice kind="info">No {HORIZON[h].long.toLowerCase()} calls are stored yet. They are made every night after the US close.</Notice>
      ) : (
        <>
          <Scoreboard overall={p.backtest?.overall} edge={!!p.backtest?.verdict.reliable} moves={p.move_record} />
          <Moves p={p} />
          <Picks rows={rising} h={h} edge={!!p.backtest?.verdict.reliable} />
          <section className="space-y-5">
            <h2 className="text-lg font-semibold">Find any stock</h2>
            <StockBrowser h={h} rows={p.items.map(({ symbol, name, p_up, trend, move, move_low_pct, move_high_pct }) => ({ symbol, name, p_up, trend, move, move_low_pct, move_high_pct }))} />
          </section>
        </>
      )}

      <Suspense fallback={<p className="text-muted">Reading company reports for the long term list…</p>}><LongTermPreview /></Suspense>

      {status.ok && <Day s={status.data} h={h} p={p} />}

      <footer className="space-y-2 border-t border-line pt-6 text-sm text-muted">
        <p className="flex flex-wrap gap-x-5 gap-y-1">
          <Link href="/accuracy" className="text-accent hover:underline">Track record</Link>
          <Link href="/terms" className="text-accent hover:underline">Words we use</Link>
        </p>
        <p className="text-xs">{p.disclaimer}</p>
      </footer>
      <MindDock mood={p.items[0] ? moodOfChance(p.items[0].p_up) : "mixed"}><Honesty p={p} h={h} /></MindDock>
    </div>
  );
}

const CALLS = 10, TOP = 3;

const TREND: Record<Trend, string> = { bull: "Rising (bull)", bear: "Falling (bear)", sideways: "Sideways" };

/** The whole day in one sentence first, then the market's mood as three small facts. */
function Briefing({ p, h, rising }: { p: Predictions; h: Horizon; rising: PredictionRow[] }) {
  const r = p.regime;
  const mood = r?.careful_mode ? "A day for caution." : r?.trend === "bull" ? "The market is in a rising trend." : "The market is mixed.";
  const count = (k: "wild" | "calm") => p.items.filter((x) => x.move?.kind === k).length;
  const wild = count("wild"), calm = count("calm");
  const calls = p.items.length === 0 ? "" : !p.items.some((x) => x.move) ? `${rising.length ? `${rising[0].symbol} leans up the most, at ${share(rising[0].p_up, 1)}.` : ""}`
    : wild + calm === 0 ? `No clear calls today: ${p.items.filter((x) => x.move && x.move.p_wild > 0.5).length} of ${p.items.length} stocks lean towards a bigger move than usual.`
    : `${wild} stock${wild === 1 ? " looks" : "s look"} set for a wild day, ${calm} for a calm one.`;
  return (
    <header className="space-y-5 pt-4">
      <div className="flex flex-wrap items-center justify-between gap-3 text-sm text-muted">
        <span>{p.target_session ? <>{h === "5d" ? "Checked at the close of" : "For"} {sessionDate(p.target_session)} · US stocks</> : "No calls yet"}</span>
        <nav className="flex rounded-full border border-line bg-panel p-1" aria-label="Prediction type">
          {HORIZONS.map((k) => (
            <Link key={k} href={k === "oc" ? "/" : `/?h=${k}`} aria-current={k === h ? "page" : undefined}
              className={`rounded-full px-3 py-1 ${k === h ? "bg-accent/15 text-accent" : "hover:text-ink"}`}>
              {HORIZON[k].short}
            </Link>
          ))}
        </nav>
      </div>
      <h1 className="text-3xl font-semibold leading-tight tracking-tight sm:text-4xl">{mood} {calls}</h1>
      <p className="max-w-2xl text-muted">How far each stock may move, which look calm or wild, and what you could lose. Every forecast is saved before the open and checked after the close.</p>
      {r && (
        <dl className="flex flex-wrap gap-3 text-sm">
          {([["Trend", TREND[r.trend], `S&P 500 ${Math.abs(r.index_vs_200d_pct).toFixed(1)}% ${r.index_vs_200d_pct >= 0 ? "above" : "below"} its 200-day average`],
            ["Bumpiness", r.volatility === "high" ? "High" : "Low", `about ${r.volatility_now_pct}% a year, usually ${r.volatility_usual_pct}%`],
            ["Fear index (VIX)", r.vix != null ? r.vix.toFixed(1) : "—", "above 30 is fear, under 20 calm"]] as const).map(([t, v, n]) => (
            <div key={t} className="rounded-xl bg-raised px-4 py-3">
              <dt className="text-xs text-muted">{t}</dt>
              <dd className="font-medium">{v} <span className="text-xs font-normal text-muted">· {n}</span></dd>
            </div>
          ))}
        </dl>
      )}
      {r?.careful_mode && p.careful_mode_record?.on && p.careful_mode_record.off && (
        <p className="text-sm text-muted">
          Careful mode is on (the S&amp;P 500 is below its 200-day average or the VIX is above 30). On such days in the past this model was right{" "}
          {share(p.careful_mode_record.on.accuracy)} of the time, against {share(p.careful_mode_record.off.accuracy)} on other days.
        </p>
      )}
    </header>
  );
}

/** Our best-tested call first: which stocks look set to move more, or less, than they usually do. Size, not direction. */
function Moves({ p }: { p: Predictions }) {
  const known = p.items.filter((x) => x.move).sort((a, b) => b.move!.p_wild - a.move!.p_wild);
  const rec = p.move_record.backtest;
  const updated = known.find((x) => x.move!.at_open)?.move!.at_open;
  if (!known.length) return null;
  const list = (title: string, note: string, rows: PredictionRow[], calm: boolean) => (
    <div className="rounded-xl border border-line bg-panel p-5">
      <h3 className="text-lg font-semibold">{title}</h3>
      <p className="text-sm text-muted">{rows.length ? note : `None today: every stock leans ${calm ? "wild" : "calm"}.`}</p>
      <ul className="mt-3 divide-y divide-line/60">
        {rows.map((r) => (
          <li key={r.symbol} className="flex items-center justify-between gap-3 py-2.5">
            <Link href={`/stock/${r.symbol}`} className="min-w-0 hover:text-accent">
              <span className="font-semibold">{r.symbol}</span> <span className="text-sm text-muted">{r.name}</span>
              <span className="block text-xs text-muted">Usually moves ±{r.move!.typical_pct.toFixed(1)}% from open to close</span>
            </Link>
            <span className="shrink-0 text-right">
              <span className="num block text-lg font-semibold">{share(calm ? 1 - r.move!.p_wild : r.move!.p_wild, 0)}</span>
              {r.move!.kind ? <span className="text-xs text-accent">confident</span> : <span className="text-xs text-muted">leaning</span>}
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
  return (
    <section className="space-y-5">
      <div>
        <h2 className="text-lg font-semibold">Calm or wild today?</h2>
        <p className="mt-1 max-w-2xl text-sm text-muted">
          {rec && <>&ldquo;Confident&rdquo; means a chance of {Math.round(rec.threshold * 100)}% or more; many days have none. </>}
          This is about the size of the move, <b className="text-ink">not its direction</b>: a wild day can be a big gain or a big loss.{" "}
          {updated ? <>Updated after the open at <LocalTime iso={updated} />, now that the opening jumps are known.</>
            : "Made the night before; updated a few minutes after the US open with the opening jumps."}
        </p>
      </div>
      <div className="grid gap-4 md:grid-cols-2">
        {list("Most likely wild", "A bigger move than usual, up or down.", known.filter((x) => x.move!.p_wild > 0.5).slice(0, 5), false)}
        {list("Most likely calm", "A smaller move than usual.", known.filter((x) => x.move!.p_wild < 0.5).slice(-5).reverse(), true)}
      </div>
    </section>
  );
}

/** The three best rise calls as big cards with their reasons; the rest of the top 10 one tap away. */
function Picks({ rows, h, edge }: { rows: PredictionRow[]; h: Horizon; edge: boolean }) {
  const card = (r: PredictionRow, i: number, big: boolean) => (
    <li key={r.symbol} className={`rounded-xl border bg-panel ${big ? "p-5" : "p-4"} border-line`}>
      <div className="flex items-start justify-between gap-3">
        <Link href={`/stock/${r.symbol}?h=${h}`} className="min-w-0 hover:text-accent">
          <span className="text-xs text-muted">#{i + 1}</span>
          <span className={`block font-semibold ${big ? "text-2xl" : "text-lg"}`}>{r.symbol}</span>
          <span className="block truncate text-sm text-muted">{r.name}</span>
        </Link>
        <span className="text-right">
          <span className={`num block font-semibold text-up ${big ? "text-3xl" : "text-xl"}`}>{share(r.p_up, 1)}</span>
          <span className="text-xs text-muted">chance to rise</span>
        </span>
      </div>
      <p className="mt-3 flex flex-wrap gap-1.5"><TrendTag trend={r.trend} /><DayTag move={r.move} /></p>
      <ul className="mt-4 space-y-2 text-sm">
        {r.why_up.map((w) => <li key={w.feature} className="flex gap-2"><span className="text-up" aria-hidden>▲</span>{reason(w)}</li>)}
      </ul>
      <p className="mt-4 flex justify-between gap-3 border-t border-line pt-3 text-xs text-muted">
        <span>On $1,000: {onThousand(r.move_low_pct)} to {onThousand(r.move_high_pct)}</span>
        <Link href={`/stock/${r.symbol}?h=${h}`} className="text-accent hover:underline">Full reasons →</Link>
      </p>
    </li>
  );
  return (
    <section className="space-y-5">
      <div>
        <h2 className="text-lg font-semibold">Leaning up</h2>
        <p className="mt-1 max-w-2xl text-sm text-muted">
          The highest chances to rise today. {edge ? "Up or down is close to a coin flip" : "We have no edge on up or down: in past tests these calls did no better than always guessing \u201cup\u201d"}, so use these to learn what moves a price, not to place a bet.
        </p>
      </div>
      {rows.length === 0 ? <p className="text-muted">No stock has a better-than-even chance today.</p> : (
        <>
          <ol className="grid gap-4 md:grid-cols-3">{rows.slice(0, TOP).map((r, i) => card(r, i, true))}</ol>
          {rows.length > TOP && (
            <details className="group">
              <summary className="cursor-pointer select-none text-sm text-accent hover:underline">See the other {rows.length - TOP} picks</summary>
              <ol className="mt-4 grid gap-4 md:grid-cols-2">{rows.slice(TOP).map((r, i) => card(r, i + TOP, false))}</ol>
            </details>
          )}
        </>
      )}
      <p className="text-xs text-muted">Chance = how often days like this ended {RISE[h]} in the past. Reasons = the inputs that pushed it up most. Not a buy instruction.</p>
    </section>
  );
}

/** A few strong businesses under the daily calls; the full list is one tap away. */
async function LongTermPreview() {
  const res = await api<LongTerm>("/api/v1/longterm");
  if (!res.ok || !res.data.items.length) return null;
  const d = res.data;
  return (
    <section className="space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold">Strong businesses, for the long term</h2>
          <p className="mt-1 max-w-2xl text-sm text-muted">
            {d.items.length} companies make a profit, are growing sales, bring in cash and owe little. Facts from their own reports, not a promise that the share price will rise.
          </p>
        </div>
        <Link href="/longterm" className="text-sm text-accent hover:underline">See all {d.items.length} →</Link>
      </div>
      <ul className="grid gap-4 sm:grid-cols-2 md:grid-cols-3">
        {d.items.slice(0, 6).map((x) => (
          <li key={x.symbol}>
            <Link href={`/stock/${x.symbol}`} className="block h-full rounded-xl border border-line bg-panel p-5 hover:border-accent/50">
              <span className="flex items-start justify-between gap-2"><b className="text-lg">{x.symbol}</b><TrendTag trend={x.trend} /></span>
              <span className="block truncate text-sm text-muted">{x.name}</span>
              <span className="mt-3 block text-sm">Sales <b className="num">+{x.revenue_growth_pct?.toFixed(0)}%</b> in a year</span>
              <span className="block text-sm text-muted">Costs <span className="num">{x.pe?.toFixed(0)}</span> times its yearly profit</span>
            </Link>
          </li>
        ))}
      </ul>
    </section>
  );
}

/** How a forecast is made, then checked, in the visitor's own time. */
function Day({ s, h, p }: { s: MarketStatus; h: Horizon; p: Predictions }) {
  if (!s.next_close) return null;
  const r = p.last_results;
  const steps: [string, React.ReactNode, React.ReactNode][] = [
    ["Forecasts are saved", p.made_at ? <LocalTime key="m" iso={p.made_at} /> : "Every night after the US close", "One for every stock, before the market opens. They can't be changed afterwards."],
    ["The market opens", s.is_open ? "Open now" : s.next_open ? <LocalTime key="o" iso={s.next_open} /> : "—", "Real prices start to move. Our forecast stays as it was."],
    ["The market closes", <LocalTime key="c" iso={s.next_close} />, h === "5d" ? "A 5-day forecast waits until its fifth close." : "The day's prices are final."],
    ["We check ourselves", "Automatic, every trading day",
      r ? <>Last checked day, {sessionDate(r.session)}: right on {share(r.right / r.n)} of {r.n} stocks, when {r.up_days} of them rose. <Link href="/accuracy" className="text-accent hover:underline">Every checked day →</Link></>
        : <>This version&apos;s first check comes after its first trading day closes. <Link href="/accuracy" className="text-accent hover:underline">Track record →</Link></>],
  ];
  return (
    <section className="space-y-5">
      <h2 className="text-lg font-semibold">How each forecast is made and checked <span className="text-sm font-normal text-muted">(your time)</span></h2>
      <ol className="relative space-y-6 border-l-2 border-line pl-6">
        {steps.map(([title, when, note], i) => (
          <li key={title} className="relative">
            <span className={`absolute -left-[33px] top-1 flex h-4 w-4 rounded-full border-2 ${i === steps.length - 1 ? "border-up bg-up/30" : "border-accent bg-panel"}`} aria-hidden />
            <p className="font-medium">{title} <span className="ml-2 text-sm font-normal text-muted">{when}</span></p>
            <p className="mt-1 max-w-2xl text-sm text-muted">{note}</p>
          </li>
        ))}
      </ol>
    </section>
  );
}

function Honesty({ p, h }: { p: Predictions; h: Horizon }) {
  const b = p.backtest?.overall;
  const live = p.live_90d?.overall;
  const reliable = p.backtest?.verdict.reliable;
  const top = p.items[0];
  return (
    <>
      <p>
        Hi, I&apos;m Mind. Every night I look at {p.items.length || 500} big US companies and guess the chance each one ends{" "}
        {RISE[h]}.
        {top && <> Right now I lean most towards <b>{top.name || top.symbol}</b> going up, with a {share(top.p_up)} chance.</>}
      </p>
      <p>
        {!b ? "My guesses haven't been tested yet, so treat every number here as unproven."
          : reliable ? <>When I was tested on past years, I was right <b>{share(b.accuracy)}</b> of the time. Always guessing &ldquo;up&rdquo; was right {share(b.naive_accuracy)}, so I do a little better.</>
          : <>To be honest: when I was tested on {p.backtest?.symbols} stocks over past years, I was right <b>{share(b.accuracy)}</b> of the time. Just always guessing &ldquo;{b.up_rate >= 0.5 ? "up" : "down"}&rdquo; was right {share(b.naive_accuracy)}. So I have no edge on up or down: I do no better than that plain guess. What I do well is the range a price ends in, so lean on that, never on my up-or-down call.</>}
        {live && <> In the last 90 days I was right {share(live.accuracy)} of {live.n.toLocaleString()} times.</>}
      </p>
      <p className="text-sm text-muted">
        Click any company to see every reason behind my guess. Never put in money you can&apos;t afford to lose.
      </p>
    </>
  );
}
