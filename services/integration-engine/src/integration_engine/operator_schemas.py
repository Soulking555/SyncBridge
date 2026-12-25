"""Shapes of the operator API's requests and answers."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

WorkflowStatus = Literal[
    "in_progress", "awaiting_payment", "compensating", "completed", "cancelled", "failed"
]


class SignIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: Annotated[str, Field(max_length=100)]
    password: Annotated[str, Field(max_length=200)]


class OperatorResponse(BaseModel):
    username: str


class WorkflowItem(BaseModel):
    id: str
    order_id: str
    status: WorkflowStatus
    outcome_reason: str | None
    needs_manual_review: bool
    """Failed, with no message to retry. An operator must decide what to do."""
    correlation_id: str
    started_at: datetime
    updated_at: datetime
    finished_at: datetime | None


class WorkflowPage(BaseModel):
    items: list[WorkflowItem]
    next_cursor: str | None


class StepItem(BaseModel):
    step: str
    status: str
    attempts: int
    last_error: str | None
    started_at: datetime | None
    finished_at: datetime | None


class ActivityItem(BaseModel):
    step: str | None
    target_service: str | None
    outcome: str
    attempt: int
    duration_ms: int | None
    message: str
    created_at: datetime


class FailedMessageItem(BaseModel):
    id: str
    event_id: str | None
    workflow_id: str | None
    order_id: str | None
    event_type: str | None
    source_queue: str
    error: str
    attempts: int
    status: Literal["open", "retried"]
    failed_at: datetime
    retried_at: datetime | None
    retried_by: str | None
    can_retry: bool


class FailedMessagePage(BaseModel):
    items: list[FailedMessageItem]
    next_cursor: str | None


class WorkflowDetail(WorkflowItem):
    steps: list[StepItem]
    activity: list[ActivityItem]
    failed_messages: list[FailedMessageItem]


class ShipmentItem(BaseModel):
    tracking_number: str
    status: str
    created_at: datetime
    packed_at: datetime | None
    shipped_at: datetime | None
    delivered_at: datetime | None


class ShipmentView(BaseModel):
    shipment: ShipmentItem | None
    """None until the order is confirmed and the parcel is on its way."""


class Summary(BaseModel):
    window: str
    total: int
    by_status: dict[WorkflowStatus, int]
    success_rate: float | None
    """Completed, out of all finished orders."""
    average_duration_ms: int | None
    """Of completed orders."""
    open_failed_messages: int
    needs_manual_review: int


class ServiceHealth(BaseModel):
    name: str
    status: Literal["up", "down"]


class ServicesHealth(BaseModel):
    services: list[ServiceHealth]


class CustomerChoice(BaseModel):
    id: str
    name: str


class ProductChoice(BaseModel):
    sku: str
    name: str
    unit_price_minor: int
    currency: str
    on_hand: int


class TokenChoice(BaseModel):
    token: str
    description: str


class DemoOptions(BaseModel):
    customers: list[CustomerChoice]
    products: list[ProductChoice]
    payment_tokens: list[TokenChoice]


class DemoItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sku: Annotated[str, Field(min_length=1, max_length=64)]
    quantity: Annotated[int, Field(ge=1, le=1000)]


class DemoOrder(BaseModel):
    """Passed on to the Order Service, which checks it fully. No other field is accepted, so a
    card number can never pass through."""

    model_config = ConfigDict(extra="forbid")

    customer_id: UUID
    items: Annotated[list[DemoItem], Field(min_length=1, max_length=50)]
    payment_token: Annotated[str, Field(pattern=r"^tok_[a-z_]{1,28}$")]
