"""Stores payments and their webhooks in PostgreSQL."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import asdict
from datetime import datetime
from typing import Any

from sqlalchemy import insert, select, update
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from payment_service.models import DeliveryStatus, Payment, Webhook
from payment_service.tables import payments, webhook_deliveries


class PaymentRepository:
    """Works inside the transaction that its connection belongs to."""

    def __init__(self, connection: AsyncConnection) -> None:
        self.connection = connection

    async def add(self, payment: Payment) -> bool:
        """Return False if the order already has a payment."""
        statement = postgresql_insert(payments).values(asdict(payment)).on_conflict_do_nothing()
        return (await self.connection.execute(statement)).rowcount == 1

    async def get(self, payment_id: str, lock: bool = False) -> Payment | None:
        """With `lock`, nobody else can change the payment until this transaction ends."""
        statement = select(payments).where(payments.c.id == payment_id)
        if lock:
            statement = statement.with_for_update()
        row = (await self.connection.execute(statement)).mappings().first()
        return Payment(**row) if row else None

    async def find_by_order(self, order_id: str) -> Payment | None:
        statement = select(payments).where(payments.c.order_id == order_id)
        row = (await self.connection.execute(statement)).mappings().first()
        return Payment(**row) if row else None

    async def save(self, payment: Payment) -> None:
        await self.connection.execute(
            update(payments)
            .where(payments.c.id == payment.id)
            .values(
                status=payment.status,
                failure_code=payment.failure_code,
                updated_at=payment.updated_at,
                refunded_at=payment.refunded_at,
            )
        )

    async def lock_due(self, now: datetime, limit: int) -> list[Payment]:
        """Payments ready to be decided, skipping any that another copy of the service has."""
        rows = await self.connection.execute(
            select(payments)
            .where(payments.c.status == "pending", payments.c.settle_after <= now)
            .order_by(payments.c.settle_after)
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
        return [Payment(**row) for row in rows.mappings()]

    async def add_webhook(
        self,
        event_id: str,
        payment_id: str,
        event_type: str,
        payload: dict[str, Any],
        status: DeliveryStatus,
        now: datetime,
    ) -> None:
        await self.connection.execute(
            insert(webhook_deliveries).values(
                event_id=event_id,
                payment_id=payment_id,
                event_type=event_type,
                payload=payload,
                status=status,
                next_attempt_at=now if status == "pending" else None,
                created_at=now,
            )
        )

    async def claim_webhooks(
        self, now: datetime, claimed_until: datetime, limit: int
    ) -> list[Webhook]:
        """Take webhooks that are due. If this service stops before recording a result, they
        become due again at `claimed_until`."""
        due = (
            select(webhook_deliveries.c.event_id)
            .where(
                webhook_deliveries.c.status == "pending",
                webhook_deliveries.c.next_attempt_at <= now,
            )
            .order_by(webhook_deliveries.c.next_attempt_at)
            .limit(limit)
            .with_for_update(skip_locked=True)
            .cte("due")
        )
        rows = await self.connection.execute(
            update(webhook_deliveries)
            .where(
                webhook_deliveries.c.event_id == due.c.event_id,
                payments.c.id == webhook_deliveries.c.payment_id,
            )
            .values(attempts=webhook_deliveries.c.attempts + 1, next_attempt_at=claimed_until)
            .returning(
                webhook_deliveries.c.event_id,
                webhook_deliveries.c.payment_id,
                webhook_deliveries.c.event_type,
                webhook_deliveries.c.payload,
                webhook_deliveries.c.attempts,
                payments.c.payment_token,
            )
        )
        return [Webhook(**row) for row in rows.mappings()]

    async def record_attempt(
        self,
        event_id: str,
        status: DeliveryStatus,
        response_code: int | None,
        next_attempt_at: datetime | None,
        delivered_at: datetime | None,
    ) -> None:
        await self.connection.execute(
            update(webhook_deliveries)
            .where(
                webhook_deliveries.c.event_id == event_id,
                webhook_deliveries.c.status == "pending",
            )
            .values(
                status=status,
                last_response_code=response_code,
                next_attempt_at=next_attempt_at,
                delivered_at=delivered_at,
            )
        )


class PaymentDatabase:
    def __init__(self, engine: AsyncEngine) -> None:
        self.engine = engine

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[PaymentRepository]:
        async with self.engine.begin() as connection:
            yield PaymentRepository(connection)
