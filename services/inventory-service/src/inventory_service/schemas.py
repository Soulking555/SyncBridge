"""Shapes of requests and responses."""

from datetime import datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

SKU_PATTERN = r"^[A-Z0-9][A-Z0-9._-]{0,63}$"
Sku = Annotated[str, Field(pattern=SKU_PATTERN)]
# No control characters. PostgreSQL cannot store the zero character at all.
Name = Annotated[str, Field(min_length=1, max_length=200, pattern=r"^[^\p{Cc}]+$")]
Price = Annotated[int, Field(strict=True, ge=0, le=10**12)]
Stock = Annotated[int, Field(strict=True, ge=0, le=1_000_000)]


class Request(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class CreateProduct(Request):
    sku: Sku
    name: Name
    unit_price_minor: Price
    initial_stock: Stock = 0
    reorder_level: Stock = 0


class UpdateProduct(Request):
    """Only supplied fields change."""

    name: Name | None = None
    unit_price_minor: Price | None = None
    reorder_level: Stock | None = None
    is_active: bool | None = None

    @model_validator(mode="after")
    def check_fields(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("supply at least one field")
        if any(getattr(self, field) is None for field in self.model_fields_set):
            raise ValueError("fields cannot be null")
        return self


class AdjustStock(Request):
    quantity_delta: Annotated[int, Field(strict=True, ge=-1_000_000, le=1_000_000)]
    reason: Literal["restock", "correction"]

    @model_validator(mode="after")
    def check_direction(self) -> Self:
        if self.quantity_delta == 0:
            raise ValueError("the quantity cannot be zero")
        if self.reason == "restock" and self.quantity_delta < 0:
            raise ValueError("a restock cannot remove stock; use a correction")
        return self


class Item(Request):
    sku: Sku
    quantity: Annotated[int, Field(strict=True, ge=1, le=1000)]


class DeductStock(Request):
    order_id: UUID
    items: Annotated[list[Item], Field(min_length=1, max_length=50)]

    @model_validator(mode="after")
    def check_items(self) -> Self:
        if len({item.sku for item in self.items}) != len(self.items):
            raise ValueError("each SKU can appear only once")
        return self


class Response(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class ProductResponse(Response):
    sku: str
    name: str
    unit_price_minor: int
    currency: str
    is_active: bool
    on_hand: int
    reorder_level: int
    created_at: datetime
    updated_at: datetime


class ProductPage(Response):
    items: list[ProductResponse]
    next_cursor: str | None


class MovementResponse(Response):
    id: str
    sku: str
    quantity_delta: int
    reason: str
    reference: str
    created_at: datetime


class MovementPage(Response):
    items: list[MovementResponse]
    next_cursor: str | None


class ShortageResponse(Response):
    sku: str
    requested: int
    available: int


class DeductionResponse(Response):
    order_id: str
    status: str
    items: list[Item]
    rejection_details: list[ShortageResponse] | None
    created_at: datetime
