"""Daily briefing: what MarketMind's models say about the next session, in plain words, with their records.

Built only from what is already stored (the nightly forecasts, the weekly outlook, the calendar), so it costs
nothing to show and every number can be traced. It never adds confidence the records don't support.
"""

from datetime import date, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.forecasting.service import latest_backtests, live_performance, primary_model
from app.markets import MARKETS
from app.models import Instrument, Outlook, Prediction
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
