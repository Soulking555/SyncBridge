"""Connects the parts of the Order Service."""

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx2
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pymongo import AsyncMongoClient
from pymongo.errors import ConnectionFailure
from syncbridge_common.app import create_app
from syncbridge_common.errors import error_response
from syncbridge_common.rabbitmq import RabbitPublisher

from order_service.api import handle_order_error, router
from order_service.lookups import Cache, ServiceLookups
from order_service.models import OrderError
from order_service.relay import OutboxRelay
from order_service.repository import OrderRepository
from order_service.service import OrderService
from order_service.settings import OrderSettings

logger = logging.getLogger(__name__)


async def handle_connection_failure(request: Request, error: ConnectionFailure) -> JSONResponse:
    logger.warning("MongoDB is unavailable", extra={"error_type": type(error).__name__})
    return error_response(503, "DEPENDENCY_UNAVAILABLE", "A required dependency is unavailable.")


def build_app(
    settings: OrderSettings, transport: httpx2.AsyncBaseTransport | None = None
) -> FastAPI:
    """Tests pass a transport that stands in for the other services."""
    # These libraries can log whole documents, or addresses that contain a password.
    for name in ("pymongo", "aio_pika", "aiormq", "httpx2", "httpcore2"):
        logging.getLogger(name).setLevel(logging.CRITICAL)
    mongo = AsyncMongoClient(
        settings.mongo_url.get_secret_value(),
        tz_aware=True,
        serverSelectionTimeoutMS=settings.mongo_timeout_ms,
        connectTimeoutMS=settings.mongo_timeout_ms,
        socketTimeoutMS=5000,
    )
    repository = OrderRepository(mongo.get_default_database())
    http = httpx2.AsyncClient(
        headers={"X-API-Key": settings.service_api_key.get_secret_value()},
        timeout=settings.lookup_timeout_seconds,
        transport=transport,
    )
    cache = Cache(settings.redis_url.get_secret_value(), settings.cache_seconds)
    lookups = ServiceLookups(
        cache, http, settings.customer_service_url, settings.inventory_service_url
    )
    publisher = RabbitPublisher(settings.rabbitmq_url.get_secret_value())
    relay = OutboxRelay(repository, publisher, settings.relay_interval_seconds)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        await repository.create_indexes()
        task = asyncio.create_task(relay.run())
        yield
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
        await publisher.close()
        await cache.close()
        await http.aclose()
        await mongo.close()

    # RabbitMQ and Redis are not listed, because orders are still accepted without them.
    app = create_app(settings, readiness_checks={"mongodb": repository.ping}, lifespan=lifespan)
    app.state.orders = OrderService(repository, lookups, on_order_saved=relay.wake.set)
    app.add_exception_handler(OrderError, handle_order_error)
    app.add_exception_handler(ConnectionFailure, handle_connection_failure)
    app.include_router(router)
    return app
