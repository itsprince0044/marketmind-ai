import type { Metadata } from "next";
import Link from "next/link";
import { Suspense } from "react";
import { Notice, Panel } from "@/components/ui";
import { api, type MyStocks } from "@/lib/api";
import { sessionDate } from "@/lib/format";
import { share } from "@/lib/models";
import { addStock, removeStock } from "@/lib/mystocks-actions";

export const metadata: Metadata = { title: "My stocks" };

export default function MyStocksPage({ searchParams }: PageProps<"/mystocks">) {
  return (
    <div className="mx-auto max-w-4xl space-y-10 pb-10 pt-4">
      <h1 className="text-3xl font-semibold leading-tight tracking-tight sm:text-4xl">My stocks</h1>
      <p className="text-sm text-muted">
        List the stocks you own or follow. Each trading day you&apos;ll see my call on each one, and an alert when it is a <b>strong call</b>:
        a chance far enough from 50% that it is rare, with its own tested record below.
      </p>
      <Suspense fallback={<p className="text-muted">Loading…</p>}>
        <Body searchParams={searchParams} />
      </Suspense>
    </div>
  );
}

async function Body({ searchParams }: Pick<PageProps<"/mystocks">, "searchParams">) {
  const error = (await searchParams).error;
  const res = await api<MyStocks>("/api/v1/mystocks");
  if (!res.ok) return <Notice>{res.error}</Notice>;
  const m = res.data;
  const pct = Math.round(m.strong * 100);
  return (
    <>
      <form action={addStock} className="flex flex-wrap gap-2">
        <label htmlFor="symbol" className="sr-only">Ticker</label>
        <input id="symbol" name="symbol" placeholder="Ticker, e.g. AAPL" required maxLength={10}
          className="w-48 rounded-xl border border-line bg-panel px-3 py-1.5 uppercase" />
        <button className="rounded-md bg-accent px-3 py-1.5 text-sm font-medium text-white hover:opacity-90">Add</button>
        {typeof error === "string" && <p className="w-full text-sm text-down" role="alert">{error}</p>}
      </form>

      <Panel title={m.target_session ? `Calls for ${sessionDate(m.target_session)}` : "Calls"}>
        {m.items.length === 0 ? <p className="p-3 text-sm text-muted">No stocks yet. Add the ones you own to get alerts.</p> : (
          <ul className="divide-y divide-line/60">
            {m.items.map((x) => (
              <li key={x.symbol} className="flex items-center justify-between gap-3 px-3 py-2">
                <Link href={`/stock/${x.symbol}`} className="min-w-0 truncate hover:text-accent">
                  <b>{x.symbol}</b> <span className="text-sm text-muted">{x.name}</span>
                </Link>
                <span className="flex shrink-0 items-center gap-3">
                  {x.alert === "strong_up" && <span className="rounded bg-up/15 px-2 text-xs text-up">Strong call: rise</span>}
                  {x.alert === "strong_down" && <span className="rounded bg-down/15 px-2 text-xs text-down">Strong call: fall</span>}
                  <span className="num">{x.p_up == null ? "no call" : `${share(x.p_up)} rise`}</span>
                  <form action={removeStock}>
                    <input type="hidden" name="symbol" value={x.symbol} />
                    <button className="text-xs text-muted hover:text-down" aria-label={`Remove ${x.symbol}`}>Remove</button>
                  </form>
                </span>
              </li>
            ))}
          </ul>
        )}
        <p className="border-t border-line px-3 py-2 text-xs text-muted">
          Strong call = {pct}% or more chance to rise, or {100 - pct}% or less.
          {m.record_up && <> In testing, strong rise calls went up {(m.record_up.rose * 10).toFixed(1)} times in 10 ({m.record_up.n.toLocaleString()} calls).</>}
          {m.record_down && <> Strong fall calls went down {(m.record_down.rose * 10).toFixed(1)} times in 10 ({m.record_down.n.toLocaleString()} calls).</>}
          {" "}Most days few stocks reach it: fewer, better calls.
          Alerts show here and on the home page; email or phone alerts can be added later.
        </p>
      </Panel>
    </>
  );
}
