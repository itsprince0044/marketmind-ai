import numpy as np
import pandas as pd

from app.studies.rank_long import SCORES, nw_t, verdicts


def test_newey_west_shrinks_t_for_overlapping_groups():
    x = pd.Series(np.repeat(np.random.default_rng(0).normal(0.5, 1, 40), 3))  # 3 overlapping copies of 40 draws
    plain = x.mean() / x.std() * np.sqrt(len(x))
    assert nw_t(x, 2) < plain * 0.75


def test_model_list_must_beat_every_single_idea():
    flat = {"top_per_year_pct": 0.0, "top_t": 0.0, "top_years_positive": 0.0,
            "bottom_per_year_pct": 0.0, "bottom_t": 0.0, "bottom_years_negative": 0.0}
    res = {s: dict(flat) for s in SCORES}
    res["p"] = {**flat, "top_per_year_pct": 5.0, "top_t": 3.5, "top_years_positive": 0.8}
    assert verdicts(res)["p"]["buy"]
    res["momentum"] = {**flat, "top_per_year_pct": 6.0, "top_t": 1.0}  # a one-line rule did better: model fails
    v = verdicts(res)
    assert not v["p"]["buy"] and not v["momentum"]["buy"]
