"""Business data and errors. Nothing here knows about HTTP, PostgreSQL or RabbitMQ."""

from dataclasses import dataclass
from typing import Literal

Status = Literal[
    "in_progress", "awaiting_payment", "compensating", "completed", "cancelled", "failed"
]
Step = Literal[
    "payment_requested",
    "payment_settled",
    "order_marked_paid",
    "stock_deducted",
    "order_confirmed",
    "customer_synced",
]
StepStatus = Literal["pending", "succeeded", "failed"]


@dataclass(frozen=True)
class Workflow:
    id: str
    order_id: str
    customer_id: str
    status: Status


@dataclass(frozen=True)
class NewPayment:
    order_id: str
    amount_minor: int
    currency: str
    payment_token: str


@dataclass(frozen=True)
class OrderDetails:
    """The parts of an order that the Engine needs. Names and emails are left out."""

    order_id: str
    items: dict[str, int]
    """SKU to quantity."""
    total_minor: int
    currency: str
    updated_at: str


class EngineError(Exception):
    """Base of the expected errors. Their text is safe to store and log."""


class InsufficientStock(EngineError):
    pass


class ServiceCallFailed(EngineError):
    """Another service did not answer, or refused."""


class CannotProcess(EngineError):
    """The message cannot be used now. It must be kept for later."""
