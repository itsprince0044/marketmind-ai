import Link from "next/link";
import { Suspense } from "react";
import { MindSays } from "@/components/Mind";
import { Notice, Panel } from "@/components/ui";
import { api, type FactorBoard, type FactorStatus, type FactorTest, type Horizon } from "@/lib/api";
import { sessionDate } from "@/lib/format";
import { HORIZON, HORIZONS, modelName, share } from "@/lib/models";

export const metadata = { title: "What moves a stock: our factors" };

const STATUS: Record<FactorStatus, [string, string, string]> = {
  in_model: ["In the model", "The model uses this every night.", "border-up/40 bg-up/10 text-up"],
  no_history: ["Collected, not testable yet", "We gather this data, but not enough past years of it to test fairly.", "border-accent/40 bg-accent/10 text-accent"],
  can_add: ["Can be added", "Free data exists. Not added yet.", "border-line bg-raised text-ink"],
  removed: ["Tested, taken out", "It made my guesses worse in the test, so I stopped using it.", "border-down/40 bg-down/10 text-down"],
  cannot: ["Can't measure honestly", "No free, testable source.", "border-line text-muted"],
};
const ORDER: FactorStatus[] = ["in_model", "removed", "no_history", "can_add", "cannot"];

export default function FactorsPage() {
  return (
    <div className="mx-auto max-w-4xl space-y-10 pb-10 pt-4">
      <div>
        <h1 className="text-3xl font-semibold leading-tight tracking-tight sm:text-4xl">What moves a stock, and what our model uses</h1>
      </div>
      <MindSays>
        <p>
          People say share prices move because of things like company profits, interest rates or the news. Here are 25 of those reasons,
          and for each one I tell you straight: do I use it, what number do I look at, and did it actually make my guesses better?
        </p>
        <p className="text-sm text-muted">
          I only call a reason useful if my guesses on past years got worse when I left it out, by more than luck would explain.
        </p>
      </MindSays>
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
          <div key={s} className="rounded-xl border border-line bg-panel p-3">
            <p className="num text-2xl font-semibold">{count(s)}</p>
            <p className="text-sm">{STATUS[s][0]}</p>
            <p className="text-xs text-muted">{STATUS[s][1]}</p>
          </div>
        ))}
      </div>

      <Panel title="How we test a factor">
        <div className="space-y-1.5 p-3 text-sm">
          <p>We run the model over past years twice: once with every factor, once with one factor taken out. Every prediction is made only from data that was known on that day.</p>
          <p>If taking it out makes the predictions worse by more than luck would explain, the factor <span className="text-up">helped</span>. If they get better, it <span className="text-down">hurt</span>. Otherwise: <span className="text-muted">no clear effect</span>.
            {" "}We score how sure each guess was, not only whether it was right: a model that says 70% and is wrong loses more than one that says 52%.</p>
          {study ? (
            <p className="text-muted">
              Last test: {sessionDate(study.first_date)} to {sessionDate(study.last_date)}, {study.symbols} stocks, model {modelName(study.model)}.
              With every factor it was right {share(study.horizons.oc.all.accuracy)} (open → close) and {share(study.horizons["1d"].all.accuracy)} (close → next close).
            </p>
          ) : (
            <Notice kind="info">The factor test hasn&apos;t been run yet. Results appear here once it has.</Notice>
          )}
          {study && <Finding factors={factors} />}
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
                  {HORIZONS.map((h) => f.tested[h] && <Result key={h} h={h} t={f.tested[h]!} />)}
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

/** The test's headline in plain words: which reasons helped, which made things worse. */
function Finding({ factors }: { factors: FactorBoard["factors"] }) {
  const by = (r: FactorTest["result"]) => factors.filter((f) => Object.values(f.tested).some((t) => t?.result === r)).map((f) => f.name);
  const helped = by("helped"), hurt = by("hurt");
  return (
    <p className="rounded border border-accent/40 bg-accent/5 px-3 py-2">
      <b>What the test found: </b>
      {helped.length ? <>{helped.join(", ")} made the guesses better. </> : <>none of the reasons clearly made the guesses better. </>}
      {hurt.length > 0 && <>{hurt.join(" and ")} made them slightly worse. </>}
      Price moves from one day to the next are mostly random, and this test shows it.
    </p>
  );
}

const WORDS: Record<FactorTest["result"], string> = {
  helped: "helped: guesses got better with it",
  hurt: "made guesses worse: the model was more wrongly sure of itself with it",
  "no clear effect": "no clear effect: guesses were about the same without it",
};

function Result({ h, t }: { h: Horizon; t: FactorTest }) {
  const tone = t.result === "helped" ? "text-up" : t.result === "hurt" ? "text-down" : "text-muted";
  return (
    <p>
      <span className="text-muted">{HORIZON[h].short}: </span>
      <span className={tone}>{WORDS[t.result]}</span>
    </p>
  );
}
