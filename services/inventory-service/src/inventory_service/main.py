"""Connects the parts of the Inventory Service."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from functools import partial

from fastapi import FastAPI
from syncbridge_common.app import create_app
from syncbridge_common.postgres import open_database, ping, register_connection_handlers

from inventory_service.api import handle_inventory_error, router
from inventory_service.models import InventoryError
from inventory_service.repository import InventoryDatabase
from inventory_service.service import InventoryService
from inventory_service.settings import InventorySettings


def build_app(settings: InventorySettings) -> FastAPI:
    engine = open_database(
        settings.database_url.get_secret_value(), settings.connect_timeout_seconds
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        yield
        await engine.dispose()

    checks = {"postgresql": partial(ping, engine)}
    app = create_app(settings, readiness_checks=checks, lifespan=lifespan)
    app.state.inventory = InventoryService(InventoryDatabase(engine))
    app.add_exception_handler(InventoryError, handle_inventory_error)
    register_connection_handlers(app)
    app.include_router(router)
    return app
