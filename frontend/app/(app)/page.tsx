import Link from "next/link";
import { Suspense } from "react";
import { LocalTime } from "@/components/LocalTime";
import { moodOfChance } from "@/components/Mind";
import { MindDock } from "@/components/MindDock";
import { Notice } from "@/components/ui";
import { api, type MyStocks, type Horizon, type MarketStatus, type PredictionRow, type Predictions, type Regime } from "@/lib/api";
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
  const [res, status, mine] = await Promise.all([api<Predictions>(`/api/v1/predictions?horizon=${h}`), api<MarketStatus>("/api/v1/market/status"),
    api<MyStocks>("/api/v1/mystocks")]);
  if (!res.ok) return <Notice>{res.error}</Notice>;
  const p = res.data;
  const rising = p.items.filter((x) => x.p_up > 0.5).slice(0, CALLS);
  const falling = p.items.filter((x) => x.p_up < 0.5).slice(-15).reverse();
  const alerts = mine.ok && h === "oc" ? mine.data.items.filter((x) => x.alert) : [];

  return (
    <div className="mx-auto max-w-4xl space-y-12 pb-10">
      <Briefing p={p} h={h} rising={rising} />

      {alerts.length > 0 && (
        <p className="rounded-xl border border-accent/40 bg-accent/10 px-5 py-4">
          <b>Your stocks:</b> {alerts.map((x) => `${x.symbol} has a strong call to ${x.alert === "strong_up" ? "rise" : "fall"}`).join(", ")}.{" "}
          <Link href="/mystocks" className="text-accent hover:underline">My stocks →</Link>
        </p>
      )}

      {p.items.length === 0 ? (
        <Notice kind="info">No {HORIZON[h].long.toLowerCase()} calls are stored yet. They are made every night after the US close.</Notice>
      ) : (
        <Picks rows={rising} p={p} h={h} />
      )}

      {status.ok && <Day s={status.data} h={h} p={p} picks={rising.slice(0, TOP).map((r) => r.symbol)} />}

      {p.items.length > 0 && (
        <section className="space-y-3">
          <h2 className="text-lg font-semibold">More</h2>
          <details className="rounded-xl border border-line bg-panel">
            <summary className="cursor-pointer select-none px-5 py-4 hover:text-accent">Stocks I expect to fall: worth knowing if you already own one</summary>
            <div className="border-t border-line"><Rows rows={falling} h={h} /></div>
          </details>
          <details className="rounded-xl border border-line bg-panel">
            <summary className="cursor-pointer select-none px-5 py-4 hover:text-accent">All {p.items.length} stocks, most likely to rise first</summary>
            <div className="border-t border-line"><Rows rows={p.items} h={h} /></div>
          </details>
        </section>
      )}

      <footer className="space-y-2 border-t border-line pt-6 text-sm text-muted">
        <p className="flex flex-wrap gap-x-5 gap-y-1">
          <Link href="/factors" className="text-accent hover:underline">What the calls are based on</Link>
          <Link href="/accuracy" className="text-accent hover:underline">Track record</Link>
          <Link href="/paper" className="text-accent hover:underline">Paper portfolio</Link>
          <Link href="/terms" className="text-accent hover:underline">Words we use</Link>
        </p>
        <p className="text-xs">{p.disclaimer}</p>
      </footer>
      <MindDock mood={p.items[0] ? moodOfChance(p.items[0].p_up) : "mixed"}><Honesty p={p} h={h} /></MindDock>
    </div>
  );
}

const CALLS = 10, TOP = 3;

const TREND: Record<Regime["trend"], string> = { bull: "Rising (bull)", bear: "Falling (bear)", sideways: "Sideways" };

/** The whole day in one sentence first, then the market's mood as three small facts. */
function Briefing({ p, h, rising }: { p: Predictions; h: Horizon; rising: PredictionRow[] }) {
  const r = p.regime, strong = rising.filter((x) => x.p_up >= p.strong).length;
  const mood = r?.careful_mode ? "A day for caution." : r?.trend === "bull" ? "The market is in a rising trend." : "The market is mixed.";
  const calls = rising.length === 0 ? "No stock has a better-than-even chance: sitting out is a call too."
    : strong ? `${strong} strong call${strong > 1 ? "s" : ""} today.`
    : `No strong calls today: ${rising.length} stocks only lean up, best ${rising[0].symbol} at ${share(rising[0].p_up, 1)}.`;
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
      <p className="max-w-2xl text-muted">{HORIZON[h].long}. Chances come from 16 years of tested price patterns, never from tips.</p>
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
          {share(p.careful_mode_record.on.accuracy)} of the time, against {share(p.careful_mode_record.off.accuracy)} on other days: use smaller amounts.
        </p>
      )}
    </header>
  );
}

/** The three best rise calls as big cards with their reasons; the rest of the top 10 one tap away. */
function Picks({ rows, p, h }: { rows: PredictionRow[]; p: Predictions; h: Horizon }) {
  const rec = p.top_record, strong = p.strong_record, base = p.backtest?.overall;
  const card = (r: PredictionRow, i: number, big: boolean) => (
    <li key={r.symbol} className={`rounded-xl border bg-panel ${big ? "p-5" : "p-4"} ${r.p_up >= p.strong ? "border-up/50" : "border-line"}`}>
      <div className="flex items-start justify-between gap-3">
        <Link href={`/stock/${r.symbol}?h=${h}`} className="min-w-0 hover:text-accent">
          <span className="text-xs text-muted">#{i + 1}</span>
          <span className={`block font-semibold ${big ? "text-2xl" : "text-lg"}`}>{r.symbol}</span>
          <span className="block truncate text-sm text-muted">{r.name}</span>
        </Link>
        <span className="text-right">
          <span className={`num block font-semibold text-up ${big ? "text-3xl" : "text-xl"}`}>{share(r.p_up, 1)}</span>
          <span className="text-xs text-muted">{r.p_up >= p.strong ? "strong call" : "chance to rise"}</span>
        </span>
      </div>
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
        <h2 className="text-lg font-semibold">Stocks I expect to rise</h2>
        <p className="mt-1 text-sm text-muted">
          {strong && <>Strong calls ({Math.round(p.strong * 100)}%+) rose {(strong.rose * 10).toFixed(1)} times in 10 in testing. </>}
          {rec ? <>Top {rec.per_day} picks rose {(rec.rose * 10).toFixed(1)} in 10{base && <>, an average stock {(base.up_rate * 10).toFixed(1)} in 10</>}.</> : "These calls haven't been tested yet."}
          {" "}Leads to look at, not sure things.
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

/** The trading day as a timeline in the visitor's own time, ending with yesterday's check: was I right? */
function Day({ s, h, p, picks }: { s: MarketStatus; h: Horizon; p: Predictions; picks: string[] }) {
  if (!s.next_close) return null;
  const r = p.last_results, careful = !!p.regime?.careful_mode;
  const steps: [string, React.ReactNode, React.ReactNode][] = [
    ["Before the open", s.is_open ? "Market is open now" : s.next_open ? <>By <LocalTime iso={s.next_open} /></> : "—",
      <>Read the reasons{picks.length > 0 && <> for {picks.join(", ")}</>}. Decide the most you&apos;ll lose on each and set a stop-loss below the bad case on its page.{careful && " Careful mode: smaller amounts."}</>],
    ["At the open", s.next_open ? <LocalTime iso={s.next_open} /> : "—",
      "Watch the opening gap. If a stock opens far above yesterday's close, much of the move may already be gone."],
    ["During the day", "Between open and close", "Don't chase. If a stop-loss is hit, it's out: no buying back on emotion."],
    [h === "oc" ? "Before the close" : "At the close", <LocalTime key="c" iso={s.next_close} />,
      h === "oc" ? "An open → close call ends here: sell before the close, or knowingly keep the overnight risk." : "The day's prices are final."],
    ["After the close: was I right?", "Checked automatically",
      r ? <>Last checked day, {sessionDate(r.session)}: of my {r.rose.length} top rise picks, <b>{r.rose_right} went up</b>; across all {r.n} stocks I was right{" "}
        {share(r.right / r.n)}, on a day when {r.up_days} of {r.n} rose. <Link href="/accuracy" className="text-accent hover:underline">Every checked call →</Link></>
        : "This model's first check comes after its first trading day closes, then every trading day. The record builds on Track record."],
  ];
  return (
    <section className="space-y-5">
      <h2 className="text-lg font-semibold">Your day, step by step <span className="text-sm font-normal text-muted">(your time)</span></h2>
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
          : <>To be honest: when I was tested on {p.backtest?.symbols} stocks over past years, I was right <b>{share(b.accuracy)}</b> of the time. Just always guessing &ldquo;{b.up_rate >= 0.5 ? "up" : "down"}&rdquo; was right {share(b.naive_accuracy)}. Nobody can really predict one day ahead, so a 55% from me is only a slight lean, never a tip.</>}
        {live && <> In the last 90 days I was right {share(live.accuracy)} of {live.n.toLocaleString()} times.</>}
      </p>
      <p className="text-sm text-muted">
        Click any company to see every reason behind my guess. Never put in money you can&apos;t afford to lose.
      </p>
    </>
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
                <td className="px-3 py-2">
                  <Link href={`/stock/${r.symbol}?h=${h}`} className="group block">
                    <span className="font-semibold group-hover:text-accent">{r.symbol}</span>
                    {r.name && <span className="block max-w-[12rem] truncate text-xs text-muted">{r.name}</span>}
                  </Link>
                </td>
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
        &ldquo;On a pretend $1,000&rdquo;: {h === "oc" ? "bought at the open and sold at the close" : h === "5d" ? "held from the last close for 5 trading days" : "held from the last close to the next close"},
        the move stays inside this range about 9 times in 10, before fees and the small gap between buying and selling prices. It is a range, not a promise, and not a suggestion to buy.
      </p>
    </div>
  );
}
