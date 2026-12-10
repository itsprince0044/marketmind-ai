import { Titled } from "@/components/Hint";
import Link from "next/link";
import type { ScanRow } from "@/lib/api";
import { compact, num, pct, tone } from "@/lib/format";
import { CURRENCY, withMarket, type MarketCode } from "@/lib/market";

export function Panel({ title, right, children }: { title: string; right?: React.ReactNode; children: React.ReactNode }) {
  return (
    <section className="rounded-md border border-line bg-panel">
      <header className="flex items-center justify-between gap-2 border-b border-line px-3 py-2">
        <Titled title={title} className="text-xs font-medium uppercase tracking-wider text-muted" />
        {right}
      </header>
      {children}
    </section>
  );
}

export function Notice({ kind = "error", children }: { kind?: "error" | "warn" | "info"; children: React.ReactNode }) {
  const styles = {
    error: "border-down/40 bg-down/10",
    warn: "border-accent/40 bg-accent/10",
    info: "border-line bg-raised text-muted",
  }[kind];
  return <div role={kind === "info" ? undefined : "alert"} className={`rounded-md border px-3 py-2 ${styles}`}>{children}</div>;
}

export function Sparkline({ values, width = 120, height = 32 }: { values: number[]; width?: number; height?: number }) {
  if (values.length < 2) return null;
  const min = Math.min(...values), max = Math.max(...values), span = max - min || 1;
  const pts = values.map((v, i) => `${(i / (values.length - 1)) * width},${height - ((v - min) / span) * height}`);
  const up = values[values.length - 1] >= values[0];
  return (
    <svg width={width} height={height} viewBox={`0 -2 ${width} ${height + 4}`} aria-hidden>
      <polyline points={pts.join(" ")} fill="none" strokeWidth="1.5" className={up ? "stroke-up" : "stroke-down"} />
    </svg>
  );
}

export type Column = { key: keyof ScanRow; label: string; render: (r: ScanRow, market: MarketCode) => React.ReactNode };

export const COLUMNS: Record<string, Column> = {
  close: { key: "close", label: "Close", render: (r) => num(r.close) },
  change_pct: { key: "change_pct", label: "Chg %", render: (r) => <span className={tone(r.change_pct)}>{pct(r.change_pct)}</span> },
  volume: { key: "volume", label: "Volume", render: (r) => compact(r.volume) },
  dollar_volume: { key: "dollar_volume", label: "Value traded", render: (r, m) => (r.dollar_volume == null ? "—" : CURRENCY[m] + compact(r.dollar_volume)) },
  relative_volume: { key: "relative_volume", label: "Rel vol", render: (r) => (r.relative_volume == null ? "—" : `${num(r.relative_volume)}×`) },
  rsi_14: { key: "rsi_14", label: "RSI 14", render: (r) => num(r.rsi_14, 1) },
  macd_hist: { key: "macd_hist", label: "MACD hist", render: (r) => <span className={tone(r.macd_hist)}>{num(r.macd_hist)}</span> },
  return_20d: { key: "return_20d", label: "20d ret", render: (r) => <span className={tone(r.return_20d)}>{pct(r.return_20d, 1)}</span> },
  volatility_20d: { key: "volatility_20d", label: "Vol 20d", render: (r) => (r.volatility_20d == null ? "—" : `${num(r.volatility_20d, 1)}%`) },
  pct_from_52w_high: { key: "pct_from_52w_high", label: "vs 52w high", render: (r) => pct(r.pct_from_52w_high, 1) },
  change_zscore: { key: "change_zscore", label: "Move σ", render: (r) => num(r.change_zscore, 1) },
};

export function ScanTable({
  rows,
  columns,
  sortHref,
  activeSort,
  market = "US",
}: {
  market?: MarketCode;
  rows: ScanRow[];
  columns: Column[];
  sortHref?: (key: string) => string;
  activeSort?: { key: string; order: "asc" | "desc" };
}) {
  if (!rows.length) return <p className="px-3 py-4 text-muted">No matching stocks.</p>;
  return (
    <div className="overflow-x-auto">
      <table className="w-full">
        <thead className="text-xs text-muted">
          <tr className="border-b border-line">
            <th scope="col" className="px-3 py-2 text-left font-normal">Symbol</th>
            {columns.map((c) => (
              <th key={c.key} scope="col" className="px-3 py-2 text-right font-normal whitespace-nowrap">
                {sortHref ? (
                  <Link href={sortHref(c.key)} className="hover:text-ink">
                    {c.label}
                    {activeSort?.key === c.key ? (activeSort.order === "asc" ? " ▲" : " ▼") : ""}
                  </Link>
                ) : (
                  c.label
                )}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.symbol} className="border-b border-line/60 last:border-0 hover:bg-raised">
              <td className="px-3 py-1.5">
                <Link href={withMarket(`/stock/${r.symbol}`, market)} className="font-medium hover:text-accent">{r.symbol}</Link>
                {r.is_stale && <span className="ml-2 text-xs text-accent" title={`Last bar ${r.date}`}>stale</span>}
              </td>
              {columns.map((c) => (
                <td key={c.key} className="num px-3 py-1.5 text-right whitespace-nowrap">{c.render(r, market)}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
