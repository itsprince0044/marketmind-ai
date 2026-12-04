"""Turn raw provider rows into trusted daily bars, and report everything that was wrong."""

from datetime import date, datetime, timezone
from functools import lru_cache

import exchange_calendars as xcals
import pandas as pd
from pydantic import BaseModel, Field, ValidationError, model_validator


SPIKE = 0.5  # one-session move that counts as a spike when it reverts (back within 20%)...
SPIKE_SESSIONS = 5  # ...within this many sessions


class DailyBar(BaseModel):
    date: date
    open: float = Field(gt=0)
    high: float = Field(gt=0)
    low: float = Field(gt=0)
    close: float = Field(gt=0)
    volume: int = Field(ge=0)

    @model_validator(mode="after")
    def check_ohlc(self) -> "DailyBar":
        if not (self.low <= min(self.open, self.close) and self.high >= max(self.open, self.close)):
            raise ValueError("OHLC inconsistent: need low <= open/close <= high")
        return self


class DataIssue(BaseModel):
    date: str | None
    issue: str


class ValidationReport(BaseModel):
    calendar: str
    rows_received: int
    rows_accepted: int
    rejected: list[DataIssue]
    missing_sessions: list[date]  # exchange sessions between first and last bar with no data
    dropped_in_progress_session: date | None  # today's bar, removed because the session hasn't closed
    last_completed_session: date | None  # what the latest bar *should* be
    is_stale: bool
    calendar_warning: str | None = None  # set when `now` is past the end of the exchange calendar's data


class CalendarCoverageError(ValueError):
    """The exchange calendar has no holiday data for this date, so trading days can't be known."""


@lru_cache
def get_calendar(code: str) -> xcals.ExchangeCalendar:
    return xcals.get_calendar(code, start="2000-01-03")


def check_coverage(calendar_code: str, day: date) -> None:
    last = get_calendar(calendar_code).last_session.date()
    if day > last:
        # never guess holidays: report the gap instead of treating every weekday as a session
        raise CalendarCoverageError(
            f"The {calendar_code} exchange calendar only covers sessions up to {last}; trading days after that "
            "are unknown. Update exchange_calendars (pip install -U exchange_calendars) once it publishes them.")


def last_completed_session(calendar_code: str, now: datetime, end: date | None = None) -> date | None:
    """Latest session that has already closed at `now`, no later than `end`."""
    cal = get_calendar(calendar_code)
    cutoff = pd.Timestamp(min(end, now.date()) if end else now.date())
    check_coverage(calendar_code, cutoff.date())
    for session in reversed(cal.sessions_in_range(cutoff - pd.Timedelta(days=10), cutoff)):
        if cal.session_close(session) <= now:
            return session.date()
    return None


def validate_daily_bars(
    rows: list[dict],
    calendar_code: str = "XNYS",
    end: date | None = None,
    now: datetime | None = None,
) -> tuple[list[DailyBar], ValidationReport]:
    now = now or datetime.now(timezone.utc)
    cal = get_calendar(calendar_code)
    cal_end = cal.last_session.date()
    rejected: list[DataIssue] = []
    bars_by_date: dict[date, DailyBar] = {}

    for row in rows:
        raw_date = row.get("date")
        try:
            bar = DailyBar.model_validate(row)
        except ValidationError as exc:
            msg = "; ".join(e["msg"] for e in exc.errors())
            rejected.append(DataIssue(date=str(raw_date), issue=msg))
            continue
        if bar.date in bars_by_date:
            rejected.append(DataIssue(date=str(bar.date), issue="duplicate date"))
        elif bar.date > cal_end:
            rejected.append(DataIssue(date=str(bar.date), issue=f"after the end of the {calendar_code} calendar "
                                      f"({cal_end}): can't verify it is a trading session"))
        elif not cal.is_session(pd.Timestamp(bar.date)):
            rejected.append(DataIssue(date=str(bar.date), issue=f"not a {calendar_code} trading session"))
        else:
            bars_by_date[bar.date] = bar

    # A >50% move that is undone within a few sessions is a bad print (e.g. a 10x unit glitch), not a real price.
    bars: list[DailyBar] = []
    ordered = sorted(bars_by_date.values(), key=lambda b: b.date)
    i = 0
    while i < len(ordered):
        bar, prev = ordered[i], (bars[-1] if bars else None)
        back = prev and abs(bar.close / prev.close - 1) > SPIKE and next(
            (j for j in range(i + 1, min(i + 1 + SPIKE_SESSIONS, len(ordered)))
             if abs(ordered[j].close / prev.close - 1) < SPIKE / 2.5), None)
        if not back:
            bars.append(bar)
            i += 1
            continue
        for b in ordered[i:back]:
            rejected.append(DataIssue(date=str(b.date), issue=f"close {b.close:g} is {b.close / prev.close - 1:+.0%} "
                                      f"from {prev.date} and reverts by {ordered[back].date}: bad print"))
        i = back

    # The provider's bar for a session that hasn't closed yet is partial data; drop it.
    dropped = None
    if bars and cal.session_close(pd.Timestamp(bars[-1].date)) > now:
        dropped = bars.pop().date

    warning = None
    try:
        last_completed = last_completed_session(calendar_code, now, end)
    except CalendarCoverageError as exc:
        last_completed, warning = None, str(exc)

    missing: list[date] = []
    if bars:
        have = {b.date for b in bars}
        sessions = cal.sessions_in_range(pd.Timestamp(bars[0].date), pd.Timestamp(bars[-1].date))
        missing = [s.date() for s in sessions if s.date() not in have]

    # past the calendar's end we can't tell if data is current, so it is reported stale rather than fresh
    is_stale = not bars or warning is not None or (last_completed is not None and bars[-1].date < last_completed)

    return bars, ValidationReport(
        calendar=calendar_code,
        rows_received=len(rows),
        rows_accepted=len(bars),
        rejected=rejected,
        missing_sessions=missing,
        dropped_in_progress_session=dropped,
        last_completed_session=last_completed,
        is_stale=is_stale,
        calendar_warning=warning,
    )
