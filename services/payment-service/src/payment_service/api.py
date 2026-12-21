"""HTTP endpoints of the Payment Service. Only the Integration Engine may use them."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from syncbridge_common.auth import require_caller
from syncbridge_common.context import accept_or_create_correlation_id, get_correlation_id
from syncbridge_common.errors import error_response

from payment_service.models import (
    IdempotencyConflict,
    NewPayment,
    NotRefundable,
    Payment,
    PaymentError,
    PaymentNotFound,
)
from payment_service.schemas import PaymentList, PaymentResponse, StartPayment
from payment_service.service import PaymentService

ERRORS = {
    PaymentNotFound: (404, "PAYMENT_NOT_FOUND", "The payment does not exist."),
    IdempotencyConflict: (
        409,
        "IDEMPOTENCY_CONFLICT",
        "This order already has a different payment.",
    ),
    NotRefundable: (
        409,
        "PAYMENT_NOT_REFUNDABLE",
        "Only a successful payment can be refunded.",
    ),
}


async def handle_payment_error(request: Request, error: PaymentError) -> JSONResponse:
    return error_response(*ERRORS[type(error)])


def get_service(request: Request) -> PaymentService:
    return request.app.state.payments


Service = Annotated[PaymentService, Depends(get_service)]
router = APIRouter(
    prefix="/api/v1/payments",
    tags=["payments"],
    dependencies=[Depends(require_caller("integration-engine"))],
)


@router.post("", status_code=202, response_model=PaymentResponse)
async def start_payment(body: StartPayment, service: Service) -> Payment:
    request = NewPayment(str(body.order_id), body.amount_minor, body.currency, body.payment_token)
    return await service.start(request, accept_or_create_correlation_id(get_correlation_id()))


@router.get("")
async def find_payments(order_id: uuid.UUID, service: Service) -> PaymentList:
    payment = await service.find_by_order(str(order_id))
    return PaymentList(items=[PaymentResponse.model_validate(payment)] if payment else [])


@router.get("/{payment_id}", response_model=PaymentResponse)
async def read_payment(payment_id: uuid.UUID, service: Service) -> Payment:
    return await service.get(str(payment_id))


@router.post("/{payment_id}/refund", response_model=PaymentResponse)
async def refund_payment(payment_id: uuid.UUID, service: Service) -> Payment:
    return await service.refund(str(payment_id))
