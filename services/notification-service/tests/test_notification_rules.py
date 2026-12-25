"""Behaviour that needs no database or mail server."""

import uuid

import pytest
from fastapi.testclient import TestClient
from notification_service.email import compose
from notification_service.main import build_app
from notification_service.models import Notification
from notification_service.settings import NotificationSettings
from pydantic import SecretStr
from syncbridge_common.settings import ConfigurationError, load_settings

KEYS = {"external-client": "c" * 32, "integration-engine": "e" * 32}
ID = str(uuid.uuid4())
REQUEST = {
    "order_id": ID,
    "customer_id": str(uuid.uuid4()),
    "kind": "order_confirmed",
    "total_minor": 249900,
    "currency": "INR",
}


def make_settings(**changes) -> NotificationSettings:
    """Points at ports where nothing listens."""
    values = {
        "api_keys": {name: SecretStr(key) for name, key in KEYS.items()},
        "database_url": SecretStr("postgresql+asyncpg://user:secret@127.0.0.1:1/notifications_db"),
        "connect_timeout_seconds": 0.5,
        "customer_service_url": "http://127.0.0.1:1",
        "service_api_key": SecretStr("n" * 32),
    }
    return NotificationSettings(**values | changes)


@pytest.fixture
def client() -> TestClient:
    """Startup is not run, so nothing is sent in the background."""
    return TestClient(build_app(make_settings()))


def call(client, method, path, caller="integration-engine", **kwargs):
    headers = {"X-API-Key": KEYS[caller]} if caller else {}
    return client.request(method, f"/api/v1{path}", headers=headers, **kwargs)


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [("POST", "/notifications", REQUEST), ("GET", f"/notifications?order_id={ID}", None)],
)
def test_only_the_engine_gets_past_authentication(client, method, path, body):
    assert call(client, method, path, None, json=body).status_code == 401
    assert call(client, method, path, "external-client", json=body).status_code == 403
    # 503 shows that the Engine reached the database, which is unreachable here.
    assert call(client, method, path, json=body).status_code == 503


@pytest.mark.parametrize(
    "change",
    [
        {"kind": "order_lost"},
        {"total_minor": 0},
        {"currency": "inr"},
        {"order_id": "not-a-uuid"},
        {"email": "someone@example.com"},
        {"reason": "x" * 65},
    ],
)
def test_invalid_request_is_rejected(client, change):
    assert call(client, "POST", "/notifications", json=REQUEST | change).status_code == 422


def test_missing_settings_stop_startup_and_are_named(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(ConfigurationError, match="DATABASE_URL"):
        load_settings(NotificationSettings)


def notification(**changes) -> Notification:
    values = {
        "id": "8f9b6f0e-0000-4000-8000-000000000001",
        "order_id": "3fa85f64-5717-4562-b3fc-2c963f66afa6",
        "customer_id": ID,
        "kind": "order_confirmed",
        "total_minor": 249900,
        "currency": "INR",
        "reason": None,
        "refunded": False,
        "attempts": 1,
        "tracking_number": None,
    }
    return Notification(**values | changes)


def test_confirmation_email_names_the_customer_order_and_total():
    message = compose(notification(), "Asha Rao", "asha@example.com", "shop@example.com")
    assert message["To"] == "asha@example.com"
    assert message["From"] == "shop@example.com"
    assert message["Subject"] == "Your order 3FA85F64 is confirmed"
    assert message["Message-ID"] == "<8f9b6f0e-0000-4000-8000-000000000001@syncbridge.local>"
    body = message.get_content()
    assert "Hello Asha Rao" in body
    assert "₹2,499.00" in body


@pytest.mark.parametrize(
    ("reason", "refunded", "expected"),
    [
        ("payment_declined", False, "payment was declined"),
        ("insufficient_stock", True, "₹2,499.00 has been refunded"),
    ],
)
def test_cancellation_email_explains_why(reason, refunded, expected):
    changes = {"kind": "order_cancelled", "reason": reason, "refunded": refunded}
    message = compose(notification(**changes), "Asha", "a@example.com", "shop@example.com")
    assert message["Subject"] == "Your order 3FA85F64 was cancelled"
    assert expected in message.get_content()


def test_large_amounts_use_indian_grouping():
    message = compose(notification(total_minor=1234567800), "A", "a@example.com", "s@example.com")
    assert "₹1,23,45,678.00" in message.get_content()


def test_shipped_email_gives_the_tracking_number():
    changes = {"kind": "order_shipped", "tracking_number": "SB0123456789IN"}
    message = compose(notification(**changes), "Asha", "a@example.com", "shop@example.com")
    assert message["Subject"] == "Your order 3FA85F64 is on its way"
    assert "SB0123456789IN" in message.get_content()


def test_delivered_email():
    message = compose(
        notification(kind="order_delivered"), "Asha", "a@example.com", "shop@example.com"
    )
    assert message["Subject"] == "Your order 3FA85F64 has been delivered"


@pytest.mark.parametrize("number", ["sb123", "SB 123456789", "X" * 33])
def test_invalid_tracking_number_is_rejected(client, number):
    body = REQUEST | {"kind": "order_shipped", "tracking_number": number}
    assert call(client, "POST", "/notifications", json=body).status_code == 422
