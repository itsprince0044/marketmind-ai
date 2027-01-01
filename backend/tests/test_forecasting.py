from datetime import date, datetime, timezone

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.db import get_session
from app.forecasting.dataset import FEATURE_COLUMNS, FUND, GROUPS, MARKET_COLUMNS, WARMUP, load_dataset, short_weeks, symbol_features
from app.forecasting.evaluation import evaluate, verdict, walk_forward
from app.forecasting.service import (factor_study, latest_factor_study, live_performance, predict_next, recent_checks, recent_record,
                                    run_backtest, score_predictions, stock_forecast)
from app.main import app
from app.models import ModelRun, Prediction, PredictionOutcome
from app.services.ingestion import ingest_symbol
from app.services.validation import get_calendar
from conftest import FakeProvider, make_rows

# ~1380 real NYSE sessions; prices below are SYNTHETIC
SESSIONS = [s.date() for s in get_calendar("XNYS").sessions_in_range("2020-01-02", "2025-06-30")]
AFTER_CLOSE = datetime(2025, 7, 1, 0, 0, tzinfo=timezone.utc)  # 20:00 New York, 30 Jun


def random_walk(n=len(SESSIONS), seed=0):
    return 100 * np.exp(np.cumsum(np.random.default_rng(seed).normal(0, 0.01, n)))


def mean_reverting(n=len(SESSIONS), seed=1):
    """Planted pattern: 75% of sessions move opposite to the previous one."""
    rng = np.random.default_rng(seed)
    r = [0.01]
    for _ in range(n - 1):
        flip = rng.random() < 0.75
        r.append(-np.sign(r[-1]) * abs(rng.normal(0, 0.01)) if flip else np.sign(r[-1]) * abs(rng.normal(0, 0.01)))
    return 100 * np.exp(np.cumsum(r))


def bars(closes, sessions=SESSIONS):
    rows = make_rows(list(closes), sessions=sessions)
    return pd.DataFrame([{"date": date.fromisoformat(r["date"]), **{k: float(r[k]) for k in ("open", "high", "low", "close", "volume")}}
                         for r in rows])


def dataset(closes, symbol="TEST"):
    f = symbol_features(bars(closes)).iloc[WARMUP:]
    return f.assign(symbol=symbol, sector="Test", sector_ret_1d=np.nan, sector_ret_5d=np.nan,
                    **{k: np.nan for k in [*MARKET_COLUMNS, *FUND]})


# ---- leakage guards ----

def test_features_ignore_the_future():
    b = bars(random_walk())
    cut = 900
    changed = b.copy()
    changed.loc[cut + 1:, ["open", "high", "low", "close"]] *= 3  # rewrite everything after `cut`
    before, after = symbol_features(b), symbol_features(changed)
    price_cols = FEATURE_COLUMNS[:16]  # every price feature, incl. open-to-close ones
    pd.testing.assert_frame_equal(before.loc[:cut, price_cols], after.loc[:cut, price_cols])
    # only the targets of row `cut` (which look one session ahead) may change
    assert before.loc[cut, "target_return"] != after.loc[cut, "target_return"]
    for col in ("target_return", "target_oc_return"):
        assert before.loc[cut - 1, col] == after.loc[cut - 1, col]


def test_open_to_close_target_is_the_next_sessions_own_move():
    b = bars(random_walk())
    f = symbol_features(b)
    i = 500
    assert f.loc[i, "target_oc_return"] == pytest.approx((b.loc[i + 1, "close"] / b.loc[i + 1, "open"] - 1) * 100)
    assert f.loc[i, "target_oc_up"] == float(b.loc[i + 1, "close"] > b.loc[i + 1, "open"])
    assert f.loc[i + 1, "oc_ret_1d"] == pytest.approx((b.loc[i + 1, "close"] / b.loc[i + 1, "open"] - 1) * 100)


def test_every_feature_belongs_to_at_most_one_factor():
    listed = [f for feats in GROUPS.values() for f in feats]
    assert len(listed) == len(set(listed)) and set(listed) <= set(FEATURE_COLUMNS)


def test_target_requires_next_session():
    sessions = SESSIONS[:400] + SESSIONS[401:]  # one missing session
    f = symbol_features(bars(random_walk(len(sessions)), sessions=sessions))
    gap_row = f.index[f["date"] == SESSIONS[399]][0]
    assert pd.isna(f.loc[gap_row, "target_return"]) and pd.isna(f.loc[gap_row, "target_up"])
    assert f["target_return"].iloc[:-1].drop(gap_row).notna().all()
    assert pd.isna(f["target_return"].iloc[-1])  # tomorrow is unknown


def test_walk_forward_trains_only_on_the_past():
    preds = walk_forward(dataset(random_walk()), "logistic")
    assert len(preds) > 300
    assert (preds["train_end"] < preds["date"]).all()
    recent = walk_forward(dataset(random_walk()), "logistic", train_sessions=300)
    assert set(recent["train_rows"]) == {300} and (recent["train_end"] < recent["date"]).all()  # only the newest 300
    oc = walk_forward(dataset(random_walk()), "logistic", horizon="oc")
    assert (oc["target_return"].to_numpy() == dataset(random_walk()).set_index("date").loc[oc["date"], "target_oc_return"].to_numpy()).all()


def test_random_walk_shows_no_skill():
    """If future information leaked into training, a random walk would look predictable."""
    data = dataset(random_walk(seed=3))
    base = evaluate(walk_forward(data, "base_rate"))["overall"]
    for name in ("logistic", "lightgbm"):
        m = evaluate(walk_forward(data, name), baseline_brier=base["brier"])
        assert m["overall"]["accuracy"] < m["overall"]["naive_accuracy"] + 0.06
        assert m["overall"]["brier_skill_vs_base_rate"] < 0.02
        assert verdict(m["overall"])["reliable"] is False


def test_planted_pattern_is_found():
    data = dataset(mean_reverting())
    base = evaluate(walk_forward(data, "base_rate"))["overall"]
    for name in ("logistic", "lightgbm"):
        m = evaluate(walk_forward(data, name), baseline_brier=base["brier"])["overall"]
        assert m["accuracy"] > 0.65 and m["brier_skill_vs_base_rate"] > 0.05
        assert verdict(m)["reliable"] is True


# ---- metrics ----

def test_evaluate_metrics():
    preds = pd.DataFrame({"p_up": [0.8, 0.8, 0.2, 0.2] * 100, "target_up": [1.0, 0.0, 0.0, 0.0] * 100,
                          "target_return": [1.0, -1.0, -2.0, -1.0] * 100, "in_range": [True, True, True, False] * 100,
                          "symbol": ["A", "B"] * 200})
    m = evaluate(preds, baseline_brier=0.25)
    o = m["overall"]
    assert o["accuracy"] == 0.75 and o["up_rate"] == 0.25 and o["naive_accuracy"] == 0.75
    assert o["brier"] == pytest.approx((0.04 + 0.64 + 0.04 + 0.04) / 4)
    assert o["precision_up"] == 0.5 and o["recall_up"] == 1.0
    assert o["range_coverage_90"] == 0.75 and o["mae_return_pct"] == 1.25
    assert o["brier_skill_vs_base_rate"] == pytest.approx(1 - 0.19 / 0.25)
    assert [c["observed_up_rate"] for c in m["calibration"]] == [0.0, 0.5]
    assert set(m["by_symbol"]) == {"A", "B"}
    assert verdict(o)["reliable"] is False  # accuracy equals always guessing "down"


def test_one_lucky_day_is_not_an_edge():
    """500 stocks rising together on a few days are a few results, not thousands."""
    rng = np.random.default_rng(0)
    days = pd.DataFrame({"date": np.repeat(np.arange(200), 100), "target_up": np.repeat((rng.random(200) < 0.5) * 1.0, 100)})
    days["p_up"] = np.repeat(np.where(rng.random(200) < 0.5, 0.52, 0.48), 100)  # one guess for the whole market
    m = evaluate(days.assign(target_return=0.0, in_range=True))["overall"]
    assert m["days"] == 200 and m["accuracy_ci95"] == pytest.approx(1.96 * 0.5 / np.sqrt(200), abs=0.005)
    assert verdict({**m, "accuracy": m["naive_accuracy"] + 0.03, "brier_skill_vs_base_rate": 0.01})["reliable"] is False
    assert verdict({**m, "days": 5, "accuracy": 1.0, "brier_skill_vs_base_rate": 0.01})["reliable"] is False


# ---- live forecasts in the database ----

def with_opens(closes, seed=5):
    """Rows whose open is a little off the close, so open-to-close moves are not all zero."""
    c = list(closes)
    o = [x * (1 + e) for x, e in zip(c, np.random.default_rng(seed).normal(0, 0.005, len(c)))]
    return dict(closes=c, opens=o)


@pytest.fixture
def stored(db):
    provider = FakeProvider({"AAA": make_rows(**with_opens(random_walk()), sessions=SESSIONS),
                             "SPY": make_rows(**with_opens(random_walk(seed=9)), sessions=SESSIONS)})
    for s in ("AAA", "SPY"):
        ingest_symbol(db, provider, s, now=AFTER_CLOSE)
    return db, provider


def test_calendar_end_skips_only_the_forecasts_past_it(stored, monkeypatch):
    db, _ = stored
    cal = get_calendar("XNYS")
    monkeypatch.setattr(type(cal), "last_session", property(lambda self: pd.Timestamp("2025-07-03")))  # 3 sessions on
    preds = predict_next(db, AFTER_CLOSE)
    assert {p.horizon for p in preds} == {"1d", "oc", "mv"}  # 5-day swing would land after the calendar ends


def test_predict_score_and_track(stored):
    db, provider = stored
    preds = predict_next(db, AFTER_CLOSE)
    assert len(preds) == 34  # 2 symbols x (5 models x 3 up/down types + 2 calm/wild)
    p = next(p for p in preds if p.model_version == "lightgbm-v5")
    assert (p.as_of_session, p.target_session) == (date(2025, 6, 30), date(2025, 7, 1))
    assert p.range_low < p.last_close < p.range_high and 0 < p.p_up < 1
    assert set(p.inputs["features"]) == set(FEATURE_COLUMNS) and p.inputs["contributions"]
    oc = next(p for p in preds if p.model_version == "lightgbm-oc-v5")
    assert oc.horizon == "oc" and oc.range_low < 0 < oc.range_high  # % move from the open
    assert predict_next(db, AFTER_CLOSE) == []  # append-only: no duplicates

    with pytest.raises(ValueError, match="already opened"):
        predict_next(db, datetime(2025, 7, 1, 14, 0, tzinfo=timezone.utc))  # 10:00 New York

    assert score_predictions(db) == 0  # target bar not stored yet
    nxt = get_calendar("XNYS").sessions_in_range("2020-01-02", "2025-07-01")
    provider.data["AAA"] = make_rows(**with_opens(random_walk(len(nxt))), sessions=[s.date() for s in nxt])
    ingest_symbol(db, provider, "AAA", now=datetime(2025, 7, 2, tzinfo=timezone.utc))
    assert score_predictions(db) == 12  # 5 models x (1d, oc) + 2 calm/wild; swing forecasts wait for their 5th session
    assert db.scalar(select(func.count()).select_from(PredictionOutcome)) == 12
    bar = provider.data["AAA"][-1]
    aaa_oc = db.scalars(select(PredictionOutcome).join(Prediction).where(Prediction.model_version == "lightgbm-oc-v5")).one()
    assert aaa_oc.actual_return_pct == pytest.approx((float(bar["close"]) / float(bar["open"]) - 1) * 100, abs=1e-4)

    wild = db.execute(select(Prediction, PredictionOutcome).join(PredictionOutcome)
                      .where(Prediction.model_version == "lightgbm-mv-v5")).one()
    assert wild[1].went_up == (abs(wild[1].actual_return_pct) > wild[0].inputs["typical_pct"])  # size, not direction

    perf = live_performance(db, datetime(2025, 7, 2, tzinfo=timezone.utc), 30)
    assert perf["lightgbm-v5"]["overall"]["n"] == 1 and perf["lightgbm-oc-v5"]["overall"]["n"] == 1
    assert perf["lightgbm-v5"]["verdict"]["reliable"] is False  # one forecast proves nothing
    [day] = perf["lightgbm-v5"]["by_day"]
    assert day["n"] == 1 and day["right"] in (0, 1) and day["in_range"] in (0, 1)

    checks = recent_checks(db, "lightgbm-v5")
    assert len(checks) == 1 and checks[0]["symbol"] == "AAA"
    assert recent_record(db, "brandnew-v6")[0] == "random_forest-v5"  # no namesake: still never hides the real record
    assert checks[0]["right"] == ((checks[0]["said"] == "up") == checks[0]["went_up"])

    f = stock_forecast(db, "AAA", datetime(2025, 7, 2, tzinfo=timezone.utc))
    assert len(f["forecasts"]) == 15 and [x["horizon"] for x in f["forecasts"]][::5] == ["oc", "1d", "5d"]
    assert all(bool(x["outcome"]) == (x["horizon"] != "5d") for x in f["forecasts"])  # swing: checked 5 sessions on
    swing = next(x for x in f["forecasts"] if x["horizon"] == "5d")
    assert swing["target_session"] == date(2025, 7, 8)  # 5 NYSE sessions after 30 June (4 July is a holiday)
    assert next(x for x in f["forecasts"] if x["model_version"] == "ensemble-v5")["weights"]
    assert f["forecasts"][0]["horizon"] == "oc" and f["forecasts"][0]["range_90"]["unit"] == "pct_from_open"
    assert f["forecasts"][0]["positive_factors"] or f["forecasts"][0]["negative_factors"]
    assert f["move"]["p_wild"] == wild[0].p_up and f["trend"] in ("bull", "bear", "sideways")
    c = f["company"]  # synthetic symbol: no SEC facts, so no size; the daily move comes from its prices
    assert c["market_cap"] is None and c["daily_move_pct"] > 0 and c["risk"] in {"Steady", "Normal", "Bumpy"}

    from app.forecasting.service import last_results
    r = last_results(db, "US", "lightgbm-oc-v5")
    assert r["session"] == date(2025, 7, 1) and r["n"] == 1 and len(r["rose"]) == len(r["fell"]) == 1
    assert r["right"] == int((r["rose"][0]["p_up"] >= 0.5) == r["rose"][0]["went_up"])
    assert last_results(db, "US", "logistic-oc-v5")["n"] == 1 and last_results(db, "US", "nope-v9") is None


def test_loading_recent_sessions_gives_the_same_numbers(stored):
    """Reading less history must not change any input of the days that are kept."""
    db, _ = stored
    full, part = load_dataset(db), load_dataset(db, sessions=100)
    assert part["date"].nunique() == 100 and part["date"].max() == full["date"].max()
    same = full[full["date"].isin(part["date"])].reset_index(drop=True)
    pd.testing.assert_frame_equal(part[FEATURE_COLUMNS + ["typical_oc"]], same[FEATURE_COLUMNS + ["typical_oc"]], check_exact=False, rtol=1e-3)


def test_backtest_and_api(stored):
    db, _ = stored
    results = run_backtest(db)
    assert set(results) == {f"{m}{h}-v5" for m in ("base_rate", "logistic", "lightgbm", "random_forest", "ensemble")
                            for h in ("", "-oc", "-5d")} | {f"{m}-{h}-v5" for m in ("base_rate", "lightgbm") for h in ("mv", "mvo")}
    assert db.scalar(select(func.count()).select_from(ModelRun)) == 19
    assert "sure" in results["lightgbm-mvo-v5"]
    assert "sure" in results["lightgbm-mv-v5"] and "paper" not in results["lightgbm-mv-v5"]
    paper = results["ensemble-oc-v5"]["paper"]
    assert paper["start_cash"] == 100_000 and paper["max_drawdown_pct"] <= 0 and paper["curve"]
    assert "paper" not in results["ensemble-5d-v5"] and "paper" not in results["base_rate-v5"]
    assert results["logistic-v5"]["by_year"] and "capital_preservation" not in results["logistic-v5"]["by_regime"]
    assert results["logistic-5d-v5"]["config"]["target"] == "close 5 sessions later > this close"
    assert results["base_rate-oc-v5"]["overall"]["brier_skill_vs_base_rate"] == 0.0
    assert set(results["lightgbm-v5"]["by_symbol"]) == {"AAA", "SPY"}
    assert "market_trend" in results["lightgbm-v5"]["by_regime"]
    assert results["logistic-oc-v5"]["config"]["target"] == "next-session close > next-session open"

    app.dependency_overrides[get_session] = lambda: db
    try:
        client = TestClient(app)
        perf = client.get("/api/v1/forecasts/performance", params={"window": 90}).json()
        assert perf["live"] == {} and set(perf["backtest"]) == set(results)
        assert perf["primary"] in results and perf["recent"] == []
        assert client.get("/api/v1/forecasts/performance", params={"window": 5}).status_code == 422
        body = client.get("/api/v1/stocks/AAA/forecast").json()
        assert body["forecasts"] == [] and body["backtest"]["lightgbm-v5"]["this_symbol"]["n"] > 0
    finally:
        app.dependency_overrides.clear()


def test_factor_study(stored):
    db, _ = stored
    study = factor_study(db)
    assert set(study["horizons"]) == {"1d", "oc", "5d"}
    one = study["horizons"]["1d"]
    assert set(one) == {"all", *GROUPS}
    for g in GROUPS:
        assert one[g]["result"] in ("helped", "hurt", "no clear effect") and one[g]["se"] >= 0
    # on synthetic random walks no group should clearly help
    assert all(one[g]["result"] != "helped" for g in GROUPS)
    assert latest_factor_study(db)["model"] == "logistic-v5"
    assert run_backtest  # factor-study rows never count as a backtest model


def test_predictions_and_factors_api(stored):
    db, _ = stored
    predict_next(db, AFTER_CLOSE)
    app.dependency_overrides[get_session] = lambda: db
    try:
        client = TestClient(app)
        body = client.get("/api/v1/predictions").json()
        assert body["horizon"] == "oc" and body["model"].endswith("-oc-v5") and len(body["items"]) == 2
        assert body["backtest"] is None and body["live_90d"] is None  # untested: null, not {}
        assert body["items"][0]["p_up"] >= body["items"][1]["p_up"]
        it = body["items"][0]
        assert it["move_low_pct"] < 0 < it["move_high_pct"]
        one = client.get("/api/v1/predictions", params={"horizon": "1d"}).json()
        assert one["model"].endswith("-v5") and "-oc-" not in one["model"]
        assert client.get("/api/v1/predictions", params={"horizon": "week"}).status_code == 422
        board = client.get("/api/v1/factors").json()
        assert len(board["factors"]) == 25 and board["study"] is None
        assert {f["status"] for f in board["factors"]} <= {"in_model", "no_history", "can_add", "removed", "cannot"}
        assert all(f["inputs"] for f in board["factors"] if f["status"] == "in_model")
    finally:
        app.dependency_overrides.clear()


def test_primary_model_ignores_retired_versions():
    from app.forecasting.service import primary_model
    runs = {"logistic-v1": {"overall": {"brier_skill_vs_base_rate": 0.5}},
            "logistic-v5": {"overall": {"brier_skill_vs_base_rate": -0.1}},
            "base_rate-v5": {"overall": {"brier_skill_vs_base_rate": 0.0}},
            "lightgbm-oc-v5": {"overall": {"brier_skill_vs_base_rate": 0.01}}}
    assert primary_model(runs, "1d") == "logistic-v5"  # never the base rate, never a retired version
    runs["random_forest-oc-v5"] = {"overall": {"brier_skill_vs_base_rate": 0.02}}  # better, but can't give reasons
    assert primary_model(runs, "oc") == "lightgbm-oc-v5"


def test_swing_target_is_five_sessions_ahead():
    f = symbol_features(bars(random_walk()))
    row = f.iloc[300]
    assert row["target_5d_return"] == pytest.approx((f["close"].iloc[305] / row["close"] - 1) * 100)
    assert f["target_5d_up"].iloc[-5:].isna().all()  # the last five rows have no result yet


def test_ensemble_weights_and_paper_portfolio():
    from app.forecasting.models import Forecaster
    from app.forecasting.service import paper_trades
    data = pd.concat([dataset(random_walk(seed=s), f"S{s}") for s in range(3)], ignore_index=True)
    data = data.dropna(subset=["target_up"])
    model = Forecaster("ensemble").fit(data, data["target_up"])
    assert set(model.weights) == {"logistic", "lightgbm", "random_forest"}
    assert sum(model.weights.values()) == pytest.approx(1, abs=1e-3)
    p = model.predict(data.tail(5))
    assert ((p > 0) & (p < 1)).all() and len(model.explain(data.tail(2))[0]) == len(FEATURE_COLUMNS)

    day = date(2024, 1, 2)
    preds = pd.DataFrame({"date": [day] * 3, "symbol": ["A", "B", "C"], "p_up": [0.6, 0.55, 0.4],
                          "target_return": [1.0, 3.0, -5.0]})
    out = paper_trades(preds)
    assert out["final"] == pytest.approx(100_000 * (1 + (2.0 - 0.1) / 100))  # A and B only; C is below 50%
    assert out["market_final"] == pytest.approx(100_000 * (1 + (-1 / 3 - 0.1) / 100))


def test_my_stocks_and_long_term(stored):
    from app.forecasting.service import MyStocksError, add_my_stock, my_stocks, remove_my_stock, strong_businesses
    from app.models import User
    db, _ = stored
    predict_next(db, AFTER_CLOSE)
    user = User(email="a@example.test", name="A", password_hash="x")
    db.add(user)
    db.commit()
    add_my_stock(db, user.id, "aaa")
    add_my_stock(db, user.id, "AAA")  # twice: still one
    with pytest.raises(MyStocksError):
        add_my_stock(db, user.id, "ZZZZ")
    out = my_stocks(db, user.id)
    [item] = out["items"]
    assert item["symbol"] == "AAA" and item["p_up"] is not None and 0 < item["move"]["p_wild"] < 1
    assert out["alerts"] == int(item["move"]["kind"] == "wild")
    remove_my_stock(db, user.id, "AAA")
    assert my_stocks(db, user.id)["items"] == []
    guest = my_stocks(db, None, symbols=["aaa", "ZZZZ"])  # a guest's list from their browser: unknown symbols dropped
    assert [i["symbol"] for i in guest["items"]] == ["AAA"] and guest["items"][0]["p_up"] is not None
    long = strong_businesses(db)  # synthetic symbols have no SEC filings: a missing number is never a pass
    assert long["items"] == [] and long["checked"] == 0 and long["total"] == 2


def test_wild_day_target_and_record():
    from app.forecasting.service import sure_record, trend_of
    b = bars(random_walk())
    b["open"] = b["close"].shift(1).fillna(b["close"])
    f = symbol_features(b)
    i = 600
    typical = ((b["close"] / b["open"] - 1).abs() * 100).iloc[i - 251:i + 1].median()  # past year only, up to today
    assert f.loc[i, "typical_oc"] == pytest.approx(typical)
    assert f.loc[i, "target_mv_up"] == float(abs(f.loc[i, "target_oc_return"]) > typical)
    assert pd.isna(f["target_mv_up"].iloc[-1])

    # day 1: three right calls, day 2: one wrong. Per call 75%, but each day counts the same: 50%
    preds = pd.DataFrame({"date": ["2024-01-02"] * 4 + ["2024-01-03"], "p_up": [0.8, 0.7, 0.2, 0.5, 0.9],
                          "target_up": [1.0, 1.0, 0.0, 1.0, 0.0], "oc_vol_20d": 20.0, "typical_oc": 0.5})
    r = sure_record(preds)
    assert (r["n"], r["right"], r["right_by_day"]) == (4, 0.75, 0.5)
    assert r["wild"]["n"] == 3 and r["calm"] == {"n": 1, "right": 1.0} and r["by_year"]["2024"]["n"] == 4

    assert trend_of({"dist_sma_50": 2.0, "dist_sma_200": 9.0}) == "bull"  # above both, 50-day above 200-day
    assert trend_of({"dist_sma_50": -2.0, "dist_sma_200": -9.0}) == "bear"
    assert trend_of({"dist_sma_50": 5.0, "dist_sma_200": 1.0}) == "sideways"  # 50-day still below the 200-day
    assert trend_of({"dist_sma_50": None, "dist_sma_200": 1.0}) is None


# ---- v5: results days and the after-open forecast ----

def test_reaction_session_rule():
    from app.services.feeds import reaction_session
    assert reaction_session("2025-06-30T11:30:00.000Z") == date(2025, 6, 30)  # 07:30 New York: before the open
    assert reaction_session("2025-06-30T20:05:00.000Z") == date(2025, 7, 1)  # 16:05: after the close
    assert reaction_session("2025-06-30T15:00:00.000Z") == date(2025, 7, 1)  # during the day: the open already passed
    assert reaction_session("2025-06-28T12:00:00.000Z") == date(2025, 6, 30)  # Saturday: Monday reacts


def test_results_days_become_inputs_and_widen_the_range(stored):
    from app.forecasting.evaluation import widened
    from app.models import CorporateEvent, Instrument
    from app.services.feeds import refresh_results
    db, _ = stored

    class FakeSec:  # recent filings only; AAA has none stored yet, so older pages are asked for too
        def company_for(self, symbol):
            return ("0000000001", symbol)

        def submissions(self, cik):
            return {"filings": {"recent": {"form": ["8-K", "8-K", "4"], "items": ["2.02,9.01", "5.02", ""],
                                           "acceptanceDateTime": ["2025-06-27T20:05:00.000Z", "2025-06-27T20:06:00.000Z", "x"]},
                                "files": [{"name": "old.json", "filingTo": "2024-01-01"}]}}

        def _get(self, url):
            assert url.endswith("old.json")
            return type("R", (), {"json": lambda self: {"form": ["8-K"], "items": ["2.02"],
                                                         "acceptanceDateTime": ["2024-01-25T12:00:00.000Z"]}})()

    out = refresh_results(db, FakeSec(), now=datetime(2025, 7, 1))
    db.rollback()  # stored for good, not only inside this session
    assert out == {"stored": 4, "failed": []}  # 2 stocks x (one recent report + one older one)
    aaa = db.scalar(select(Instrument.id).where(Instrument.symbol == "AAA"))
    days = sorted(db.scalars(select(CorporateEvent.event_date).where(CorporateEvent.instrument_id == aaa)).all())
    assert days == [date(2024, 1, 25), date(2025, 6, 30)]  # Friday after the close -> Monday reacts

    d = load_dataset(db).query("symbol == 'AAA'").set_index("date")
    assert d.loc[date(2025, 6, 27), "earn_next"] == 1 and d.loc[date(2025, 6, 30), "earn_just"] == 1
    assert d["earn_next"].sum() == 2 and d.loc[date(2025, 6, 26), "earn_next"] == 0
    assert list(widened([10.0, 10.0], [1, 0], "oc")) == [25.0, 10.0] and list(widened([10.0], [1], "5d")) == [10.0]


def test_after_open_forecast(stored):
    from app.forecast import opening_due
    from app.forecasting.service import move_calls, predict_open
    db, _ = stored
    predict_next(db, AFTER_CLOSE)
    with pytest.raises(ValueError, match="not open"):
        predict_open(db, AFTER_CLOSE, {"AAA": 100.0, "SPY": 100.0})
    ten = datetime(2025, 7, 1, 14, 0, tzinfo=timezone.utc)  # 10:00 New York, 30 minutes after the open
    assert opening_due(db, datetime(2025, 7, 1, 13, 32, tzinfo=timezone.utc)) == "outside the after-open window"
    assert opening_due(db, ten) is None
    closes = {r.symbol: r.close for r in load_dataset(db).query("date == @date(2025, 6, 30)", local_dict={"date": date}).itertuples()}
    made = predict_open(db, ten, {"AAA": closes["AAA"] * 1.03, "SPY": closes["SPY"]})
    assert len(made) == 4 and {p.horizon for p in made} == {"mvo"} and {p.target_session for p in made} == {date(2025, 7, 1)}
    aaa = next(p for p in made if p.model_version == "lightgbm-mvo-v5" and p.inputs["features"]["open_gap"] > 0)
    assert aaa.inputs["features"]["open_gap"] == pytest.approx(3.0, abs=0.01) and aaa.inputs["features"]["mkt_gap"] == 0
    assert opening_due(db, ten) == "already made today" and predict_open(db, ten, {"AAA": 1.0, "SPY": 1.0}) == []
    call = move_calls(db, "US", date(2025, 6, 30))["AAA"]
    assert call["at_open"] and call["p_wild"] == aaa.p_up  # the after-open call replaces the night one


def test_short_week_flags_the_session_after():
    # Christmas 2026 is a Friday: the week of 21-24 Dec has 4 sessions; 18 Dec forecasts 21 Dec (in that week)
    flags = short_weeks([date(2026, 12, 10), date(2026, 12, 18), date(2026, 12, 24), date(2026, 12, 30)], "XNYS")
    assert flags[date(2026, 12, 10)] == 0.0  # next is 11 Dec, a full week
    assert flags[date(2026, 12, 18)] == 1.0
    assert flags[date(2026, 12, 24)] == 1.0  # next is 28 Dec; 1 Jan 2027 is a Friday holiday
    assert flags[date(2026, 12, 30)] == 1.0
