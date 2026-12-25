"""The service against a real PostgreSQL, a stand-in mail server and a stand-in Customer
Service."""

import asyncio
import email
import email.policy
import json
import socketserver
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx2
import pytest
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from fastapi.testclient import TestClient
from notification_service.main import build_app
from notification_service.settings import NotificationSettings
from notification_service.tables import metadata
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from syncbridge_common.postgres import downgrade, upgrade

from conftest import run_compose

pytestmark = pytest.mark.infrastructure

CUSTOMER = str(uuid.uuid4())
SERVICE_KEY = "n" * 32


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


class MailServer:
    """Just enough SMTP to receive messages. While `refusing`, it answers every message with a
    temporary error."""

    def __init__(self) -> None:
        self.messages: list[email.message.EmailMessage] = []
        self.refusing = False
        mail = self

        class Handler(socketserver.StreamRequestHandler):
            def reply(self, line: str) -> None:
                self.wfile.write(f"{line}\r\n".encode())

            def handle(self):
                self.reply("220 test")
                while line := self.rfile.readline():
                    command = line.decode().strip().upper()
                    if command.startswith(("EHLO", "HELO")):
                        self.reply("250 test")
                    elif command.startswith(("MAIL", "RCPT", "RSET", "NOOP")):
                        self.reply("250 OK")
                    elif command == "DATA":
                        self.reply("354 go on")
                        data = b""
                        while (part := self.rfile.readline()) not in (b".\r\n", b""):
                            data += part
                        if mail.refusing:
                            self.reply("451 try again later")
                        else:
                            mail.messages.append(
                                email.message_from_bytes(data, policy=email.policy.default)
                            )
                            self.reply("250 queued")
                    elif command == "QUIT":
                        self.reply("221 bye")
                        return
                    else:
                        self.reply("500 unknown")

        self.server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


class Customers:
    """Answers GET /api/v1/customers/{id}. Unknown customers get 404."""

    def __init__(self) -> None:
        self.known = {CUSTOMER: {"id": CUSTOMER, "name": "Asha Rao", "email": "asha@example.com"}}
        self.keys: list[str | None] = []
        customers = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                customers.keys.append(self.headers.get("X-API-Key"))
                found = customers.known.get(self.path.rsplit("/", 1)[-1])
                body = json.dumps(found or {"error": {"code": "CUSTOMER_NOT_FOUND"}}).encode()
                self.send_response(200 if found else 404)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def mail():
    server = MailServer()
    yield server
    server.close()


@pytest.fixture
def customers():
    server = Customers()
    yield server
    server.close()


@pytest.fixture(scope="module")
def created_database(stack):
    """A database of its own, so that the packaged service does not send these."""
    server = f"postgresql+asyncpg://postgres:{stack['POSTGRES_ADMIN_PASSWORD']}@127.0.0.1:55432"
    create = "CREATE DATABASE notifications_check"
    run_sql(f"{server}/postgres", create, isolation_level="AUTOCOMMIT")
    url = f"{server}/notifications_check"
    upgrade("notification_service", url)
    yield url
    drop = "DROP DATABASE notifications_check"
    run_sql(f"{server}/postgres", drop, isolation_level="AUTOCOMMIT")


@pytest.fixture
def database_url(created_database):
    run_sql(created_database, "TRUNCATE notifications")
    return created_database


@pytest.fixture
def settings(stack, database_url, mail, customers) -> NotificationSettings:
    return NotificationSettings(
        api_keys={"integration-engine": SecretStr(stack["INTEGRATION_ENGINE_API_KEY"])},
        database_url=SecretStr(database_url),
        customer_service_url=customers.url,
        service_api_key=SecretStr(SERVICE_KEY),
        smtp_host="127.0.0.1",
        smtp_port=mail.port,
        mail_from="orders@syncbridge.test",
        retry_delays_seconds=[0.2, 0.2],
        worker_interval_seconds=0.05,
    )


@pytest.fixture
def api(settings, stack):
    headers = {"X-API-Key": stack["INTEGRATION_ENGINE_API_KEY"]}
    app = build_app(settings)
    with TestClient(app, base_url="http://testserver/api/v1", headers=headers) as client:
        yield client


def notify(api, kind="order_confirmed", order_id=None, customer_id=CUSTOMER, **changes):
    body = {
        "order_id": order_id or str(uuid.uuid4()),
        "customer_id": customer_id,
        "kind": kind,
        "total_minor": 249900,
        "currency": "INR",
    } | changes
    return api.post("/notifications", json=body)


def find(api, order_id) -> list[dict]:
    return api.get("/notifications", params={"order_id": order_id}).json()["items"]


def settled(api, order_id) -> list[dict]:
    items = find(api, order_id)
    return items if items and all(i["status"] != "pending" for i in items) else []


def test_notification_is_accepted_then_emailed_to_the_customer(api, mail, customers):
    response = notify(api)
    assert response.status_code == 202
    created = response.json()
    assert created["status"] == "pending"
    [sent] = wait_until(lambda: settled(api, created["order_id"]))
    assert (sent["status"], sent["attempts"], sent["last_error"]) == ("sent", 1, None)
    assert sent["sent_at"]
    [message] = mail.messages
    assert message["To"] == "asha@example.com"
    assert message["From"] == "orders@syncbridge.test"
    assert "is confirmed" in message["Subject"]
    assert customers.keys == [SERVICE_KEY]


def test_repeated_request_sends_one_email(api, mail):
    order_id = str(uuid.uuid4())
    first = notify(api, order_id=order_id)
    second = notify(api, order_id=order_id)
    assert (first.status_code, second.status_code) == (202, 200)
    assert first.json()["id"] == second.json()["id"]
    wait_until(lambda: settled(api, order_id))
    time.sleep(0.3)
    assert len(mail.messages) == 1


def test_each_kind_is_sent_once_per_order(api, mail):
    order_id = str(uuid.uuid4())
    notify(api, order_id=order_id)
    notify(api, "order_cancelled", order_id=order_id, reason="insufficient_stock", refunded=True)
    items = wait_until(lambda: len(settled(api, order_id)) == 2 and settled(api, order_id))
    assert {item["kind"] for item in items} == {"order_confirmed", "order_cancelled"}
    assert len(mail.messages) == 2


def test_shipping_emails_are_sent_once_each(api, mail):
    order_id = str(uuid.uuid4())
    notify(api, "order_shipped", order_id=order_id, tracking_number="SB0123456789IN")
    notify(api, "order_delivered", order_id=order_id)
    notify(api, "order_shipped", order_id=order_id, tracking_number="SB0123456789IN")
    items = wait_until(lambda: len(settled(api, order_id)) == 2 and settled(api, order_id))
    assert {item["kind"] for item in items} == {"order_shipped", "order_delivered"}
    assert sorted(m["Subject"].split()[-1] for m in mail.messages) == ["delivered", "way"]


def test_email_is_retried_until_the_mail_server_accepts_it(api, mail):
    mail.refusing = True
    order_id = notify(api).json()["order_id"]
    wait_until(lambda: find(api, order_id)[0]["attempts"] >= 2)
    mail.refusing = False
    [sent] = wait_until(lambda: settled(api, order_id))
    assert sent["status"] == "sent"
    assert len(mail.messages) == 1


def test_email_is_given_up_after_the_last_attempt(api, mail):
    mail.refusing = True
    order_id = notify(api).json()["order_id"]
    [given_up] = wait_until(lambda: settled(api, order_id))
    assert (given_up["status"], given_up["attempts"]) == ("exhausted", 3)
    assert "451" in given_up["last_error"]
    assert mail.messages == []


def test_unknown_customer_is_given_up_at_once(api, mail):
    order_id = notify(api, customer_id=str(uuid.uuid4())).json()["order_id"]
    [given_up] = wait_until(lambda: settled(api, order_id))
    assert (given_up["status"], given_up["attempts"]) == ("exhausted", 1)
    assert given_up["last_error"] == "The customer does not exist"
    assert mail.messages == []


def test_no_personal_data_is_stored(api, database_url):
    order_id = notify(api).json()["order_id"]
    wait_until(lambda: settled(api, order_id))
    rows = run_sql(database_url, "SELECT * FROM notifications")
    assert "asha" not in repr(rows).lower()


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
    downgrade("notification_service", database_url, "base")
    tables = "SELECT tablename FROM pg_tables WHERE schemaname = 'public'"
    assert run_sql(database_url, tables) == [("alembic_version",)]
    upgrade("notification_service", database_url)


def test_container_emails_to_the_test_inbox_as_a_normal_user_and_logs_nothing_private(stack):
    client_key = {"X-API-Key": stack["EXTERNAL_CLIENT_API_KEY"]}
    name = uuid.uuid4().hex
    customer = {"email": f"{name}@example.com", "name": "Private Name"}
    with httpx2.Client(timeout=30) as http:
        created = http.post(
            "http://127.0.0.1:58002/api/v1/customers", json=customer, headers=client_key
        )
        body = {
            "order_id": str(uuid.uuid4()),
            "customer_id": created.json()["id"],
            "kind": "order_confirmed",
            "total_minor": 249900,
            "currency": "INR",
        }
        engine_key = {"X-API-Key": stack["INTEGRATION_ENGINE_API_KEY"]}
        url = "http://127.0.0.1:58006/api/v1/notifications"
        assert http.post(url, json=body, headers=engine_key).status_code == 202

        def delivered():
            found = http.get("http://127.0.0.1:58025/api/v1/search", params={"query": name})
            return found.json()["messages"]

        [message] = wait_until(delivered, timeout=30)
        assert message["To"][0]["Address"] == customer["email"]
    user = run_compose(stack, "exec", "-T", "notification-service", "id", "-u").stdout.strip()
    assert user.isdigit()
    assert user != "0"
    logs = run_compose(stack, "logs", "notification-service").stdout
    assert "Email sent" in logs
    for private in ("Private Name", name, stack["NOTIFICATION_SERVICE_API_KEY"]):
        assert private not in logs
