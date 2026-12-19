"""HTTP endpoints of the Inventory Service."""

import re
import uuid
from dataclasses import asdict
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query, Request
from fastapi.responses import JSONResponse
from syncbridge_common.auth import require_caller
from syncbridge_common.errors import AppError, error_response
from syncbridge_common.pagination import decode_cursor, encode_cursor

from inventory_service.models import (
    Deduction,
    DeductionNotFound,
    IdempotencyConflict,
    InsufficientStock,
    InventoryError,
    Movement,
    Product,
    ProductNotFound,
    Shortage,
    SkuExists,
    StockLimitExceeded,
)
from inventory_service.schemas import (
    SKU_PATTERN,
    AdjustStock,
    CreateProduct,
    DeductionResponse,
    DeductStock,
    Item,
    MovementPage,
    MovementResponse,
    ProductPage,
    ProductResponse,
    ShortageResponse,
    Sku,
    UpdateProduct,
)
from inventory_service.service import InventoryService, MovementPosition

CLIENT = "external-client"
ENGINE = "integration-engine"
MAX_LOOKUP = 50

ERRORS = {
    ProductNotFound: (404, "PRODUCT_NOT_FOUND", "The product does not exist."),
    DeductionNotFound: (404, "DEDUCTION_NOT_FOUND", "This order has no stock deduction."),
    SkuExists: (409, "SKU_EXISTS", "Another product uses this SKU."),
    IdempotencyConflict: (
        409,
        "IDEMPOTENCY_CONFLICT",
        "This key was already used for a different request.",
    ),
    InsufficientStock: (
        409,
        "INSUFFICIENT_STOCK",
        "One or more items are not available in the requested quantity.",
    ),
    StockLimitExceeded: (409, "STOCK_LIMIT_EXCEEDED", "The stock would be too large to record."),
}


async def handle_inventory_error(request: Request, error: InventoryError) -> JSONResponse:
    shortages: list[Shortage] = getattr(error, "shortages", [])
    return error_response(*ERRORS[type(error)], [asdict(shortage) for shortage in shortages])


def parse_sku(sku: str) -> str:
    if not re.fullmatch(SKU_PATTERN, sku):
        raise ValueError("not a SKU")
    return sku


def parse_position(created_at: str, movement_id: str) -> MovementPosition:
    moment = datetime.fromisoformat(created_at)
    if moment.tzinfo is None:
        raise ValueError("the time has no zone")
    return moment, str(uuid.UUID(movement_id))


def parse_skus(skus: str) -> list[str]:
    try:
        parsed = [parse_sku(sku) for sku in skus.split(",")]
    except ValueError:
        raise AppError(422, "INVALID_SKUS", "The list contains an invalid SKU.") from None
    if len(parsed) > MAX_LOOKUP:
        raise AppError(422, "INVALID_SKUS", f"At most {MAX_LOOKUP} SKUs can be looked up at once.")
    return parsed


def to_response(deduction: Deduction) -> DeductionResponse:
    shortages = [ShortageResponse.model_validate(shortage) for shortage in deduction.shortages]
    return DeductionResponse(
        order_id=deduction.order_id,
        status=deduction.status,
        items=[Item(sku=sku, quantity=count) for sku, count in sorted(deduction.items.items())],
        rejection_details=shortages or None,
        created_at=deduction.created_at,
    )


def get_service(request: Request) -> InventoryService:
    return request.app.state.inventory


Service = Annotated[InventoryService, Depends(get_service)]
Limit = Annotated[int, Query(ge=1, le=100)]
Cursor = Annotated[str | None, Query(max_length=200)]
for_client = [Depends(require_caller(CLIENT))]
for_engine = [Depends(require_caller(ENGINE))]
for_any_caller = [Depends(require_caller())]
router = APIRouter(prefix="/api/v1")


@router.post(
    "/products",
    tags=["products"],
    status_code=201,
    response_model=ProductResponse,
    dependencies=for_client,
)
async def create_product(body: CreateProduct, service: Service) -> Product:
    return await service.create_product(**body.model_dump())


@router.get("/products", tags=["products"], dependencies=for_any_caller)
async def list_products(
    service: Service,
    skus: Annotated[
        str | None, Query(description="Up to 50 SKUs separated by commas. Unknown ones are omitted")
    ] = None,
    limit: Limit = 20,
    cursor: Cursor = None,
) -> ProductPage:
    if skus is not None:
        products, last = await service.find_products(parse_skus(skus)), None
    else:
        after = decode_cursor(cursor, parse_sku) if cursor else None
        products, last = await service.list_products(limit, after)
    return ProductPage(
        items=[ProductResponse.model_validate(product) for product in products],
        next_cursor=encode_cursor(last) if last else None,
    )


@router.get(
    "/products/{sku}",
    tags=["products"],
    response_model=ProductResponse,
    dependencies=for_any_caller,
)
async def read_product(sku: Sku, service: Service) -> Product:
    return await service.get_product(sku)


@router.patch(
    "/products/{sku}",
    tags=["products"],
    response_model=ProductResponse,
    dependencies=for_client,
)
async def update_product(sku: Sku, body: UpdateProduct, service: Service) -> Product:
    return await service.update_product(sku, body.model_dump(exclude_unset=True))


@router.post(
    "/products/{sku}/stock-adjustments",
    tags=["stock"],
    status_code=201,
    response_model=MovementResponse,
    dependencies=for_client,
)
async def adjust_stock(
    sku: Sku,
    body: AdjustStock,
    service: Service,
    idempotency_key: Annotated[str, Header(min_length=1, max_length=100)],
) -> Movement:
    return await service.adjust_stock(sku, body.quantity_delta, body.reason, idempotency_key)


@router.get("/products/{sku}/stock-movements", tags=["stock"], dependencies=for_client)
async def list_movements(
    sku: Sku, service: Service, limit: Limit = 20, cursor: Cursor = None
) -> MovementPage:
    after = decode_cursor(cursor, parse_position) if cursor else None
    movements, last = await service.list_movements(sku, limit, after)
    return MovementPage(
        items=[MovementResponse.model_validate(movement) for movement in movements],
        next_cursor=encode_cursor(last[0].isoformat(), last[1]) if last else None,
    )


@router.post("/stock-deductions", tags=["stock"], dependencies=for_engine)
async def deduct_stock(body: DeductStock, service: Service) -> DeductionResponse:
    items = {item.sku: item.quantity for item in body.items}
    deduction = await service.deduct(str(body.order_id), items)
    # Raised here, after saving: raising inside the transaction would undo the saved rejection.
    if deduction.status == "rejected":
        raise InsufficientStock(deduction.shortages)
    return to_response(deduction)


@router.get("/stock-deductions/{order_id}", tags=["stock"], dependencies=for_engine)
async def read_deduction(order_id: uuid.UUID, service: Service) -> DeductionResponse:
    return to_response(await service.get_deduction(str(order_id)))
