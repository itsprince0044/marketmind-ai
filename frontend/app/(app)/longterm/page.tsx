import type { Metadata } from "next";
import Link from "next/link";
import { Suspense } from "react";
import { TrendTag } from "@/components/Tags";
import { Notice, Panel } from "@/components/ui";
import { api, type LongTerm } from "@/lib/api";
import { num, sessionDate } from "@/lib/format";

export const metadata: Metadata = { title: "Long term" };

export default function LongTermPage() {
  return (
    <div className="mx-auto max-w-4xl space-y-10 pb-10 pt-4">
      <div className="space-y-3">
        <Link href="/" className="text-sm text-accent hover:underline">← Predictions</Link>
        <h1 className="text-3xl font-semibold leading-tight tracking-tight sm:text-4xl">Strong businesses, for the long term</h1>
        <p className="max-w-2xl text-muted">
          People who hold shares for years look at the company, not at tomorrow&apos;s price. These companies pass four simple health checks
          on their own official reports.
        </p>
      </div>
      <Suspense fallback={<p className="text-muted">Reading company reports…</p>}>
        <List />
      </Suspense>
    </div>
  );
}

async function List() {
  const res = await api<LongTerm>("/api/v1/longterm");
  if (!res.ok) return <Notice>{res.error}</Notice>;
  const d = res.data;
  return (
    <>
      <Panel title="The four checks">
        <ol className="grid gap-3 p-3 sm:grid-cols-2">
          {d.checks.map((c, i) => <li key={c} className="flex gap-3"><span className="num text-accent">{i + 1}</span>{c}</li>)}
        </ol>
        <p className="px-3 pb-3 text-sm text-muted">
          <b className="text-ink">This is not a promise of profit.</b> We tested whether numbers like these can pick the winning shares 3 to 12 months
          ahead, and they could not do it reliably. A strong company can still be a bad buy if its price is already too high.
        </p>
      </Panel>
      <Panel title={`${d.items.length} companies pass all four`}>
        {d.items.length === 0 ? <p className="p-3 text-muted">None yet: the company reports have not been loaded.</p> : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="text-xs text-muted">
                <tr className="border-b border-line">
                  {["Company", "Trend", "Sales growth", "Price / earnings", "Owes per $1 owned"].map((t, i) => (
                    <th key={t} scope="col" className={`px-3 py-2 font-normal ${i > 1 ? "text-right" : "text-left"}`}>{t}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {d.items.map((x) => (
                  <tr key={x.symbol} className="border-b border-line/60 last:border-0">
                    <td className="px-3 py-2.5">
                      <Link href={`/stock/${x.symbol}`} className="hover:text-accent">
                        <b>{x.symbol}</b> <span className="text-muted">{x.name}</span>
                        {x.group && <span className="block text-xs text-muted">{x.group}</span>}
                      </Link>
                    </td>
                    <td className="px-3 py-2.5"><TrendTag trend={x.trend} /></td>
                    <td className="num px-3 py-2.5 text-right">+{num(x.revenue_growth_pct, 1)}%</td>
                    <td className="num px-3 py-2.5 text-right">{num(x.pe, 1)}×</td>
                    <td className="num px-3 py-2.5 text-right">${num(x.debt_to_equity, 2)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <p className="border-t border-line px-3 py-2 text-xs text-muted">
          Fastest sales growth first. {d.as_of && <>Prices from {sessionDate(d.as_of)}; </>}company numbers from the newest SEC filings. {d.checked} of {d.total} stocks
          had every number we need; the rest are left out, not failed. Banks and insurers owe more by design, so few appear here.
        </p>
      </Panel>
      <p className="text-xs text-muted">{d.disclaimer}</p>
    </>
  );
}
