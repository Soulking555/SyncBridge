"""What operators can see and do: lists, health, summary, retries and demo orders."""

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

from integration_engine.clients import ServiceClients
from integration_engine.repository import EngineDatabase
from integration_engine.topology import QUEUES

HEALTH_TIMEOUT_SECONDS = 2
DEMO_CHOICES = 100
STATUSES = ("in_progress", "awaiting_payment", "compensating", "completed", "cancelled", "failed")
FINISHED = ("completed", "cancelled", "failed")
PAYMENT_TOKENS = [
    {"token": "tok_success", "description": "The payment succeeds"},
    {"token": "tok_declined", "description": "The payment is declined, so the order is cancelled"},
    {"token": "tok_delayed", "description": "The payment succeeds after a delay"},
    {"token": "tok_duplicate_webhook", "description": "The result is sent twice"},
    {"token": "tok_no_webhook", "description": "No result is sent; the Engine asks for it later"},
]
WORKER_QUEUE = "integration.order-created"
"""The worker is up if it is listening to this queue."""

logger = logging.getLogger(__name__)


class NotFound(Exception):
    pass


class CannotRetry(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(code)
        self.code, self.message = code, message


class Publisher(Protocol):
    async def send_to_queue(self, queue: str, body: bytes, message_id: str) -> None: ...
    async def count_consumers(self, queue: str) -> int: ...
    async def ping(self) -> None: ...


def read_event(body: str) -> tuple[str | None, str | None]:
    """The event's type and its order's ID, as far as the message can be read."""
    try:
        event = json.loads(body)
    except ValueError:
        return None, None
    if not isinstance(event, dict):
        return None, None
    event_type = event.get("event_type")
    data = event.get("data")
    order_id = data.get("order_id") if isinstance(data, dict) else None
    return (
        event_type if isinstance(event_type, str) else None,
        order_id if isinstance(order_id, str) else None,
    )


def queue_for(source_queue: str, event_type: str | None) -> str | None:
    """Where a message goes back to. Messages set aside before M7 did not record their queue,
    but their event type says which queue receives it."""
    if source_queue in QUEUES:
        return source_queue
    return next((queue for queue, types in QUEUES.items() if event_type in types), None)


def describe_failure(row: dict[str, Any]) -> dict[str, Any]:
    """The message without its body, which can hold a payment token."""
    event_type, order_id = read_event(row["body"])
    is_open = row["status"] == "open"
    return {
        "id": row["id"],
        "event_id": row["event_id"],
        "workflow_id": row["workflow_id"],
        "order_id": row["order_id"] or order_id,
        "event_type": event_type,
        "source_queue": row["source_queue"],
        "error": row["error"],
        "attempts": row["attempts"],
        "status": row["status"],
        "failed_at": row["failed_at"],
        "retried_at": row["retried_at"],
        "retried_by": row["retried_by"],
        "can_retry": is_open and queue_for(row["source_queue"], event_type) is not None,
    }


async def is_up(check: Callable[[], Awaitable[Any]]) -> bool:
    try:
        async with asyncio.timeout(HEALTH_TIMEOUT_SECONDS):
            return (await check()) is not False
    except Exception as error:
        logger.info("Health check failed", extra={"error_type": type(error).__name__})
        return False


class Operations:
    def __init__(
        self,
        database: EngineDatabase,
        publisher: Publisher,
        services: ServiceClients,
        ping_database: Callable[[], Awaitable[None]],
    ) -> None:
        self.database = database
        self.publisher = publisher
        self.services = services
        self.ping_database = ping_database

    # Workflows

    async def list_workflows(self, limit: int, **filters: Any) -> list[dict[str, Any]]:
        async with self.database.operator_transaction() as repository:
            return await repository.list_workflows(limit, **filters)

    async def get_workflow(self, workflow_id: str) -> dict[str, Any]:
        async with self.database.operator_transaction() as repository:
            workflow = await repository.get_workflow(workflow_id)
            if workflow is None:
                raise NotFound
            failures = await repository.list_failed_messages(100, workflow_id=workflow_id)
            return workflow | {
                "steps": await repository.list_steps(workflow_id),
                "activity": await repository.list_activity(workflow_id),
                "failed_messages": [describe_failure(row) for row in failures],
            }

    async def find_shipment(self, workflow_id: str) -> dict[str, Any] | None:
        async with self.database.operator_transaction() as repository:
            workflow = await repository.get_workflow(workflow_id)
        if workflow is None:
            raise NotFound
        shipment = await self.services.find_shipment(str(workflow["order_id"]))
        return shipment.model_dump() if shipment else None

    async def summarize(self, window: timedelta) -> dict[str, Any]:
        since = datetime.now(UTC) - window
        async with self.database.operator_transaction() as repository:
            counts, average_ms = await repository.count_by_status(since)
            open_messages, needs_review = await repository.count_problems()
        by_status = {status: counts.get(status, 0) for status in STATUSES}
        finished = sum(by_status[status] for status in FINISHED)
        return {
            "total": sum(by_status.values()),
            "by_status": by_status,
            "success_rate": by_status["completed"] / finished if finished else None,
            "average_duration_ms": None if average_ms is None else round(average_ms),
            "open_failed_messages": open_messages,
            "needs_manual_review": needs_review,
        }

    async def check_services(self) -> list[dict[str, str]]:
        async def worker_listens() -> bool:
            return await self.publisher.count_consumers(WORKER_QUEUE) > 0

        checks: dict[str, Callable[[], Awaitable[Any]]] = {
            name: (lambda name=name: self.services.is_ready(name))
            for name in self.services.health_urls
        }
        checks |= {
            "engine-worker": worker_listens,
            "postgresql": self.ping_database,
            "rabbitmq": self.publisher.ping,
        }
        results = await asyncio.gather(*(is_up(check) for check in checks.values()))
        return [
            {"name": name, "status": "up" if result else "down"}
            for name, result in zip(checks, results, strict=True)
        ]

    # Failed messages

    async def list_failed_messages(self, limit: int, **filters: Any) -> list[dict[str, Any]]:
        async with self.database.operator_transaction() as repository:
            rows = await repository.list_failed_messages(limit, **filters)
        return [describe_failure(row) for row in rows]

    async def retry(self, message_id: str, operator: str) -> dict[str, Any]:
        """Return the message to its queue, once. Its order goes back to the state it failed
        from in the same transaction. That transaction keeps the order locked until it ends, so
        the worker cannot read the message's order while it still shows as failed."""
        async with self.database.operator_transaction() as repository:
            row = await repository.lock_failed_message(message_id)
            if row is None:
                raise NotFound
            if row["status"] != "open":
                raise CannotRetry("ALREADY_RETRIED", "This message was already retried.")
            queue = queue_for(row["source_queue"], read_event(row["body"])[0])
            if queue is None:
                raise CannotRetry(
                    "CANNOT_RETRY", "The message cannot be read, so its queue is unknown."
                )
            now = datetime.now(UTC)
            if row["workflow_id"]:
                await repository.resume_workflow(row["workflow_id"], now)
            await repository.mark_retried(message_id, operator, now)
            # Last, so that a failure here undoes both changes. If the commit fails after it,
            # the message is open again and the copy is a harmless duplicate (ADR-005).
            await self.publisher.send_to_queue(
                queue, row["body"].encode(), row["event_id"] or message_id
            )
        logger.info(
            "Failed message retried",
            extra={"failed_message_id": message_id, "workflow_id": row["workflow_id"]},
        )
        retried = {"status": "retried", "retried_at": now, "retried_by": operator}
        return describe_failure(row | retried)

    # Demo

    async def demo_options(self) -> dict[str, Any]:
        customers, products = await asyncio.gather(
            self.services.list_customers(DEMO_CHOICES),
            self.services.list_products(DEMO_CHOICES),
        )
        return {
            # Names only: the form needs no contact details.
            "customers": [{"id": customer.id, "name": customer.name} for customer in customers],
            "products": [
                {
                    "sku": product.sku,
                    "name": product.name,
                    "unit_price_minor": product.unit_price_minor,
                    "currency": product.currency,
                    "on_hand": product.on_hand,
                }
                for product in products
                if product.is_active
            ],
            "payment_tokens": PAYMENT_TOKENS,
        }

    async def place_demo_order(self, order: dict[str, Any], key: str) -> dict[str, Any]:
        return await self.services.place_order(order, key)
