"""Stores notifications in PostgreSQL."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import asdict
from datetime import datetime

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from notification_service.models import Notification, Record, Status
from notification_service.tables import notifications

TO_SEND = [
    notifications.c[name]
    for name in (
        "id",
        "order_id",
        "customer_id",
        "kind",
        "total_minor",
        "currency",
        "reason",
        "refunded",
        "attempts",
        "tracking_number",
        "correlation_id",
    )
]


class NotificationRepository:
    """Works inside the transaction that its connection belongs to."""

    def __init__(self, connection: AsyncConnection) -> None:
        self.connection = connection

    async def add(self, record: Record) -> bool:
        """Return False if the order already has a notification of this kind."""
        statement = insert(notifications).values(asdict(record)).on_conflict_do_nothing()
        return (await self.connection.execute(statement)).rowcount == 1

    async def find(self, order_id: str, kind: str) -> Record | None:
        statement = select(notifications).where(
            notifications.c.order_id == order_id, notifications.c.kind == kind
        )
        row = (await self.connection.execute(statement)).mappings().first()
        return Record(**row) if row else None

    async def list_for_order(self, order_id: str) -> list[Record]:
        statement = (
            select(notifications)
            .where(notifications.c.order_id == order_id)
            .order_by(notifications.c.created_at)
        )
        return [Record(**row) for row in (await self.connection.execute(statement)).mappings()]

    async def claim(self, now: datetime, claimed_until: datetime, limit: int) -> list[Notification]:
        """Take notifications that are due. If this service stops before recording a result,
        they become due again at `claimed_until`."""
        due = (
            select(notifications.c.id)
            .where(notifications.c.status == "pending", notifications.c.next_attempt_at <= now)
            .order_by(notifications.c.next_attempt_at)
            .limit(limit)
            .with_for_update(skip_locked=True)
            .cte("due")
        )
        rows = await self.connection.execute(
            update(notifications)
            .where(notifications.c.id == due.c.id)
            .values(attempts=notifications.c.attempts + 1, next_attempt_at=claimed_until)
            .returning(*TO_SEND)
        )
        return [Notification(**row) for row in rows.mappings()]

    async def record_attempt(
        self,
        notification_id: str,
        status: Status,
        last_error: str | None,
        next_attempt_at: datetime | None,
        sent_at: datetime | None,
    ) -> None:
        await self.connection.execute(
            update(notifications)
            .where(notifications.c.id == notification_id, notifications.c.status == "pending")
            .values(
                status=status,
                last_error=last_error,
                next_attempt_at=next_attempt_at,
                sent_at=sent_at,
            )
        )


class NotificationDatabase:
    def __init__(self, engine: AsyncEngine) -> None:
        self.engine = engine

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[NotificationRepository]:
        async with self.engine.begin() as connection:
            yield NotificationRepository(connection)
