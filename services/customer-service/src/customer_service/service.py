"""Business rules for customers."""

import uuid
from datetime import UTC, datetime
from typing import Any, Protocol

from customer_service.models import (
    CURRENCY,
    Customer,
    CustomerNotFound,
    CustomerOrder,
    OrderConflict,
    OrderSummary,
)

Position = tuple[datetime, str]
"""Creation time and ID of the last customer on a page."""


class Repository(Protocol):
    async def add(self, customer: Customer) -> None: ...
    async def get(self, customer_id: str) -> Customer | None: ...
    async def update(self, customer_id: str, changes: dict[str, Any]) -> Customer | None: ...
    async def list(self, limit: int, after: Position | None) -> list[Customer]: ...
    async def add_order(self, order: CustomerOrder) -> bool: ...
    async def get_order(self, customer_id: str, order_id: str) -> CustomerOrder: ...
    async def summarize(self, customer_id: str) -> tuple[int, int, datetime | None]: ...


def to_stored_precision(moment: datetime) -> datetime:
    """UTC in whole milliseconds, which is all MongoDB keeps. Otherwise a saved value would
    differ from the one it came from."""
    moment = moment.astimezone(UTC)
    return moment.replace(microsecond=moment.microsecond // 1000 * 1000)


class CustomerService:
    def __init__(self, repository: Repository) -> None:
        self.repository = repository

    async def create(
        self, email: str, name: str, phone: str | None, address: dict[str, str | None] | None
    ) -> Customer:
        now = to_stored_precision(datetime.now(UTC))
        customer = Customer(str(uuid.uuid4()), email.lower(), name, phone, address, now, now)
        await self.repository.add(customer)
        return customer

    async def get(self, customer_id: str) -> Customer:
        customer = await self.repository.get(customer_id)
        if customer is None:
            raise CustomerNotFound
        return customer

    async def update(self, customer_id: str, changes: dict[str, Any]) -> Customer:
        changes = changes | {"updated_at": to_stored_precision(datetime.now(UTC))}
        if "email" in changes:
            changes["email"] = changes["email"].lower()
        customer = await self.repository.update(customer_id, changes)
        if customer is None:
            raise CustomerNotFound
        return customer

    async def list(
        self, limit: int, after: Position | None
    ) -> tuple[list[Customer], Position | None]:
        # One extra customer shows whether another page exists.
        customers = await self.repository.list(limit + 1, after)
        page = customers[:limit]
        has_more = len(customers) > limit
        return page, (page[-1].created_at, page[-1].id) if has_more else None

    async def save_order(self, order: CustomerOrder) -> CustomerOrder:
        """Save an order once. Repeating the same call returns the saved order."""
        await self.get(order.customer_id)
        order = CustomerOrder(
            order.customer_id,
            order.order_id,
            order.total_minor,
            order.currency,
            to_stored_precision(order.confirmed_at),
        )
        if not await self.repository.add_order(order):
            if await self.repository.get_order(order.customer_id, order.order_id) != order:
                raise OrderConflict
        return order

    async def summarize_orders(self, customer_id: str) -> OrderSummary:
        await self.get(customer_id)
        count, total, last_order_at = await self.repository.summarize(customer_id)
        return OrderSummary(customer_id, count, total, CURRENCY, last_order_at)
