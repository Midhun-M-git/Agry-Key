"""Database connection manager, PostgreSQL pooling/SSL builder, and session lifecycle."""

import logging
from typing import Any, Dict, Generator, Optional
from urllib.parse import parse_qs, urlsplit

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core.config import normalize_database_url_value, redact_database_url, settings

logger = logging.getLogger(__name__)


class Base(DeclarativeBase):
    """Base declarative class for all SQLAlchemy ORM models."""
    pass


def build_ssl_connect_args(
    database_url: str,
    *,
    is_deployed: bool = False,
    explicit_ssl_mode: Optional[str] = None,
) -> Dict[str, Any]:
    """Determines safe SSL connect_args without breaking SQLite or local/CI Postgres."""
    norm = normalize_database_url_value(database_url)
    if norm.startswith("sqlite"):
        return {}

    parsed = urlsplit(norm)
    query_params = parse_qs(parsed.query)
    if "sslmode" in query_params:
        return {}

    if explicit_ssl_mode and explicit_ssl_mode.strip():
        return {"sslmode": explicit_ssl_mode.strip()}

    host = (parsed.hostname or "").lower()
    if host.endswith(".supabase.co") or host.endswith(".supabase.com") or is_deployed:
        return {"sslmode": "require"}

    return {}


def build_engine_options(
    database_url: str,
    *,
    is_deployed: bool = False,
    pool_size: int = 5,
    max_overflow: int = 5,
    pool_timeout: int = 15,
    pool_recycle: int = 300,
    explicit_ssl_mode: Optional[str] = None,
) -> Dict[str, Any]:
    """Builds dialect-appropriate SQLAlchemy engine options for SQLite or PostgreSQL."""
    norm = normalize_database_url_value(database_url)
    options: Dict[str, Any] = {"pool_pre_ping": True}

    if norm.startswith("sqlite"):
        # SQLite does not support QueuePool size/overflow/SSL args cleanly across memory/file modes
        options["connect_args"] = {"check_same_thread": False}
        return options

    options.update({
        "pool_size": pool_size,
        "max_overflow": max_overflow,
        "pool_timeout": pool_timeout,
        "pool_recycle": pool_recycle,
    })
    ssl_args = build_ssl_connect_args(
        norm,
        is_deployed=is_deployed,
        explicit_ssl_mode=explicit_ssl_mode,
    )
    if ssl_args:
        options["connect_args"] = ssl_args
    return options


effective_database_url = normalize_database_url_value(settings.DATABASE_URL)
is_sqlite = effective_database_url.startswith("sqlite")
engine_options = build_engine_options(
    effective_database_url,
    is_deployed=settings.is_deployed,
    pool_size=settings.DATABASE_POOL_SIZE,
    max_overflow=settings.DATABASE_MAX_OVERFLOW,
    pool_timeout=settings.DATABASE_POOL_TIMEOUT,
    pool_recycle=settings.DATABASE_POOL_RECYCLE,
    explicit_ssl_mode=settings.DATABASE_SSL_MODE,
)

logger.info(
    "Configured database engine for %s (deployed=%s)",
    redact_database_url(effective_database_url),
    settings.is_deployed,
)

engine = create_engine(effective_database_url, **engine_options)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def get_db() -> Generator[Session, None, None]:
    """Provides a transactional database session for FastAPI request lifecycles."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
