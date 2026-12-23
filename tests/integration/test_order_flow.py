"""Orders going through every packaged service together. Nothing is a stand-in here."""

import asyncio
import contextlib
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import aio_pika
import httpx2
import pytest
from syncbridge_common.events import EXCHANGE

from conftest import run_compose

pytestmark = pytest.mark.infrastructure

ORDERS, CUSTOMERS, PAYMENTS, INVENTORY, ENGINE = (
    f"http://127.0.0.1:5800{number}/api/v1" for number in range(1, 6)
)


def wait_until(condition, timeout: float = 45):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if result := condition():
            return result
        time.sleep(0.2)
    raise AssertionError("the expected result did not arrive in time")


class Shop:
    """One customer and one product with 10 in stock, and what happened to them."""

    def __init__(self, env: dict[str, str], http: httpx2.Client) -> None:
        self.env, self.http = env, http
        self.engine = {"X-API-Key": env["INTEGRATION_ENGINE_API_KEY"]}
        name = uuid.uuid4()
        customer = {"email": f"{name}@example.com", "name": "Private Name"}
        self.customer_id = http.post(f"{CUSTOMERS}/customers", json=customer).json()["id"]
        self.sku = f"FLOW-{name}".upper()
        product = {
            "sku": self.sku,
            "name": "Keyboard",
            "unit_price_minor": 249900,
            "initial_stock": 10,
        }
        assert http.post(f"{INVENTORY}/products", json=product).status_code == 201

    def order(self, token: str = "tok_success", quantity: int = 2) -> str:
        body = {
            "customer_id": self.customer_id,
            "items": [{"sku": self.sku, "quantity": quantity}],
            "payment_token": token,
        }
        headers = {"Idempotency-Key": str(uuid.uuid4())}
        response = self.http.post(f"{ORDERS}/orders", json=body, headers=headers)
        assert response.status_code == 201, response.text
        return response.json()["id"]

    def status(self, order_id: str) -> str:
        return self.http.get(f"{ORDERS}/orders/{order_id}").json()["status"]

    def stock(self) -> int:
        return self.http.get(f"{INVENTORY}/products/{self.sku}").json()["on_hand"]

    def summary(self) -> tuple[int, int]:
        url = f"{CUSTOMERS}/customers/{self.customer_id}/order-summary"
        summary = self.http.get(url).json()
        return summary["order_count"], summary["total_spent_minor"]

    def payments(self, order_id: str) -> list[dict]:
        params = {"order_id": order_id}
        response = self.http.get(f"{PAYMENTS}/payments", params=params, headers=self.engine)
        return response.json()["items"]

    def workflow(self, order_id: str) -> str:
        """Status and reason, read from the Engine's database until its API exists (M8)."""
        sql = f"SELECT status, outcome_reason FROM workflows WHERE order_id = '{order_id}'"
        command = ("psql", "-U", "postgres", "-d", "integration_db", "-tAc", sql)
        return run_compose(self.env, "exec", "-T", "postgres", *command).stdout.strip()


@pytest.fixture
def shop(stack):
    headers = {"X-API-Key": stack["EXTERNAL_CLIENT_API_KEY"]}
    with httpx2.Client(headers=headers, timeout=30) as http:
        yield Shop(stack, http)


def test_order_completes_with_correct_stock_and_customer_summary(shop):
    order_id = shop.order()
    wait_until(lambda: shop.summary() == (1, 499800))
    assert shop.status(order_id) == "confirmed"
    assert shop.stock() == 8
    [payment] = shop.payments(order_id)
    assert (payment["status"], payment["amount_minor"]) == ("succeeded", 499800)
    wait_until(lambda: shop.workflow(order_id) == "completed|")


@pytest.fixture
def every_event_twice(stack):
    """Sends a copy of each event as soon as it appears. Yields the types that were copied."""
    url = f"amqp://syncbridge:{stack['RABBITMQ_PASSWORD']}@127.0.0.1:55672/"
    copied: list[str] = []
    ready = threading.Event()

    async def copy():
        seen = set()
        async with await aio_pika.connect(url) as connection:
            channel = await connection.channel()
            exchange = await channel.get_exchange(EXCHANGE)
            queue = await channel.declare_queue(exclusive=True)
            await queue.bind(exchange, "#")
            ready.set()
            async for message in queue:
                await message.ack()
                if message.body not in seen:
                    seen.add(message.body)
                    await exchange.publish(aio_pika.Message(message.body), message.routing_key)
                    copied.append(message.routing_key)

    async def run():
        nonlocal task
        task = asyncio.create_task(copy())
        with contextlib.suppress(asyncio.CancelledError):
            await task

    task = None
    loop = asyncio.new_event_loop()
    thread = threading.Thread(target=lambda: loop.run_until_complete(run()), daemon=True)
    thread.start()
    assert ready.wait(15)
    yield copied
    loop.call_soon_threadsafe(task.cancel)
    thread.join(15)


def test_every_event_twice_has_no_extra_effect(shop, every_event_twice):
    order_id = shop.order("tok_duplicate_webhook")
    wait_until(lambda: shop.workflow(order_id) == "completed|")
    time.sleep(2)  # Time for the copies to do damage.
    # order.confirmed may be sent more than once, because its step can run again.
    assert {"order.created", "payment.succeeded", "order.confirmed"} <= set(every_event_twice)
    assert len(shop.payments(order_id)) == 1
    assert shop.stock() == 8
    assert shop.summary() == (1, 499800)
    assert shop.status(order_id) == "confirmed"


def test_worker_restart_does_not_lose_an_order(stack, shop):
    order_id = shop.order("tok_delayed")
    wait_until(lambda: shop.workflow(order_id) == "awaiting_payment|")
    # Killed, not stopped: it has no chance to tidy up.
    assert run_compose(stack, "kill", "engine-worker").returncode == 0
    placed_meanwhile = shop.order()
    wait_until(lambda: shop.payments(order_id)[0]["status"] == "succeeded")
    assert shop.status(order_id) == "pending"
    result = run_compose(stack, "up", "--detach", "--wait", "engine-worker")
    assert result.returncode == 0, result.stderr
    wait_until(lambda: shop.summary() == (2, 999600))
    assert shop.stock() == 6
    for finished in (order_id, placed_meanwhile):
        assert shop.status(finished) == "confirmed"


def test_orders_continue_after_the_engine_loses_rabbitmq(stack, shop):
    order_id = shop.order("tok_delayed")
    wait_until(lambda: shop.workflow(order_id) == "awaiting_payment|")
    assert run_compose(stack, "restart", "rabbitmq").returncode == 0
    wait_until(lambda: shop.summary() == (1, 499800), timeout=90)
    assert shop.status(order_id) == "confirmed"


@pytest.mark.parametrize(
    ("token", "quantity", "reason", "payment_status"),
    [
        ("tok_declined", 1, "payment_declined", "failed"),
        ("tok_success", 11, "insufficient_stock", "refunded"),
    ],
)
def test_order_that_cannot_complete_is_undone(shop, token, quantity, reason, payment_status):
    order_id = shop.order(token, quantity)
    wait_until(lambda: shop.workflow(order_id) == f"cancelled|{reason}")
    order = shop.http.get(f"{ORDERS}/orders/{order_id}").json()
    assert (order["status"], order["cancellation_reason"]) == ("cancelled", reason)
    assert [payment["status"] for payment in shop.payments(order_id)] == [payment_status]
    assert shop.stock() == 10
    assert shop.summary() == (0, 0)


def test_order_completes_after_a_service_was_down(stack, shop):
    order_id = shop.order("tok_delayed")
    wait_until(lambda: shop.workflow(order_id) == "awaiting_payment|")
    assert run_compose(stack, "stop", "inventory-service").returncode == 0
    wait_until(lambda: shop.status(order_id) == "paid")
    result = run_compose(stack, "up", "--detach", "--wait", "inventory-service")
    assert result.returncode == 0, result.stderr
    wait_until(lambda: shop.workflow(order_id) == "completed|")
    assert shop.stock() == 8
    assert shop.summary() == (1, 499800)


def test_order_completes_although_its_webhook_never_arrives(shop):
    order_id = shop.order("tok_no_webhook")
    wait_until(lambda: shop.workflow(order_id) == "completed|")
    assert shop.stock() == 8
    assert len(shop.payments(order_id)) == 1


def test_many_orders_at_once_all_complete(shop):
    more = {"quantity_delta": 40, "reason": "restock"}
    headers = {"Idempotency-Key": str(uuid.uuid4())}
    url = f"{INVENTORY}/products/{shop.sku}/stock-adjustments"
    assert shop.http.post(url, json=more, headers=headers).status_code == 201
    with ThreadPoolExecutor(10) as pool:
        placed = list(pool.map(lambda _: shop.order(quantity=1), range(50)))
    assert len(set(placed)) == 50
    wait_until(lambda: shop.summary() == (50, 50 * 249900))
    assert shop.stock() == 0


def test_unsigned_webhook_is_refused(shop):
    response = shop.http.post(f"{ENGINE}/webhooks/payments", json={"event_type": "nonsense"})
    assert response.status_code == 401


def test_engine_runs_as_a_normal_user_and_logs_nothing_private(stack, shop):
    order_id = shop.order()
    wait_until(lambda: shop.workflow(order_id) == "completed|")
    for service in ("engine-api", "engine-worker"):
        user = run_compose(stack, "exec", "-T", service, "id", "-u").stdout.strip()
        assert user.isdigit()
        assert user != "0"
        logs = run_compose(stack, "logs", service).stdout
        assert order_id in logs
        secrets = [stack[name] for name in stack if name.endswith(("_PASSWORD", "_KEY", "SECRET"))]
        for private in ("Private Name", "@example.com", "tok_success", *secrets):
            assert private not in logs
