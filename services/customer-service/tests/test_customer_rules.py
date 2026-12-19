"""Behaviour that is decided before the database is reached, so no database is needed."""

import base64
import logging
import uuid

import pytest
from customer_service.main import build_app
from customer_service.settings import CustomerSettings
from fastapi.testclient import TestClient
from pydantic import SecretStr
from syncbridge_common.settings import ConfigurationError, load_settings

KEYS = {
    "external-client": "c" * 32,
    "order-service": "o" * 32,
    "integration-engine": "e" * 32,
}
CUSTOMER = {"email": "ada@example.com", "name": "Ada Example"}
SUMMARY = {"total_minor": 4998, "currency": "USD", "confirmed_at": "2026-12-18T10:00:00Z"}
ID = str(uuid.uuid4())


@pytest.fixture(autouse=True)
def keep_logging_configuration():
    root = logging.getLogger()
    handlers, level = root.handlers[:], root.level
    yield
    root.handlers[:] = handlers
    root.setLevel(level)


@pytest.fixture
def client() -> TestClient:
    """Points at a port where nothing listens. Startup is not run."""
    settings = CustomerSettings(
        service_name="customer-service",
        api_keys={name: SecretStr(key) for name, key in KEYS.items()},
        mongo_url=SecretStr("mongodb://127.0.0.1:1/customers_db"),
        mongo_timeout_ms=100,
    )
    return TestClient(build_app(settings))


def call(client, method, path, caller="external-client", **kwargs):
    headers = {"X-API-Key": KEYS[caller]} if caller else {}
    return client.request(method, f"/api/v1{path}", headers=headers, **kwargs)


ENDPOINTS = [
    ("POST", "/customers", CUSTOMER, {"external-client"}),
    ("GET", "/customers", None, {"external-client", "integration-engine"}),
    ("GET", f"/customers/{ID}", None, set(KEYS)),
    ("PATCH", f"/customers/{ID}", {"name": "New"}, {"external-client"}),
    ("GET", f"/customers/{ID}/order-summary", None, {"external-client", "integration-engine"}),
    ("PUT", f"/customers/{ID}/orders/{ID}", SUMMARY, {"integration-engine"}),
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


def test_unreachable_database_gives_a_safe_503(client):
    error = call(client, "GET", f"/customers/{ID}").json()["error"]
    assert error["code"] == "DEPENDENCY_UNAVAILABLE"
    assert "127.0.0.1" not in str(error)


def test_readiness_reports_an_unreachable_database(client):
    response = client.get("/health/ready")
    assert response.status_code == 503
    assert response.json()["checks"] == {"mongodb": "unavailable"}


@pytest.mark.parametrize(
    "change",
    [
        {"email": "not-an-email"},
        {"email": "a b@example.com"},
        {"email": "a" * 250 + "@example.com"},
        {"email": None},
        {"name": ""},
        {"name": "   "},
        {"name": "n" * 201},
        {"phone": "call me"},
        {"address": {"line1": "1 Example St"}},
        {"is_admin": True},
    ],
)
def test_invalid_customer_is_rejected(client, change):
    response = call(client, "POST", "/customers", json=CUSTOMER | change)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_FAILED"


@pytest.mark.parametrize("change", [{"email": None}, {"name": None}, {"id": ID}, {}])
def test_invalid_update_is_rejected(client, change):
    assert call(client, "PATCH", f"/customers/{ID}", json=change).status_code == 422


@pytest.mark.parametrize(
    "change",
    [
        {"total_minor": 0},
        {"total_minor": 49.98},
        {"total_minor": "4998"},
        {"total_minor": 2**63},
        {"currency": "EUR"},
        {"confirmed_at": "2026-12-18T10:00:00"},
        {"email": "ada@example.com"},
    ],
)
def test_invalid_order_summary_is_rejected(client, change):
    path = f"/customers/{ID}/orders/{ID}"
    response = call(client, "PUT", path, "integration-engine", json=SUMMARY | change)
    assert response.status_code == 422


CURSOR_WITHOUT_ZONE = base64.urlsafe_b64encode(f"2026-01-01T00:00:00|{ID}".encode()).decode()


@pytest.mark.parametrize(
    "query",
    [
        "limit=0",
        "limit=101",
        "cursor=nonsense",
        "cursor=%C3%A9",
        f"cursor={CURSOR_WITHOUT_ZONE}",
    ],
)
def test_invalid_list_request_is_rejected(client, query):
    assert call(client, "GET", f"/customers?{query}").status_code == 422


def test_malformed_id_is_rejected(client):
    assert call(client, "GET", "/customers/not-a-uuid").status_code == 422


def test_missing_database_url_stops_startup_and_is_named(monkeypatch):
    monkeypatch.delenv("MONGO_URL", raising=False)
    monkeypatch.setenv("SERVICE_NAME", "customer-service")
    monkeypatch.setenv("API_KEYS", f'{{"external-client": "{"c" * 32}"}}')
    with pytest.raises(ConfigurationError, match="MONGO_URL"):
        load_settings(CustomerSettings)


def test_debug_logging_does_not_include_database_commands(client):
    """The driver's debug log quotes whole documents, which contain personal data."""
    assert not logging.getLogger("pymongo.command").isEnabledFor(logging.DEBUG)
