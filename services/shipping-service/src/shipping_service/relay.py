"""Publishes the events that were saved with each change, in the order they happened."""

import logging
from datetime import UTC, datetime
from typing import Any

from syncbridge_common.context import correlation_id_var

BATCH_SIZE = 50

logger = logging.getLogger(__name__)


class EventRelay:
    """An event is marked after it is published. A crash between the two sends it again, so
    receivers must ignore duplicates. The other way round, the event would be lost."""

    def __init__(self, database: Any, publisher: Any) -> None:
        self.database = database
        self.publisher = publisher

    async def publish_waiting(self) -> None:
        # The rows stay locked while publishing, so another copy cannot send them too.
        async with self.database.transaction() as repository:
            for event_id, event in await repository.lock_unpublished(BATCH_SIZE):
                correlation_id_var.set(str(event.correlation_id))
                await self.publisher.publish(event)
                await repository.mark_published(event_id, datetime.now(UTC))
                logger.info(
                    "Event published",
                    extra={
                        "event_id": event_id,
                        "event_type": event.event_type,
                        "order_id": event.data["order_id"],
                    },
                )
