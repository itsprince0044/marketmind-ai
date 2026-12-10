"""Watchlist and alerts: the "when" part. A user follows stocks; alerts are worked out on read from stored facts
(earnings and dividend dates, the latest move, whether the close left its forecast range), so nothing is guessed."""

from datetime import date, datetime, timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.forecasting.service import latest_backtests, primary_model
from app.models import Instrument, Prediction, PriceBar, WatchItem
from app.services.briefing import nice
from app.services.feeds import list_events, story_context

MAX_ITEMS = 50
SOON_DAYS = 7  # earnings / ex-dividend this close count as "coming up"


class WatchError(ValueError):
    pass


def add(session: Session, user_id: int, market: str, symbol: str) -> None:
    symbol = symbol.upper()
    if not session.scalar(select(Instrument.id).where(Instrument.market == market, Instrument.symbol == symbol)):
        raise WatchError(f"{symbol} is not stored for this market; open its page once to load it.")
    if session.scalar(select(func.count()).select_from(WatchItem).where(WatchItem.user_id == user_id)) >= MAX_ITEMS:
        raise WatchError(f"A watchlist holds up to {MAX_ITEMS} stocks.")
    session.execute(insert(WatchItem).values(user_id=user_id, market=market, symbol=symbol)
                    .on_conflict_do_nothing(index_elements=["user_id", "market", "symbol"]))
    session.commit()


def remove(session: Session, user_id: int, market: str, symbol: str) -> None:
    session.execute(delete(WatchItem).where(WatchItem.user_id == user_id, WatchItem.market == market,
                                            WatchItem.symbol == symbol.upper()))
    session.commit()


def symbols(session: Session, user_id: int, market: str) -> list[str]:
    return list(session.scalars(select(WatchItem.symbol).where(WatchItem.user_id == user_id, WatchItem.market == market)
                                .order_by(WatchItem.added_at)))


def recent_closes(session: Session, market: str, syms: set[str], n: int = 22) -> dict[str, list[tuple[date, float]]]:
    """symbol -> its last n (session, close), oldest first."""
    rank = func.row_number().over(partition_by=PriceBar.instrument_id, order_by=PriceBar.session_date.desc()).label("r")
    q = select(Instrument.symbol, PriceBar.session_date, PriceBar.close, rank).join(Instrument).where(
        Instrument.market == market, Instrument.symbol.in_(syms)).subquery()
    out: dict[str, list] = {}
    for s, d, c, _ in session.execute(select(q).where(q.c.r <= n).order_by(q.c.symbol, q.c.session_date)):
        out.setdefault(s, []).append((d, c))
    return out


def alerts_for(symbol: str, closes: list[tuple[date, float]], events: list[dict], prediction, today: date) -> list[dict]:
    """Plain alerts for one stock, most urgent first. `prediction` is the forecast made for its latest session."""
    out = []
    for e in events:
        days = (e["date"] - today).days
        when = "today" if days == 0 else "tomorrow" if days == 1 else f"on {nice(e['date'])}"
        if e["kind"] == "earnings":
            t = e["details"].get("timing")
            out.append({"kind": "earnings", "level": "watch", "date": str(e["date"]),
                        "text": f"{symbol} reports earnings {when}{f' ({t})' if t else ''}. Expect a bigger move than usual, either way."})
        elif e["amount"] is not None:
            out.append({"kind": "dividend", "level": "info", "date": str(e["date"]),
                        "text": f"{symbol} goes ex-dividend {when} ({e['amount']:g} per share): own it before then to get it."})
    if len(closes) >= 3:
        rets = [closes[i][1] / closes[i - 1][1] - 1 for i in range(1, len(closes))]
        typical = (sum(r * r for r in rets[:-1]) / len(rets[:-1])) ** 0.5
        move, day = rets[-1], closes[-1][0]
        if typical and abs(move) > 2 * typical:
            out.append({"kind": "big_move", "level": "watch", "date": str(day),
                        "text": f"{symbol} {'jumped' if move > 0 else 'dropped'} {abs(move) * 100:.1f}% on {nice(day)}, "
                                f"about {abs(move) / typical:.1f}× its typical daily move."})
        if prediction is not None and not (prediction.range_low <= closes[-1][1] <= prediction.range_high):
            side = "above" if closes[-1][1] > prediction.range_high else "below"
            out.append({"kind": "outside_range", "level": "watch", "date": str(day),
                        "text": f"{symbol} closed {side} its expected range on {nice(day)} "
                                f"({prediction.range_low:,.2f}–{prediction.range_high:,.2f}). That happens on about 1 day in 10."})
    order = {"watch": 0, "info": 1}
    return sorted(out, key=lambda a: (order[a["level"]], a["date"]))


def watchlist(session: Session, user_id: int, market: str, now: datetime) -> dict:
    syms = symbols(session, user_id, market)
    if not syms:
        return {"market": market, "items": [], "alerts": []}
    closes = recent_closes(session, market, set(syms))
    ctx = story_context(session, market, set(syms))
    events = list_events(session, market, now.date(), now.date() + timedelta(days=SOON_DAYS))
    backtests = latest_backtests(session, market)
    primary = primary_model(backtests) if backtests else None
    preds = {}
    if primary:
        for s, p in session.execute(select(Instrument.symbol, Prediction).join(Instrument).where(
                Instrument.market == market, Instrument.symbol.in_(syms), Prediction.model_version == primary)
                .order_by(Prediction.target_session)):
            preds.setdefault(s, {})[p.target_session] = p
    items, alerts = [], []
    for s in syms:
        c = closes.get(s, [])
        last = c[-1][0] if c else None
        nxt = max(preds.get(s, {}), default=None)
        a = alerts_for(s, c, [e for e in events if e["symbol"] == s], preds.get(s, {}).get(last), now.date())
        alerts += a
        items.append({"symbol": s, "close": c[-1][1] if c else None, "session": str(last) if last else None,
                      "move": ctx.get(s, {}).get("move"), "agents": ctx.get(s, {}).get("agents"),
                      "next": nxt and {"session": str(nxt), "p_up": round(preds[s][nxt].p_up, 3),
                                       "range": [round(preds[s][nxt].range_low, 2), round(preds[s][nxt].range_high, 2)]},
                      "alerts": len(a)})
    return {"market": market, "items": items, "alerts": alerts}


def alert_count(session: Session, user_id: int, now: datetime) -> int:
    """Alerts across every market the user watches, for the menu badge."""
    markets = session.scalars(select(WatchItem.market).where(WatchItem.user_id == user_id).distinct())
    return sum(len(watchlist(session, user_id, m, now)["alerts"]) for m in markets)
