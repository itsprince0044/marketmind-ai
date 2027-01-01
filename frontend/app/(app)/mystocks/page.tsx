import type { Metadata } from "next";
import Link from "next/link";
import { Suspense } from "react";
import { DayTag, TrendTag } from "@/components/Tags";
import { Notice, Panel } from "@/components/ui";
import { cookies } from "next/headers";
import { api, guestStocks, GUEST_STOCKS_COOKIE, type MyStocks, signedIn } from "@/lib/api";
import { sessionDate } from "@/lib/format";
import { share } from "@/lib/models";
import { addStock, removeStock } from "@/lib/mystocks-actions";

export const metadata: Metadata = { title: "My stocks" };

export default function MyStocksPage({ searchParams }: PageProps<"/mystocks">) {
  return (
    <div className="mx-auto max-w-4xl space-y-10 pb-10 pt-4">
      <h1 className="text-3xl font-semibold leading-tight tracking-tight sm:text-4xl">My stocks</h1>
      <p className="text-sm text-muted">
        List the stocks you own or follow. Each trading day you&apos;ll see each one&apos;s trend and chance to rise, and an alert when a <b>wild
        day</b> looks likely: a bigger move than usual, up or down.
      </p>
      <Suspense fallback={<p className="text-muted">Loading…</p>}>
        <Body searchParams={searchParams} />
      </Suspense>
    </div>
  );
}

async function Body({ searchParams }: Pick<PageProps<"/mystocks">, "searchParams">) {
  const error = (await searchParams).error;
  const jar = await cookies();
  const guest = (await signedIn()) ? null : guestStocks(jar.get(GUEST_STOCKS_COOKIE)?.value);
  const res = await api<MyStocks>(guest ? `/api/v1/mystocks?symbols=${guest.join(",")}` : "/api/v1/mystocks");
  if (!res.ok) return <Notice>{res.error}</Notice>;
  const m = res.data;
  const rec = m.move_record.backtest;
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
                <span className="flex shrink-0 flex-wrap items-center justify-end gap-3">
                  <DayTag move={x.move} />
                  <TrendTag trend={x.trend} />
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
          {rec && <>In testing, confident calm or wild calls were right {Math.round(rec.right * 100)} times in 100 ({rec.n.toLocaleString()} calls). </>}
          They say how big the move may be, never which way. Alerts show here and on the home page.
        </p>
      </Panel>
    </>
  );
}
