import os
from logging.config import fileConfig

from sqlalchemy import engine_from_config
from sqlalchemy import pool

from alembic import context

from app.core.config import normalize_database_url_value, settings
from app.core.database import Base, build_ssl_connect_args
import app.models  # noqa: F401

# this is the Alembic Config object, which provides
# access to the values within the .ini file in use.
config = context.config

# Interpret the config file for Python logging.
# This line sets up loggers basically.
if config.config_file_name is not None:
    fileConfig(config.config_file_name, disable_existing_loggers=False)

# add your model's MetaData object here
# for 'autogenerate' support
target_metadata = Base.metadata

# Precedence: explicit environment variable > Settings (.env / Pydantic) > alembic.ini fallback
_raw_db_url = (
    os.environ.get("DATABASE_URL")
    or settings.DATABASE_URL
    or config.get_main_option("sqlalchemy.url")
)
db_url = normalize_database_url_value(_raw_db_url)
config.set_main_option(
    "sqlalchemy.url", db_url.replace("%", "%%")
)

# other values from the config, defined by the needs of env.py,
# can be acquired:
# my_important_option = config.get_main_option("my_important_option")
# ... etc.


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode.

    This configures the context with just a URL
    and not an Engine, though an Engine is acceptable
    here as well.  By skipping the Engine creation
    we don't even need a DBAPI to be available.

    Calls to context.execute() here emit the given string to the
    script output.

    """
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        render_as_batch=True,
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode.

    If a caller (such as scripts/docker_start.py holding a PostgreSQL advisory
    lock) provides `config.attributes["connection"]`, run migrations directly on
    that shared connection so session-level locks remain intact for the entire
    migration lifecycle.
    """
    shared_connection = config.attributes.get("connection")
    if shared_connection is not None:
        context.configure(
            connection=shared_connection,
            target_metadata=target_metadata,
            render_as_batch=True,
        )

        with context.begin_transaction():
            context.run_migrations()
        return

    ssl_args = build_ssl_connect_args(
        db_url,
        is_deployed=settings.is_deployed,
        explicit_ssl_mode=settings.DATABASE_SSL_MODE,
    )
    engine_kwargs = {"prefix": "sqlalchemy.", "poolclass": pool.NullPool}
    if ssl_args:
        engine_kwargs["connect_args"] = ssl_args

    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        **engine_kwargs,
    )

    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            render_as_batch=True,
        )

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
