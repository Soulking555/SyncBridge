"""Behaviour that needs no database."""

import asyncio
import uuid

import pytest
from fastapi.testclient import TestClient
from payment_service.main import build_app
from payment_service.settings import PaymentSettings
from payment_service.worker import repeat
from pydantic import SecretStr, ValidationError
from syncbridge_common.settings import ConfigurationError, load_settings

KEYS = {"external-client": "c" * 32, "order-service": "o" * 32, "integration-engine": "e" * 32}
ID = str(uuid.uuid4())
PAYMENT = {
    "order_id": ID,
    "amount_minor": 499800,
    "currency": "INR",
    "payment_token": "tok_success",
}


def make_settings(**changes) -> PaymentSettings:
    """Points at a port where nothing listens."""
    values = {
        "api_keys": {name: SecretStr(key) for name, key in KEYS.items()},
        "database_url": SecretStr("postgresql+asyncpg://user:secret@127.0.0.1:1/payments_db"),
        "connect_timeout_seconds": 0.5,
        "webhook_url": "http://127.0.0.1:1/webhook",
        "webhook_secret": SecretStr("w" * 32),
    }
    return PaymentSettings(**values | changes)


@pytest.fixture
def client() -> TestClient:
    """Startup is not run, so nothing works in the background."""
    return TestClient(build_app(make_settings()))


def call(client, method, path, caller="integration-engine", **kwargs):
    headers = {"X-API-Key": KEYS[caller]} if caller else {}
    return client.request(method, f"/api/v1{path}", headers=headers, **kwargs)


ENDPOINTS = [
    ("POST", "/payments", PAYMENT),
    ("GET", f"/payments?order_id={ID}", None),
    ("GET", f"/payments/{ID}", None),
    ("POST", f"/payments/{ID}/refund", None),
]


@pytest.mark.parametrize(("method", "path", "body"), ENDPOINTS)
def test_only_the_engine_gets_past_authentication(client, method, path, body):
    assert call(client, method, path, None, json=body).status_code == 401
    for caller in ("external-client", "order-service"):
        assert call(client, method, path, caller, json=body).status_code == 403
    # 503 shows that the Engine reached the database, which is unreachable here.
    assert call(client, method, path, json=body).status_code == 503


@pytest.mark.parametrize(
    "change",
    [
        {"amount_minor": 0},
        {"amount_minor": -1},
        {"amount_minor": 10**12 + 1},
        {"amount_minor": 1.5},
        {"amount_minor": "100"},
        {"currency": "USD"},
        {"order_id": "1"},
        {"payment_token": "4111111111111111"},
        {"payment_token": "tok_" + "a" * 29},
        {"card_number": "4111111111111111"},
    ],
)
def test_invalid_payment_is_rejected(client, change):
    response = call(client, "POST", "/payments", json=PAYMENT | change)
    assert response.status_code == 422
    assert "4111111111111111" not in response.text


@pytest.mark.parametrize("path", ["/payments", "/payments?order_id=1", "/payments/1"])
def test_invalid_lookup_is_rejected(client, path):
    assert call(client, "GET", path).status_code == 422


def test_readiness_depends_on_the_database(client):
    response = client.get("/health/ready")
    assert response.status_code == 503
    assert response.json()["checks"] == {"postgresql": "unavailable"}


@pytest.mark.parametrize("secret", ["short", "change-me" + "x" * 32])
def test_unsafe_webhook_secret_is_refused(secret):
    with pytest.raises(ValidationError):
        make_settings(webhook_secret=SecretStr(secret))


def test_missing_settings_stop_startup_and_are_named(monkeypatch):
    for name in ("DATABASE_URL", "WEBHOOK_URL", "WEBHOOK_SECRET"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("API_KEYS", f'{{"integration-engine": "{"e" * 32}"}}')
    with pytest.raises(ConfigurationError, match=r"DATABASE_URL.*WEBHOOK_URL.*WEBHOOK_SECRET"):
        load_settings(PaymentSettings)


def test_background_work_continues_after_a_failure():
    calls = []

    async def work():
        calls.append(len(calls))
        if len(calls) < 3:
            raise ConnectionError

    async def run():
        task = asyncio.create_task(repeat("Test work", work, 0.01))
        await asyncio.sleep(0.3)
        task.cancel()

    asyncio.run(run())
    assert len(calls) > 3
