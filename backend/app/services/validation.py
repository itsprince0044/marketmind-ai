"""Turn raw provider rows into trusted daily bars, and report everything that was wrong."""

from datetime import date, datetime, timezone
from functools import lru_cache

import exchange_calendars as xcals
import pandas as pd
from pydantic import BaseModel, Field, ValidationError, model_validator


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


@lru_cache
def get_calendar(code: str) -> xcals.ExchangeCalendar:
    return xcals.get_calendar(code, start="2000-01-03")


def last_completed_session(calendar_code: str, now: datetime, end: date | None = None) -> date | None:
    """Latest session that has already closed at `now`, no later than `end`."""
    cal = get_calendar(calendar_code)
    cutoff = pd.Timestamp(min(end, now.date()) if end else now.date())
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
        elif not cal.is_session(pd.Timestamp(bar.date)):
            rejected.append(DataIssue(date=str(bar.date), issue=f"not a {calendar_code} trading session"))
        else:
            bars_by_date[bar.date] = bar

    bars = sorted(bars_by_date.values(), key=lambda b: b.date)

    # The provider's bar for a session that hasn't closed yet is partial data; drop it.
    dropped = None
    if bars and cal.session_close(pd.Timestamp(bars[-1].date)) > now:
        dropped = bars.pop().date

    last_completed = last_completed_session(calendar_code, now, end)

    missing: list[date] = []
    if bars:
        have = {b.date for b in bars}
        sessions = cal.sessions_in_range(pd.Timestamp(bars[0].date), pd.Timestamp(bars[-1].date))
        missing = [s.date() for s in sessions if s.date() not in have]

    is_stale = not bars or (last_completed is not None and bars[-1].date < last_completed)

    return bars, ValidationReport(
        calendar=calendar_code,
        rows_received=len(rows),
        rows_accepted=len(bars),
        rejected=rejected,
        missing_sessions=missing,
        dropped_in_progress_session=dropped,
        last_completed_session=last_completed,
        is_stale=is_stale,
    )
