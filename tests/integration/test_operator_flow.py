"""The whole system as an operator uses it: through the dashboard's address, which serves the
page and passes /api on to the Engine."""

import time
import uuid

import httpx2
import pytest

from conftest import run_compose
from scripts.seed_demo import CUSTOMERS as SEED_CUSTOMERS
from scripts.seed_demo import PRODUCTS as SEED_PRODUCTS
from scripts.seed_demo import Urls, seed

pytestmark = pytest.mark.infrastructure

DASHBOARD = "http://127.0.0.1:55173"
API = f"{DASHBOARD}/api/v1"
TEST_URLS = Urls(
    customers="http://127.0.0.1:58002/api/v1", inventory="http://127.0.0.1:58004/api/v1"
)


def wait_until(condition, timeout: float = 60):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if result := condition():
            return result
        time.sleep(0.2)
    raise AssertionError("the expected result did not arrive in time")


@pytest.fixture
def operator(stack):
    with httpx2.Client(timeout=30) as http:
        body = {"username": "operator", "password": stack["OPERATOR_PASSWORD"]}
        assert http.post(f"{API}/auth/login", json=body).status_code == 200
        yield http


@pytest.fixture
def seeded(stack):
    return seed(TEST_URLS, stack["EXTERNAL_CLIENT_API_KEY"])


def place(operator, token: str) -> str:
    options = operator.get(f"{API}/demo/options").json()
    customer = next(c for c in options["customers"] if c["name"] == SEED_CUSTOMERS[0]["name"])
    order = {
        "customer_id": customer["id"],
        "items": [{"sku": SEED_PRODUCTS[0]["sku"], "quantity": 1}],
        "payment_token": token,
    }
    headers = {"Idempotency-Key": str(uuid.uuid4())}
    response = operator.post(f"{API}/demo/orders", json=order, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()["id"]


def workflow(operator, order_id: str) -> dict | None:
    items = operator.get(f"{API}/workflows", params={"order_id": order_id}).json()["items"]
    return items[0] if items else None


def status(operator, order_id: str) -> str | None:
    found = workflow(operator, order_id)
    return found["status"] if found else None


def test_seed_data_is_created_once(stack):
    key = stack["EXTERNAL_CLIENT_API_KEY"]
    first, second = seed(TEST_URLS, key), seed(TEST_URLS, key)
    assert (
        first.created + first.existing
        == second.existing
        == (len(SEED_CUSTOMERS) + len(SEED_PRODUCTS))
    )
    assert second.created == 0


def test_order_placed_from_the_dashboard_completes_within_5_seconds(operator, seeded):
    started = time.monotonic()
    order_id = place(operator, "tok_success")
    wait_until(lambda: status(operator, order_id) == "completed", timeout=5)
    assert time.monotonic() - started < 5
    detail = operator.get(f"{API}/workflows/{workflow(operator, order_id)['id']}").json()
    assert {step["status"] for step in detail["steps"]} == {"succeeded"}
    assert len(detail["steps"]) == 8


def emails_about(order_id: str) -> list[dict]:
    """From the Mailpit test inbox."""
    query = {"query": f"subject:{order_id[:8].upper()}"}
    found = httpx2.get("http://127.0.0.1:58025/api/v1/search", params=query, timeout=10)
    return found.json()["messages"]


def test_customer_is_emailed_when_the_order_is_confirmed_or_cancelled(operator, seeded):
    confirmed, declined = place(operator, "tok_success"), place(operator, "tok_declined")
    wait_until(lambda: status(operator, confirmed) == "completed")
    wait_until(lambda: status(operator, declined) == "cancelled")
    email = wait_until(lambda: emails_about(confirmed))[-1]  # Before any shipping emails.
    assert email["To"][0]["Address"] == SEED_CUSTOMERS[0]["email"]
    assert email["Subject"].endswith("is confirmed")
    [email] = wait_until(lambda: emails_about(declined))
    assert email["Subject"].endswith("was cancelled")


def test_parcel_is_delivered_and_the_customer_told_at_each_stage(operator, seeded):
    """The test stack moves parcels on after 1, 1 and 2 seconds."""
    order_id = place(operator, "tok_success")
    wait_until(lambda: status(operator, order_id) == "completed")
    path = f"{API}/workflows/{workflow(operator, order_id)['id']}/shipment"

    def delivered():
        shipment = operator.get(path).json()["shipment"]
        return shipment if shipment and shipment["status"] == "delivered" else None

    shipment = wait_until(delivered, timeout=30)
    subjects = wait_until(lambda: len(found := emails_about(order_id)) == 3 and found, timeout=30)
    assert sorted(email["Subject"].split(" ", 3)[-1] for email in subjects) == [
        "has been delivered",
        "is confirmed",
        "is on its way",
    ]
    [shipped] = [email for email in subjects if email["Subject"].endswith("on its way")]
    assert shipment["tracking_number"] in shipped["Snippet"]
    detail = operator.get(f"{API}/workflows/{workflow(operator, order_id)['id']}").json()
    steps = {step["step"]: step["status"] for step in detail["steps"]}
    assert steps["shipment_shipped"] == steps["shipment_delivered"] == "succeeded"


def test_failed_order_is_retried_from_the_dashboard(stack, operator, seeded):
    order_id = place(operator, "tok_delayed")
    wait_until(lambda: status(operator, order_id) == "awaiting_payment")
    assert run_compose(stack, "stop", "inventory-service").returncode == 0
    try:
        wait_until(lambda: status(operator, order_id) == "failed", timeout=120)
    finally:
        result = run_compose(stack, "up", "--detach", "--wait", "inventory-service")
        assert result.returncode == 0, result.stderr
    open_messages = operator.get(f"{API}/failed-messages", params={"status": "open"}).json()
    [message] = [m for m in open_messages["items"] if m["order_id"] == order_id]
    retried = operator.post(f"{API}/failed-messages/{message['id']}/retry")
    assert retried.status_code == 200
    wait_until(lambda: status(operator, order_id) == "completed")
    again = operator.post(f"{API}/failed-messages/{message['id']}/retry")
    assert again.status_code == 409


def test_every_program_runs_without_administrator_rights(stack):
    programs = (
        "customer-service",
        "order-service",
        "payment-service",
        "inventory-service",
        "engine-api",
        "engine-worker",
        "dashboard",
        "notification-service",
        "mailpit",
        "shipping-service",
    )
    for program in programs:
        user = run_compose(stack, "exec", "-T", program, "id", "-u").stdout.strip()
        assert user.isdigit() and user != "0", program


def test_errors_show_no_internal_details(operator):
    response = operator.get(f"{API}/workflows/not-a-uuid")
    assert response.status_code == 422
    text = response.text.lower()
    for leak in ("traceback", "sqlalchemy", "asyncpg", "postgresql://", 'file "'):
        assert leak not in text
