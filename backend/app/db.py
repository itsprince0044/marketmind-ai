from collections.abc import Iterator
from functools import lru_cache

from sqlalchemy import Engine, create_engine, inspect, text
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import Base


@lru_cache
def get_engine() -> Engine:
    return create_engine(get_settings().database_url, pool_pre_ping=True)


def init_db() -> None:
    # shortcut: create_all only adds missing tables, never alters existing ones;
    # switch to Alembic migrations before the first change to an existing table.
    Base.metadata.create_all(get_engine())
    # columns added after a table existed (no Alembic yet). Checked first: ALTER TABLE waits for every open
    # transaction on the table, even when the column is already there.
    if "image_url" not in {c["name"] for c in inspect(get_engine()).get_columns("headlines")}:
        with get_engine().begin() as conn:
            conn.execute(text("ALTER TABLE headlines ADD COLUMN IF NOT EXISTS image_url VARCHAR(1000)"))


def get_session() -> Iterator[Session]:
    with Session(get_engine()) as session:
        yield session


def check_database() -> str:
    """Return "ok" or a short error description. Never raises."""
    try:
        with get_engine().connect() as conn:
            conn.execute(text("SELECT 1"))
        return "ok"
    except Exception as exc:  # report any driver/connection failure instead of crashing /health
        return f"unavailable: {type(exc).__name__}"
