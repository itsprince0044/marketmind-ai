import type { Metadata } from "next";
import Link from "next/link";
import { Suspense } from "react";
import { Titled } from "@/components/Hint";
import { MindSays } from "@/components/Mind";
import { Notice, Panel } from "@/components/ui";
import { api, type Evaluation, type Horizon, type Performance } from "@/lib/api";
import { sessionDate } from "@/lib/format";
import { HORIZON, horizonOf, modelName } from "@/lib/models";

export const metadata: Metadata = { title: "Track record" };

const WINDOWS = [7, 30, 90, 365];
const p = (v: number | null | undefined, d = 1) => (v == null ? "—" : `${(v * 100).toFixed(d)}%`);

export default function AccuracyPage({ searchParams }: PageProps<"/accuracy">) {
  return (
    <div className="space-y-4">
      <div>
        <Titled title="How good are our forecasts?" as="h2" className="text-xl font-semibold" />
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
  const h: Horizon = sp.h === "1d" ? "1d" : "oc";
  const raw = Number(sp.window);
  const window = WINDOWS.includes(raw) ? raw : 30;
  const link = (q: { h?: Horizon; w?: number }) => `/accuracy?h=${q.h ?? h}&window=${q.w ?? window}`;
  const res = await api<Performance>(`/api/v1/forecasts/performance?window=${window}&horizon=${h}`);
  if (!res.ok) return <Notice>{res.error}</Notice>;
  const { primary, recent } = res.data;
  const only = <T,>(r: Record<string, T>) => Object.fromEntries(Object.entries(r).filter(([v]) => horizonOf(v) === h && !v.endsWith("-v1")));
  const live = only(res.data.live), backtest = only(res.data.backtest);
  const bt = backtest[primary];
  const o = bt?.overall;
  const lv = live[primary]?.overall;
  const name = modelName(primary);

  return (
    <div className="space-y-4">
      <nav className="flex w-fit rounded-md border border-line bg-panel p-0.5 text-sm" aria-label="Prediction type">
        {(["oc", "1d"] as Horizon[]).map((k) => (
          <Link key={k} href={link({ h: k })} aria-current={k === h ? "page" : undefined}
            className={`rounded px-3 py-1.5 ${k === h ? "bg-accent/15 text-accent" : "text-muted hover:text-ink"}`}>
            {HORIZON[k].short}
          </Link>
        ))}
      </nav>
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

      {o && (
        <div className="grid gap-3 sm:grid-cols-3">
          <Score title="Our forecast was right" value={of100(o.accuracy)} note={`past test, ${o.n.toLocaleString()} forecasts`} />
          <Score title="A simple guess was right" value={of100(o.naive_accuracy)} note={`always "${o.up_rate >= 0.5 ? "up" : "down"}", the more common outcome`} />
          <Score title="The price range held" value={of100(o.range_coverage_90)} note="we promise about 90" />
        </div>
      )}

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
          <p className="px-3 py-4 text-muted">No forecasts have been checked in the last {window} days yet. The record builds up day by day.</p>
        ) : (
          <div className="space-y-2 px-3 py-3">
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
          </div>
        )}
      </Panel>

      <Panel title="Recent forecasts, checked">
        {recent.length === 0 ? (
          <p className="px-3 py-4 text-muted">None checked yet.</p>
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
            <p className="border-t border-line px-3 py-2 text-xs text-muted">The latest checked day, biggest moves first, from the {name}: the model with the best long-test record.</p>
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
                retrained every {bt?.config.refit_every_sessions} sessions on all earlier data ({bt?.config.window} window) ·
                first {bt?.config.min_train_sessions} sessions used only for training · target: {bt?.config.target}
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
