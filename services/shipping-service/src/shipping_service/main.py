"""Connects the parts of the Shipping Service."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from functools import partial

from fastapi import FastAPI
from syncbridge_common.app import create_app
from syncbridge_common.postgres import open_database, ping, register_connection_handlers
from syncbridge_common.rabbitmq import RabbitPublisher

from shipping_service.api import handle_not_found, router
from shipping_service.models import ShipmentNotFound
from shipping_service.relay import EventRelay
from shipping_service.repository import ShippingDatabase
from shipping_service.service import ShippingService
from shipping_service.settings import ShippingSettings
from shipping_service.worker import repeat


def build_app(settings: ShippingSettings) -> FastAPI:
    engine = open_database(
        settings.database_url.get_secret_value(), settings.connect_timeout_seconds
    )
    database = ShippingDatabase(engine)
    service = ShippingService(
        database,
        {
            "preparing": settings.pack_after_seconds,
            "packed": settings.ship_after_seconds,
            "shipped": settings.deliver_after_seconds,
        },
    )
    publisher = RabbitPublisher(settings.rabbitmq_url.get_secret_value())
    relay = EventRelay(database, publisher)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        interval = settings.worker_interval_seconds
        # Separate tasks, so that a RabbitMQ outage does not stop parcels moving.
        tasks = [
            asyncio.create_task(repeat("Moving parcels", service.move_due, interval)),
            asyncio.create_task(repeat("Publishing events", relay.publish_waiting, interval)),
        ]
        yield
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await publisher.close()
        await engine.dispose()

    # RabbitMQ is not checked: events wait in the database until it answers.
    checks = {"postgresql": partial(ping, engine)}
    app = create_app(settings, readiness_checks=checks, lifespan=lifespan)
    app.state.shipping = service
    app.add_exception_handler(ShipmentNotFound, handle_not_found)
    register_connection_handlers(app)
    app.include_router(router)
    return app
