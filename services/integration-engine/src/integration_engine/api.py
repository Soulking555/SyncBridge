"""HTTP endpoints of the Engine."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.exceptions import RequestValidationError
from pydantic import ValidationError
from syncbridge_common.errors import AppError
from syncbridge_common.webhooks import SIGNATURE_HEADER, is_valid_signature

from integration_engine.inbox import WebhookInbox
from integration_engine.schemas import PaymentWebhook

MAX_WEBHOOK_BYTES = 64 * 1024

router = APIRouter(prefix="/api/v1")


async def read_signed_webhook(request: Request) -> PaymentWebhook:
    """The signature covers the exact bytes received, so it is checked before they are read."""
    body = b""
    async for part in request.stream():
        body += part
        if len(body) > MAX_WEBHOOK_BYTES:
            raise AppError(413, "PAYLOAD_TOO_LARGE", "The request body is too large.")
    signature = request.headers.get(SIGNATURE_HEADER, "")
    if not is_valid_signature(request.app.state.webhook_secret, body, signature):
        raise AppError(401, "INVALID_SIGNATURE", "The signature is missing, wrong or too old.")
    try:
        return PaymentWebhook.model_validate_json(body)
    except ValidationError as error:
        problems = [problem | {"loc": ("body", *problem["loc"])} for problem in error.errors()]
        raise RequestValidationError(problems) from None


def get_inbox(request: Request) -> WebhookInbox:
    return request.app.state.inbox


@router.post("/webhooks/payments", tags=["webhooks"], status_code=202)
async def receive_payment_result(
    webhook: Annotated[PaymentWebhook, Depends(read_signed_webhook)],
    inbox: Annotated[WebhookInbox, Depends(get_inbox)],
) -> dict[str, str]:
    await inbox.receive(webhook)
    return {"status": "accepted"}
