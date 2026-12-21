"""Receives payment results, and passes each one on to the worker."""

import logging
from datetime import UTC, datetime
from typing import Any

from syncbridge_common.errors import AppError
from syncbridge_common.events import Event
from syncbridge_common.rabbitmq import PublishError

from integration_engine.schemas import PaymentWebhook
from integration_engine.service import SOURCE, Database, Publisher

logger = logging.getLogger(__name__)


class WebhookInbox:
    def __init__(self, database: Database, publisher: Publisher) -> None:
        self.database = database
        self.publisher = publisher

    async def receive(self, webhook: PaymentWebhook) -> None:
        """Return once the result is stored here and in RabbitMQ. If it could only be stored,
        raise, so that Payment sends it again and it is then passed on."""
        event_id = str(webhook.event_id)
        payload: dict[str, Any] = webhook.model_dump(mode="json")
        async with self.database.transaction() as repository:
            is_published = await repository.add_webhook(
                event_id, webhook.event_type, payload, datetime.now(UTC)
            )
        details = {
            "event_id": event_id,
            "event_type": webhook.event_type,
            "order_id": str(webhook.data.order_id),
        }
        if is_published:
            logger.info("Repeated webhook ignored", extra=details)
            return
        try:
            await self.publisher.publish(Event(source=SOURCE, **payload))
        except PublishError as error:
            logger.warning(
                "Webhook could not be passed on",
                extra=details | {"reason": str(error)},
            )
            raise AppError(
                503, "DEPENDENCY_UNAVAILABLE", "A required dependency is unavailable."
            ) from None
        async with self.database.transaction() as repository:
            await repository.mark_published(event_id, datetime.now(UTC))
        logger.info("Webhook passed on", extra=details)
