"""Behaviour that is decided before the database is reached, so no database is needed."""

import uuid

import pytest
from fastapi.testclient import TestClient
from inventory_service.main import build_app
from inventory_service.settings import InventorySettings
from pydantic import SecretStr
from syncbridge_common.settings import ConfigurationError, load_settings

KEYS = {
    "external-client": "c" * 32,
    "order-service": "o" * 32,
    "integration-engine": "e" * 32,
}
PRODUCT = {"sku": "KB-001", "name": "Keyboard", "unit_price_minor": 249900}
ADJUSTMENT = {"quantity_delta": 5, "reason": "restock"}
ORDER = str(uuid.uuid4())
DEDUCTION = {"order_id": ORDER, "items": [{"sku": "KB-001", "quantity": 2}]}


@pytest.fixture
def client() -> TestClient:
    """Points at a port where nothing listens. Startup is not run."""
    settings = InventorySettings(
        api_keys={name: SecretStr(key) for name, key in KEYS.items()},
        database_url=SecretStr("postgresql+asyncpg://user:hidden@127.0.0.1:1/inventory_db"),
        connect_timeout_seconds=0.1,
    )
    return TestClient(build_app(settings))


def call(client, method, path, caller="external-client", **kwargs):
    headers = {"Idempotency-Key": "key-1"} | ({"X-API-Key": KEYS[caller]} if caller else {})
    return client.request(method, f"/api/v1{path}", headers=headers, **kwargs)


CLIENT, ENGINE = {"external-client"}, {"integration-engine"}
ENDPOINTS = [
    ("POST", "/products", PRODUCT, CLIENT),
    ("GET", "/products", None, set(KEYS)),
    ("GET", "/products/KB-001", None, set(KEYS)),
    ("PATCH", "/products/KB-001", {"name": "New"}, CLIENT),
    ("POST", "/products/KB-001/stock-adjustments", ADJUSTMENT, CLIENT),
    ("GET", "/products/KB-001/stock-movements", None, CLIENT),
    ("POST", "/stock-deductions", DEDUCTION, ENGINE),
    ("GET", f"/stock-deductions/{ORDER}", None, ENGINE),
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
    error = call(client, "GET", "/products").json()["error"]
    assert error["code"] == "DEPENDENCY_UNAVAILABLE"
    assert "127.0.0.1" not in str(error)


def test_readiness_reports_an_unreachable_database(client):
    response = client.get("/health/ready")
    assert response.status_code == 503
    assert response.json()["checks"] == {"postgresql": "unavailable"}


@pytest.mark.parametrize(
    "change",
    [
        {"sku": "kb-001"},
        {"sku": "KB,001"},
        {"sku": "A" * 65},
        {"name": " "},
        {"name": "Key\x00board"},
        {"unit_price_minor": -1},
        {"unit_price_minor": 24.99},
        {"unit_price_minor": "2499"},
        {"unit_price_minor": 2**63},
        {"initial_stock": -1},
        {"initial_stock": 2**31},
        {"reorder_level": -1},
        {"currency": "USD"},
    ],
)
def test_invalid_product_is_rejected(client, change):
    assert call(client, "POST", "/products", json=PRODUCT | change).status_code == 422


@pytest.mark.parametrize(
    "change", [{}, {"name": None}, {"is_active": None}, {"sku": "X"}, {"on_hand": 5}]
)
def test_invalid_update_is_rejected(client, change):
    assert call(client, "PATCH", "/products/KB-001", json=change).status_code == 422


@pytest.mark.parametrize(
    "change",
    [
        {"quantity_delta": 0},
        {"quantity_delta": -5},  # A restock cannot remove stock.
        {"quantity_delta": 2**31},
        {"quantity_delta": 1.5},
        {"reason": "order"},
        {"reason": "initial"},
    ],
)
def test_invalid_adjustment_is_rejected(client, change):
    path = "/products/KB-001/stock-adjustments"
    assert call(client, "POST", path, json=ADJUSTMENT | change).status_code == 422


def test_adjustment_needs_an_idempotency_key(client):
    path = "/api/v1/products/KB-001/stock-adjustments"
    headers = {"X-API-Key": KEYS["external-client"]}
    assert client.post(path, json=ADJUSTMENT, headers=headers).status_code == 400
    for key in ("", "k" * 101):
        headers["Idempotency-Key"] = key
        assert client.post(path, json=ADJUSTMENT, headers=headers).status_code == 422


@pytest.mark.parametrize(
    "items",
    [
        [],
        [{"sku": "KB-001", "quantity": 0}],
        [{"sku": "KB-001", "quantity": 1001}],
        [{"sku": "KB-001", "quantity": 1}, {"sku": "KB-001", "quantity": 2}],
        [{"sku": f"KB-{number}", "quantity": 1} for number in range(51)],
    ],
)
def test_invalid_deduction_is_rejected(client, items):
    body = DEDUCTION | {"items": items}
    response = call(client, "POST", "/stock-deductions", "integration-engine", json=body)
    assert response.status_code == 422


@pytest.mark.parametrize(
    "query",
    ["limit=0", "limit=101", "cursor=nonsense", "skus=", "skus=kb", "skus=" + "A," * 50 + "B"],
)
def test_invalid_list_request_is_rejected(client, query):
    assert call(client, "GET", f"/products?{query}").status_code == 422


def test_missing_database_url_stops_startup_and_is_named(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("API_KEYS", f'{{"external-client": "{"c" * 32}"}}')
    with pytest.raises(ConfigurationError, match="DATABASE_URL"):
        load_settings(InventorySettings)
