"""Connects the parts of the Notification Service."""

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from functools import partial

import httpx2
from fastapi import FastAPI
from syncbridge_common.app import create_app
from syncbridge_common.postgres import open_database, ping, register_connection_handlers

from notification_service.api import router
from notification_service.outside import CustomerDirectory, MailServer
from notification_service.repository import NotificationDatabase
from notification_service.sender import NotificationSender
from notification_service.service import NotificationService
from notification_service.settings import NotificationSettings
from notification_service.worker import repeat


def build_app(settings: NotificationSettings) -> FastAPI:
    for name in ("httpx2", "httpcore2"):  # Every attempt is already logged.
        logging.getLogger(name).setLevel(logging.CRITICAL)
    engine = open_database(
        settings.database_url.get_secret_value(), settings.connect_timeout_seconds
    )
    database = NotificationDatabase(engine)
    http = httpx2.AsyncClient(
        headers={"X-API-Key": settings.service_api_key.get_secret_value()},
        timeout=settings.call_timeout_seconds,
    )
    mail = MailServer(
        settings.smtp_host,
        settings.smtp_port,
        settings.smtp_username,
        settings.smtp_password,
        settings.smtp_starttls,
        settings.smtp_timeout_seconds,
    )
    sender = NotificationSender(
        database,
        CustomerDirectory(http, settings.customer_service_url),
        mail,
        settings.mail_from,
        max(settings.call_timeout_seconds, settings.smtp_timeout_seconds),
        settings.retry_delays_seconds,
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        task = asyncio.create_task(
            repeat("Sending emails", sender.send_due, settings.worker_interval_seconds)
        )
        yield
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        await http.aclose()
        await engine.dispose()

    # The mail server is not checked: emails wait in the database until it answers.
    checks = {"postgresql": partial(ping, engine)}
    app = create_app(settings, readiness_checks=checks, lifespan=lifespan)
    app.state.notifications = NotificationService(database)
    register_connection_handlers(app)
    app.include_router(router)
    return app
