"""The Engine Worker, which runs the workflow steps: python -m integration_engine.worker"""

import asyncio
import contextlib
import sys
from collections.abc import Callable
from pathlib import Path

import httpx2
from sqlalchemy.ext.asyncio import AsyncEngine
from syncbridge_common.logging import configure_logging
from syncbridge_common.postgres import open_database, ping
from syncbridge_common.rabbitmq import RabbitPublisher
from syncbridge_common.settings import ConfigurationError, load_settings

from integration_engine.clients import ServiceClients
from integration_engine.consumer import EventConsumer
from integration_engine.failures import FailureRecorder
from integration_engine.main import quieten_libraries
from integration_engine.reconciliation import Reconciler
from integration_engine.repository import EngineDatabase
from integration_engine.service import OrderWorkflow
from integration_engine.settings import WorkerSettings
from integration_engine.topology import declare_queues

ALIVE_INTERVAL_SECONDS = 5


async def report_alive(path: Path, consumer: EventConsumer, engine: AsyncEngine) -> None:
    """The worker answers no requests, so Docker looks at the age of this file instead."""
    while True:
        with contextlib.suppress(Exception):
            if consumer.is_connected:
                await ping(engine)
                await asyncio.to_thread(path.touch)
        await asyncio.sleep(ALIVE_INTERVAL_SECONDS)


async def run_worker(
    settings: WorkerSettings,
    transport: httpx2.AsyncBaseTransport | None = None,
    on_connected: Callable[[], None] | None = None,
) -> None:
    """Runs until cancelled. Tests pass a transport that stands in for the other services."""
    configure_logging(settings.service_name, settings.log_level)
    quieten_libraries()
    engine = open_database(
        settings.database_url.get_secret_value(), settings.connect_timeout_seconds
    )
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
    rabbitmq_url = settings.rabbitmq_url.get_secret_value()
    publisher = RabbitPublisher(rabbitmq_url, declare_queues)
    database = EngineDatabase(engine)
    workflow = OrderWorkflow(database, services, publisher)
    reconciler = Reconciler(
        database,
        services,
        publisher,
        settings.reconcile_after_seconds,
        settings.reconcile_every_seconds,
    )
    consumer = EventConsumer(
        rabbitmq_url,
        workflow.handle,
        FailureRecorder(database).record,
        settings.messages_at_once,
        settings.retry_seconds,
        settings.retry_delays_seconds,
        on_connected,
    )
    try:
        async with asyncio.TaskGroup() as tasks:
            tasks.create_task(consumer.run())
            tasks.create_task(reconciler.run())
            if settings.alive_file:
                tasks.create_task(report_alive(Path(settings.alive_file), consumer, engine))
    finally:
        await publisher.close()
        await http.aclose()
        await engine.dispose()


if __name__ == "__main__":
    try:
        worker_settings = load_settings(WorkerSettings)
    except ConfigurationError as error:
        sys.exit(str(error))
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(run_worker(worker_settings))
