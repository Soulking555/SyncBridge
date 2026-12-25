"""Shapes of webhooks, and of the data inside events."""

from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict


class PaymentResult(BaseModel):
    """Data of payment.succeeded and payment.failed."""

    payment_id: UUID
    order_id: UUID
    amount_minor: int
    currency: str
    failure_code: str | None


class PaymentWebhook(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_id: UUID
    event_type: Literal["payment.succeeded", "payment.failed"]
    occurred_at: AwareDatetime
    correlation_id: UUID
    data: PaymentResult


class OrderCreated(BaseModel):
    order_id: UUID
    customer_id: UUID
    total_minor: int
    currency: str
    payment_token: str


class ShipmentMoved(BaseModel):
    """Data of shipment.shipped and shipment.delivered."""

    shipment_id: UUID
    order_id: UUID
    tracking_number: str


class OrderConfirmed(BaseModel):
    order_id: UUID
    total_minor: int
    currency: str
    confirmed_at: AwareDatetime
