import type { Horizon } from "@/lib/api";

/** Plain names for each model version, and what it does. */
const BASE: Record<string, [string, string]> = {
  base_rate: ["Simple guess", "Always says the usual share of up days. The bar every other model must beat."],
  logistic: ["Weighted score", "Adds up price, market and company-filing signals, each with a learned weight, into a chance of rising."],
  lightgbm: ["Decision trees (AI)", "A machine-learning model of many small decision trees on the same signals."],
};

export const HORIZON: Record<Horizon, { short: string; long: string }> = {
  oc: { short: "Open → close", long: "Buy at the open, sell at the close (same day)" },
  "1d": { short: "Close → next close", long: "From today's close to the next day's close" },
};

export function modelName(version: string): string {
  return BASE[version.split("-")[0]]?.[0] ?? version;
}
export function modelIdea(version: string): string {
  return BASE[version.split("-")[0]]?.[1] ?? "";
}
export function horizonOf(version: string): Horizon {
  return version.includes("-oc-") ? "oc" : "1d";
}

/** "52.4%" */
export const share = (v: number, d = 1) => `${(v * 100).toFixed(d)}%`;
/** Money on a pretend $1,000, e.g. "−$18" / "+$21". */
export const onThousand = (pctMove: number) => `${pctMove < 0 ? "−" : "+"}$${Math.abs(pctMove * 10).toFixed(0)}`;
