import Link from "next/link";
import { Suspense } from "react";
import { Notice, Panel } from "@/components/ui";
import { api, type FactorBoard, type FactorStatus, type FactorTest, type Horizon } from "@/lib/api";
import { sessionDate } from "@/lib/format";
import { HORIZON, modelName, share } from "@/lib/models";

export const metadata = { title: "What moves a stock: our factors" };

const STATUS: Record<FactorStatus, [string, string, string]> = {
  in_model: ["In the model", "The model uses this every night.", "border-up/40 bg-up/10 text-up"],
  no_history: ["Collected, not testable yet", "We gather this data, but not enough past years of it to test fairly.", "border-accent/40 bg-accent/10 text-accent"],
  can_add: ["Can be added", "Free data exists. Not added yet.", "border-line bg-raised text-ink"],
  cannot: ["Can't measure honestly", "No free, testable source.", "border-line text-muted"],
};
const ORDER: FactorStatus[] = ["in_model", "no_history", "can_add", "cannot"];

export default function FactorsPage() {
  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">What moves a stock, and what our model uses</h1>
        <p className="max-w-3xl text-sm text-muted">
          These are 25 common reasons a share price goes up or down. For each one: whether the model uses it, what exactly it measures,
          and whether it made predictions better when we tested it on past years. Adding a factor only counts if the test says it helped.
        </p>
      </div>
      <Suspense fallback={<p className="text-muted">Loading…</p>}>
        <Board />
      </Suspense>
    </div>
  );
}

async function Board() {
  const res = await api<FactorBoard>("/api/v1/factors");
  if (!res.ok) return <Notice>{res.error}</Notice>;
  const { factors, study } = res.data;
  const count = (s: FactorStatus) => factors.filter((f) => f.status === s).length;
  const shown = ORDER.filter((s) => count(s) > 0);

  return (
    <>
      <div className={`grid gap-3 ${shown.length === 4 ? "sm:grid-cols-4" : "sm:grid-cols-3"}`}>
        {shown.map((s) => (
          <div key={s} className="rounded-md border border-line bg-panel p-3">
            <p className="num text-2xl font-semibold">{count(s)}</p>
            <p className="text-sm">{STATUS[s][0]}</p>
            <p className="text-xs text-muted">{STATUS[s][1]}</p>
          </div>
        ))}
      </div>

      <Panel title="How we test a factor">
        <div className="space-y-1.5 p-3 text-sm">
          <p>We run the model over past years twice: once with every factor, once with one factor taken out. Every prediction is made only from data that was known on that day.</p>
          <p>If taking it out makes the predictions worse by more than luck would explain, the factor <span className="text-up">helped</span>. If they get better, it <span className="text-down">hurt</span>. Otherwise: <span className="text-muted">no clear effect</span>.</p>
          {study ? (
            <p className="text-muted">
              Last test: {sessionDate(study.first_date)} to {sessionDate(study.last_date)}, {study.symbols} stocks, model {modelName(study.model)}.
              With every factor it was right {share(study.horizons.oc.all.accuracy)} (open → close) and {share(study.horizons["1d"].all.accuracy)} (close → next close).
            </p>
          ) : (
            <Notice kind="info">The factor test hasn&apos;t been run yet. Results appear here once it has.</Notice>
          )}
        </div>
      </Panel>

      {shown.map((s) => (
        <Panel key={s} title={`${STATUS[s][0]} · ${count(s)}`}>
          <ul className="divide-y divide-line/60">
            {factors.filter((f) => f.status === s).map((f) => (
              <li key={f.name} className="grid gap-2 px-3 py-3 md:grid-cols-[16rem_1fr_14rem]">
                <div>
                  <p className="font-medium">{f.name}</p>
                  <span className={`mt-1 inline-block rounded border px-1.5 text-[11px] ${STATUS[s][2]}`}>{STATUS[s][0]}</span>
                </div>
                <div className="text-sm">
                  <p className="text-muted">{f.how}</p>
                  {f.inputs.length > 0 && (
                    <p className="mt-1 text-xs"><span className="text-muted">Measured as: </span>{f.inputs.map((i) => i.label).join(" · ")}</p>
                  )}
                </div>
                <div className="space-y-1 text-xs">
                  {(["oc", "1d"] as Horizon[]).map((h) => f.tested[h] && <Result key={h} h={h} t={f.tested[h]!} />)}
                  {s === "in_model" && !Object.keys(f.tested).length && <p className="text-muted">Not tested yet</p>}
                </div>
              </li>
            ))}
          </ul>
        </Panel>
      ))}
      <p className="text-xs text-muted">
        Want to see the factors on one stock? Open any stock from <Link href="/" className="text-accent hover:underline">today&apos;s predictions</Link>: it lists every input with its value and which way it pushed.
      </p>
    </>
  );
}

function Result({ h, t }: { h: Horizon; t: FactorTest }) {
  const tone = t.result === "helped" ? "text-up" : t.result === "hurt" ? "text-down" : "text-muted";
  return (
    <p>
      <span className="text-muted">{HORIZON[h].short}: </span>
      <span className={tone}>{t.result}</span>
      <span className="text-muted"> ({t.accuracy_gain_pts >= 0 ? "+" : ""}{t.accuracy_gain_pts.toFixed(2)} pts right)</span>
    </p>
  );
}
