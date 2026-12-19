"""Business data and errors. Nothing here knows about HTTP or MongoDB."""

from dataclasses import dataclass
from datetime import datetime

CURRENCY = "USD"


@dataclass(frozen=True)
class Customer:
    id: str
    email: str
    name: str
    phone: str | None
    address: dict[str, str | None] | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class CustomerOrder:
    """What the Customer Service remembers about a confirmed order."""

    customer_id: str
    order_id: str
    total_minor: int
    currency: str
    confirmed_at: datetime


@dataclass(frozen=True)
class OrderSummary:
    customer_id: str
    order_count: int
    total_spent_minor: int
    currency: str
    last_order_at: datetime | None


class CustomerError(Exception):
    """Base of the business errors."""


class CustomerNotFound(CustomerError):
    pass


class EmailExists(CustomerError):
    pass


class OrderConflict(CustomerError):
    """The order was already saved with different content."""
