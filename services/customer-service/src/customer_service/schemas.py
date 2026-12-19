"""Shapes of requests and responses."""

from datetime import datetime
from typing import Annotated, Literal, Self

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

# Checks the shape only. Whether an address exists can only be proved by sending an email.
Email = Annotated[str, Field(max_length=254, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")]
Name = Annotated[str, Field(min_length=1, max_length=200)]
Phone = Annotated[str, Field(pattern=r"^\+?[0-9][0-9 ().-]{4,30}$")]
Line = Annotated[str, Field(min_length=1, max_length=200)]
Minor = Annotated[int, Field(strict=True, ge=1, le=10**12)]


class Request(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Address(Request):
    model_config = ConfigDict(from_attributes=True)

    line1: Line
    line2: Line | None = None
    city: Line
    region: Line | None = None
    postal_code: Annotated[str, Field(min_length=1, max_length=20)]
    country: Annotated[str, Field(pattern=r"^[A-Z]{2}$")]


class CreateCustomer(Request):
    email: Email
    name: Name
    phone: Phone | None = None
    address: Address | None = None


class UpdateCustomer(Request):
    """Only supplied fields change. Null clears phone or address."""

    email: Email | None = None
    name: Name | None = None
    phone: Phone | None = None
    address: Address | None = None

    @model_validator(mode="after")
    def check_fields(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("supply at least one field")
        for field in ("email", "name"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self


class SaveOrder(Request):
    total_minor: Minor
    currency: Literal["INR"]
    confirmed_at: AwareDatetime


class Response(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class CustomerResponse(Response):
    id: str
    email: str
    name: str
    phone: str | None
    address: Address | None
    created_at: datetime
    updated_at: datetime


class CustomerPage(Response):
    items: list[CustomerResponse]
    next_cursor: str | None


class CustomerOrderResponse(Response):
    customer_id: str
    order_id: str
    total_minor: int
    currency: str
    confirmed_at: datetime


class OrderSummaryResponse(Response):
    customer_id: str
    order_count: int
    total_spent_minor: int
    currency: str
    last_order_at: datetime | None
