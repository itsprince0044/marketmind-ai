"""Ideas borrowed from other research sites, done with stored data only:
industry groups (SEC SIC codes), a plain health snapshot per company (SEC filings), "why did it move?"
(headlines and filings around the day), a market heatmap with a one-line meaning, and starter lists."""

import json
import logging
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.markets import MARKETS
from app.models import CompanyProfile, CorporateEvent, Headline, Instrument, NewsItem, PriceBar

log = logging.getLogger(__name__)
SEC_CACHE = Path(__file__).resolve().parents[2] / "research_cache" / "sec"
SPLIT_CACHE = SEC_CACHE.parent / "splits"

# SIC code ranges -> broad, beginner-readable industry groups (SEC's own codes, grouped by us)
SIC_GROUPS = [
    (100, 999, "Farming"), (1000, 1499, "Mining"), (1300, 1399, "Energy"), (1500, 1799, "Construction"),
    (2000, 2199, "Food & drink"), (2830, 2836, "Health care"), (2800, 2899, "Chemicals"), (2900, 2999, "Energy"),
    (3570, 3579, "Technology"), (3600, 3699, "Technology"), (3670, 3679, "Semiconductors"), (3711, 3716, "Cars"),
    (3720, 3729, "Aerospace & defense"), (3760, 3769, "Aerospace & defense"), (3840, 3851, "Health care"),
    (2200, 3999, "Industrial goods"), (4000, 4799, "Transport"), (4800, 4899, "Telecom & media"),
    (4900, 4999, "Utilities"), (5000, 5199, "Wholesale"), (5200, 5999, "Retail"), (6000, 6199, "Banks & lending"),
    (6200, 6299, "Investing firms"), (6300, 6499, "Insurance"), (6500, 6599, "Real estate"), (6798, 6798, "Real estate"), (6700, 6799, "Investing firms"),
    (7370, 7379, "Software & internet"), (7000, 7999, "Services"), (8000, 8099, "Health care"), (8000, 8999, "Services"),
]


@lru_cache
def listings() -> dict[tuple[str, str], tuple[str, str | None]]:
    """(symbol, market) -> (company name, industry group), from the '# Name | Group' comments in the universe files."""
    out = {}
    for market, file in (("US", "us_sp500.txt"), ("UK", "uk_core.txt"), ("IN", "in_core.txt")):
        path = Path(__file__).parents[2] / "universe" / file
        for line in path.read_text().splitlines() if path.exists() else []:
            symbol, _, rest = line.partition("#")
            if symbol.strip() and rest.strip():
                name, _, group = rest.partition("|")
                out[(symbol.strip().upper(), market)] = (name.strip(), group.strip() or None)
    return out


def group_of(sic: str | None) -> str:
    """Narrowest SIC range wins (e.g. 3674 semiconductors before 3600 electronics)."""
    if not sic or not sic.isdigit():
        return "Other"
    n = int(sic)
    hits = [(hi - lo, g) for lo, hi, g in SIC_GROUPS if lo <= n <= hi]
    return min(hits)[1] if hits else "Other"


def fill_profiles(session: Session, provider, limit: int = 600) -> int:
    """Store SEC name and industry for US stocks that don't have them yet (one request each, rate-limited)."""
    missing = session.execute(select(Instrument.id, Instrument.symbol).outerjoin(
        CompanyProfile, CompanyProfile.instrument_id == Instrument.id).where(
        Instrument.market == "US", CompanyProfile.instrument_id.is_(None)).limit(limit)).all()
    done = 0
    for iid, symbol in missing:
        try:
            cik, name = provider.company_for(symbol)
            sub = provider.submissions(cik)
        except Exception as exc:  # ETFs and odd tickers have no SEC company; skip, try again next run
            log.info("profile %s: %s", symbol, exc)
            continue
        session.merge(CompanyProfile(instrument_id=iid, cik=cik, name=sub.get("name") or name,
                                     sic=sub.get("sic") or None, sic_description=sub.get("sicDescription") or None))
        session.commit()
        done += 1
    return done


# ---------- health snapshot ----------

def _cached(folder: Path, symbol: str) -> Path:
    """Filings and splits are saved with a dash for share classes (BRK-B); the app's symbols use a dot (BRK.B)."""
    return folder / f"{symbol.upper().replace('.', '-')}.json"


@lru_cache(maxsize=1024)
def _sec(symbol: str, mtime: float) -> dict | None:  # mtime in the key: a refreshed file is re-read
    try:
        return json.loads(_cached(SEC_CACHE, symbol).read_text())
    except (OSError, ValueError):
        return None


def sec_facts(symbol: str) -> dict | None:
    p = _cached(SEC_CACHE, symbol)
    return _sec(symbol.upper(), p.stat().st_mtime) if p.exists() else None


def _years(rows: list) -> list[tuple[date, date, float]]:
    """Full fiscal years only (start, end, value), newest last; a restated year keeps its latest filing."""
    out: dict[date, tuple] = {}
    for start, end, value, _filed in rows:
        s, e = date.fromisoformat(start), date.fromisoformat(end)
        if 350 <= (e - s).days <= 380:
            out[e] = (s, e, value)
    return [out[k] for k in sorted(out)]


def _splits_after(symbol: str, day: date) -> float:
    try:
        events = json.loads(_cached(SPLIT_CACHE, symbol).read_text())
    except (OSError, ValueError):
        return 1.0
    f = 1.0
    for e in events:
        if date.fromisoformat(e["date"]) > day:
            f *= e["ratio"]
    return f


def health(session: Session, symbol: str, market: str = "US") -> dict:
    """Up to seven plain checks, each with its number, a word (good / ok / weak, or neutral for price and
    dividends) and one sentence. From the last full fiscal year in SEC filings and stored prices."""
    symbol = symbol.upper()
    inst = session.scalar(select(Instrument).where(Instrument.symbol == symbol, Instrument.market == market))
    if inst is None:
        return {"available": False, "reason": f"{symbol} is not stored for this market."}
    bars = session.execute(select(PriceBar.session_date, PriceBar.close).where(PriceBar.instrument_id == inst.id)
                           .order_by(PriceBar.session_date.desc()).limit(253)).all()[::-1]
    if len(bars) < 30:
        return {"available": False, "reason": "Not enough price history yet."}
    last_day, close = bars[-1]
    checks: list[dict] = []

    facts = sec_facts(symbol) if market == "US" else None
    fy = None
    if facts:
        flows, inst_facts = facts.get("flows") or {}, facts.get("instants") or {}
        ni, rev, cfo = (_years(flows.get(k, [])) for k in ("ni", "rev", "cfo"))
        bank = group_of(session.scalar(select(CompanyProfile.sic).where(CompanyProfile.instrument_id == inst.id))) in (
            "Banks & lending", "Insurance", "Investing firms")
        if ni:
            fy = ni[-1][1]
        m = ni[-1][2] / rev[-1][2] if ni and rev and rev[-1][1] == ni[-1][1] and rev[-1][2] else None
        if m is not None and m > 1:  # profit above sales means the filing's revenue tag doesn't fit; show nothing
            rev, m = [], None
        if m is not None:
            checks.append({"key": "profit", "label": "Profitable", "value": f"{m:.0%} margin",
                           "level": "good" if m > 0.1 else "ok" if m > 0 else "weak",
                           "text": f"Kept {m * 100:.0f} cents of profit from each dollar of sales." if m > 0
                           else "Lost money over the last full year."})
        if len(rev) >= 2 and rev[-2][2] and (rev[-1][1] - rev[-2][1]).days < 400:
            g = rev[-1][2] / rev[-2][2] - 1
            checks.append({"key": "growth", "label": "Growing", "value": f"{g:+.0%} sales",
                           "level": "good" if g > 0.08 else "ok" if g > 0 else "weak",
                           "text": f"Sales {'grew' if g >= 0 else 'shrank'} {abs(g):.0%} on the year before."})
        if ni and cfo and cfo[-1][1] == ni[-1][1] and not bank:  # lenders' cash flow mixes in loans: meaningless here
            n, c = ni[-1][2], cfo[-1][2]
            r = c / n if n > 0 else None
            checks.append({"key": "cash", "label": "Cash backs profit", "value": f"{r:.1f}× profit" if r else "—",
                           "level": ("good" if r >= 1 else "ok" if r >= 0.7 else "weak") if r else ("ok" if c > 0 else "weak"),
                           "text": ("More cash came in than the profit reported: a healthy sign." if r and r >= 1
                                    else "Less cash came in than the profit reported; worth asking why." if r
                                    else "Brought in cash despite a loss." if c > 0 else "Burned cash over the year.")})
        eq, assets = inst_facts.get("equity", []), inst_facts.get("assets", [])
        if eq and assets and eq[-1][0] == assets[-1][0] and assets[-1][1]:
            share = eq[-1][1] / assets[-1][1]
            checks.append({"key": "debt", "label": "Low debt", "value": f"{share:.0%} owned outright",
                           "level": "ok" if bank else "good" if share > 0.4 else "ok" if share > 0.15 else "weak",
                           "text": (f"Owners' money is {share:.0%} of what it holds; banks and insurers normally run on "
                                    "far more borrowing, so this is usual for them." if bank else
                                    f"Owners' money is {share:.0%} of what it holds; the rest is borrowed or owed."
                                    if share > 0 else "Owes more than it owns on paper (negative equity).")})
        # companies with several share classes stopped reporting one total count years ago: an old count gives a false P/E
        shares = [r for r in facts.get("shares") or [] if (last_day - date.fromisoformat(r[0])).days <= 200]
        if ni and shares and ni[-1][2]:
            sh_day = date.fromisoformat(shares[-1][0])
            cap = shares[-1][1] * close * _splits_after(symbol, sh_day)
            if ni[-1][2] > 0:
                pe = cap / ni[-1][2]
                checks.append({"key": "price", "label": "Price vs profit", "value": f"P/E {pe:.0f}", "level": "neutral",
                               "text": f"You pay about {pe:.0f} years of last year's profit for the company. "
                                       f"{'Low' if pe < 15 else 'Typical' if pe < 30 else 'High'}: "
                                       f"{'the market expects little growth, or sees risk' if pe < 15 else 'about average for big US stocks' if pe < 30 else 'the market expects strong growth'}."})
            else:
                checks.append({"key": "price", "label": "Price vs profit", "value": "no profit", "level": "neutral",
                               "text": "Made a loss, so there is no price-to-profit number; the price rests on hopes for later."})

    divs = session.scalars(select(CorporateEvent.amount).where(
        CorporateEvent.instrument_id == inst.id, CorporateEvent.kind == "ex_dividend",
        CorporateEvent.event_date > last_day - timedelta(days=365), CorporateEvent.event_date <= last_day)).all()
    paid = sum(a for a in divs if a)
    checks.append({"key": "dividend", "label": "Pays dividends", "value": f"{paid / close:.1%} a year" if paid else "none",
                   "level": "neutral", "text": f"Paid {paid:g} per share over the last year ({len(divs)} payments), about "
                   f"{paid / close:.1%} of today's price." if paid else "Paid no dividend in the last year (common for growing companies)."})

    rets = [bars[i][1] / bars[i - 1][1] - 1 for i in range(1, len(bars))]
    vol = (sum(r * r for r in rets) / len(rets)) ** 0.5 * 252 ** 0.5
    checks.append({"key": "steady", "label": "Steady price", "value": f"{vol:.0%} a year",
                   "level": "good" if vol < 0.25 else "ok" if vol < 0.4 else "weak",
                   "text": f"Its price swings about {vol:.0%} in a typical year; "
                           f"{'calmer than most stocks' if vol < 0.25 else 'about average' if vol < 0.4 else 'much bumpier than most stocks'}."})
    return {"available": True, "symbol": symbol, "as_of_session": str(last_day), "fiscal_year_end": str(fy) if fy else None,
            "source": "SEC filings (company's own reports) and stored daily prices" if facts else "Stored daily prices",
            "checks": checks,
            "note": "Facts about the past, not a rating or a forecast. Green means healthier on that one check, nothing more."}


# ---------- why did it move? ----------

def why_moved(session: Session, inst: Instrument, day: date) -> list[dict]:
    """Headlines and SEC filings published from the day before to the end of `day` (UTC), newest first."""
    start = datetime.combine(day - timedelta(days=1), datetime.min.time(), timezone.utc)
    end = datetime.combine(day + timedelta(days=1), datetime.min.time(), timezone.utc)
    heads = session.execute(select(Headline.title, Headline.publisher, Headline.url, Headline.published_at).where(
        Headline.market == inst.market, Headline.symbol == inst.symbol, Headline.published_at >= start,
        Headline.published_at < end).order_by(Headline.published_at.desc()).limit(3)).all()
    files = session.execute(select(NewsItem.title, NewsItem.url, NewsItem.published_at).where(
        NewsItem.instrument_id == inst.id, NewsItem.published_at >= start, NewsItem.published_at < end)
        .order_by(NewsItem.published_at.desc()).limit(2)).all()
    out = [{"title": t, "source": p or "News", "url": u, "at": a.isoformat()} for t, p, u, a in heads]
    out += [{"title": t, "source": "SEC filing", "url": u, "at": a.isoformat()} for t, u, a in files]
    return out


# ---------- heatmap ----------

def last_moves(session: Session, market: str) -> list[tuple[str, str | None, float, date]]:
    """(symbol, sic, % change on its latest session, session) for every stock in the market."""
    rank = func.row_number().over(partition_by=PriceBar.instrument_id, order_by=PriceBar.session_date.desc()).label("r")
    q = select(PriceBar.instrument_id, PriceBar.session_date, PriceBar.close, rank).join(Instrument).where(
        Instrument.market == market).subquery()
    rows = session.execute(select(q.c.instrument_id, q.c.session_date, q.c.close, q.c.r).where(q.c.r <= 2)).all()
    by: dict[int, dict] = {}
    for iid, d, c, r in rows:
        by.setdefault(iid, {})[r] = (d, c)
    meta = dict((i, (s, sic)) for i, s, sic in session.execute(select(Instrument.id, Instrument.symbol, CompanyProfile.sic)
                .outerjoin(CompanyProfile, CompanyProfile.instrument_id == Instrument.id).where(Instrument.market == market)))
    latest = max((v[1][0] for v in by.values() if 1 in v), default=None)
    return [(meta[i][0], meta[i][1], (v[1][1] / v[2][1] - 1) * 100, v[1][0])
            for i, v in by.items() if 1 in v and 2 in v and v[1][0] == latest and i in meta]


def heatmap(session: Session, market: str = "US") -> dict:
    funds = ("SPY", "QQQ", "IWM", "DIA", MARKETS[market].index_proxy)
    moves = [m for m in last_moves(session, market) if m[0] not in funds]
    if not moves:
        return {"available": False, "reason": "No prices stored yet."}
    groups: dict[str, list] = {}
    for sym, sic, chg, _ in moves:
        # US groups come from SEC industry codes; UK and India from the index lists' sectors
        group = group_of(sic) if market == "US" else listings().get((sym, market), ("", None))[1] or "Other"
        groups.setdefault(group, []).append((sym, chg))
    tiles = []
    for g, items in groups.items():
        items.sort(key=lambda x: -x[1])
        tiles.append({"group": g, "stocks": len(items), "avg": round(sum(c for _, c in items) / len(items), 2),
                      "up": sum(c > 0 for _, c in items),
                      "best": [{"symbol": s, "change_pct": round(c, 2)} for s, c in items[:2]],
                      "worst": [{"symbol": s, "change_pct": round(c, 2)} for s, c in items[max(2, len(items) - 2):][::-1]]})  # never repeats a "best" stock
    tiles.sort(key=lambda t: -t["stocks"])
    # tiny groups swing on one stock, so only groups of 5+ are named (3+ in the ~50-stock India and ~100-stock UK lists)
    least = 5 if len(moves) >= 200 else 3
    named = [t for t in tiles if t["group"] != "Other" and t["stocks"] >= least] or tiles
    up = sum(t["avg"] > 0 for t in named)
    top, low = max(named, key=lambda t: t["avg"]), min(named, key=lambda t: t["avg"])
    mood = "Most groups rose" if up > len(named) * 0.6 else "Most groups fell" if up < len(named) * 0.4 else "A mixed day"
    summary = (f"{mood} ({up} of {len(named)} up). {top['group']} did best ({top['avg']:+.1f}% on average), "
               f"{low['group']} did worst ({low['avg']:+.1f}%).") if len(named) > 1 else \
              f"Stocks moved {named[0]['avg']:+.1f}% on average; {named[0]['up']} of {named[0]['stocks']} rose."
    return {"available": True, "market": market, "session": str(moves[0][3]), "summary": summary, "tiles": tiles,
            "grouping": "Industry from each company's SEC code (grouped by MarketMind)" if market == "US" else
                        f"Industry from the {'FTSE 100' if market == 'UK' else 'Nifty 50'} list's sectors on Wikipedia (grouped by MarketMind)"}


# ---------- starter lists ----------

_LISTS: dict[str, tuple[datetime, dict]] = {}


def starter_lists(session: Session, now: datetime, market: str = "US") -> dict:
    """Ready-made lists instead of raw filters, kept for an hour (they read ~500 filings). Each says how it was picked."""
    # shortcut: in-memory cache per process, fine for one API container; move to the hourly job if it grows
    hit = _LISTS.get(market)
    if hit and now - hit[0] < timedelta(hours=1):
        return hit[1]
    _LISTS[market] = (now, out := _starter_lists(session, now, market))
    return out


def _starter_lists(session: Session, now: datetime, market: str) -> dict:
    moves = {s: c for s, _, c, _ in last_moves(session, market)}
    insts = dict(session.execute(select(Instrument.symbol, Instrument.id).where(Instrument.market == market)).all())
    year_ago = now.date() - timedelta(days=395)

    # dividend payers: 4+ payments in ~13 months and a calm price
    pays = session.execute(select(Instrument.symbol, func.count(), func.sum(CorporateEvent.amount)).join(Instrument).where(
        Instrument.market == market, CorporateEvent.kind == "ex_dividend", CorporateEvent.event_date > year_ago,
        CorporateEvent.event_date <= now.date()).group_by(Instrument.symbol)).all()
    steady = []
    for s, n, total in pays:
        if n < 4 or not total:
            continue
        h = health(session, s, market)
        if not h["available"]:
            continue
        vol = next(c for c in h["checks"] if c["key"] == "steady")
        div = next(c for c in h["checks"] if c["key"] == "dividend")
        if vol["level"] == "good":
            steady.append({"symbol": s, "detail": f"{div['value']} · price swings {vol['value']}", "change_pct": moves.get(s),
                           "sort": float(div["value"].split("%")[0])})
    steady.sort(key=lambda x: -x["sort"])

    # insiders buying with their own money (SEC Form 4 open-market purchases), last 90 days
    buys: dict[str, float] = {}
    for s, d in session.execute(select(Instrument.symbol, NewsItem.details).join(Instrument).where(
            Instrument.market == market, NewsItem.category == "insider_transaction",
            NewsItem.published_at > now - timedelta(days=90))):
        v = ((d or {}).get("insider") or {}).get("buy_value") or 0
        if v > 0:
            buys[s] = buys.get(s, 0) + v
    insider = [{"symbol": s, "detail": f"insiders bought ~${v:,.0f}", "change_pct": moves.get(s), "sort": v}
               for s, v in sorted(buys.items(), key=lambda x: -x[1])]

    # profitable and growing, from SEC filings
    growing = []
    if market == "US":
        for s in insts:
            if not _cached(SEC_CACHE, s).exists():
                continue
            h = health(session, s, market)
            lv = {c["key"]: c for c in h.get("checks", [])}
            if lv.get("profit", {}).get("level") == "good" and lv.get("growth", {}).get("level") == "good" \
                    and lv.get("cash", {}).get("level") in ("good", "ok"):
                g = float(lv["growth"]["value"].split("%")[0])
                growing.append({"symbol": s, "detail": f"{lv['growth']['value']} · {lv['profit']['value']}",
                                "change_pct": moves.get(s), "sort": g})
        growing.sort(key=lambda x: -x["sort"])

    def cut(rows):
        return [{k: v for k, v in r.items() if k != "sort"} for r in rows[:12]]

    return {"market": market, "lists": [
        {"key": "dividends", "title": "Steady dividend payers",
         "how": "Paid at least 4 dividends in the last 13 months and the price swings less than 25% a year. Highest yield first.",
         "items": cut(steady), "total": len(steady)},
        {"key": "growing", "title": "Profitable and growing",
         "how": "Last full year (SEC filings): profit margin above 10%, sales up more than 8%, and the cash coming in backs the profit. Fastest growth first.",
         "items": cut(growing), "total": len(growing)},
        {"key": "insiders", "title": "Insiders buying",
         "how": "Company directors or officers bought shares with their own money in the last 90 days (SEC Form 4). Largest first. Insiders sell for many reasons; buying is rarer.",
         "items": cut(insider), "total": len(insider)},
    ], "note": "Lists describe the past. Being on a list is not a reason to buy."}


if __name__ == "__main__":  # python -m app.services.insights  (fills missing industries; needs SEC_USER_AGENT)
    from app.config import get_settings
    from app.db import get_engine
    from app.providers.sec_edgar import SecEdgarProvider
    logging.basicConfig(level="INFO", format="%(levelname)s %(message)s")
    with Session(get_engine()) as s:
        log.info("industries stored for %d stocks", fill_profiles(s, SecEdgarProvider(get_settings().sec_user_agent)))
