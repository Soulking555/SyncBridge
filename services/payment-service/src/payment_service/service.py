"""Business rules for simulated payments."""

import uuid
from contextlib import AbstractAsyncContextManager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

from payment_service.models import (
    DeliveryStatus,
    IdempotencyConflict,
    NewPayment,
    NotRefundable,
    Payment,
    PaymentNotFound,
)

DECLINED = "tok_declined"
DELAYED = "tok_delayed"
DUPLICATE_WEBHOOK = "tok_duplicate_webhook"
NO_WEBHOOK = "tok_no_webhook"
SUCCESSFUL = {"tok_success", DELAYED, DUPLICATE_WEBHOOK, NO_WEBHOOK}
BATCH_SIZE = 100


class Repository(Protocol):
    async def add(self, payment: Payment) -> bool: ...
    async def get(self, payment_id: str, lock: bool = False) -> Payment | None: ...
    async def find_by_order(self, order_id: str) -> Payment | None: ...
    async def save(self, payment: Payment) -> None: ...
    async def lock_due(self, now: datetime, limit: int) -> list[Payment]: ...
    async def add_webhook(
        self,
        event_id: str,
        payment_id: str,
        event_type: str,
        payload: dict[str, Any],
        status: DeliveryStatus,
        now: datetime,
    ) -> None: ...


class Database(Protocol):
    def transaction(self) -> AbstractAsyncContextManager[Repository]: ...


def get_failure_code(payment_token: str) -> str | None:
    """An unknown token is declined, as a real gateway would, so that its order is cancelled
    rather than left waiting."""
    if payment_token in SUCCESSFUL:
        return None
    return "card_declined" if payment_token == DECLINED else "invalid_token"


class PaymentService:
    def __init__(self, database: Database, delay_seconds: float, long_delay_seconds: float) -> None:
        self.database = database
        self.delay = timedelta(seconds=delay_seconds)
        self.long_delay = timedelta(seconds=long_delay_seconds)

    async def start(self, request: NewPayment, correlation_id: str) -> Payment:
        """Start one payment per order. Repeating the call returns it as it is now."""
        now = datetime.now(UTC)
        payment = Payment(
            id=str(uuid.uuid4()),
            order_id=request.order_id,
            amount_minor=request.amount_minor,
            currency=request.currency,
            payment_token=request.payment_token,
            status="pending",
            failure_code=None,
            settle_after=now
            + (self.long_delay if request.payment_token == DELAYED else self.delay),
            correlation_id=correlation_id,
            created_at=now,
            updated_at=now,
            refunded_at=None,
        )
        async with self.database.transaction() as repository:
            if await repository.add(payment):
                return payment
            saved = await repository.find_by_order(request.order_id)
        if saved is None:
            raise PaymentNotFound
        same = NewPayment(saved.order_id, saved.amount_minor, saved.currency, saved.payment_token)
        if same != request:
            raise IdempotencyConflict
        return saved

    async def get(self, payment_id: str) -> Payment:
        async with self.database.transaction() as repository:
            payment = await repository.get(payment_id)
        if payment is None:
            raise PaymentNotFound
        return payment

    async def find_by_order(self, order_id: str) -> Payment | None:
        async with self.database.transaction() as repository:
            return await repository.find_by_order(order_id)

    async def refund(self, payment_id: str) -> Payment:
        """Refund in full. Repeating the call returns the first refund."""
        async with self.database.transaction() as repository:
            payment = await repository.get(payment_id, lock=True)
            if payment is None:
                raise PaymentNotFound
            if payment.status == "refunded":
                return payment
            if payment.status != "succeeded":
                raise NotRefundable
            now = datetime.now(UTC)
            refunded = replace(payment, status="refunded", refunded_at=now, updated_at=now)
            await repository.save(refunded)
            return refunded

    async def settle_due(self) -> None:
        """Decide the payments whose time has come."""
        async with self.database.transaction() as repository:
            now = datetime.now(UTC)
            for payment in await repository.lock_due(now, BATCH_SIZE):
                await self._settle(repository, payment, now)

    async def _settle(self, repository: Repository, payment: Payment, now: datetime) -> None:
        """The result and its webhook are saved in one transaction, so neither can exist
        without the other."""
        code = get_failure_code(payment.payment_token)
        status = "failed" if code else "succeeded"
        await repository.save(replace(payment, status=status, failure_code=code, updated_at=now))
        event_id, event_type = str(uuid.uuid4()), f"payment.{status}"
        payload = {
            "event_id": event_id,
            "event_type": event_type,
            "occurred_at": now.isoformat(),
            "correlation_id": payment.correlation_id,
            "data": {
                "payment_id": payment.id,
                "order_id": payment.order_id,
                "amount_minor": payment.amount_minor,
                "currency": payment.currency,
                "failure_code": code,
            },
        }
        delivery = "suppressed" if payment.payment_token == NO_WEBHOOK else "pending"
        await repository.add_webhook(event_id, payment.id, event_type, payload, delivery, now)
