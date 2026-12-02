# MarketMind AI

AI-assisted stock market intelligence platform. **Current status: Phase 1 (US daily data backend).**
Architecture, data provider choice, database plan, milestones and risks: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Phase 1: what works

- Fetches US daily OHLCV from Twelve Data (split-adjusted) through a swappable provider adapter.
- Validates every bar: positive prices, consistent OHLC, non-negative volume, real NYSE session,
  no duplicates. Reports missing sessions, drops today's unfinished bar, flags stale data.
- Indicators per bar: change, % change, SMA 20/50, RSI 14, 20-day average volume,
  relative volume, 52-week high/low.
- FastAPI endpoints with source, data type (`end_of_day`) and fetch timestamp on every response.

## Setup

Requires Python 3.11+ and a running PostgreSQL.

```bash
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # then put your Twelve Data key in .env
createdb marketmind
```

## Run

```bash
uvicorn app.main:app --reload
```

- `GET /health` — API and database status
- `GET /api/v1/stocks/{symbol}/daily?start_date=&end_date=&outputsize=300` — validated bars + indicators
- Interactive docs: http://127.0.0.1:8000/docs

With `TWELVEDATA_API_KEY=demo` only AAPL works; other symbols return 502.

## Test

```bash
cd backend && pytest
```

Tests use synthetic data and mocked HTTP; they never call the real API.

## Response shape

```json
{
  "meta": {"symbol": "AAPL", "source": "twelvedata", "data_type": "end_of_day",
           "price_adjustment": "splits", "exchange_timezone": "America/New_York", "fetched_at": "..."},
  "validation": {"rows_received": 300, "rows_accepted": 300, "rejected": [], "missing_sessions": [],
                 "dropped_in_progress_session": null, "last_completed_session": "...", "is_stale": false},
  "latest": {"date": "...", "close": 0, "change_pct": 0, "sma_20": 0, "rsi_14": 0, "relative_volume": 0},
  "bars": ["... one object per session, oldest first ..."]
}
```

Indicator fields are `null` when there is not enough history (e.g. `high_52w` needs 252 sessions).

Not investment advice.
