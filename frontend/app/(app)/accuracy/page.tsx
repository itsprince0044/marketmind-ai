import type { Metadata } from "next";
import Link from "next/link";
import { Suspense } from "react";
import { Titled } from "@/components/Hint";
import { MindSays } from "@/components/Mind";
import { Scoreboard } from "@/components/Scoreboard";
import { Notice, Panel } from "@/components/ui";
import { api, type Evaluation, type Horizon, type MoveRecord, type Performance } from "@/lib/api";
import { sessionDate } from "@/lib/format";
import { HORIZON, HORIZONS, asHorizon, horizonOf, modelName } from "@/lib/models";

export const metadata: Metadata = { title: "Track record" };

const WINDOWS = [7, 30, 90, 365];
const p = (v: number | null | undefined, d = 1) => (v == null ? "—" : `${(v * 100).toFixed(d)}%`);

export default function AccuracyPage({ searchParams }: PageProps<"/accuracy">) {
  return (
    <div className="mx-auto max-w-4xl space-y-10 pb-10 pt-4">
      <div>
        <Titled title="How good are our forecasts?" as="h2" className="text-3xl font-semibold leading-tight tracking-tight sm:text-4xl" />
      </div>
      <MindSays>
        <p>
          This is my report card. Every guess I make is saved before the day starts, so I can&apos;t change it later. After the day ends,
          I check whether I was right.
        </p>
        <p className="text-sm text-muted">
          The number to watch is whether I beat a &ldquo;simple guess&rdquo;: always saying the price goes up. If I don&apos;t, my guesses are no better than that.
        </p>
      </MindSays>
      <Suspense fallback={<p className="text-muted">Loading…</p>}>
        <Tracker searchParams={searchParams} />
      </Suspense>
    </div>
  );
}

// near 50% a decimal shows which way it leans ("50.4% up", not "50% up" beside "50% down")
const pctSaid = (v: number) => `${(v * 100).toFixed(Math.round(v * 100) === 50 ? 1 : 0)}%`;
const of100 = (v: number | null | undefined) => (v == null ? "—" : `${Math.round(v * 1000) / 10} of 100`);

async function Tracker({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  const sp = await searchParams;
  const h = asHorizon(sp.h);
  const raw = Number(sp.window);
  const window = WINDOWS.includes(raw) ? raw : 30;
  const link = (q: { h?: Horizon; w?: number }) => `/accuracy?h=${q.h ?? h}&window=${q.w ?? window}`;
  const res = await api<Performance>(`/api/v1/forecasts/performance?window=${window}&horizon=${h}`);
  if (!res.ok) return <Notice>{res.error}</Notice>;
  const { primary, recent, recent_model } = res.data;
  const current = primary.slice(primary.lastIndexOf("-"));  // "-v4": older versions' records stay in the database, not here
  const only = <T,>(r: Record<string, T>) => Object.fromEntries(Object.entries(r).filter(([v]) => horizonOf(v) === h && v.endsWith(current)));
  const live = only(res.data.live), backtest = only(res.data.backtest);
  const bt = backtest[primary];
  const o = bt?.overall;
  // until the shown model has checked days, show the newest older model's real record, labelled
  const liveModel = live[primary] ? primary : recent_model && res.data.live[recent_model] ? recent_model : null;
  const lv = liveModel ? res.data.live[liveModel]?.overall : undefined;
  const older = (v: string | null) => v && v !== primary ? ` (the previous version, ${v.slice(v.lastIndexOf("-") + 1)}, until today's model has checked days)` : "";
  const name = modelName(primary);

  return (
    <div className="space-y-10">
      <Scoreboard overall={o} edge={!!bt?.verdict.reliable} moves={res.data.move_record} />
      <SureRecordPanel r={res.data.move_record} calibration={Object.entries(res.data.backtest).find(([v]) => v === `lightgbm-mv${current}`)?.[1].calibration} />
      <nav className="flex w-fit rounded-xl border border-line bg-panel p-0.5 text-sm" aria-label="Prediction type">
        {HORIZONS.map((k) => (
          <Link key={k} href={link({ h: k })} aria-current={k === h ? "page" : undefined}
            className={`rounded px-3 py-1.5 ${k === h ? "bg-accent/15 text-accent" : "text-muted hover:text-ink"}`}>
            {HORIZON[k].short}
          </Link>
        ))}
      </nav>
      <h2 className="text-lg font-semibold">Up or down</h2>
      {o ? (
        <div className={`rounded-lg border px-4 py-3 ${bt.verdict.reliable ? "border-up/40 bg-up/10" : "border-accent/40 bg-accent/10"}`}>
          <p className="font-semibold">
            {bt.verdict.reliable ? "Verdict: a small but real edge over a simple guess" : "Verdict: no better than a simple guess yet"}
          </p>
          <p className="mt-1">
            Tested on past prices from {sessionDate(bt.first_test_date).slice(-11)} to {sessionDate(bt.last_test_date).slice(-11)}, our best
            forecast was right {of100(o.accuracy)} times. Simply guessing the more common direction was right {of100(o.naive_accuracy)} times.{" "}
            {bt.verdict.reliable
              ? "That gap is bigger than luck would explain, but it is small: treat a forecast as a slight tilt, never a sure thing."
              : "Predicting tomorrow is very hard: don't base any decision on these up-or-down forecasts."}
          </p>
        </div>
      ) : (
        <Notice kind="info">No test results yet: they appear after the first backtest runs.</Notice>
      )}

      {bt?.by_year && <Years model={bt.by_year} base={Object.entries(backtest).find(([v]) => v.startsWith("base_rate"))?.[1].by_year} name={name} />}

      <Panel title="How it works">
        <ol className="grid gap-3 p-3 sm:grid-cols-3">
          {[
            ["1. Before the next day", "After each close we save a forecast for every stock, e.g. \"AAPL: 54% chance of closing higher\". It can't be changed later."],
            ["2. After that day closes", "We look at what really happened: did the price close higher or not?"],
            ["3. Keep score", "Above 50% counts as saying \"up\". Each forecast is marked right or wrong, and we compare the total with a simple guess."],
          ].map(([t, d]) => (
            <li key={t} className="rounded-md border border-line px-3 py-2">
              <p className="font-medium">{t}</p>
              <p className="text-sm text-muted">{d}</p>
            </li>
          ))}
        </ol>
      </Panel>

      <Panel
        title={`Real forecasts so far · last ${window} days`}
        right={
          <nav className="flex gap-1" aria-label="Window">
            {WINDOWS.map((w) => (
              <Link key={w} href={link({ w })} aria-current={w === window ? "page" : undefined}
                className={`rounded px-2 py-0.5 text-xs ${w === window ? "bg-raised text-ink" : "text-muted hover:text-ink"}`}>
                {w}d
              </Link>
            ))}
          </nav>
        }
      >
        {!lv ? (
          <p className="px-3 py-4 text-muted">
            Nothing checked yet for this model: it was released after the last US trading day. Its first predictions are checked
            after the next US close (2:45 AM Nepal time; 1:45 AM in US summer), then every trading day.
          </p>
        ) : (
          <div className="space-y-2 px-3 py-3">
            {older(liveModel) && <p className="text-sm text-accent">Showing the {modelName(liveModel!)}{older(liveModel)}.</p>}
            <p>
              Right <strong>{of100(lv.accuracy)}</strong> times, against <strong>{of100(lv.naive_accuracy)}</strong> for a simple guess,
              over {lv.n.toLocaleString()} checked forecasts.
            </p>
            <p className="text-sm text-muted">
              {lv.up_rate < 0.5
                ? `Prices fell more often than they rose in this period (${Math.round(lv.up_rate * 100)} of 100 closes were higher), while the forecasts usually lean "up", so they look worse here than in the long test.`
                : `Prices rose on ${Math.round(lv.up_rate * 100)} of 100 closes in this period.`}{" "}
              A few weeks is too short to judge: the long test above is the fairer measure.
            </p>
            <Days rows={res.data.live[liveModel!].by_day ?? []} />
          </div>
        )}
      </Panel>

      <Panel title="Recent forecasts, checked">
        {recent.length === 0 ? (
          <p className="px-3 py-4 text-muted">None checked yet. The first ones appear here after the next US close.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="text-xs text-muted">
                <tr className="border-b border-line">
                  {["Day", "Stock", "We said", "What happened", "Result"].map((h, i) => (
                    <th key={h} scope="col" className={`px-3 py-2 font-normal ${i > 1 ? "text-right" : "text-left"}`}>{h}</th>
                  ))}
                </tr>
              </thead>
              <tbody className="num">
                {recent.map((r) => (
                  <tr key={`${r.symbol}-${r.target_session}`} className="border-b border-line/60 last:border-0">
                    <td className="px-3 py-1.5">{sessionDate(r.target_session).replace(/ \d{4}$/, "")}</td>
                    <td className="px-3 py-1.5"><Link href={`/stock/${r.symbol}`} className="text-accent hover:underline">{r.symbol}</Link></td>
                    <td className="px-3 py-1.5 text-right">{Math.abs(r.p_up - 0.5) < 0.0005 ? `coin flip, ${r.said}` : `${pctSaid(r.said === "up" ? r.p_up : 1 - r.p_up)} ${r.said}`}</td>
                    <td className={`px-3 py-1.5 text-right ${r.went_up ? "text-up" : "text-down"}`}>{r.actual_return_pct > 0 ? "+" : ""}{r.actual_return_pct.toFixed(Math.abs(r.actual_return_pct) < 0.1 ? 2 : 1)}%</td>
                    <td className={`px-3 py-1.5 text-right ${r.right ? "text-up" : "text-down"}`}>{r.right ? "right" : "wrong"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="border-t border-line px-3 py-2 text-xs text-muted">
              The latest checked day, biggest moves first, from the {recent_model ? modelName(recent_model) : name}{older(recent_model)}.
            </p>
          </div>
        )}
      </Panel>

      <details className="rounded-lg border border-line">
        <summary className="cursor-pointer px-3 py-2 text-sm text-muted hover:text-ink">Expert details: every model, scores and breakdowns</summary>
        <div className="space-y-4 p-3">
          {Object.keys(live).length > 0 && <Panel title={`Live forecasts · last ${window} days`}><MetricsTable rows={live} /></Panel>}
          {Object.keys(backtest).length > 0 && (
            <Panel title="Walk-forward backtest (out-of-sample)">
              <MetricsTable rows={backtest} />
              <p className="border-t border-line px-3 py-2 text-xs text-muted">
                Tested {sessionDate(bt?.first_test_date ?? "")} – {sessionDate(bt?.last_test_date ?? "")} on {bt?.symbols.length} stocks ·
                retrained every {bt?.config.refit_every_sessions} sessions on the 5 years before ({bt?.config.window}) · target: {bt?.config.target}
              </p>
            </Panel>
          )}
          {Object.entries(backtest).map(([version, b]) => (
            <Panel key={version} title={`${modelName(version)}: details`}>
              <div className="grid gap-4 p-3 sm:grid-cols-2 xl:grid-cols-4">
                <Breakdown title="Calibration (forecast vs what happened)"
                  rows={(b.calibration ?? []).map((c) => [`${p(c.mean_forecast)} forecast`, `${p(c.observed_up_rate)} went up`, `n=${c.n}`])} />
                <Breakdown title="By market condition"
                  rows={Object.values(b.by_regime ?? {}).flatMap((g) => Object.entries(g).map(([k, v]) => [k, `${p(v.accuracy)} accuracy`, `n=${v.n}`]))} />
                <Breakdown title="By stock"
                  rows={Object.entries(b.by_symbol ?? {}).sort((x, y) => y[1].accuracy - x[1].accuracy).filter((_, i, a) => i < 8 || i >= a.length - 8)
                    .map(([k, v]) => [k, `${p(v.accuracy)} accuracy`, `n=${v.n}`])} />
                <Breakdown title="By industry"
                  rows={Object.entries(b.by_sector ?? {}).map(([k, v]) => [k, `${p(v.accuracy)} accuracy`, `n=${v.n}`])} />
              </div>
            </Panel>
          ))}
        </div>
      </details>
      <p className="text-xs text-muted">{res.data.disclaimer}</p>
    </div>
  );
}

/** Our best-tested forecast: calm or wild days, counted only when the model was confident. */
function SureRecordPanel({ r, calibration = [] }: { r: MoveRecord; calibration?: Evaluation["calibration"] }) {
  const b = r.backtest;
  if (!b) return null;
  return (
    <Panel title="Calm or wild days">
      <div className="grid gap-3 p-3 sm:grid-cols-3">
        <Score title="Right when confident" value={of100(b.right)} note={`${b.n.toLocaleString()} past calls; a coin flip gets 50`} />
        <Score title="A rule of thumb was right" value={of100(b.simple_right)} note={'same calls, just guessing "wild if lately bumpy"'} />
        <Score title="How often it is confident" value={of100(b.n / b.of)} note="of all forecasts; the rest are close to 50/50" />
      </div>
      <p className="px-3 pb-3 text-sm text-muted">
        A wild day is a bigger open-to-close move than usual for that stock, up or down. Wild calls were right {of100(b.wild.right)}, calm
        calls {of100(b.calm.right)}. It says how big the move may be, not which way.{" "}
        {r.live ? <>Real days so far: right {of100(r.live.right)} over {r.live.n.toLocaleString()} confident calls.</> : "No real day has been checked yet."}
        {r.at_open && <>{" "}Asked again just after the open, when the opening jumps are known, confident calls were right {of100(r.at_open.right)}{" "}
          ({r.at_open.n.toLocaleString()} calls{r.at_open_live ? `; real days: ${of100(r.at_open_live.right)}` : ""}).</>}
      </p>
      {calibration.length > 0 && (
        <div className="border-t border-line p-3">
          <h3 className="font-medium">Can you trust the percentages?</h3>
          <p className="text-sm text-muted">We sorted every past forecast into five equal groups. If the two numbers are close, the chance means what it says.</p>
          <ul className="mt-3 space-y-2 text-sm">
            {calibration.map((c) => (
              <li key={c.mean_forecast} className="grid grid-cols-[5.5rem_1fr_6.5rem] items-center gap-3 text-xs sm:grid-cols-[8.5rem_1fr_8.5rem] sm:text-sm">
                <span className="num text-muted">we said {p(c.mean_forecast, 0)}</span>
                <span className="relative h-2 rounded-full bg-raised" aria-hidden>
                  <span className="absolute h-full rounded-full bg-accent/60" style={{ width: `${c.observed_up_rate * 100}%` }} />
                  <span className="absolute -top-1 h-4 w-0.5 bg-ink" style={{ left: `${c.mean_forecast * 100}%` }} />
                </span>
                <span className="num text-right">{p(c.observed_up_rate, 0)} were wild</span>
              </li>
            ))}
          </ul>
        </div>
      )}
      <details className="border-t border-line">
        <summary className="cursor-pointer select-none px-3 py-2 text-sm text-accent hover:underline">Year by year</summary>
        <ul className="num grid grid-cols-2 gap-x-6 gap-y-1 px-3 pb-3 text-sm sm:grid-cols-4">
          {Object.entries(b.by_year).map(([y, v]) => <li key={y} className="flex justify-between"><span className="text-muted">{y}</span><span title={`${v.n} calls`}>{p(v.right)}</span></li>)}
        </ul>
      </details>
    </Panel>
  );
}

/** One line per checked day, good or bad. */
function Days({ rows }: { rows: NonNullable<Evaluation["by_day"]> }) {
  return (
    <div className="overflow-x-auto pt-2">
      <table className="w-full text-sm">
        <thead className="text-xs text-muted">
          <tr className="border-b border-line">
            {["Day", "Price stayed in our range", "Up or down right", "Stocks that rose"].map((t, i) => (
              <th key={t} scope="col" className={`px-2 py-2 font-normal ${i ? "text-right" : "text-left"}`}>{t}</th>
            ))}
          </tr>
        </thead>
        <tbody className="num">
          {rows.map((d) => (
            <tr key={d.date} className="border-b border-line/60 last:border-0">
              <td className="whitespace-nowrap px-2 py-1.5">{sessionDate(d.date).replace(/ \d{4}$/, "")}</td>
              <td className="px-2 py-1.5 text-right">{p(d.in_range / d.n, 0)}</td>
              <td className="px-2 py-1.5 text-right">{p(d.right / d.n, 0)}</td>
              <td className="px-2 py-1.5 text-right text-muted">{p(d.up / d.n, 0)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

const HARD: Record<string, string> = { "2020": "COVID crash", "2022": "bear market", "2008": "financial crisis", "2018": "late-year sell-off" };

/** The past test one year at a time, so bad years (2020's crash, 2022's bear market) can't hide inside the average. */
function Years({ model, base, name }: { model: NonNullable<Evaluation["by_year"]>; base?: Evaluation["by_year"]; name: string }) {
  const years = Object.keys(model).sort();
  return (
    <Panel title="Year by year, in the past test">
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="text-xs text-muted">
            <tr className="border-b border-line">
              {["Year", name, "Simple guess", "Difference", "Forecasts"].map((t, i) => (
                <th key={t} scope="col" className={`px-3 py-2 font-normal ${i ? "text-right" : "text-left"}`}>{t}</th>
              ))}
            </tr>
          </thead>
          <tbody className="num">
            {years.map((y) => {
              const m = model[y], b = base?.[y];
              const d = b ? (m.accuracy - b.accuracy) * 100 : null;
              return (
                <tr key={y} className={`border-b border-line/60 last:border-0 ${HARD[y] ? "bg-down/5" : ""}`}>
                  <td className="px-3 py-1.5">{y}{HARD[y] && <span className="ml-2 text-xs text-muted">{HARD[y]}</span>}</td>
                  <td className="px-3 py-1.5 text-right">{p(m.accuracy)}</td>
                  <td className="px-3 py-1.5 text-right">{p(b?.accuracy)}</td>
                  <td className={`px-3 py-1.5 text-right ${d == null ? "" : d > 0 ? "text-up" : "text-down"}`}>{d == null ? "—" : `${d > 0 ? "+" : ""}${d.toFixed(1)} pts`}</td>
                  <td className="px-3 py-1.5 text-right text-muted">{m.n.toLocaleString()}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <p className="border-t border-line px-3 py-2 text-xs text-muted">
        Each year was predicted by a model that learned only from the 5 years before it. A model that only works in calm years shows it here.
      </p>
    </Panel>
  );
}

function Score({ title, value, note }: { title: string; value: string; note: string }) {
  return (
    <div className="rounded-lg border border-line bg-panel px-4 py-3">
      <Titled title={title} as="h3" className="text-xs text-muted" />
      <p className="num mt-1 text-2xl font-semibold">{value}</p>
      <p className="text-xs text-muted">{note}</p>
    </div>
  );
}

function MetricsTable({ rows }: { rows: Record<string, Evaluation> }) {
  const heads = ["Model", "Forecasts", "Accuracy", "Always-guess baseline", "Brier", "Brier skill vs base rate", "90% range hit", "Verdict"];
  return (
    <div className="overflow-x-auto">
      <table className="w-full">
        <thead className="text-xs text-muted">
          <tr className="border-b border-line">
            {heads.map((h, i) => <th key={h} scope="col" className={`px-3 py-2 font-normal ${i ? "text-right" : "text-left"}`}>{h}</th>)}
          </tr>
        </thead>
        <tbody className="num">
          {Object.entries(rows).map(([version, e]) => {
            const o = e.overall;
            return (
              <tr key={version} className="border-b border-line/60 last:border-0">
                <td className="px-3 py-1.5">{modelName(version)}</td>
                <td className="px-3 py-1.5 text-right">{o?.n.toLocaleString() ?? "—"}</td>
                <td className="px-3 py-1.5 text-right">{o ? `${p(o.accuracy)} ±${p(o.accuracy_ci95)}` : "—"}</td>
                <td className="px-3 py-1.5 text-right">{p(o?.naive_accuracy)}</td>
                <td className="px-3 py-1.5 text-right">{o ? o.brier.toFixed(4) : "—"}</td>
                <td className="px-3 py-1.5 text-right">{o?.brier_skill_vs_base_rate != null ? o.brier_skill_vs_base_rate.toFixed(4) : "—"}</td>
                <td className="px-3 py-1.5 text-right">{p(o?.range_coverage_90)}</td>
                <td className={`px-3 py-1.5 text-right ${e.verdict.reliable ? "text-up" : "text-muted"}`} title={e.verdict.reason}>
                  {e.verdict.reliable ? "beats baseline" : "no edge"}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <p className="px-3 py-2 text-xs text-muted">
        Brier score: average squared error of the probability (lower is better; 0.25 = always saying 50%). Skill above 0
        means better than the base rate. Hover a verdict for the reason.
      </p>
    </div>
  );
}

function Breakdown({ title, rows }: { title: string; rows: string[][] }) {
  return (
    <div>
      <h3 className="mb-1 text-xs text-muted">{title}</h3>
      {rows.length === 0 ? <p className="text-xs text-muted">Not enough data</p> : (
        <ul className="num space-y-0.5 text-xs">
          {rows.map((r) => <li key={r.join()} className="flex justify-between gap-3 whitespace-nowrap"><span>{r[0]}</span><span>{r[1]}</span><span className="text-muted">{r[2]}</span></li>)}
        </ul>
      )}
    </div>
  );
}
