from datetime import date, datetime, timezone

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.db import get_session
from app.forecasting.dataset import FEATURE_COLUMNS, WARMUP, symbol_features
from app.forecasting.evaluation import evaluate, verdict, walk_forward
from app.forecasting.service import live_performance, predict_next, recent_checks, run_backtest, score_predictions, stock_forecast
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
    return f.assign(symbol=symbol, sector="Test", mkt_ret_1d=np.nan, mkt_ret_5d=np.nan, mkt_dist_sma_50=np.nan)


# ---- leakage guards ----

def test_features_ignore_the_future():
    b = bars(random_walk())
    cut = 900
    changed = b.copy()
    changed.loc[cut + 1:, ["open", "high", "low", "close"]] *= 3  # rewrite everything after `cut`
    before, after = symbol_features(b), symbol_features(changed)
    pd.testing.assert_frame_equal(before.loc[:cut, FEATURE_COLUMNS[:13]], after.loc[:cut, FEATURE_COLUMNS[:13]])
    # only the target of row `cut` (which looks one session ahead) may change
    assert before.loc[cut, "target_return"] != after.loc[cut, "target_return"]
    assert before.loc[cut - 1, "target_return"] == after.loc[cut - 1, "target_return"]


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

@pytest.fixture
def stored(db):
    provider = FakeProvider({"AAA": make_rows(list(random_walk()), sessions=SESSIONS),
                             "SPY": make_rows(list(random_walk(seed=9)), sessions=SESSIONS)})
    for s in ("AAA", "SPY"):
        ingest_symbol(db, provider, s, now=AFTER_CLOSE)
    return db, provider


def test_predict_score_and_track(stored):
    db, provider = stored
    preds = predict_next(db, AFTER_CLOSE)
    assert len(preds) == 6  # 2 symbols x 3 models
    p = next(p for p in preds if p.model_version == "lightgbm-v1")
    assert (p.as_of_session, p.target_session) == (date(2025, 6, 30), date(2025, 7, 1))
    assert p.range_low < p.last_close < p.range_high and 0 < p.p_up < 1
    assert set(p.inputs["features"]) == set(FEATURE_COLUMNS) and p.inputs["contributions"]
    assert predict_next(db, AFTER_CLOSE) == []  # append-only: no duplicates

    with pytest.raises(ValueError, match="already opened"):
        predict_next(db, datetime(2025, 7, 1, 14, 0, tzinfo=timezone.utc))  # 10:00 New York

    assert score_predictions(db) == 0  # target bar not stored yet
    nxt = get_calendar("XNYS").sessions_in_range("2020-01-02", "2025-07-01")
    provider.data["AAA"] = make_rows(list(random_walk(len(nxt))), sessions=[s.date() for s in nxt])
    ingest_symbol(db, provider, "AAA", now=datetime(2025, 7, 2, tzinfo=timezone.utc))
    assert score_predictions(db) == 3
    assert db.scalar(select(func.count()).select_from(PredictionOutcome)) == 3

    perf = live_performance(db, datetime(2025, 7, 2, tzinfo=timezone.utc), 30)
    assert perf["lightgbm-v1"]["overall"]["n"] == 1
    assert perf["lightgbm-v1"]["verdict"]["reliable"] is False  # one forecast proves nothing

    checks = recent_checks(db, "lightgbm-v1")
    assert len(checks) == 1 and checks[0]["symbol"] == "AAA"
    assert checks[0]["right"] == ((checks[0]["said"] == "up") == checks[0]["went_up"])

    f = stock_forecast(db, "AAA", datetime(2025, 7, 2, tzinfo=timezone.utc))
    assert len(f["forecasts"]) == 3 and all(x["outcome"] for x in f["forecasts"])
    assert f["forecasts"][0]["positive_factors"] or f["forecasts"][0]["negative_factors"]


def test_backtest_and_api(stored):
    db, _ = stored
    results = run_backtest(db)
    assert set(results) == {"base_rate-v1", "logistic-v1", "lightgbm-v1"}
    assert db.scalar(select(func.count()).select_from(ModelRun)) == 3
    assert results["base_rate-v1"]["overall"]["brier_skill_vs_base_rate"] == 0.0
    assert set(results["lightgbm-v1"]["by_symbol"]) == {"AAA", "SPY"}
    assert "market_trend" in results["lightgbm-v1"]["by_regime"]

    app.dependency_overrides[get_session] = lambda: db
    try:
        client = TestClient(app)
        perf = client.get("/api/v1/forecasts/performance", params={"window": 90}).json()
        assert perf["live"] == {} and set(perf["backtest"]) == set(results)
        assert perf["primary"] in results and perf["recent"] == []
        assert client.get("/api/v1/forecasts/performance", params={"window": 5}).status_code == 422
        body = client.get("/api/v1/stocks/AAA/forecast").json()
        assert body["forecasts"] == [] and body["backtest"]["lightgbm-v1"]["this_symbol"]["n"] > 0
    finally:
        app.dependency_overrides.clear()
