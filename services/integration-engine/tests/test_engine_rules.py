"""Behaviour that needs no database or broker."""

import asyncio
import json
import time
import uuid

import httpx2
import pytest
from fastapi.testclient import TestClient
from integration_engine.clients import ServiceClients
from integration_engine.consumer import EventConsumer
from integration_engine.main import build_app
from integration_engine.models import (
    CannotProcess,
    InsufficientStock,
    ServiceCallFailed,
    TemporaryFailure,
)
from integration_engine.sessions import Sessions, is_correct_password
from integration_engine.settings import ApiSettings, WorkerSettings
from pydantic import SecretStr
from syncbridge_common.rabbitmq import PublishError
from syncbridge_common.settings import ConfigurationError, load_settings
from syncbridge_common.webhooks import SIGNATURE_HEADER, sign

SECRET = "w" * 32
PASSWORD = "p" * 32
OPERATOR_SETTINGS = {
    "operator_password": SecretStr(PASSWORD),
    "session_secret": SecretStr("s" * 32),
    "service_api_key": SecretStr("e" * 32),
    "order_service_url": "http://127.0.0.1:1",
    "customer_service_url": "http://127.0.0.1:1",
    "payment_service_url": "http://127.0.0.1:1",
    "inventory_service_url": "http://127.0.0.1:1",
    "notification_service_url": "http://127.0.0.1:1",
    "shipping_service_url": "http://127.0.0.1:1",
    "redis_url": SecretStr("redis://:secret@127.0.0.1:1/0"),
    "secure_cookies": False,
}
ID = str(uuid.uuid4())
WEBHOOK = {
    "event_id": ID,
    "event_type": "payment.succeeded",
    "occurred_at": "2026-12-18T10:00:01Z",
    "correlation_id": ID,
    "data": {
        "payment_id": ID,
        "order_id": ID,
        "amount_minor": 499800,
        "currency": "INR",
        "failure_code": None,
    },
}


@pytest.fixture
def client() -> TestClient:
    """Points at ports where nothing listens."""
    settings = ApiSettings(
        api_keys={"external-client": SecretStr("c" * 32)},
        database_url=SecretStr("postgresql+asyncpg://user:secret@127.0.0.1:1/integration_db"),
        rabbitmq_url=SecretStr("amqp://user:secret@127.0.0.1:1/"),
        connect_timeout_seconds=0.5,
        webhook_secret=SecretStr(SECRET),
        **OPERATOR_SETTINGS,
    )
    return TestClient(build_app(settings))


def send(client, body: bytes, signature: str | None):
    headers = {SIGNATURE_HEADER: signature} if signature is not None else {}
    return client.post("/api/v1/webhooks/payments", content=body, headers=headers)


def test_correctly_signed_webhook_gets_past_the_checks(client):
    body = json.dumps(WEBHOOK).encode()
    # 503 shows that it reached the database, which is unreachable here.
    assert send(client, body, sign(SECRET, body)).status_code == 503


@pytest.mark.parametrize(
    "make_signature",
    [
        lambda body: None,
        lambda body: "nonsense",
        lambda body: sign("x" * 32, body),
        lambda body: sign(SECRET, body + b" "),
        lambda body: sign(SECRET, body, time.time() - 301),
    ],
    ids=["missing", "unreadable", "wrong secret", "changed body", "old"],
)
def test_webhook_without_a_valid_signature_is_refused(client, make_signature):
    body = json.dumps(WEBHOOK).encode()
    response = send(client, body, make_signature(body))
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "INVALID_SIGNATURE"


@pytest.mark.parametrize(
    "change", [{"event_type": "order.created"}, {"event_id": "1"}, {"data": {}}, {"extra": 1}]
)
def test_signed_webhook_with_invalid_content_is_refused(client, change):
    body = json.dumps(WEBHOOK | change).encode()
    assert send(client, body, sign(SECRET, body)).status_code == 422


def test_huge_webhook_is_refused(client):
    body = b" " * 100_000
    assert send(client, body, sign(SECRET, body)).status_code == 413


def test_readiness_depends_on_the_database_and_rabbitmq(client):
    response = client.get("/health/ready")
    assert response.status_code == 503
    assert response.json()["checks"] == {"postgresql": "unavailable", "rabbitmq": "unavailable"}


@pytest.mark.parametrize("settings", [ApiSettings, WorkerSettings])
def test_missing_settings_stop_startup_and_are_named(monkeypatch, settings):
    for name in ("DATABASE_URL", "RABBITMQ_URL", "API_KEYS", "SERVICE_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(ConfigurationError, match=r"DATABASE_URL.*RABBITMQ_URL"):
        load_settings(settings)


# Calls to the other services


def deduct(answer):
    def respond(request):
        if isinstance(answer, Exception):
            raise answer
        return answer

    async def run():
        urls = dict.fromkeys(
            ("order", "customer", "payment", "inventory", "notification", "shipping"),
            "http://service",
        )
        async with httpx2.AsyncClient(transport=httpx2.MockTransport(respond)) as http:
            await ServiceClients(http, **urls).deduct_stock(ID, {"KB-001": 1})

    asyncio.run(run())


def error(status, code):
    return httpx2.Response(status, json={"error": {"code": code, "message": "Private Name"}})


def test_insufficient_stock_is_told_apart_from_other_conflicts():
    with pytest.raises(InsufficientStock):
        deduct(error(409, "INSUFFICIENT_STOCK"))
    with pytest.raises(ServiceCallFailed, match="409 IDEMPOTENCY_CONFLICT"):
        deduct(error(409, "IDEMPOTENCY_CONFLICT"))


@pytest.mark.parametrize(
    "answer",
    [
        httpx2.ConnectError("Private Name"),
        httpx2.ReadTimeout("Private Name"),
        error(503, "Private Name"),
        httpx2.Response(500, text="Private Name"),
        httpx2.Response(409, json=["Private Name"]),
    ],
)
def test_failed_call_is_described_without_private_data(answer):
    with pytest.raises(ServiceCallFailed) as failure:
        deduct(answer)
    assert str(failure.value)
    assert "Private" not in str(failure.value)


@pytest.mark.parametrize(
    ("answer", "is_temporary"),
    [
        (httpx2.ConnectError(""), True),
        (httpx2.ReadTimeout(""), True),
        (error(429, "TOO_MANY"), True),
        (error(500, "INTERNAL_ERROR"), True),
        (error(503, "DEPENDENCY_UNAVAILABLE"), True),
        (error(401, "UNAUTHORIZED"), False),
        (error(404, "NOT_FOUND"), False),
        (error(409, "IDEMPOTENCY_CONFLICT"), False),
        (error(422, "VALIDATION_ERROR"), False),
    ],
)
def test_only_failures_that_may_pass_are_temporary(answer, is_temporary):
    with pytest.raises(ServiceCallFailed) as failure:
        deduct(answer)
    assert isinstance(failure.value, TemporaryFailure) == is_temporary


# What happens to a message


class FakeMessage:
    routing_key, message_id = "order.created", ID
    body = json.dumps(WEBHOOK | {"source": "test"}).encode()

    def __init__(self, attempt: int) -> None:
        self.headers = {"x-attempt": attempt}
        self.answers: list[str] = []

    async def ack(self):
        self.answers.append("done")

    async def nack(self, requeue):
        assert requeue
        self.answers.append("back to the queue")


@pytest.mark.parametrize(
    ("problem", "attempt", "answers"),
    [
        (None, 1, ["done"]),
        (ConnectionRefusedError(), 1, ["back to the queue"]),
        (TimeoutError(), 1, ["back to the queue"]),
        (PublishError(), 1, ["back to the queue"]),
        (TemporaryFailure(), 1, ["wait 5", "done"]),
        (TemporaryFailure(), 2, ["wait 30", "done"]),
        (TemporaryFailure(), 3, ["set aside", "done"]),
        (CannotProcess(), 1, ["set aside", "done"]),
        (ServiceCallFailed(), 1, ["set aside", "done"]),
        (KeyError(), 1, ["set aside", "done"]),
    ],
)
@pytest.mark.parametrize("can_store", [True, False])
def test_message_is_kept_somewhere_before_it_is_acknowledged(problem, attempt, answers, can_store):
    async def handle(event, is_last_attempt):
        assert is_last_attempt == (attempt == 3)
        if problem:
            raise problem

    message = FakeMessage(attempt)

    def keep(answer):
        async def store(*_):
            if not can_store:
                raise ConnectionError
            message.answers.append(answer)

        return store

    consumer = EventConsumer(
        "amqp://unused", handle, None, messages_at_once=1, retry_seconds=0, retry_delays=[5, 30]
    )
    consumer.send_later = [keep("wait 5"), keep("wait 30")]
    consumer.set_aside = keep("set aside")
    asyncio.run(consumer._on_message("integration.order-created", message))
    stored = len(answers) == 1 or can_store
    assert message.answers == (answers if stored else ["back to the queue"])


# Operators


OPERATOR_ENDPOINTS = [
    ("POST", "/api/v1/auth/logout"),
    ("GET", "/api/v1/auth/me"),
    ("GET", "/api/v1/monitoring/summary"),
    ("GET", "/api/v1/monitoring/services"),
    ("GET", "/api/v1/workflows"),
    ("GET", f"/api/v1/workflows/{ID}"),
    ("GET", f"/api/v1/workflows/{ID}/shipment"),
    ("GET", "/api/v1/failed-messages"),
    ("POST", f"/api/v1/failed-messages/{ID}/retry"),
    ("GET", "/api/v1/demo/options"),
    ("POST", "/api/v1/demo/orders"),
]


@pytest.mark.parametrize(("method", "path"), OPERATOR_ENDPOINTS)
@pytest.mark.parametrize(
    "token",
    [
        None,
        "nonsense",
        Sessions("x" * 32, 60).create("operator"),
        Sessions("s" * 32, -1).create("operator"),
    ],
    ids=["none", "unreadable", "wrong secret", "expired"],
)
def test_operator_endpoint_needs_a_valid_session(client, method, path, token):
    if token:
        client.cookies.set("syncbridge_session", token)
    # A service's API key is no substitute for a session.
    response = client.request(method, path, headers={"X-API-Key": "c" * 32})
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "UNAUTHENTICATED"


def test_unsigned_session_is_refused():
    """A token that names no algorithm must not be accepted."""
    import base64

    def part(data):
        return base64.urlsafe_b64encode(json.dumps(data).encode()).rstrip(b"=").decode()

    unsigned = f"{part({'alg': 'none', 'typ': 'JWT'})}.{part({'sub': 'operator'})}."
    assert Sessions("s" * 32, 60).read(unsigned) is None


def login(client, password=PASSWORD, username="operator"):
    return client.post("/api/v1/auth/login", json={"username": username, "password": password})


def test_operator_signs_in_with_a_protected_cookie(client):
    response = login(client)
    assert response.status_code == 200
    assert response.json()["username"] == "operator"
    cookie = response.headers["set-cookie"].lower()
    for part in ("syncbridge_session=", "httponly", "samesite=strict", "path=/", "max-age=3600"):
        assert part in cookie
    assert "secure" not in cookie
    me = client.get("/api/v1/auth/me")
    assert me.status_code == 200
    assert me.json()["username"] == "operator"
    assert client.post("/api/v1/auth/logout").status_code == 204
    assert client.get("/api/v1/auth/me").status_code == 401


def test_cookie_is_secure_unless_switched_off():
    without = {key: value for key, value in OPERATOR_SETTINGS.items() if key != "secure_cookies"}
    settings = ApiSettings(
        api_keys={"external-client": SecretStr("c" * 32)},
        database_url=SecretStr("postgresql+asyncpg://user:secret@127.0.0.1:1/integration_db"),
        rabbitmq_url=SecretStr("amqp://user:secret@127.0.0.1:1/"),
        webhook_secret=SecretStr(SECRET),
        **without,
    )
    assert settings.secure_cookies
    response = login(TestClient(build_app(settings), base_url="https://testserver"))
    assert "secure" in response.headers["set-cookie"].lower()


@pytest.mark.parametrize(
    ("username", "password"),
    [("operator", "wrong"), ("someone", PASSWORD), ("Operator", PASSWORD), ("operator", "")],
)
def test_wrong_credentials_are_refused_without_saying_which(client, username, password):
    response = login(client, password, username)
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "INVALID_CREDENTIALS"
    assert "set-cookie" not in response.headers


def test_sign_in_still_works_without_redis(client):
    """Redis is unreachable here, so failures cannot be counted."""
    for _ in range(8):
        assert login(client, "wrong").status_code == 401
    assert login(client).status_code == 200


def test_password_is_compared_as_a_salted_hash():
    import hashlib

    salt = b"0" * 16
    stored = hashlib.scrypt(PASSWORD.encode(), salt=salt, n=2**14, r=8, p=1)
    assert is_correct_password(PASSWORD, salt, stored)
    assert not is_correct_password(PASSWORD + "x", salt, stored)


def test_weak_operator_password_stops_startup(monkeypatch):
    monkeypatch.setenv("OPERATOR_PASSWORD", "short")
    with pytest.raises(ConfigurationError, match="OPERATOR_PASSWORD"):
        load_settings(ApiSettings)
