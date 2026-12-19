"""Connects the parts of the Customer Service."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pymongo import AsyncMongoClient
from pymongo.errors import ConnectionFailure
from syncbridge_common.app import create_app
from syncbridge_common.errors import error_response

from customer_service.api import handle_customer_error, router
from customer_service.models import CustomerError
from customer_service.repository import CustomerRepository
from customer_service.service import CustomerService
from customer_service.settings import CustomerSettings

logger = logging.getLogger(__name__)


async def handle_connection_failure(request: Request, error: ConnectionFailure) -> JSONResponse:
    logger.warning("MongoDB is unavailable", extra={"error_type": type(error).__name__})
    return error_response(503, "DEPENDENCY_UNAVAILABLE", "A required dependency is unavailable.")


def build_app(settings: CustomerSettings) -> FastAPI:
    # At DEBUG level the driver logs whole documents, which contain personal data.
    logging.getLogger("pymongo").setLevel(logging.WARNING)
    client = AsyncMongoClient(
        settings.mongo_url.get_secret_value(),
        tz_aware=True,
        serverSelectionTimeoutMS=settings.mongo_timeout_ms,
        connectTimeoutMS=settings.mongo_timeout_ms,
        socketTimeoutMS=5000,
    )
    repository = CustomerRepository(client.get_default_database())

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        await repository.create_indexes()
        yield
        await client.close()

    app = create_app(settings, readiness_checks={"mongodb": repository.ping}, lifespan=lifespan)
    app.state.customers = CustomerService(repository)
    app.add_exception_handler(CustomerError, handle_customer_error)
    app.add_exception_handler(ConnectionFailure, handle_connection_failure)
    app.include_router(router)
    return app
