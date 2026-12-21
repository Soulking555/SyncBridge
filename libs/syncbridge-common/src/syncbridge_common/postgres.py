"""PostgreSQL connections and migrations. Needs the `postgres` extra of this package.

A service keeps its migrations in a `migrations` folder inside its own package.
"""

import asyncio
import importlib.resources
import logging

from alembic import command, context
from alembic.config import Config
from asyncpg.exceptions import CannotConnectNowError, PostgresConnectionError
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy import Connection, MetaData, exc, text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from syncbridge_common.errors import error_response

CONNECTION_FAILURES = (
    OSError,  # Refused, unknown host or timed out, before SQLAlchemy is involved.
    CannotConnectNowError,  # PostgreSQL is starting or stopping.
    PostgresConnectionError,
    exc.OperationalError,
    exc.InterfaceError,
    exc.TimeoutError,  # No free connection.
)

logger = logging.getLogger(__name__)


def open_database(url: str, connect_timeout_seconds: float) -> AsyncEngine:
    return create_async_engine(
        url,
        pool_pre_ping=True,  # Replaces connections that broke while PostgreSQL restarted.
        pool_timeout=5,
        connect_args={"timeout": connect_timeout_seconds, "command_timeout": 5},
    )


async def ping(engine: AsyncEngine) -> None:
    async with engine.connect() as connection:
        await connection.execute(text("SELECT 1"))


async def _handle_connection_failure(request: Request, error: Exception) -> JSONResponse:
    logger.warning("PostgreSQL is unavailable", extra={"error_type": type(error).__name__})
    return error_response(503, "DEPENDENCY_UNAVAILABLE", "A required dependency is unavailable.")


def register_connection_handlers(app: FastAPI) -> None:
    """Answer 503 while PostgreSQL cannot be reached."""
    for failure in CONNECTION_FAILURES:
        app.add_exception_handler(failure, _handle_connection_failure)


def _get_config(package: str, database_url: str) -> Config:
    config = Config()
    folder = importlib.resources.files(package) / "migrations"
    config.set_main_option("script_location", str(folder))
    config.set_main_option("path_separator", "os")
    config.attributes["database_url"] = database_url
    return config


def upgrade(package: str, database_url: str, revision: str = "head") -> None:
    """Safe to repeat: finished migrations are skipped."""
    command.upgrade(_get_config(package, database_url), revision)


def downgrade(package: str, database_url: str, revision: str) -> None:
    command.downgrade(_get_config(package, database_url), revision)


def run_migrations(metadata: MetaData) -> None:
    """Called by each service's migrations/env.py, which Alembic runs."""

    def run(connection: Connection) -> None:
        context.configure(connection=connection, target_metadata=metadata)
        with context.begin_transaction():
            context.run_migrations()

    async def connect_and_run() -> None:
        engine = create_async_engine(context.config.attributes["database_url"])
        async with engine.connect() as connection:
            await connection.run_sync(run)
        await engine.dispose()

    asyncio.run(connect_and_run())
