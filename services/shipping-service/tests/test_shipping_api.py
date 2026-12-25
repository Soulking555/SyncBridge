"""The service against a real PostgreSQL and RabbitMQ."""

import asyncio
import json
import time
import uuid

import aio_pika
import httpx2
import pytest
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from fastapi.testclient import TestClient
from pydantic import SecretStr
from shipping_service.main import build_app
from shipping_service.settings import ShippingSettings
from shipping_service.tables import metadata
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from syncbridge_common.events import EXCHANGE
from syncbridge_common.postgres import downgrade, upgrade

from conftest import create_vhost, run_compose

pytestmark = pytest.mark.infrastructure

QUEUE = "test.shipments"
CUSTOMER = str(uuid.uuid4())


def run_sql(url: str, *statements: str, isolation_level: str = "READ COMMITTED") -> list:
    async def run():
        engine = create_async_engine(url, isolation_level=isolation_level)
        try:
            async with engine.begin() as connection:
                for statement in statements:
                    result = await connection.execute(text(statement))
                return [tuple(row) for row in result] if result.returns_rows else []
        finally:
            await engine.dispose()

    return asyncio.run(run())


def wait_until(condition, timeout: float = 15):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if result := condition():
            return result
        time.sleep(0.05)
    raise AssertionError("the expected result did not arrive in time")


@pytest.fixture(scope="module")
def created_database(stack):
    """A database of its own, so that the packaged service does not move these parcels."""
    server = f"postgresql+asyncpg://postgres:{stack['POSTGRES_ADMIN_PASSWORD']}@127.0.0.1:55432"
    create = "CREATE DATABASE shipping_check"
    run_sql(f"{server}/postgres", create, isolation_level="AUTOCOMMIT")
    url = f"{server}/shipping_check"
    upgrade("shipping_service", url)
    yield url
    drop = "DROP DATABASE shipping_check WITH (FORCE)"
    run_sql(f"{server}/postgres", drop, isolation_level="AUTOCOMMIT")


@pytest.fixture
def database_url(created_database):
    run_sql(created_database, "TRUNCATE shipments, shipment_events")
    return created_database


class Inbox:
    """A queue that receives every shipment event, read by the test."""

    def __init__(self, url: str) -> None:
        self.url = url
        asyncio.run(self._run(lambda queue: queue.purge()))

    async def _run(self, action):
        async with await aio_pika.connect(self.url) as connection:
            channel = await connection.channel()
            exchange = await channel.declare_exchange(EXCHANGE, "topic", durable=True)
            queue = await channel.declare_queue(QUEUE, durable=True)
            await queue.bind(exchange, "shipment.*")
            return await action(queue)

    def take(self) -> list[dict]:
        async def read(queue):
            events = []
            while message := await queue.get(no_ack=True, fail=False):
                events.append(json.loads(message.body))
            return events

        return asyncio.run(self._run(read))


@pytest.fixture(scope="module")
def vhost_url(stack) -> str:
    return create_vhost(stack, "shipping_check")


@pytest.fixture
def inbox(vhost_url) -> Inbox:
    return Inbox(vhost_url)


@pytest.fixture
def settings(stack, database_url, vhost_url) -> ShippingSettings:
    return ShippingSettings(
        api_keys={"integration-engine": SecretStr(stack["INTEGRATION_ENGINE_API_KEY"])},
        database_url=SecretStr(database_url),
        rabbitmq_url=SecretStr(vhost_url),
        pack_after_seconds=0.2,
        ship_after_seconds=0.2,
        deliver_after_seconds=0.2,
        worker_interval_seconds=0.05,
    )


@pytest.fixture
def api(settings, stack):
    headers = {"X-API-Key": stack["INTEGRATION_ENGINE_API_KEY"]}
    app = build_app(settings)
    with TestClient(app, base_url="http://testserver/api/v1", headers=headers) as client:
        yield client


def ship(api, order_id=None):
    body = {"order_id": order_id or str(uuid.uuid4()), "customer_id": CUSTOMER}
    return api.post("/shipments", json=body)


def test_shipment_is_packed_shipped_and_delivered_with_an_event_for_each(api, inbox):
    response = ship(api)
    assert response.status_code == 202
    created = response.json()
    assert created["status"] == "preparing"
    assert created["tracking_number"].startswith("SB")

    def delivered():
        current = api.get(f"/shipments/{created['id']}").json()
        return current if current["status"] == "delivered" else None

    final = wait_until(delivered)
    assert final["packed_at"] < final["shipped_at"] < final["delivered_at"]
    events = wait_until(lambda: (found := inbox.take()) and found)
    while len(events) < 2:
        events += inbox.take()
    assert [event["event_type"] for event in events] == ["shipment.shipped", "shipment.delivered"]
    for event in events:
        assert event["source"] == "shipping-service"
        assert event["data"] == {
            "shipment_id": created["id"],
            "order_id": created["order_id"],
            "tracking_number": created["tracking_number"],
        }
    assert len({event["event_id"] for event in events}) == 2


def test_repeated_request_ships_once(api):
    order_id = str(uuid.uuid4())
    first, second = ship(api, order_id), ship(api, order_id)
    assert (first.status_code, second.status_code) == (202, 200)
    assert first.json()["id"] == second.json()["id"]
    found = api.get("/shipments", params={"order_id": order_id}).json()["items"]
    assert [item["id"] for item in found] == [first.json()["id"]]


def test_unknown_shipment_is_not_found(api):
    response = api.get(f"/shipments/{uuid.uuid4()}")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "SHIPMENT_NOT_FOUND"
    assert api.get("/shipments", params={"order_id": str(uuid.uuid4())}).json()["items"] == []


def test_events_wait_while_rabbitmq_is_unreachable(settings, stack, database_url, inbox):
    broken = settings.model_copy(update={"rabbitmq_url": SecretStr("amqp://x:y@127.0.0.1:1/")})
    headers = {"X-API-Key": stack["INTEGRATION_ENGINE_API_KEY"]}
    with TestClient(build_app(broken), base_url="http://testserver/api/v1", headers=headers) as api:
        shipment = ship(api).json()
        wait_until(lambda: api.get(f"/shipments/{shipment['id']}").json()["status"] == "delivered")
    waiting = "SELECT count(*) FROM shipment_events WHERE published_at IS NULL"
    assert run_sql(database_url, waiting) == [(2,)]
    with TestClient(build_app(settings), base_url="http://testserver/api/v1", headers=headers):
        wait_until(lambda: run_sql(database_url, waiting) == [(0,)])
    assert len(inbox.take()) == 2


def test_migrations_build_exactly_the_tables_the_code_uses(database_url):
    def differences(connection):
        return compare_metadata(MigrationContext.configure(connection), metadata)

    async def compare():
        engine = create_async_engine(database_url)
        async with engine.connect() as connection:
            result = await connection.run_sync(differences)
        await engine.dispose()
        return result

    assert asyncio.run(compare()) == []
    downgrade("shipping_service", database_url, "base")
    tables = "SELECT tablename FROM pg_tables WHERE schemaname = 'public'"
    assert run_sql(database_url, tables) == [("alembic_version",)]
    upgrade("shipping_service", database_url)


def test_container_runs_as_a_normal_user_and_logs_nothing_private(stack):
    headers = {"X-API-Key": stack["INTEGRATION_ENGINE_API_KEY"]}
    body = {"order_id": str(uuid.uuid4()), "customer_id": CUSTOMER}
    url = "http://127.0.0.1:58007/api/v1/shipments"
    with httpx2.Client(timeout=30) as http:
        assert http.post(url, json=body, headers=headers).status_code == 202
    user = run_compose(stack, "exec", "-T", "shipping-service", "id", "-u").stdout.strip()
    assert user.isdigit()
    assert user != "0"
    logs = run_compose(stack, "logs", "shipping-service").stdout
    assert body["order_id"] in logs
    for private in (stack["SHIPPING_DB_PASSWORD"], stack["RABBITMQ_PASSWORD"]):
        assert private not in logs
