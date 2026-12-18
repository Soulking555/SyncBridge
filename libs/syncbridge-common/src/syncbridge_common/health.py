"""Health endpoints for containers and monitoring."""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Mapping

from fastapi import APIRouter
from fastapi.responses import JSONResponse

ReadinessCheck = Callable[[], Awaitable[None]]
"""Returns if the dependency is reachable; raises if it is not."""

logger = logging.getLogger(__name__)


async def run_check(name: str, check: ReadinessCheck, timeout_seconds: float) -> str:
    try:
        async with asyncio.timeout(timeout_seconds):
            await check()
    except Exception as error:
        logger.warning(
            "Dependency unavailable",
            extra={"dependency": name, "error_type": type(error).__name__},
        )
        return "unavailable"
    return "ok"


def create_health_router(checks: Mapping[str, ReadinessCheck], timeout_seconds: float) -> APIRouter:
    router = APIRouter(prefix="/health", tags=["health"])

    @router.get("/live")
    async def live() -> dict[str, str]:
        return {"status": "ok"}

    @router.get("/ready")
    async def ready() -> JSONResponse:
        results = await asyncio.gather(
            *(run_check(name, check, timeout_seconds) for name, check in checks.items())
        )
        is_ready = all(result == "ok" for result in results)
        return JSONResponse(
            {
                "status": "ok" if is_ready else "unavailable",
                "checks": dict(zip(checks, results, strict=True)),
            },
            status_code=200 if is_ready else 503,
        )

    return router
