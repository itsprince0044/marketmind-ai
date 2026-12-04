import type { Metadata } from "next";
import Link from "next/link";
import { Suspense } from "react";
import { Notice, Panel } from "@/components/ui";
import { api, type Evaluation, type Performance } from "@/lib/api";
import { sessionDate } from "@/lib/format";
import { MARKETS, marketOf, marketQuery, withMarket } from "@/lib/market";

export const metadata: Metadata = { title: "Forecast accuracy" };

const WINDOWS = [7, 30, 90, 365];
const p = (v: number | null | undefined, d = 1) => (v == null ? "—" : `${(v * 100).toFixed(d)}%`);

export default function AccuracyPage({ searchParams }: PageProps<"/accuracy">) {
  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-xl font-semibold">Forecast accuracy</h1>
        <p className="text-muted">
          Every forecast is stored before its session opens and scored after it closes. Backtest results are
          out-of-sample (walk-forward). Training-set performance is never shown.
        </p>
      </div>
      <Suspense fallback={<p className="text-muted">Loading…</p>}>
        <Tracker searchParams={searchParams} />
      </Suspense>
    </div>
  );
}

async function Tracker({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  const sp = await searchParams;
  const market = marketOf(sp);
  const raw = Number(sp.window);
  const window = WINDOWS.includes(raw) ? raw : 30;
  const res = await api<Performance>(`/api/v1/forecasts/performance?window=${window}${marketQuery(market)}`);
  if (!res.ok) return <Notice>{res.error}</Notice>;
  const { live, backtest } = res.data;

  return (
    <div className="space-y-4">
      <Panel
        title={`Live forecasts · ${MARKETS[market]}`}
        right={
          <nav className="flex gap-1" aria-label="Window">
            {WINDOWS.map((w) => (
              <Link key={w} href={withMarket(`/accuracy?window=${w}`, market)} aria-current={w === window ? "page" : undefined}
                className={`rounded px-2 py-0.5 text-xs ${w === window ? "bg-raised text-ink" : "text-muted hover:text-ink"}`}>
                {w}d
              </Link>
            ))}
          </nav>
        }
      >
        {Object.keys(live).length === 0 ? (
          <p className="px-3 py-4 text-muted">
            No scored live forecasts in the last {window} days. Forecasts are graded after their session closes
            (<code>python -m app.forecast score</code>), so a track record builds up day by day.
          </p>
        ) : (
          <MetricsTable rows={live} />
        )}
      </Panel>

      <Panel title="Walk-forward backtest (out-of-sample)">
        {Object.keys(backtest).length === 0 ? (
          <p className="px-3 py-4 text-muted">No backtest yet. Run <code>python -m app.forecast backtest{market !== "US" && ` --market ${market}`}</code>.</p>
        ) : (
          <>
            <MetricsTable rows={backtest} />
            {(() => {
              const any = Object.values(backtest)[0];
              return (
                <p className="border-t border-line px-3 py-2 text-xs text-muted">
                  Tested {sessionDate(any.first_test_date)} – {sessionDate(any.last_test_date)} on {any.symbols.join(", ")} ·
                  retrained every {any.config.refit_every_sessions} sessions on all earlier data ({any.config.window} window) ·
                  first {any.config.min_train_sessions} sessions used only for training · target: {any.config.target}
                </p>
              );
            })()}
          </>
        )}
      </Panel>

      {Object.keys(backtest).length > 0 && (
        <div className="space-y-4">
          {Object.entries(backtest).map(([version, b]) => (
            <Panel key={version} title={`${version}: details`}>
              <div className="grid gap-4 p-3 sm:grid-cols-2 xl:grid-cols-4">
                <Breakdown title="Calibration (forecast vs what happened)"
                  rows={(b.calibration ?? []).map((c) => [`${p(c.mean_forecast)} forecast`, `${p(c.observed_up_rate)} went up`, `n=${c.n}`])} />
                <Breakdown title="By market condition"
                  rows={Object.values(b.by_regime ?? {}).flatMap((g) => Object.entries(g).map(([k, v]) => [k, `${p(v.accuracy)} accuracy`, `n=${v.n}`]))} />
                <Breakdown title="By stock"
                  rows={Object.entries(b.by_symbol ?? {}).map(([k, v]) => [k, `${p(v.accuracy)} accuracy`, `n=${v.n}`])} />
                <Breakdown title="By industry"
                  rows={Object.entries(b.by_sector ?? {}).map(([k, v]) => [k, `${p(v.accuracy)} accuracy`, `n=${v.n}`])} />
              </div>
            </Panel>
          ))}
        </div>
      )}
      <p className="text-xs text-muted">{res.data.disclaimer}</p>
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
                <td className="px-3 py-1.5">{version}</td>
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
