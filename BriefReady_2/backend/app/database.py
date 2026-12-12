"""SQLAlchemy database engine, session factory, and connectivity helpers."""

from collections.abc import Generator
from typing import Any

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import get_settings


class Base(DeclarativeBase):
    """Base class for future SQLAlchemy ORM models."""


def create_db_engine(database_url: str) -> Engine:
    """Create a SQLAlchemy engine configured for SQLite or standard SQL backends."""
    connect_args: dict[str, Any] = {}
    if database_url.startswith("sqlite"):
        connect_args["check_same_thread"] = False

    return create_engine(
        database_url,
        connect_args=connect_args,
        pool_pre_ping=True,
    )


settings = get_settings()
engine = create_db_engine(settings.database_url)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def get_db() -> Generator[Session, None, None]:
    """Yield a scoped SQLAlchemy session per request."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def check_database_connection(db: Session) -> bool:
    """Verify database connectivity by executing a lightweight SELECT 1 query."""
    db.execute(text("SELECT 1"))
    return True


def ensure_schema_migrations(target_engine: Engine) -> None:
    """Idempotently add newer nullable columns to existing SQLite tables."""
    with target_engine.begin() as conn:
        table_exists = conn.execute(
            text("SELECT name FROM sqlite_master WHERE type='table' AND name='briefs'")
        ).fetchone()
        if not table_exists:
            return
        cols = {
            row[1]
            for row in conn.execute(text("PRAGMA table_info(briefs)")).fetchall()
        }
        migrations = {
            "baseline_fields": "ALTER TABLE briefs ADD COLUMN baseline_fields JSON",
            "baseline_hours_min": "ALTER TABLE briefs ADD COLUMN baseline_hours_min INTEGER",
            "baseline_hours_max": "ALTER TABLE briefs ADD COLUMN baseline_hours_max INTEGER",
            "baseline_hourly_rate": "ALTER TABLE briefs ADD COLUMN baseline_hourly_rate INTEGER",
            "baseline_set_at": "ALTER TABLE briefs ADD COLUMN baseline_set_at DATETIME",
        }
        for col_name, ddl in migrations.items():
            if col_name not in cols:
                conn.execute(text(ddl))
