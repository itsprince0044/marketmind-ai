# MarketMind AI — Architecture & Plan

Status: all seven roadmap phases built. Phase 7 (international) is a framework: verified on synthetic data,
not on real non-US prices (they need a paid Twelve Data plan).

Phase 7 notes:
- `app/markets.py` is the single registry: calendar, how Twelve Data selects the listing (`country` for
  the US, `mic_code` elsewhere), index ETF proxy (SPY, ISF, NIFTYBEES, FMETF) and the plan needed.
  Endpoints, CLIs, scanner, forecasts and MCP tools take a `market` code; `US` stays the default so
  nothing existing changed. Instruments were already unique per (symbol, market).
- Coverage, checked against Twelve Data's exchange list and exchange_calendars 4.13.4:
  US free; UK (XLON) and India (XNSE data, XBOM calendar) need Grow ($29/month); Philippines (XPHS)
  needs Ultra; Vietnam and Nepal have neither a calendar nor provider coverage, so they are listed
  as unsupported rather than built on guessed holidays.
- Calendar end: exchange_calendars only knows holidays an exchange has published (XBOM ends
  2026-12-31). Past that, `CalendarCoverageError` is raised; validation rejects bars it can't place,
  marks data stale and returns `calendar_warning`; the scanner and market status report it; forecasts refuse.
- India assumption: NSE trading days = BSE trading days (no NSE calendar exists in the library).
- Currency: prices are stored in the listing's own currency as reported (GBp for most LSE shares); no
  FX conversion, so cross-market comparisons of price levels are not meaningful (percentages are).
- SEC filings stay US-only: a non-US page never shows a same-named US ticker's filings.
- Each market's forecasts train and are evaluated only on that market's stocks.

Phase 6 status: done (Claude research assistant + MCP server).

Phase 6 notes:
- One tool set, two consumers: `app/research/tools.py` holds six read-only tools that wrap the
  existing API functions; `app/mcp_server.py` registers them on an MCP server (stdio), and the
  assistant (`app/research/assistant.py`) calls that same server in-process for its tool schemas and
  results. Adding a tool once makes it available to both.
- Tools serve stored data only (`refresh=False`, no provider objects), so a model can never trigger
  Twelve Data or SEC calls or write to the database. Every result carries `retrieved_at`.
- Assistant: Messages API with a manual tool loop (not Managed Agents: it is a short, request-scoped
  Q&A over a local database, and the loop is 40 lines). `claude-opus-5-5`, effort `medium`, up to 8
  rounds, server-side refusal fallback on, system prompt + tools cached. The response returns the
  tool trace, so the UI shows the evidence the model actually received instead of trusting its citations.
- The web page posts through a server action, never a GET URL, so reloads and prefetches can't re-ask
  (and re-bill) a question.
- Not done: multi-turn chat (each question stands alone), streaming the answer, assistant answer
  evaluation (an eval set of questions with checked answers would be the next step).
- Verified: tools and MCP stdio round-trip against the real database; the assistant loop and endpoint
  with a scripted Claude stand-in. **Not verified: a real Claude API call** (no key in this environment).

Phase 5 notes:
- Target: next-session close-to-close direction. Features (`app/forecasting/dataset.py`): returns,
  RSI, MACD, distance from SMAs, relative volume, volatility, 52-week position, and SPY market features.
  No news features yet: SEC data must cover the training period first, and only facts known at
  `published_at` may be used (never the Phase 4 label).
- Leakage guards, each covered by a test: features ignore future bars; a target exists only when the
  next stored bar is the next exchange session; walk-forward trains only on dates before each test
  block; a random walk shows no skill (it would if anything leaked).
- Walk-forward: expanding window, first 504 sessions training-only, refit every 21 sessions.
  For horizons over one session an embargo gap is needed before 7/30-day forecasts are added.
- First real result (AAPL, 4,243 out-of-sample sessions 2010–2026): base rate 52.9%, logistic 52.2%,
  LightGBM 50.9%; 90% range coverage 88.5%. No method beats the base rate, and the UI says so.
- Live forecasts are append-only (`predictions`), outcomes separate (`prediction_outcomes`). Models are
  retrained at predict time instead of saving model files: the version string identifies the method.
- XGBoost and PyTorch skipped: LightGBM covers gradient boosting, and nothing yet justifies deep learning.

Phase 4 status: done (news intelligence from SEC filings).

Phase 4 notes:
- Source: SEC EDGAR only (official, free, public domain). No media headlines or macro news yet
  (rates, inflation, central banks, geopolitics); a news API such as Finnhub can be added as a
  second adapter.
- Stored: facts only (`news_items`, `company_profiles`). The bullish/bearish/uncertain label is
  computed when read because it uses the price reaction after publication. **It must never be a
  forecasting feature in Phase 5**: only information known at `published_at` (category, filing
  tone, insider trade details) may be used, or it is look-ahead bias.
- Rules: event types with a usual reading (bankruptcy, restatement, delisting, impairment = bearish;
  insider open-market buy = bullish) keep it unless the market moved clearly the other way (then
  uncertain). Other events follow a market-adjusted move of at least 2 percentage points, unless the
  filing's word-count tone disagrees. Word counts alone never decide a label.
- Assumption to verify on the first live run: EDGAR's `acceptanceDateTime` ends in "Z" but is
  treated as US Eastern time (see `parse_acceptance`).

Phase 3 status: done (web frontend).

Phase 3 notes:
- Next.js 16 App Router with Cache Components: pages are server components that fetch from the API
  inside `<Suspense>`; only the chart runs in the browser. Forms are plain GET forms, so filters and
  searches are shareable URLs and work without client JavaScript.
- Not built yet, waiting on data sources: sector performance, economic calendar, fundamentals
  (P/E, EPS, revenue, dividends), news. Watchlists need user accounts or local storage; deferred.

Phase 2 status: done (storage, ingestion, scanner).

Phase 2 deviations from the plan, on purpose:
- Plain PostgreSQL, no TimescaleDB (not installed; daily bars for hundreds of symbols don't need it).
- No Redis yet: stored bars are the cache. Add Redis when request volume needs it.
- Tables are created with `create_all`; switch to Alembic before the first change to an existing table.
- Built tables: `instruments`, `daily_bars`, `ingestion_runs`. `sector`/`market_cap` columns exist
  but stay empty until a fundamentals source is added, so the scanner has no sector/market-cap filters yet.

## 1. Requirements in one paragraph

A data platform first, an AI product second. Every number shown must trace back to a
provider, a timestamp and a validation result. Predictions come only from a quantitative
engine whose every forecast is stored *before* the outcome is known and scored afterwards.
The LLM (Claude) only explains and retrieves; it never produces prices or probabilities.

## 2. System architecture

```
                ┌──────────────────────────── Next.js frontend (Phase 3) ───────────────────────────┐
                │ dashboard · scanner · stock page · news · forecasts · accuracy · AI assistant     │
                └───────────────────────────────────────┬───────────────────────────────────────────┘
                                                        │ REST (JSON)
┌───────────────────────────────────────────────────────▼──────────────────────────────────────────┐
│ FastAPI (backend/app)                                                                            │
│  api routes ──► services ──► providers (adapters)  ──► Twelve Data / Alpha Vantage / exchanges   │
│                    │  validation · indicators · scanner · news · forecasting · accuracy          │
│                    ▼                                                                             │
│            PostgreSQL + TimescaleDB (bars, news, predictions, outcomes)   Redis (cache, limits)  │
└───────────────▲──────────────────────────────────────────────────────────────▲───────────────────┘
                │                                                              │
     scheduled jobs (ingest EOD, score predictions)              MCP server (Phase 6) ◄── Claude
```

Key decisions:

- **Provider adapters.** Each data source implements one small interface
  (`app/providers/base.py`). Services never import a specific provider, so adding NSE or NEPSE
  data later means adding an adapter, not rewriting the app.
- **Exchange calendars, not weekday maths.** Each market maps to an ISO MIC calendar
  (`XNYS`, `XNSE`, `XLON`, …) via `exchange_calendars`. That handles holidays, half-days and
  timezones, and lets us detect missing and stale data.
- **Validation is a first-class output.** API responses carry a `validation` block (rows
  rejected and why, missing sessions, dropped in-progress bar, staleness) instead of
  silently cleaning data.
- **Data type labels.** Every response states `data_type` (`end_of_day` / `delayed` /
  `real_time`), `source`, `fetched_at` (UTC) and the exchange timezone.
- **Monolith first.** One FastAPI service with clear modules. Split into services only if
  load proves it necessary.
- **Predictions are append-only.** A forecast row is written with its input snapshot and
  model version before the horizon starts and is never edited; outcomes go in a separate table.

## 3. Initial data provider: Twelve Data

Recommended over Alpha Vantage for the start:

| | Twelve Data (free "Basic") | Alpha Vantage (free) |
|---|---|---|
| Daily limit | ~800 requests/day, 8/minute | 25 requests/day |
| US daily OHLCV | Yes, up to 5000 bars per call | Yes, but adjusted series is premium |
| Other target markets | India, UK and others on paid plans; NEPSE, HOSE/HNX, PSE coverage must be verified | Limited |

Limitations to keep in mind (verify on the current pricing page; plans change):

- Free tier is for personal/non-commercial use. A public product needs a paid or
  commercial licence, and exchange redistribution fees may apply.
- Today's daily bar is **in progress** during market hours. We drop it until the session closes.
- Daily bars are requested split-adjusted (`adjust=splits`). Dividend adjustment is off, so
  long-run returns understate total return.
- 8 requests/minute means a full-market scan is impossible on the free tier; we will
  need stored EOD data and batch ingestion (Phase 2).
- Volume is consolidated daily volume. It says nothing about who bought or sold.
- Tests never depend on the live API; live checks use the `demo` key (AAPL only) or your own key.

## 4. Folder structure

```
backend/
  app/
    main.py              FastAPI app and routes
    config.py            settings from environment / .env
    db.py                SQLAlchemy engine + health check
    providers/
      base.py            provider interface, ProviderError
      twelvedata.py      Twelve Data adapter
    services/
      validation.py      bar validation, missing/stale/partial detection
      indicators.py      % change, SMA, RSI, relative volume, 52w range
  tests/                 unit + API tests (no network)
  requirements.txt
  .env.example
docs/ARCHITECTURE.md
README.md
```

Planned additions, only when their phase starts: `app/models/` (SQLAlchemy tables),
`app/jobs/` (ingestion, scoring), `app/forecasting/`, `app/news/`, `mcp_server/`, `frontend/`.

## 5. Database architecture (planned, built from Phase 2)

| Table | Purpose | Key columns |
|---|---|---|
| `exchanges` | Markets we support | `mic` PK, name, timezone, calendar_code, currency |
| `instruments` | Tradeable symbols | id, symbol, `mic` FK, name, sector, industry, is_active |
| `daily_bars` (Timescale hypertable) | EOD OHLCV | instrument_id, session_date, o/h/l/c, volume, adjustment, source, fetched_at; PK(instrument_id, session_date, source) |
| `ingestion_runs` | Audit of every fetch | id, provider, started_at, rows_received/accepted, issues JSON |
| `fundamentals` | Financial statements | instrument_id, period_end, report_date, metric, value, source |
| `news_items` | Deduplicated news | id, url, content_hash (unique), published_at, event_at, source, title |
| `news_entities` | News ↔ instrument/sector | news_id, instrument_id, sentiment, impact_label, evidence |
| `predictions` (append-only) | Every forecast | id, instrument_id, model_version, made_at, horizon, target_session, p_up, p_down, range_low/high, features_snapshot JSON |
| `prediction_outcomes` | Scored results | prediction_id, actual_close, actual_return, direction_correct, brier |
| `model_runs` | Backtest/walk-forward results | model_version, train/test windows, metrics JSON |

`report_date` / `published_at` vs `event_at` columns exist so features only use information
that was public at prediction time (no look-ahead).

## 6. First five milestones

1. **Phase 1 — data spine (this milestone):** fetch US daily OHLCV, validate it against the NYSE
   calendar, compute basic indicators, serve via FastAPI, tests pass.
2. **Storage + ingestion:** SQLAlchemy models + Alembic migrations, daily ingestion job
   for a symbol universe (e.g. S&P 500), ingestion audit log, Redis cache.
3. **Scanner:** gainers/losers, relative volume, 52-week proximity, RSI/MACD/MA crossovers
   over stored bars with filters.
4. **Frontend v1:** dashboard, search, stock page with chart, scanner UI, timestamps/labels.
5. **Forecasting baseline + accuracy tracker:** naive baselines (base-rate, momentum),
   then gradient boosting with walk-forward validation; predictions stored before the
   session and scored after.

News (Phase 4) and Claude/MCP (Phase 6) build on these; international markets (Phase 7) only
after licensing is confirmed per exchange.

## 7. Risks and challenges

- **Licensing:** free API tiers are non-commercial; exchanges charge for real-time and for
  redistribution. NEPSE, HOSE/HNX and PSE have few authorised API vendors. Confirm
  before building each market.
- **Real-time claims:** most affordable feeds are delayed 15+ minutes or EOD. The UI must
  label this every time.
- **Order book / trade direction (Module C):** requires Level 2 / tick data, which is expensive
  and often unavailable for emerging markets. Trade-direction (e.g. tick rule) is an
  *estimate* and will be labelled as such.
- **Corporate actions:** splits and dividends corrupt indicators and backtests if unadjusted.
- **Survivorship bias:** backtesting only on today's listed stocks overstates accuracy.
  Need delisted symbols for honest evaluation.
- **Look-ahead bias:** fundamentals are revised; news timestamps differ from event times.
  Point-in-time storage is required.
- **Prediction value:** next-day direction for liquid US stocks is close to a coin flip. A
  model that beats a base rate by a couple of points out-of-sample is a realistic goal; we
  report that honestly.
- **Rate limits and cost:** scanning thousands of symbols needs paid plans or bulk EOD files.
- **Regulation:** personalised buy/sell advice is regulated in most countries. The platform
  shows analysis and probabilities with disclosures, not recommendations.

## 8. How we test data accuracy and reliability

- **Schema + sanity checks per bar:** positive prices, `low ≤ open/close ≤ high`, non-negative
  volume, valid date. Bad rows are rejected and reported, never "fixed".
- **Calendar checks:** dates that are not exchange sessions are rejected; sessions missing
  between first and last bar are listed; the in-progress bar is dropped; staleness is flagged.
- **Unit tests** on validation and indicators with hand-computed expected values.
- **Cross-provider reconciliation (Phase 2):** sample symbols compared between two providers
  (e.g. Twelve Data vs Alpha Vantage); closes differing by more than a tolerance are flagged.
- **Ingestion audit log:** every fetch records counts and issues so data problems are traceable.
- **Forecast evaluation:** walk-forward splits, out-of-sample metrics (accuracy, Brier score,
  calibration), compared against naive baselines before any model is shown as useful.
