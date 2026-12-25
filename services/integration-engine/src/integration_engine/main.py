"""Connects the parts of the Engine API."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from functools import partial

import httpx2
from fastapi import FastAPI
from syncbridge_common.app import create_app
from syncbridge_common.postgres import open_database, ping, register_connection_handlers
from syncbridge_common.rabbitmq import RabbitPublisher

from integration_engine import operator_api
from integration_engine.api import router
from integration_engine.clients import ServiceClients
from integration_engine.inbox import WebhookInbox
from integration_engine.operations import Operations
from integration_engine.operator_api import OperatorAccess
from integration_engine.repository import EngineDatabase
from integration_engine.sessions import Operator, Sessions, SignInLimiter
from integration_engine.settings import ApiSettings
from integration_engine.topology import declare_queues


def quieten_libraries() -> None:
    """They can log addresses that contain a password, and every call is already logged."""
    for name in ("aio_pika", "aiormq", "httpx2", "httpcore2"):
        logging.getLogger(name).setLevel(logging.CRITICAL)


def build_app(settings: ApiSettings, transport: httpx2.AsyncBaseTransport | None = None) -> FastAPI:
    """`transport` replaces the network in tests."""
    quieten_libraries()
    engine = open_database(
        settings.database_url.get_secret_value(), settings.connect_timeout_seconds
    )
    publisher = RabbitPublisher(settings.rabbitmq_url.get_secret_value(), declare_queues)
    http = httpx2.AsyncClient(
        headers={"X-API-Key": settings.service_api_key.get_secret_value()},
        timeout=settings.call_timeout_seconds,
        transport=transport,
    )
    services = ServiceClients(
        http,
        order=settings.order_service_url,
        customer=settings.customer_service_url,
        payment=settings.payment_service_url,
        inventory=settings.inventory_service_url,
        notification=settings.notification_service_url,
        shipping=settings.shipping_service_url,
    )
    limiter = SignInLimiter(
        settings.redis_url.get_secret_value(),
        settings.sign_in_attempts,
        settings.sign_in_block_seconds,
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        yield
        await http.aclose()
        await limiter.close()
        await publisher.close()
        await engine.dispose()

    checks = {"postgresql": partial(ping, engine), "rabbitmq": publisher.ping}
    app = create_app(settings, readiness_checks=checks, lifespan=lifespan)
    app.state.inbox = WebhookInbox(EngineDatabase(engine), publisher)
    app.state.webhook_secret = settings.webhook_secret.get_secret_value()
    app.state.operations = Operations(
        EngineDatabase(engine), publisher, services, partial(ping, engine)
    )
    app.state.operator_access = OperatorAccess(
        Operator(settings.operator_username, settings.operator_password.get_secret_value()),
        Sessions(settings.session_secret.get_secret_value(), settings.session_minutes),
        limiter,
        settings.secure_cookies,
    )
    register_connection_handlers(app)
    app.include_router(router)
    app.include_router(operator_api.sign_in)
    app.include_router(operator_api.router)
    return app
