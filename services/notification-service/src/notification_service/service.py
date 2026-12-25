"""Accepts notifications. Sending happens in the background (sender.py)."""

import uuid
from datetime import UTC, datetime
from typing import Any

from notification_service.models import Kind, Record


class NotificationService:
    def __init__(self, database: Any) -> None:
        self.database = database

    async def accept(
        self,
        order_id: str,
        customer_id: str,
        kind: Kind,
        total_minor: int,
        currency: str,
        reason: str | None,
        refunded: bool,
        tracking_number: str | None,
        correlation_id: str,
    ) -> tuple[Record, bool]:
        """Store the notification, to be sent at once. Return it, and whether it is new. Asking
        again for the same order and kind returns the first one and sends nothing more."""
        now = datetime.now(UTC)
        record = Record(
            id=str(uuid.uuid4()),
            order_id=order_id,
            customer_id=customer_id,
            kind=kind,
            total_minor=total_minor,
            currency=currency,
            reason=reason,
            refunded=refunded,
            status="pending",
            attempts=0,
            last_error=None,
            correlation_id=correlation_id,
            created_at=now,
            sent_at=None,
            next_attempt_at=now,
            tracking_number=tracking_number,
        )
        async with self.database.transaction() as repository:
            is_new = await repository.add(record)
            stored = await repository.find(order_id, kind)
        return stored, is_new

    async def list_for_order(self, order_id: str) -> list[Record]:
        async with self.database.transaction() as repository:
            return await repository.list_for_order(order_id)
