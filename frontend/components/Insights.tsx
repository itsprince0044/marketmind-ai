import Link from "next/link";
import { Panel } from "@/components/ui";
import type { Health, Heatmap, StarterLists } from "@/lib/api";
import { pct, sessionDate, tone } from "@/lib/format";
import { withMarket, type MarketCode } from "@/lib/market";

/** Background for a % move: deeper green/red for bigger moves, capped at ±3%. */
function heat(v: number) {
  const a = Math.min(Math.abs(v) / 3, 1) * 0.45 + 0.06;
  return { backgroundColor: `color-mix(in srgb, var(${v >= 0 ? "--up" : "--down"}) ${Math.round(a * 100)}%, var(--panel))` };
}

export function MarketMap({ h, market }: { h: Heatmap; market: MarketCode }) {
  if (!h.available) return null;
  return (
    <Panel title={`Market map · close of ${sessionDate(h.session)}`}>
      <p className="px-3 pt-3 text-base">{h.summary}</p>
      <div className="grid grid-cols-2 gap-1.5 p-3 sm:grid-cols-3 lg:grid-cols-6">
        {h.tiles.map((t) => (
          <div key={t.group} style={heat(t.avg)} className="mm-lift rounded border border-line/50 p-2 text-xs">
            <div className="flex items-baseline justify-between gap-1">
              <span className="truncate font-medium" title={t.group}>{t.group}</span>
              <span className="num font-semibold">{pct(t.avg, 1)}</span>
            </div>
            <div className="mt-0.5 text-muted">{t.up} of {t.stocks} up</div>
            <div className="num mt-1 flex flex-wrap gap-x-2">
              {[...t.best.slice(0, 1), ...t.worst.slice(0, 1)].map((m) => (
                <Link key={m.symbol} href={withMarket(`/stock/${m.symbol}`, market)} className="hover:underline">
                  {m.symbol} <span className={tone(m.change_pct)}>{pct(m.change_pct, 1)}</span>
                </Link>
              ))}
            </div>
          </div>
        ))}
      </div>
      <p className="border-t border-line px-3 py-2 text-xs text-muted">Average move of each group on the last close. {h.grouping}.</p>
    </Panel>
  );
}

const LEVEL: Record<string, [string, string]> = {
  good: ["bg-up", "text-up"], ok: ["bg-accent", "text-accent"], weak: ["bg-down", "text-down"], neutral: ["bg-muted", "text-muted"],
};

export function HealthPanel({ h }: { h: Health }) {
  if (!h.available) return null;
  return (
    <Panel title="Company health" right={<span className="text-xs text-muted">{h.fiscal_year_end ? `Year to ${sessionDate(h.fiscal_year_end)}` : "Prices only"}</span>}>
      <ul className="grid gap-px bg-line/60 sm:grid-cols-2">
        {h.checks.map((c) => (
          <li key={c.key} className="flex gap-3 bg-panel px-3 py-2.5">
            <span aria-hidden className={`mt-1.5 h-2.5 w-2.5 shrink-0 rounded-full ${LEVEL[c.level][0]}`} />
            <div>
              <div className="flex flex-wrap items-baseline gap-x-2">
                <span className="font-medium">{c.label}</span>
                <span className={`num text-xs ${LEVEL[c.level][1]}`}>{c.value}</span>
                <span className="sr-only">({c.level})</span>
              </div>
              <p className="text-sm text-muted">{c.text}</p>
            </div>
          </li>
        ))}
      </ul>
      <p className="border-t border-line px-3 py-2 text-xs text-muted">{h.note} Source: {h.source}.</p>
    </Panel>
  );
}

export function Lists({ l, market }: { l: StarterLists; market: MarketCode }) {
  return (
    <div className="space-y-2">
      <div className="grid gap-3 lg:grid-cols-3">
        {l.lists.map((list) => (
          <Panel key={list.key} title={`${list.title} · ${list.total}`}>
            <p className="px-3 pt-2 text-xs text-muted">{list.how}</p>
            {list.items.length === 0 ? <p className="px-3 py-3 text-muted">None right now.</p> : (
              <ul className="divide-y divide-line/60 py-1">
                {list.items.map((i) => (
                  <li key={i.symbol} className="flex items-baseline gap-2 px-3 py-1.5 text-sm">
                    <Link href={withMarket(`/stock/${i.symbol}`, market)} className="w-14 font-medium hover:text-accent">{i.symbol}</Link>
                    <span className="flex-1 truncate text-xs text-muted">{i.detail}</span>
                    <span className={`num text-xs ${tone(i.change_pct)}`}>{pct(i.change_pct, 1)}</span>
                  </li>
                ))}
              </ul>
            )}
          </Panel>
        ))}
      </div>
      <p className="text-xs text-muted">{l.note}</p>
    </div>
  );
}
