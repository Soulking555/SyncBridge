"""Request and response bodies."""

import uuid
from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from notification_service.models import Kind, Status


class Notify(BaseModel):
    """IDs and amounts only. The email address is looked up when the email is sent."""

    model_config = ConfigDict(extra="forbid")

    order_id: uuid.UUID
    customer_id: uuid.UUID
    kind: Kind
    total_minor: Annotated[int, Field(gt=0, le=10**12)]
    currency: Annotated[str, Field(pattern=r"^[A-Z]{3}$")]
    reason: Annotated[str | None, Field(max_length=64, pattern=r"^[a-z_]+$")] = None
    refunded: bool = False
    tracking_number: Annotated[str | None, Field(pattern=r"^[A-Z0-9]{4,32}$")] = None


class NotificationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    order_id: str
    customer_id: str
    kind: Kind
    status: Status
    attempts: int
    last_error: str | None
    created_at: datetime
    sent_at: datetime | None


class NotificationList(BaseModel):
    items: list[NotificationResponse]
