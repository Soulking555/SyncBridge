"""Request and response bodies."""

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict

from shipping_service.models import Status


class CreateShipment(BaseModel):
    """IDs only. The simulation needs no address."""

    model_config = ConfigDict(extra="forbid")

    order_id: uuid.UUID
    customer_id: uuid.UUID


class ShipmentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    order_id: str
    customer_id: str
    tracking_number: str
    status: Status
    created_at: datetime
    packed_at: datetime | None
    shipped_at: datetime | None
    delivered_at: datetime | None


class ShipmentList(BaseModel):
    items: list[ShipmentResponse]
