"""Business rules for products and stock."""

import uuid
from contextlib import AbstractAsyncContextManager
from datetime import UTC, datetime
from typing import Any, Literal, Protocol

from inventory_service.models import (
    CURRENCY,
    MAX_STOCK,
    Deduction,
    DeductionNotFound,
    IdempotencyConflict,
    InsufficientStock,
    Movement,
    Product,
    ProductNotFound,
    Reason,
    Shortage,
    StockLimitExceeded,
)

MovementPosition = tuple[datetime, str]
"""Time and ID of the last movement on a page."""


class Repository(Protocol):
    """Everything done through one repository is saved together, or not at all."""

    async def add_product(self, product: Product) -> None: ...
    async def get_product(self, sku: str) -> Product | None: ...
    async def find_products(self, skus: list[str]) -> list[Product]: ...
    async def list_products(self, limit: int, after: str | None) -> list[Product]: ...
    async def update_product(self, sku: str, changes: dict[str, Any]) -> bool: ...
    async def lock_stock(self, skus: list[str]) -> dict[str, int]: ...
    async def move_stock(self, movement: Movement) -> None: ...
    async def find_adjustment(self, sku: str, key: str) -> Movement | None: ...
    async def list_movements(
        self, sku: str, limit: int, after: MovementPosition | None
    ) -> list[Movement]: ...
    async def claim_deduction(self, deduction: Deduction) -> bool: ...
    async def reject_deduction(self, order_id: str, shortages: list[Shortage]) -> None: ...
    async def get_deduction(self, order_id: str) -> Deduction | None: ...


class Database(Protocol):
    def transaction(self) -> AbstractAsyncContextManager[Repository]: ...


def new_movement(sku: str, delta: int, reason: Reason, reference: str, now: datetime) -> Movement:
    return Movement(str(uuid.uuid4()), sku, delta, reason, reference, now)


class InventoryService:
    def __init__(self, database: Database) -> None:
        self.database = database

    async def create_product(
        self, sku: str, name: str, unit_price_minor: int, initial_stock: int, reorder_level: int
    ) -> Product:
        now = datetime.now(UTC)
        product = Product(sku, name, unit_price_minor, CURRENCY, True, 0, reorder_level, now, now)
        async with self.database.transaction() as repository:
            await repository.add_product(product)
            if initial_stock:
                movement = new_movement(sku, initial_stock, "initial", "initial", now)
                await repository.move_stock(movement)
            return await self._get_product(repository, sku)

    async def get_product(self, sku: str) -> Product:
        async with self.database.transaction() as repository:
            return await self._get_product(repository, sku)

    async def find_products(self, skus: list[str]) -> list[Product]:
        async with self.database.transaction() as repository:
            return await repository.find_products(skus)

    async def list_products(
        self, limit: int, after: str | None
    ) -> tuple[list[Product], str | None]:
        async with self.database.transaction() as repository:
            # One extra product shows whether another page exists.
            products = await repository.list_products(limit + 1, after)
        page = products[:limit]
        return page, page[-1].sku if len(products) > limit else None

    async def update_product(self, sku: str, changes: dict[str, Any]) -> Product:
        async with self.database.transaction() as repository:
            changes = changes | {"updated_at": datetime.now(UTC)}
            if not await repository.update_product(sku, changes):
                raise ProductNotFound
            return await self._get_product(repository, sku)

    async def adjust_stock(
        self, sku: str, delta: int, reason: Literal["restock", "correction"], key: str
    ) -> Movement:
        """Add or remove stock once per key. Repeating the call returns the first movement."""
        async with self.database.transaction() as repository:
            # The lock makes simultaneous calls take turns, so the second sees the first's key.
            stock = await repository.lock_stock([sku])
            if sku not in stock:
                raise ProductNotFound
            saved = await repository.find_adjustment(sku, key)
            if saved:
                if (saved.quantity_delta, saved.reason) != (delta, reason):
                    raise IdempotencyConflict
                return saved
            if stock[sku] + delta < 0:
                raise InsufficientStock([Shortage(sku, -delta, stock[sku])])
            if stock[sku] + delta > MAX_STOCK:
                raise StockLimitExceeded
            movement = new_movement(sku, delta, reason, key, datetime.now(UTC))
            await repository.move_stock(movement)
            return movement

    async def list_movements(
        self, sku: str, limit: int, after: MovementPosition | None
    ) -> tuple[list[Movement], MovementPosition | None]:
        async with self.database.transaction() as repository:
            await self._get_product(repository, sku)
            movements = await repository.list_movements(sku, limit + 1, after)
        page = movements[:limit]
        return page, (page[-1].created_at, page[-1].id) if len(movements) > limit else None

    async def deduct(self, order_id: str, items: dict[str, int]) -> Deduction:
        """Take every item from stock, or none. The first result for an order is permanent:
        otherwise a late duplicate could take stock for an order that is being refunded."""
        now = datetime.now(UTC)
        async with self.database.transaction() as repository:
            # A simultaneous call for the same order waits here until this one is finished.
            if not await repository.claim_deduction(Deduction(order_id, items, "applied", [], now)):
                saved = await self._get_deduction(repository, order_id)
                if saved.items != items:
                    raise IdempotencyConflict
                return saved

            stock = await repository.lock_stock(list(items))
            shortages = [
                Shortage(sku, quantity, stock.get(sku, 0))
                for sku, quantity in sorted(items.items())
                if stock.get(sku, 0) < quantity
            ]
            if shortages:
                await repository.reject_deduction(order_id, shortages)
            else:
                for sku, quantity in items.items():
                    await repository.move_stock(
                        new_movement(sku, -quantity, "order", order_id, now)
                    )
            return await self._get_deduction(repository, order_id)

    async def get_deduction(self, order_id: str) -> Deduction:
        async with self.database.transaction() as repository:
            return await self._get_deduction(repository, order_id)

    @staticmethod
    async def _get_product(repository: Repository, sku: str) -> Product:
        product = await repository.get_product(sku)
        if product is None:
            raise ProductNotFound
        return product

    @staticmethod
    async def _get_deduction(repository: Repository, order_id: str) -> Deduction:
        deduction = await repository.get_deduction(order_id)
        if deduction is None:
            raise DeductionNotFound
        return deduction
