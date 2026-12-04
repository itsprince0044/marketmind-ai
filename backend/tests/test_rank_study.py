import numpy as np
import pandas as pd

from app.studies import rank
from app.studies.universe import same_company


def test_weekly_portfolios_pick_by_score_and_charge_turnover():
    dates = pd.bdate_range("2013-01-01", periods=10)
    rows = [{"date": d, "symbol": f"S{i}", "score": i, "excess": i - 9.5, "p": 0.5}
            for d in dates for i in range(20)]
    w = rank.weekly_portfolios(pd.DataFrame(rows), "score", k=10)
    assert len(w) == 2  # one decision every 5 sessions
    assert w["top"].iloc[0] == np.mean(range(10, 20)) - 9.5 and w["top_hit"].iloc[0] == 1.0
    assert w["bottom"].iloc[0] == np.mean(range(10)) - 9.5
    assert list(w["turnover"]) == [1.0, 0.0]  # first week buys everything, then same names: no cost
    assert w["top_net"].iloc[0] == w["top"].iloc[0] - 2 * rank.COST_PER_SIDE
    assert w["top_net"].iloc[1] == w["top"].iloc[1]


def test_gate_needs_every_check():
    good = {"top_weekly_excess_net_pct": 0.1, "top_net_t_stat": 2.5, "share_of_years_positive": 0.7,
            "pick_hit_rate": 0.53}
    assert rank.gate(good, best_baseline_net=0.05)["passed"]
    assert not rank.gate(good, best_baseline_net=0.2)["passed"]  # a one-line rule does better
    assert not rank.gate({**good, "top_net_t_stat": 1.2}, 0.0)["passed"]  # could be luck


def test_same_company_guards_reused_tickers():
    assert same_company("Apple Inc.", "Apple Inc")
    assert not same_company("Twitter, Inc.", "Tesla, Inc.")


def _frame(scores_by_period):
    """scores_by_period: list (one per 5-session period) of {symbol: score}; excess = score."""
    rows = []
    for i, scores in enumerate(scores_by_period):
        for d in pd.bdate_range("2013-01-01", periods=10 * 5)[i * 5:(i + 1) * 5]:
            rows += [{"date": d, "symbol": s, "p": 0.5, "sc": v, "excess": v} for s, v in scores.items()]
    return pd.DataFrame(rows)


def test_hold_rule_keeps_names_still_in_the_zone():
    from app.studies.rank_1b import portfolio
    first = {f"S{i}": 100 - i for i in range(40)}  # S0..S9 best
    second = {**first, "S0": 64.5, "S1": 50}  # S0 drops to rank ~36 (out of top 30), S1 to rank ~41
    second.update({"S20": 99.5})  # S20 jumps into the top 10
    w = portfolio(_frame([first, second]), "sc", 5, 3, keep_within=30)
    # week 1: S0,S1,S2. Week 2: S0 (rank 31) and S1 dropped out of the zone; S2 kept, then best others
    assert list(w["turnover"]) == [1.0, 2 / 3]


def test_bottom_side_and_fraction_sizes():
    from app.studies.rank_1b import portfolio
    scores = {f"S{i}": float(i) for i in range(50)}
    w = portfolio(_frame([scores]), "sc", 5, 0.10, side="bottom")
    assert w["n"].iloc[0] == 5 and w["excess"].iloc[0] == 2.0  # worst 5: S0..S4, mean 2
    assert w["net"].iloc[0] == w["excess"].iloc[0]  # avoid lists charge no trading costs
