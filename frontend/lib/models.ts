import type { Horizon } from "@/lib/api";

/** Plain names for each model version, and what it does. */
const BASE: Record<string, [string, string]> = {
  base_rate: ["Simple guess", "Always says the usual share of up days. The bar every other model must beat."],
  logistic: ["Weighted score", "Adds up price, market and company-filing signals, each with a learned weight, into a chance of rising."],
  lightgbm: ["Decision trees (AI)", "A machine-learning model of many small decision trees on the same signals."],
  random_forest: ["Random forest", "Many independent decision trees that vote. A sanity check: if the AI can't beat it, the AI is overfitting."],
  ensemble: ["Team vote", "Mixes the weighted score, decision trees and random forest, trusting more whichever did best over the last quarter."],
};

export const HORIZON: Record<Horizon, { short: string; long: string }> = {
  oc: { short: "Open → close", long: "Buy at the open, sell at the close (same day)" },
  "1d": { short: "Close → next close", long: "From today's close to the next day's close" },
  "5d": { short: "Swing, 5 days", long: "From today's close to the close 5 trading days later" },
};

export function modelName(version: string): string {
  return BASE[version.split("-")[0]]?.[0] ?? version;
}
export function modelIdea(version: string): string {
  return BASE[version.split("-")[0]]?.[1] ?? "";
}
/** "mv"/"mvo" are the calm-or-wild forecasts: about size, so it never belongs on an up-or-down tab. */
export function horizonOf(version: string): Horizon | "mv" {
  return version.includes("-mv") ? "mv" : version.includes("-oc-") ? "oc" : version.includes("-5d-") ? "5d" : "1d";
}

/** "52.4%" */
export const share = (v: number, d = 1) => `${(v * 100).toFixed(d)}%`;
/** Money on a pretend $1,000, e.g. "−$18" / "+$21". */
export const onThousand = (pctMove: number) => `${pctMove < 0 ? "−" : "+"}$${Math.abs(pctMove * 10).toFixed(0)}`;

export const HORIZONS: Horizon[] = ["oc", "1d", "5d"];
/** The ?h= query value as a forecast type; anything unknown means buy-at-open. */
export const asHorizon = (v: unknown): Horizon => (v === "1d" || v === "5d" ? v : "oc");
/** What "rises" means for each forecast type, finishing "the chance it ends …". */
export const RISE: Record<Horizon, string> = {
  oc: "the day above the price it opens at",
  "1d": "tomorrow above today's closing price",
  "5d": "five trading days from now above today's closing price",
};
