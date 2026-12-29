import type { Metrics, MoveRecord } from "@/lib/api";

/** What we can and can't predict, side by side, from the past test. */
export function Scoreboard({ overall, edge, moves }: { overall: Metrics | null | undefined; edge: boolean; moves: MoveRecord }) {
  const sure = moves.backtest;
  const cards: [string, string, number, string, string][] = [];
  if (overall) cards.push(["How far a price can move", "Good", overall.range_coverage_90, "The price ended inside our range. We aim for 90.", "text-up"]);
  if (sure) cards.push(["Calm or wild day", "Better than chance, but rare", sure.right, `Only when confident: about ${Math.max(1, Math.round((sure.n / sure.of) * 100))} in 100 forecasts.`, "text-up"]);
  if (overall) cards.push(["Up or down", edge ? "A small edge" : "No edge: no better than a plain guess", overall.accuracy, `Always guessing the common direction: ${Math.round(overall.naive_accuracy * 1000) / 10}.`, "text-muted"]);
  if (!cards.length) return null;
  return (
    <section className="space-y-3">
      <h2 className="text-lg font-semibold">What we can predict, and what we can&apos;t</h2>
      <ul className="grid gap-4 sm:grid-cols-3">
        {cards.map(([title, grade, v, note, tone]) => (
          <li key={title} className="rounded-xl border border-line bg-panel p-5">
            <p className="font-medium">{title}</p>
            <p className={`text-sm ${tone}`}>{grade}</p>
            <p className="mt-3"><span className="num text-3xl font-semibold">{Math.round(v * 100)}</span> <span className="text-sm text-muted">right in 100</span></p>
            <div className="mt-2 h-1.5 rounded-full bg-raised" aria-hidden><div className="h-full rounded-full bg-accent" style={{ width: `${v * 100}%` }} /></div>
            <p className="mt-2 text-xs text-muted">{note}</p>
          </li>
        ))}
      </ul>
      <p className="text-xs text-muted">Tested on the last 5 years. Each forecast learned only from the 5 years before it, never from the day it was tested on. Real days are checked after every US close and shown on Track record.</p>
    </section>
  );
}
