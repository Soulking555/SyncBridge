"""Sends the stored notifications, and tries again when that fails."""

import asyncio
import logging
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

from syncbridge_common.context import correlation_id_var

from notification_service.email import compose
from notification_service.models import CannotSend, Notification, TryLater
from notification_service.outside import CustomerDirectory, MailServer

BATCH_SIZE = 20

logger = logging.getLogger(__name__)


class NotificationSender:
    def __init__(
        self,
        database: Any,
        customers: CustomerDirectory,
        mail: MailServer,
        sender_address: str,
        timeout_seconds: float,
        retry_delays_seconds: Sequence[float],
    ) -> None:
        self.database = database
        self.customers = customers
        self.mail = mail
        self.sender_address = sender_address
        self.timeout_seconds = timeout_seconds
        self.retry_delays_seconds = retry_delays_seconds

    async def send_due(self) -> None:
        """No transaction is open while sending, so a slow mail server holds no locks."""
        now = datetime.now(UTC)
        # Long enough for a lookup and a send, so an email still being sent is not taken again.
        claimed_until = now + timedelta(seconds=2 * self.timeout_seconds + 5)
        async with self.database.transaction() as repository:
            due = await repository.claim(now, claimed_until, BATCH_SIZE)
        await asyncio.gather(*(self._deliver(notification) for notification in due))

    async def _deliver(self, notification: Notification) -> None:
        correlation_id_var.set(notification.correlation_id)  # Only for this task.
        error: str | None = None
        status, next_attempt_at = "sent", None
        try:
            async with asyncio.timeout(2 * self.timeout_seconds):
                recipient = await self.customers.find(notification.customer_id)
                message = compose(
                    notification, recipient.name, recipient.email, self.sender_address
                )
                await self.mail.send(message)
        except CannotSend as failure:
            error, status = str(failure), "exhausted"
        except (TryLater, TimeoutError) as failure:
            error = str(failure) or "No answer in time"
            status = "exhausted"
            if notification.attempts <= len(self.retry_delays_seconds):
                delay = self.retry_delays_seconds[notification.attempts - 1]
                status = "pending"
                next_attempt_at = datetime.now(UTC) + timedelta(seconds=delay)

        now = datetime.now(UTC)
        async with self.database.transaction() as repository:
            await repository.record_attempt(
                notification.id,
                status,
                error,
                next_attempt_at,
                now if status == "sent" else None,
            )
        logger.log(
            logging.INFO if status == "sent" else logging.WARNING,
            "Email sent" if status == "sent" else "Email not sent",
            extra={
                "notification_id": notification.id,
                "order_id": notification.order_id,
                "kind": notification.kind,
                "attempt": notification.attempts,
                "delivery_status": status,
                "result": error,
            },
        )
