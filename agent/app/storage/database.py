"""SQLite and PostgreSQL portable SQLAlchemy engine and Alembic migration helpers."""

from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config as AlembicConfig
from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker

AGENT_ROOT = Path(__file__).resolve().parents[2]
ALEMBIC_INI_PATH = AGENT_ROOT / "alembic.ini"


def _ensure_sqlite_parent_dir(database_url: str) -> None:
    parsed = make_url(database_url)
    if parsed.get_backend_name() != "sqlite":
        return
    db_path = parsed.database
    if db_path and db_path != ":memory:":
        Path(db_path).expanduser().resolve().parent.mkdir(parents=True, exist_ok=True)


def build_engine(database_url: str) -> Engine:
    """Create a SQLAlchemy engine tuned safely for either SQLite or PostgreSQL."""
    _ensure_sqlite_parent_dir(database_url)
    parsed = make_url(database_url)
    backend = parsed.get_backend_name()

    if backend == "sqlite":
        engine = create_engine(
            database_url,
            connect_args={"check_same_thread": False},
            future=True,
        )

        @event.listens_for(engine, "connect")
        def _set_sqlite_pragmas(dbapi_connection, _connection_record) -> None:
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON;")
            cursor.close()

        return engine

    return create_engine(
        database_url,
        pool_pre_ping=True,
        future=True,
    )


def build_session_factory(engine: Engine) -> sessionmaker[Session]:
    """Return a clean SQLAlchemy 2.0 sessionmaker."""
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def run_migrations(engine: Engine) -> None:
    """Execute Alembic migrations up to head using the provided engine connection."""
    cfg = AlembicConfig(str(ALEMBIC_INI_PATH))
    cfg.set_main_option("script_location", str(AGENT_ROOT / "alembic"))
    with engine.begin() as connection:
        cfg.attributes["connection"] = connection
        command.upgrade(cfg, "head")


def check_database_health(engine: Engine) -> bool:
    """Verify database connectivity with a minimal read probe."""
    with engine.connect() as conn:
        conn.execute(text("SELECT 1"))
    return True
