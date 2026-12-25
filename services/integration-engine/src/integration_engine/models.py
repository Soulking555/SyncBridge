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
    "shipment_requested",
    # After an order is completed or undone:
    "customer_notified",
    # When the Shipping Service reports that the parcel has moved:
    "shipment_shipped",
    "shipment_delivered",
    # To undo an order:
    "payment_refunded",
    "order_cancelled",
]
StepStatus = Literal["pending", "succeeded", "failed"]


@dataclass(frozen=True)
class Workflow:
    id: str
    order_id: str
    customer_id: str
    status: Status
    correlation_id: str
    payment_id: str | None = None
    outcome_reason: str | None = None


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


@dataclass(frozen=True)
class Notice:
    """Asks the Notification Service to email the customer. IDs and amounts only."""

    order_id: str
    customer_id: str
    kind: Literal["order_confirmed", "order_cancelled", "order_shipped", "order_delivered"]
    total_minor: int
    currency: str
    reason: str | None = None
    refunded: bool = False
    tracking_number: str | None = None


@dataclass(frozen=True)
class PaymentState:
    """What the Payment Service says about an order's payment."""

    payment_id: str
    status: str
    amount_minor: int
    currency: str
    failure_code: str | None


@dataclass(frozen=True)
class FailedMessage:
    """A message that was given up, as it was received."""

    id: str
    body: str
    source_queue: str
    error: str
    attempts: int
    stop_reason: str | None
    """Why its order must stop. None if the message says nothing about the order's progress."""


class EngineError(Exception):
    """Base of the expected errors. Their text is safe to store and log."""


class InsufficientStock(EngineError):
    pass


class ServiceCallFailed(EngineError):
    """Another service refused, and would refuse again."""


class TemporaryFailure(ServiceCallFailed):
    """Another service did not answer, or has a problem that may pass."""


class CannotProcess(EngineError):
    """The message cannot be used now. It must be kept for later."""


class OrderRefused(Exception):
    """The Order Service refused a demo order. Its own error is passed on."""

    def __init__(
        self, status_code: int, code: str, message: str, details: list | None = None
    ) -> None:
        super().__init__(code)
        self.status_code, self.code, self.message = status_code, code, message
        self.details = details if isinstance(details, list) else []
