"""Container startup and PostgreSQL advisory-locked Alembic migration runner.

Validates deployment configuration fail-closed, runs Alembic migrations under a
shared-connection PostgreSQL session advisory lock, and replaces the process with
Uvicorn only after migrations succeed.
"""

from __future__ import annotations

import argparse
import logging
import math
import os
from pathlib import Path
import sys
import time
from typing import Any, Callable, Mapping, Optional, Sequence
from urllib.parse import urlsplit

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from alembic import command as alembic_command
from alembic.config import Config as AlembicConfig
from sqlalchemy import create_engine, pool, text
from sqlalchemy.engine import Connection

from app.core.config import Settings, normalize_database_url_value, redact_database_url
from app.core.database import build_ssl_connect_args

logger = logging.getLogger("agrykey.docker_start")

ALEMBIC_INI_PATH = BACKEND_DIR / "alembic.ini"
DEFAULT_SQLITE_URL = "sqlite:///./agry_key.db"
MIGRATION_ADVISORY_LOCK_ID = 81020261
DEFAULT_LOCK_TIMEOUT_SECONDS = 60.0
DEFAULT_LOCK_POLL_SECONDS = 0.25


class StartupConfigurationError(RuntimeError):
    """Raised when required deployment environment or database settings are invalid."""


class MigrationLockTimeoutError(RuntimeError):
    """Raised when the PostgreSQL migration advisory lock cannot be acquired in time."""


def parse_bool_env(raw_value: Optional[str], *, default: bool, name: str) -> bool:
    """Parse strict boolean environment flags without silently coercing invalid strings."""
    if raw_value is None or not str(raw_value).strip():
        return default
    normalized = str(raw_value).strip().lower()
    if normalized in ("1", "true", "yes", "on"):
        return True
    if normalized in ("0", "false", "no", "off"):
        return False
    raise StartupConfigurationError(
        f"Invalid boolean value for {name}: {raw_value!r}. Expected true/false or 1/0."
    )


def parse_port(raw_port: Optional[str]) -> int:
    """Validate HTTP server port for Uvicorn binding."""
    val = "8000" if raw_port is None or not str(raw_port).strip() else str(raw_port).strip()
    try:
        port = int(val)
    except ValueError as exc:
        raise StartupConfigurationError(f"Invalid PORT value: {raw_port!r}.") from exc
    if not (1 <= port <= 65535):
        raise StartupConfigurationError(f"PORT out of valid range (1-65535): {port}.")
    return port


def parse_positive_float_env(raw_value: Optional[str], *, default: float, name: str) -> float:
    """Parse finite positive float settings for lock timeout and polling intervals."""
    if raw_value is None or not str(raw_value).strip():
        return default
    try:
        parsed = float(str(raw_value).strip())
    except ValueError as exc:
        raise StartupConfigurationError(f"Invalid numeric value for {name}: {raw_value!r}.") from exc
    if not math.isfinite(parsed) or parsed <= 0.0:
        raise StartupConfigurationError(f"{name} must be a positive finite number.")
    return parsed


def resolve_database_target(settings_obj: Settings, env: Mapping[str, str]) -> str:
    """Resolve and validate DATABASE_URL for local or deployed runtime without exposing secrets."""
    has_env_var = "DATABASE_URL" in env
    env_url = env.get("DATABASE_URL")

    if has_env_var and not (env_url or "").strip():
        raise StartupConfigurationError("DATABASE_URL is set to an empty value.")

    if settings_obj.is_deployed:
        raw_url = (env_url or "").strip() if has_env_var else ""
        if not raw_url:
            candidate = (settings_obj.DATABASE_URL or "").strip()
            if not candidate or candidate == DEFAULT_SQLITE_URL:
                raise StartupConfigurationError(
                    "DATABASE_URL must be explicitly configured in deployed environments."
                )
            raw_url = candidate
    else:
        raw_url = (env_url or "").strip() if has_env_var else (settings_obj.DATABASE_URL or "").strip()
        if not raw_url:
            raise StartupConfigurationError("DATABASE_URL cannot be empty.")

    normalized_url = normalize_database_url_value(raw_url)
    if settings_obj.is_deployed and normalized_url.startswith("sqlite"):
        raise StartupConfigurationError(
            "SQLite DATABASE_URL is not permitted in deployed environments; configure PostgreSQL."
        )

    parsed = urlsplit(normalized_url)
    host = (parsed.hostname or "").lower()
    if (host.endswith(".pooler.supabase.com") or host.endswith(".supabase.co")) and parsed.port == 6543:
        raise StartupConfigurationError(
            "Supabase Transaction Pooler (:6543) does not support session-scoped PostgreSQL "
            "advisory locks or Alembic DDL reliably. Configure Session Pooler (:5432)."
        )

    return normalized_url


def _acquire_pg_advisory_lock(
    connection: Connection,
    *,
    lock_id: int,
    timeout_seconds: float,
    poll_interval_seconds: float,
) -> None:
    """Acquire a session-scoped PostgreSQL advisory lock within bounded timeout."""
    deadline = time.monotonic() + timeout_seconds
    while True:
        acquired = bool(
            connection.execute(
                text("SELECT pg_try_advisory_lock(:lock_id)"),
                {"lock_id": lock_id},
            ).scalar()
        )
        # Commit immediately so the connection is idle (not in_transaction) while keeping the session lock held.
        connection.commit()
        if acquired:
            return

        remaining = deadline - time.monotonic()
        if remaining <= 0.0:
            raise MigrationLockTimeoutError(
                f"Timed out after {timeout_seconds:.1f}s waiting for PostgreSQL migration advisory lock ({lock_id})."
            )
        time.sleep(min(poll_interval_seconds, remaining))


def _release_pg_advisory_lock(connection: Connection, *, lock_id: int) -> bool:
    """Release the session-scoped PostgreSQL advisory lock cleanly, rolling back aborted transactions first."""
    if connection.in_transaction():
        connection.rollback()
    released = bool(
        connection.execute(
            text("SELECT pg_advisory_unlock(:lock_id)"),
            {"lock_id": lock_id},
        ).scalar()
    )
    connection.commit()
    return released


def _default_alembic_upgrade(alembic_cfg: AlembicConfig) -> None:
    alembic_command.upgrade(alembic_cfg, "head")


def run_migrations_with_lock(
    database_url: str,
    *,
    is_deployed: bool,
    explicit_ssl_mode: Optional[str] = None,
    lock_id: int = MIGRATION_ADVISORY_LOCK_ID,
    lock_timeout_seconds: float = DEFAULT_LOCK_TIMEOUT_SECONDS,
    lock_poll_seconds: float = DEFAULT_LOCK_POLL_SECONDS,
    alembic_ini_path: Path = ALEMBIC_INI_PATH,
    migrate_fn: Optional[Callable[[AlembicConfig], None]] = None,
) -> None:
    """Execute Alembic migrations on one shared connection guarded by a PostgreSQL advisory lock."""
    ssl_args = build_ssl_connect_args(
        database_url,
        is_deployed=is_deployed,
        explicit_ssl_mode=explicit_ssl_mode,
    )
    engine_kwargs: dict[str, Any] = {"poolclass": pool.NullPool}
    if ssl_args:
        engine_kwargs["connect_args"] = ssl_args

    engine = create_engine(database_url, **engine_kwargs)
    runner = migrate_fn or _default_alembic_upgrade
    redacted = redact_database_url(database_url)

    try:
        with engine.connect() as connection:
            is_postgres = connection.dialect.name == "postgresql"
            lock_acquired = False

            if is_postgres:
                logger.info(
                    "Acquiring PostgreSQL advisory lock %s for %s (timeout=%.1fs)",
                    lock_id,
                    redacted,
                    lock_timeout_seconds,
                )
                _acquire_pg_advisory_lock(
                    connection,
                    lock_id=lock_id,
                    timeout_seconds=lock_timeout_seconds,
                    poll_interval_seconds=lock_poll_seconds,
                )
                lock_acquired = True
                logger.info("Acquired PostgreSQL advisory lock %s", lock_id)

            try:
                alembic_cfg = AlembicConfig(str(alembic_ini_path))
                alembic_cfg.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))
                alembic_cfg.attributes["connection"] = connection
                if connection.in_transaction():
                    connection.commit()
                logger.info("Running Alembic upgrade head on shared connection for %s", redacted)
                runner(alembic_cfg)
                logger.info("Alembic upgrade head completed cleanly for %s", redacted)
            finally:
                if is_postgres and lock_acquired:
                    try:
                        released = _release_pg_advisory_lock(connection, lock_id=lock_id)
                        if not released:
                            logger.warning("PostgreSQL advisory lock %s reported not held during unlock.", lock_id)
                        else:
                            logger.info("Released PostgreSQL advisory lock %s", lock_id)
                    except Exception as unlock_exc:
                        logger.warning(
                            "Failed to explicitly release PostgreSQL advisory lock %s (%s); session close will release it.",
                            lock_id,
                            type(unlock_exc).__name__,
                        )
    finally:
        engine.dispose()


def start_uvicorn(
    port: int,
    *,
    launcher: Optional[Callable[[list[str]], int]] = None,
) -> int:
    """Start Uvicorn web server on 0.0.0.0:<port>."""
    cmd = [
        sys.executable,
        "-m",
        "uvicorn",
        "app.main:app",
        "--host",
        "0.0.0.0",
        "--port",
        str(port),
    ]
    if launcher is not None:
        return launcher(cmd)
    os.execvp(sys.executable, cmd)
    return 0


def main(
    argv: Optional[Sequence[str]] = None,
    *,
    env: Optional[Mapping[str, str]] = None,
    launcher: Optional[Callable[[list[str]], int]] = None,
    migrate_fn: Optional[Callable[[AlembicConfig], None]] = None,
) -> int:
    """Validate runtime config, run locked Alembic migrations if enabled, and launch Uvicorn."""
    logging.basicConfig(
        level=os.environ.get("LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    parser = argparse.ArgumentParser(description="Agry-Key container entrypoint with locked Alembic startup.")
    parser.add_argument(
        "--migrate-only",
        action="store_true",
        help="Run migrations and exit without starting Uvicorn.",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)
    env_map = os.environ if env is None else env

    try:
        settings_obj = Settings()
        port = parse_port(env_map.get("PORT"))
        run_migrations = parse_bool_env(
            env_map.get("RUN_MIGRATIONS_ON_STARTUP"),
            default=True,
            name="RUN_MIGRATIONS_ON_STARTUP",
        )
        lock_timeout_seconds = parse_positive_float_env(
            env_map.get("MIGRATION_LOCK_TIMEOUT_SECONDS"),
            default=DEFAULT_LOCK_TIMEOUT_SECONDS,
            name="MIGRATION_LOCK_TIMEOUT_SECONDS",
        )
        lock_poll_seconds = parse_positive_float_env(
            env_map.get("MIGRATION_LOCK_POLL_SECONDS"),
            default=DEFAULT_LOCK_POLL_SECONDS,
            name="MIGRATION_LOCK_POLL_SECONDS",
        )
        database_url = resolve_database_target(settings_obj, env_map)
    except Exception as exc:
        logger.error("Startup configuration validation failed: %s", exc)
        return 1

    redacted_url = redact_database_url(database_url)
    logger.info(
        "Validated startup config (environment=%s, deployed=%s, target=%s, run_migrations=%s, migrate_only=%s)",
        settings_obj.ENVIRONMENT,
        settings_obj.is_deployed,
        redacted_url,
        run_migrations,
        args.migrate_only,
    )

    if args.migrate_only or run_migrations:
        try:
            run_migrations_with_lock(
                database_url,
                is_deployed=settings_obj.is_deployed,
                explicit_ssl_mode=settings_obj.DATABASE_SSL_MODE,
                lock_timeout_seconds=lock_timeout_seconds,
                lock_poll_seconds=lock_poll_seconds,
                migrate_fn=migrate_fn,
            )
        except Exception as exc:
            logger.exception("Database migration failed for %s: %s", redacted_url, exc)
            return 1

    if args.migrate_only:
        return 0

    logger.info("Starting Uvicorn server on port %s", port)
    return start_uvicorn(port, launcher=launcher)


if __name__ == "__main__":
    raise SystemExit(main())
