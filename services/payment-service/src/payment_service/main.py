"""Connects the parts of the Payment Service."""

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from functools import partial

import httpx2
from fastapi import FastAPI
from syncbridge_common.app import create_app
from syncbridge_common.postgres import open_database, ping, register_connection_handlers

from payment_service.api import handle_payment_error, router
from payment_service.models import PaymentError
from payment_service.repository import PaymentDatabase
from payment_service.sender import WebhookSender
from payment_service.service import PaymentService
from payment_service.settings import PaymentSettings
from payment_service.worker import repeat


def build_app(settings: PaymentSettings) -> FastAPI:
    for name in ("httpx2", "httpcore2"):  # Every attempt is already logged.
        logging.getLogger(name).setLevel(logging.CRITICAL)
    engine = open_database(
        settings.database_url.get_secret_value(), settings.connect_timeout_seconds
    )
    database = PaymentDatabase(engine)
    service = PaymentService(
        database, settings.payment_delay_seconds, settings.delayed_payment_seconds
    )
    http = httpx2.AsyncClient(timeout=settings.webhook_timeout_seconds)
    sender = WebhookSender(
        database,
        http,
        settings.webhook_url,
        settings.webhook_secret.get_secret_value(),
        settings.webhook_timeout_seconds,
        settings.webhook_retry_delays_seconds,
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        interval = settings.worker_interval_seconds
        # Separate tasks, so that a slow receiver does not delay payments.
        tasks = [
            asyncio.create_task(repeat("Settling payments", service.settle_due, interval)),
            asyncio.create_task(repeat("Sending webhooks", sender.send_due, interval)),
        ]
        yield
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await http.aclose()
        await engine.dispose()

    checks = {"postgresql": partial(ping, engine)}
    app = create_app(settings, readiness_checks=checks, lifespan=lifespan)
    app.state.payments = service
    app.add_exception_handler(PaymentError, handle_payment_error)
    register_connection_handlers(app)
    app.include_router(router)
    return app
