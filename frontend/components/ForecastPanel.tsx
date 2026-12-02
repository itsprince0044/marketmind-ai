import Link from "next/link";
import { Notice, Panel } from "@/components/ui";
import type { Factor, Forecast, StockForecast } from "@/lib/api";
import { exchangeTime, num, pct, sessionDate } from "@/lib/format";
import { withMarket, type MarketCode } from "@/lib/market";

const pctOf = (v: number, d = 1) => `${(v * 100).toFixed(d)}%`;

export function ForecastPanel({ data, market = "US" }: { data: StockForecast; market?: MarketCode }) {
  const primary = data.forecasts.find((f) => f.is_primary) ?? data.forecasts[0];
  const bt = data.backtest[data.primary_model];
  const hasFactors = (f: Forecast) => f.positive_factors.length + f.negative_factors.length > 0;
  const explained = primary && (hasFactors(primary) ? primary : data.forecasts.find(hasFactors));
  const anyReliable = Object.values(data.backtest).some((b) => b.verdict.reliable);

  return (
    <Panel title="Next-session outlook" right={<Link href={withMarket("/accuracy", market)} className="text-xs text-muted hover:text-ink">Accuracy tracker →</Link>}>
      <div className="space-y-3 p-3">
        {!anyReliable && (
          <Notice kind="warn">
            {Object.keys(data.backtest).length
              ? "No model beats the simple base rate out-of-sample. Read these probabilities as close to a coin flip."
              : "No backtest has been run yet, so these models have no verified track record."}
          </Notice>
        )}

        {!primary ? (
          <p className="text-muted">
            No forecast recorded for {data.symbol}. Forecasts are made after the close with{" "}
            <code>python -m app.forecast predict{market !== "US" && ` --market ${market}`}</code>, before the next session opens.
          </p>
        ) : (
          <div className="grid gap-4 md:grid-cols-[1fr_1fr]">
            <div className="space-y-3">
              <div className="text-xs text-muted">
                For {sessionDate(primary.target_session)} · made {exchangeTime(primary.made_at, data.exchange_timezone)} from
                data to {sessionDate(primary.as_of_session)} · model {primary.model_version}
              </div>
              <ProbabilityBar pUp={primary.p_up} />
              <dl className="grid grid-cols-2 gap-2">
                <div>
                  <dt className="text-xs text-muted">Leaning</dt>
                  <dd className={primary.direction === "up" ? "text-up" : "text-down"}>
                    {primary.direction === "up" ? "Up" : "Down"}, by {num(Math.abs(primary.p_up - 0.5) * 100, 1)} pts over 50%
                  </dd>
                </div>
                <div>
                  <dt className="text-xs text-muted">90% range for the close</dt>
                  <dd className="num">{num(primary.range_90.low)} – {num(primary.range_90.high)}</dd>
                </div>
              </dl>
              {primary.outcome && (
                <Notice kind="info">
                  Outcome: closed at <span className="num">{num(primary.outcome.actual_close)}</span> (
                  {pct(primary.outcome.actual_return_pct)}), {primary.outcome.went_up === (primary.direction === "up") ? "lean was right" : "lean was wrong"}.
                </Notice>
              )}
              <p className="text-xs text-muted">{data.upcoming_events_note}</p>
            </div>

            {explained ? (
              <div className="space-y-2 text-xs">
                {explained !== primary && (
                  <p className="text-muted">
                    {primary.model_version} uses no indicators (it forecasts the historical share of up sessions).
                    Factors below are from {explained.model_version}, P(up) {pctOf(explained.p_up)}.
                  </p>
                )}
                <div className="grid grid-cols-2 gap-3">
                  <Factors title="Pushing towards up" items={explained.positive_factors} tone="text-up" />
                  <Factors title="Pushing towards down" items={explained.negative_factors} tone="text-down" />
                </div>
              </div>
            ) : (
              <p className="text-xs text-muted">No model with indicator factors has a forecast for this session.</p>
            )}
          </div>
        )}

        <div className="overflow-x-auto">
          <table className="w-full text-xs">
            <caption className="pb-1 text-left text-muted">
              Out-of-sample track record (walk-forward backtest{bt ? `, ${sessionDate(bt.first_test_date)} – ${sessionDate(bt.last_test_date)}` : ""})
            </caption>
            <thead className="text-muted">
              <tr className="border-b border-line">
                {["Model", "P(up) now", "Accuracy", "Always-guess baseline", "Brier skill", "This stock", "Verdict"].map((h, i) => (
                  <th key={h} scope="col" className={`py-1.5 pr-3 font-normal ${i ? "text-right" : "text-left"}`}>{h}</th>
                ))}
              </tr>
            </thead>
            <tbody className="num">
              {Object.entries(data.backtest).map(([version, b]) => {
                const f = data.forecasts.find((x) => x.model_version === version);
                return (
                  <tr key={version} className="border-b border-line/60 last:border-0">
                    <td className="py-1.5 pr-3">{version}{version === data.primary_model && <span className="ml-1 text-accent">primary</span>}</td>
                    <td className="py-1.5 pr-3 text-right">{f ? pctOf(f.p_up) : "—"}</td>
                    <td className="py-1.5 pr-3 text-right">{b.overall ? `${pctOf(b.overall.accuracy)} ±${pctOf(b.overall.accuracy_ci95)}` : "—"}</td>
                    <td className="py-1.5 pr-3 text-right">{b.overall ? pctOf(b.overall.naive_accuracy) : "—"}</td>
                    <td className="py-1.5 pr-3 text-right">{b.overall?.brier_skill_vs_base_rate != null ? b.overall.brier_skill_vs_base_rate.toFixed(4) : "—"}</td>
                    <td className="py-1.5 pr-3 text-right">{b.this_symbol ? `${pctOf(b.this_symbol.accuracy)} (n=${b.this_symbol.n})` : "—"}</td>
                    <td className={`py-1.5 text-right ${b.verdict.reliable ? "text-up" : "text-muted"}`} title={b.verdict.reason}>
                      {b.verdict.reliable ? "beats baseline" : "no edge"}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        <p className="text-xs text-muted">{data.disclaimer}</p>
      </div>
    </Panel>
  );
}

function ProbabilityBar({ pUp }: { pUp: number }) {
  return (
    <div>
      <div className="num mb-1 flex justify-between text-sm">
        <span className="text-up">P(up) {pctOf(pUp)}</span>
        <span className="text-down">P(down) {pctOf(1 - pUp)}</span>
      </div>
      <div className="flex h-2 overflow-hidden rounded" role="img" aria-label={`Probability up ${pctOf(pUp)}`}>
        <div className="bg-up" style={{ width: `${pUp * 100}%` }} />
        <div className="flex-1 bg-down" />
      </div>
      <div className="relative h-2" aria-hidden><div className="absolute left-1/2 h-2 w-px bg-muted" /></div>
    </div>
  );
}

function Factors({ title, items, tone }: { title: string; items: Factor[]; tone: string }) {
  return (
    <div>
      <h3 className="mb-1 text-muted">{title}</h3>
      {items.length === 0 ? (
        <p className="text-muted">None</p>
      ) : (
        <ul className="space-y-1">
          {items.map((f) => (
            <li key={f.feature}>
              <span className={tone}>{f.label}</span>
              <span className="num text-muted"> = {f.value == null ? "n/a" : num(f.value)}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
