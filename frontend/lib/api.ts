// Server-side client for the FastAPI backend. Only used in server components and server actions,
// so the backend URL and the session token never reach browser JavaScript.
import { cookies } from "next/headers";
import { redirect, unstable_rethrow } from "next/navigation";
import type { Push } from "@/lib/reasons";

const BASE = process.env.BACKEND_URL ?? "http://127.0.0.1:8010";
export const SESSION_COOKIE = "mm_session";
export const GUEST_STOCKS_COOKIE = "mm_stocks";
// a stale or expired sign-in counts as a guest, so old test logins don't lock anyone out of My stocks
export const signedIn = async () => !!(await cookies()).get(SESSION_COOKIE) && (await api<unknown>("/api/v1/auth/me")).ok;
export const guestStocks = (raw?: string) => (raw ? raw.split(",").filter((s) => /^[A-Z0-9.-]{1,10}$/.test(s)).slice(0, 20) : []);
const OFFLINE = "MarketMind's data service is briefly offline. Please try again in a couple of minutes.";

export type Result<T> = { ok: true; data: T } | { ok: false; status: number; error: string };

export async function api<T>(path: string, init?: RequestInit): Promise<Result<T>> {
  const token = (await cookies()).get(SESSION_COOKIE)?.value;
  const headers = new Headers(init?.headers);
  if (token) headers.set("Authorization", `Bearer ${token}`);
  let res: Response | undefined;
  // reads are retried once: the tunnel to the backend drops the odd connection
  for (let attempt = 0; !res && attempt < (init?.method ? 1 : 2); attempt++) {
    try {
      res = await fetch(BASE + path, { ...init, headers });
    } catch (e) {
      unstable_rethrow(e); // Next.js cancelling a page it pre-builds is not an outage: let it handle that
      const why = e instanceof Error ? `${e.name}: ${(e.cause as Error | undefined)?.message ?? e.message}` : String(e);
      console.error(`Backend unreachable at ${BASE}${path.split("?")[0]} (${why})`); // server log only
    }
  }
  if (!res) return { ok: false, status: 0, error: OFFLINE };
  const body = await res.json().catch(() => null);
  if (!body && res.status >= 502) return { ok: false, status: res.status, error: OFFLINE }; // tunnel or proxy page
  if (res.status === 401 && !path.startsWith("/api/v1/auth/")) redirect("/welcome"); // signed out or expired
  if (!res.ok) {
    const detail = body?.detail;
    const error = typeof detail === "string" ? detail : detail ? JSON.stringify(detail) : res.statusText;
    return { ok: false, status: res.status, error };
  }
  return { ok: true, data: body as T };
}

type N = number | null;

export type Bar = {
  date: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
  change: N;
  change_pct: N;
  return_20d: N;
  sma_20: N;
  sma_50: N;
  sma_200: N;
  rsi_14: N;
  macd: N;
  macd_signal: N;
  macd_hist: N;
  macd_cross: N;
  sma_20_50_cross: N;
  sma_50_200_cross: N;
  avg_volume_20: N;
  relative_volume: N;
  volatility_20d: N;
  change_zscore: N;
  high_52w: N;
  low_52w: N;
  pct_from_52w_high: N;
  pct_from_52w_low: N;
};

export type Validation = {
  calendar: string;
  rows_received: number;
  rows_accepted: number;
  rejected: { date: string | null; issue: string }[];
  missing_sessions: string[];
  dropped_in_progress_session: string | null;
  last_completed_session: string | null;
  is_stale: boolean;
  calendar_warning: string | null;
};

export type Daily = {
  meta: {
    symbol: string;
    exchange: string | null;
    mic_code: string | null;
    currency: string | null;
    exchange_timezone: string | null;
    source: string | null;
    data_type: string;
    price_adjustment: string | null;
    served_at: string;
    last_ingestion: {
      finished_at: string;
      status: string;
      mode: string;
      rows_rejected: number;
      error: string | null;
    } | null;
    refresh_error: string | null;
    disclaimer: string;
  };
  validation: Validation;
  latest: Bar | null;
  bars: Bar[];
};

export type ScanRow = Pick<
  Bar,
  | "date" | "close" | "change_pct" | "volume" | "avg_volume_20" | "relative_volume" | "rsi_14" | "macd"
  | "macd_signal" | "macd_hist" | "sma_20" | "sma_50" | "sma_200" | "return_20d" | "volatility_20d"
  | "change_zscore" | "high_52w" | "low_52w" | "pct_from_52w_high" | "pct_from_52w_low"
> & { symbol: string; exchange: string | null; dollar_volume: number; is_stale: boolean };

export type Scan = {
  market: string;
  signal: string | null;
  signal_description: string | null;
  expected_session: string | null;
  calendar_warning: string | null;
  symbols_scanned: number;
  stale_symbols: string[];
  matches: number;
  results: ScanRow[];
  data_type: string;
};

export type MarketStatus = {
  market: string;
  name: string;
  calendar: string;
  index_proxy: string;
  index_name: string;
  data_source: string;
  note: string;
  exchange_timezone: string;
  exchange_time: string;
  calendar_ends: string;
  calendar_warning: string | null;
  // null when the exchange calendar has no data for today (see calendar_warning)
  is_open: boolean | null;
  next_open: string | null;
  next_close: string | null;
  last_completed_session: string | null;
  data_type: string;
};

export type SearchHit = { symbol: string; market: string; exchange: string | null; latest_session: string | null; name: string | null };

export type NewsLabel = "bullish" | "bearish" | "uncertain";

export type NewsItem = {
  id: number;
  symbol: string;
  company: string | null;
  industry: string | null;
  source: string;
  source_id: string;
  url: string;
  form: string;
  category: string;
  category_description: string;
  title: string;
  published_at: string; // ISO, New York time
  event_date: string | null;
  reaction_session: string;
  published_timing: string;
  facts: {
    reaction: {
      session: string;
      change_pct: number;
      spy_change_pct: number | null;
      abnormal_pct: number | null;
      relative_volume: number | null;
    } | null;
    insider: { owner: string; role: string; action: string; rule_10b5_1: boolean } | null;
    tone: { positive: number; negative: number; top_positive: string[]; top_negative: string[] } | null;
  };
  assessment: { label: NewsLabel; reasons: string[]; note: string };
};

export type NewsResponse = { source: string | null; items: NewsItem[]; refresh_error?: string | null; disclaimer: string; unavailable?: string };

export type Metrics = {
  n: number;
  accuracy: number;
  accuracy_ci95: number;
  up_rate: number;
  naive_accuracy: number;
  brier: number;
  log_loss: number;
  precision_up: number | null;
  recall_up: number | null;
  share_called_up: number;
  range_coverage_90: number;
  mae_return_pct: number;
  brier_skill_vs_base_rate?: number;
};
export type Verdict = { reliable: boolean; reason: string };
type Group = Record<string, { n: number; accuracy: number; brier: number }>;
export type Evaluation = {
  overall: Metrics | null;
  verdict: Verdict;
  calibration?: { n: number; mean_forecast: number; observed_up_rate: number }[];
  by_symbol?: Group;
  by_sector?: Group;
  by_regime?: Record<string, Group>;
  by_year?: Group;
  paper?: Paper | null;
  by_day?: { date: string; n: number; right: number; up: number; in_range: number }[];
};
/** The model's own pretend $100,000 (backtest or live). */
export type Paper = {
  start_cash: number; picks_per_day: number; cost_pct_round_trip: number; first_date: string; last_date: string;
  days: number; days_traded: number; final: number; market_final: number; win_days: number | null;
  max_drawdown_pct: number; current_drawdown_pct: number;
  by_year: Record<string, { model_pct: number; market_pct: number }>;
  curve: { date: string; model: number; market: number }[];
};
export type Trend = "bull" | "bear" | "sideways";
/** Will today's open-to-close move, either way, be bigger than this stock's typical one? kind is set only when the model is confident. */
export type DayMove = { p_wild: number; kind: "wild" | "calm" | null; typical_pct: number; target_session: string;
  /** results come out that session */ earnings: boolean; /** set when this is the call made just after the open */ at_open: string | null };
export type SureRecord = { threshold: number; n: number; of: number; days: number; of_days: number; right: number; right_by_day: number;
  simple_right: number; wild: { n: number; right: number | null }; calm: { n: number; right: number | null };
  by_year: Record<string, { n: number; right: number }> };
export type MoveRecord = { backtest: SureRecord | null; live: SureRecord | null; overall: Metrics | null;
  at_open: SureRecord | null; at_open_live: SureRecord | null;
  first_test_date: string | null; last_test_date: string | null };
export type MyStocks = { model: string; target_session: string | null; alerts: number; move_record: MoveRecord;
  items: { symbol: string; name: string; p_up: number | null; trend: Trend | null; move: DayMove | null }[] };
export type LongTerm = { as_of: string | null; checked: number; total: number; checks: string[]; disclaimer: string;
  items: (Valuation & { symbol: string; name: string; group: string | null; trend: Trend | null; last_close: number })[] };
export type PaperTrade = { date: string; symbol: string; name: string; p_up: number; return_pct: number; after_cost_pct: number };
export type PaperResponse = { model: string; live: Paper | null; backtest: Paper | null; trades: PaperTrade[]; rules: string; disclaimer: string };
export type Regime = { as_of: string; index: string; trend: Trend; volatility: "high" | "low";
  volatility_now_pct: number; volatility_usual_pct: number; vix: number | null; vix_date: string | null;
  index_vs_200d_pct: number; careful_mode: boolean };
export type Valuation = { pe: number | null; ps: number | null; pb: number | null; cash_flow_yield_pct: number | null;
  revenue_growth_pct: number | null; debt_to_equity: number | null; losing_money: boolean };
export type Backtest = Evaluation & {
  created_at: string;
  first_test_date: string;
  last_test_date: string;
  n_predictions: number;
  symbols: string[];
  config: { min_train_sessions: number; refit_every_sessions: number; window: string; features: string[]; target: string };
};
export type Factor = { feature: string; label: string; value: number | null; contribution: number };
export type Forecast = {
  model_version: string;
  is_primary: boolean;
  made_at: string;
  as_of_session: string;
  target_session: string;
  horizon: string;
  direction: "up" | "down";
  p_up: number;
  p_down: number;
  last_close: number;
  range_90: { low: number; high: number; unit: "price" | "pct_from_open"; method: string };
  features: Record<string, number | null>;
  contributions: Record<string, number>;
  positive_factors: Factor[];
  negative_factors: Factor[];
  outcome: { actual_close: number; actual_return_pct: number; went_up: boolean } | null;
  weights: Record<string, number> | null;
};
export type StockForecast = {
  symbol: string;
  name: string;
  market: string;
  exchange_timezone: string;
  primary_model: string;
  primary_models: Record<Horizon, string>;
  feature_labels: Record<string, string>;
  forecasts: Forecast[];
  backtest: Record<string, { overall: Metrics | null; verdict: Verdict; this_symbol: { n: number; accuracy: number; brier: number } | null; first_test_date: string; last_test_date: string;
    calibration: { n: number; mean_forecast: number; observed_up_rate: number }[]; by_regime?: Record<string, Group> }>;
  company: Company;
  trend: Trend | null;
  move: DayMove | null;
  move_record: MoveRecord;
  live_90d: Record<string, { overall: Metrics | null; verdict: Verdict }>;
  upcoming_events: CorporateEvent[];
  upcoming_events_note: string;
  disclaimer: string;
};
export type RecentCheck = { symbol: string; target_session: string; p_up: number; said: "up" | "down"; actual_return_pct: number; went_up: boolean; right: boolean; in_range: boolean };
export type Horizon = "oc" | "1d" | "5d";
export type PredictionRow = { symbol: string; name: string; p_up: number; last_close: number; move_low_pct: number; move_high_pct: number;
  trend: Trend | null; move: DayMove | null; as_of_session: string; up_reasons: string[]; down_reasons: string[]; why_up: Push[]; why_down: Push[] };
export type Predictions = {
  market: string; horizon: Horizon; model: string; target_session: string | null; made_at: string | null;
  backtest: { overall: Metrics | null; verdict: Verdict; first_test_date: string; last_test_date: string; symbols: number } | null;
  live_90d: { overall: Metrics | null; verdict: Verdict } | null;
  items: PredictionRow[]; last_results: LastResults | null; disclaimer: string;
  regime: Regime | null; careful_mode_record: Group | null;
  top_record: { picks: number; rose: number; per_day: number } | null;
  move_record: MoveRecord;
};
export type Company = { name: string; industry: string | null; group: string | null; market_cap: number | null;
  size: "Giant" | "Large" | "Medium" | "Small" | null; shares_date: string | null; daily_move_pct: number | null;
  risk: "Steady" | "Normal" | "Bumpy" | null; valuation?: Valuation | null };
export type CheckedPick = { symbol: string; name: string; p_up: number; went_up: boolean; return_pct: number };
export type LastResults = { session: string; n: number; right: number; up_days: number;
  rose: CheckedPick[]; rose_right: number; fell: CheckedPick[]; fell_right: number };
export type FactorTest = { brier_gain: number; se: number; accuracy_without: number; accuracy_gain_pts: number;
  result: "helped" | "hurt" | "no clear effect" };
export type FactorStatus = "in_model" | "no_history" | "can_add" | "removed" | "cannot";
export type FactorBoard = {
  factors: { name: string; status: FactorStatus; how: string; inputs: { key: string; label: string }[];
    tested: Partial<Record<Horizon, FactorTest>> }[];
  study: { created_at: string; first_date: string; last_date: string; symbols: number; model: string;
    horizons: Record<Horizon, { all: { accuracy: number; brier: number; n: number } }> } | null;
};
export type Performance = { horizon: Horizon; window_days: number; live: Record<string, Evaluation>; backtest: Record<string, Backtest>; primary: string; recent: RecentCheck[]; recent_model: string | null; move_record: MoveRecord; disclaimer: string };

export type ToolCall = { name: string; input: Record<string, unknown>; ok: boolean; retrieved_at?: string | null; error?: string };

export type AssistantAnswer = {
  question: string;
  answer: string;
  note: string | null;
  stop_reason: string;
  model: string;
  tool_calls: ToolCall[];
  usage: { input_tokens: number; output_tokens: number; cache_read_input_tokens: number };
  asked_at: string;
  disclaimer: string;
};

export type Move = {
  symbol: string; close: number; change_pct: number | null; relative_volume: number | null;
  dollar_volume: number; date: string;
};

/** GET /api/v1/market/summary: rule-based, from stored end-of-day data. Optional fields are absent when no stock is current. */
export type MarketSummary = {
  market: string;
  session: string | null;
  headline: string;
  data_source: string;
  stocks: number;
  stale_symbols: string[];
  calendar_warning: string | null;
  indexes: (Move & { name: string; is_current: boolean })[];
  breadth?: { advancers: number; decliners: number; unchanged: number };
  value_flow?: { rising_value: number; falling_value: number; rising_share: number | null; note: string };
  gainers?: Move[];
  losers?: Move[];
  attention?: Move[];
  most_traded?: Move[];
  watch?: { signal: string; description: string; symbols: string[] }[];
  outlook?: {
    model: string; target_session: string; forecasts: number; lean_up: number; lean_down: number;
    verdict: { reliable: boolean; reason: string };
  } | null;
  other_markets?: { market: string; name: string; index_proxy: string; change_pct: number | null; date: string | null }[];
};

export type Headline = {
  id: number; symbol: string | null; title: string; publisher: string | null; url: string; published_at: string; source: string;
  image_url: string | null; // the article's own picture; null when it has none or only a logo
  move?: { session: string; change_pct: number }; // the stock's last daily close-to-close move
  agents?: { as_of: string; total: number; bullish: number; bearish: number }; // latest weekly outlook votes
  earnings?: string; // an earnings date within 3 days back / 7 days ahead
};
export type HeadlinesResponse = {
  market: string; symbol: string | null; items: Headline[]; refreshed_at: string | null; refresh_error: string | null; note: string;
};
export type CorporateEvent = {
  symbol: string; kind: "earnings" | "ex_dividend"; date: string; amount: number | null;
  details: Record<string, string | null>; source: string; fetched_at: string;
};
export type CalendarResponse = {
  market: string; from: string; to: string; events: CorporateEvent[]; refreshed_at: string | null; coverage: string; disclaimer: string;
};

export type Role = "super_admin" | "admin" | "user";
export type User = { id: number; email: string; name: string; is_admin?: boolean; role?: Role };
export type AdminOverview = {
  users: { id: number; email: string; name: string; created_at: string; role: Role; live_sessions: number }[];
  pipeline: { market: string; instruments: number; last_ok_at: string | null; errors_24h: number;
    recent_errors: { symbol: string; at: string; report: unknown }[] }[];
  as_of: string;
};

export type AgentRecord = {
  weeks: number; per_year_pct: number; t_stat: number; weeks_right: number; picks_beat_spy: number;
  by_year_pct: Record<string, number>;
};
export type Agent = { key: string; name: string; idea: string; weight: number; ic: number; ic_t: number; up: AgentRecord; down: AgentRecord };
export type OutlookStock = {
  symbol: string; close: number; score: number; week_change_pct: number;
  votes: Record<string, number>; bullish: string[]; bearish: string[];
};
export type MarketAgent = {
  level: number; checks: Record<string, boolean>; labels: Record<string, string>;
  record: { level: string; weeks: number; spy_avg_week_pct: number | null; spy_up_share: number | null }[];
  spy_up_share_all: number; spy_avg_week_pct_all: number;
};
export type Outlook =
  | { available: false; reason: string }
  | {
      available: true; is_stale: boolean; as_of: string; window_end: string; horizon_sessions: number; made_at: string;
      stocks_scored: number; track_from: string; track_to: string; disclaimer: string;
      agents: Agent[]; judge: { up: AgentRecord; down: AgentRecord }; market: MarketAgent;
      up: OutlookStock[]; down: OutlookStock[]; watch_total: number;
      watch: { symbol: string; earnings_date: string; timing: string | null; on_list: "up" | "down" | null }[];
    };
export type StockAgents =
  | { available: false; reason: string }
  | (OutlookStock & {
      available: true; as_of: string; window_end: string; stocks_scored: number; rank: number; disclaimer: string;
      agents: Pick<Agent, "key" | "name" | "idea" | "weight" | "up">[]; judge: { up: AgentRecord; down: AgentRecord };
    });

export type BriefingStock = { symbol: string; p_up: number; lean: string; last_close: number; range_90: [number, number]; typical_move_pct: number };
export type Briefing =
  | { available: false; market: string; reason: string }
  | {
      available: true; market: string; as_of_session: string; target_session: string; model: string;
      index: (BriefingStock & { name: string; last_move?: { session: string; change_pct: number } }) | null;
      breadth: { stocks: number; lean_up: number };
      leans_up: BriefingStock[]; leans_down: BriefingStock[];
      record: { backtest_accuracy: number; always_up_accuracy: number; range_coverage_90: number; backtest_days: number;
        verdict: string; live_90d_accuracy: number | null; live_90d_n: number | null };
      earnings: CorporateEvent[];
      weekly: null | { as_of: string; window_end: string; agents: number; market_level: number;
        market_checks: Record<string, boolean>; market_labels: Record<string, string>;
        judge_up_per_year_pct: number; judge_up_weeks_right: number;
        up: { symbol: string; close: number; week_change_pct: number; agree: number }[];
        down: { symbol: string; close: number; week_change_pct: number; agree: number }[] };
      summary: string[]; disclaimer: string;
    };
export type ChatTurn = { role: "user" | "assistant"; content: string };
export type StockNote =
  | { available: false; reason: string }
  | { available: true; symbol: string; as_of_session: string; disclaimer: string;
      lines: { kind: "what" | "why" | "history" | "model" | "money" | "when"; text: string;
        links?: { title: string; source: string; url: string; at: string }[] }[] };

export type WatchAlert = { kind: "earnings" | "dividend" | "big_move" | "outside_range"; level: "watch" | "info"; date: string; text: string };
export type Watchlist = {
  market: string;
  alerts: (WatchAlert & { symbol?: string })[];
  items: { symbol: string; close: number | null; session: string | null; alerts: number;
    move: { session: string; change_pct: number } | null; agents: { total: number; bullish: number; bearish: number } | null;
    next: { session: string; p_up: number; range: [number, number] } | null }[];
};
export type Practice = {
  market: string; starting_cash: number; cash: number; invested: number; total: number; gain: number; gain_pct: number;
  started_at: string; note: string;
  benchmark: { symbol: string; from: string; value: number } | null;
  positions: { symbol: string; shares: number; avg_cost: number; price: number | null; session: string | null;
    value: number | null; gain: number | null; gain_pct: number | null; normal_day_swing: number | null }[];
  trades: { id: number; symbol: string; side: "buy" | "sell"; shares: number; price: number; session: string; made_at: string;
    context: { forecast?: { for: string; p_up: number; range: [number, number] }; agents?: { total: number; bullish: number; bearish: number };
      move?: { change_pct: number } } }[];
};

export type Health =
  | { available: false; reason: string }
  | { available: true; symbol: string; as_of_session: string; fiscal_year_end: string | null; source: string; note: string;
      checks: { key: string; label: string; value: string; level: "good" | "ok" | "weak" | "neutral"; text: string }[] };
export type Heatmap =
  | { available: false; reason: string }
  | { available: true; market: string; session: string; summary: string; grouping: string;
      tiles: { group: string; stocks: number; avg: number; up: number;
        best: { symbol: string; change_pct: number }[]; worst: { symbol: string; change_pct: number }[] }[] };
export type StarterLists = {
  market: string; note: string;
  lists: { key: string; title: string; how: string; total: number;
    items: { symbol: string; detail: string; change_pct: number | null }[] }[];
};
export type EmailAlerts = { enabled: boolean; email: string; configured: boolean };
