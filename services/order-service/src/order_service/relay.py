"""Publishes the events that were saved with orders."""

import asyncio
import contextlib
import logging
from typing import Protocol

from syncbridge_common.context import correlation_id_var
from syncbridge_common.events import Event

BATCH_SIZE = 100

logger = logging.getLogger(__name__)


class Store(Protocol):
    async def find_unpublished(self, limit: int) -> list[tuple[str, Event]]: ...
    async def mark_published(self, order_id: str, event_id: str) -> None: ...


class Publisher(Protocol):
    async def publish(self, event: Event) -> None:
        """Return only once the broker has safely stored the event."""


class OutboxRelay:
    """An event is marked after it is published. A crash between the two sends it again, so
    receivers must ignore duplicates. The other way round, the event would be lost."""

    def __init__(self, store: Store, publisher: Publisher, interval_seconds: float) -> None:
        self.store = store
        self.publisher = publisher
        self.interval_seconds = interval_seconds
        self.wake = asyncio.Event()

    async def publish_waiting(self) -> int:
        count = 0
        while batch := await self.store.find_unpublished(BATCH_SIZE):
            for order_id, event in batch:
                token = correlation_id_var.set(str(event.correlation_id))
                try:
                    await self.publisher.publish(event)
                    await self.store.mark_published(order_id, str(event.event_id))
                    logger.info(
                        "Event published",
                        extra={
                            "event_id": str(event.event_id),
                            "event_type": event.event_type,
                            "order_id": order_id,
                        },
                    )
                finally:
                    correlation_id_var.reset(token)
                count += 1
        return count

    async def run(self) -> None:
        """Runs until cancelled. A failure leaves events waiting for the next attempt."""
        is_failing = False
        while True:
            self.wake.clear()
            try:
                await self.publish_waiting()
                if is_failing:
                    logger.info("Publishing events works again")
                is_failing = False
            except Exception as error:
                # Logged once per outage, not once per attempt.
                if not is_failing:
                    logger.warning(
                        "Events cannot be published and will wait",
                        extra={"error_type": type(error).__name__},
                    )
                is_failing = True
            with contextlib.suppress(TimeoutError):
                async with asyncio.timeout(self.interval_seconds):
                    await self.wake.wait()
