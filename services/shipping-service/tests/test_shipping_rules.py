"""Behaviour that needs no database or RabbitMQ."""

import re
import uuid

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from shipping_service.main import build_app
from shipping_service.service import next_status, tracking_number
from shipping_service.settings import ShippingSettings
from syncbridge_common.settings import ConfigurationError, load_settings

KEYS = {"external-client": "c" * 32, "integration-engine": "e" * 32}
ID = str(uuid.uuid4())
SHIPMENT = {"order_id": ID, "customer_id": str(uuid.uuid4())}


def make_settings(**changes) -> ShippingSettings:
    """Points at ports where nothing listens."""
    values = {
        "api_keys": {name: SecretStr(key) for name, key in KEYS.items()},
        "database_url": SecretStr("postgresql+asyncpg://user:secret@127.0.0.1:1/shipping_db"),
        "rabbitmq_url": SecretStr("amqp://user:secret@127.0.0.1:1/"),
        "connect_timeout_seconds": 0.5,
    }
    return ShippingSettings(**values | changes)


@pytest.fixture
def client() -> TestClient:
    """Startup is not run, so nothing moves in the background."""
    return TestClient(build_app(make_settings()))


def call(client, method, path, caller="integration-engine", **kwargs):
    headers = {"X-API-Key": KEYS[caller]} if caller else {}
    return client.request(method, f"/api/v1{path}", headers=headers, **kwargs)


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("POST", "/shipments", SHIPMENT),
        ("GET", f"/shipments?order_id={ID}", None),
        ("GET", f"/shipments/{ID}", None),
    ],
)
def test_only_the_engine_gets_past_authentication(client, method, path, body):
    assert call(client, method, path, None, json=body).status_code == 401
    assert call(client, method, path, "external-client", json=body).status_code == 403
    # 503 shows that the Engine reached the database, which is unreachable here.
    assert call(client, method, path, json=body).status_code == 503


@pytest.mark.parametrize(
    "change", [{"order_id": "not-a-uuid"}, {"address": "1 Main Road"}, {"customer_id": None}]
)
def test_invalid_shipment_is_rejected(client, change):
    assert call(client, "POST", "/shipments", json=SHIPMENT | change).status_code == 422


def test_missing_settings_stop_startup_and_are_named(monkeypatch):
    monkeypatch.delenv("RABBITMQ_URL", raising=False)
    with pytest.raises(ConfigurationError, match="RABBITMQ_URL"):
        load_settings(ShippingSettings)


def test_a_parcel_is_packed_then_shipped_then_delivered():
    assert next_status("preparing") == "packed"
    assert next_status("packed") == "shipped"
    assert next_status("shipped") == "delivered"
    assert next_status("delivered") is None


def test_tracking_numbers_look_real_and_differ():
    numbers = {tracking_number() for _ in range(100)}
    assert len(numbers) == 100
    assert all(re.fullmatch(r"SB\d{10}IN", number) for number in numbers)
