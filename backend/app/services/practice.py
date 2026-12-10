"""Practice portfolio: the "how" part. Pretend money, real stored prices. Each trade fills at the latest stored
close (end-of-day data, so this is "as if you traded at the close") and keeps what the models said at that moment,
so the user can later compare the plan with what happened. Never connected to a broker."""

from datetime import date, datetime

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.forecasting.service import latest_backtests, primary_model
from app.markets import MARKETS
from app.models import Instrument, PracticeAccount, PracticeTrade, Prediction, PriceBar
from app.services.feeds import story_context
from app.services.watchlist import recent_closes

STARTING_CASH = 10_000.0
STALE_DAYS = 7  # refuse to trade on a price older than this: the stock may have stopped updating


class PracticeError(ValueError):
    pass


def account(session: Session, user_id: int, market: str, now: datetime) -> PracticeAccount:
    acc = session.scalar(select(PracticeAccount).where(PracticeAccount.user_id == user_id, PracticeAccount.market == market))
    if acc is None:
        start = _close(session, market, MARKETS[market].index_proxy)
        acc = PracticeAccount(user_id=user_id, market=market, starting_cash=STARTING_CASH, cash=STARTING_CASH,
                              started_at=now, start_session=start[0] if start else now.date())
        session.add(acc)
        session.commit()
    return acc


def _close(session: Session, market: str, symbol: str) -> tuple[date, float] | None:
    c = recent_closes(session, market, {symbol}, n=1).get(symbol)
    return c[-1] if c else None


def _holdings(trades: list[PracticeTrade]) -> dict[str, dict]:
    """symbol -> {shares, cost}: average-cost accounting; a sale removes cost in proportion to shares sold."""
    h: dict[str, dict] = {}
    for t in trades:
        p = h.setdefault(t.symbol, {"shares": 0.0, "cost": 0.0})
        if t.side == "buy":
            p["shares"] += t.shares
            p["cost"] += t.shares * t.price
        else:
            p["cost"] -= p["cost"] * (t.shares / p["shares"])
            p["shares"] -= t.shares
    return {s: p for s, p in h.items() if p["shares"] > 1e-9}


def _context(session: Session, market: str, symbol: str) -> dict:
    """What the models said when the trade was made, kept with the trade."""
    out: dict = story_context(session, market, {symbol}).get(symbol, {})
    backtests = latest_backtests(session, market)
    primary = primary_model(backtests) if backtests else None
    p = session.scalar(select(Prediction).join(Instrument).where(
        Instrument.market == market, Instrument.symbol == symbol, Prediction.model_version == primary)
        .order_by(Prediction.target_session.desc()).limit(1)) if primary else None
    if p:
        out["forecast"] = {"for": str(p.target_session), "p_up": round(p.p_up, 3),
                           "range": [round(p.range_low, 2), round(p.range_high, 2)]}
    return out


def trade(session: Session, user_id: int, market: str, symbol: str, side: str, now: datetime,
          amount: float | None = None, shares: float | None = None) -> PracticeTrade:
    """Buy by money amount (fractional shares allowed), sell by shares or "all" (shares=None, amount=None)."""
    symbol = symbol.upper()
    acc = account(session, user_id, market, now)
    last = _close(session, market, symbol)
    if last is None:
        raise PracticeError(f"No stored price for {symbol}.")
    day, price = last
    if (now.date() - day).days > STALE_DAYS:
        raise PracticeError(f"{symbol}'s last stored price is from {day}; it may have stopped trading.")
    held = _holdings(list(session.scalars(select(PracticeTrade).where(PracticeTrade.account_id == acc.id)
                                          .order_by(PracticeTrade.id)))).get(symbol, {"shares": 0.0})["shares"]
    if side == "buy":
        if amount is None or amount <= 0:
            raise PracticeError("Enter how much pretend money to put in.")
        if amount > acc.cash + 1e-6:
            raise PracticeError(f"Not enough pretend cash: {acc.cash:,.2f} left.")
        qty = amount / price
        acc.cash -= amount
    elif side == "sell":
        qty = held if shares is None else shares
        if qty <= 0 or held <= 0:
            raise PracticeError(f"You don't hold any {symbol}.")
        if qty > held + 1e-9:
            raise PracticeError(f"You hold only {held:.4f} shares of {symbol}.")
        acc.cash += qty * price
    else:
        raise PracticeError("Side must be buy or sell.")
    t = PracticeTrade(account_id=acc.id, symbol=symbol, side=side, shares=qty, price=price, session_date=day,
                      made_at=now, context=_context(session, market, symbol))
    session.add(t)
    session.commit()
    return t


def reset(session: Session, user_id: int, market: str) -> None:
    session.execute(delete(PracticeAccount).where(PracticeAccount.user_id == user_id, PracticeAccount.market == market))
    session.commit()


def portfolio(session: Session, user_id: int, market: str, now: datetime) -> dict:
    acc = account(session, user_id, market, now)
    trades = list(session.scalars(select(PracticeTrade).where(PracticeTrade.account_id == acc.id).order_by(PracticeTrade.id)))
    hold = _holdings(trades)
    proxy = MARKETS[market].index_proxy
    closes = recent_closes(session, market, set(hold) | {proxy})
    positions = []
    for s, h in hold.items():
        c = closes.get(s, [])
        price = c[-1][1] if c else None
        rets = [c[i][1] / c[i - 1][1] - 1 for i in range(1, len(c))]
        typical = (sum(r * r for r in rets) / len(rets)) ** 0.5 if rets else None
        value = h["shares"] * price if price else None
        positions.append({"symbol": s, "shares": round(h["shares"], 6), "avg_cost": round(h["cost"] / h["shares"], 4),
                          "price": price, "session": str(c[-1][0]) if c else None, "value": value,
                          "gain": value - h["cost"] if value is not None else None,
                          "gain_pct": (value / h["cost"] - 1) * 100 if value and h["cost"] else None,
                          # 90% of days move less than ~1.645 typical moves
                          "normal_day_swing": value * 1.645 * typical if value and typical else None})
    invested = sum(p["value"] or 0 for p in positions)
    total = acc.cash + invested
    bench = None
    start = session.scalar(select(Instrument.id).where(Instrument.market == market, Instrument.symbol == proxy))
    if start and closes.get(proxy):
        first = session.scalar(select(PriceBar.close).where(PriceBar.instrument_id == start,
                                                             PriceBar.session_date <= acc.start_session)
                               .order_by(PriceBar.session_date.desc()).limit(1))
        if first:
            bench = {"symbol": proxy, "from": str(acc.start_session), "value": acc.starting_cash * closes[proxy][-1][1] / first}
    return {
        "market": market, "starting_cash": acc.starting_cash, "cash": acc.cash, "invested": invested, "total": total,
        "gain": total - acc.starting_cash, "gain_pct": (total / acc.starting_cash - 1) * 100,
        "started_at": acc.started_at.isoformat(), "benchmark": bench,
        "positions": sorted(positions, key=lambda p: -(p["value"] or 0)),
        "trades": [{"id": t.id, "symbol": t.symbol, "side": t.side, "shares": round(t.shares, 6), "price": t.price,
                    "session": str(t.session_date), "made_at": t.made_at.isoformat(), "context": t.context}
                   for t in reversed(trades)][:100],
        "note": "Pretend money only. Trades fill at the latest stored close (end of day), with no fees; real trading "
                "has costs and fills at live prices.",
    }
