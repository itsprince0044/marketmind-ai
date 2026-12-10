from datetime import date, datetime

from sqlalchemy import JSON, BigInteger, Date, DateTime, Float, ForeignKey, String, UniqueConstraint, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Instrument(Base):
    __tablename__ = "instruments"
    __table_args__ = (UniqueConstraint("symbol", "market"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    symbol: Mapped[str] = mapped_column(String(20))
    market: Mapped[str] = mapped_column(String(10))  # "US" now; "IN", "UK", "NP"... later
    calendar_code: Mapped[str] = mapped_column(String(10))  # exchange_calendars code, e.g. XNYS
    exchange: Mapped[str | None] = mapped_column(String(50))
    mic_code: Mapped[str | None] = mapped_column(String(10))
    currency: Mapped[str | None] = mapped_column(String(10))
    exchange_timezone: Mapped[str | None] = mapped_column(String(50))
    # null until a fundamentals source is added; scanner filters on them are skipped meanwhile
    sector: Mapped[str | None] = mapped_column(String(100))
    market_cap: Mapped[float | None] = mapped_column(Float)


class PriceBar(Base):
    """One validated end-of-day bar. Prices are double precision: fine for analytics, not accounting."""

    __tablename__ = "daily_bars"

    instrument_id: Mapped[int] = mapped_column(ForeignKey("instruments.id", ondelete="CASCADE"), primary_key=True)
    session_date: Mapped[date] = mapped_column(Date, primary_key=True)
    open: Mapped[float] = mapped_column(Float)
    high: Mapped[float] = mapped_column(Float)
    low: Mapped[float] = mapped_column(Float)
    close: Mapped[float] = mapped_column(Float)
    volume: Mapped[int] = mapped_column(BigInteger)
    source: Mapped[str] = mapped_column(String(30))
    adjustment: Mapped[str] = mapped_column(String(20))
    ingested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class IngestionRun(Base):
    """Audit record of every fetch: what came in, what was rejected, what went wrong."""

    __tablename__ = "ingestion_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    provider: Mapped[str] = mapped_column(String(30))
    symbol: Mapped[str] = mapped_column(String(20), index=True)
    market: Mapped[str] = mapped_column(String(10))
    mode: Mapped[str] = mapped_column(String(20))  # full | incremental | full_refetch
    status: Mapped[str] = mapped_column(String(10))  # ok | error
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    rows_received: Mapped[int] = mapped_column(default=0)
    rows_stored: Mapped[int] = mapped_column(default=0)
    rows_rejected: Mapped[int] = mapped_column(default=0)
    report: Mapped[dict | None] = mapped_column(JSON)  # validation report
    error: Mapped[str | None] = mapped_column(String(500))


class CompanyProfile(Base):
    """Company identity from SEC EDGAR. Separate table so `instruments` stays unchanged (no migration)."""

    __tablename__ = "company_profiles"

    instrument_id: Mapped[int] = mapped_column(ForeignKey("instruments.id", ondelete="CASCADE"), primary_key=True)
    cik: Mapped[str] = mapped_column(String(10), index=True)
    name: Mapped[str] = mapped_column(String(200))
    sic: Mapped[str | None] = mapped_column(String(10))
    sic_description: Mapped[str | None] = mapped_column(String(200))  # industry, e.g. "Electronic Computers"
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class NewsItem(Base):
    """One company event (an SEC filing now; media news later). Stores facts only:
    the bullish/bearish assessment is computed when read, because it uses the later price reaction."""

    __tablename__ = "news_items"
    __table_args__ = (UniqueConstraint("source", "source_id"),)  # dedup: one row per filing

    id: Mapped[int] = mapped_column(primary_key=True)
    instrument_id: Mapped[int] = mapped_column(ForeignKey("instruments.id", ondelete="CASCADE"), index=True)
    source: Mapped[str] = mapped_column(String(30))  # sec_edgar
    source_id: Mapped[str] = mapped_column(String(40))  # accession number
    form: Mapped[str] = mapped_column(String(20))
    category: Mapped[str] = mapped_column(String(40), index=True)
    title: Mapped[str] = mapped_column(String(300))
    url: Mapped[str] = mapped_column(String(500))
    published_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)  # when it became public
    event_date: Mapped[date | None] = mapped_column(Date)  # when the event happened (report / transaction date)
    details: Mapped[dict] = mapped_column(JSON)  # items, insider trades, text tone, enrichment errors
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ModelRun(Base):
    """One walk-forward backtest of a forecasting method: out-of-sample metrics only."""

    __tablename__ = "model_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    model_version: Mapped[str] = mapped_column(String(40), index=True)
    market: Mapped[str] = mapped_column(String(10))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    first_test_date: Mapped[date] = mapped_column(Date)
    last_test_date: Mapped[date] = mapped_column(Date)
    n_predictions: Mapped[int]
    symbols: Mapped[list] = mapped_column(JSON)
    metrics: Mapped[dict] = mapped_column(JSON)  # overall, calibration, by_symbol, by_regime, config


class Prediction(Base):
    """A live forecast, written BEFORE its target session opens. Append-only: never updated."""

    __tablename__ = "predictions"
    __table_args__ = (UniqueConstraint("instrument_id", "model_version", "target_session"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    instrument_id: Mapped[int] = mapped_column(ForeignKey("instruments.id", ondelete="CASCADE"), index=True)
    model_version: Mapped[str] = mapped_column(String(40))
    made_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    as_of_session: Mapped[date] = mapped_column(Date)  # last bar the model saw
    target_session: Mapped[date] = mapped_column(Date, index=True)
    horizon: Mapped[str] = mapped_column(String(10))  # "1d"
    p_up: Mapped[float] = mapped_column(Float)
    last_close: Mapped[float] = mapped_column(Float)
    range_low: Mapped[float] = mapped_column(Float)  # 90% interval for the target close
    range_high: Mapped[float] = mapped_column(Float)
    train_rows: Mapped[int]
    inputs: Mapped[dict] = mapped_column(JSON)  # feature values + contributions: the exact input snapshot


class PredictionOutcome(Base):
    """What actually happened, filled in after the target session closes."""

    __tablename__ = "prediction_outcomes"

    prediction_id: Mapped[int] = mapped_column(ForeignKey("predictions.id", ondelete="CASCADE"), primary_key=True)
    actual_close: Mapped[float] = mapped_column(Float)
    actual_return_pct: Mapped[float] = mapped_column(Float)
    went_up: Mapped[bool]
    scored_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Headline(Base):
    """A news headline from a public feed. Stores the title, publisher, time and link only, never article text."""

    __tablename__ = "headlines"
    __table_args__ = (UniqueConstraint("market", "symbol", "url"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    market: Mapped[str] = mapped_column(String(10), index=True)
    symbol: Mapped[str] = mapped_column(String(20), index=True)  # "" = market-wide news
    title: Mapped[str] = mapped_column(String(500))
    publisher: Mapped[str | None] = mapped_column(String(200))
    url: Mapped[str] = mapped_column(String(1000))
    published_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    source: Mapped[str] = mapped_column(String(30))  # yahoo_rss | google_news
    image_url: Mapped[str | None] = mapped_column(String(1000))  # the article's og:image; None = not checked, "" = none
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class CorporateEvent(Base):
    """A dated company event: an earnings report or an ex-dividend date (past or announced, never estimated)."""

    __tablename__ = "corporate_events"
    __table_args__ = (UniqueConstraint("instrument_id", "kind", "event_date"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    instrument_id: Mapped[int] = mapped_column(ForeignKey("instruments.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(20))  # earnings | ex_dividend
    event_date: Mapped[date] = mapped_column(Date, index=True)
    amount: Mapped[float | None] = mapped_column(Float)  # dividend per share, in the instrument's currency
    details: Mapped[dict] = mapped_column(JSON)  # timing, EPS forecast, payment date ... as the source gave them
    source: Mapped[str] = mapped_column(String(30))  # nasdaq | yahoo
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class User(Base):
    """An account. Passwords are stored only as salted scrypt hashes."""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(254), unique=True)  # stored lower-cased
    name: Mapped[str] = mapped_column(String(100))
    password_hash: Mapped[str] = mapped_column(String(300))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class UserSession(Base):
    """A signed-in browser. Only a SHA-256 of the token is stored, so a database leak can't sign anyone in."""

    __tablename__ = "user_sessions"

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class Admin(Base):
    """Super-admin grant. Only the server-side CLI (`python -m app.admin`) writes here; no API route can."""

    __tablename__ = "admins"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    granted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AdminTotp(Base):
    """Authenticator-app secret for an admin's second sign-in step (RFC 6238 codes).

    Stored as-is because the server must recompute codes from it; it lives apart from password hashes
    and is only written by the server-side CLI."""

    __tablename__ = "admin_totp"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    secret: Mapped[str] = mapped_column(String(64))  # base32
    last_step: Mapped[int] = mapped_column(BigInteger, default=0)  # newest 30-second step used; blocks code replay


class SuperAdmin(Base):
    """Owner-level admin that signs in with the password alone (no authenticator step).

    Granted only by the server-side CLI (`python -m app.admin create|promote --super`). Ordinary admins
    (the `admins` table) always need the authenticator code."""

    __tablename__ = "super_admins"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    granted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ForwardPick(Base):
    """Silent forward test: one stock on a model's weekly list, frozen before the outcome is known.

    Written once per week after the last session's close, scored HORIZON sessions later. Never shown to
    users; see app.studies.forward for the pass rule fixed before the first pick."""

    __tablename__ = "forward_picks"
    __table_args__ = (UniqueConstraint("model_version", "as_of", "symbol"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    model_version: Mapped[str] = mapped_column(String(40))
    as_of: Mapped[date] = mapped_column(Date, index=True)  # the session whose close the pick is made after
    symbol: Mapped[str] = mapped_column(String(20))
    rank: Mapped[int]  # 1 = weakest outlook
    p: Mapped[float]  # model's probability of beating SPY over the next week
    entry_close: Mapped[float]
    spy_entry_close: Mapped[float]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    exit_date: Mapped[date | None] = mapped_column(Date)
    exit_close: Mapped[float | None]
    spy_exit_close: Mapped[float | None]
    excess_pct: Mapped[float | None]  # stock return minus SPY return over the week, in %
    scored_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Outlook(Base):
    """The weekly model outlook shown on the dashboard: lists, the window they cover, and their 5-year record.

    One row per week-end session, written by app.studies.outlook; the payload is what the API serves."""

    __tablename__ = "outlooks"

    id: Mapped[int] = mapped_column(primary_key=True)
    as_of: Mapped[date] = mapped_column(Date, unique=True)
    model_version: Mapped[str] = mapped_column(String(40))
    payload: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())



class WatchItem(Base):
    """A stock a user follows. Alerts about it are worked out when the watchlist is read."""

    __tablename__ = "watch_items"
    __table_args__ = (UniqueConstraint("user_id", "market", "symbol"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    market: Mapped[str] = mapped_column(String(10))
    symbol: Mapped[str] = mapped_column(String(20))
    added_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class PracticeAccount(Base):
    """Pretend money for practising, one per user and market. Never connected to a real broker."""

    __tablename__ = "practice_accounts"
    __table_args__ = (UniqueConstraint("user_id", "market"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    market: Mapped[str] = mapped_column(String(10))
    starting_cash: Mapped[float] = mapped_column(Float)
    cash: Mapped[float] = mapped_column(Float)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    start_session: Mapped[date] = mapped_column(Date)  # the benchmark (index ETF) is measured from this close


class PracticeTrade(Base):
    """One pretend trade, filled at the latest stored close, with what the models said at that moment."""

    __tablename__ = "practice_trades"

    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("practice_accounts.id", ondelete="CASCADE"), index=True)
    symbol: Mapped[str] = mapped_column(String(20))
    side: Mapped[str] = mapped_column(String(4))  # buy | sell
    shares: Mapped[float] = mapped_column(Float)
    price: Mapped[float] = mapped_column(Float)
    session_date: Mapped[date] = mapped_column(Date)  # the close it filled at
    made_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    context: Mapped[dict] = mapped_column(JSON)  # daily model chance and range, agents' votes, typical move


class EmailAlertPref(Base):
    """A user's choice to get the daily watchlist email. The token only allows unsubscribing (link in each email)."""

    __tablename__ = "email_alert_prefs"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    enabled: Mapped[bool] = mapped_column(default=False)
    unsubscribe_token: Mapped[str] = mapped_column(String(64), unique=True)
    last_sent: Mapped[date | None] = mapped_column(Date)
