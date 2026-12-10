"""Daily briefing: what MarketMind's models say about the next session, in plain words, with their records.

Built only from what is already stored (the nightly forecasts, the weekly outlook, the calendar), so it costs
nothing to show and every number can be traced. It never adds confidence the records don't support.
"""

from datetime import date, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.forecasting.service import latest_backtests, live_performance, primary_model
from app.markets import MARKETS
from app.models import Instrument, Outlook, Prediction, PriceBar
from app.services.feeds import list_events, story_context

TOP = 5


def nice(d) -> str:
    """'Mon 7 Dec' from a date or ISO string."""
    d = date.fromisoformat(str(d)[:10])
    return f"{d:%a} {d.day} {d:%b}"


def lean(p_up: float) -> str:
    """Plain words for a next-day probability. Daily models rarely leave 45-55%, so most days read as a coin flip."""
    gap = abs(p_up - 0.5)
    side = "up" if p_up >= 0.5 else "down"
    if gap < 0.03:
        return "coin flip"
    return f"slight lean {side}" if gap < 0.07 else f"leans {side}"


def daily_briefing(session: Session, now: datetime, market: str = "US") -> dict:
    backtests = latest_backtests(session, market)
    primary = primary_model(backtests) if backtests else None
    target = session.scalar(select(func.max(Prediction.target_session)).join(Instrument)
                            .where(Instrument.market == market, Prediction.model_version == primary)) if primary else None
    if target is None:
        return {"available": False, "market": market,
                "reason": "No daily forecasts stored yet. They are made after each close by the hourly job."}

    rows = session.execute(
        select(Instrument.symbol, Prediction.p_up, Prediction.last_close, Prediction.range_low, Prediction.range_high,
               Prediction.as_of_session)
        .join(Instrument).where(Instrument.market == market, Prediction.model_version == primary,
                                Prediction.target_session == target)).all()
    stocks = [{"symbol": s, "p_up": round(p, 3), "lean": lean(p), "last_close": round(c, 2),
               "range_90": [round(lo, 2), round(hi, 2)], "typical_move_pct": round((hi - lo) / 2 / c * 100, 1)}
              for s, p, c, lo, hi, _ in rows]
    as_of = rows[0][5]
    by_p = sorted(stocks, key=lambda r: r["p_up"])
    proxy = MARKETS[market].index_proxy
    index = next((r for r in stocks if r["symbol"] == proxy), None)
    ctx = story_context(session, market, {proxy})
    bt = backtests[primary]["overall"]
    live = live_performance(session, now, 90, market=market).get(primary, {}).get("overall")

    out = {
        "available": True, "market": market, "as_of_session": str(as_of), "target_session": str(target),
        "model": primary,
        "index": index and {**index, "name": MARKETS[market].index_name, "last_move": ctx.get(proxy, {}).get("move")},
        "breadth": {"stocks": len(stocks), "lean_up": sum(r["p_up"] >= 0.5 for r in stocks)},
        "leans_up": by_p[::-1][:TOP], "leans_down": by_p[:TOP],
        "record": {"backtest_accuracy": bt["accuracy"], "always_up_accuracy": bt["naive_accuracy"],
                   "range_coverage_90": bt["range_coverage_90"], "backtest_days": bt["n"],
                   "verdict": backtests[primary]["verdict"]["reason"],
                   "live_90d_accuracy": live and live["accuracy"], "live_90d_n": live and live["n"]},
        "earnings": list_events(session, market, date.fromisoformat(str(target)),
                                date.fromisoformat(str(target)) + timedelta(days=2))[:12],
        "weekly": _weekly(session) if market == "US" else None,
    }
    out["summary"] = _summary(out)
    out["disclaimer"] = ("Statistical leanings from stored end-of-day data, not investment advice. Next-day direction "
                         "is close to random; the ranges are the more useful part.")
    return out


def _weekly(session: Session) -> dict | None:
    row = session.scalar(select(Outlook).order_by(Outlook.as_of.desc()).limit(1))
    if not row:
        return None
    p = row.payload
    pick = lambda rows: [{k: r[k] for k in ("symbol", "close", "week_change_pct")}  # noqa: E731
                         | {"agree": len(r["bullish"] if rows is p["up"] else r["bearish"])} for r in rows[:TOP]]
    return {"as_of": p["as_of"], "window_end": p["window_end"], "agents": len(p["agents"]),
            "up": pick(p["up"]), "down": pick(p["down"]),
            "market_level": p["market"]["level"], "market_checks": p["market"]["checks"],
            "market_labels": p["market"]["labels"], "judge_up_per_year_pct": p["judge"]["up"]["per_year_pct"],
            "judge_up_weeks_right": p["judge"]["up"]["weeks_right"]}


def _summary(b: dict) -> list[str]:
    """Three to five plain sentences: what the models say, how sure they are, and what to watch."""
    lines, r = [], b["record"]
    i = b["index"]
    if i:
        move = i["last_move"]
        c = move and move["change_pct"]
        did = "was flat" if move and abs(c) < 0.05 else f"{'rose' if c and c > 0 else 'fell'} {abs(c or 0):.1f}%"
        first = f"{i['name']} ({i['symbol']}) {did} on {nice(move['session'])}. " if move else ""
        lines.append(f"{first}For {nice(b['target_session'])} the daily model gives it a {i['p_up']:.0%} chance of closing "
                     f"higher: {i['lean']}.")
        lines.append(f"On 9 days in 10 it closes between {i['range_90'][0]:,} and {i['range_90'][1]:,} "
                     f"(about ±{i['typical_move_pct']}%). Ranges like this held {r['range_coverage_90']:.0%} of the time "
                     f"over {r['backtest_days']:,} tested stock-days.")
    br = b["breadth"]
    lines.append(f"Across {br['stocks']} stocks the model leans up on {br['lean_up']} and down on "
                 f"{br['stocks'] - br['lean_up']}. Its direction calls were right {r['backtest_accuracy']:.1%} of the "
                 f"time, against {r['always_up_accuracy']:.1%} for simply saying \"up\" every day.")
    w = b["weekly"]
    if w:
        risk = "risk-on" if w["market_level"] >= 3 else "mixed" if w["market_level"] == 2 else "risk-off"
        lines.append(f"Weekly view ({w['agents']} agents, to {nice(w['window_end'])}): the market reads {risk} "
                     f"({w['market_level']} of 4 checks). Top lean-up pick: {w['up'][0]['symbol']}; top lean-down: "
                     f"{w['down'][0]['symbol']}.")
    if b["earnings"]:
        names = ", ".join(e["symbol"] for e in b["earnings"][:5])
        lines.append(f"Earnings soon: {names}. Reports can move a stock sharply either way; the models don't use them.")
    return lines


# ---------- one stock, in plain words ----------

def after_days_like(closes: list[float], years: int = 5) -> dict | None:
    """Over the last `years`, after days that moved at least as much as the latest day in the same direction:
    how often the next day closed higher, against how often any day did. Counts, not a forecast."""
    c = closes[-(252 * years + 2):]
    r = [c[i] / c[i - 1] - 1 for i in range(1, len(c))]
    if len(r) < 260:
        return None
    today, past = r[-1], r[:-1]
    if abs(today) < 0.005:
        return None  # a quiet day: "days like this" would be most days
    nxt = [past[i + 1] for i in range(len(past) - 1) if (past[i] <= today if today < 0 else past[i] >= today)]
    if len(nxt) < 10:
        return None
    return {"days": len(nxt), "next_up": round(sum(x > 0 for x in nxt) / len(nxt), 3),
            "all_up": round(sum(x > 0 for x in past) / len(past), 3), "years": round(len(past) / 252, 1)}


def stock_note(session: Session, symbol: str, now: datetime, market: str = "US") -> dict:
    """A few plain sentences about one stock: what happened, how unusual it was, what the models say (with their
    record), what a normal day means in money, and what's coming up. Built from stored data only."""
    symbol = symbol.upper()
    inst = session.scalar(select(Instrument).where(Instrument.symbol == symbol, Instrument.market == market))
    if not inst:
        return {"available": False, "reason": f"{symbol} is not stored for this market."}
    rows = session.execute(select(PriceBar.session_date, PriceBar.close).where(PriceBar.instrument_id == inst.id)
                           .order_by(PriceBar.session_date)).all()
    if len(rows) < 22:
        return {"available": False, "reason": "Not enough price history yet."}
    closes = [c for _, c in rows]
    day, close, move = rows[-1][0], closes[-1], (closes[-1] / closes[-2] - 1) * 100
    rets = [closes[i] / closes[i - 1] - 1 for i in range(len(closes) - 20, len(closes))]
    typical = (sum(x * x for x in rets) / len(rets)) ** 0.5 * 100  # recent typical daily move, in %
    lines: list[dict] = []

    size = "a big move for it" if abs(move) > 2 * typical else "a normal-sized move for it" if abs(move) > 0.5 * typical else "a quiet day for it"
    idx = story_context(session, market, {MARKETS[market].index_proxy}).get(MARKETS[market].index_proxy, {}).get("move")
    vs = ""
    if idx and idx["session"] == str(day) and symbol != MARKETS[market].index_proxy:
        vs = f", while the market ({MARKETS[market].index_proxy}) {'rose' if idx['change_pct'] >= 0 else 'fell'} {abs(idx['change_pct']):.1f}%"
    lines.append({"kind": "what", "text": f"On {nice(day)} {symbol} {'rose' if move >= 0 else 'fell'} {abs(move):.1f}% to "
                  f"{close:,.2f}{vs}. Its typical daily move lately is about {typical:.1f}%, so this was {size}."})

    from app.services.insights import why_moved
    news = why_moved(session, inst, day)
    if news:
        lines.append({"kind": "why", "text": f"News around that day ({len(news)} item{'s' if len(news) > 1 else ''} below). "
                      "These may explain the move, or may not: a story appearing the same day doesn't prove it caused it.",
                      "links": news})
    elif size != "a quiet day for it":
        lines.append({"kind": "why", "text": f"No company news is stored for that day. Moves without news often follow the "
                      f"whole market or the stock's industry; see the market map on the Dashboard."})

    hist = after_days_like(closes)
    if hist:
        lines.append({"kind": "history", "text": f"In the last {hist['years']:g} years, {symbol} had {hist['days']} days that "
                      f"{'fell' if move < 0 else 'rose'} at least this much. The next day it closed higher "
                      f"{hist['next_up']:.0%} of the time, against {hist['all_up']:.0%} on an average day. "
                      f"{'About the same: history gives no real edge here.' if abs(hist['next_up'] - hist['all_up']) < 0.06 else 'A difference, but past counts are not a promise.'}"})

    backtests = latest_backtests(session, market)
    primary = primary_model(backtests) if backtests else None
    p = session.scalar(select(Prediction).where(Prediction.instrument_id == inst.id, Prediction.model_version == primary)
                       .order_by(Prediction.target_session.desc()).limit(1)) if primary else None
    if p and p.target_session > day:
        bt = backtests[primary]["overall"]
        lines.append({"kind": "model", "text": f"For {nice(p.target_session)} the daily model gives a {p.p_up:.0%} chance of "
                      f"closing higher ({lean(p.p_up)}), and a 90% range of {p.range_low:,.2f} to {p.range_high:,.2f}. Its "
                      f"direction calls have been right {bt['accuracy']:.0%} of the time (saying \"up\" every day: "
                      f"{bt['naive_accuracy']:.0%}); its ranges held {bt['range_coverage_90']:.0%} of the time."})
        half = (p.range_high - p.range_low) / 2 / p.last_close
        lines.append({"kind": "money", "text": f"In money: on 9 days in 10, 1,000 invested in {symbol} would end the day "
                      f"between about {1000 * (1 - half):,.0f} and {1000 * (1 + half):,.0f}. Only put in what you can "
                      f"watch swing like that."})

    if market == "US":
        row = session.scalar(select(Outlook).order_by(Outlook.as_of.desc()).limit(1))
        s = (row.payload.get("stocks") or {}).get(symbol) if row else None
        if s:
            n = len(row.payload["agents"])
            lines.append({"kind": "model", "text": f"This week ({nice(row.payload['as_of'])} to {nice(row.payload['window_end'])}), "
                          f"{len(s['bullish'])} of {n} agents lean up and {len(s['bearish'])} lean down. Overall the judge ranks it "
                          f"{s['rank']} of {row.payload['stocks_scored']} (1 = most likely to beat the market). The agents have not beaten the index reliably."})

    events = list_events(session, market, now.date(), now.date() + timedelta(days=30), symbol)
    earn = next((e for e in events if e["kind"] == "earnings"), None)
    if earn:
        t = earn["details"].get("timing")
        lines.append({"kind": "when", "text": f"Earnings on {nice(earn['date'])}{f', {t}' if t else ''}. Stocks often move "
                      f"much more than usual on report days, in either direction; the models don't know the results."})
    div = next((e for e in events if e["kind"] == "ex_dividend"), None)
    if div and div["amount"] is not None:
        lines.append({"kind": "when", "text": f"Goes ex-dividend on {nice(div['date'])}: own it before that day to get "
                      f"the {div['amount']:g} per share payout."})
    return {"available": True, "symbol": symbol, "as_of_session": str(day), "lines": lines,
            "disclaimer": "Plain-words summary of stored data and model leanings. Not investment advice."}
