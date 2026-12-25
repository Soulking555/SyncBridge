"""HTTP endpoints of the Shipping Service. Only the Integration Engine may use them."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse
from syncbridge_common.auth import require_caller
from syncbridge_common.context import accept_or_create_correlation_id, get_correlation_id
from syncbridge_common.errors import error_response

from shipping_service.models import ShipmentNotFound
from shipping_service.schemas import CreateShipment, ShipmentList, ShipmentResponse
from shipping_service.service import ShippingService


async def handle_not_found(request: Request, error: ShipmentNotFound) -> JSONResponse:
    return error_response(404, "SHIPMENT_NOT_FOUND", "The shipment does not exist.")


def get_service(request: Request) -> ShippingService:
    return request.app.state.shipping


Service = Annotated[ShippingService, Depends(get_service)]
router = APIRouter(
    prefix="/api/v1/shipments",
    tags=["shipments"],
    dependencies=[Depends(require_caller("integration-engine"))],
)


@router.post("", status_code=202)
async def create_shipment(
    body: CreateShipment, service: Service, response: Response
) -> ShipmentResponse:
    """202 when the parcel starts its journey, 200 when the order already had one."""
    shipment, is_new = await service.create(
        str(body.order_id),
        str(body.customer_id),
        accept_or_create_correlation_id(get_correlation_id()),
    )
    if not is_new:
        response.status_code = 200
    return ShipmentResponse.model_validate(shipment)


@router.get("")
async def find_shipments(order_id: uuid.UUID, service: Service) -> ShipmentList:
    shipment = await service.find_by_order(str(order_id))
    return ShipmentList(items=[ShipmentResponse.model_validate(shipment)] if shipment else [])


@router.get("/{shipment_id}")
async def read_shipment(shipment_id: uuid.UUID, service: Service) -> ShipmentResponse:
    return ShipmentResponse.model_validate(await service.get(str(shipment_id)))
