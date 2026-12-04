from datetime import date, datetime, timezone

from app.services.validation import validate_daily_bars

# Synthetic test rows (not real market data). July 2024: the 4th is an NYSE holiday.
SESSIONS = ["2024-07-01", "2024-07-02", "2024-07-03", "2024-07-05", "2024-07-08", "2024-07-09", "2024-07-10"]
AFTER_CLOSE_JUL10 = datetime(2024, 7, 10, 22, 0, tzinfo=timezone.utc)  # 18:00 New York


def row(d, o=10, h=11, l=9, c=10.5, v=1000):
    return {"date": d, "open": str(o), "high": str(h), "low": str(l), "close": str(c), "volume": str(v)}


def test_clean_data_passes():
    bars, report = validate_daily_bars([row(d) for d in SESSIONS], now=AFTER_CLOSE_JUL10)
    assert [b.date.isoformat() for b in bars] == SESSIONS
    assert report.rejected == [] and report.missing_sessions == []
    assert report.last_completed_session == date(2024, 7, 10)
    assert not report.is_stale and report.dropped_in_progress_session is None


def test_bad_rows_are_rejected_and_reported():
    rows = [row(d) for d in SESSIONS if d != "2024-07-08"]  # 8th missing
    rows += [
        row("2024-07-04"),  # holiday
        row("2024-07-01"),  # duplicate
        row("2024-07-11", h=9.5),  # high below close
        row("2024-07-12", v=-5),  # negative volume
        {"date": "2024-07-15", "open": "abc", "high": "1", "low": "1", "close": "1", "volume": "1"},
    ]
    now = datetime(2024, 7, 20, tzinfo=timezone.utc)
    bars, report = validate_daily_bars(rows, now=now)
    assert len(bars) == 6
    issues = {i.date: i.issue for i in report.rejected}
    assert set(issues) == {"2024-07-04", "2024-07-01", "2024-07-11", "2024-07-12", "2024-07-15"}
    assert "not a XNYS trading session" in issues["2024-07-04"]
    assert issues["2024-07-01"] == "duplicate date"
    assert "OHLC" in issues["2024-07-11"]
    assert report.missing_sessions == [date(2024, 7, 8)]
    assert report.is_stale  # last good bar is the 10th, but sessions through the 19th have closed


def test_in_progress_session_is_dropped():
    mid_session = datetime(2024, 7, 10, 15, 0, tzinfo=timezone.utc)  # 11:00 New York
    bars, report = validate_daily_bars([row(d) for d in SESSIONS], now=mid_session)
    assert bars[-1].date == date(2024, 7, 9)
    assert report.dropped_in_progress_session == date(2024, 7, 10)
    assert report.last_completed_session == date(2024, 7, 9)
    assert not report.is_stale


def test_end_date_limits_staleness_check():
    rows = [row(d) for d in SESSIONS[:3]]  # through Jul 3
    _, report = validate_daily_bars(rows, end=date(2024, 7, 4), now=AFTER_CLOSE_JUL10)
    assert report.last_completed_session == date(2024, 7, 3)
    assert not report.is_stale


def test_empty_is_stale():
    bars, report = validate_daily_bars([], now=AFTER_CLOSE_JUL10)
    assert bars == [] and report.is_stale


def test_one_day_spike_that_reverts_is_rejected():
    closes = [10.5, 10.6, 1.05, 10.7, 10.8, 16.5, 16.6]  # 3rd: 10x glitch that reverts; 6th: real jump that holds
    rows = [row(d, o=c, h=c, l=c, c=c) for d, c in zip(SESSIONS, closes)]
    bars, report = validate_daily_bars(rows, now=AFTER_CLOSE_JUL10)
    assert [i.date for i in report.rejected] == ["2024-07-03"] and "bad print" in report.rejected[0].issue
    assert report.missing_sessions == [date(2024, 7, 3)] and len(bars) == 6


def test_multi_session_glitch_is_rejected():
    closes = [10.5, 1.05, 1.06, 10.7, 10.8, 10.9, 11.0]  # two glitched sessions, then back to normal
    rows = [row(d, o=c, h=c, l=c, c=c) for d, c in zip(SESSIONS, closes)]
    bars, report = validate_daily_bars(rows, now=AFTER_CLOSE_JUL10)
    assert [i.date for i in report.rejected] == ["2024-07-02", "2024-07-03"] and len(bars) == 5
