"""Business rules for simulated shipping."""

import logging
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from syncbridge_common.events import Event

from shipping_service.models import Shipment, ShipmentNotFound, Status

SOURCE = "shipping-service"
STAGES: list[Status] = ["preparing", "packed", "shipped", "delivered"]
ANNOUNCED = {"shipped", "delivered"}
"""Stages that send an event. Packing is internal to the warehouse."""
BATCH_SIZE = 100

logger = logging.getLogger(__name__)


def next_status(status: Status) -> Status | None:
    position = STAGES.index(status)
    return STAGES[position + 1] if position + 1 < len(STAGES) else None


def tracking_number() -> str:
    """In the style of a postal tracking number: SB, ten digits, IN."""
    return f"SB{secrets.randbelow(10**10):010d}IN"


class ShippingService:
    def __init__(self, database: Any, delays_seconds: dict[Status, float]) -> None:
        """`delays_seconds` says how long a parcel stays in each stage."""
        self.database = database
        self.delays = {status: timedelta(seconds=s) for status, s in delays_seconds.items()}

    async def create(
        self, order_id: str, customer_id: str, correlation_id: str
    ) -> tuple[Shipment, bool]:
        """Return the order's shipment, and whether it is new. Asking again changes nothing."""
        now = datetime.now(UTC)
        shipment = Shipment(
            id=str(uuid.uuid4()),
            order_id=order_id,
            customer_id=customer_id,
            tracking_number=tracking_number(),
            status="preparing",
            next_change_at=now + self.delays["preparing"],
            correlation_id=correlation_id,
            created_at=now,
            updated_at=now,
        )
        async with self.database.transaction() as repository:
            is_new = await repository.add(shipment)
            stored = await repository.find_by_order(order_id)
        if is_new:
            logger.info("Shipment created", extra={"order_id": order_id, "shipment_id": stored.id})
        return stored, is_new

    async def get(self, shipment_id: str) -> Shipment:
        async with self.database.transaction() as repository:
            shipment = await repository.get(shipment_id)
        if shipment is None:
            raise ShipmentNotFound
        return shipment

    async def find_by_order(self, order_id: str) -> Shipment | None:
        async with self.database.transaction() as repository:
            return await repository.find_by_order(order_id)

    async def move_due(self) -> None:
        """Move each parcel whose time has come to its next stage. The change and its event are
        saved together, so an event is never lost or sent for a change that did not happen."""
        now = datetime.now(UTC)
        async with self.database.transaction() as repository:
            for shipment in await repository.lock_due(now, BATCH_SIZE):
                status = next_status(shipment.status)
                if status is None:
                    continue
                later = self.delays.get(status)
                await repository.move(shipment.id, status, now + later if later else None, now)
                if status in ANNOUNCED:
                    event = Event(
                        event_id=uuid.uuid4(),
                        event_type=f"shipment.{status}",
                        occurred_at=now,
                        source=SOURCE,
                        correlation_id=uuid.UUID(shipment.correlation_id),
                        data={
                            "shipment_id": shipment.id,
                            "order_id": shipment.order_id,
                            "tracking_number": shipment.tracking_number,
                        },
                    )
                    await repository.add_event(shipment.id, event, now)
                logger.info(
                    "Parcel moved",
                    extra={
                        "order_id": shipment.order_id,
                        "shipment_id": shipment.id,
                        "status": status,
                    },
                )
