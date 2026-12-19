"""HTTP endpoints of the Customer Service."""

import base64
import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse
from syncbridge_common.auth import require_caller
from syncbridge_common.errors import AppError, error_response

from customer_service.models import (
    Customer,
    CustomerError,
    CustomerNotFound,
    CustomerOrder,
    EmailExists,
    OrderConflict,
    OrderSummary,
)
from customer_service.schemas import (
    CreateCustomer,
    CustomerOrderResponse,
    CustomerPage,
    CustomerResponse,
    OrderSummaryResponse,
    SaveOrder,
    UpdateCustomer,
)
from customer_service.service import CustomerService, Position

CLIENT = "external-client"
ENGINE = "integration-engine"

ERRORS = {
    CustomerNotFound: (404, "CUSTOMER_NOT_FOUND", "The customer does not exist."),
    EmailExists: (409, "EMAIL_EXISTS", "Another customer uses this email address."),
    OrderConflict: (
        409,
        "IDEMPOTENCY_CONFLICT",
        "This order was already saved with different content.",
    ),
}


async def handle_customer_error(request: Request, error: CustomerError) -> JSONResponse:
    return error_response(*ERRORS[type(error)])


def encode_cursor(position: Position) -> str:
    created_at, customer_id = position
    return base64.urlsafe_b64encode(f"{created_at.isoformat()}|{customer_id}".encode()).decode()


def decode_cursor(cursor: str) -> Position:
    try:
        created_at, _, customer_id = base64.urlsafe_b64decode(cursor).decode().partition("|")
        position = datetime.fromisoformat(created_at), str(uuid.UUID(customer_id))
        if position[0].tzinfo is None:
            raise ValueError("the time has no zone")
    except ValueError:
        raise AppError(422, "INVALID_CURSOR", "The cursor is not valid.") from None
    return position


def get_service(request: Request) -> CustomerService:
    return request.app.state.customers


Service = Annotated[CustomerService, Depends(get_service)]
router = APIRouter(prefix="/api/v1/customers", tags=["customers"])


@router.post(
    "",
    status_code=201,
    response_model=CustomerResponse,
    dependencies=[Depends(require_caller(CLIENT))],
)
async def create_customer(body: CreateCustomer, service: Service) -> Customer:
    return await service.create(**body.model_dump())


@router.get("", dependencies=[Depends(require_caller(CLIENT, ENGINE))])
async def list_customers(
    service: Service,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    cursor: Annotated[str | None, Query(max_length=200)] = None,
) -> CustomerPage:
    after = decode_cursor(cursor) if cursor else None
    customers, last = await service.list(limit, after)
    return CustomerPage(
        items=[CustomerResponse.model_validate(customer) for customer in customers],
        next_cursor=encode_cursor(last) if last else None,
    )


@router.get(
    "/{customer_id}",
    response_model=CustomerResponse,
    dependencies=[Depends(require_caller())],
)
async def read_customer(customer_id: uuid.UUID, service: Service) -> Customer:
    return await service.get(str(customer_id))


@router.patch(
    "/{customer_id}",
    response_model=CustomerResponse,
    dependencies=[Depends(require_caller(CLIENT))],
)
async def update_customer(
    customer_id: uuid.UUID, body: UpdateCustomer, service: Service
) -> Customer:
    changes = {
        field: value for field, value in body.model_dump().items() if field in body.model_fields_set
    }
    return await service.update(str(customer_id), changes)


@router.get(
    "/{customer_id}/order-summary",
    response_model=OrderSummaryResponse,
    dependencies=[Depends(require_caller(CLIENT, ENGINE))],
)
async def read_order_summary(customer_id: uuid.UUID, service: Service) -> OrderSummary:
    return await service.summarize_orders(str(customer_id))


@router.put(
    "/{customer_id}/orders/{order_id}",
    response_model=CustomerOrderResponse,
    dependencies=[Depends(require_caller(ENGINE))],
)
async def save_order(
    customer_id: uuid.UUID, order_id: uuid.UUID, body: SaveOrder, service: Service
) -> CustomerOrder:
    order = CustomerOrder(str(customer_id), str(order_id), **body.model_dump())
    return await service.save_order(order)
