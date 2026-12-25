"""HTTP endpoints of the Notification Service. Only the Integration Engine may use them."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from syncbridge_common.auth import require_caller
from syncbridge_common.context import accept_or_create_correlation_id, get_correlation_id

from notification_service.schemas import NotificationList, NotificationResponse, Notify
from notification_service.service import NotificationService


def get_service(request: Request) -> NotificationService:
    return request.app.state.notifications


Service = Annotated[NotificationService, Depends(get_service)]
router = APIRouter(
    prefix="/api/v1/notifications",
    tags=["notifications"],
    dependencies=[Depends(require_caller("integration-engine"))],
)


@router.post("", status_code=202)
async def notify(body: Notify, service: Service, response: Response) -> NotificationResponse:
    """202 when stored for sending, 200 when the same order and kind was already asked for."""
    record, is_new = await service.accept(
        str(body.order_id),
        str(body.customer_id),
        body.kind,
        body.total_minor,
        body.currency,
        body.reason,
        body.refunded,
        body.tracking_number,
        accept_or_create_correlation_id(get_correlation_id()),
    )
    if not is_new:
        response.status_code = 200
    return NotificationResponse.model_validate(record)


@router.get("")
async def list_notifications(order_id: uuid.UUID, service: Service) -> NotificationList:
    records = await service.list_for_order(str(order_id))
    return NotificationList(items=[NotificationResponse.model_validate(r) for r in records])
