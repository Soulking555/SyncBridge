"""Gives each request a correlation ID, a log entry and a safe response if it crashes."""

import logging
import time

from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from syncbridge_common.context import (
    CORRELATION_ID_HEADER,
    accept_or_create_correlation_id,
    correlation_id_var,
)
from syncbridge_common.errors import error_response

logger = logging.getLogger(__name__)


class RequestContextMiddleware:
    """Crashes are handled here, not by Starlette's outer handler, which runs after the
    correlation ID has been cleared."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        header = Headers(scope=scope).get(CORRELATION_ID_HEADER)
        correlation_id = accept_or_create_correlation_id(header)
        token = correlation_id_var.set(correlation_id)
        started = time.perf_counter()
        status_code: int | None = None

        async def send_with_correlation_id(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = message["status"]
                MutableHeaders(scope=message)[CORRELATION_ID_HEADER] = correlation_id
            await send(message)

        try:
            try:
                await self.app(scope, receive, send_with_correlation_id)
            except Exception:
                logger.exception("Request failed unexpectedly")
                if status_code is not None:
                    raise  # Part of the response is already sent.
                response = error_response(500, "INTERNAL_ERROR", "An unexpected error occurred.")
                await response(scope, receive, send_with_correlation_id)
            # Health checks run every few seconds and would drown out other entries.
            level = logging.DEBUG if scope["path"].startswith("/health/") else logging.INFO
            logger.log(
                level,
                "Request completed",
                extra={
                    "method": scope["method"],
                    "path": scope["path"],
                    "status_code": status_code,
                    "duration_ms": round((time.perf_counter() - started) * 1000),
                },
            )
        finally:
            correlation_id_var.reset(token)
