# MarketMind AI

**A stock prediction app for US stocks.** Every night after the US close it predicts, for each S&P 500 stock,
the chance the price ends higher: from the next open to that day's close ("buy at the open, sell at the close"),
and from today's close to the next close. Each prediction shows every factor behind it and the models' real
track record. Pages: Predictions, a page per stock, Factors (25 common price drivers: which are used and whether
they helped in testing), Track record, and Words (a glossary). Not investment advice.

How the model works: `backend/app/forecasting/` (features in `dataset.py`, the factor list in `factors.py`).
Run `python -m app.forecast backtest` and `python -m app.forecast factors` to re-test it.

> December 2026: the app was cut down to predictions only. The scanner, news, calendar, watchlist, practice
> account, assistant and email alerts were removed; they are in git history before this change. The sections
> below describe the platform's earlier phases and are partly out of date.

## What works

- **Ingestion** (`python -m app.ingest`): fetches US daily OHLCV from Twelve Data (split-adjusted),
  validates every bar against the NYSE calendar, stores it in PostgreSQL and writes an audit
  record per fetch (`ingestion_runs`). Re-runs are incremental. If previously stored closes change
  (e.g. after a stock split), the symbol's full history is re-fetched so price bases are never mixed.
- **Validation**: positive prices, consistent OHLC, non-negative volume, real trading session,
  no duplicates; missing sessions, today's unfinished bar and stale data are reported.
- **Indicators**: change/%, 20-day return, SMA 20/50/200, RSI 14, MACD (12,26,9) + crossovers,
  SMA 20/50 and 50/200 crossovers, relative volume, 20-day volatility, move z-score, 52-week range.
- **Scanner** with 18 signals, numeric filters, sorting; stale symbols are excluded by default and listed.
- **Web app** (Next.js, `frontend/`): dashboard (market clock, SPY/QQQ, gainers/decliners/most
  active/unusual volume), stock pages (candlestick chart with SMA 20/50/200 and volume,
  statistics, indicators, factual technical readings, data-quality panel), scanner with filters
  and sortable columns, symbol search. Every page shows the session date and that data is end-of-day.
- **Company events** (Phase 4): official SEC EDGAR filings (8-K events such as earnings, M&A,
  leadership changes and restatements; 10-Q/10-K; Form 4 insider trades; 13D/13G ownership).
  Each event shows what happened, when it was published vs when it happened, the company, a link
  to the filing, and a **bullish / bearish / uncertain** label with every reason listed. The label
  combines the event type, a rough finance word count of the press release, and the stock's
  measured, market-adjusted price reaction. It is an interpretation, not a prediction.
- **Forecasts** (Phase 5): next-session P(up)/P(down), a 90% price range, and the factors behind
  each forecast, from three methods: base rate (the bar to beat), logistic regression and LightGBM.
  Every forecast is stored before its session opens and scored after it closes. A walk-forward
  backtest reports out-of-sample accuracy, Brier score, calibration and range coverage, by stock,
  industry and market condition. A model is only called reliable if it beats the base rate by
  more than sampling error. **On AAPL 2010–2026, none does**, which is the expected, honest result.
- **Markets** (Phase 7): US, UK (LSE) and India (NSE), each with its own exchange calendar,
  timezone, currency and index ETF. Pick one with the switcher in the header (`?market=UK` in URLs,
  `--market UK` on the command line). **Prices are free**: UK and India come from Yahoo Finance's
  unofficial chart endpoint (no key; it can change or rate-limit without notice), the US from
  Twelve Data when `TWELVEDATA_API_KEY` is set and from Yahoo otherwise. Every price shows its
  source. The Philippines (no free source; Twelve Data Ultra), Vietnam and Nepal aren't supported.
  SEC company events stay US-only.
- **AI research** (Phase 6): six read-only research tools (market overview, stock search, stock
  analysis, scanner, SEC events, forecast report) served by an **MCP server** for any MCP client,
  and used by a **research assistant** page where Claude answers questions from that data only.
  Answers separate facts, interpretation and model forecasts, and list every tool call with the
  time the data was read. The tools never call data providers or change the database.

## Run it on another computer

`./pack.sh` makes one zip with the app, its data and the demo account. The other computer only needs Docker
Desktop and `docker compose up -d --build`. Steps: [docs/ANOTHER-COMPUTER.md](docs/ANOTHER-COMPUTER.md).

## Setup

Requires Python 3.11+ and a running PostgreSQL.

```bash
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # optional: put a Twelve Data key in .env (otherwise Yahoo Finance is used)
createdb marketmind
createdb marketmind_test    # used by the tests
```

## Load data

```bash
python -m app.ingest AAPL MSFT
python -m app.ingest --universe universe/us_core.txt   # 25 symbols, ~3.5 min on the free tier
python -m app.ingest --universe universe/us_sp500.txt  # full S&P 500 (505 incl. SPY, QQQ), ~15 min via Yahoo
```

`universe/us_sp500.txt` is Wikipedia's constituent list as of 2026-12-04; membership changes a few times a
year. Once loaded, the nightly job keeps every stored stock current (see Nightly schedule below).

Company events need `SEC_USER_AGENT="Your Name you@email.com"` in `backend/.env` (an SEC rule):

```bash
python -m app.ingest --news --universe universe/us_core.txt   # last 365 days of filings
```

Load **SPY** prices too, so reactions can be compared with the market.

## Other markets

```bash
python -m app.ingest --market UK --universe universe/uk_core.txt     # free, via Yahoo Finance
python -m app.ingest --market IN --universe universe/in_core.txt
python -m app.forecast backtest --market UK
```

The same ticker can exist in two markets (e.g. BP in London and New York); they are stored separately.
UK prices are usually in pence (GBp), shown exactly as the provider reports them. India's trading days
use the BSE calendar, which only runs as far as BSE has published holidays (currently 31 Dec 2026).
After that the app reports "calendar ends" instead of guessing; update `exchange_calendars` to extend it.

## Forecasts

```bash
python -m app.forecast backtest   # walk-forward evaluation of all methods (occasionally; ~30 s per symbol)
python -m app.forecast score      # daily after ingesting prices: grade forecasts whose session has closed
python -m app.forecast predict    # daily after the close, before the next open: forecast the next session
```

`predict` refuses to run once the target session has opened. Forecasts are never created by the web app.

### Nightly schedule (macOS)

```bash
scripts/install_nightly.sh             # in backend/: hourly forecasts, news, and the forward test
scripts/install_nightly.sh uninstall
```

`nightly` loads prices, scores, then predicts (and the same hourly job refreshes news and the calendar), for each market (US, UK, India) that is due: its last
session closed at least an hour ago, the next has not opened, and no forecasts exist for it yet.
Otherwise it logs why it skipped, so hourly runs cost nothing and it copes with sleep, time zones and
daylight saving. The Mac must be awake at some point between a market's close and its next open.
Log: `~/Library/Logs/marketmind-nightly.log`. Backtests are not scheduled; rerun them occasionally.

## News and earnings / dividend calendar

```bash
python -m app.feeds            # stale feeds only: headlines older than 15 min, calendar older than 12 h
python -m app.feeds --force    # everything (about 2.5 minutes for all three markets)
```

| | US | UK | India |
|---|---|---|---|
| Headlines (stock + market) | Yahoo Finance RSS | Yahoo Finance RSS | Google News search |
| Upcoming earnings, ex-dividend dates | Nasdaq calendar | no free source | no free source |
| Past ex-dividend dates (2 years) | Yahoo Finance | Yahoo Finance | Yahoo Finance |

Only headline, publisher, time and link are stored, never article text. All of these are unofficial,
unauthenticated endpoints: fine for personal research, replace with licensed feeds before serving others.
`scripts/install_nightly.sh` runs `app.feeds` hourly after the forecasts. API: `GET /api/v1/headlines`,
`GET /api/v1/calendar`.

## AI research (Claude + MCP)

**Research assistant** (web app → Assistant): set `ANTHROPIC_API_KEY` in `backend/.env` and restart
the API. Each question is a few Claude API calls (model `claude-opus-5-5`, typically 2–4 tool rounds),
billed to that key. Without a key the page says so; everything else works without it.
**Status: not yet run against the real Claude API** (tested with a scripted stand-in only); the
first real run may need prompt or display tweaks.

**MCP server**: lets Claude Code, Claude Desktop or any MCP client query MarketMind directly (no
Anthropic key needed here; the client brings its own model). Add it to Claude Code from the repo root:

```bash
claude mcp add marketmind -- sh -c "cd '$PWD/backend' && exec .venv/bin/python -m app.mcp_server"
```

The `cd` matters: the server imports `app` and reads `backend/.env` from that folder. Other clients
take the same command (`sh` with those two arguments) in their MCP config. The server reads `DATABASE_URL` from `backend/.env`.

## Run everything in Docker (recommended)

```bash
docker compose up -d --build   # database, API (:8010), website (:3000), hourly update job
docker compose logs -f scheduler
```

The database lives in the `marketmind_pgdata` volume and is published on `localhost:5432`, so the
commands below (tests, research scripts) still work from the Mac. Never run `docker compose down -v`:
`-v` deletes the database.

## Run the API

```bash
uvicorn app.main:app --reload --port 8010  # 8010: keeps clear of other apps on 8000
```

- `GET /health` — API and database status
- `GET /api/v1/market/status` — exchange time, open/closed, next open/close (holiday-aware)
- `GET /api/v1/stocks?q=AA` — search stored symbols by prefix
- `GET /api/v1/scanner/signals` — scanner signals and what each means
- `GET /api/v1/stocks/{symbol}/news?category=&label=&limit=30` — company events; checks the SEC
  for new filings when the last check is over 6 hours old (`refresh=false` to skip)
- `GET /api/v1/news?category=&label=&limit=30` — latest stored events across all symbols
- `GET /api/v1/news/categories` — event categories
- `GET /api/v1/stocks/{symbol}/forecast` — latest recorded forecasts, factors and track records (read-only)
- `GET /api/v1/forecasts/performance?window=30` — accuracy tracker (7/30/90/365 days) plus latest backtests
- `POST /api/v1/assistant` `{"question": "..."}` — Claude research answer with the list of tool calls (needs `ANTHROPIC_API_KEY`)
- `GET /api/v1/stocks/{symbol}/daily?start_date=&end_date=&outputsize=300` — stored bars + indicators.
  If the symbol isn't stored or is stale, it is fetched from the provider first
  (`refresh=false` serves stored data only). If that fails,
  stored data is still served with `refresh_error` set and `is_stale: true`.
- `GET /api/v1/scanner?signal=unusual_volume&min_price=5&limit=20` — scan stored stocks.
  Signals: `gainers losers most_active unusual_volume near_52w_high near_52w_low rsi_overbought
  rsi_oversold macd_bullish_cross macd_bearish_cross sma_20_50_bullish_cross sma_20_50_bearish_cross
  golden_cross death_cross bullish_momentum bearish_momentum high_volatility unusual_move`.
  Filters: `min_price max_price min_volume min_avg_volume min_relative_volume min_rsi max_rsi
  min_change_pct max_change_pct`; plus `sort`, `order=asc|desc`, `limit`, `include_stale`.
- Interactive docs: http://127.0.0.1:8010/docs

With `TWELVEDATA_API_KEY=demo` only AAPL works.

## Run the web app

Requires Node 20+. With the API running:

```bash
cd frontend
npm install
npm run dev        # http://localhost:3000
```

The frontend expects the API on port 8010. To use another port, run it with
`BACKEND_URL=http://127.0.0.1:<port> npm run dev` (or put it in `frontend/.env.local`).
The frontend calls the API only from the server, so the backend address never reaches the browser.

## Admin roles

Admin accounts can't be created from the website. Only someone with a shell on the server can create one:

```bash
cd backend
python -m app.admin create --email you@example.com --name "You" --super   # super admin: password only
python -m app.admin create --email them@example.com --name "Them"         # admin: password + authenticator code
python -m app.admin promote --email existing@example.com [--super]        # change an existing account's role
python -m app.admin reset-2fa --email them@example.com                    # admin lost their phone: pair a new authenticator
python -m app.admin revoke --email someone@example.com                    # back to a normal user
python -m app.admin list
```

| Role | Sign-in | Can see |
|---|---|---|
| **Super admin** (`--super`) | Email + password only. Never asked for a code. | Everything, including `/admin` |
| **Admin** | Email + password, then the 6-digit code from an authenticator app (Google Authenticator, 1Password, Authy...) | Everything, including `/admin` |
| User | Email + password | The app, not `/admin` (it returns a 404) |

- Creating or promoting an admin prints a setup key to add to the authenticator app. Admin rights are
  granted only after the app's first code checks out; an admin without an authenticator has no admin rights.
- Wrong codes count toward the same 15-minute lockout as wrong passwords (5 failures).
- Granting, resetting or revoking a role signs that account out everywhere.
- Admins and super admins get an **Admin** link in the header (`/admin`): every account with its role, and
  each market's data-pipeline health.
- Keep super admin for the person who owns the server: it is protected by the password alone.
- Local testing: the test accounts' logins are in `ADMIN-TEST-LOGIN.txt` at the repo root (git-ignored).

## Weekly outlook (dashboard)

Right under the market summary, US only. Built after each week's last close by the hourly job:

```bash
cd backend
python -m app.studies.outlook build [--as-of 2026-12-03]   # build now
python -m app.studies.outlook run                          # the hourly job runs this: once per week end
```

- **11 prediction agents**, each a different school of thought, rank every S&P 500 member each week:
  AI model (LightGBM on 30+ price and SEC-filing features, walk-forward), momentum, trend follower,
  52-week high, reversal, oversold (RSI), low volatility, volume flow, value, quality, earnings surprise.
  Statistical models, not chatbots: a language model has read about the test years, so it couldn't be
  tested honestly.
- **A judge** weights each agent by how well it ranked the previous 52 weeks (only weeks already
  resolved); agents ranking worse than chance are benched automatically. **A market agent** scores 4
  risk-on checks (trend, breadth, calm).
- **Leans up / Leans down:** the judge's 10 highest and lowest, for the next 5 trading days (close to
  close). **Watch:** members reporting earnings in that window. Each stock page shows every agent's vote
  (`/api/v1/outlook/stock/{symbol}`).
- **Every agent's record, shown next to it:** re-run for every week of the last 5 years vs SPY. First
  build (Dec 2026): the judge's leans-up list −10.4% a year vs SPY; the best single agent, earnings
  surprise, +12% (t 2.1), which with 22 lists tested is within luck; the market agent didn't predict
  next-week direction. The page says so.
- Labelled as leanings, never "buy" or "sell": not investment advice.

## Research and the silent forward test

`backend/app/studies/` tests whether the app could honestly say which stocks to buy or avoid. Results and
methods are in [backend/reports/phase1-ranking.md](backend/reports/phase1-ranking.md). In short, no buy list
passed rules fixed before each run. The one lead is a weekly "weakest outlook" (avoid) list.
Phase 3 (`python -m app.studies.rank_long fetch|run`) held lists 3–12 months and added S&P 400 mid caps:
none of 96 lists passed.

That list is now checked on weeks that haven't happened yet, which no backtest can overfit:

```bash
cd backend
python -m app.studies.forward status   # weeks scored so far, average vs SPY, t-stat, verdict
python -m app.studies.forward run      # the hourly job runs this; safe to run by hand
```

- **Each week**, after the last session closes (Friday, or Thursday in a holiday week) and the nightly job
  has stored its prices, the price + fundamentals model scores every S&P 500 member and stores the 10
  weakest in `forward_picks`, with their closes and SPY's.
- **Five trading days later** each pick is scored against SPY.
- **Never shown to users.** Weeks the Mac sleeps through (Friday evening to Monday's open, US time) are
  skipped, never back-filled.
- **Pass rule, fixed before the first list:** after at least 52 fully scored weeks, the list trails SPY
  on average with t ≤ −2.0. Only then is a "weakest outlook" section worth considering.

## Test

```bash
(cd backend && pytest)
(cd frontend && npx tsc --noEmit && npm run lint && npm run build)
```

Tests use synthetic data, a fake provider and the `marketmind_test` database. They never call the real API.

Not investment advice.
