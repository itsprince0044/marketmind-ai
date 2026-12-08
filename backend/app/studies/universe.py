"""Point-in-time S&P 500 universe for research: who was in the index on each date, and their prices.

Prices for today's members come from the app database. Former members (acquired, dropped, bankrupt) are
fetched once into research_cache/prices/ (git-ignored, never the app database, so they don't show up in
the scanner). A former member is only used when Yahoo still has it AND Yahoo's company name matches
Wikipedia's, because tickers get reused by other companies.
"""

import csv
import logging
import re
import time
from datetime import date
from pathlib import Path

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Instrument, PriceBar
from app.providers.base import ProviderError
from app.providers.feeds import Feeds
from app.providers.yahoo import market_provider
from app.services.validation import validate_daily_bars

log = logging.getLogger(__name__)
ROOT = Path(__file__).resolve().parents[2]
MEMBERSHIP = ROOT / "universe" / "sp500_membership.csv"
CACHE = ROOT / "research_cache" / "prices"
HISTORY_FROM = date(2007, 1, 1)
STOP = {"inc", "corp", "corporation", "company", "co", "the", "group", "holdings", "holding", "plc", "ltd",
        "class", "a", "b", "c", "and", "of", "international", "incorporated", "limited", "lp", "nv", "sa"}


def membership(path: Path = MEMBERSHIP) -> pd.DataFrame:
    m = pd.read_csv(path, dtype=str).fillna("")
    m["start"] = pd.to_datetime(m["start"].replace("", "1900-01-01")).dt.date
    m["end"] = pd.to_datetime(m["end"].replace("", "2100-01-01")).dt.date
    return m


def same_company(a: str | None, b: str | None) -> bool:
    words = lambda s: [w for w in re.findall(r"[a-z0-9]+", (s or "").lower()) if w not in STOP]  # noqa: E731
    wa, wb = words(a), words(b)
    if not wa or not wb:
        return False
    return wa[0] == wb[0] or len(set(wa) & set(wb)) / len(set(wa) | set(wb)) >= 0.5


def fetch_former_members(session: Session, since: date = date(2008, 1, 1), pause: float = 0.4,
                         m: pd.DataFrame | None = None, cache: Path = CACHE) -> dict:
    """Fetch prices for tickers that left the index after `since` and aren't in the app database or the main cache.
    m, cache: another index's membership and its own price folder (the S&P 400 study)."""
    cache.mkdir(parents=True, exist_ok=True)
    have = set(session.scalars(select(Instrument.symbol).where(Instrument.market == "US")))
    if cache != CACHE:
        have |= {p.stem for p in CACHE.glob("*.*")}  # already priced (or already rejected) for the S&P 500 study
    m = membership() if m is None else m
    wanted = m[(m["end"] >= since) & ~m["ticker"].isin(have)].drop_duplicates("ticker")
    wanted = wanted[wanted["ticker"].str.fullmatch(r"[A-Z0-9.\-]{1,10}")]  # Wikipedia typos like "UAA/UA"
    provider, feeds = market_provider(""), Feeds()
    stats = {"wanted": len(wanted), "cached": 0, "no_data": 0, "name_mismatch": 0, "fetched": 0}
    for t, name in zip(wanted["ticker"], wanted["name"]):
        path = cache / f"{t}.csv"
        if path.exists():
            stats["cached"] += 1
            continue
        try:
            yahoo_name = feeds.yahoo_profile(t)["name"]
            if not same_company(yahoo_name, name):
                stats["name_mismatch"] += 1
                log.info("skip %s: Yahoo says %r, Wikipedia says %r", t, yahoo_name, name)
                (cache / f"{t}.skip").write_text(f"name mismatch: {yahoo_name!r} vs {name!r}\n")
                continue
            raw = provider.daily_history(t, HISTORY_FROM, None, 5000, None)
            bars, _ = validate_daily_bars(raw.rows, "XNYS")
        except ProviderError:
            stats["no_data"] += 1
            (cache / f"{t}.skip").write_text("no Yahoo data (likely delisted)\n")
            continue
        finally:
            time.sleep(pause)
        if not bars:
            stats["no_data"] += 1
            (cache / f"{t}.skip").write_text("no bars passed validation\n")
            continue
        pd.DataFrame([b.model_dump() for b in bars]).to_csv(path, index=False)
        stats["fetched"] += 1
    return stats


def load_bars(session: Session, caches: tuple[Path, ...] = (CACHE,)) -> pd.DataFrame:
    """symbol, date, open, high, low, close, volume for every US instrument in the app plus cached former members."""
    rows = session.execute(
        select(Instrument.symbol, PriceBar.session_date, PriceBar.open, PriceBar.high, PriceBar.low,
               PriceBar.close, PriceBar.volume)
        .join(PriceBar, PriceBar.instrument_id == Instrument.id).where(Instrument.market == "US")
    ).all()
    frames = [pd.DataFrame(rows, columns=["symbol", "date", "open", "high", "low", "close", "volume"])]
    for path in sorted(p for c in caches for p in c.glob("*.csv")):
        if path.stat().st_size < 10:  # written by an older fetch when nothing passed validation
            continue
        f = pd.read_csv(path, parse_dates=["date"])
        f["date"] = f["date"].dt.date
        frames.append(f.assign(symbol=path.stem)[["symbol", "date", "open", "high", "low", "close", "volume"]])
    return pd.concat(frames, ignore_index=True).sort_values(["symbol", "date"], ignore_index=True)
