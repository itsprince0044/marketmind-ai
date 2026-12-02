"""News intelligence: SEC filings -> categorised company events -> evidence-based assessment.

Stored: facts (what, when published, when it happened, source link, filing text tone, insider trades).
Computed on read: the price reaction and the bullish / bearish / uncertain assessment, because the
reaction only exists after the event. The assessment therefore uses information from AFTER publication
and must never be used as a forecasting input as-is (look-ahead bias).
"""

import logging
import re
from collections import Counter
from datetime import date, datetime, timedelta

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import CompanyProfile, IngestionRun, Instrument, NewsItem, PriceBar
from app.providers.base import ProviderError
from app.providers.sec_edgar import EASTERN, SecEdgarProvider, parse_acceptance, parse_date
from app.services.indicators import add_indicators
from app.markets import MARKETS
from app.services.ingestion import finish_run, get_or_create_instrument
from app.services.validation import get_calendar

log = logging.getLogger(__name__)

# name -> (description, usual reading for shareholders or None when it depends on the content)
CATEGORIES: dict[str, tuple[str, str | None]] = {
    "earnings": ("Quarterly or annual results announced (8-K Item 2.02)", None),
    "quarterly_report": ("Quarterly report filed (10-Q)", None),
    "annual_report": ("Annual report filed (10-K)", None),
    "m_and_a": ("Acquisition or disposal completed (8-K Item 2.01)", None),
    "material_agreement": ("Material agreement entered or ended (8-K Items 1.01, 1.02)", None),
    "financing": ("New debt or other financial obligation (8-K Item 2.03)", None),
    "restructuring": ("Restructuring or exit costs (8-K Item 2.05)", None),
    "impairment": ("Material impairment charge (8-K Item 2.06)", "bearish"),
    "bankruptcy": ("Bankruptcy or receivership (8-K Item 1.03)", "bearish"),
    "delisting": ("Delisting notice or listing-rule failure (8-K Item 3.01)", "bearish"),
    "restatement": ("Earlier financial statements can no longer be relied on (8-K Item 4.02)", "bearish"),
    "auditor_change": ("Change of auditor (8-K Item 4.01)", None),
    "leadership": ("Director or executive departure or appointment (8-K Item 5.02)", None),
    "shareholder_vote": ("Shareholder meeting results (8-K Item 5.07)", None),
    "disclosure": ("Regulation FD or other voluntary disclosure (8-K Items 7.01, 8.01)", None),
    "other_8k": ("Other current report (8-K)", None),
    "insider_transaction": ("Insider trade reported on Form 4", None),
    "ownership_disclosure": ("Holder of 5% or more disclosed a position (Schedule 13D/13G)", None),
}

# 8-K items, most significant first: the first one present decides the category
ITEMS = [
    ("1.03", "bankruptcy", "Bankruptcy or receivership"),
    ("4.02", "restatement", "Non-reliance on previously issued financial statements"),
    ("3.01", "delisting", "Notice of delisting or failure to satisfy a listing rule"),
    ("2.06", "impairment", "Material impairments"),
    ("2.02", "earnings", "Results of operations and financial condition"),
    ("2.01", "m_and_a", "Completion of acquisition or disposition of assets"),
    ("1.01", "material_agreement", "Entry into a material definitive agreement"),
    ("1.02", "material_agreement", "Termination of a material definitive agreement"),
    ("2.05", "restructuring", "Costs associated with exit or disposal activities"),
    ("2.03", "financing", "Creation of a direct financial obligation"),
    ("5.02", "leadership", "Departure or appointment of directors or officers"),
    ("4.01", "auditor_change", "Change in certifying accountant"),
    ("5.07", "shareholder_vote", "Submission of matters to a vote of security holders"),
    ("7.01", "disclosure", "Regulation FD disclosure"),
    ("8.01", "disclosure", "Other events"),
]
ITEM_INFO = {code: (cat, name) for code, cat, name in ITEMS}
FORMS = {
    "10-Q": "quarterly_report", "10-K": "annual_report", "4": "insider_transaction",
    **{f: "ownership_disclosure" for f in (
        "SC 13D", "SC 13G", "SC 13D/A", "SC 13G/A", "SCHEDULE 13D", "SCHEDULE 13G", "SCHEDULE 13D/A", "SCHEDULE 13G/A")},
}

# Small hand-made finance word lists. Deliberately crude: counts are shown as evidence, never used alone.
POSITIVE = re.compile(r"\b(record|growth|grew|increas\w*|exceed\w*|strong\w*|improv\w*|outperform\w*|robust|"
                      r"accelerat\w*|expan\w*|profitab\w*|upgrad\w*|beat|favorabl\w*|momentum)\b", re.I)
NEGATIVE = re.compile(r"\b(declin\w*|decreas\w*|loss|losses|weak\w*|impair\w*|restructur\w*|layoffs?|litigation|"
                      r"lawsuits?|investigations?|downgrad\w*|shortfall|miss(?:ed|es)?|adverse\w*|delay\w*|recall\w*|"
                      r"default\w*|bankrupt\w*|write-?downs?|unfavorabl\w*|headwinds?|challeng\w*)\b", re.I)
NOTABLE_MOVE = 2.0  # percentage points of market-adjusted move that count as a real reaction
NEWS_REFRESH = timedelta(hours=6)


def categorize(form: str, items: str) -> tuple[str, str] | None:
    """(category, title) for forms we track, None for everything else."""
    if form in ("8-K", "8-K/A"):
        codes = [c.strip() for c in items.split(",") if c.strip() in ITEM_INFO]
        if not codes:
            return "other_8k", form
        category = min(codes, key=lambda c: [i[0] for i in ITEMS].index(c))
        return ITEM_INFO[category][0], f"{form}: " + "; ".join(ITEM_INFO[c][1] for c in codes)
    if form in FORMS:
        return FORMS[form], form
    return None


def text_tone(text: str) -> dict:
    lower = text.lower()
    # the forward-looking-statements boilerplate is full of risk words; drop it when it trails the release
    cut = lower.find("forward-looking statements")
    if cut > len(lower) * 0.5:
        text = text[:cut]
    pos = Counter(m.lower() for m in POSITIVE.findall(text))
    neg = Counter(m.lower() for m in NEGATIVE.findall(text))
    return {
        "positive": sum(pos.values()), "negative": sum(neg.values()),
        "top_positive": [w for w, _ in pos.most_common(5)], "top_negative": [w for w, _ in neg.most_common(5)],
    }


def tone_direction(tone: dict | None) -> int:
    if not tone:
        return 0
    total = tone["positive"] + tone["negative"]
    if total < 10:
        return 0
    balance = (tone["positive"] - tone["negative"]) / total
    return 1 if balance >= 0.3 else -1 if balance <= -0.3 else 0


def insider_summary(form4: dict) -> dict:
    """Open-market buys (code P) and sells (code S) are the only discretionary trades; others are grants etc."""
    buys = [t for t in form4["transactions"] if t["code"] == "P"]
    sells = [t for t in form4["transactions"] if t["code"] == "S"]

    def total(ts):
        return sum(t["shares"] or 0 for t in ts), sum((t["shares"] or 0) * (t["price"] or 0) for t in ts)

    (buy_sh, buy_val), (sell_sh, sell_val) = total(buys), total(sells)
    role = form4["officer_title"] or ", ".join(form4["roles"]) or "insider"
    if buys and not sells:
        action = f"bought {buy_sh:,.0f} shares (~${buy_val:,.0f})"
    elif sells and not buys:
        action = f"sold {sell_sh:,.0f} shares (~${sell_val:,.0f})"
    elif buys and sells:
        action = f"bought {buy_sh:,.0f} and sold {sell_sh:,.0f} shares"
    else:
        codes = sorted({t["code"] for t in form4["transactions"] if t["code"]})
        action = f"non-market transaction (codes {', '.join(codes) or 'none'})"
    return {"owner": form4["owner"], "role": role, "action": action, "buy_shares": buy_sh, "buy_value": round(buy_val, 2),
            "sell_shares": sell_sh, "sell_value": round(sell_val, 2), "rule_10b5_1": form4["rule_10b5_1"]}


def ingest_news(session: Session, provider: SecEdgarProvider, symbol: str, now: datetime,
                market: str = "US", lookback_days: int = 365, max_new: int = 100) -> IngestionRun:
    """Store new SEC filings for one symbol. Provider failures are audited, then re-raised."""
    symbol = symbol.upper()
    existed = session.scalar(select(Instrument.id).where(Instrument.symbol == symbol, Instrument.market == market))
    inst = get_or_create_instrument(session, symbol, market)
    run = IngestionRun(provider=provider.name, symbol=symbol, market=market, mode="news", started_at=now)
    issues: list[dict] = []
    try:
        cik, name = provider.company_for(symbol)
        sub = provider.submissions(cik)
        session.merge(CompanyProfile(instrument_id=inst.id, cik=cik, name=sub.get("name") or name,
                                     sic=sub.get("sic") or None, sic_description=sub.get("sicDescription") or None))
        recent = sub["filings"]["recent"]
        filings = [dict(zip(recent, values)) for values in zip(*recent.values())]
        known = set(session.scalars(select(NewsItem.source_id).where(
            NewsItem.source == provider.name, NewsItem.instrument_id == inst.id)))
        cutoff, stored = now - timedelta(days=lookback_days), 0

        for f in filings:  # newest first
            published = parse_acceptance(f["acceptanceDateTime"])
            if published < cutoff or stored >= max_new:
                break
            found = categorize(f["form"], f.get("items") or "")
            if f["accessionNumber"] in known or found is None:
                continue
            category, title = found
            acc = f["accessionNumber"]
            url = f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{acc.replace('-', '')}/{f['primaryDocument']}"
            details: dict = {"items": f.get("items") or "", "filing_date": f["filingDate"], "cik": cik}
            event_date = parse_date(f.get("reportDate") or None)
            try:
                if f["form"].startswith("8-K"):
                    text, text_url = provider.exhibit_text(cik, acc, f["primaryDocument"])
                    details["tone"] = text_tone(text)
                    details["text_url"] = text_url
                elif f["form"] == "4":
                    insider = insider_summary(provider.form4(cik, acc, f["primaryDocument"]))
                    details["insider"] = insider
                    title = f"Form 4: {insider['owner']} ({insider['role']}) {insider['action']}"
            except (ProviderError, ValueError, KeyError) as exc:  # keep the filing, note what couldn't be read
                details["enrichment_error"] = str(exc)[:200]
                issues.append({"accession": acc, "error": str(exc)[:200]})
            session.add(NewsItem(instrument_id=inst.id, source=provider.name, source_id=acc, form=f["form"],
                                 category=category, title=title[:300], url=url, published_at=published,
                                 event_date=event_date, details=details))
            stored += 1

        run.status, run.rows_received, run.rows_stored = "ok", len(filings), stored
        run.report = {"issues": issues}
    except ProviderError as exc:
        run.status, run.error = "error", str(exc)[:500]
        if not existed:
            session.delete(inst)
        finish_run(session, run)
        raise
    finish_run(session, run)
    return run


def needs_refresh(session: Session, symbol: str, now: datetime, market: str = "US") -> bool:
    last = session.scalar(select(IngestionRun.finished_at).where(
        IngestionRun.symbol == symbol, IngestionRun.market == market, IngestionRun.mode == "news",
        IngestionRun.status == "ok").order_by(IngestionRun.id.desc()).limit(1))
    return last is None or now - last > NEWS_REFRESH


# ---------- reading: reaction + assessment ----------

def reaction_session(published_at: datetime, calendar_code: str) -> tuple[date, str]:
    """First trading session whose prices could reflect the event, and when it was published relative to it."""
    cal = get_calendar(calendar_code)
    day = pd.Timestamp(published_at.astimezone(cal.tz).date())
    if cal.is_session(day):
        if published_at < cal.session_open(day):
            return day.date(), "before the open"
        if published_at < cal.session_close(day):
            return day.date(), "during trading hours"
        return cal.next_session(day).date(), "after the close"
    return cal.date_to_session(day, direction="next").date(), "on a non-trading day"


def _price_frames(session: Session, instrument_ids: set[int], since: date) -> dict[int, pd.DataFrame]:
    rows = session.execute(
        select(PriceBar.instrument_id, PriceBar.session_date, PriceBar.open, PriceBar.high, PriceBar.low,
               PriceBar.close, PriceBar.volume)
        .where(PriceBar.instrument_id.in_(instrument_ids), PriceBar.session_date >= since - timedelta(days=60))
        .order_by(PriceBar.instrument_id, PriceBar.session_date)
    ).all()
    df = pd.DataFrame(rows, columns=["iid", "date", "open", "high", "low", "close", "volume"])
    return {iid: add_indicators(g).set_index("date") for iid, g in df.groupby("iid")}


def assess(category: str, details: dict, reaction: dict | None, timing: str) -> tuple[str, list[str]]:
    """bullish / bearish / uncertain, with every reason spelled out."""
    description, usual = CATEGORIES[category]
    reasons: list[str] = []
    prior = {"bullish": 1, "bearish": -1}.get(usual or "", 0)

    if insider := details.get("insider"):
        if insider["buy_shares"] and not insider["sell_shares"] and not insider["rule_10b5_1"]:
            prior = 1
            reasons.append("An insider bought shares on the open market with their own money, commonly read as bullish.")
        elif insider["sell_shares"]:
            plan = " under a pre-arranged 10b5-1 plan" if insider["rule_10b5_1"] else ""
            reasons.append(f"Insider sale{plan}. Sales are often for diversification or taxes, so they are not reliably bearish.")
        else:
            reasons.append("Grant, option exercise or tax withholding, not an open-market trade: no signal on its own.")
    elif prior:
        reasons.append(f"{description}: usually read as {usual} for shareholders.")
    else:
        reasons.append(f"{description}: the direction depends on the content, not the event type.")

    tone, t_dir = details.get("tone"), tone_direction(details.get("tone"))
    if tone:
        words = ", ".join(tone["top_positive"][:3] + tone["top_negative"][:3])
        reasons.append(f"Filing text: {tone['positive']} positive vs {tone['negative']} negative finance terms"
                       f"{f' ({words})' if words else ''}. Word counts are a rough signal and never decide the label alone.")
    if details.get("enrichment_error"):
        reasons.append(f"Filing text could not be read: {details['enrichment_error']}")

    r_dir = 0
    if reaction is None:
        reasons.append("Price reaction: not available (no stored price bar for the reaction session yet).")
    else:
        move = reaction["abnormal_pct"] if reaction["abnormal_pct"] is not None else reaction["change_pct"]
        vs = (f" vs SPY {reaction['spy_change_pct']:+.2f}% (market-adjusted {move:+.2f} pts)"
              if reaction["abnormal_pct"] is not None else " (SPY not stored, so not market-adjusted)")
        rv = f", volume {reaction['relative_volume']:.1f}x its 20-day average" if reaction["relative_volume"] else ""
        reasons.append(f"Published {timing}. Reaction on {reaction['session']}: {reaction['change_pct']:+.2f}%{vs}{rv}.")
        if timing == "during trading hours":
            reasons.append("Part of that day's move happened before publication.")
        r_dir = 1 if move >= NOTABLE_MOVE else -1 if move <= -NOTABLE_MOVE else 0
        if not r_dir:
            reasons.append(f"A move within ±{NOTABLE_MOVE:g} pts is not treated as a clear reaction.")

    if prior:
        if r_dir == -prior:
            return "uncertain", reasons + ["The market reaction went against the usual reading."]
        return ("bullish" if prior > 0 else "bearish"), reasons
    if r_dir and t_dir == -r_dir:
        return "uncertain", reasons + ["Filing tone and market reaction disagree."]
    if r_dir:
        return ("bullish" if r_dir > 0 else "bearish"), reasons + ["Label follows the measured market reaction."]
    return "uncertain", reasons


def list_news(session: Session, now: datetime, symbol: str | None = None, category: str | None = None,
              label: str | None = None, limit: int = 50, market: str = "US") -> list[dict]:
    query = (select(NewsItem, Instrument.symbol, Instrument.calendar_code, CompanyProfile.name,
                    CompanyProfile.sic_description)
             .join(Instrument, Instrument.id == NewsItem.instrument_id)
             .outerjoin(CompanyProfile, CompanyProfile.instrument_id == Instrument.id)
             .where(Instrument.market == market)
             .order_by(NewsItem.published_at.desc()))
    if symbol:
        query = query.where(Instrument.symbol == symbol.upper())
    if category:
        query = query.where(NewsItem.category == category)
    # label is computed, so read extra rows when filtering on it
    rows = session.execute(query.limit(limit * 5 if label else limit)).all()
    if not rows:
        return []

    spy_id = session.scalar(select(Instrument.id).where(Instrument.symbol == "SPY", Instrument.market == market))
    ids = {r.NewsItem.instrument_id for r in rows} | ({spy_id} if spy_id else set())
    frames = _price_frames(session, ids, min(r.NewsItem.published_at for r in rows).date())
    spy = frames.get(spy_id) if spy_id else None

    out = []
    for item, sym, cal_code, company, industry in rows:
        session_day, timing = reaction_session(item.published_at, cal_code or MARKETS[market].calendar)
        frame, reaction = frames.get(item.instrument_id), None
        if frame is not None and session_day in frame.index and pd.notna(frame.at[session_day, "change_pct"]):
            bar = frame.loc[session_day]
            spy_chg = spy.at[session_day, "change_pct"] if spy is not None and session_day in spy.index else None
            spy_chg = None if spy_chg is None or pd.isna(spy_chg) or sym == "SPY" else float(spy_chg)
            reaction = {
                "session": session_day.isoformat(),
                "change_pct": round(float(bar["change_pct"]), 2),
                "spy_change_pct": None if spy_chg is None else round(spy_chg, 2),
                "abnormal_pct": None if spy_chg is None else round(float(bar["change_pct"]) - spy_chg, 2),
                "relative_volume": None if pd.isna(bar["relative_volume"]) else round(float(bar["relative_volume"]), 2),
            }
        verdict, reasons = assess(item.category, item.details, reaction, timing)
        if label and verdict != label:
            continue
        out.append({
            "id": item.id, "symbol": sym, "company": company, "industry": industry,
            "source": item.source, "source_id": item.source_id, "url": item.url, "form": item.form,
            "category": item.category, "category_description": CATEGORIES[item.category][0], "title": item.title,
            "published_at": item.published_at.astimezone(EASTERN).isoformat(), "event_date": item.event_date,
            "reaction_session": session_day, "published_timing": timing,
            "facts": {"reaction": reaction, "insider": item.details.get("insider"), "tone": item.details.get("tone")},
            "assessment": {"label": verdict, "reasons": reasons,
                           "note": "Interpretation from rules and the later price reaction. Not a prediction."},
        })
        if len(out) >= limit:
            break
    return out
