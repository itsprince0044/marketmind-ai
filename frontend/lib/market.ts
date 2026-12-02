// Market codes the backend supports (GET /api/v1/markets is the source of truth; the backend 422s anything else).
export const MARKETS = { US: "US", UK: "UK", IN: "India", PH: "Philippines" } as const;
export type MarketCode = keyof typeof MARKETS;

type SP = Record<string, string | string[] | undefined>;

export function marketOf(sp: SP): MarketCode {
  const m = sp.market;
  return typeof m === "string" && m in MARKETS ? (m as MarketCode) : "US";
}

/** Adds ?market= to an app link (or &market=), leaving US links unchanged. */
export function withMarket(href: string, market: MarketCode): string {
  if (market === "US") return href;
  return `${href}${href.includes("?") ? "&" : "?"}market=${market}`;
}

/** Query string fragment for backend calls: "&market=UK" or "" for the US default. */
export const marketQuery = (market: MarketCode) => (market === "US" ? "" : `&market=${market}`);
