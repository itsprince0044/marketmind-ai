import { api, type MarketSummary, type Move } from "@/lib/api";
import { pct, sessionDate } from "@/lib/format";

/** Ticker tape of the latest close: real moves, labelled with date and source. */
export async function Tape({ compact = false }: { compact?: boolean }) {
  const res = await api<MarketSummary>("/api/v1/market/summary?market=US");
  const s = res.ok && res.data.breadth ? res.data : null;
  if (!s) return null;
  const seen = new Set<string>();
  const items = [...s.indexes, ...(s.gainers ?? []), ...(s.losers ?? []), ...(s.most_traded ?? []), ...(s.attention ?? [])]
    .filter((m: Move) => m.change_pct != null && !seen.has(m.symbol) && seen.add(m.symbol));
  const row = (hidden: boolean) => (
    <ul className="flex shrink-0 items-center gap-8 pr-8" aria-hidden={hidden || undefined}>
      {items.map((m) => (
        <li key={m.symbol} className="num flex items-baseline gap-2 whitespace-nowrap">
          <span className="font-medium">{m.symbol}</span>
          <span className={m.change_pct! >= 0 ? "text-up" : "text-down"}>{pct(m.change_pct)}</span>
        </li>
      ))}
    </ul>
  );
  return (
    <div className={compact ? "relative border-t border-line/60" : "relative border-t border-line bg-panel/80"}>
      <div className={`mx-auto flex items-center gap-4 text-sm ${compact ? "max-w-7xl px-4 py-1.5 text-xs" : "max-w-6xl px-5 pt-2.5"}`}>
        <span className="shrink-0 rounded bg-raised px-2 py-0.5 text-xs text-muted">
          {s.session ? `Close of ${sessionDate(s.session)}` : "Latest close"}
        </span>
        <div className="relative flex-1 overflow-hidden [mask-image:linear-gradient(to_right,transparent,black_6%,black_94%,transparent)]">
          <div className="mm-marquee flex w-max">{row(false)}{row(true)}</div>
        </div>
      </div>
      {!compact && <p className="mx-auto max-w-6xl px-5 pb-2 pt-1 text-[11px] text-muted">
        {s.headline} Prices: {s.data_source}.
      </p>}
    </div>
  );
}
