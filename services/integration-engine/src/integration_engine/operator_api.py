"""Endpoints for signed-in operators, used by the dashboard."""

import asyncio
import logging
import re
import uuid
from datetime import datetime, timedelta
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Header, Query, Request, Response
from fastapi.responses import JSONResponse
from syncbridge_common.errors import AppError, error_response
from syncbridge_common.pagination import decode_cursor, encode_cursor
from syncbridge_common.rabbitmq import PublishError

from integration_engine.models import OrderRefused, ServiceCallFailed
from integration_engine.operations import CannotRetry, NotFound, Operations
from integration_engine.operator_schemas import (
    DemoOptions,
    DemoOrder,
    FailedMessagePage,
    OperatorResponse,
    ServicesHealth,
    ShipmentView,
    SignIn,
    Summary,
    WorkflowDetail,
    WorkflowPage,
    WorkflowStatus,
)
from integration_engine.sessions import Operator, Sessions, SignInLimiter

COOKIE = "syncbridge_session"
MAX_WINDOW = timedelta(days=30)
UNITS = {"h": "hours", "d": "days"}

logger = logging.getLogger(__name__)

Limit = Annotated[int, Query(ge=1, le=100)]
Cursor = Annotated[str | None, Query(max_length=200)]


class OperatorAccess:
    """Everything the sign-in endpoints need, set once when the app is built."""

    def __init__(
        self, operator: Operator, sessions: Sessions, limiter: SignInLimiter, secure: bool
    ) -> None:
        self.operator, self.sessions, self.limiter = operator, sessions, limiter
        self.secure = secure


def get_access(request: Request) -> OperatorAccess:
    return request.app.state.operator_access


def get_operations(request: Request) -> Operations:
    return request.app.state.operations


Access = Annotated[OperatorAccess, Depends(get_access)]
Ops = Annotated[Operations, Depends(get_operations)]


async def require_operator(request: Request, access: Access) -> str:
    token = request.cookies.get(COOKIE)
    username = access.sessions.read(token) if token else None
    if username is None:
        raise AppError(401, "UNAUTHENTICATED", "Sign in first.")
    return username


Signed = Annotated[str, Depends(require_operator)]

sign_in = APIRouter(prefix="/api/v1/auth", tags=["operators"])
router = APIRouter(prefix="/api/v1", tags=["operators"], dependencies=[Depends(require_operator)])


@sign_in.post("/login", response_model=OperatorResponse)
async def login(body: SignIn, request: Request, access: Access) -> Response:
    address = request.client.host if request.client else "unknown"
    if seconds := await access.limiter.seconds_blocked(address):
        logger.warning("Sign-in blocked after repeated failures")
        return error_response(
            429,
            "TOO_MANY_ATTEMPTS",
            "Too many failed sign-ins. Try again later.",
            headers={"Retry-After": str(seconds)},
        )
    # Hashing takes a moment, so other requests go on meanwhile.
    if not await asyncio.to_thread(access.operator.accepts, body.username, body.password):
        await access.limiter.add_failure(address)
        logger.warning("Sign-in refused")
        raise AppError(401, "INVALID_CREDENTIALS", "The username or password is wrong.")
    await access.limiter.clear(address)
    response = JSONResponse({"username": access.operator.username})
    response.set_cookie(
        COOKIE,
        access.sessions.create(access.operator.username),
        max_age=int(access.sessions.lifetime.total_seconds()),
        path="/",
        httponly=True,
        samesite="strict",
        secure=access.secure,
    )
    logger.info("Operator signed in")
    return response


@sign_in.post("/logout", status_code=204)
async def logout(operator: Signed, access: Access) -> Response:
    response = Response(status_code=204)
    response.delete_cookie(COOKIE, path="/", httponly=True, samesite="strict", secure=access.secure)
    return response


@sign_in.get("/me")
async def me(operator: Signed) -> OperatorResponse:
    return OperatorResponse(username=operator)


# Monitoring


def parse_window(window: str) -> timedelta:
    match = re.fullmatch(r"([1-9][0-9]{0,2})([hd])", window)
    span = timedelta(**{UNITS[match[2]]: int(match[1])}) if match else None
    if span is None or span > MAX_WINDOW:
        raise AppError(
            422,
            "VALIDATION_FAILED",
            "The request is not valid.",
            [{"field": "query.window", "message": "Use hours or days up to 30d, such as 24h"}],
        )
    return span


@router.get("/monitoring/summary")
async def summary(operations: Ops, window: str = "24h") -> Summary:
    return Summary(window=window, **await operations.summarize(parse_window(window)))


@router.get("/monitoring/services")
async def services(operations: Ops) -> ServicesHealth:
    return ServicesHealth.model_validate({"services": await operations.check_services()})


# Workflows


def parse_position(started_at: str, workflow_id: str) -> tuple[datetime, str]:
    return datetime.fromisoformat(started_at), str(uuid.UUID(workflow_id))


def next_cursor(items: list[dict[str, Any]], limit: int, column: str) -> str | None:
    if len(items) < limit:
        return None
    last = items[-1]
    return encode_cursor(last[column].isoformat(), str(last["id"]))


@router.get("/workflows")
async def list_workflows(
    operations: Ops,
    status: WorkflowStatus | None = None,
    order_id: uuid.UUID | None = None,
    limit: Limit = 20,
    cursor: Cursor = None,
) -> WorkflowPage:
    after = decode_cursor(cursor, parse_position) if cursor else None
    items = await operations.list_workflows(
        limit, status=status, order_id=str(order_id) if order_id else None, after=after
    )
    return WorkflowPage.model_validate(
        {"items": items, "next_cursor": next_cursor(items, limit, "started_at")}
    )


@router.get("/workflows/{workflow_id}")
async def read_workflow(workflow_id: uuid.UUID, operations: Ops) -> WorkflowDetail:
    try:
        return WorkflowDetail.model_validate(await operations.get_workflow(str(workflow_id)))
    except NotFound:
        raise AppError(404, "NOT_FOUND", "No such workflow.") from None


@router.get("/workflows/{workflow_id}/shipment")
async def read_shipment(workflow_id: uuid.UUID, operations: Ops) -> ShipmentView:
    try:
        shipment = await operations.find_shipment(str(workflow_id))
    except NotFound:
        raise AppError(404, "NOT_FOUND", "No such workflow.") from None
    except ServiceCallFailed:
        raise AppError(503, "SERVICE_UNAVAILABLE", "The Shipping Service did not answer.") from None
    return ShipmentView(shipment=shipment)


# Failed messages


@router.get("/failed-messages")
async def list_failed_messages(
    operations: Ops,
    status: Literal["open", "retried"] | None = None,
    limit: Limit = 20,
    cursor: Cursor = None,
) -> FailedMessagePage:
    after = decode_cursor(cursor, parse_position) if cursor else None
    items = await operations.list_failed_messages(limit, status=status, after=after)
    return FailedMessagePage.model_validate(
        {"items": items, "next_cursor": next_cursor(items, limit, "failed_at")}
    )


@router.post("/failed-messages/{message_id}/retry")
async def retry(message_id: uuid.UUID, operator: Signed, operations: Ops) -> dict[str, Any]:
    try:
        return await operations.retry(str(message_id), operator)
    except NotFound:
        raise AppError(404, "NOT_FOUND", "No such failed message.") from None
    except CannotRetry as error:
        raise AppError(409, error.code, error.message) from None
    except PublishError:
        raise AppError(
            503, "QUEUE_UNAVAILABLE", "RabbitMQ did not take the message. Try again."
        ) from None


# Demo


@router.get("/demo/options")
async def demo_options(operations: Ops) -> DemoOptions:
    try:
        return DemoOptions.model_validate(await operations.demo_options())
    except ServiceCallFailed:
        raise AppError(
            503, "SERVICE_UNAVAILABLE", "The Customer or Inventory Service did not answer."
        ) from None


@router.post("/demo/orders", status_code=201)
async def place_demo_order(
    order: DemoOrder,
    operations: Ops,
    key: Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=100)],
) -> dict[str, Any]:
    try:
        return await operations.place_demo_order(order.model_dump(mode="json"), key)
    except OrderRefused as error:
        raise AppError(error.status_code, error.code, error.message, error.details) from None
    except ServiceCallFailed:
        raise AppError(503, "SERVICE_UNAVAILABLE", "The Order Service did not answer.") from None
