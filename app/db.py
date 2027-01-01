"""Database engine and session handling."""

from collections.abc import Iterator
from pathlib import Path

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import get_settings


class Base(DeclarativeBase):
    pass


def _normalise_url(database_url: str) -> str:
    """Hosted Postgres providers hand out postgres:// or postgresql:// URLs;
    point them at the psycopg 3 driver this project installs."""
    for prefix in ("postgres://", "postgresql://"):
        if database_url.startswith(prefix):
            return "postgresql+psycopg://" + database_url[len(prefix):]
    return database_url


def _build_engine(database_url: str) -> Engine:
    database_url = _normalise_url(database_url)
    url = make_url(database_url)
    if not url.drivername.startswith("sqlite"):
        # Serverless Postgres drops idle connections: test each one before use
        # and retire them after five minutes.
        return create_engine(database_url, pool_pre_ping=True, pool_recycle=300)

    kwargs: dict = {"connect_args": {"check_same_thread": False}}
    if url.database in (None, "", ":memory:"):
        # In-memory database (tests): every session must share one connection.
        kwargs["poolclass"] = StaticPool
    else:
        # The file's folder may not exist yet on a fresh volume or checkout.
        Path(url.database).parent.mkdir(parents=True, exist_ok=True)

    engine = create_engine(database_url, **kwargs)

    @event.listens_for(engine, "connect")
    def _sqlite_pragmas(dbapi_connection, _record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")  # SQLite ignores FKs unless asked
        cursor.execute("PRAGMA journal_mode=WAL")  # readers don't block the writer
        cursor.close()

    return engine


engine = _build_engine(get_settings().database_url)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


def init_db() -> None:
    """Create tables if they do not exist. Safe to call on every start."""
    from app import models  # noqa: F401  (registers the tables on Base)

    Base.metadata.create_all(engine)


def get_session() -> Iterator[Session]:
    """FastAPI dependency: one session per request."""
    with SessionLocal() as session:
        yield session
