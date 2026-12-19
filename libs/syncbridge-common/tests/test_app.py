import asyncio
import logging
import time
import uuid
from contextlib import asynccontextmanager
from typing import Annotated

import pytest
from fastapi import Depends, FastAPI, Header
from fastapi.testclient import TestClient
from pydantic import BaseModel, SecretStr
from syncbridge_common.app import create_app
from syncbridge_common.auth import require_caller
from syncbridge_common.context import get_correlation_id
from syncbridge_common.errors import AppError
from syncbridge_common.settings import ServiceSettings

ENGINE_KEY = "e" * 32
CLIENT_KEY = "c" * 32


class Item(BaseModel):
    quantity: int


@pytest.fixture
def settings() -> ServiceSettings:
    return ServiceSettings(
        service_name="demo-service",
        api_keys={
            "integration-engine": SecretStr(ENGINE_KEY),
            "external-client": SecretStr(CLIENT_KEY),
        },
    )


@pytest.fixture(autouse=True)
def keep_logging_configuration():
    root = logging.getLogger()
    handlers, level = root.handlers[:], root.level
    yield
    root.handlers[:] = handlers
    root.setLevel(level)


def add_routes(app: FastAPI) -> None:
    @app.get("/any")
    async def any_caller(caller: Annotated[str, Depends(require_caller())]):
        return {"caller": caller, "correlation_id": get_correlation_id()}

    @app.get("/engine-only")
    async def engine_only(caller: Annotated[str, Depends(require_caller("integration-engine"))]):
        return {"caller": caller}

    @app.get("/conflict")
    async def conflict():
        raise AppError(409, "SKU_EXISTS", "The SKU already exists.", [{"sku": "KB-001"}])

    @app.get("/crash")
    async def crash():
        raise RuntimeError("postgresql://user:password@host")

    @app.post("/items")
    async def items(item: Item, idempotency_key: Annotated[str, Header()]):
        return item


@pytest.fixture
def client(settings) -> TestClient:
    app = create_app(settings)
    add_routes(app)
    return TestClient(app)


# Authentication


def test_known_caller_is_identified(client):
    response = client.get("/any", headers={"X-API-Key": CLIENT_KEY})
    assert response.status_code == 200
    assert response.json()["caller"] == "external-client"


@pytest.mark.parametrize(
    "headers",
    [{}, {"X-API-Key": "wrong"}, {"X-API-Key": "clé".encode()}],
    ids=["missing", "wrong", "non-ascii"],
)
def test_unknown_caller_is_rejected(client, headers):
    response = client.get("/any", headers=headers)
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "UNAUTHENTICATED"


def test_caller_without_permission_is_forbidden(client):
    assert client.get("/engine-only", headers={"X-API-Key": ENGINE_KEY}).status_code == 200

    response = client.get("/engine-only", headers={"X-API-Key": CLIENT_KEY})
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "FORBIDDEN"


# Correlation ID


def test_valid_correlation_id_is_kept(client):
    correlation_id = str(uuid.uuid4())
    response = client.get(
        "/any", headers={"X-API-Key": CLIENT_KEY, "X-Correlation-ID": correlation_id}
    )
    assert response.headers["X-Correlation-ID"] == correlation_id
    assert response.json()["correlation_id"] == correlation_id


@pytest.mark.parametrize("value", [None, "ada@example.com"])
def test_missing_or_invalid_correlation_id_is_replaced(client, value):
    headers = {"X-Correlation-ID": value} if value else {}
    returned = client.get("/health/live", headers=headers).headers["X-Correlation-ID"]
    assert str(uuid.UUID(returned)) == returned


# Errors


def test_application_error_uses_the_standard_format(client):
    response = client.get("/conflict")
    assert response.status_code == 409
    assert response.json() == {
        "error": {
            "code": "SKU_EXISTS",
            "message": "The SKU already exists.",
            "details": [{"sku": "KB-001"}],
            "correlation_id": response.headers["X-Correlation-ID"],
        }
    }


def test_unexpected_error_hides_detail_and_keeps_correlation_id(client):
    response = client.get("/crash")
    assert response.status_code == 500
    assert "password" not in response.text
    error = response.json()["error"]
    assert error["code"] == "INTERNAL_ERROR"
    assert error["correlation_id"] == response.headers["X-Correlation-ID"]


def test_unknown_route_uses_the_standard_format(client):
    response = client.get("/missing")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"


def test_invalid_field_returns_422_without_echoing_input(client):
    response = client.post(
        "/items", json={"quantity": "private-value"}, headers={"Idempotency-Key": "k"}
    )
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "VALIDATION_FAILED"
    assert error["details"][0]["field"] == "body.quantity"
    assert "private-value" not in response.text


def test_missing_header_returns_400(client):
    response = client.post("/items", json={"quantity": 1})
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "MISSING_HEADER"


def test_malformed_json_returns_400(client):
    response = client.post(
        "/items",
        content="{broken",
        headers={"Idempotency-Key": "k", "Content-Type": "application/json"},
    )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "MALFORMED_REQUEST"


# Health


async def healthy() -> None:
    return None


async def broken() -> None:
    raise ConnectionError("secret-host:5432")


async def hanging() -> None:
    await asyncio.sleep(30)


def test_live_needs_no_key_and_ignores_dependencies(settings):
    client = TestClient(create_app(settings, readiness_checks={"database": broken}))
    response = client.get("/health/live")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_ready_when_all_dependencies_respond(settings):
    client = TestClient(create_app(settings, readiness_checks={"database": healthy}))
    response = client.get("/health/ready")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "checks": {"database": "ok"}}


def test_not_ready_when_a_dependency_fails_or_hangs(settings):
    app = create_app(
        settings,
        readiness_checks={"database": healthy, "broker": broken, "cache": hanging},
        readiness_timeout=0.05,
    )
    started = time.monotonic()
    response = TestClient(app).get("/health/ready")

    assert time.monotonic() - started < 5
    assert response.status_code == 503
    assert response.json() == {
        "status": "unavailable",
        "checks": {"database": "ok", "broker": "unavailable", "cache": "unavailable"},
    }


def test_lifespan_runs_around_the_application(settings):
    events = []

    @asynccontextmanager
    async def lifespan(app):
        events.append("start")
        yield
        events.append("stop")

    with TestClient(create_app(settings, lifespan=lifespan)):
        assert events == ["start"]
    assert events == ["start", "stop"]
