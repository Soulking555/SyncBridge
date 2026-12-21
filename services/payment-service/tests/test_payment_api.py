"""The service against a real PostgreSQL and a stand-in for the Engine's webhook endpoint."""

import asyncio
import json
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx2
import pytest
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from fastapi.testclient import TestClient
from payment_service.main import build_app
from payment_service.settings import PaymentSettings
from payment_service.tables import metadata
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from syncbridge_common.postgres import downgrade, upgrade
from syncbridge_common.webhooks import is_valid_signature

from conftest import run_compose

pytestmark = pytest.mark.infrastructure

SECRET = "w" * 32


def run_sql(url: str, *statements: str, isolation_level: str = "READ COMMITTED") -> list:
    """Run statements and return the rows of the last one."""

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


class Receiver:
    """A web server that records each webhook and answers with the next status in `answers`,
    or 202 when none are left. A status of None hangs for longer than the sender waits."""

    def __init__(self) -> None:
        self.received: list[tuple[dict[str, str], bytes, float]] = []
        self.answers: list[int | None] = []
        receiver = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = self.rfile.read(int(self.headers["Content-Length"]))
                receiver.received.append((dict(self.headers.items()), body, time.time()))
                status = receiver.answers.pop(0) if receiver.answers else 202
                if status is None:
                    time.sleep(1.5)
                    return
                self.send_response(status)
                self.end_headers()

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}/api/v1/webhooks/payments"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def events(self) -> list[dict]:
        return [json.loads(body) for _, body, _ in self.received]

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def receiver():
    receiver = Receiver()
    yield receiver
    receiver.close()


@pytest.fixture(scope="module")
def created_database(stack):
    """A database of its own, so that the packaged service does not settle these payments."""
    server = f"postgresql+asyncpg://postgres:{stack['POSTGRES_ADMIN_PASSWORD']}@127.0.0.1:55432"
    run_sql(f"{server}/postgres", "CREATE DATABASE payments_check", isolation_level="AUTOCOMMIT")
    url = f"{server}/payments_check"
    upgrade("payment_service", url)
    yield url
    run_sql(f"{server}/postgres", "DROP DATABASE payments_check", isolation_level="AUTOCOMMIT")


@pytest.fixture
def database_url(created_database):
    run_sql(created_database, "TRUNCATE payments, webhook_deliveries")
    return created_database


@pytest.fixture
def settings(stack, database_url, receiver) -> PaymentSettings:
    return PaymentSettings(
        api_keys={"integration-engine": SecretStr(stack["INTEGRATION_ENGINE_API_KEY"])},
        database_url=SecretStr(database_url),
        webhook_url=receiver.url,
        webhook_secret=SecretStr(SECRET),
        webhook_timeout_seconds=0.5,
        webhook_retry_delays_seconds=[0.2, 0.2],
        payment_delay_seconds=0.1,
        delayed_payment_seconds=1.5,
        worker_interval_seconds=0.05,
    )


def open_app(settings, stack) -> TestClient:
    headers = {"X-API-Key": stack["INTEGRATION_ENGINE_API_KEY"]}
    return TestClient(build_app(settings), base_url="http://testserver/api/v1", headers=headers)


@pytest.fixture
def api(settings, stack):
    with open_app(settings, stack) as client:
        yield client


def pay(api, token="tok_success", order_id=None, amount=499800, **kwargs):
    body = {
        "order_id": order_id or str(uuid.uuid4()),
        "amount_minor": amount,
        "currency": "INR",
        "payment_token": token,
    }
    return api.post("/payments", json=body, **kwargs)


def wait_for_result(api, payment) -> dict:
    def finished():
        current = api.get(f"/payments/{payment['id']}").json()
        return current if current["status"] != "pending" else None

    return wait_until(finished)


def deliveries(url) -> list:
    return run_sql(
        url,
        "SELECT status, attempts, last_response_code, next_attempt_at IS NULL,"
        " delivered_at IS NOT NULL FROM webhook_deliveries",
    )


# Payments


def test_payment_starts_pending_and_then_succeeds(api):
    response = pay(api)
    assert response.status_code == 202, response.text
    payment = response.json()
    assert payment["status"] == "pending"
    assert payment["amount_minor"] == 499800
    assert payment["currency"] == "INR"
    assert "payment_token" not in payment
    result = wait_for_result(api, payment)
    assert result["status"] == "succeeded"
    assert result["failure_code"] is None


@pytest.mark.parametrize(
    ("token", "code"), [("tok_declined", "card_declined"), ("tok_unheard_of", "invalid_token")]
)
def test_declined_payment_is_reported(api, receiver, token, code):
    payment = pay(api, token).json()
    result = wait_for_result(api, payment)
    assert (result["status"], result["failure_code"]) == ("failed", code)
    [event] = wait_until(receiver.events)
    assert event["event_type"] == "payment.failed"
    assert event["data"]["failure_code"] == code


def test_delayed_payment_takes_longer(api):
    payment = pay(api, "tok_delayed").json()
    time.sleep(0.7)
    assert api.get(f"/payments/{payment['id']}").json()["status"] == "pending"
    assert wait_for_result(api, payment)["status"] == "succeeded"


def test_repeated_request_charges_once(api, receiver, database_url):
    order_id = str(uuid.uuid4())
    with ThreadPoolExecutor(8) as pool:
        responses = list(pool.map(lambda _: pay(api, order_id=order_id), range(8)))
    assert {response.status_code for response in responses} == {202}
    assert len({response.json()["id"] for response in responses}) == 1
    wait_for_result(api, responses[0].json())
    # Repeating it later returns the result rather than starting again.
    assert pay(api, order_id=order_id).json()["status"] == "succeeded"
    time.sleep(0.3)
    assert run_sql(database_url, "SELECT count(*) FROM payments") == [(1,)]
    assert len(receiver.received) == 1


@pytest.mark.parametrize("change", [{"amount": 1}, {"token": "tok_declined"}])
def test_same_order_with_different_payment_is_a_conflict(api, change):
    order_id = str(uuid.uuid4())
    pay(api, order_id=order_id)
    response = pay(api, order_id=order_id, **change)
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "IDEMPOTENCY_CONFLICT"


def test_payment_can_be_found_by_order(api):
    order_id = str(uuid.uuid4())
    payment = pay(api, order_id=order_id).json()
    [found] = api.get("/payments", params={"order_id": order_id}).json()["items"]
    assert found["id"] == payment["id"]
    assert api.get("/payments", params={"order_id": str(uuid.uuid4())}).json() == {"items": []}


def test_unknown_payment_is_not_found(api):
    path = f"/payments/{uuid.uuid4()}"
    for response in (api.get(path), api.post(f"{path}/refund")):
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "PAYMENT_NOT_FOUND"


# Refunds


def test_refund_happens_once(api):
    payment = pay(api).json()
    wait_for_result(api, payment)
    with ThreadPoolExecutor(5) as pool:
        responses = list(
            pool.map(lambda _: api.post(f"/payments/{payment['id']}/refund"), range(5))
        )
    assert {response.status_code for response in responses} == {200}
    assert len({response.text for response in responses}) == 1
    assert responses[0].json()["status"] == "refunded"
    assert responses[0].json()["refunded_at"] is not None


@pytest.mark.parametrize("token", ["tok_delayed", "tok_declined"])
def test_only_a_successful_payment_can_be_refunded(api, token):
    payment = pay(api, token).json()
    if token == "tok_declined":
        wait_for_result(api, payment)
    response = api.post(f"/payments/{payment['id']}/refund")
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "PAYMENT_NOT_REFUNDABLE"


# Webhooks


def test_webhook_is_signed_and_complete(api, receiver, database_url):
    correlation_id = str(uuid.uuid4())
    payment = pay(api, headers={"X-Correlation-ID": correlation_id}).json()
    wait_until(lambda: receiver.received)
    headers, body, _ = receiver.received[0]
    assert is_valid_signature(SECRET, body, headers["X-SyncBridge-Signature"])
    assert headers["Content-Type"] == "application/json"
    assert headers["X-Correlation-ID"] == correlation_id
    event = json.loads(body)
    assert event.keys() == {"event_id", "event_type", "occurred_at", "correlation_id", "data"}
    assert event["event_type"] == "payment.succeeded"
    assert event["correlation_id"] == correlation_id
    assert event["data"] == {
        "payment_id": payment["id"],
        "order_id": payment["order_id"],
        "amount_minor": 499800,
        "currency": "INR",
        "failure_code": None,
    }
    wait_until(lambda: deliveries(database_url) == [("delivered", 1, 202, True, True)])


def test_webhook_is_retried_until_accepted(api, receiver, database_url):
    receiver.answers = [503, None]
    pay(api)
    wait_until(lambda: deliveries(database_url) == [("delivered", 3, 202, True, True)])
    assert len({event["event_id"] for event in receiver.events()}) == 1
    for headers, body, received_at in receiver.received:
        # Signed again each time, because an old signature would be refused.
        assert is_valid_signature(SECRET, body, headers["X-SyncBridge-Signature"])
        signed_at = int(headers["X-SyncBridge-Signature"].split(",")[0].removeprefix("t="))
        assert abs(received_at - signed_at) < 2


def test_webhook_is_given_up_after_the_last_attempt(api, receiver, database_url):
    receiver.answers = [500, 401, 422]
    pay(api)
    wait_until(lambda: deliveries(database_url) == [("exhausted", 3, 422, True, False)])
    time.sleep(0.5)
    assert len(receiver.received) == 3


def test_duplicate_token_sends_the_same_webhook_twice(api, receiver):
    pay(api, "tok_duplicate_webhook")
    wait_until(lambda: len(receiver.received) == 2)
    first, second = receiver.events()
    assert first == second
    time.sleep(0.3)
    assert len(receiver.received) == 2


def test_no_webhook_token_stays_silent(api, receiver, database_url):
    payment = pay(api, "tok_no_webhook").json()
    assert wait_for_result(api, payment)["status"] == "succeeded"
    time.sleep(0.3)
    assert receiver.received == []
    assert deliveries(database_url) == [("suppressed", 0, None, True, False)]


def test_work_left_by_a_stopped_service_is_finished_by_the_next(
    settings, stack, receiver, database_url
):
    slow = settings.model_copy(update={"payment_delay_seconds": 1})
    with open_app(slow, stack) as api:
        pay(api)
    assert receiver.received == []
    with open_app(settings, stack):
        wait_until(lambda: receiver.received)


def test_two_copies_of_the_service_do_not_repeat_each_other(settings, stack, receiver):
    with open_app(settings, stack) as api, open_app(settings, stack):
        for _ in range(20):
            pay(api)
        wait_until(lambda: len(receiver.received) >= 20)
        time.sleep(0.5)
    assert len({event["event_id"] for event in receiver.events()}) == 20
    assert len(receiver.received) == 20


# Database and container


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
    downgrade("payment_service", database_url, "base")
    tables = "SELECT tablename FROM pg_tables WHERE schemaname = 'public'"
    assert run_sql(database_url, tables) == [("alembic_version",)]
    upgrade("payment_service", database_url)


def test_container_settles_payments_as_a_normal_user_and_logs_nothing_private(stack):
    headers = {"X-API-Key": stack["INTEGRATION_ENGINE_API_KEY"]}
    base_url = "http://127.0.0.1:58003/api/v1"
    with httpx2.Client(base_url=base_url, headers=headers, timeout=30) as client:
        assert wait_for_result(client, pay(client).json())["status"] == "succeeded"
    user = run_compose(stack, "exec", "-T", "payment-service", "id", "-u").stdout.strip()
    assert user.isdigit()
    assert user != "0"
    logs = run_compose(stack, "logs", "payment-service").stdout
    assert "Request completed" in logs
    for private in ("tok_success", stack["WEBHOOK_SECRET"], stack["PAYMENTS_DB_PASSWORD"]):
        assert private not in logs
