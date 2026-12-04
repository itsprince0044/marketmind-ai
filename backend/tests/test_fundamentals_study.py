import pandas as pd
import pytest

from app.studies import fundamentals as fu


def fact(start, end, val, filed, form="10-Q", accn="a"):
    return {"start": start, "end": end, "val": val, "filed": filed, "form": form, "accn": accn}


FY = [  # a calendar-year company: three 10-Qs (Q2/Q3 only report year-to-date cash flow) and a 10-K
    fact("2020-01-01", "2020-03-31", 10, "2020-05-01"),
    fact("2020-01-01", "2020-06-30", 30, "2020-08-01"),
    fact("2020-01-01", "2020-09-30", 60, "2020-11-01"),
    fact("2020-01-01", "2020-12-31", 100, "2021-02-15", form="10-K"),
    fact("2020-01-01", "2020-12-31", 999, "2022-02-15", form="10-K"),  # restated a year later: must be ignored
]


def test_compact_keeps_first_filed_original_value():
    c = fu.compact({"facts": {"us-gaap": {"NetCashProvidedByUsedInOperatingActivities": {"units": {"USD": FY}}}}})
    assert c["flows"]["cfo"][-1] == ["2020-01-01", "2020-12-31", 100, "2021-02-15"]


def test_quarters_from_year_to_date_chain_and_ttm():
    flow = [[r["start"], r["end"], r["val"], r["filed"]] for r in FY[:4]]
    q = fu.quarters(flow)
    assert list(q["val"]) == [10, 20, 30, 40]  # Q4 = full year 100 - 9 months 60
    assert list(q["filed"]) == ["2020-05-01", "2020-08-01", "2020-11-01", "2021-02-15"]
    t = fu.ttm(q)
    assert t.iloc[0].tolist() == ["2020-12-31", 100, "2021-02-15"]  # public only once the 10-K is


def test_features_use_only_filed_numbers_and_split_consistent_market_cap():
    facts = {
        "flows": {"ni": [[r["start"], r["end"], r["val"], r["filed"]] for r in FY[:4]], "rev": [], "gp": [], "cfo": []},
        "instants": {"assets": [], "equity": [["2020-12-31", 500, "2021-02-15"]]},
        "shares": [["2021-01-31", 10, "2021-02-15"]],  # 10 shares before a 2:1 split
    }
    splits = [{"date": "2021-06-01", "ratio": 2.0}]
    # split-adjusted closes: real price was 40 before the split -> adjusted 20; 22 after
    prices = pd.DataFrame({"date": pd.to_datetime(["2021-02-15", "2021-02-16", "2021-07-01"]).astype("datetime64[s]"), "close": [20, 20, 22]})  # unit differs from merge side, as with real data
    f = fu.daily_features(prices, facts, splits)
    assert pd.isna(f["bm"].iloc[0])  # filing day itself: not usable yet
    # real market cap on 2021-02-16 = 10 shares x $40 = 400 -> book/market = 500/400
    assert f["bm"].iloc[1] == pytest.approx(1.25)
    assert f["ey"].iloc[1] == pytest.approx(100 / 400)
    assert f["bm"].iloc[2] == pytest.approx(500 / (20 * 22))  # after the split: 20 shares x $22
