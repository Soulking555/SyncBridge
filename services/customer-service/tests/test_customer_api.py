"""The service against a real MongoDB."""

import logging
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

import httpx2
import pytest
from customer_service.main import build_app
from customer_service.settings import CustomerSettings
from fastapi.testclient import TestClient
from pydantic import SecretStr
from pymongo import MongoClient

from conftest import run_compose

pytestmark = pytest.mark.infrastructure

ADDRESS = {
    "line1": "1 Example St",
    "line2": None,
    "city": "Springfield",
    "region": "IL",
    "postal_code": "62701",
    "country": "US",
}
SUMMARY = {"total_minor": 4998, "currency": "USD", "confirmed_at": "2026-12-18T10:00:00Z"}


@pytest.fixture
def mongo_url(stack) -> str:
    """Each test starts with an empty database."""
    password = stack["CUSTOMERS_DB_PASSWORD"]
    url = f"mongodb://customers_user:{password}@127.0.0.1:57017/customers_db"
    with MongoClient(url) as mongo:
        database = mongo.get_default_database()
        database.customers.delete_many({})
        database.customer_orders.delete_many({})
    return url


@pytest.fixture
def api(stack, mongo_url):
    root = logging.getLogger()
    handlers, level = root.handlers[:], root.level
    settings = CustomerSettings(
        service_name="customer-service",
        api_keys={
            "external-client": SecretStr(stack["EXTERNAL_CLIENT_API_KEY"]),
            "integration-engine": SecretStr(stack["INTEGRATION_ENGINE_API_KEY"]),
        },
        mongo_url=SecretStr(mongo_url),
    )
    with TestClient(build_app(settings), base_url="http://testserver/api/v1") as client:
        client.headers["X-API-Key"] = stack["EXTERNAL_CLIENT_API_KEY"]
        yield client
    root.handlers[:] = handlers
    root.setLevel(level)


@pytest.fixture
def engine(stack) -> dict[str, str]:
    return {"X-API-Key": stack["INTEGRATION_ENGINE_API_KEY"]}


def create(api, email="ada@example.com", **fields) -> dict:
    response = api.post("/customers", json={"email": email, "name": "Ada Example"} | fields)
    assert response.status_code == 201, response.text
    return response.json()


def test_created_customer_can_be_read_back(api):
    created = create(api, phone="+10000000000", address=ADDRESS)

    assert uuid.UUID(created["id"])
    assert created["phone"] == "+10000000000"
    assert created["address"] == ADDRESS
    assert created["created_at"].endswith("Z")
    assert api.get(f"/customers/{created['id']}").json() == created


def test_phone_and_address_are_optional(api):
    created = create(api)
    assert created["phone"] is None
    assert created["address"] is None


def test_email_is_stored_in_lower_case(api):
    assert create(api, "  Ada@Example.COM ")["email"] == "ada@example.com"


def test_duplicate_email_is_rejected_regardless_of_case(api):
    create(api, "ada@example.com")
    response = api.post("/customers", json={"email": "ADA@example.com", "name": "Other"})
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "EMAIL_EXISTS"


def test_unknown_customer_is_not_found(api, engine):
    path = f"/customers/{uuid.uuid4()}"
    responses = [
        api.get(path),
        api.patch(path, json={"name": "New"}),
        api.get(f"{path}/order-summary"),
        api.put(f"{path}/orders/{uuid.uuid4()}", json=SUMMARY, headers=engine),
    ]
    assert [response.status_code for response in responses] == [404] * 4
    assert {response.json()["error"]["code"] for response in responses} == {"CUSTOMER_NOT_FOUND"}


def test_update_changes_only_the_supplied_fields(api):
    created = create(api, phone="+10000000000", address=ADDRESS)
    response = api.patch(f"/customers/{created['id']}", json={"name": "Ada King"})

    assert response.status_code == 200
    updated = response.json()
    assert updated["updated_at"] > created["updated_at"]
    assert updated == created | {"name": "Ada King", "updated_at": updated["updated_at"]}
    assert api.get(f"/customers/{created['id']}").json() == updated


def test_optional_field_can_be_cleared(api):
    created = create(api, phone="+10000000000")
    assert api.patch(f"/customers/{created['id']}", json={"phone": None}).json()["phone"] is None


def test_update_cannot_take_another_customers_email(api):
    create(api, "ada@example.com")
    other = create(api, "bob@example.com")
    path = f"/customers/{other['id']}"
    assert api.patch(path, json={"email": "Ada@example.com"}).status_code == 409
    assert api.patch(path, json={"email": "BOB@example.com"}).status_code == 200


def test_list_pages_through_every_customer_newest_first(api, mongo_url):
    created = [create(api, f"user{number}@example.com")["id"] for number in range(5)]
    with MongoClient(mongo_url) as mongo:
        for day, customer_id in enumerate(created, start=1):
            change = {"$set": {"created_at": datetime(2026, 1, day, tzinfo=UTC)}}
            mongo.get_default_database().customers.update_one({"_id": customer_id}, change)

    seen, cursor, pages = [], None, 0
    while True:
        params = {"limit": 2} | ({"cursor": cursor} if cursor else {})
        page = api.get("/customers", params=params).json()
        seen += [customer["id"] for customer in page["items"]]
        pages += 1
        cursor = page["next_cursor"]
        if cursor is None:
            break

    assert seen == created[::-1]
    assert pages == 3


def test_list_does_not_skip_customers_created_at_the_same_moment(api, mongo_url):
    created = {create(api, f"user{number}@example.com")["id"] for number in range(4)}
    with MongoClient(mongo_url) as mongo:
        customers = mongo.get_default_database().customers
        moment = customers.find_one()["created_at"]
        customers.update_many({}, {"$set": {"created_at": moment}})

    first = api.get("/customers", params={"limit": 2}).json()
    second = api.get("/customers", params={"limit": 2, "cursor": first["next_cursor"]}).json()
    assert {customer["id"] for customer in first["items"] + second["items"]} == created
    assert second["next_cursor"] is None


def test_empty_list(api):
    assert api.get("/customers").json() == {"items": [], "next_cursor": None}


def test_summary_is_zero_before_any_order(api):
    customer = create(api)
    assert api.get(f"/customers/{customer['id']}/order-summary").json() == {
        "customer_id": customer["id"],
        "order_count": 0,
        "total_spent_minor": 0,
        "currency": "USD",
        "last_order_at": None,
    }


def test_summary_adds_up_only_this_customers_orders(api, engine):
    customer, other = create(api), create(api, "bob@example.com")
    orders = [
        (customer, 1000, "2026-12-18T12:00:00Z"),
        (customer, 500, "2026-12-18T10:00:00Z"),
        (other, 9999, "2026-12-19T10:00:00Z"),
    ]
    for owner, total, confirmed_at in orders:
        body = SUMMARY | {"total_minor": total, "confirmed_at": confirmed_at}
        path = f"/customers/{owner['id']}/orders/{uuid.uuid4()}"
        assert api.put(path, json=body, headers=engine).status_code == 200

    summary = api.get(f"/customers/{customer['id']}/order-summary").json()
    assert summary["order_count"] == 2
    assert summary["total_spent_minor"] == 1500
    assert summary["last_order_at"] == "2026-12-18T12:00:00Z"


def test_repeating_a_sync_changes_nothing(api, engine):
    customer, order_id = create(api), str(uuid.uuid4())
    path = f"/customers/{customer['id']}/orders/{order_id}"
    body = SUMMARY | {"confirmed_at": "2026-12-18T10:00:00.123456Z"}

    first = api.put(path, json=body, headers=engine)
    second = api.put(path, json=body, headers=engine)

    assert first.status_code == second.status_code == 200
    assert first.json() == second.json()
    assert first.json()["order_id"] == order_id
    assert api.get(f"/customers/{customer['id']}/order-summary").json()["order_count"] == 1


def test_sync_with_different_content_is_a_conflict(api, engine):
    customer = create(api)
    path = f"/customers/{customer['id']}/orders/{uuid.uuid4()}"
    api.put(path, json=SUMMARY, headers=engine)

    response = api.put(path, json=SUMMARY | {"total_minor": 1}, headers=engine)

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "IDEMPOTENCY_CONFLICT"
    summary = api.get(f"/customers/{customer['id']}/order-summary").json()
    assert summary["total_spent_minor"] == 4998


@pytest.fixture
def container(stack, mongo_url):
    """The packaged service, as it runs in Docker."""
    headers = {"X-API-Key": stack["EXTERNAL_CLIENT_API_KEY"]}
    with httpx2.Client(base_url="http://127.0.0.1:58002", headers=headers) as client:
        yield client


def test_container_is_ready(container):
    assert container.get("/health/ready").json() == {"status": "ok", "checks": {"mongodb": "ok"}}


def test_simultaneous_requests_create_one_customer(container):
    def attempt(_):
        body = {"email": "ada@example.com", "name": "Ada Example"}
        return container.post("/api/v1/customers", json=body).status_code

    with ThreadPoolExecutor(8) as pool:
        statuses = list(pool.map(attempt, range(8)))
    assert sorted(statuses) == [201] + [409] * 7


def test_simultaneous_syncs_count_once(container, engine):
    body = {"email": "ada@example.com", "name": "Ada Example"}
    customer = container.post("/api/v1/customers", json=body).json()["id"]
    path = f"/api/v1/customers/{customer}/orders/{uuid.uuid4()}"

    with ThreadPoolExecutor(8) as pool:
        responses = list(
            pool.map(lambda _: container.put(path, json=SUMMARY, headers=engine), range(8))
        )
    assert [response.status_code for response in responses] == [200] * 8
    summary = container.get(f"/api/v1/customers/{customer}/order-summary").json()
    assert summary["order_count"] == 1


def test_container_runs_as_a_normal_user_and_logs_no_personal_data(stack, container):
    email = f"private-{uuid.uuid4()}@example.com"
    container.post("/api/v1/customers", json={"email": email, "name": "Private Name"})

    assert run_compose(stack, "exec", "-T", "customer-service", "id", "-u").stdout.strip() != "0"
    logs = run_compose(stack, "logs", "customer-service").stdout
    assert "Request completed" in logs
    assert email not in logs
    assert "Private Name" not in logs
