"""Database engine and the per-request session."""

from collections.abc import Iterator

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session

from app.config import get_settings


class DatabaseNotConfiguredError(RuntimeError):
    """DATABASE_URL is not set."""


_engine: Engine | None = None


def get_engine() -> Engine:
    """Create the engine on first use, so the app can start without a database."""
    global _engine
    if _engine is None:
        url = get_settings().sqlalchemy_url
        if url is None:
            raise DatabaseNotConfiguredError("DATABASE_URL is not set")
        _engine = create_engine(
            url,
            # Neon suspends idle databases. pool_pre_ping tests a pooled
            # connection before using it and reconnects if it has gone dead.
            pool_pre_ping=True,
            pool_size=3,
            max_overflow=2,
            connect_args={"connect_timeout": 10},
            # Errors can end up in the server log. Keep messages and hashes out of them.
            hide_parameters=True,
        )
    return _engine


def get_db() -> Iterator[Session]:
    """FastAPI dependency: one session per request, always closed afterwards."""
    session = Session(get_engine(), expire_on_commit=False)
    try:
        yield session
    finally:
        session.close()
