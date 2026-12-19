"""Business data and errors. Nothing here knows about HTTP or PostgreSQL."""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal

CURRENCY = "INR"
MAX_STOCK = 1_000_000_000
"""Keeps stock well inside what the database column can hold."""

Reason = Literal["initial", "restock", "correction", "order"]


@dataclass(frozen=True)
class Product:
    sku: str
    name: str
    unit_price_minor: int
    currency: str
    is_active: bool
    on_hand: int
    reorder_level: int
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class Movement:
    """One change to the stock of a product. Movements are never edited or removed."""

    id: str
    sku: str
    quantity_delta: int
    reason: Reason
    reference: str
    created_at: datetime


@dataclass(frozen=True)
class Shortage:
    sku: str
    requested: int
    available: int


@dataclass(frozen=True)
class Deduction:
    """The permanent result of taking an order's items from stock."""

    order_id: str
    items: dict[str, int]
    """SKU to quantity."""
    status: Literal["applied", "rejected"]
    shortages: list[Shortage]
    created_at: datetime


class InventoryError(Exception):
    """Base of the business errors."""


class ProductNotFound(InventoryError):
    pass


class DeductionNotFound(InventoryError):
    pass


class SkuExists(InventoryError):
    pass


class IdempotencyConflict(InventoryError):
    """The key was already used for a different request."""


class StockLimitExceeded(InventoryError):
    pass


class InsufficientStock(InventoryError):
    def __init__(self, shortages: list[Shortage]) -> None:
        super().__init__()
        self.shortages = shortages
