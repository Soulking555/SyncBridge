"""Records messages that were given up, so that an operator can see and retry them."""

import json
import logging
import uuid
from datetime import UTC, datetime
from typing import Any

from integration_engine.models import FailedMessage
from integration_engine.service import Database, fail, is_active

logger = logging.getLogger(__name__)


def read_id(data: Any, name: str) -> str | None:
    try:
        return str(uuid.UUID(data[name]))
    except KeyError, TypeError, ValueError, AttributeError:
        return None


def read_ids(body: str) -> tuple[str | None, str | None]:
    """The event's and the order's ID, as far as the message can be read."""
    try:
        event = json.loads(body)
    except ValueError:
        return None, None
    data = event.get("data") if isinstance(event, dict) else None
    return read_id(event, "event_id"), read_id(data, "order_id")


class FailureRecorder:
    def __init__(self, database: Database) -> None:
        self.database = database

    async def record(self, message: FailedMessage) -> None:
        """Store the message and stop its order, in one transaction. So an order whose step
        failed always has a message with which it can be tried again."""
        event_id, order_id = read_ids(message.body)
        now = datetime.now(UTC)
        async with self.database.transaction() as repository:
            workflow = await repository.lock(order_id) if order_id else None
            is_new = await repository.add_failed_message(
                message, event_id, workflow.id if workflow else None, now
            )
            can_stop = workflow and (is_active(workflow) or workflow.status == "compensating")
            if is_new and message.stop_reason and can_stop:
                await repository.change(workflow.id, now, **fail(workflow, message.stop_reason))
        if is_new:
            logger.error(
                "Failed message recorded",
                extra={
                    "failed_message_id": message.id,
                    "event_id": event_id,
                    "order_id": order_id,
                    "source_queue": message.source_queue,
                    "attempts": message.attempts,
                    "reason": message.error,
                },
            )
