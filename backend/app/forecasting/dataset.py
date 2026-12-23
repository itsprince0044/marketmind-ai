"""Feature/target dataset for next-session forecasts.

Row for (symbol, date t): features use only bars up to and including t (all indicators are
backward-looking rolling windows). Target: return from close t to close t+1, where t+1 must be the
very next exchange session. A forecast for row t is made after the close of t, before t+1 opens.
Second target ("oc", buy at the open, sell at the close): return from the open of t+1 to the close of t+1.
Third target ("5d", swing): return from close t to the close 5 sessions later.
Fourth target ("mv", calm or wild day): will the open-to-close move, either way, be bigger than this stock's own
typical one (the median size over the past year)? By construction about half of all days are.
Fifth ("mvo"): the same calm-or-wild question, asked again just after the open, when the opening jump is known.

v5 calm/wild inputs beyond the price features: whether the company's results come out that session or came out
the session before (SEC 8-K item 2.02 filing times, plus Nasdaq's calendar for reports due before the next open),
and, for "mvo" only, the opening jump of the stock and of the S&P 500.
v4 tested Bollinger, ATR, Stochastic, OBV, support/resistance, VIX, Treasury yields and industry moves as inputs:
none made direction forecasts better, so none are inputs. The VIX and the S&P 500 vs its
200-day average are kept as context columns (not inputs) for the careful-mode breakdown.

The one company-filing feature (share count change) comes from SEC XBRL facts, used only from the day after
the SEC received it, ranked against the other stocks on the same day (0 = lowest, 1 = highest).
v3 dropped the profit, sales, margin and debt features: the factor study (factor-study-v2) found that removing
them made forecasts better in both forecast types.
"""

from datetime import date, timedelta

import numpy as np
import pandas as pd
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.markets import MACRO, MARKETS
from app.models import CompanyProfile, CorporateEvent, Instrument, PriceBar
from app.services.indicators import add_indicators
from app.services.validation import get_calendar
from app.studies import fundamentals as fu

WARMUP = 252  # sessions dropped per symbol so every feature (incl. 52-week range) is defined

FEATURES = {  # name -> readable label
    "ret_1d": "Last day's price move (%)",
    "ret_5d": "Price move over 5 days (%)",
    "ret_20d": "Price move over 20 days (%)",
    "rsi_14": "Recent buying strength, 0 to 100 (RSI)",
    "macd_hist_pct": "Short-term trend (MACD, % of price)",
    "dist_sma_20": "Price vs its 20-day average (%)",
    "dist_sma_50": "Price vs its 50-day average (%)",
    "dist_sma_200": "Price vs its 200-day average (%)",
    "relative_volume": "Trading volume vs normal (×)",
    "volatility_20d": "How bumpy lately (yearly %)",
    "change_zscore": "Last move vs a typical day (× normal)",
    "pct_from_52w_high": "Below its 52-week high (%)",
    "pct_from_52w_low": "Above its 52-week low (%)",
    "oc_ret_1d": "Last day's open-to-close move (%)",
    "gap_1d": "Last day's opening jump (%)",
    "oc_vol_20d": "Typical open-to-close swing (yearly %)",
    "mkt_ret_1d": "S&P 500 last day (%)",
    "mkt_ret_5d": "S&P 500 over 5 days (%)",
    "mkt_dist_sma_50": "S&P 500 vs its 50-day average (%)",
    # company filings, ranked 0-1 against the day's other stocks
    "f_share_change": "Share count change, buybacks (rank)",
}
FUND = {"f_share_change": "share_change"}
EARN = {"earn_next": "Company results come out that day", "earn_just": "Company results came out the day before"}
GAP = {"open_gap": "Opening jump today (%)", "open_gap_abs": "Size of today's opening jump (%)",
       "open_gap_x": "Opening jump vs a typical day (×)", "mkt_gap": "S&P 500 opening jump today (%)",
       "mkt_gap_abs": "Size of the S&P 500's opening jump (%)"}
MOOD = {"mkt_wild": "Share of all stocks that moved a lot that day", "short_week": "Holiday week (market shut a weekday)"}
LABELS = FEATURES | EARN | GAP | MOOD | {"vix": "Market fear gauge (VIX)"}

# Which of the common "what moves a stock" factors each feature stands for. The factor page reads this.
GROUPS = {
    "Supply and demand": ["ret_1d", "ret_5d", "ret_20d", "dist_sma_20", "dist_sma_50", "dist_sma_200",
                          "pct_from_52w_high", "pct_from_52w_low", "oc_ret_1d", "gap_1d"],
    "Investor sentiment and market psychology": ["rsi_14", "macd_hist_pct", "change_zscore"],
    "Market liquidity and trading volume": ["relative_volume", "volatility_20d", "oc_vol_20d"],
    "Market cycles (bull and bear markets)": ["mkt_ret_1d", "mkt_ret_5d", "mkt_dist_sma_50"],
    "Dividends and share buybacks": ["f_share_change"],
}
HORIZONS = {  # what each forecast type predicts: (up/down label column, return column, volatility for its range)
    "1d": ("target_up", "target_return", "volatility_20d"),  # close today -> close next session
    "oc": ("target_oc_up", "target_oc_return", "oc_vol_20d"),  # open next session -> close next session
    "5d": ("target_5d_up", "target_5d_return", "volatility_20d"),  # close today -> close 5 sessions later
    "mv": ("target_mv_up", "target_oc_return", "oc_vol_20d"),  # size, not direction: "up" = a bigger move than typical
    "mvo": ("target_mv_up", "target_oc_return", "oc_vol_20d"),  # the same, forecast just after the open
}
DIRECTION = ("oc", "1d", "5d")  # the forecast types that say up or down
SESSIONS = {"1d": 1, "oc": 1, "5d": 5, "mv": 1, "mvo": 1}  # sessions until a forecast's result is known
MARKET_COLUMNS = ["mkt_ret_1d", "mkt_ret_5d", "mkt_dist_sma_50", "mkt_dist_sma_200", "vix"]
FEATURE_COLUMNS = list(FEATURES)
EXTRA = [*EARN, *GAP, *MOOD]
# inputs per forecast type; earnings, the whole market's mood and opening jumps only helped calm/wild in testing
# (and the jump is only known after the open)
CALM_INPUTS = FEATURE_COLUMNS + list(EARN) + list(MOOD) + ["vix"]
INPUTS = {"mv": CALM_INPUTS, "mvo": CALM_INPUTS + list(GAP)}
COLUMNS = ["symbol", "sector", "date", "close", *FEATURE_COLUMNS, *EXTRA, "mkt_dist_sma_200", "vix", "typical_oc", "target_return", "target_up",
           "target_oc_return", "target_oc_up", "target_5d_return", "target_5d_up", "target_mv_up"]


def symbol_features(bars: pd.DataFrame, calendar_code: str = "XNYS") -> pd.DataFrame:
    """bars: date, open, high, low, close, volume for one symbol, oldest first."""
    d = add_indicators(bars).reset_index(drop=True)
    f = pd.DataFrame({"date": d["date"], "close": d["close"]})
    f["ret_1d"] = d["change_pct"]
    f["ret_5d"] = d["close"].pct_change(5) * 100
    f["ret_20d"] = d["return_20d"]
    f["rsi_14"] = d["rsi_14"]
    f["macd_hist_pct"] = d["macd_hist"] / d["close"] * 100
    for n in (20, 50, 200):
        f[f"dist_sma_{n}"] = (d["close"] / d[f"sma_{n}"] - 1) * 100
    for col in ("relative_volume", "volatility_20d", "change_zscore", "pct_from_52w_high", "pct_from_52w_low"):
        f[col] = d[col]
    oc = (d["close"] / d["open"] - 1) * 100
    f["oc_ret_1d"] = oc
    f["gap_1d"] = (d["open"] / d["close"].shift(1) - 1) * 100
    f["oc_vol_20d"] = np.log1p(oc / 100).rolling(20).std() * np.sqrt(252) * 100
    next_open = d["open"].shift(-1)  # an "mvo" input only: known just after the next session opens

    f["typical_oc"] = oc.abs().rolling(252, min_periods=120).median()  # known at t: the bar the "mv" target must clear

    # target: next stored bar, only if it is the next exchange session (a gap would mix horizons)
    cal = get_calendar(calendar_code)
    next_date, next_close = d["date"].shift(-1), d["close"].shift(-1)
    sessions = cal.sessions_in_range(pd.Timestamp(d["date"].iloc[0]), pd.Timestamp(d["date"].iloc[-1]))
    expected_next = dict(zip((s.date() for s in sessions[:-1]), (s.date() for s in sessions[1:])))
    valid = [n == expected_next.get(t) for t, n in zip(d["date"], next_date)]
    f["target_return"] = ((next_close / d["close"] - 1) * 100).where(valid)
    f["target_up"] = (f["target_return"] > 0).astype(float).where(f["target_return"].notna())
    f["target_oc_return"] = oc.shift(-1).where(valid)
    f["open_gap"] = ((next_open / d["close"] - 1) * 100).where(valid)
    f["target_oc_up"] = (f["target_oc_return"] > 0).astype(float).where(f["target_oc_return"].notna())
    f["target_mv_up"] = (f["target_oc_return"].abs() > f["typical_oc"]).astype(float).where(
        f["target_oc_return"].notna() & f["typical_oc"].notna())
    # swing: the bar 5 rows on must be the 5th next session (no missing days in between)
    after = {t: n for t, n in zip((s.date() for s in sessions[:-5]), (s.date() for s in sessions[5:]))}
    valid5 = [n == after.get(t) for t, n in zip(d["date"], d["date"].shift(-5))]
    f["target_5d_return"] = ((d["close"].shift(-5) / d["close"] - 1) * 100).where(valid5)
    f["target_5d_up"] = (f["target_5d_return"] > 0).astype(float).where(f["target_5d_return"].notna())
    return f


def gap_inputs(f: pd.DataFrame) -> pd.DataFrame:
    """The opening-jump inputs from open_gap and mkt_gap (one place, for the dataset and for the live forecast)."""
    return f.assign(open_gap_abs=f["open_gap"].abs(), open_gap_x=(f["open_gap"].abs() / f["typical_oc"]).clip(upper=50),
                    mkt_gap_abs=f["mkt_gap"].abs())


def reaction_days(session: Session, market: str) -> dict[str, set]:
    """Per symbol, the sessions whose prices react to a results report: SEC filing times ("results", stored as the
    reacting session) and Nasdaq's calendar ("earnings": before the open = that day, after the close = the next)."""
    out: dict[str, set] = {}
    cal = get_calendar(MARKETS[market].calendar)
    rows = session.execute(select(Instrument.symbol, CorporateEvent.kind, CorporateEvent.event_date, CorporateEvent.details)
                           .join(Instrument).where(Instrument.market == market, CorporateEvent.kind.in_(("results", "earnings"))))
    for sym, kind, day, details in rows:
        timing = (details or {}).get("timing")
        if kind == "earnings" and timing not in ("before the open", "after the close"):
            continue  # time not given: the SEC filing tells us the night it comes out
        if kind == "earnings" and timing == "after the close" and cal.is_session(pd.Timestamp(day)):
            day = cal.next_session(pd.Timestamp(day)).date()
        out.setdefault(sym, set()).add(day)
    return out


def add_earnings(f: pd.DataFrame, days: set, calendar_code: str) -> pd.DataFrame:
    cal = get_calendar(calendar_code)
    sessions = cal.sessions_in_range(pd.Timestamp(f["date"].iloc[0]), cal.next_session(pd.Timestamp(f["date"].iloc[-1])))
    nxt = dict(zip((s.date() for s in sessions[:-1]), (s.date() for s in sessions[1:])))
    return f.assign(earn_just=f["date"].isin(days).astype(float), earn_next=f["date"].map(nxt).isin(days).astype(float))


def add_filings(f: pd.DataFrame, symbol: str) -> pd.DataFrame:
    """Company-filing values for one symbol's rows (NaN where there are no SEC facts on disk)."""
    facts, splits = fu.load(symbol)
    if facts is None:
        return f.assign(**{k: np.nan for k in FUND})
    daily = fu.daily_features(f[["date", "close"]].assign(date=pd.to_datetime(f["date"])), facts, splits)
    out = f.reset_index(drop=True)
    for k, col in FUND.items():
        out[k] = daily[col].to_numpy()
    return out


def market_features(bars: pd.DataFrame, vix: pd.DataFrame | None = None) -> pd.DataFrame:
    """bars: the index ETF. vix: date/close of "^VIX" where stored (US only)."""
    d = add_indicators(bars)
    out = pd.DataFrame({
        "date": d["date"],
        "mkt_ret_1d": d["change_pct"],
        "mkt_ret_5d": d["close"].pct_change(5) * 100,
        "mkt_dist_sma_50": (d["close"] / d["sma_50"] - 1) * 100,
        "mkt_dist_sma_200": (d["close"] / d["sma_200"] - 1) * 100,
    })
    v = vix.set_index("date")["close"] if vix is not None and len(vix) else pd.Series(dtype=float)
    out["vix"] = v.reindex(out["date"]).ffill(limit=3).to_numpy()
    return out


def short_weeks(dates, calendar_code: str) -> dict:
    """Per date: 1.0 if the NEXT session falls in a week with a weekday holiday (quiet, thin trading), else 0.0."""
    cal = get_calendar(calendar_code)
    days = pd.to_datetime(pd.Series(sorted(dates)))
    sessions = cal.sessions_in_range(days.iloc[0] - pd.Timedelta(days=7), min(days.iloc[-1] + pd.Timedelta(days=21), cal.last_session)).tz_localize(None)
    per_week = pd.Series(1, index=sessions).groupby(sessions.to_period("W")).transform("size")
    nxt = pd.Series(sessions[1:], index=sessions[:-1])
    return {d.date(): float(per_week[nxt[d]] < 5) if d in nxt.index else np.nan for d in days}


def load_dataset(session: Session, market: str = "US", sessions: int | None = None) -> pd.DataFrame:
    """All symbols in `market` with enough history, for the newest `sessions` sessions (None = all stored). Columns: symbol, sector, date, close, features, targets."""
    newest = session.scalar(select(func.max(PriceBar.session_date)).join(Instrument).where(Instrument.market == market))
    # WARMUP extra sessions feed the averages of the first day kept; a year has ~252 sessions, 30 days are spare
    since = (newest - timedelta(days=(sessions + WARMUP) * 366 // 252 + 30)) if sessions and newest else date.min
    rows = session.execute(
        select(Instrument.symbol, Instrument.calendar_code, CompanyProfile.sic_description, PriceBar.session_date,
               PriceBar.open, PriceBar.high, PriceBar.low, PriceBar.close, PriceBar.volume)
        .join(PriceBar, PriceBar.instrument_id == Instrument.id)
        .outerjoin(CompanyProfile, CompanyProfile.instrument_id == Instrument.id)
        .where(Instrument.market == market, PriceBar.session_date >= since)
        .order_by(Instrument.symbol, PriceBar.session_date)
    ).all()
    raw = pd.DataFrame(rows, columns=["symbol", "calendar", "sector", "date", "open", "high", "low", "close", "volume"])
    vix = raw.loc[raw["symbol"] == "^VIX", ["date", "close"]]
    raw = raw[~raw["symbol"].isin(MACRO)]  # market series, not stocks
    if raw.empty:
        return pd.DataFrame(columns=COLUMNS)

    mkt = raw[raw["symbol"] == MARKETS[market].index_proxy]  # SPY for the US, ISF for the UK, ...
    mkt_f = market_features(mkt.reset_index(drop=True), vix) if len(mkt) > 50 else None
    reacts = reaction_days(session, market)
    frames = []
    for symbol, g in raw.groupby("symbol"):
        if len(g) <= WARMUP + 20:
            continue
        f = symbol_features(g.reset_index(drop=True), g["calendar"].iloc[0]).iloc[WARMUP:]
        f = f.merge(mkt_f, on="date", how="left") if mkt_f is not None else f.assign(**{c: np.nan for c in MARKET_COLUMNS})
        f = add_filings(f, symbol) if market == "US" else f.assign(**{k: np.nan for k in FUND})
        f = add_earnings(f, reacts.get(symbol, set()), g["calendar"].iloc[0])
        frames.append(f.assign(symbol=symbol, sector=g["sector"].iloc[0] or "Unknown"))
    if not frames:
        return pd.DataFrame(columns=COLUMNS)
    out = pd.concat(frames, ignore_index=True)
    index_gap = out.loc[out["symbol"] == MARKETS[market].index_proxy].set_index("date")["open_gap"]
    out = gap_inputs(out.assign(mkt_gap=out["date"].map(index_gap)))
    out["mkt_wild"] = (out["oc_ret_1d"].abs() > out["typical_oc"]).groupby(out["date"]).transform("mean")
    out["short_week"] = out["date"].map(short_weeks(out["date"].unique(), MARKETS[market].calendar))
    if sessions:
        out = out[out["date"].isin(np.sort(out["date"].unique())[-sessions:])].reset_index(drop=True)
    out[FEATURE_COLUMNS + EXTRA] = out[FEATURE_COLUMNS + EXTRA].replace([np.inf, -np.inf], np.nan)
    out[list(FUND)] = out.groupby("date")[list(FUND)].rank(pct=True)  # vs the same day's other stocks
    out[FEATURE_COLUMNS + EXTRA] = out[FEATURE_COLUMNS + EXTRA].astype("float32")
    out[["mkt_dist_sma_200", "vix"]] = out[["mkt_dist_sma_200", "vix"]].astype("float32")  # ~2.5M rows: halve the memory
    return out[COLUMNS]
