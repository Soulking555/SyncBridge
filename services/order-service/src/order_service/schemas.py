"""Shapes of requests and responses."""

from datetime import datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from order_service.models import Status


class Request(BaseModel):
    # Unknown fields are refused, so a price sent by a client is an error, not ignored.
    model_config = ConfigDict(extra="forbid")


class Item(Request):
    sku: Annotated[str, Field(pattern=r"^[A-Z0-9][A-Z0-9._-]{0,63}$")]
    quantity: Annotated[int, Field(strict=True, ge=1, le=1000)]


class PlaceOrder(Request):
    customer_id: UUID
    items: Annotated[list[Item], Field(min_length=1, max_length=50)]
    # Letters only, so a card number can never be accepted.
    payment_token: Annotated[str, Field(pattern=r"^tok_[a-z_]{1,28}$")]

    @model_validator(mode="after")
    def check_items(self) -> Self:
        if len({item.sku for item in self.items}) != len(self.items):
            raise ValueError("each SKU can appear only once")
        return self


class ChangeStatus(Request):
    status: Literal["paid", "confirmed", "cancelled"]
    # A code rather than free text, which could contain personal data.
    reason: Annotated[str | None, Field(pattern=r"^[a-z][a-z_]{0,63}$")] = None

    @model_validator(mode="after")
    def check_reason(self) -> Self:
        if (self.status == "cancelled") != (self.reason is not None):
            raise ValueError("a reason is required for cancelled, and only for cancelled")
        return self


class Response(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class CustomerResponse(Response):
    id: str
    name: str
    email: str


class ItemResponse(Response):
    sku: str
    name: str
    quantity: int
    unit_price_minor: int
    line_total_minor: int


class OrderResponse(Response):
    id: str
    status: Status
    customer: CustomerResponse
    items: list[ItemResponse]
    total_minor: int
    currency: str
    cancellation_reason: str | None
    created_at: datetime
    updated_at: datetime


class OrderPage(Response):
    items: list[OrderResponse]
    next_cursor: str | None
