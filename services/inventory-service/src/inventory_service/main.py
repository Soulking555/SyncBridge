"""Connects the parts of the Inventory Service."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from asyncpg.exceptions import CannotConnectNowError, PostgresConnectionError
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy import exc
from sqlalchemy.ext.asyncio import create_async_engine
from syncbridge_common.app import create_app
from syncbridge_common.errors import error_response

from inventory_service.api import handle_inventory_error, router
from inventory_service.models import InventoryError
from inventory_service.repository import InventoryDatabase
from inventory_service.service import InventoryService
from inventory_service.settings import InventorySettings

logger = logging.getLogger(__name__)

CONNECTION_FAILURES = (
    OSError,  # Refused, unknown host or timed out, before SQLAlchemy is involved.
    CannotConnectNowError,  # PostgreSQL is starting or stopping.
    PostgresConnectionError,
    exc.OperationalError,
    exc.InterfaceError,
    exc.TimeoutError,  # No free connection.
)


async def handle_connection_failure(request: Request, error: Exception) -> JSONResponse:
    logger.warning("PostgreSQL is unavailable", extra={"error_type": type(error).__name__})
    return error_response(503, "DEPENDENCY_UNAVAILABLE", "A required dependency is unavailable.")


def build_app(settings: InventorySettings) -> FastAPI:
    engine = create_async_engine(
        settings.database_url.get_secret_value(),
        pool_pre_ping=True,  # Replaces connections that broke while PostgreSQL restarted.
        pool_timeout=5,
        connect_args={"timeout": settings.connect_timeout_seconds, "command_timeout": 5},
    )
    database = InventoryDatabase(engine)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        yield
        await engine.dispose()

    app = create_app(settings, readiness_checks={"postgresql": database.ping}, lifespan=lifespan)
    app.state.inventory = InventoryService(database)
    app.add_exception_handler(InventoryError, handle_inventory_error)
    for failure in CONNECTION_FAILURES:
        app.add_exception_handler(failure, handle_connection_failure)
    app.include_router(router)
    return app
