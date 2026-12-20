"""Backtests, live predictions, scoring and the accuracy tracker."""

import logging
from datetime import datetime, timedelta

import numpy as np
import pandas as pd
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.forecasting.dataset import FEATURE_COLUMNS, FEATURES, GROUPS, HORIZONS, load_dataset
from app.forecasting.evaluation import evaluate, move_range, price_range, verdict, walk_forward
from app.forecasting.models import VERSIONS, Forecaster, horizon_of, version
from app.models import CompanyProfile, Instrument, ModelRun, Prediction, PredictionOutcome, PriceBar
from app.markets import MARKETS
from app.services.companies import group_of, listings
from app.studies import fundamentals as fu
from app.services.feeds import COVERAGE, list_events
from app.services.validation import CalendarCoverageError, get_calendar, last_completed_session

log = logging.getLogger(__name__)
MIN_TRAIN_SESSIONS, STEP = 504, 63  # retrain every quarter in the backtest: 500 stocks x 16 years is ~2M rows
MAX_TRAIN_ROWS = 400_000  # random sample of the past per retrain, so a backtest finishes in minutes
TARGETS = {"1d": "next-session close > this close", "oc": "next-session close > next-session open"}
FACTOR_STUDY = "factor-study-v3"


def run_backtest(session: Session, market: str = "US", data: pd.DataFrame | None = None) -> dict:
    """Walk-forward backtest of every method and both forecast types; stores one ModelRun per model version."""
    data = load_dataset(session, market) if data is None else data
    if data["date"].nunique() <= MIN_TRAIN_SESSIONS + STEP:
        raise ValueError(f"Need more than {MIN_TRAIN_SESSIONS + STEP} sessions of stored history to backtest")
    results = {}
    for horizon in HORIZONS:
        base_brier = None
        for name in VERSIONS:  # base_rate first: the others are scored against it
            preds = walk_forward(data, name, MIN_TRAIN_SESSIONS, STEP, horizon, max_train_rows=MAX_TRAIN_ROWS)
            metrics = evaluate(preds, baseline_brier=base_brier)
            if name == "base_rate":
                base_brier = metrics["overall"]["brier"]
                metrics["overall"]["brier_skill_vs_base_rate"] = 0.0
            metrics["verdict"] = verdict(metrics["overall"])
            metrics["config"] = {"min_train_sessions": MIN_TRAIN_SESSIONS, "refit_every_sessions": STEP,
                                 "max_train_rows": MAX_TRAIN_ROWS, "window": "expanding", "features": FEATURE_COLUMNS,
                                 "target": TARGETS[horizon], "horizon": horizon}
            v = version(name, horizon)
            session.add(ModelRun(model_version=v, market=market, first_test_date=preds["date"].min(),
                                 last_test_date=preds["date"].max(), n_predictions=len(preds),
                                 symbols=sorted(preds["symbol"].unique().tolist()), metrics=metrics))
            session.commit()  # one at a time: a long run keeps what it finished
            results[v] = metrics
            log.info("backtest %s: %s", v, metrics["overall"])
    return results


def factor_study(session: Session, market: str = "US", data: pd.DataFrame | None = None, name: str = "logistic") -> dict:
    """Does each factor group help? Backtest the model with all features, then without each group.

    Helped = removing the group makes forecasts worse (higher Brier score) by more than ~2 standard errors,
    with the error measured per day (stocks on the same day move together, so rows are not independent).
    """
    data = load_dataset(session, market) if data is None else data
    out = {"model": VERSIONS[name], "groups": {g: f for g, f in GROUPS.items()}, "horizons": {}}
    for horizon in HORIZONS:
        run = lambda feats: walk_forward(data, name, MIN_TRAIN_SESSIONS, STEP, horizon, feats, MAX_TRAIN_ROWS)  # noqa: E731
        full = run(FEATURE_COLUMNS)
        err_full = (full["p_up"] - full["target_up"]) ** 2
        res = {"all": {"accuracy": round(float(((full["p_up"] >= 0.5) == (full["target_up"] == 1)).mean()), 4),
                       "brier": round(float(err_full.mean()), 6), "n": len(full)}}
        for group, feats in GROUPS.items():
            without = run([f for f in FEATURE_COLUMNS if f not in feats])
            diff = (without["p_up"] - without["target_up"]) ** 2 - err_full.to_numpy()  # same rows, same order
            daily = diff.groupby(without["date"].to_numpy()).mean()
            gain, se = float(daily.mean()), float(daily.std(ddof=1) / np.sqrt(len(daily)))
            acc = float(((without["p_up"] >= 0.5) == (without["target_up"] == 1)).mean())
            res[group] = {"brier_gain": round(gain, 7), "se": round(se, 7), "accuracy_without": round(acc, 4),
                          "accuracy_gain_pts": round((res["all"]["accuracy"] - acc) * 100, 2),
                          "result": "helped" if gain > 2 * se else "hurt" if gain < -2 * se else "no clear effect"}
            log.info("factor study %s %s: %s", horizon, group, res[group])
        out["horizons"][horizon] = res
    full_dates = data["date"]
    session.add(ModelRun(model_version=FACTOR_STUDY, market=market, first_test_date=full_dates.min(),
                         last_test_date=full_dates.max(), n_predictions=out["horizons"]["1d"]["all"]["n"],
                         symbols=sorted(data["symbol"].unique().tolist()), metrics=out))
    session.commit()
    return out


def latest_factor_study(session: Session, market: str = "US") -> dict | None:
    run = session.scalar(select(ModelRun).where(ModelRun.model_version == FACTOR_STUDY, ModelRun.market == market)
                         .order_by(ModelRun.id.desc()).limit(1))
    return run and {"created_at": run.created_at.isoformat(), "first_date": run.first_test_date,
                    "last_date": run.last_test_date, "symbols": len(run.symbols), **run.metrics}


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
    if latest.empty or data["target_up"].notna().sum() == 0:
        return []
    ids = dict(session.execute(select(Instrument.symbol, Instrument.id).where(Instrument.market == market)).all())
    existing = set(session.execute(select(Prediction.instrument_id, Prediction.model_version)
                                   .where(Prediction.target_session == target)).all())
    created = []
    for horizon, (up, _, vol) in HORIZONS.items():
        train = data[data[up].notna()]  # every label here was known at the close of `as_of`
        if horizon == "1d":
            low, high = price_range(latest["close"], latest[vol])  # prices for the next close
        else:
            low, high = move_range(latest[vol])  # % move from the open: the open isn't known yet
        for name in VERSIONS:
            v = version(name, horizon)
            model = Forecaster(name).fit(train, train[up])
            probs, contribs = model.predict(latest), model.explain(latest)
            for i, row in latest.iterrows():
                if (ids[row["symbol"]], v) in existing or pd.isna(row[vol]):
                    continue
                features = {f: (None if pd.isna(row[f]) else round(float(row[f]), 4)) for f in FEATURE_COLUMNS}
                pred = Prediction(
                    instrument_id=ids[row["symbol"]], model_version=v, made_at=now, as_of_session=as_of,
                    target_session=target, horizon=horizon, p_up=round(float(probs[i]), 5), last_close=float(row["close"]),
                    range_low=round(float(low[i]), 4), range_high=round(float(high[i]), 4), train_rows=len(train),
                    inputs={"features": features, "contributions": {k: round(v, 5) for k, v in contribs[i].items()}},
                )
                session.add(pred)
                created.append(pred)
    session.commit()
    return created


def score_predictions(session: Session) -> int:
    """Attach outcomes to predictions whose target session now has a stored bar.
    Close-to-close: return vs the last close. Buy at open, sell at close ("oc"): return vs that day's open."""
    rows = session.execute(
        select(Prediction, PriceBar.open, PriceBar.close)
        .join(PriceBar, (PriceBar.instrument_id == Prediction.instrument_id)
              & (PriceBar.session_date == Prediction.target_session))
        .outerjoin(PredictionOutcome, PredictionOutcome.prediction_id == Prediction.id)
        .where(PredictionOutcome.prediction_id.is_(None))
    ).all()
    for pred, open_, close in rows:
        start = open_ if pred.horizon == "oc" else pred.last_close
        session.add(PredictionOutcome(prediction_id=pred.id, actual_close=close,
                                      actual_return_pct=round((close / start - 1) * 100, 5), went_up=close > start))
    session.commit()
    return len(rows)


def _in_range(p: Prediction, o: PredictionOutcome) -> bool:
    """1d ranges are prices for the close; oc ranges are % moves from the open."""
    if p.horizon == "oc":
        return p.range_low <= o.actual_return_pct <= p.range_high
    return p.range_low <= o.actual_close <= p.range_high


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
        "in_range": _in_range(p, o),
        "volatility_20d": p.inputs["features"].get("volatility_20d"),
        "mkt_dist_sma_50": p.inputs["features"].get("mkt_dist_sma_50"),
    } for p, o, sym, sector in rows])
    out = {}
    if df.empty:
        return out
    df[["volatility_20d", "mkt_dist_sma_50"]] = df[["volatility_20d", "mkt_dist_sma_50"]].astype(float)
    for v, g in df.groupby("model_version"):
        base_v = v.split("-")[0] == "base_rate"
        same = df[df["model_version"].str.startswith("base_rate") & (df["model_version"].map(horizon_of) == horizon_of(v))
                  & df["model_version"].str.endswith(v.rsplit("-", 1)[-1])]
        base_brier = float(np.mean((same["p_up"] - same["target_up"]) ** 2)) if len(same) and not base_v else None
        m = evaluate(g, baseline_brier=base_brier)
        m["verdict"] = verdict(m["overall"])
        out[v] = m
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
             "in_range": _in_range(p, o)} for p, o, sym in rows]


def latest_backtests(session: Session, market: str = "US") -> dict:
    newest = (select(ModelRun.model_version, func.max(ModelRun.id).label("id"))
              .where(ModelRun.market == market, ModelRun.model_version != FACTOR_STUDY)
              .group_by(ModelRun.model_version).subquery())
    runs = session.scalars(select(ModelRun).join(newest, ModelRun.id == newest.c.id)).all()
    return {r.model_version: {"created_at": r.created_at.isoformat(), "first_test_date": r.first_test_date,
                              "last_test_date": r.last_test_date, "n_predictions": r.n_predictions,
                              "symbols": r.symbols, **r.metrics} for r in runs}


def primary_model(backtests: dict, horizon: str = "1d") -> str:
    """The most skilful real model of one forecast type out-of-sample. The base rate is the bar to beat, never
    the one shown: it gives every stock the same chance. Pages say when the shown model doesn't beat it."""
    current = {version(n, horizon) for n in VERSIONS if n != "base_rate"}  # older versions no longer forecast
    ranked = sorted(((v, b) for v, b in backtests.items() if v in current),
                    key=lambda kv: -(kv[1]["overall"] or {}).get("brier_skill_vs_base_rate", -1))
    return ranked[0][0] if ranked else version("logistic", horizon)


def _factors(contributions: dict, features: dict, sign: int) -> list[dict]:
    items = sorted(((k, v) for k, v in contributions.items() if v * sign > 0), key=lambda kv: -abs(kv[1]))[:4]
    return [{"feature": k, "label": FEATURES[k], "value": features.get(k), "contribution": v} for k, v in items]


SIZES = [(200e9, "Giant"), (10e9, "Large"), (2e9, "Medium"), (0, "Small")]  # common US market-cap bands


def company_card(session: Session, inst: Instrument | None, symbol: str, market: str, forecasts: list[dict]) -> dict:
    """Who the company is, in facts: industry, size, and how much it usually moves. Nothing here is a forecast."""
    name, group = listings().get((symbol, market), ("", None))
    prof = session.get(CompanyProfile, inst.id) if inst else None
    out = {"name": name, "industry": prof.sic_description.capitalize() if prof and prof.sic_description else None,
           "group": group or (group_of(prof.sic) if prof else None), "market_cap": None, "size": None,
           "shares_date": None, "daily_move_pct": None, "risk": None}
    f = next((x for x in forecasts if x["horizon"] == "1d"), None)
    if f and f["features"].get("volatility_20d") is not None:
        daily = f["features"]["volatility_20d"] / np.sqrt(252)  # yearly % -> a typical day's move
        out["daily_move_pct"] = round(float(daily), 2)
        out["risk"] = "Calm" if daily < 1.3 else "Normal" if daily < 2.5 else "Wild"
    facts, splits = fu.load(symbol) if market == "US" else (None, [])
    if f and facts and facts.get("shares"):
        end, shares, _ = facts["shares"][-1]
        # an old share count gives a false size (see fundamentals.daily_features): only trust a recent one
        if (pd.Timestamp(f["as_of_session"]) - pd.Timestamp(end)).days <= 200:
            cap = shares * fu.split_factor_after(splits, end) * f["last_close"]
            out |= {"market_cap": round(cap), "size": next(n for lo, n in SIZES if cap >= lo), "shares_date": end}
    return out


def stock_forecast(session: Session, symbol: str, now: datetime, market: str = "US") -> dict:
    symbol = symbol.upper()
    inst = session.scalar(select(Instrument).where(Instrument.symbol == symbol, Instrument.market == market))
    backtests = latest_backtests(session, market)
    primaries = {h: primary_model(backtests, h) for h in HORIZONS}
    primary = primaries["1d"]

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
                "model_version": p.model_version, "is_primary": p.model_version in primaries.values(),
                "made_at": p.made_at.isoformat(), "as_of_session": p.as_of_session, "target_session": p.target_session,
                "horizon": p.horizon, "direction": "up" if p.p_up >= 0.5 else "down",
                "p_up": p.p_up, "p_down": round(1 - p.p_up, 5), "last_close": p.last_close,
                "range_90": {"low": p.range_low, "high": p.range_high, "unit": "pct_from_open" if p.horizon == "oc" else "price",
                             "method": "±1.645 × 20-day volatility, zero drift; check backtest coverage"},
                "features": feats, "contributions": contribs,
                "positive_factors": _factors(contribs, feats, 1), "negative_factors": _factors(contribs, feats, -1),
                "outcome": o and {"actual_close": o.actual_close, "actual_return_pct": o.actual_return_pct,
                                  "went_up": o.went_up},
            })
        forecasts.sort(key=lambda f: (f["horizon"] != "oc", not f["is_primary"], f["model_version"]))

    return {
        "symbol": symbol, "name": listings().get((symbol, market), ("", None))[0], "market": market, "primary_model": primary, "primary_models": primaries, "forecasts": forecasts,
        "exchange_timezone": str(get_calendar(MARKETS[market].calendar).tz),
        "company": company_card(session, inst, symbol, market, forecasts),
        "backtest": {v: {"overall": b["overall"], "verdict": b["verdict"], "this_symbol": b["by_symbol"].get(symbol),
                         "calibration": b.get("calibration", []),
                         "first_test_date": b["first_test_date"], "last_test_date": b["last_test_date"]}
                     for v, b in backtests.items()},
        "live_90d": {v: {"overall": m["overall"], "verdict": m["verdict"]}
                     for v, m in live_performance(session, now, 90, symbol, market).items()},
        "upcoming_events": list_events(session, market, now.date(), now.date() + timedelta(days=14), symbol),
        "upcoming_events_note": f"{COVERAGE[market]} Shown for context only: the models do not use scheduled events.",
        "feature_labels": FEATURES,
        "disclaimer": "Probabilities from a statistical model, not investment advice. Next-day stock direction is "
                      "close to random; check the out-of-sample record before giving any forecast weight.",
    }


def todays_predictions(session: Session, now: datetime, market: str = "US", horizon: str = "oc") -> dict:
    """The newest forecast of the best model of one type for every stock, most likely 'up' first."""
    backtests = latest_backtests(session, market)
    model = primary_model(backtests, horizon)
    target = session.scalar(select(func.max(Prediction.target_session)).join(Instrument)
                            .where(Instrument.market == market, Prediction.model_version == model))
    rows = session.execute(
        select(Prediction, Instrument.symbol).join(Instrument)
        .where(Instrument.market == market, Prediction.model_version == model, Prediction.target_session == target)
    ).all() if target else []
    names = listings()
    items = []
    for p, sym in rows:
        feats, contribs = p.inputs["features"], p.inputs["contributions"]
        low, high = ((p.range_low, p.range_high) if p.horizon == "oc"
                     else ((p.range_low / p.last_close - 1) * 100, (p.range_high / p.last_close - 1) * 100))
        items.append({"symbol": sym, "name": names.get((sym, market), ("", None))[0], "p_up": p.p_up, "last_close": p.last_close, "move_low_pct": round(low, 3),
                      "move_high_pct": round(high, 3), "as_of_session": p.as_of_session,
                      "up_reasons": [f["label"] for f in _factors(contribs, feats, 1)[:2]],
                      "down_reasons": [f["label"] for f in _factors(contribs, feats, -1)[:2]]})
    items.sort(key=lambda x: -x["p_up"])
    last = last_results(session, market, model)
    b = backtests.get(model, {})
    live = live_performance(session, now, 90, market=market).get(model)
    return {"market": market, "horizon": horizon, "model": model, "target_session": target,
            "made_at": rows[0][0].made_at.isoformat() if rows else None,
            "backtest": {"overall": b["overall"], "verdict": b["verdict"], "first_test_date": b["first_test_date"],
                         "last_test_date": b["last_test_date"], "symbols": len(b["symbols"])} if b else None,
            "live_90d": {"overall": live["overall"], "verdict": live["verdict"]} if live else None,
            "items": items, "last_results": last,
            "disclaimer": "Chances from a statistical model, not investment advice. Check its track record first."}


TOP = 15  # the "most likely to rise / fall" lists on the predictions page


def last_results(session: Session, market: str, model: str) -> dict | None:
    """How the newest checked day of one model went: its top picks each way, and every stock."""
    day = session.scalar(select(func.max(Prediction.target_session)).join(Instrument).join(PredictionOutcome)
                         .where(Instrument.market == market, Prediction.model_version == model))
    if not day:
        return None
    rows = session.execute(
        select(Prediction.p_up, Instrument.symbol, PredictionOutcome.went_up, PredictionOutcome.actual_return_pct)
        .join(Instrument).join(PredictionOutcome)
        .where(Instrument.market == market, Prediction.model_version == model, Prediction.target_session == day)
    ).all()
    rows = sorted(rows, key=lambda r: -r.p_up)
    names = listings()
    pick = lambda r: {"symbol": r.symbol, "name": names.get((r.symbol, market), ("", None))[0], "p_up": r.p_up,  # noqa: E731
                      "went_up": r.went_up, "return_pct": round(r.actual_return_pct, 2)}
    rise, fall = rows[:TOP], rows[-TOP:][::-1]
    return {"session": day, "n": len(rows), "right": sum((r.p_up >= 0.5) == r.went_up for r in rows),
            "rose": [pick(r) for r in rise], "rose_right": sum(r.went_up for r in rise),
            "fell": [pick(r) for r in fall], "fell_right": sum(not r.went_up for r in fall),
            "up_days": sum(r.went_up for r in rows)}
