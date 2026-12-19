"""Stores products and stock in PostgreSQL."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import asdict
from typing import Any

from sqlalchemy import Select, insert, select, text, tuple_, update
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from inventory_service.models import Deduction, Movement, Product, Shortage, SkuExists
from inventory_service.service import MovementPosition
from inventory_service.tables import products, stock_deductions, stock_levels, stock_movements

PRODUCT_COLUMNS = {"name", "unit_price_minor", "is_active", "updated_at"}
STOCK_COLUMNS = {"reorder_level", "updated_at"}


class InventoryRepository:
    """Works inside the transaction that its connection belongs to."""

    def __init__(self, connection: AsyncConnection) -> None:
        self.connection = connection

    async def add_product(self, product: Product) -> None:
        values = asdict(product)
        stock = {name: values.pop(name) for name in ("on_hand", "reorder_level")}
        statement = postgresql_insert(products).values(values).on_conflict_do_nothing()
        if (await self.connection.execute(statement)).rowcount == 0:
            raise SkuExists
        await self.connection.execute(
            insert(stock_levels).values(sku=product.sku, updated_at=product.updated_at, **stock)
        )

    async def get_product(self, sku: str) -> Product | None:
        found = await self.find_products([sku])
        return found[0] if found else None

    async def find_products(self, skus: list[str]) -> list[Product]:
        return await self._select_products(products.c.sku.in_(skus))

    async def list_products(self, limit: int, after: str | None) -> list[Product]:
        return await self._select_products(products.c.sku > (after or ""), limit)

    async def _select_products(self, condition: Any, limit: int | None = None) -> list[Product]:
        statement: Select = (
            select(products, stock_levels.c.on_hand, stock_levels.c.reorder_level)
            .join_from(products, stock_levels)
            .where(condition)
            .order_by(products.c.sku)
            .limit(limit)
        )
        rows = await self.connection.execute(statement)
        return [Product(**row) for row in rows.mappings()]

    async def update_product(self, sku: str, changes: dict[str, Any]) -> bool:
        """Return False if the product does not exist."""
        for table, columns in ((products, PRODUCT_COLUMNS), (stock_levels, STOCK_COLUMNS)):
            values = {name: value for name, value in changes.items() if name in columns}
            statement = update(table).where(table.c.sku == sku).values(values)
            if (await self.connection.execute(statement)).rowcount == 0:
                return False
        return True

    async def lock_stock(self, skus: list[str]) -> dict[str, int]:
        """Return the stock of each product that exists, unchangeable by others until this
        transaction ends. Locking in one fixed order means two orders cannot block each other."""
        rows = await self.connection.execute(
            select(stock_levels.c.sku, stock_levels.c.on_hand)
            .where(stock_levels.c.sku.in_(skus))
            .order_by(stock_levels.c.sku)
            .with_for_update()
        )
        return {row.sku: row.on_hand for row in rows}

    async def move_stock(self, movement: Movement) -> None:
        await self.connection.execute(
            update(stock_levels)
            .where(stock_levels.c.sku == movement.sku)
            .values(
                on_hand=stock_levels.c.on_hand + movement.quantity_delta,
                updated_at=movement.created_at,
            )
        )
        await self.connection.execute(insert(stock_movements).values(asdict(movement)))

    async def find_adjustment(self, sku: str, key: str) -> Movement | None:
        rows = await self.connection.execute(
            select(stock_movements).where(
                stock_movements.c.sku == sku,
                stock_movements.c.reference == key,
                stock_movements.c.reason.in_(["restock", "correction"]),
            )
        )
        row = rows.mappings().first()
        return Movement(**row) if row else None

    async def list_movements(
        self, sku: str, limit: int, after: MovementPosition | None
    ) -> list[Movement]:
        statement = (
            select(stock_movements)
            .where(stock_movements.c.sku == sku)
            .order_by(stock_movements.c.created_at.desc(), stock_movements.c.id.desc())
            .limit(limit)
        )
        if after:
            position = tuple_(stock_movements.c.created_at, stock_movements.c.id)
            statement = statement.where(position < after)
        rows = await self.connection.execute(statement)
        return [Movement(**row) for row in rows.mappings()]

    async def claim_deduction(self, deduction: Deduction) -> bool:
        """Return False if this order already has a result."""
        statement = (
            postgresql_insert(stock_deductions)
            .values(
                order_id=deduction.order_id,
                items=deduction.items,
                status=deduction.status,
                created_at=deduction.created_at,
            )
            .on_conflict_do_nothing()
        )
        return (await self.connection.execute(statement)).rowcount == 1

    async def reject_deduction(self, order_id: str, shortages: list[Shortage]) -> None:
        await self.connection.execute(
            update(stock_deductions)
            .where(stock_deductions.c.order_id == order_id)
            .values(
                status="rejected", rejection_details=[asdict(shortage) for shortage in shortages]
            )
        )

    async def get_deduction(self, order_id: str) -> Deduction | None:
        rows = await self.connection.execute(
            select(stock_deductions).where(stock_deductions.c.order_id == order_id)
        )
        row = rows.first()
        if row is None:
            return None
        shortages = [Shortage(**shortage) for shortage in row.rejection_details or []]
        return Deduction(row.order_id, row.items, row.status, shortages, row.created_at)


class InventoryDatabase:
    def __init__(self, engine: AsyncEngine) -> None:
        self.engine = engine

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[InventoryRepository]:
        async with self.engine.begin() as connection:
            yield InventoryRepository(connection)

    async def ping(self) -> None:
        async with self.engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
