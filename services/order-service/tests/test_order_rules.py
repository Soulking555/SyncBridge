"""Behaviour that needs no database, broker or other service."""

import asyncio
import uuid

import pytest
from fastapi.testclient import TestClient
from order_service.main import build_app
from order_service.relay import OutboxRelay
from order_service.settings import OrderSettings
from pydantic import SecretStr
from syncbridge_common.events import Event
from syncbridge_common.settings import ConfigurationError, load_settings

KEYS = {"external-client": "c" * 32, "integration-engine": "e" * 32}
ID = str(uuid.uuid4())
ORDER = {
    "customer_id": ID,
    "items": [{"sku": "KB-001", "quantity": 2}],
    "payment_token": "tok_success",
}


@pytest.fixture
def client() -> TestClient:
    """Points at ports where nothing listens. Startup is not run."""
    settings = OrderSettings(
        api_keys={name: SecretStr(key) for name, key in KEYS.items()},
        service_api_key=SecretStr("o" * 32),
        mongo_url=SecretStr("mongodb://127.0.0.1:1/orders_db"),
        mongo_timeout_ms=100,
        rabbitmq_url=SecretStr("amqp://127.0.0.1:1/"),
        redis_url=SecretStr("redis://127.0.0.1:1/0"),
        customer_service_url="http://127.0.0.1:1",
        inventory_service_url="http://127.0.0.1:1",
    )
    return TestClient(build_app(settings))


def call(client, method, path, caller="external-client", **kwargs):
    headers = {"Idempotency-Key": "key-1"} | ({"X-API-Key": KEYS[caller]} if caller else {})
    return client.request(method, f"/api/v1{path}", headers=headers, **kwargs)


BOTH = set(KEYS)
ENDPOINTS = [
    ("POST", "/orders", ORDER, BOTH),
    ("GET", "/orders", None, BOTH),
    ("GET", f"/orders/{ID}", None, BOTH),
    ("PATCH", f"/orders/{ID}/status", {"status": "paid"}, {"integration-engine"}),
]


@pytest.mark.parametrize("caller", KEYS)
@pytest.mark.parametrize(("method", "path", "body", "allowed"), ENDPOINTS)
def test_only_permitted_callers_get_past_authentication(
    client, method, path, body, allowed, caller
):
    response = call(client, method, path, caller, json=body)
    # 503 shows that a permitted caller reached the database, which is unreachable here.
    assert response.status_code == (503 if caller in allowed else 403)


@pytest.mark.parametrize(("method", "path", "body", "allowed"), ENDPOINTS)
def test_a_key_is_required(client, method, path, body, allowed):
    assert call(client, method, path, caller=None, json=body).status_code == 401


def test_only_the_database_is_needed_to_be_ready(client):
    """Orders are still accepted without RabbitMQ or Redis."""
    response = client.get("/health/ready")
    assert response.status_code == 503
    assert response.json()["checks"] == {"mongodb": "unavailable"}


@pytest.mark.parametrize(
    "change",
    [
        {"total_minor": 1},
        {"items": [{"sku": "KB-001", "quantity": 2, "unit_price_minor": 1}]},
        {"items": []},
        {"items": [{"sku": "KB-001", "quantity": 0}]},
        {"items": [{"sku": "KB-001", "quantity": 1001}]},
        {"items": [{"sku": "kb 001", "quantity": 1}]},
        {"items": [{"sku": "KB-001", "quantity": 1}, {"sku": "KB-001", "quantity": 1}]},
        {"items": [{"sku": f"KB-{number}", "quantity": 1} for number in range(51)]},
        {"customer_id": "someone"},
        {"payment_token": "4111111111111111"},
        {"payment_token": "tok_" + "a" * 40},
    ],
)
def test_invalid_order_is_rejected(client, change):
    assert call(client, "POST", "/orders", json=ORDER | change).status_code == 422


def test_order_needs_an_idempotency_key(client):
    headers = {"X-API-Key": KEYS["external-client"]}
    assert client.post("/api/v1/orders", json=ORDER, headers=headers).status_code == 400
    headers["Idempotency-Key"] = "k" * 101
    assert client.post("/api/v1/orders", json=ORDER, headers=headers).status_code == 422


@pytest.mark.parametrize(
    "body",
    [
        {"status": "shipped"},
        {"status": "pending"},
        {"status": "cancelled"},
        {"status": "cancelled", "reason": "Ada changed her mind"},
        {"status": "paid", "reason": "payment_declined"},
    ],
)
def test_invalid_status_change_is_rejected(client, body):
    path = f"/orders/{ID}/status"
    assert call(client, "PATCH", path, "integration-engine", json=body).status_code == 422


@pytest.mark.parametrize("query", ["limit=0", "cursor=bad", "status=shipped", "customer_id=x"])
def test_invalid_list_request_is_rejected(client, query):
    assert call(client, "GET", f"/orders?{query}").status_code == 422


def test_missing_settings_stop_startup_and_are_named(monkeypatch):
    for name in ("MONGO_URL", "RABBITMQ_URL", "REDIS_URL", "SERVICE_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("API_KEYS", f'{{"external-client": "{"c" * 32}"}}')
    with pytest.raises(ConfigurationError, match=r"MONGO_URL.*RABBITMQ_URL.*REDIS_URL"):
        load_settings(OrderSettings)


class FakeStore:
    """Holds waiting events and records what happens to them."""

    def __init__(self, count: int) -> None:
        self.waiting = [(str(i), Event.create("order.created", "test", {})) for i in range(count)]
        self.history: list[str] = []

    async def find_unpublished(self, limit):
        return self.waiting[:limit]

    async def mark_published(self, order_id, event_id):
        self.history.append(f"marked {order_id}")
        self.waiting = [entry for entry in self.waiting if entry[0] != order_id]


class FakePublisher:
    def __init__(self, store: FakeStore, fail_on: str | None = None) -> None:
        self.store, self.fail_on = store, fail_on

    async def publish(self, event):
        order_id = next(key for key, value in self.store.waiting if value == event)
        if order_id == self.fail_on:
            raise ConnectionError
        self.store.history.append(f"published {order_id}")


def test_relay_marks_an_event_only_after_it_is_published():
    store = FakeStore(2)
    assert asyncio.run(OutboxRelay(store, FakePublisher(store), 1).publish_waiting()) == 2
    assert store.history == ["published 0", "marked 0", "published 1", "marked 1"]


def test_relay_keeps_an_event_that_could_not_be_published():
    store = FakeStore(3)
    relay = OutboxRelay(store, FakePublisher(store, fail_on="1"), 1)
    with pytest.raises(ConnectionError):
        asyncio.run(relay.publish_waiting())
    assert [order_id for order_id, _ in store.waiting] == ["1", "2"]


def test_relay_empties_a_long_queue_in_one_go():
    store = FakeStore(250)
    assert asyncio.run(OutboxRelay(store, FakePublisher(store), 1).publish_waiting()) == 250


def test_relay_keeps_running_after_a_failure():
    async def run():
        store = FakeStore(1)
        publisher = FakePublisher(store, fail_on="0")
        relay = OutboxRelay(store, publisher, 0.01)
        task = asyncio.create_task(relay.run())
        await asyncio.sleep(0.05)
        assert store.waiting
        publisher.fail_on = None
        await asyncio.sleep(0.2)
        assert not store.waiting
        task.cancel()

    asyncio.run(run())
