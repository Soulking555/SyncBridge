"""Business data and errors. Nothing here knows about HTTP or PostgreSQL."""

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

MAX_AMOUNT = 10**12

Status = Literal["pending", "succeeded", "failed", "refunded"]
DeliveryStatus = Literal["pending", "delivered", "exhausted", "suppressed"]


@dataclass(frozen=True)
class NewPayment:
    order_id: str
    amount_minor: int
    currency: str
    payment_token: str


@dataclass(frozen=True)
class Payment:
    id: str
    order_id: str
    amount_minor: int
    currency: str
    payment_token: str
    status: Status
    failure_code: str | None
    settle_after: datetime
    """When the simulator decides the result."""
    correlation_id: str
    created_at: datetime
    updated_at: datetime
    refunded_at: datetime | None


@dataclass(frozen=True)
class Webhook:
    event_id: str
    payment_id: str
    event_type: str
    payload: dict[str, Any]
    attempts: int
    payment_token: str


class PaymentError(Exception):
    """Base of the business errors."""


class PaymentNotFound(PaymentError):
    pass


class IdempotencyConflict(PaymentError):
    """The order already has a different payment."""


class NotRefundable(PaymentError):
    pass
