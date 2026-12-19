"""HTTP endpoints of the Order Service."""

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query, Request
from fastapi.responses import JSONResponse
from syncbridge_common.auth import require_caller
from syncbridge_common.errors import error_response
from syncbridge_common.pagination import decode_cursor, encode_cursor

from order_service.models import (
    CustomerNotFound,
    IdempotencyConflict,
    InvalidTotal,
    InvalidTransition,
    LookupUnavailable,
    NewOrder,
    Order,
    OrderError,
    OrderNotFound,
    ProductUnavailable,
    Status,
)
from order_service.schemas import ChangeStatus, OrderPage, OrderResponse, PlaceOrder
from order_service.service import OrderService, Position

CLIENT = "external-client"
ENGINE = "integration-engine"

ERRORS = {
    OrderNotFound: (404, "ORDER_NOT_FOUND", "The order does not exist."),
    CustomerNotFound: (422, "CUSTOMER_NOT_FOUND", "The customer does not exist."),
    ProductUnavailable: (422, "PRODUCT_UNAVAILABLE", "One or more products cannot be ordered."),
    InvalidTotal: (422, "INVALID_ORDER_TOTAL", "The order total is zero or too large."),
    IdempotencyConflict: (
        409,
        "IDEMPOTENCY_CONFLICT",
        "This key was already used for a different order.",
    ),
    InvalidTransition: (
        409,
        "INVALID_STATUS_TRANSITION",
        "The order cannot change from its current status to this one.",
    ),
    LookupUnavailable: (
        503,
        "DEPENDENCY_UNAVAILABLE",
        "A required dependency is unavailable.",
    ),
}


async def handle_order_error(request: Request, error: OrderError) -> JSONResponse:
    skus: list[str] = getattr(error, "skus", [])
    return error_response(*ERRORS[type(error)], [{"sku": sku} for sku in skus])


def parse_position(created_at: str, order_id: str) -> Position:
    moment = datetime.fromisoformat(created_at)
    if moment.tzinfo is None:
        raise ValueError("the time has no zone")
    return moment, str(uuid.UUID(order_id))


def get_service(request: Request) -> OrderService:
    return request.app.state.orders


Service = Annotated[OrderService, Depends(get_service)]
for_client_and_engine = [Depends(require_caller(CLIENT, ENGINE))]
router = APIRouter(prefix="/api/v1/orders", tags=["orders"])


@router.post("", status_code=201, response_model=OrderResponse, dependencies=for_client_and_engine)
async def place_order(
    body: PlaceOrder,
    service: Service,
    idempotency_key: Annotated[str, Header(min_length=1, max_length=100)],
) -> Order:
    items = {item.sku: item.quantity for item in body.items}
    request = NewOrder(str(body.customer_id), items, body.payment_token)
    return await service.place(request, idempotency_key)


@router.get("", dependencies=for_client_and_engine)
async def list_orders(
    service: Service,
    status: Status | None = None,
    customer_id: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    cursor: Annotated[str | None, Query(max_length=200)] = None,
) -> OrderPage:
    after = decode_cursor(cursor, parse_position) if cursor else None
    customer = str(customer_id) if customer_id else None
    orders, last = await service.list(limit, after, status, customer)
    return OrderPage(
        items=[OrderResponse.model_validate(order) for order in orders],
        next_cursor=encode_cursor(last[0].isoformat(), last[1]) if last else None,
    )


@router.get("/{order_id}", response_model=OrderResponse, dependencies=for_client_and_engine)
async def read_order(order_id: uuid.UUID, service: Service) -> Order:
    return await service.get(str(order_id))


@router.patch(
    "/{order_id}/status",
    response_model=OrderResponse,
    dependencies=[Depends(require_caller(ENGINE))],
)
async def change_status(order_id: uuid.UUID, body: ChangeStatus, service: Service) -> Order:
    return await service.change_status(str(order_id), body.status, body.reason)
