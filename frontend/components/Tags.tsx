import type { DayMove, Trend } from "@/lib/api";

const TREND: Record<Trend, [string, string]> = {
  bull: ["Bullish trend", "bg-up/15 text-up"],
  bear: ["Bearish trend", "bg-down/15 text-down"],
  sideways: ["Sideways", "bg-raised text-muted"],
};

/** The trend so far (price and 50-day average against the 200-day average). A description, not a forecast. */
export function TrendTag({ trend }: { trend: Trend | null }) {
  if (!trend) return null;
  return <span className={`whitespace-nowrap rounded-full px-2 py-0.5 text-xs ${TREND[trend][1]}`}>{TREND[trend][0]}</span>;
}

/** Results day (a fact from the calendar), then calm or wild, which is only shown when the model is confident. */
export function DayTag({ move }: { move: DayMove | null }) {
  return (
    <>
      {move?.earnings && <span className="whitespace-nowrap rounded-full bg-raised px-2 py-0.5 text-xs text-ink">Results day</span>}
      {move?.kind && (
        <span className="whitespace-nowrap rounded-full bg-accent/15 px-2 py-0.5 text-xs text-accent">
          {move.kind === "wild" ? "Wild day likely" : "Calm day likely"}
        </span>
      )}
    </>
  );
}
