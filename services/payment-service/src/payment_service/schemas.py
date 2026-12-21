"""Shapes of requests and responses."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from payment_service.models import MAX_AMOUNT, Status


class StartPayment(BaseModel):
    # Unknown fields are refused, so card details can never be sent by mistake and ignored.
    model_config = ConfigDict(extra="forbid")

    order_id: UUID
    amount_minor: Annotated[int, Field(strict=True, gt=0, le=MAX_AMOUNT)]
    currency: Literal["INR"]
    # Letters only, so a card number can never be accepted.
    payment_token: Annotated[str, Field(pattern=r"^tok_[a-z_]{1,28}$")]


class PaymentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    order_id: str
    amount_minor: int
    currency: str
    status: Status
    failure_code: str | None
    created_at: datetime
    updated_at: datetime
    refunded_at: datetime | None


class PaymentList(BaseModel):
    items: list[PaymentResponse]
