"""Backtests, live predictions, scoring and the accuracy tracker."""

import logging
from datetime import datetime, timedelta

import numpy as np
import pandas as pd
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.forecasting.dataset import FEATURE_COLUMNS, FEATURES, load_dataset
from app.forecasting.evaluation import evaluate, price_range, verdict, walk_forward
from app.forecasting.models import VERSIONS, Forecaster
from app.models import CompanyProfile, Instrument, ModelRun, Prediction, PredictionOutcome, PriceBar
from app.markets import MARKETS
from app.services.feeds import COVERAGE, list_events
from app.services.validation import CalendarCoverageError, get_calendar, last_completed_session

log = logging.getLogger(__name__)
MIN_TRAIN_SESSIONS, STEP = 504, 21


def run_backtest(session: Session, market: str = "US") -> dict:
    """Walk-forward backtest of every method on all stored data; stores one ModelRun per method."""
    data = load_dataset(session, market)
    if data["date"].nunique() <= MIN_TRAIN_SESSIONS + STEP:
        raise ValueError(f"Need more than {MIN_TRAIN_SESSIONS + STEP} sessions of stored history to backtest")
    results, base_brier = {}, None
    for name in VERSIONS:  # base_rate first: the others are scored against it
        preds = walk_forward(data, name, MIN_TRAIN_SESSIONS, STEP)
        metrics = evaluate(preds, baseline_brier=base_brier)
        if name == "base_rate":
            base_brier = metrics["overall"]["brier"]
            metrics["overall"]["brier_skill_vs_base_rate"] = 0.0
        metrics["verdict"] = verdict(metrics["overall"])
        metrics["config"] = {"min_train_sessions": MIN_TRAIN_SESSIONS, "refit_every_sessions": STEP,
                             "window": "expanding", "features": FEATURE_COLUMNS, "target": "next-session close > close"}
        session.add(ModelRun(model_version=VERSIONS[name], market=market, first_test_date=preds["date"].min(),
                             last_test_date=preds["date"].max(), n_predictions=len(preds),
                             symbols=sorted(preds["symbol"].unique().tolist()), metrics=metrics))
        results[VERSIONS[name]] = metrics
        log.info("backtest %s: %s", VERSIONS[name], metrics["overall"])
    session.commit()
    return results


def predict_next(session: Session, now: datetime, market: str = "US") -> list[Prediction]:
    """Forecast the next session for every symbol with current data. Must run after the close and before the open."""
    cal_code = MARKETS[market].calendar
    cal = get_calendar(cal_code)
    as_of = last_completed_session(cal_code, now)
    if as_of is None or pd.Timestamp(as_of) >= cal.last_session:
        raise CalendarCoverageError(f"The {cal_code} calendar has no session after {as_of} to forecast")
    target = cal.next_session(pd.Timestamp(as_of)).date()
    if now >= cal.session_open(pd.Timestamp(target)):
        raise ValueError(f"Too late: the {target} session has already opened")

    data = load_dataset(session, market)
    latest = data.sort_values("date").groupby("symbol").tail(1)
    latest = latest[latest["date"] == as_of].reset_index(drop=True)  # stale symbols get no forecast
    train = data[data["target_up"].notna()]  # every label here was known at the close of `as_of`
    if latest.empty or train.empty:
        return []
    ids = dict(session.execute(select(Instrument.symbol, Instrument.id).where(Instrument.market == market)).all())
    existing = set(session.execute(select(Prediction.instrument_id, Prediction.model_version)
                                   .where(Prediction.target_session == target)).all())
    low, high = price_range(latest["close"], latest["volatility_20d"])
    created = []
    for name, version in VERSIONS.items():
        model = Forecaster(name).fit(train, train["target_up"])
        probs, contribs = model.predict(latest), model.explain(latest)
        for i, row in latest.iterrows():
            if (ids[row["symbol"]], version) in existing or pd.isna(row["volatility_20d"]):
                continue
            features = {f: (None if pd.isna(row[f]) else round(float(row[f]), 4)) for f in FEATURE_COLUMNS}
            pred = Prediction(
                instrument_id=ids[row["symbol"]], model_version=version, made_at=now, as_of_session=as_of,
                target_session=target, horizon="1d", p_up=round(float(probs[i]), 5), last_close=float(row["close"]),
                range_low=round(float(low[i]), 4), range_high=round(float(high[i]), 4), train_rows=len(train),
                inputs={"features": features, "contributions": {k: round(v, 5) for k, v in contribs[i].items()}},
            )
            session.add(pred)
            created.append(pred)
    session.commit()
    return created


def score_predictions(session: Session) -> int:
    """Attach outcomes to predictions whose target session now has a stored bar."""
    rows = session.execute(
        select(Prediction, PriceBar.close)
        .join(PriceBar, (PriceBar.instrument_id == Prediction.instrument_id)
              & (PriceBar.session_date == Prediction.target_session))
        .outerjoin(PredictionOutcome, PredictionOutcome.prediction_id == Prediction.id)
        .where(PredictionOutcome.prediction_id.is_(None))
    ).all()
    for pred, close in rows:
        session.add(PredictionOutcome(prediction_id=pred.id, actual_close=close,
                                      actual_return_pct=round((close / pred.last_close - 1) * 100, 5),
                                      went_up=close > pred.last_close))
    session.commit()
    return len(rows)


def live_performance(session: Session, now: datetime, window_days: int, symbol: str | None = None,
                     market: str = "US") -> dict:
    """Accuracy tracker over scored live forecasts whose target session is within the window."""
    query = (select(Prediction, PredictionOutcome, Instrument.symbol, CompanyProfile.sic_description)
             .join(PredictionOutcome, PredictionOutcome.prediction_id == Prediction.id)
             .join(Instrument, Instrument.id == Prediction.instrument_id)
             .outerjoin(CompanyProfile, CompanyProfile.instrument_id == Instrument.id)
             .where(Instrument.market == market, Prediction.target_session >= now.date() - timedelta(days=window_days)))
    if symbol:
        query = query.where(Instrument.symbol == symbol.upper())
    rows = session.execute(query).all()
    df = pd.DataFrame([{
        "model_version": p.model_version, "symbol": sym, "sector": sector or "Unknown", "target_session": p.target_session,
        "p_up": p.p_up, "target_up": float(o.went_up), "target_return": o.actual_return_pct,
        "in_range": p.range_low <= o.actual_close <= p.range_high,
        "volatility_20d": p.inputs["features"].get("volatility_20d"),
        "mkt_dist_sma_50": p.inputs["features"].get("mkt_dist_sma_50"),
    } for p, o, sym, sector in rows])
    out = {}
    if df.empty:
        return out
    df[["volatility_20d", "mkt_dist_sma_50"]] = df[["volatility_20d", "mkt_dist_sma_50"]].astype(float)
    base = df[df["model_version"] == VERSIONS["base_rate"]]
    base_brier = float(np.mean((base["p_up"] - base["target_up"]) ** 2)) if len(base) else None
    for version, g in df.groupby("model_version"):
        m = evaluate(g, baseline_brier=base_brier if version != VERSIONS["base_rate"] else None)
        m["verdict"] = verdict(m["overall"])
        out[version] = m
    return out


def recent_checks(session: Session, version: str, market: str = "US", limit: int = 12) -> list[dict]:
    """The newest scored live forecasts of one model, biggest moves first: what it said and what happened."""
    rows = session.execute(
        select(Prediction, PredictionOutcome, Instrument.symbol)
        .join(PredictionOutcome, PredictionOutcome.prediction_id == Prediction.id)
        .join(Instrument, Instrument.id == Prediction.instrument_id)
        .where(Instrument.market == market, Prediction.model_version == version)
        .order_by(Prediction.target_session.desc(), func.abs(PredictionOutcome.actual_return_pct).desc()).limit(limit)).all()
    return [{"symbol": sym, "target_session": p.target_session, "p_up": p.p_up, "said": "up" if p.p_up >= 0.5 else "down",
             "actual_return_pct": o.actual_return_pct, "went_up": o.went_up, "right": (p.p_up >= 0.5) == o.went_up,
             "in_range": p.range_low <= o.actual_close <= p.range_high} for p, o, sym in rows]


def latest_backtests(session: Session, market: str = "US") -> dict:
    newest = (select(ModelRun.model_version, func.max(ModelRun.id).label("id"))
              .where(ModelRun.market == market).group_by(ModelRun.model_version).subquery())
    runs = session.scalars(select(ModelRun).join(newest, ModelRun.id == newest.c.id)).all()
    return {r.model_version: {"created_at": r.created_at.isoformat(), "first_test_date": r.first_test_date,
                              "last_test_date": r.last_test_date, "n_predictions": r.n_predictions,
                              "symbols": r.symbols, **r.metrics} for r in runs}


def primary_model(backtests: dict) -> str:
    """The most skilful model out-of-sample (base rate if nothing beats it)."""
    ranked = sorted(backtests.items(), key=lambda kv: -(kv[1]["overall"] or {}).get("brier_skill_vs_base_rate", -1))
    return ranked[0][0] if ranked else VERSIONS["lightgbm"]


def _factors(contributions: dict, features: dict, sign: int) -> list[dict]:
    items = sorted(((k, v) for k, v in contributions.items() if v * sign > 0), key=lambda kv: -abs(kv[1]))[:4]
    return [{"feature": k, "label": FEATURES[k], "value": features.get(k), "contribution": v} for k, v in items]


def stock_forecast(session: Session, symbol: str, now: datetime, market: str = "US") -> dict:
    symbol = symbol.upper()
    inst = session.scalar(select(Instrument).where(Instrument.symbol == symbol, Instrument.market == market))
    backtests = latest_backtests(session, market)
    primary = primary_model(backtests)

    forecasts = []
    if inst:
        target = session.scalar(select(func.max(Prediction.target_session)).where(Prediction.instrument_id == inst.id))
        rows = session.execute(
            select(Prediction, PredictionOutcome).outerjoin(PredictionOutcome, PredictionOutcome.prediction_id == Prediction.id)
            .where(Prediction.instrument_id == inst.id, Prediction.target_session == target)
        ).all() if target else []
        for p, o in rows:
            feats, contribs = p.inputs["features"], p.inputs["contributions"]
            forecasts.append({
                "model_version": p.model_version, "is_primary": p.model_version == primary,
                "made_at": p.made_at.isoformat(), "as_of_session": p.as_of_session, "target_session": p.target_session,
                "horizon": p.horizon, "direction": "up" if p.p_up >= 0.5 else "down",
                "p_up": p.p_up, "p_down": round(1 - p.p_up, 5), "last_close": p.last_close,
                "range_90": {"low": p.range_low, "high": p.range_high,
                             "method": "±1.645 × 20-day volatility, zero drift; check backtest coverage"},
                "positive_factors": _factors(contribs, feats, 1), "negative_factors": _factors(contribs, feats, -1),
                "outcome": o and {"actual_close": o.actual_close, "actual_return_pct": o.actual_return_pct,
                                  "went_up": o.went_up},
            })
        forecasts.sort(key=lambda f: (not f["is_primary"], f["model_version"]))

    return {
        "symbol": symbol, "market": market, "primary_model": primary, "forecasts": forecasts,
        "exchange_timezone": str(get_calendar(MARKETS[market].calendar).tz),
        "backtest": {v: {"overall": b["overall"], "verdict": b["verdict"], "this_symbol": b["by_symbol"].get(symbol),
                         "first_test_date": b["first_test_date"], "last_test_date": b["last_test_date"]}
                     for v, b in backtests.items()},
        "live_90d": {v: {"overall": m["overall"], "verdict": m["verdict"]}
                     for v, m in live_performance(session, now, 90, symbol, market).items()},
        "upcoming_events": list_events(session, market, now.date(), now.date() + timedelta(days=14), symbol),
        "upcoming_events_note": f"{COVERAGE[market]} Shown for context only: the models do not use scheduled events.",
        "disclaimer": "Probabilities from a statistical model, not investment advice. Next-day stock direction is "
                      "close to random; check the out-of-sample record before giving any forecast weight.",
    }
