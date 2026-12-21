/** A model input and its value, said the way a trader would say it. Facts first, then the market term. */

const signed = (v: number, d = 1) => `${v >= 0 ? "+" : "−"}${Math.abs(v).toFixed(d)}%`;
const abs = (v: number, d = 1) => `${Math.abs(v).toFixed(d)}%`;
const day = (yearly: number) => (yearly / Math.sqrt(252)).toFixed(1);

const PHRASES: Record<string, (v: number) => string> = {
  ret_1d: (v) => `${v >= 0 ? "Rose" : "Fell"} ${abs(v)} yesterday${Math.abs(v) > 2 ? (v > 0 ? ", a strong up day" : ", a sharp drop") : ""}`,
  ret_5d: (v) => `${signed(v)} over the last 5 days: ${v >= 0 ? "upward" : "downward"} momentum`,
  ret_20d: (v) => `${signed(v)} over the past month`,
  rsi_14: (v) => v < 30 ? `Oversold: RSI ${v.toFixed(0)} (below 30), sellers may be running out` : v > 70 ? `Overbought: RSI ${v.toFixed(0)} (above 70), it has run up fast` : `RSI ${v.toFixed(0)}: neither overbought nor oversold`,
  macd_hist_pct: (v) => v >= 0 ? "MACD above its signal line: the short-term trend is turning up" : "MACD below its signal line: the short-term trend is turning down",
  dist_sma_20: (v) => `${abs(v)} ${v >= 0 ? "above" : "below"} its 20-day average: short-term ${v >= 0 ? "uptrend" : "downtrend"}`,
  dist_sma_50: (v) => `${abs(v)} ${v >= 0 ? "above" : "below"} its 50-day average: ${v >= 0 ? "uptrend" : "downtrend"}`,
  dist_sma_200: (v) => `${abs(v)} ${v >= 0 ? "above" : "below"} its 200-day average: long-term ${v >= 0 ? "uptrend" : "downtrend"}`,
  relative_volume: (v) => `Volume ${v.toFixed(1)}× normal${v > 1.5 ? ": heavy trading, big players active" : v < 0.7 ? ": a quiet day" : ""}`,
  volatility_20d: (v) => `Moves about ±${day(v)}% on a normal day lately`,
  change_zscore: (v) => `Yesterday's move was ${Math.abs(v).toFixed(1)}× a typical day${Math.abs(v) > 2 ? ": an unusual move" : ""}`,
  pct_from_52w_high: (v) => Math.abs(v) < 3 ? "Trading near its 52-week high" : `${abs(v, 0)} below its 52-week high`,
  pct_from_52w_low: (v) => v < 5 ? "Trading near its 52-week low" : `${abs(v, 0)} above its 52-week low`,
  oc_ret_1d: (v) => `${v >= 0 ? "Gained" : "Lost"} ${abs(v)} from open to close yesterday: intraday ${v >= 0 ? "strength" : "weakness"}`,
  gap_1d: (v) => Math.abs(v) < 0.3 ? "Opened flat yesterday" : `Gapped ${v > 0 ? "up" : "down"} ${abs(v)} at yesterday's open`,
  oc_vol_20d: (v) => `Swings about ±${day(v)}% between open and close lately`,
  mkt_ret_1d: (v) => `S&P 500 ${signed(v)} yesterday: ${v >= 0 ? "risk-on" : "risk-off"} market`,
  mkt_ret_5d: (v) => `S&P 500 ${signed(v)} over 5 days`,
  mkt_dist_sma_50: (v) => `S&P 500 ${abs(v)} ${v >= 0 ? "above" : "below"} its 50-day average`,
  f_share_change: (v) => v < 0.3 ? "Shrinking share count: the company is buying back shares" : v > 0.7 ? "Growing share count: new shares diluting owners" : "Share count steady",
};

export type Push = { feature: string; value: number | null; contribution: number };

/** "Oversold: RSI 27 (below 30)…" for one input; falls back to the input's label and value. */
export function reason(p: Push, labels?: Record<string, string>): string {
  const f = PHRASES[p.feature];
  if (p.value == null) return labels?.[p.feature] ?? p.feature;
  return f ? f(p.value) : `${labels?.[p.feature] ?? p.feature}: ${p.value}`;
}
