import Link from "next/link";
import type { NewsItem, NewsLabel } from "@/lib/api";
import { exchangeTime, pct, sessionDate } from "@/lib/format";

const LABEL_STYLE: Record<NewsLabel, string> = {
  bullish: "border-up/50 text-up",
  bearish: "border-down/50 text-down",
  uncertain: "border-line text-muted",
};

export function NewsList({ items, showSymbol = true, empty }: { items: NewsItem[]; showSymbol?: boolean; empty: React.ReactNode }) {
  if (!items.length) return <div className="px-3 py-4 text-muted">{empty}</div>;
  return (
    <ul>
      {items.map((n) => (
        <li key={n.id} className="border-b border-line/60 px-3 py-2.5 last:border-0">
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <span className={`rounded border px-1.5 py-0.5 font-medium uppercase tracking-wide ${LABEL_STYLE[n.assessment.label]}`}>
              {n.assessment.label}
            </span>
            {showSymbol && (
              <Link href={`/stock/${n.symbol}`} className="font-medium text-ink hover:text-accent">{n.symbol}</Link>
            )}
            <span className="rounded bg-raised px-1.5 py-0.5 text-muted" title={n.category_description}>
              {n.category.replaceAll("_", " ")}
            </span>
            <span className="text-muted">
              Published <span className="num">{exchangeTime(n.published_at, "America/New_York")}</span>
              {n.event_date && n.event_date !== n.published_at.slice(0, 10) && <> · event {sessionDate(n.event_date)}</>}
            </span>
          </div>
          <a href={n.url} target="_blank" rel="noopener noreferrer" className="mt-1 block hover:text-accent">
            {n.title} <span className="text-xs text-muted">↗ SEC</span>
          </a>
          <Reaction item={n} />
          <details className="mt-1 text-xs text-muted">
            <summary className="cursor-pointer hover:text-ink">Why “{n.assessment.label}”?</summary>
            <ul className="mt-1 list-disc space-y-0.5 pl-5">
              {n.assessment.reasons.map((r) => <li key={r}>{r}</li>)}
            </ul>
            <p className="mt-1 italic">{n.assessment.note}</p>
          </details>
        </li>
      ))}
    </ul>
  );
}

function Reaction({ item }: { item: NewsItem }) {
  const r = item.facts.reaction;
  if (!r) return <p className="num mt-1 text-xs text-muted">Reaction session {sessionDate(item.reaction_session)}: no price data yet</p>;
  const move = r.abnormal_pct ?? r.change_pct;
  return (
    <p className="num mt-1 text-xs text-muted">
      Reaction {sessionDate(r.session)}:{" "}
      <span className={r.change_pct >= 0 ? "text-up" : "text-down"}>{pct(r.change_pct)}</span>
      {r.abnormal_pct != null && (
        <> · vs market <span className={move >= 0 ? "text-up" : "text-down"}>{pct(move)}</span></>
      )}
      {r.relative_volume != null && <> · volume {r.relative_volume.toFixed(1)}×</>}
    </p>
  );
}
