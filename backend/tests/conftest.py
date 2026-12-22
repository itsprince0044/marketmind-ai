import os

# Must be set before app modules read settings. Tests never touch the main database.
os.environ["DATABASE_URL"] = os.environ.get("TEST_DATABASE_URL", "postgresql+psycopg://localhost/marketmind_test")
os.environ["TWELVEDATA_API_KEY"] = ""
os.environ["GEMINI_API_KEY"] = ""  # never call a real AI from tests, whatever .env holds
os.environ["SMTP_HOST"] = ""  # tests never send real email
os.environ["SEC_USER_AGENT"] = ""  # nor download SEC filings
os.environ["AUTH_REQUIRED"] = "false"  # endpoint tests skip sign-in; test_auth turns it back on

from datetime import datetime, timezone  # noqa: E402

import pytest  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.db import check_database, get_engine  # noqa: E402
from app.models import Base  # noqa: E402
from app.providers.base import ProviderError, RawHistory  # noqa: E402
from app.services.validation import get_calendar  # noqa: E402

# Synthetic data on real NYSE sessions ending 2025-06-30. NOT real prices.
SESSIONS = [s.date() for s in get_calendar("XNYS").sessions_in_range("2024-01-02", "2025-06-30")]
AFTER_LAST_CLOSE = datetime(2025, 7, 1, 0, 0, tzinfo=timezone.utc)


def make_rows(closes, volumes=None, sessions=SESSIONS, opens=None):
    sessions = sessions[-len(closes):]
    volumes = volumes or [1_000_000] * len(closes)
    opens = opens or closes
    return [
        {"date": d.isoformat(), "open": str(o), "high": str(max(o, c) * 1.01), "low": str(min(o, c) * 0.99),
         "close": str(c), "volume": str(v)}
        for d, c, v, o in zip(sessions, closes, volumes, opens)
    ]


class FakeProvider:
    """Serves preset rows per symbol and records calls. Filters by start date like the real API."""

    name = "fake"

    def __init__(self, data: dict[str, list[dict]] | None = None, error: ProviderError | None = None):
        self.data, self.error, self.calls = data or {}, error, []

    def daily_history(self, symbol, start, end, outputsize, market_params=None):
        self.calls.append((symbol, start))
        self.market_params = market_params
        if self.error:
            raise self.error
        if symbol not in self.data:
            raise ProviderError(f"No US daily data for symbol '{symbol}'", 404)
        rows = [r for r in self.data[symbol] if not start or r["date"] >= start.isoformat()]
        return RawHistory(symbol=symbol, exchange="NASDAQ", mic_code="XNGS", currency="USD",
                          exchange_timezone="America/New_York", source="fake", adjustment="splits", rows=rows)


@pytest.fixture
def db():
    if check_database() != "ok":
        pytest.skip("test database unavailable (createdb marketmind_test)")
    engine = get_engine()
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session


@pytest.fixture(autouse=True)
def _forget_api_answers():
    from app.main import _answers
    _answers.clear()  # each test has its own database, whose ids can repeat another test's
