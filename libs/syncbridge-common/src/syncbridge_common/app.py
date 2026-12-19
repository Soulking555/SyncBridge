"""Builds a FastAPI application with the behaviour every service shares."""

from collections.abc import Mapping

from fastapi import FastAPI
from starlette.types import Lifespan

from syncbridge_common.errors import register_error_handlers
from syncbridge_common.health import ReadinessCheck, create_health_router
from syncbridge_common.logging import configure_logging
from syncbridge_common.middleware import RequestContextMiddleware
from syncbridge_common.settings import ServiceSettings


def create_app(
    settings: ServiceSettings,
    *,
    readiness_checks: Mapping[str, ReadinessCheck] | None = None,
    readiness_timeout: float = 2.0,
    lifespan: Lifespan[FastAPI] | None = None,
) -> FastAPI:
    configure_logging(settings.service_name, settings.log_level)
    app = FastAPI(title=settings.service_name, lifespan=lifespan)
    app.state.api_keys = settings.api_keys
    app.add_middleware(RequestContextMiddleware)
    register_error_handlers(app)
    app.include_router(create_health_router(readiness_checks or {}, readiness_timeout))
    return app
