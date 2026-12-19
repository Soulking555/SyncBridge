"""Business rules for orders."""

import asyncio
import hashlib
import json
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Protocol

from syncbridge_common.events import Event

from order_service.models import (
    ALLOWED_FROM,
    CURRENCY,
    MAX_TOTAL,
    Customer,
    CustomerNotFound,
    IdempotencyConflict,
    InvalidTotal,
    InvalidTransition,
    NewOrder,
    Order,
    OrderItem,
    OrderNotFound,
    Product,
    ProductUnavailable,
    Status,
)

SOURCE = "order-service"
Position = tuple[datetime, str]
"""Creation time and ID of the last order on a page."""


class Repository(Protocol):
    async def add(
        self, order: Order, key: str, request_hash: str, payment_token: str, event: Event
    ) -> bool: ...
    async def find_by_key(self, key: str) -> tuple[Order, str] | None: ...
    async def get(self, order_id: str) -> Order | None: ...
    async def list(
        self, limit: int, after: Position | None, status: str | None, customer_id: str | None
    ) -> list[Order]: ...
    async def change_status(
        self,
        order_id: str,
        allowed_from: list[Status],
        status: Status,
        reason: str | None,
        now: datetime,
    ) -> Order | None: ...


class Lookups(Protocol):
    async def get_customer(self, customer_id: str) -> Customer | None: ...
    async def get_products(self, skus: list[str]) -> dict[str, Product]: ...


def get_now() -> datetime:
    """UTC in whole milliseconds, which is all MongoDB keeps."""
    now = datetime.now(UTC)
    return now.replace(microsecond=now.microsecond // 1000 * 1000)


def hash_request(request: NewOrder) -> str:
    """The same for equal requests, whatever the order of their items."""
    content = [request.customer_id, sorted(request.items.items()), request.payment_token]
    return hashlib.sha256(json.dumps(content).encode()).hexdigest()


def price_items(items: dict[str, int], products: dict[str, Product]) -> list[OrderItem]:
    unavailable = [sku for sku in items if sku not in products or not products[sku].is_active]
    if unavailable:
        raise ProductUnavailable(unavailable)
    return [
        OrderItem(
            sku=sku,
            name=products[sku].name,
            quantity=quantity,
            unit_price_minor=products[sku].unit_price_minor,
            line_total_minor=products[sku].unit_price_minor * quantity,
        )
        for sku, quantity in items.items()
    ]


class OrderService:
    def __init__(
        self, repository: Repository, lookups: Lookups, on_order_saved: Callable[[], None]
    ) -> None:
        self.repository = repository
        self.lookups = lookups
        self.on_order_saved = on_order_saved

    async def place(self, request: NewOrder, key: str) -> Order:
        """Save an order once per key. Repeating the call returns the saved order."""
        request_hash = hash_request(request)
        # Checked first, so a repeat still works if a product has since been withdrawn.
        saved = await self._find_saved(key, request_hash)
        if saved:
            return saved

        customer, products = await asyncio.gather(
            self.lookups.get_customer(request.customer_id),
            self.lookups.get_products(list(request.items)),
        )
        if customer is None:
            raise CustomerNotFound
        items = price_items(request.items, products)
        total = sum(item.line_total_minor for item in items)
        if not 0 < total <= MAX_TOTAL:
            raise InvalidTotal

        now = get_now()
        order = Order(
            str(uuid.uuid4()), customer, items, total, CURRENCY, "pending", None, now, now
        )
        event = Event.create(
            "order.created",
            SOURCE,
            {
                "order_id": order.id,
                "customer_id": customer.id,
                "items": [{"sku": item.sku, "quantity": item.quantity} for item in items],
                "total_minor": total,
                "currency": CURRENCY,
                "payment_token": request.payment_token,
            },
        )
        if not await self.repository.add(order, key, request_hash, request.payment_token, event):
            # A simultaneous request with the same key was saved first.
            saved = await self._find_saved(key, request_hash)
            if saved is None:
                raise OrderNotFound
            return saved
        self.on_order_saved()
        return order

    async def _find_saved(self, key: str, request_hash: str) -> Order | None:
        found = await self.repository.find_by_key(key)
        if found is None:
            return None
        order, saved_hash = found
        if saved_hash != request_hash:
            raise IdempotencyConflict
        return order

    async def get(self, order_id: str) -> Order:
        order = await self.repository.get(order_id)
        if order is None:
            raise OrderNotFound
        return order

    async def list(
        self, limit: int, after: Position | None, status: str | None, customer_id: str | None
    ) -> tuple[list[Order], Position | None]:
        # One extra order shows whether another page exists.
        orders = await self.repository.list(limit + 1, after, status, customer_id)
        page = orders[:limit]
        return page, (page[-1].created_at, page[-1].id) if len(orders) > limit else None

    async def change_status(self, order_id: str, status: Status, reason: str | None) -> Order:
        """Setting the current status again succeeds without a change."""
        changed = await self.repository.change_status(
            order_id, ALLOWED_FROM[status], status, reason, get_now()
        )
        if changed:
            return changed
        order = await self.get(order_id)
        if order.status != status:
            raise InvalidTransition
        return order
