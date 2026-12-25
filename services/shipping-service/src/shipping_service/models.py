"""Business data and errors. Nothing here knows about HTTP, PostgreSQL or RabbitMQ."""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal

Status = Literal["preparing", "packed", "shipped", "delivered"]


@dataclass(frozen=True)
class Shipment:
    id: str
    order_id: str
    customer_id: str
    tracking_number: str
    status: Status
    next_change_at: datetime | None
    """When the simulation moves the parcel on. None once it is delivered."""
    correlation_id: str
    created_at: datetime
    updated_at: datetime
    packed_at: datetime | None = None
    shipped_at: datetime | None = None
    delivered_at: datetime | None = None


class ShipmentNotFound(Exception):
    pass
