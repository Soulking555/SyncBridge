"""The service against real MongoDB, RabbitMQ and Redis. The last section uses the packaged
service with the real Customer and Inventory Services."""

import asyncio
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import aio_pika
import httpx2
import pytest
from fastapi.testclient import TestClient
from order_service.main import build_app
from order_service.settings import OrderSettings
from pydantic import SecretStr
from pymongo import MongoClient
from redis.asyncio import Redis
from syncbridge_common.events import EXCHANGE, Event

from conftest import create_vhost, run_compose

pytestmark = pytest.mark.infrastructure

CUSTOMER = str(uuid.uuid4())


def wait_until(condition, timeout: float = 30):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if result := condition():
            return result
        time.sleep(0.1)
    raise AssertionError("the expected result did not arrive in time")


class OtherServices:
    """Stands in for the Customer and Inventory Services."""

    def __init__(self) -> None:
        self.down = False
        self.requests: list[httpx2.Request] = []
        self.products = {
            "KB-001": {"name": "Keyboard", "unit_price_minor": 249900, "is_active": True},
            "MS-001": {"name": "Mouse", "unit_price_minor": 99900, "is_active": True},
            "OLD-1": {"name": "Retired", "unit_price_minor": 100, "is_active": False},
            "FREE-1": {"name": "Sticker", "unit_price_minor": 0, "is_active": True},
            "GOLD-1": {"name": "Gold", "unit_price_minor": 10**12, "is_active": True},
        }

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        if self.down:
            raise httpx2.ConnectError("refused", request=request)
        if "/customers/" in request.url.path:
            if not request.url.path.endswith(CUSTOMER):
                return httpx2.Response(404, json={"error": {"code": "CUSTOMER_NOT_FOUND"}})
            customer = {"id": CUSTOMER, "name": "Ada Example", "email": "ada@example.com"}
            return httpx2.Response(200, json=customer | {"phone": None})
        skus = request.url.params["skus"].split(",")
        found = [
            {"sku": sku, "currency": "INR", "on_hand": 1} | self.products[sku]
            for sku in skus
            if sku in self.products
        ]
        return httpx2.Response(200, json={"items": found, "next_cursor": None})


@pytest.fixture
def others() -> OtherServices:
    return OtherServices()


@pytest.fixture
def mongo_url(stack):
    """A database of its own, so that the packaged service does not publish these events."""
    password = stack["MONGO_ADMIN_PASSWORD"]
    url = f"mongodb://admin:{password}@127.0.0.1:57017/orders_check?authSource=admin"
    with MongoClient(url) as mongo:
        mongo.drop_database("orders_check")
    return url


@pytest.fixture
def stored(mongo_url):
    with MongoClient(mongo_url) as mongo:
        yield mongo.get_default_database().orders


@pytest.fixture(scope="module")
def rabbitmq_url(stack) -> str:
    """Separate from the packaged services, whose Engine would take these events."""
    return create_vhost(stack, "orders_check")


@pytest.fixture
def settings(stack, mongo_url, rabbitmq_url) -> OrderSettings:
    redis_url = f"redis://:{stack['REDIS_PASSWORD']}@127.0.0.1:56379/0"

    async def empty_cache():
        async with Redis.from_url(redis_url) as redis:
            await redis.flushdb()

    asyncio.run(empty_cache())
    return OrderSettings(
        api_keys={
            "external-client": SecretStr(stack["EXTERNAL_CLIENT_API_KEY"]),
            "integration-engine": SecretStr(stack["INTEGRATION_ENGINE_API_KEY"]),
        },
        service_api_key=SecretStr(stack["ORDER_SERVICE_API_KEY"]),
        mongo_url=SecretStr(mongo_url),
        rabbitmq_url=SecretStr(rabbitmq_url),
        redis_url=SecretStr(redis_url),
        customer_service_url="http://customers",
        inventory_service_url="http://inventory",
        relay_interval_seconds=0.1,
    )


def open_app(settings, others, stack) -> TestClient:
    app = build_app(settings, transport=httpx2.MockTransport(others))
    headers = {"X-API-Key": stack["EXTERNAL_CLIENT_API_KEY"]}
    return TestClient(app, base_url="http://testserver/api/v1", headers=headers)


@pytest.fixture
def api(settings, others, stack):
    with open_app(settings, others, stack) as client:
        yield client


@pytest.fixture
def engine(stack) -> dict[str, str]:
    return {"X-API-Key": stack["INTEGRATION_ENGINE_API_KEY"]}


class Queue:
    """A durable queue that receives order.created, as the Engine's will."""

    def __init__(self, url: str) -> None:
        self.url, self.name = url, f"test.{uuid.uuid4()}"

    def _run(self, action):
        async def run():
            connection = await aio_pika.connect(self.url)
            async with connection:
                channel = await connection.channel()
                exchange = await channel.declare_exchange(EXCHANGE, "topic", durable=True)
                queue = await channel.declare_queue(self.name, durable=True)
                await queue.bind(exchange, "order.created")
                return await action(queue)

        return asyncio.run(run())

    def open(self):
        async def nothing(queue):
            return None

        self._run(nothing)

    def read(self) -> list[tuple[Event, aio_pika.abc.AbstractIncomingMessage]]:
        async def drain(queue):
            found = []
            while message := await queue.get(fail=False):
                await message.ack()
                found.append((Event.model_validate_json(message.body), message))
            return found

        return self._run(drain)

    def delete(self):
        async def remove(queue):
            await queue.delete(if_unused=False, if_empty=False)

        self._run(remove)


@pytest.fixture
def queue(rabbitmq_url):
    queue = Queue(rabbitmq_url)
    queue.open()
    yield queue
    queue.delete()


def place(api, key=None, **changes):
    body = {
        "customer_id": CUSTOMER,
        "items": [{"sku": "KB-001", "quantity": 2}],
        "payment_token": "tok_success",
    }
    headers = {"Idempotency-Key": key or str(uuid.uuid4())}
    return api.post("/orders", json=body | changes, headers=headers)


def set_status(api, headers, order_id, status, reason=None):
    body = {"status": status} | ({"reason": reason} if reason else {})
    return api.patch(f"/orders/{order_id}/status", json=body, headers=headers)


# Placing orders


def test_order_is_priced_by_the_server_and_can_be_read_back(api):
    items = [{"sku": "MS-001", "quantity": 1}, {"sku": "KB-001", "quantity": 2}]
    response = place(api, items=items)
    assert response.status_code == 201, response.text
    order = response.json()
    assert order["status"] == "pending"
    assert order["customer"] == {"id": CUSTOMER, "name": "Ada Example", "email": "ada@example.com"}
    assert order["items"][1] == {
        "sku": "KB-001",
        "name": "Keyboard",
        "quantity": 2,
        "unit_price_minor": 249900,
        "line_total_minor": 499800,
    }
    assert order["total_minor"] == 599700
    assert order["currency"] == "INR"
    assert order["cancellation_reason"] is None
    assert "payment_token" not in order
    assert api.get(f"/orders/{order['id']}").json() == order


def test_repeated_request_creates_one_order(api, stored):
    first = place(api, "same")
    second = place(api, "same")
    assert first.status_code == second.status_code == 201
    assert first.json() == second.json()
    assert stored.count_documents({}) == 1


def test_repeated_request_works_when_the_product_is_gone(api, others):
    first = place(api, "same")
    others.down = True
    assert place(api, "same").json() == first.json()


def test_reused_key_with_different_content_is_a_conflict(api, stored):
    place(api, "same")
    changes = [{"items": [{"sku": "KB-001", "quantity": 3}]}, {"payment_token": "tok_declined"}]
    for change in changes:
        response = place(api, "same", **change)
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "IDEMPOTENCY_CONFLICT"
    assert stored.count_documents({}) == 1


def test_unknown_customer_is_rejected(api, stored):
    response = place(api, customer_id=str(uuid.uuid4()))
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "CUSTOMER_NOT_FOUND"
    assert stored.count_documents({}) == 0


def test_unknown_and_inactive_products_are_rejected_and_named(api, stored):
    items = [{"sku": sku, "quantity": 1} for sku in ("KB-001", "OLD-1", "NONE")]
    response = place(api, items=items)
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "PRODUCT_UNAVAILABLE"
    assert error["details"] == [{"sku": "OLD-1"}, {"sku": "NONE"}]
    assert stored.count_documents({}) == 0


@pytest.mark.parametrize(("sku", "quantity"), [("FREE-1", 1), ("GOLD-1", 2)])
def test_total_must_be_above_zero_and_not_too_large(api, sku, quantity):
    response = place(api, items=[{"sku": sku, "quantity": quantity}])
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "INVALID_ORDER_TOTAL"


def test_other_services_are_called_with_this_services_key_and_correlation_id(api, others, stack):
    correlation_id = str(uuid.uuid4())
    api.headers["X-Correlation-ID"] = correlation_id
    place(api)
    assert len(others.requests) == 2
    for request in others.requests:
        assert request.headers["X-API-Key"] == stack["ORDER_SERVICE_API_KEY"]
        assert request.headers["X-Correlation-ID"] == correlation_id


# Dependencies that fail


def test_order_is_refused_when_lookups_fail_and_nothing_is_cached(api, others, stored):
    others.down = True
    response = place(api)
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "DEPENDENCY_UNAVAILABLE"
    assert stored.count_documents({}) == 0


def test_cached_lookups_are_used_when_other_services_are_down(api, others):
    place(api)
    others.down = True
    assert place(api).status_code == 201
    # The mouse has not been looked up before.
    assert place(api, items=[{"sku": "MS-001", "quantity": 1}]).status_code == 503


def test_cached_lookups_avoid_repeated_calls(api, others):
    place(api), place(api)
    assert len(others.requests) == 2


def test_cached_lookups_expire(settings, others, stack):
    settings = settings.model_copy(update={"cache_seconds": 1})
    with open_app(settings, others, stack) as api:
        place(api)
        others.products["KB-001"]["unit_price_minor"] = 100
        wait_until(lambda: place(api).json()["total_minor"] == 200, timeout=10)


def test_ordering_works_without_redis(settings, others, stack):
    url = SecretStr("redis://127.0.0.1:1/0")
    with open_app(settings.model_copy(update={"redis_url": url}), others, stack) as api:
        assert [place(api).status_code for _ in range(3)] == [201] * 3


def test_damaged_cache_entry_is_ignored(api, settings):
    async def damage():
        async with Redis.from_url(settings.redis_url.get_secret_value()) as redis:
            for key in await redis.keys("*"):
                await redis.set(key, "not json")
            return await redis.dbsize()

    place(api)
    assert asyncio.run(damage()) == 2
    assert place(api).status_code == 201


# Events


def test_order_is_announced_once_with_everything_the_engine_needs(api, queue, stored):
    correlation_id = str(uuid.uuid4())
    api.headers["X-Correlation-ID"] = correlation_id
    order = place(api).json()

    [(event, message)] = wait_until(queue.read)
    assert event.event_type == "order.created"
    assert event.source == "order-service"
    assert str(event.correlation_id) == correlation_id
    assert event.data == {
        "order_id": order["id"],
        "customer_id": CUSTOMER,
        "items": [{"sku": "KB-001", "quantity": 2}],
        "total_minor": 499800,
        "currency": "INR",
        "payment_token": "tok_success",
    }
    assert message.delivery_mode == aio_pika.DeliveryMode.PERSISTENT
    assert message.message_id == str(event.event_id)
    wait_until(lambda: stored.count_documents({"has_unpublished_events": False}) == 1)
    assert stored.find_one()["outbox"][0]["published_at"] is not None
    assert queue.read() == []


def test_event_waits_until_a_queue_exists_to_receive_it(api, rabbitmq_url, stored):
    """RabbitMQ silently drops a message that no queue wants, unless asked to return it."""
    order = place(api).json()
    time.sleep(1)
    assert stored.count_documents({"has_unpublished_events": True}) == 1

    queue = Queue(rabbitmq_url)
    queue.open()
    try:
        assert wait_until(queue.read)[0][0].data["order_id"] == order["id"]
    finally:
        queue.delete()


def test_event_left_by_a_stopped_service_is_published_by_the_next(settings, others, stack, queue):
    unreachable = SecretStr("amqp://127.0.0.1:1/")
    offline = settings.model_copy(update={"rabbitmq_url": unreachable})
    with open_app(offline, others, stack) as api:
        order = place(api)
        assert order.status_code == 201
    assert queue.read() == []

    with open_app(settings, others, stack):
        assert wait_until(queue.read)[0][0].data["order_id"] == order.json()["id"]


# Status


def test_order_follows_the_successful_path(api, engine, stored):
    order_id = place(api).json()["id"]
    assert set_status(api, engine, order_id, "paid").json()["status"] == "paid"
    assert set_status(api, engine, order_id, "confirmed").json()["status"] == "confirmed"
    history = [entry["status"] for entry in stored.find_one()["status_history"]]
    assert history == ["pending", "paid", "confirmed"]


@pytest.mark.parametrize("before", [[], ["paid"]])
def test_order_can_be_cancelled_before_it_is_confirmed(api, engine, before):
    order_id = place(api).json()["id"]
    for status in before:
        set_status(api, engine, order_id, status)
    order = set_status(api, engine, order_id, "cancelled", "insufficient_stock").json()
    assert order["status"] == "cancelled"
    assert order["cancellation_reason"] == "insufficient_stock"


def test_repeating_a_status_changes_nothing(api, engine, stored):
    order_id = place(api).json()["id"]
    first = set_status(api, engine, order_id, "cancelled", "payment_declined")
    second = set_status(api, engine, order_id, "cancelled", "insufficient_stock")
    assert second.status_code == 200
    assert first.json() == second.json()
    assert len(stored.find_one()["status_history"]) == 2


@pytest.mark.parametrize(
    ("path", "target"),
    [
        ([], "confirmed"),
        (["paid", "confirmed"], "paid"),
        (["paid", "confirmed"], "cancelled"),
        (["cancelled"], "paid"),
        (["cancelled"], "confirmed"),
    ],
)
def test_forbidden_status_change_is_a_conflict(api, engine, path, target):
    def change(status):
        return set_status(api, engine, order_id, status, "x" if status == "cancelled" else None)

    order_id = place(api).json()["id"]
    for status in path:
        assert change(status).status_code == 200
    response = change(target)
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "INVALID_STATUS_TRANSITION"


def test_unknown_order_is_not_found(api, engine):
    order_id = uuid.uuid4()
    for response in (api.get(f"/orders/{order_id}"), set_status(api, engine, order_id, "paid")):
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "ORDER_NOT_FOUND"


def test_list_is_paged_and_filtered(api, engine):
    ids = [place(api).json()["id"] for _ in range(5)]
    set_status(api, engine, ids[0], "paid")

    first = api.get("/orders", params={"limit": 3}).json()
    second = api.get("/orders", params={"limit": 3, "cursor": first["next_cursor"]}).json()
    seen = [order["id"] for order in first["items"] + second["items"]]
    assert sorted(seen) == sorted(ids)
    assert second["next_cursor"] is None

    def find(**params):
        return {order["id"] for order in api.get("/orders", params=params).json()["items"]}

    assert find(status="paid") == {ids[0]}
    assert find(customer_id=CUSTOMER, status="pending") == set(ids[1:])
    assert find(customer_id=str(uuid.uuid4())) == set()


# The packaged service with the real Customer and Inventory Services


@pytest.fixture
def real_queue(stack):
    queue = Queue(f"amqp://syncbridge:{stack['RABBITMQ_PASSWORD']}@127.0.0.1:55672/")
    queue.open()
    yield queue
    queue.delete()


@pytest.fixture
def container(stack):
    headers = {"X-API-Key": stack["EXTERNAL_CLIENT_API_KEY"]}
    base_url = "http://127.0.0.1:58001/api/v1"
    with httpx2.Client(base_url=base_url, headers=headers, timeout=30) as client:
        yield client


@pytest.fixture
def real_order(container) -> dict:
    """A request body naming a real customer and product."""
    name = uuid.uuid4()
    customer = container.post(
        "http://127.0.0.1:58002/api/v1/customers",
        json={"email": f"{name}@example.com", "name": "Private Name"},
    ).json()
    sku = f"REAL-{name}".upper()
    product = {"sku": sku, "name": "Keyboard", "unit_price_minor": 249900}
    created = container.post("http://127.0.0.1:58004/api/v1/products", json=product)
    assert created.status_code == 201
    items = [{"sku": sku, "quantity": 2}]
    return {"customer_id": customer["id"], "items": items, "payment_token": "tok_success"}


def test_simultaneous_requests_create_one_order(container, real_order):
    headers = {"Idempotency-Key": str(uuid.uuid4())}
    with ThreadPoolExecutor(8) as pool:
        responses = list(
            pool.map(
                lambda _: container.post("/orders", json=real_order, headers=headers), range(8)
            )
        )
    assert [response.status_code for response in responses] == [201] * 8
    assert len({response.json()["id"] for response in responses}) == 1
    params = {"customer_id": real_order["customer_id"]}
    assert len(container.get("/orders", params=params).json()["items"]) == 1


def test_orders_survive_an_outage_of_rabbitmq_and_redis(stack, container, real_order, real_queue):
    def place_real():
        headers = {"Idempotency-Key": str(uuid.uuid4())}
        response = container.post("/orders", json=real_order, headers=headers)
        assert response.status_code == 201, response.text
        return response.json()["id"]

    placed = {place_real()}
    try:
        run_compose(stack, "stop", "rabbitmq", "redis")
        placed |= {place_real() for _ in range(3)}
    finally:
        result = run_compose(stack, "up", "--detach", "--wait", "rabbitmq", "redis")
    assert result.returncode == 0, result.stderr

    received = set()

    def all_arrived():
        received.update(event.data["order_id"] for event, _ in real_queue.read())
        return placed <= received

    wait_until(all_arrived)


def test_container_runs_as_a_normal_user_and_logs_nothing_private(stack, container, real_order):
    container.post("/orders", json=real_order, headers={"Idempotency-Key": str(uuid.uuid4())})
    user = run_compose(stack, "exec", "-T", "order-service", "id", "-u").stdout.strip()
    assert user.isdigit()
    assert user != "0"
    logs = run_compose(stack, "logs", "order-service").stdout
    assert "Request completed" in logs
    for private in ("Private Name", "@example.com", "tok_success"):
        assert private not in logs
    for name in ("RABBITMQ_PASSWORD", "REDIS_PASSWORD", "ORDERS_DB_PASSWORD"):
        assert stack[name] not in logs
