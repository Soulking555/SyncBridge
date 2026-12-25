"""Stores shipments and their events in PostgreSQL."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import asdict
from datetime import datetime

from sqlalchemy import insert, select, update
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine
from syncbridge_common.events import Event

from shipping_service.models import Shipment, Status
from shipping_service.tables import shipment_events, shipments


class ShippingRepository:
    """Works inside the transaction that its connection belongs to."""

    def __init__(self, connection: AsyncConnection) -> None:
        self.connection = connection

    async def add(self, shipment: Shipment) -> bool:
        """Return False if the order already has a shipment."""
        statement = (
            postgresql_insert(shipments)
            .values(asdict(shipment))
            .on_conflict_do_nothing(index_elements=["order_id"])
        )
        return (await self.connection.execute(statement)).rowcount == 1

    async def get(self, shipment_id: str) -> Shipment | None:
        statement = select(shipments).where(shipments.c.id == shipment_id)
        row = (await self.connection.execute(statement)).mappings().first()
        return Shipment(**row) if row else None

    async def find_by_order(self, order_id: str) -> Shipment | None:
        statement = select(shipments).where(shipments.c.order_id == order_id)
        row = (await self.connection.execute(statement)).mappings().first()
        return Shipment(**row) if row else None

    async def lock_due(self, now: datetime, limit: int) -> list[Shipment]:
        """Parcels ready to move, skipping any that another copy of the service has."""
        rows = await self.connection.execute(
            select(shipments)
            .where(shipments.c.status != "delivered", shipments.c.next_change_at <= now)
            .order_by(shipments.c.next_change_at)
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
        return [Shipment(**row) for row in rows.mappings()]

    async def move(
        self, shipment_id: str, status: Status, next_change_at: datetime | None, now: datetime
    ) -> None:
        await self.connection.execute(
            update(shipments)
            .where(shipments.c.id == shipment_id)
            .values(
                {
                    "status": status,
                    "next_change_at": next_change_at,
                    "updated_at": now,
                    f"{status}_at": now,
                }
            )
        )

    async def add_event(self, shipment_id: str, event: Event, now: datetime) -> None:
        await self.connection.execute(
            insert(shipment_events).values(
                event_id=str(event.event_id),
                shipment_id=shipment_id,
                payload=event.model_dump(mode="json"),
                created_at=now,
            )
        )

    async def lock_unpublished(self, limit: int) -> list[tuple[str, Event]]:
        """Waiting events, oldest first, with the ID of their order."""
        rows = await self.connection.execute(
            select(shipment_events.c.event_id, shipment_events.c.payload)
            .where(shipment_events.c.published_at.is_(None))
            .order_by(shipment_events.c.created_at)
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
        return [(str(row.event_id), Event.model_validate(row.payload)) for row in rows]

    async def mark_published(self, event_id: str, now: datetime) -> None:
        await self.connection.execute(
            update(shipment_events)
            .where(shipment_events.c.event_id == event_id)
            .values(published_at=now)
        )


class ShippingDatabase:
    def __init__(self, engine: AsyncEngine) -> None:
        self.engine = engine

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[ShippingRepository]:
        async with self.engine.begin() as connection:
            yield ShippingRepository(connection)
