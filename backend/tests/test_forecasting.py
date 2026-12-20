from datetime import date, datetime, timezone

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.db import get_session
from app.forecasting.dataset import FEATURE_COLUMNS, FUND, GROUPS, WARMUP, symbol_features
from app.forecasting.evaluation import evaluate, verdict, walk_forward
from app.forecasting.service import (factor_study, latest_factor_study, live_performance, predict_next, recent_checks,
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
    return f.assign(symbol=symbol, sector="Test", mkt_ret_1d=np.nan, mkt_ret_5d=np.nan, mkt_dist_sma_50=np.nan,
                    **{k: np.nan for k in FUND}, f_days_since_report=np.nan)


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


def test_predict_score_and_track(stored):
    db, provider = stored
    preds = predict_next(db, AFTER_CLOSE)
    assert len(preds) == 12  # 2 symbols x 3 models x 2 forecast types
    p = next(p for p in preds if p.model_version == "lightgbm-v2")
    assert (p.as_of_session, p.target_session) == (date(2025, 6, 30), date(2025, 7, 1))
    assert p.range_low < p.last_close < p.range_high and 0 < p.p_up < 1
    assert set(p.inputs["features"]) == set(FEATURE_COLUMNS) and p.inputs["contributions"]
    oc = next(p for p in preds if p.model_version == "lightgbm-oc-v2")
    assert oc.horizon == "oc" and oc.range_low < 0 < oc.range_high  # % move from the open
    assert predict_next(db, AFTER_CLOSE) == []  # append-only: no duplicates

    with pytest.raises(ValueError, match="already opened"):
        predict_next(db, datetime(2025, 7, 1, 14, 0, tzinfo=timezone.utc))  # 10:00 New York

    assert score_predictions(db) == 0  # target bar not stored yet
    nxt = get_calendar("XNYS").sessions_in_range("2020-01-02", "2025-07-01")
    provider.data["AAA"] = make_rows(**with_opens(random_walk(len(nxt))), sessions=[s.date() for s in nxt])
    ingest_symbol(db, provider, "AAA", now=datetime(2025, 7, 2, tzinfo=timezone.utc))
    assert score_predictions(db) == 6
    assert db.scalar(select(func.count()).select_from(PredictionOutcome)) == 6
    bar = provider.data["AAA"][-1]
    aaa_oc = db.scalars(select(PredictionOutcome).join(Prediction).where(Prediction.model_version == "lightgbm-oc-v2")).one()
    assert aaa_oc.actual_return_pct == pytest.approx((float(bar["close"]) / float(bar["open"]) - 1) * 100, abs=1e-4)

    perf = live_performance(db, datetime(2025, 7, 2, tzinfo=timezone.utc), 30)
    assert perf["lightgbm-v2"]["overall"]["n"] == 1 and perf["lightgbm-oc-v2"]["overall"]["n"] == 1
    assert perf["lightgbm-v2"]["verdict"]["reliable"] is False  # one forecast proves nothing

    checks = recent_checks(db, "lightgbm-v2")
    assert len(checks) == 1 and checks[0]["symbol"] == "AAA"
    assert checks[0]["right"] == ((checks[0]["said"] == "up") == checks[0]["went_up"])

    f = stock_forecast(db, "AAA", datetime(2025, 7, 2, tzinfo=timezone.utc))
    assert len(f["forecasts"]) == 6 and all(x["outcome"] for x in f["forecasts"])
    assert f["forecasts"][0]["horizon"] == "oc" and f["forecasts"][0]["range_90"]["unit"] == "pct_from_open"
    assert f["forecasts"][0]["positive_factors"] or f["forecasts"][0]["negative_factors"]
    c = f["company"]  # synthetic symbol: no SEC facts, so no size; the daily move comes from its prices
    assert c["market_cap"] is None and c["daily_move_pct"] > 0 and c["risk"] in {"Calm", "Normal", "Wild"}

    from app.forecasting.service import last_results
    r = last_results(db, "US", "lightgbm-oc-v2")
    assert r["session"] == date(2025, 7, 1) and r["n"] == 1 and len(r["rose"]) == len(r["fell"]) == 1
    assert r["right"] == int((r["rose"][0]["p_up"] >= 0.5) == r["rose"][0]["went_up"])
    assert last_results(db, "US", "logistic-oc-v2")["n"] == 1 and last_results(db, "US", "nope-v9") is None


def test_backtest_and_api(stored):
    db, _ = stored
    results = run_backtest(db)
    assert set(results) == {f"{m}{h}-v2" for m in ("base_rate", "logistic", "lightgbm") for h in ("", "-oc")}
    assert db.scalar(select(func.count()).select_from(ModelRun)) == 6
    assert results["base_rate-oc-v2"]["overall"]["brier_skill_vs_base_rate"] == 0.0
    assert set(results["lightgbm-v2"]["by_symbol"]) == {"AAA", "SPY"}
    assert "market_trend" in results["lightgbm-v2"]["by_regime"]
    assert results["logistic-oc-v2"]["config"]["target"] == "next-session close > next-session open"

    app.dependency_overrides[get_session] = lambda: db
    try:
        client = TestClient(app)
        perf = client.get("/api/v1/forecasts/performance", params={"window": 90}).json()
        assert perf["live"] == {} and set(perf["backtest"]) == set(results)
        assert perf["primary"] in results and perf["recent"] == []
        assert client.get("/api/v1/forecasts/performance", params={"window": 5}).status_code == 422
        body = client.get("/api/v1/stocks/AAA/forecast").json()
        assert body["forecasts"] == [] and body["backtest"]["lightgbm-v2"]["this_symbol"]["n"] > 0
    finally:
        app.dependency_overrides.clear()


def test_factor_study(stored):
    db, _ = stored
    study = factor_study(db)
    assert set(study["horizons"]) == {"1d", "oc"}
    one = study["horizons"]["1d"]
    assert set(one) == {"all", *GROUPS}
    for g in GROUPS:
        assert one[g]["result"] in ("helped", "hurt", "no clear effect") and one[g]["se"] >= 0
    # on synthetic random walks no group should clearly help
    assert all(one[g]["result"] != "helped" for g in GROUPS)
    assert latest_factor_study(db)["model"] == "logistic-v2"
    assert run_backtest  # factor-study rows never count as a backtest model


def test_predictions_and_factors_api(stored):
    db, _ = stored
    predict_next(db, AFTER_CLOSE)
    app.dependency_overrides[get_session] = lambda: db
    try:
        client = TestClient(app)
        body = client.get("/api/v1/predictions").json()
        assert body["horizon"] == "oc" and body["model"].endswith("-oc-v2") and len(body["items"]) == 2
        assert body["backtest"] is None and body["live_90d"] is None  # untested: null, not {}
        assert body["items"][0]["p_up"] >= body["items"][1]["p_up"]
        it = body["items"][0]
        assert it["move_low_pct"] < 0 < it["move_high_pct"]
        one = client.get("/api/v1/predictions", params={"horizon": "1d"}).json()
        assert one["model"].endswith("-v2") and "-oc-" not in one["model"]
        assert client.get("/api/v1/predictions", params={"horizon": "week"}).status_code == 422
        board = client.get("/api/v1/factors").json()
        assert len(board["factors"]) == 25 and board["study"] is None
        assert {f["status"] for f in board["factors"]} <= {"in_model", "no_history", "can_add", "cannot"}
        assert all(f["inputs"] for f in board["factors"] if f["status"] == "in_model")
    finally:
        app.dependency_overrides.clear()


def test_primary_model_ignores_retired_versions():
    from app.forecasting.service import primary_model
    runs = {"logistic-v1": {"overall": {"brier_skill_vs_base_rate": 0.5}},
            "logistic-v2": {"overall": {"brier_skill_vs_base_rate": -0.1}},
            "base_rate-v2": {"overall": {"brier_skill_vs_base_rate": 0.0}},
            "lightgbm-oc-v2": {"overall": {"brier_skill_vs_base_rate": 0.01}}}
    assert primary_model(runs, "1d") == "logistic-v2"  # never the base rate, never a retired version
    assert primary_model(runs, "oc") == "lightgbm-oc-v2"
