"use client";

import Link from "next/link";
import { useState } from "react";
import { DayTag, TrendTag } from "@/components/Tags";
import type { Horizon, PredictionRow } from "@/lib/api";
import { onThousand, share } from "@/lib/models";

export type BrowserRow = Pick<PredictionRow, "symbol" | "name" | "p_up" | "trend" | "move" | "move_low_pct" | "move_high_pct">;

const TRENDS = [["", "All"], ["bull", "Bullish"], ["bear", "Bearish"], ["sideways", "Sideways"]] as const;
const width = (r: BrowserRow) => r.move_high_pct - r.move_low_pct;
const SORTS: Record<string, [string, (a: BrowserRow, b: BrowserRow) => number]> = {
  wild: ["Most likely wild", (a, b) => (b.move?.p_wild ?? 0) - (a.move?.p_wild ?? 0)],
  calm: ["Most likely calm", (a, b) => (a.move?.p_wild ?? 1) - (b.move?.p_wild ?? 1)],
  narrow: ["Smallest range", (a, b) => width(a) - width(b)],
  wide: ["Widest range", (a, b) => width(b) - width(a)],
  up: ["Leaning up", (a, b) => b.p_up - a.p_up],
  down: ["Leaning down", (a, b) => a.p_up - b.p_up],
};
const PAGE = 20;

/** Every stock in one list: search it, filter by trend, sort by what matters to you. */
export function StockBrowser({ rows, h }: { rows: BrowserRow[]; h: Horizon }) {
  const [q, setQ] = useState("");
  const [trend, setTrend] = useState("");
  const [sort, setSort] = useState(rows.some((r) => r.move) ? "wild" : "up");
  const [shown, setShown] = useState(PAGE);
  const text = q.trim().toLowerCase();
  const found = rows.filter((r) => (!trend || r.trend === trend) && (!text || r.symbol.toLowerCase().includes(text) || r.name.toLowerCase().includes(text)))
    .sort(SORTS[sort][1]);
  const scale = Math.max(...found.slice(0, shown).flatMap((r) => [-r.move_low_pct, r.move_high_pct]), 1);
  const count = (t: string) => (t ? rows.filter((r) => r.trend === t).length : rows.length);

  return (
    <div className="rounded-xl border border-line bg-panel">
      <div className="flex flex-wrap items-center gap-3 border-b border-line p-4 text-sm">
        <input value={q} onChange={(e) => { setQ(e.target.value); setShown(PAGE); }} aria-label="Search these stocks" placeholder="Search a name or ticker"
          className="w-full rounded-md border border-line bg-raised px-3 py-1.5 sm:w-52" />
        <div className="flex flex-wrap gap-1" role="group" aria-label="Trend">
          {TRENDS.map(([k, label]) => (
            <button key={k} type="button" aria-pressed={trend === k} onClick={() => { setTrend(k); setShown(PAGE); }}
              className={`rounded-full px-3 py-1 ${trend === k ? "bg-accent/15 text-accent" : "text-muted hover:text-ink"}`}>{label} <span className="num text-xs">{count(k)}</span></button>
          ))}
        </div>
        <label className="ml-auto flex items-center gap-2 text-muted">Sort
          <select value={sort} onChange={(e) => { setSort(e.target.value); setShown(PAGE); }} className="rounded-md border border-line bg-raised px-2 py-1.5 text-ink">
            {Object.entries(SORTS).map(([k, [label]]) => <option key={k} value={k}>{label}</option>)}
          </select>
        </label>
      </div>
      {found.length === 0 ? <p className="p-5 text-muted">No stock matches.</p> : (
        <ul className="divide-y divide-line/60">
          {found.slice(0, shown).map((r) => (
            <li key={r.symbol}>
              <Link href={`/stock/${r.symbol}?h=${h}`} className="grid items-center gap-x-5 gap-y-2 px-4 py-3 hover:bg-raised sm:grid-cols-[1fr_13rem_9rem]">
                <span className="min-w-0">
                  <span className="font-semibold">{r.symbol}</span> <span className="text-sm text-muted">{r.name}</span>
                  <span className="mt-1 flex flex-wrap gap-1.5"><TrendTag trend={r.trend} /><DayTag move={r.move} /></span>
                </span>
                <span className="text-xs text-muted">
                  <span className="num flex justify-between"><span>{onThousand(r.move_low_pct)}</span><span>{onThousand(r.move_high_pct)}</span></span>
                  <span className="relative mt-1 block h-1.5 rounded-full bg-raised" aria-hidden>
                    <span className="absolute h-full rounded-full bg-accent/60" style={{ left: `${50 + (r.move_low_pct / scale) * 50}%`, right: `${50 - (r.move_high_pct / scale) * 50}%` }} />
                    <span className="absolute left-1/2 h-full w-px bg-ink" />
                  </span>
                </span>
                <span className="num text-xs text-muted sm:text-right">
                  {r.move && <span className="block">{share(r.move.p_wild, 0)} wild day</span>}
                  <span className="block">{share(r.p_up)} rises</span>
                </span>
              </Link>
            </li>
          ))}
        </ul>
      )}
      <div className="flex flex-wrap items-center justify-between gap-3 border-t border-line px-4 py-3 text-xs text-muted">
        <span>{found.length} stocks. The bar is where $1,000 ends up about 9 times in 10, before fees.</span>
        {found.length > shown && <button type="button" onClick={() => setShown(shown + 30)} className="text-sm text-accent hover:underline">Show 30 more</button>}
      </div>
    </div>
  );
}
