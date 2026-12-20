"""Point-in-time company fundamentals for the Phase 2 study, from SEC XBRL "companyfacts".

Every number is used only from the day after the SEC first received it (its earliest `filed` date), at
its original value: later restatements never leak backwards. Quarters are taken from 3-month facts, or
derived from year-to-date chains (Q4 = full year - 9 months; cash flows are only reported YTD).

Market value needs care: our prices are split-adjusted, SEC share counts are not. For a share count
reported on day D: market cap(t) = shares(D) x adjusted price(t) x (product of splits after D).
"""

import json
import logging
import time
from datetime import date

import numpy as np
import pandas as pd

from app.providers.base import ProviderError
from app.providers.feeds import YAHOO_CHART, Feeds
from app.providers.sec_edgar import SecEdgarProvider
from app.studies.universe import CACHE, membership

log = logging.getLogger(__name__)
SEC_CACHE = CACHE.parent / "sec"
SPLIT_CACHE = CACHE.parent / "splits"

FLOWS = {  # first tag found wins for each period; companies switched revenue tags in 2018
    "ni": ["NetIncomeLoss", "ProfitLoss"],
    "rev": ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "SalesRevenueNet",
            "RevenueFromContractWithCustomerIncludingAssessedTax"],
    "gp": ["GrossProfit"],
    "cfo": ["NetCashProvidedByUsedInOperatingActivities",
            "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations"],
}
INSTANTS = {"assets": ["Assets"],
            "equity": ["StockholdersEquity", "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"]}
FORMS = ("10-K", "10-Q", "10-KT", "10-QT", "10-K405", "20-F", "40-F")
FEATURES = ["ey", "bm", "sy", "cfy", "gpa", "roa", "accruals", "asset_growth", "rev_growth", "sue", "days_since_report"]
QUARTER = (75, 105)  # days in one fiscal quarter (13-week quarters, odd calendars)


# ---------------------------------------------------------------- download

def fetch_all(user_agent: str, pause: float = 0.2, refresh_days: int | None = None,
              m: pd.DataFrame | None = None, tickers: set[str] | None = None) -> dict:
    """SEC companyfacts (compacted) and Yahoo split history for every S&P 500 member since 2008 we have prices for.
    refresh_days: re-download current members' files older than this (new filings, new splits).
    m, tickers: another index's membership and the tickers priced for it (the S&P 400 study)."""
    SEC_CACHE.mkdir(parents=True, exist_ok=True)
    SPLIT_CACHE.mkdir(parents=True, exist_ok=True)
    sec, feeds = SecEdgarProvider(user_agent), Feeds()
    m = membership() if m is None else m
    current = set(m.loc[m["end"] > date.today(), "ticker"])
    priced = tickers if tickers is not None else {p.stem for p in CACHE.glob("*.csv")} | current
    stale = lambda p: (refresh_days is not None and p.exists() and p.stem in current  # noqa: E731
                       and time.time() - p.stat().st_mtime > refresh_days * 86400)
    stats = {"tickers": len(priced), "sec_ok": 0, "sec_missing": 0, "name_mismatch": 0, "splits_ok": 0}
    for t in sorted(priced):
        out = SEC_CACHE / f"{t}.json"
        if not out.exists() or stale(out):
            try:
                cik, sec_name = sec.company_for(t)
                facts = sec._get(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json").json()
                out.write_text(json.dumps({"cik": cik, "name": sec_name, **compact(facts)}))
            except ProviderError as exc:
                # an outage must not replace good data or be remembered as "no filings": the next run asks again
                if exc.status_code == 404 and not (out.exists() and "skip" not in json.loads(out.read_text())):
                    out.write_text(json.dumps({"skip": str(exc)}))
                else:
                    log.warning("filings %s: %s", t, exc)
            time.sleep(pause)
        skip = json.loads(out.read_text()).get("skip", "") if out.exists() else "not fetched"
        stats["sec_ok" if not skip else "name_mismatch" if skip.startswith("SEC ") else "sec_missing"] += 1
        split_out = SPLIT_CACHE / f"{t}.json"
        if not split_out.exists() or stale(split_out):
            try:
                res = feeds._get(YAHOO_CHART + t, interval="1mo", range="max", events="split").json()
                events = ((res.get("chart") or {}).get("result") or [{}])[0].get("events", {}).get("splits", {})
                split_out.write_text(json.dumps([
                    {"date": pd.Timestamp(e["date"], unit="s").date().isoformat(),
                     "ratio": e["numerator"] / e["denominator"]} for e in events.values() if e.get("denominator")]))
            except (ProviderError, ValueError, KeyError) as exc:
                log.warning("splits %s: %s", t, exc)
            time.sleep(pause)
        stats["splits_ok"] += split_out.exists()
    return stats


def compact(facts: dict) -> dict:
    """Keep only what the study uses: earliest-filed original value per period, from 10-K/10-Q style forms."""
    gaap = facts.get("facts", {}).get("us-gaap", {})

    def earliest(rows, key):
        best = {}
        for r in rows:
            if r.get("form") not in FORMS or r.get("val") is None or "filed" not in r:
                continue
            k = key(r)
            if k not in best or r["filed"] < best[k]["filed"]:
                best[k] = r
        return best

    out = {"flows": {}, "instants": {}}
    for name, tags in FLOWS.items():
        merged = {}
        for tag in tags:  # earlier tags in the list take precedence for the same period
            rows = gaap.get(tag, {}).get("units", {}).get("USD", [])
            for k, r in earliest([r for r in rows if "start" in r], lambda r: (r["start"], r["end"])).items():
                merged.setdefault(k, [r["start"], r["end"], r["val"], r["filed"]])
        out["flows"][name] = sorted(merged.values(), key=lambda r: (r[1], r[0]))
    for name, tags in INSTANTS.items():
        merged = {}
        for tag in tags:
            rows = gaap.get(tag, {}).get("units", {}).get("USD", [])
            for k, r in earliest(rows, lambda r: r["end"]).items():
                merged.setdefault(k, [r["end"], r["val"], r["filed"]])
        out["instants"][name] = sorted(merged.values())
    shares = facts.get("facts", {}).get("dei", {}).get("EntityCommonStockSharesOutstanding", {}).get("units", {})
    # cover-page count; a company with several share classes reports one row per class on the same date: sum them
    by_filing = {}
    for r in shares.get("shares", []):
        if r.get("val") and "filed" in r:
            by_filing.setdefault((r["end"], r.get("accn")), [r["end"], 0, r["filed"]])[1] += r["val"]
    first = {}
    for end, val, filed in by_filing.values():
        if end not in first or filed < first[end][2]:
            first[end] = [end, val, filed]
    out["shares"] = sorted(first.values())
    return out


# ---------------------------------------------------------------- quarters and trailing twelve months

def _days(a: str, b: str) -> int:
    return (date.fromisoformat(b) - date.fromisoformat(a)).days


def quarters(flow: list[list]) -> pd.DataFrame:
    """[start, end, val, filed] -> discrete fiscal quarters: end, val, filed (the day it became public)."""
    q = {}
    for start, end, val, filed in flow:
        if QUARTER[0] <= _days(start, end) <= QUARTER[1]:
            q[end] = (val, filed)
    chains: dict[str, list] = {}
    for start, end, val, filed in flow:
        chains.setdefault(start, []).append((end, val, filed))
    for start, rows in chains.items():
        rows.sort()
        for (e1, v1, f1), (e2, v2, f2) in zip(rows, rows[1:]):
            if e2 not in q and QUARTER[0] <= _days(e1, e2) <= QUARTER[1]:
                q[e2] = (v2 - v1, max(f1, f2))  # e.g. Q4 = full year - 9 months, public once the 10-K is
    return pd.DataFrame([(e, v, f) for e, (v, f) in sorted(q.items())], columns=["end", "val", "filed"])


def ttm(q: pd.DataFrame) -> pd.DataFrame:
    """Trailing twelve months: sum of 4 consecutive quarters, public when the last of them was."""
    rows = []
    for i in range(3, len(q)):
        w = q.iloc[i - 3:i + 1]
        if 240 <= _days(w["end"].iloc[0], w["end"].iloc[-1]) <= 300:
            rows.append((w["end"].iloc[-1], w["val"].sum(), w["filed"].max()))
    return pd.DataFrame(rows, columns=["end", "val", "filed"])


def sue(q: pd.DataFrame, history: int = 8) -> pd.DataFrame:
    """Standardised unexpected earnings: change vs the same quarter last year, in units of its own past volatility."""
    q = q.reset_index(drop=True)
    if q.empty:
        return pd.DataFrame(columns=["end", "val", "filed"])
    end = pd.to_datetime(q["end"])
    # earliest quarter ending 350-380 days before this one (same as scanning every pair, but sorted)
    prev = pd.DataFrame({"pend": end, "pval": q["val"]}).sort_values("pend")
    cur = pd.DataFrame({"i": q.index, "want": end - pd.Timedelta(days=380)}).sort_values("want")
    m = pd.merge_asof(cur, prev, left_on="want", right_on="pend", direction="forward").set_index("i").sort_index()
    ok = m["pend"] <= end - pd.Timedelta(days=350)
    d = (q["val"] - m["pval"]).where(ok).astype(float)
    scale = d.shift(1).rolling(history, min_periods=4).std()
    return pd.DataFrame({"end": q["end"], "val": d / scale.replace(0, np.nan), "filed": q["filed"]}).dropna()


def yoy(series: pd.DataFrame) -> pd.DataFrame:
    """Growth vs the value about a year earlier (series: end, val, filed)."""
    s = series.reset_index(drop=True)
    if s.empty:
        return pd.DataFrame(columns=["end", "val", "filed"])
    end = pd.to_datetime(s["end"])
    # latest earlier value whose end is 330-400 days before this one (same as scanning every pair, but sorted)
    prev = pd.DataFrame({"pend": end, "pval": s["val"]}).sort_values("pend")
    cur = pd.DataFrame({"i": s.index, "want": end - pd.Timedelta(days=330)}).sort_values("want")
    m = pd.merge_asof(cur, prev, left_on="want", right_on="pend").set_index("i").sort_index()
    ok = (m["pend"] >= end - pd.Timedelta(days=400)) & (m["pval"] > 0)
    out = pd.DataFrame({"end": s["end"], "val": s["val"] / m["pval"] - 1, "filed": s["filed"]})[ok.to_numpy()]
    return out.reset_index(drop=True)


# ---------------------------------------------------------------- daily features

def _asof(dates: pd.DataFrame, events: pd.DataFrame, name: str) -> pd.Series:
    """Latest event value public strictly before each date (usable the session after filing)."""
    if events.empty:
        return pd.Series(np.nan, index=dates.index)
    e = events.assign(avail=(pd.to_datetime(events["filed"]) + pd.Timedelta(days=1)).astype("datetime64[ns]"))
    e = e[["avail", "val"]].sort_values("avail").rename(columns={"val": name})
    left = dates[["date"]].astype("datetime64[ns]").reset_index()  # merge_asof needs identical datetime units
    return pd.merge_asof(left, e, left_on="date", right_on="avail").set_index("index")[name]


def split_factor_after(splits: list[dict], day: str) -> float:
    return float(np.prod([s["ratio"] for s in splits if s["date"] > day])) if splits else 1.0


def daily_features(prices: pd.DataFrame, facts: dict, splits: list[dict]) -> pd.DataFrame:
    """prices: date (datetime64), close (split-adjusted). Returns the fundamental FEATURES for each date."""
    d = prices[["date", "close"]].sort_values("date").reset_index(drop=True)
    flows = {k: quarters(v) for k, v in facts["flows"].items()}
    t = {k: ttm(v) for k, v in flows.items()}
    inst = {k: pd.DataFrame(v, columns=["end", "val", "filed"]) for k, v in facts["instants"].items()}
    sh = pd.DataFrame(facts["shares"], columns=["end", "val", "filed"])
    if not sh.empty:  # split-consistent share count, so that x adjusted price = real market value
        sh["val"] = [v * split_factor_after(splits, e) for e, v in zip(sh["end"], sh["val"])]

    mcap = _asof(d, sh, "shares") * d["close"]
    # companies with several share classes stopped reporting one total count years ago: an old count gives a false value
    counted = _asof(d, sh.assign(val=pd.to_datetime(sh["end"])), "counted")
    mcap = mcap.where((d["date"] - pd.to_datetime(counted)).dt.days <= 200)  # all-NaN when no share counts
    ni, rev, cfo, gp = (_asof(d, t[k], k) for k in ("ni", "rev", "cfo", "gp"))
    assets, equity = _asof(d, inst["assets"], "assets"), _asof(d, inst["equity"], "equity")
    last_q = flows["ni"].assign(val=pd.to_datetime(flows["ni"]["filed"]))
    f = pd.DataFrame({"date": d["date"]})
    with np.errstate(divide="ignore", invalid="ignore"):
        pos = mcap.where(mcap > 0)
        f["ey"], f["bm"], f["sy"], f["cfy"] = ni / pos, equity / pos, rev / pos, cfo / pos
        a = assets.where(assets > 0)
        f["gpa"], f["roa"], f["accruals"] = gp / a, ni / a, (ni - cfo) / a
    f["asset_growth"] = _asof(d, yoy(inst["assets"]), "ag")
    f["rev_growth"] = _asof(d, yoy(t["rev"]), "rg")
    f["sue"] = _asof(d, sue(flows["ni"]), "sue")
    f["days_since_report"] = (d["date"] - pd.to_datetime(_asof(d, last_q, "lastq"))).dt.days
    # extras for the forecasting model (not in FEATURES, so the ranking studies are unchanged)
    with np.errstate(divide="ignore", invalid="ignore"):
        f["equity_ratio"] = equity / assets.where(assets > 0)
    f["share_change"] = _asof(d, yoy(sh), "sc") if not sh.empty else np.nan  # negative = buybacks
    return f.replace([np.inf, -np.inf], np.nan)


def load(ticker: str) -> tuple[dict | None, list[dict]]:
    p, s = SEC_CACHE / f"{ticker}.json", SPLIT_CACHE / f"{ticker}.json"
    facts = json.loads(p.read_text()) if p.exists() else None
    return (None if not facts or "skip" in facts else facts), (json.loads(s.read_text()) if s.exists() else [])

