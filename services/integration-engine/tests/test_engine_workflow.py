"""The Engine against real PostgreSQL and RabbitMQ. The other services are stand-ins."""

import asyncio
import contextlib
import json
import threading
import time
import uuid
from datetime import UTC, datetime

import aio_pika
import httpx2
import pytest
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from fastapi.testclient import TestClient
from integration_engine.main import build_app
from integration_engine.settings import ApiSettings, WorkerSettings
from integration_engine.tables import metadata
from integration_engine.topology import (
    DEAD_LETTER_QUEUE,
    QUEUES,
    declare_queues,
    declare_retry_queues,
)
from integration_engine.worker import run_worker
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from syncbridge_common.events import EXCHANGE, Event
from syncbridge_common.postgres import downgrade, upgrade
from syncbridge_common.rabbitmq import PublishError
from syncbridge_common.webhooks import SIGNATURE_HEADER, sign

from conftest import create_vhost, run_compose

pytestmark = pytest.mark.infrastructure

SECRET = "w" * 32
CUSTOMER = str(uuid.uuid4())
RETRY_DELAYS = [0.1, 0.1, 0.1]
STEPS = [
    "payment_requested",
    "payment_settled",
    "order_marked_paid",
    "stock_deducted",
    "order_confirmed",
    "customer_synced",
]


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


class OtherServices:
    """Stands in for the four services, with their idempotency. `before` holds actions to run
    when a call arrives, and `answers` replaces the normal answer. Both use the call's name."""

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.requests: list[httpx2.Request] = []
        self.answers: dict[str, httpx2.Response | Exception] = {}
        self.before: dict[str, object] = {}
        self.status: dict[str, str] = {}
        self.payments: dict[str, str] = {}
        self.deducted: set[str] = set()
        self.summaries: dict[str, dict] = {}
        self.refunded: set[str] = set()
        self.reasons: dict[str, str] = {}
        self.known_payment: dict | None = None
        """What Payment answers when asked about an order."""

    async def __call__(self, request: httpx2.Request) -> httpx2.Response:
        path = request.url.path.removeprefix("/api/v1/").split("/")
        body = json.loads(request.content) if request.content else {}
        name = {"payments": "pay", "stock-deductions": "deduct", "customers": "sync"}.get(path[0])
        name = name or body.get("status", "read")
        if path[-1] == "refund":
            name = "refund"
        elif name == "pay" and request.method == "GET":
            name = "find"
        self.calls.append(name)
        self.requests.append(request)
        if action := self.before.get(name):
            await action()
        if answer := self.answers.get(name):
            if isinstance(answer, Exception):
                raise answer
            return answer
        if name == "pay":
            payment = self.payments.setdefault(body["order_id"], str(uuid.uuid4()))
            return httpx2.Response(202, json={"id": payment, "status": "pending"})
        if name == "refund":
            self.refunded.add(path[1])
            return httpx2.Response(200, json={"id": path[1], "status": "refunded"})
        if name == "find":
            found = [self.known_payment] if self.known_payment else []
            return httpx2.Response(200, json={"items": found})
        if name == "deduct":
            self.deducted.add(body["order_id"])
            return httpx2.Response(200, json={"status": "applied"})
        if name == "sync":
            self.summaries[path[3]] = body
            return httpx2.Response(200, json={})
        order_id = path[1]
        if name != "read":
            self.status[order_id] = name
        if name == "cancelled":
            self.reasons[order_id] = body["reason"]
        return httpx2.Response(200, json=self.order(order_id))

    def order(self, order_id):
        return {
            "id": order_id,
            "status": self.status.get(order_id, "pending"),
            "customer": {"id": CUSTOMER, "name": "Private Name", "email": "ada@example.com"},
            "items": [{"sku": "KB-001", "name": "Keyboard", "quantity": 2}],
            "total_minor": 499800,
            "currency": "INR",
            "updated_at": "2026-12-18T10:00:00Z",
        }


@pytest.fixture
def others() -> OtherServices:
    return OtherServices()


@pytest.fixture(scope="module")
def created_database(stack):
    """A database of its own, which the packaged Engine does not touch."""
    server = f"postgresql+asyncpg://postgres:{stack['POSTGRES_ADMIN_PASSWORD']}@127.0.0.1:55432"
    run_sql(f"{server}/postgres", "CREATE DATABASE engine_check", isolation_level="AUTOCOMMIT")
    url = f"{server}/engine_check"
    upgrade("integration_engine", url)
    yield url
    run_sql(
        f"{server}/postgres",
        "DROP DATABASE engine_check WITH (FORCE)",
        isolation_level="AUTOCOMMIT",
    )


@pytest.fixture
def database_url(created_database):
    run_sql(
        created_database,
        "TRUNCATE workflows, workflow_steps, activity_log, webhook_events, failed_messages",
    )
    return created_database


@pytest.fixture(scope="module")
def vhost_url(stack) -> str:
    return create_vhost(stack, "engine_check")


class Broker:
    """Sends messages the way the services do."""

    def __init__(self, url: str) -> None:
        self.url = url

    def _run(self, action):
        async def run():
            async with await aio_pika.connect(self.url) as connection:
                return await action(await connection.channel(on_return_raises=True))

        return asyncio.run(run())

    def send(self, key: str, *bodies: bytes) -> None:
        async def publish(channel):
            exchange = await channel.get_exchange(EXCHANGE)
            for body in bodies:
                await exchange.publish(aio_pika.Message(body), key)

        self._run(publish)

    def send_to_queue(self, queue: str, body: bytes) -> None:
        async def publish(channel):
            await channel.default_exchange.publish(aio_pika.Message(body), queue)

        self._run(publish)

    def clear(self) -> None:
        async def purge(channel):
            await declare_queues(channel)
            for exchange in await declare_retry_queues(channel, RETRY_DELAYS):
                await (await channel.get_queue(exchange.name)).purge()
            for name in (*QUEUES, DEAD_LETTER_QUEUE):
                await (await channel.get_queue(name)).purge()

        self._run(purge)


@pytest.fixture
def broker(vhost_url) -> Broker:
    broker = Broker(vhost_url)
    broker.clear()
    return broker


class Worker:
    """The real worker, in a thread of its own so that a test can stop it at any moment."""

    def __init__(self, settings: WorkerSettings, others: OtherServices) -> None:
        self.settings, self.others = settings, others

    def __enter__(self):
        started = threading.Event()

        async def run():
            self.loop, self.task = asyncio.get_running_loop(), asyncio.current_task()
            transport = httpx2.MockTransport(self.others)
            with contextlib.suppress(asyncio.CancelledError):
                await run_worker(self.settings, transport, on_connected=started.set)

        self.thread = threading.Thread(target=lambda: asyncio.run(run()), daemon=True)
        self.thread.start()
        assert started.wait(15), "the worker did not connect"
        return self

    def __exit__(self, *_):
        self.loop.call_soon_threadsafe(self.task.cancel)
        self.thread.join(15)
        assert not self.thread.is_alive()


@pytest.fixture
def settings(database_url, vhost_url) -> WorkerSettings:
    return WorkerSettings(
        database_url=SecretStr(database_url),
        rabbitmq_url=SecretStr(vhost_url),
        service_api_key=SecretStr("e" * 32),
        order_service_url="http://orders",
        customer_service_url="http://customers",
        payment_service_url="http://payments",
        inventory_service_url="http://inventory",
        retry_seconds=0.1,
        retry_delays_seconds=RETRY_DELAYS,
        reconcile_every_seconds=0.1,
    )


@pytest.fixture
def worker(settings, others, broker):
    with Worker(settings, others) as worker:
        yield worker


@pytest.fixture
def api(database_url, vhost_url, broker):
    settings = ApiSettings(
        api_keys={"external-client": SecretStr("c" * 32)},
        database_url=SecretStr(database_url),
        rabbitmq_url=SecretStr(vhost_url),
        webhook_secret=SecretStr(SECRET),
    )
    with TestClient(build_app(settings)) as client:
        yield client


def make_event(event_type: str, data: dict) -> dict:
    event = Event(
        event_id=uuid.uuid4(),
        event_type=event_type,
        occurred_at=datetime.now(UTC),
        source="test",
        correlation_id=uuid.uuid4(),
        data=data,
    )
    return event.model_dump(mode="json")


def created(order_id: str) -> bytes:
    data = {
        "order_id": order_id,
        "customer_id": CUSTOMER,
        "items": [{"sku": "KB-001", "quantity": 2}],
        "total_minor": 499800,
        "currency": "INR",
        "payment_token": "tok_success",
    }
    return json.dumps(make_event("order.created", data)).encode()


def result(order_id: str, succeeded: bool = True) -> dict:
    data = {
        "payment_id": str(uuid.uuid4()),
        "order_id": order_id,
        "amount_minor": 499800,
        "currency": "INR",
        "failure_code": None if succeeded else "card_declined",
    }
    return make_event(f"payment.{'succeeded' if succeeded else 'failed'}", data)


def paid(order_id: str, succeeded: bool = True) -> tuple[str, bytes]:
    event = result(order_id, succeeded)
    return event["event_type"], json.dumps(event).encode()


@pytest.fixture
def order_id() -> str:
    return str(uuid.uuid4())


@pytest.fixture
def workflow(database_url, order_id):
    """Reads the workflow of the test's order: status, reason and state it stopped in."""

    def read():
        rows = run_sql(
            database_url,
            "SELECT status, outcome_reason, failed_from FROM workflows"
            f" WHERE order_id = '{order_id}'",
        )
        return rows[0] if rows else None

    return read


@pytest.fixture
def failures(database_url):
    """Reads the recorded failed messages: body, queue, error, attempts, and their order."""

    def read():
        return run_sql(
            database_url,
            "SELECT body, source_queue, error, attempts, order_id::text FROM failed_messages"
            " LEFT JOIN workflows ON workflows.id = workflow_id ORDER BY failed_at",
        )

    return read


def steps(url) -> dict[str, tuple]:
    rows = run_sql(url, "SELECT step, status, attempts FROM workflow_steps")
    return {step: (status, attempts) for step, status, attempts in rows}


def is_waiting(workflow):
    return lambda: workflow() == ("awaiting_payment", None, None)


def is_completed(workflow):
    return lambda: workflow() == ("completed", None, None)


# The successful path


def test_order_goes_through_every_step(
    worker, broker, others, workflow, order_id, database_url, failures
):
    broker.send("order.created", created(order_id))
    wait_until(is_waiting(workflow))
    broker.send(*paid(order_id))
    wait_until(is_completed(workflow))
    wait_until(lambda: steps(database_url) == dict.fromkeys(STEPS, ("succeeded", 1)))
    assert [call for call in others.calls if call != "read"] == [
        "pay",
        "paid",
        "deduct",
        "confirmed",
        "sync",
    ]
    assert others.summaries == {
        order_id: {
            "total_minor": 499800,
            "currency": "INR",
            "confirmed_at": "2026-12-18T10:00:00+00:00",
        }
    }
    activity = run_sql(database_url, "SELECT step, outcome, attempt FROM activity_log ORDER BY id")
    assert sorted(activity) == sorted((step, "succeeded", 1) for step in STEPS)
    assert {request.headers["X-API-Key"] for request in others.requests} == {"e" * 32}
    assert all(uuid.UUID(request.headers["X-Correlation-ID"]) for request in others.requests)
    assert failures() == []


def test_every_event_twice_has_no_extra_effect(
    worker, broker, others, workflow, order_id, database_url, failures
):
    first, result_event = created(order_id), paid(order_id)
    broker.send("order.created", first, first)
    wait_until(is_waiting(workflow))
    broker.send(*result_event, result_event[1])
    wait_until(is_completed(workflow))
    # And again, long after everything has finished.
    broker.send("order.created", first)
    broker.send(*result_event)
    time.sleep(0.5)
    assert workflow() == ("completed", None, None)
    assert run_sql(database_url, "SELECT count(*) FROM workflows") == [(1,)]
    assert len(others.payments) == len(others.deducted) == len(others.summaries) == 1
    assert failures() == []


def test_result_may_arrive_before_the_payment_request_has_returned(
    worker, broker, others, workflow, order_id, database_url
):
    async def finish_everything_else_first():
        await asyncio.to_thread(broker.send, *paid(order_id))
        await asyncio.to_thread(wait_until, is_completed(workflow))

    others.before["pay"] = finish_everything_else_first
    broker.send("order.created", created(order_id))
    wait_until(lambda: steps(database_url) == dict.fromkeys(STEPS, ("succeeded", 1)))
    assert workflow() == ("completed", None, None)


@pytest.mark.parametrize("stopped_during", ["pay", "paid", "deduct", "confirmed", "sync"])
def test_worker_stopped_during_a_step_resumes_after_restart(
    settings, broker, others, workflow, order_id, stopped_during, failures
):
    reached = threading.Event()

    async def hang():
        reached.set()
        await asyncio.sleep(60)

    others.before[stopped_during] = hang
    with Worker(settings, others):
        broker.send("order.created", created(order_id))
        if stopped_during != "pay":
            wait_until(is_waiting(workflow))
            broker.send(*paid(order_id))
        assert reached.wait(15)
    others.before.clear()
    with Worker(settings, others):
        if stopped_during == "pay":
            wait_until(is_waiting(workflow))
            broker.send(*paid(order_id))
        wait_until(is_completed(workflow))
    assert len(others.payments) == len(others.deducted) == len(others.summaries) == 1
    assert failures() == []


def test_order_completes_after_every_connection_to_rabbitmq_was_lost(
    stack, api, worker, broker, workflow, order_id, database_url, failures
):
    """Both programs have used their connections before, so they hold ones that no longer work."""
    earlier = str(uuid.uuid4())
    broker.send("order.created", created(earlier))
    wait_until(lambda: steps(database_url).get("payment_requested") == ("succeeded", 1))
    assert send_webhook(api, result(earlier)).status_code == 202
    wait_until(lambda: steps(database_url) == dict.fromkeys(STEPS, ("succeeded", 1)))

    close = ("rabbitmqctl", "close_all_connections", "--vhost", "engine_check", "test")
    assert run_compose(stack, "exec", "-T", "rabbitmq", *close).returncode == 0
    broker.send("order.created", created(order_id))
    wait_until(is_waiting(workflow))
    assert send_webhook(api, result(order_id)).status_code == 202
    wait_until(is_completed(workflow))
    assert failures() == []


# Orders that are undone


def undone(reason):
    return ("cancelled", reason, None)


def test_declined_payment_cancels_the_order(
    worker, broker, others, workflow, order_id, database_url, failures
):
    broker.send("order.created", created(order_id))
    wait_until(is_waiting(workflow))
    event = paid(order_id, succeeded=False)
    broker.send(*event, event[1])
    wait_until(lambda: workflow() == undone("payment_declined"))
    broker.send(*event)
    time.sleep(0.3)
    assert set(others.calls) == {"pay", "cancelled"}  # No refund: nothing was paid.
    assert others.reasons == {order_id: "payment_declined"}
    assert steps(database_url)["order_cancelled"][0] == "succeeded"
    assert run_sql(database_url, "SELECT count(finished_at) FROM workflows") == [(1,)]
    assert failures() == []


def refuse_stock(others):
    others.answers["deduct"] = httpx2.Response(409, json={"error": {"code": "INSUFFICIENT_STOCK"}})


def test_insufficient_stock_refunds_and_cancels_the_order(
    worker, broker, others, workflow, order_id, failures
):
    refuse_stock(others)
    broker.send("order.created", created(order_id))
    wait_until(is_waiting(workflow))
    event = result(order_id)
    body = json.dumps(event).encode()
    broker.send("payment.succeeded", body, body)
    wait_until(lambda: workflow() == undone("insufficient_stock"))
    broker.send("payment.succeeded", body)
    time.sleep(0.3)
    assert others.refunded == {event["data"]["payment_id"]}
    assert others.reasons == {order_id: "insufficient_stock"}
    assert "confirmed" not in others.calls
    assert others.calls.index("refund") < others.calls.index("cancelled")
    assert failures() == []


@pytest.mark.parametrize("stopped_during", ["refund", "cancelled"])
def test_worker_stopped_while_undoing_an_order_finishes_after_restart(
    settings, broker, others, workflow, order_id, failures, stopped_during
):
    reached = threading.Event()

    async def hang():
        reached.set()
        await asyncio.sleep(60)

    refuse_stock(others)
    others.before[stopped_during] = hang
    with Worker(settings, others):
        broker.send("order.created", created(order_id))
        wait_until(is_waiting(workflow))
        broker.send(*paid(order_id))
        assert reached.wait(15)
        assert workflow() == ("compensating", "insufficient_stock", None)
    others.before.clear()
    with Worker(settings, others):
        wait_until(lambda: workflow() == undone("insufficient_stock"))
    assert len(others.refunded) == 1
    assert failures() == []


def test_order_that_cannot_be_undone_keeps_its_reason(
    worker, broker, others, workflow, order_id, failures
):
    """Whoever tries again needs to know that it must be refunded, and why."""
    refuse_stock(others)
    others.answers["refund"] = httpx2.Response(500)
    broker.send("order.created", created(order_id))
    wait_until(is_waiting(workflow))
    broker.send(*paid(order_id))
    wait_until(lambda: workflow() == ("failed", "insufficient_stock", "compensating"))
    assert others.calls.count("refund") == 4
    assert others.calls.count("deduct") == 1
    assert "cancelled" not in others.calls
    assert len(failures()) == 1


# Calls that fail


@pytest.mark.parametrize("failing", ["pay", "paid", "deduct", "confirmed", "sync", "refund"])
def test_temporary_failure_is_tried_again_until_the_order_finishes(
    worker, broker, others, workflow, order_id, database_url, failures, failing
):
    async def recover_on_the_third_call():
        if others.calls.count(failing) == 3:
            del others.answers[failing]

    if failing == "refund":
        refuse_stock(others)
    others.answers[failing] = httpx2.Response(503)
    others.before[failing] = recover_on_the_third_call
    broker.send("order.created", created(order_id))
    wait_until(is_waiting(workflow))
    broker.send(*paid(order_id))
    end = undone("insufficient_stock") if failing == "refund" else ("completed", None, None)
    wait_until(lambda: workflow() == end)
    assert others.calls.count(failing) == 3
    outcomes = run_sql(
        database_url,
        "SELECT outcome, attempt FROM activity_log WHERE step ="
        " (SELECT step FROM workflow_steps WHERE attempts = 3) ORDER BY id",
    )
    assert outcomes == [("retrying", 1), ("retrying", 2), ("succeeded", 3)]
    left = "SELECT count(*) FROM workflow_steps WHERE last_error IS NOT NULL AND status = 'pending'"
    assert run_sql(database_url, left) == [(0,)]
    assert failures() == []


@pytest.mark.parametrize(
    ("status", "attempts"), [(503, 4), (429, 4), (422, 1)], ids=["outage", "busy", "refused"]
)
@pytest.mark.parametrize("failing", ["pay", "deduct", "sync"])
def test_permanent_failure_is_recorded_and_stops_the_order(
    worker, broker, others, workflow, order_id, database_url, failures, failing, status, attempts
):
    others.answers[failing] = httpx2.Response(status, json={"error": {"code": "Private Name"}})
    broker.send("order.created", created(order_id))
    if failing != "pay":
        wait_until(is_waiting(workflow))
        broker.send(*paid(order_id))
    wait_until(lambda: workflow() == ("failed", "step_failed", "in_progress"))
    [(body, queue, error, tried, recorded_order)] = failures()
    assert json.loads(body)["data"]["order_id"] == recorded_order == order_id
    names = {"pay": "order-created", "deduct": "payment-events", "sync": "customer-sync"}
    assert queue == f"integration.{names[failing]}"
    assert str(status) in error
    assert "Private" not in error
    assert tried == others.calls.count(failing) == attempts
    outcomes = "SELECT outcome FROM activity_log WHERE outcome != 'succeeded' ORDER BY id"
    assert run_sql(database_url, outcomes) == [("retrying",)] * (attempts - 1) + [("failed",)]


def test_waiting_retry_does_not_hold_up_other_orders(
    settings, broker, others, workflow, order_id, failures
):
    """Only the first order's payment request fails, and its next attempt is a minute away."""
    slow = settings.model_copy(update={"retry_delays_seconds": [60.0], "messages_at_once": 1})
    others.answers["pay"] = httpx2.Response(503)
    with Worker(slow, others):
        broker.send("order.created", created(str(uuid.uuid4())))
        wait_until(lambda: others.calls == ["pay"])
        del others.answers["pay"]
        broker.send("order.created", created(order_id))
        wait_until(is_waiting(workflow))


def test_payment_result_settles_a_request_that_seemed_to_fail(
    worker, broker, others, workflow, order_id, database_url, failures
):
    """The payment was made, but every answer to the request was lost."""

    async def send_result_on_the_last_attempt():
        if others.calls.count("pay") == 4:
            await asyncio.to_thread(broker.send, *paid(order_id))
            await asyncio.to_thread(wait_until, is_completed(workflow))

    others.answers["pay"] = httpx2.ReadTimeout("too slow")
    others.before["pay"] = send_result_on_the_last_attempt
    broker.send("order.created", created(order_id))
    wait_until(is_completed(workflow))
    time.sleep(0.5)
    assert workflow() == ("completed", None, None)
    assert steps(database_url)["payment_requested"][0] == "succeeded"
    assert failures() == []


def test_result_for_an_order_that_has_failed_is_kept(
    worker, broker, others, workflow, order_id, failures
):
    others.answers["pay"] = httpx2.ReadTimeout("too slow")
    broker.send("order.created", created(order_id))
    wait_until(lambda: workflow() == ("failed", "step_failed", "in_progress"))
    broker.send(*paid(order_id))
    wait_until(lambda: len(failures()) == 2)
    assert workflow() == ("failed", "step_failed", "in_progress")


# Messages that cannot be used


@pytest.mark.parametrize(
    "body",
    [
        b"not json",
        b"\xff\x00",
        b"[1]",
        b'{"event_type": "order.created"}',
        json.dumps(make_event("order.created", {})).encode(),
    ],
)
def test_unreadable_message_is_recorded_and_does_not_block_others(
    worker, broker, workflow, order_id, failures, body
):
    broker.send("order.created", body, created(order_id))
    wait_until(is_waiting(workflow))
    [(kept, queue, error, attempts, order)] = wait_until(failures)
    assert kept == body.decode(errors="replace").replace("\x00", "\ufffd")
    assert (queue, attempts, order) == ("integration.order-created", 1, None)
    assert error


def test_result_for_an_unknown_order_is_recorded(worker, broker, order_id, failures):
    broker.send(*paid(order_id))
    [(_, queue, error, _, order)] = wait_until(failures)
    assert (queue, error, order) == ("integration.payment-events", "The order is not known", None)


def test_message_left_in_the_dead_letter_queue_is_recorded(worker, broker, order_id, failures):
    """RabbitMQ, or an earlier version of the Engine, put it there without saying why."""
    body = created(order_id)
    broker.send_to_queue(DEAD_LETTER_QUEUE, body)
    [(kept, queue, error, attempts, _)] = wait_until(failures)
    assert (kept, queue, attempts) == (body.decode(), "unknown", 1)
    assert error


def test_unexpected_error_is_recorded_once_the_database_works(
    worker, broker, workflow, order_id, database_url, failures
):
    broken = str(uuid.uuid4())
    run_sql(database_url, "ALTER TABLE workflows RENAME TO hidden")
    try:
        broker.send("order.created", created(broken))
        time.sleep(0.5)
    finally:
        run_sql(database_url, "ALTER TABLE hidden RENAME TO workflows")
    [(body, *_)] = wait_until(failures)
    assert json.loads(body)["data"]["order_id"] == broken
    broker.send("order.created", created(order_id))
    wait_until(is_waiting(workflow))


def test_unexpected_error_stops_the_order(
    worker, broker, others, workflow, order_id, failures, monkeypatch
):
    others.answers["deduct"] = RuntimeError("Private Name")
    broker.send("order.created", created(order_id))
    wait_until(is_waiting(workflow))
    broker.send(*paid(order_id))
    wait_until(lambda: workflow() == ("failed", "engine_error", "in_progress"))
    [(_, _, error, _, _)] = failures()
    assert "Private" not in error


# Webhooks that never arrive


def payment(order_id: str, status: str) -> dict:
    return {
        "id": str(uuid.uuid4()),
        "order_id": order_id,
        "amount_minor": 499800,
        "currency": "INR",
        "status": status,
        "failure_code": "card_declined" if status == "failed" else None,
    }


@pytest.fixture
def impatient_worker(settings, others, broker):
    settings = settings.model_copy(update={"reconcile_after_seconds": 0.3})
    with Worker(settings, others) as worker:
        yield worker


@pytest.mark.parametrize(
    ("status", "end"),
    [
        ("succeeded", ("completed", None, None)),
        ("failed", undone("payment_declined")),
        ("refunded", ("failed", "payment_unresolved", "in_progress")),
        (None, ("failed", "payment_unresolved", "in_progress")),
    ],
)
def test_missing_webhook_is_resolved_by_asking_payment(
    impatient_worker, broker, others, workflow, order_id, database_url, failures, status, end
):
    others.known_payment = payment(order_id, status) if status else None
    broker.send("order.created", created(order_id))
    wait_until(lambda: workflow() == end)
    assert failures() == []
    message = "SELECT message FROM activity_log WHERE step = 'payment_settled'"
    [(message,)] = run_sql(database_url, message)
    assert "webhook" in message


def test_undecided_payment_is_asked_about_again(
    impatient_worker, broker, others, workflow, order_id
):
    others.known_payment = payment(order_id, "pending")
    broker.send("order.created", created(order_id))
    wait_until(lambda: others.calls.count("find") >= 2)
    assert workflow() == ("awaiting_payment", None, None)
    others.answers["find"] = httpx2.Response(503)
    asked = others.calls.count("find")
    wait_until(lambda: others.calls.count("find") >= asked + 2)
    assert workflow() == ("awaiting_payment", None, None)
    others.known_payment = payment(order_id, "succeeded")
    del others.answers["find"]
    wait_until(is_completed(workflow))


def test_recent_payments_are_not_asked_about(worker, broker, others, workflow, order_id):
    broker.send("order.created", created(order_id))
    wait_until(is_waiting(workflow))
    time.sleep(0.5)
    assert "find" not in others.calls


# Webhooks


def send_webhook(api, event: dict):
    event = {key: value for key, value in event.items() if key not in ("source", "version")}
    body = json.dumps(event).encode()
    headers = {SIGNATURE_HEADER: sign(SECRET, body)}
    return api.post("/api/v1/webhooks/payments", content=body, headers=headers)


def test_webhook_is_stored_once_and_moves_the_order_on(
    api, worker, broker, workflow, order_id, database_url
):
    broker.send("order.created", created(order_id))
    wait_until(is_waiting(workflow))
    event = result(order_id)
    assert [send_webhook(api, event).status_code for _ in range(2)] == [202, 202]
    wait_until(is_completed(workflow))
    stored = run_sql(database_url, "SELECT event_id::text, published_at FROM webhook_events")
    [(event_id, published_at)] = stored
    assert event_id == event["event_id"]
    assert published_at is not None


def test_webhook_that_could_not_be_passed_on_is_passed_on_when_sent_again(
    api, database_url, order_id, monkeypatch
):
    """Payment sends a webhook again after any error."""
    publisher = api.app.state.inbox.publisher
    publish = publisher.publish

    async def fail(event):
        raise PublishError

    monkeypatch.setattr(publisher, "publish", fail)
    event = result(order_id)
    assert send_webhook(api, event).status_code == 503
    query = "SELECT count(*), count(published_at) FROM webhook_events"
    assert run_sql(database_url, query) == [(1, 0)]
    monkeypatch.setattr(publisher, "publish", publish)
    assert send_webhook(api, event).status_code == 202
    assert run_sql(database_url, query) == [(1, 1)]


# Database


def test_migrations_build_exactly_the_tables_the_code_uses(database_url):
    def differences(connection):
        return compare_metadata(MigrationContext.configure(connection), metadata)

    async def compare():
        engine = create_async_engine(database_url)
        async with engine.connect() as connection:
            found = await connection.run_sync(differences)
        await engine.dispose()
        return found

    assert asyncio.run(compare()) == []
    downgrade("integration_engine", database_url, "base")
    tables = "SELECT tablename FROM pg_tables WHERE schemaname = 'public'"
    assert run_sql(database_url, tables) == [("alembic_version",)]
    upgrade("integration_engine", database_url)
