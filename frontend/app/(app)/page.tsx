import Link from "next/link";
import { Suspense } from "react";
import { LocalTime } from "@/components/LocalTime";
import { MindSays } from "@/components/Mind";
import { Notice, Panel } from "@/components/ui";
import { api, type CheckedPick, type Horizon, type LastResults, type MarketStatus, type PredictionRow, type Predictions } from "@/lib/api";
import { sessionDate } from "@/lib/format";
import { HORIZON, onThousand, share } from "@/lib/models";

export default function PredictionsPage({ searchParams }: PageProps<"/">) {
  return (
    <Suspense fallback={<p className="text-muted">Loading predictions…</p>}>
      <Home searchParams={searchParams} />
    </Suspense>
  );
}

async function Home({ searchParams }: Pick<PageProps<"/">, "searchParams">) {
  const sp = await searchParams;
  const h: Horizon = sp.h === "1d" ? "1d" : "oc";
  const [res, status] = await Promise.all([api<Predictions>(`/api/v1/predictions?horizon=${h}`), api<MarketStatus>("/api/v1/market/status")]);
  if (!res.ok) return <Notice>{res.error}</Notice>;
  const p = res.data;
  const up = p.items.slice(0, 15);
  const down = p.items.slice(-15).reverse();

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Today&apos;s predictions</h1>
          <p className="text-sm text-muted">
            {p.target_session ? <>For the trading day of <span className="text-ink">{sessionDate(p.target_session)}</span>, US stocks</> : "No predictions yet"}
          </p>
        </div>
        <nav className="flex rounded-md border border-line bg-panel p-0.5 text-sm" aria-label="Prediction type">
          {(["oc", "1d"] as Horizon[]).map((k) => (
            <Link key={k} href={k === "oc" ? "/" : "/?h=1d"} aria-current={k === h ? "page" : undefined}
              className={`rounded px-3 py-1.5 ${k === h ? "bg-accent/15 text-accent" : "text-muted hover:text-ink"}`}>
              {HORIZON[k].short}
            </Link>
          ))}
        </nav>
      </div>

      {status.ok && <Timeline s={status.data} />}

      <Honesty p={p} h={h} />

      <Results r={p.last_results} h={h} />

      {p.items.length === 0 ? (
        <Notice kind="info">
          No {HORIZON[h].long.toLowerCase()} predictions are stored yet. They are made every night after the US close.
        </Notice>
      ) : (
        <>
          <div className="grid gap-4 lg:grid-cols-2 [&>*]:min-w-0">
            <Panel title="Most likely to rise"><Rows rows={up} h={h} /></Panel>
            <Panel title="Most likely to fall"><Rows rows={down} h={h} /></Panel>
          </div>
          <details className="rounded-md border border-line bg-panel">
            <summary className="cursor-pointer select-none px-3 py-2 text-sm text-muted hover:text-ink">
              All {p.items.length} stocks, most likely to rise first
            </summary>
            <div className="border-t border-line"><Rows rows={p.items} h={h} /></div>
          </details>
        </>
      )}

      <Panel title="How a prediction is made">
        <ol className="grid gap-3 p-3 text-sm md:grid-cols-4">
          {[
            ["1. Collect", "Every evening after the US close: each stock's prices and volume, the S&P 500, and each company's SEC filings."],
            ["2. Measure", "Turn them into 32 numbers per stock, each tied to a factor that moves prices. See Factors."],
            ["3. Weigh", "A model trained on years of past days weighs those numbers into a chance of the price ending higher."],
            ["4. Check", "Next day we compare every prediction with what really happened. See Track record."],
          ].map(([t, d]) => <li key={t}><p className="font-medium">{t}</p><p className="text-muted">{d}</p></li>)}
        </ol>
        <p className="border-t border-line px-3 py-2 text-xs text-muted">
          <Link href="/factors" className="text-accent hover:underline">Factors →</Link>{" · "}
          <Link href="/accuracy" className="text-accent hover:underline">Track record →</Link>{" · "}
          <Link href="/terms" className="text-accent hover:underline">Words we use →</Link>
        </p>
      </Panel>
      <p className="text-xs text-muted">{p.disclaimer}</p>
    </div>
  );
}

/** When things happen, in the visitor's own time: opens, closes, results checked. */
function Timeline({ s }: { s: MarketStatus }) {
  if (!s.next_close) return null;
  const steps: [string, React.ReactNode, string][] = [
    s.is_open ? ["Open now", "trading", "Prices are moving right now."]
      : ["Market opens", s.next_open ? <LocalTime iso={s.next_open} /> : "—", "The prediction starts here: the opening price."],
    ["Market closes", <LocalTime key="c" iso={s.next_close} />, "The day ends. Open → close is decided by this price."],
    ["Results checked", "after the close", "Every guess is marked right or wrong. See them on this page and in Track record."],
  ];
  return (
    <ol className="grid gap-2 sm:grid-cols-3" aria-label="Your timeline, in your time zone">
      {steps.map(([title, when, note], i) => (
        <li key={title} className="rounded-md border border-line bg-panel px-3 py-2">
          <p className="text-xs text-muted">{i + 1}. {title}</p>
          <p className="font-medium">{when}</p>
          <p className="text-xs text-muted">{note}</p>
        </li>
      ))}
    </ol>
  );
}

/** The newest checked day: did the top picks really go the way the model leaned? */
function Results({ r, h }: { r: LastResults | null; h: Horizon }) {
  if (!r) {
    return (
      <Panel title="Last results: was I right?">
        <p className="p-3 text-sm text-muted">
          Nothing checked yet for this model. The first results appear here after the first US trading day with its predictions
          closes (2:45 AM Nepal time), and then every trading day after that.
        </p>
      </Panel>
    );
  }
  const list = (rows: CheckedPick[], wantUp: boolean) => (
    <ul className="divide-y divide-line/60 text-sm">
      {rows.map((x) => {
        const right = x.went_up === wantUp;
        return (
          <li key={x.symbol} className="flex items-center justify-between gap-3 px-3 py-1.5">
            <Link href={`/stock/${x.symbol}?h=${h}`} className="min-w-0 truncate hover:text-accent">
              <span className="font-semibold">{x.symbol}</span> <span className="text-xs text-muted">{x.name}</span>
            </Link>
            <span className="flex shrink-0 items-center gap-2">
              <span className={`num ${x.return_pct >= 0 ? "text-up" : "text-down"}`}>{x.return_pct >= 0 ? "+" : ""}{x.return_pct.toFixed(2)}%</span>
              <span className={`w-14 rounded px-1.5 text-center text-xs ${right ? "bg-up/15 text-up" : "bg-down/15 text-down"}`}>{right ? "right" : "wrong"}</span>
            </span>
          </li>
        );
      })}
    </ul>
  );
  return (
    <Panel title={`Last results: ${sessionDate(r.session)}`}>
      <p className="px-3 pt-3 text-sm">
        Of my {r.rose.length} &ldquo;most likely to rise&rdquo; picks, <b>{r.rose_right} went up</b>. Of my {r.fell.length} &ldquo;most likely to fall&rdquo; picks,{" "}
        <b>{r.fell_right} went down</b>. Across all {r.n} stocks I was right {r.right} times ({share(r.right / r.n)}), on a day when{" "}
        {r.up_days} of {r.n} went up.
      </p>
      <p className="px-3 pb-2 text-xs text-muted">
        One day proves nothing either way: on a day when almost everything rises, every &ldquo;up&rdquo; guess looks smart. The long record is on Track record.
      </p>
      <div className="grid border-t border-line lg:grid-cols-2 lg:divide-x lg:divide-line">
        <div><p className="px-3 pt-2 text-xs uppercase tracking-wide text-muted">Said it would rise</p>{list(r.rose, true)}</div>
        <div><p className="px-3 pt-2 text-xs uppercase tracking-wide text-muted">Said it would fall</p>{list(r.fell, false)}</div>
      </div>
    </Panel>
  );
}

function Honesty({ p, h }: { p: Predictions; h: Horizon }) {
  const b = p.backtest?.overall;
  const live = p.live_90d?.overall;
  const reliable = p.backtest?.verdict.reliable;
  const top = p.items[0];
  return (
    <MindSays>
      <p>
        Hi, I&apos;m Mind. Every night I look at {p.items.length || 500} big US companies and guess the chance each one ends{" "}
        {h === "oc" ? "the day above the price it opens at" : "tomorrow above today's closing price"}.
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
    </MindSays>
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
        &ldquo;On a pretend $1,000&rdquo;: {h === "oc" ? "bought at the open and sold at the close" : "held from the last close to the next close"},
        the move stays inside this range on about 9 days in 10, before fees and the small gap between buying and selling prices. It is a range, not a promise, and not a suggestion to buy.
      </p>
    </div>
  );
}
