"""Business data and errors. Nothing here knows about HTTP, MongoDB, RabbitMQ or Redis."""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal

CURRENCY = "INR"
MAX_TOTAL = 10**12
"""The Customer Service accepts no larger amount."""

Status = Literal["pending", "paid", "confirmed", "cancelled"]

ALLOWED_FROM: dict[Status, list[Status]] = {
    "paid": ["pending"],
    "confirmed": ["paid"],
    "cancelled": ["pending", "paid"],
}
"""New status to the statuses it may follow."""


@dataclass(frozen=True)
class NewOrder:
    """What a client asks for. It has no prices, because the client does not decide them."""

    customer_id: str
    items: dict[str, int]
    """SKU to quantity."""
    payment_token: str


@dataclass(frozen=True)
class Customer:
    id: str
    name: str
    email: str


@dataclass(frozen=True)
class Product:
    sku: str
    name: str
    unit_price_minor: int
    is_active: bool


@dataclass(frozen=True)
class OrderItem:
    sku: str
    name: str
    quantity: int
    unit_price_minor: int
    line_total_minor: int


@dataclass(frozen=True)
class Order:
    """Customer and product details are copies: they show what was true when it was placed."""

    id: str
    customer: Customer
    items: list[OrderItem]
    total_minor: int
    currency: str
    status: Status
    cancellation_reason: str | None
    created_at: datetime
    updated_at: datetime


class OrderError(Exception):
    """Base of the business errors."""


class OrderNotFound(OrderError):
    pass


class CustomerNotFound(OrderError):
    pass


class ProductUnavailable(OrderError):
    def __init__(self, skus: list[str]) -> None:
        super().__init__()
        self.skus = skus


class InvalidTotal(OrderError):
    pass


class IdempotencyConflict(OrderError):
    """The key was already used for a different order."""


class InvalidTransition(OrderError):
    pass


class LookupUnavailable(OrderError):
    """Another service did not answer, and nothing was cached."""
