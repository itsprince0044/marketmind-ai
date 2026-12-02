from datetime import date, timedelta

import pytest

from app.services.indicators import compute_indicators
from app.services.validation import DailyBar


def bars_from(closes, volumes=None):
    volumes = volumes or [1000] * len(closes)
    start = date(2024, 1, 1)
    return [
        DailyBar(date=start + timedelta(days=i), open=c, high=c + 1, low=c - 1, close=c, volume=v)
        for i, (c, v) in enumerate(zip(closes, volumes))
    ]


def test_change_sma_and_rsi_on_rising_series():
    rows = compute_indicators(bars_from([100 + i for i in range(60)]))
    assert rows[0]["change_pct"] is None
    assert rows[1]["change_pct"] == pytest.approx(1.0)
    assert rows[18]["sma_20"] is None
    assert rows[19]["sma_20"] == pytest.approx(109.5)  # mean(100..119)
    assert rows[49]["sma_50"] == pytest.approx(124.5)  # mean(100..149)
    assert rows[12]["rsi_14"] is None
    assert rows[-1]["rsi_14"] == pytest.approx(100.0)  # no down days
    assert rows[-1]["high_52w"] is None  # under 252 sessions of history


def test_rsi_near_50_when_gains_equal_losses():
    closes = [100 + (i % 2) for i in range(100)]  # +1, -1, +1, ...
    assert compute_indicators(bars_from(closes))[-1]["rsi_14"] == pytest.approx(50, abs=4)


def test_relative_volume_uses_previous_20_sessions():
    rows = compute_indicators(bars_from([100.0] * 25, [1000] * 24 + [3000]))
    assert rows[19]["relative_volume"] is None
    assert rows[20]["relative_volume"] == pytest.approx(1.0)
    assert rows[-1]["avg_volume_20"] == pytest.approx(1000)
    assert rows[-1]["relative_volume"] == pytest.approx(3.0)


def test_empty_input():
    assert compute_indicators([]) == []
