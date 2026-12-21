"""The service against a real PostgreSQL."""

import asyncio
import uuid
from concurrent.futures import ThreadPoolExecutor

import httpx2
import pytest
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from fastapi.testclient import TestClient
from inventory_service.main import build_app
from inventory_service.settings import InventorySettings
from inventory_service.tables import metadata
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import create_async_engine
from syncbridge_common.postgres import downgrade, upgrade

from conftest import run_compose

pytestmark = pytest.mark.infrastructure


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


@pytest.fixture
def database_url(stack) -> str:
    """Each test starts empty. Afterwards stock must equal the sum of its movements."""
    password = stack["INVENTORY_DB_PASSWORD"]
    url = f"postgresql+asyncpg://inventory_user:{password}@127.0.0.1:55432/inventory_db"
    run_sql(url, "TRUNCATE products, stock_levels, stock_deductions, stock_movements")
    yield url
    mismatches = run_sql(
        url,
        """
        SELECT sku, on_hand, COALESCE(SUM(quantity_delta), 0)
        FROM stock_levels LEFT JOIN stock_movements USING (sku)
        GROUP BY sku, on_hand HAVING on_hand <> COALESCE(SUM(quantity_delta), 0)
        """,
    )
    assert mismatches == []


@pytest.fixture
def api(stack, database_url):
    settings = InventorySettings(
        api_keys={
            "external-client": SecretStr(stack["EXTERNAL_CLIENT_API_KEY"]),
            "integration-engine": SecretStr(stack["INTEGRATION_ENGINE_API_KEY"]),
        },
        database_url=SecretStr(database_url),
    )
    with TestClient(build_app(settings), base_url="http://testserver/api/v1") as client:
        client.headers["X-API-Key"] = stack["EXTERNAL_CLIENT_API_KEY"]
        yield client


@pytest.fixture
def engine(stack) -> dict[str, str]:
    return {"X-API-Key": stack["INTEGRATION_ENGINE_API_KEY"]}


@pytest.fixture
def container(stack, database_url):
    """The packaged service, as it runs in Docker."""
    headers = {"X-API-Key": stack["EXTERNAL_CLIENT_API_KEY"]}
    base_url = "http://127.0.0.1:58004/api/v1"
    with httpx2.Client(base_url=base_url, headers=headers, timeout=30) as client:
        yield client


def create(api, sku="KB-001", stock=10, **fields) -> dict:
    body = {"sku": sku, "name": "Keyboard", "unit_price_minor": 249900, "initial_stock": stock}
    response = api.post("/products", json=body | fields)
    assert response.status_code == 201, response.text
    return response.json()


def on_hand(api, sku="KB-001") -> int:
    return api.get(f"/products/{sku}").json()["on_hand"]


def adjust(api, delta, key, reason="correction", sku="KB-001"):
    return api.post(
        f"/products/{sku}/stock-adjustments",
        json={"quantity_delta": delta, "reason": reason},
        headers={"Idempotency-Key": key},
    )


def deduct(api, headers, quantities: dict[str, int], order_id=None):
    items = [{"sku": sku, "quantity": quantity} for sku, quantity in quantities.items()]
    body = {"order_id": order_id or str(uuid.uuid4()), "items": items}
    return api.post("/stock-deductions", json=body, headers=headers)


def movements(api, sku="KB-001") -> list[tuple[int, str]]:
    items = api.get(f"/products/{sku}/stock-movements").json()["items"]
    return [(item["quantity_delta"], item["reason"]) for item in items]


# Products


def test_created_product_can_be_read_back(api):
    created = create(api, stock=7, reorder_level=3)
    assert created["currency"] == "INR"
    assert created["on_hand"] == 7
    assert created["reorder_level"] == 3
    assert created["is_active"] is True
    assert created["created_at"].endswith("Z")
    assert api.get("/products/KB-001").json() == created
    assert movements(api) == [(7, "initial")]


def test_product_without_stock_has_no_movement(api):
    assert create(api, stock=0)["on_hand"] == 0
    assert movements(api) == []


def test_duplicate_sku_is_rejected_and_changes_nothing(api):
    created = create(api)
    body = {"sku": "KB-001", "name": "Other", "unit_price_minor": 1, "initial_stock": 99}
    response = api.post("/products", json=body)
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "SKU_EXISTS"
    assert api.get("/products/KB-001").json() == created


def test_unknown_product_is_not_found(api):
    responses = [
        api.get("/products/NONE"),
        api.patch("/products/NONE", json={"name": "New"}),
        adjust(api, 1, "key", sku="NONE"),
        api.get("/products/NONE/stock-movements"),
    ]
    assert [response.status_code for response in responses] == [404] * 4
    assert {response.json()["error"]["code"] for response in responses} == {"PRODUCT_NOT_FOUND"}


def test_update_changes_only_the_supplied_fields(api):
    created = create(api)
    response = api.patch("/products/KB-001", json={"unit_price_minor": 199900, "reorder_level": 4})
    assert response.status_code == 200
    updated = response.json()
    assert updated["updated_at"] > created["updated_at"]
    assert updated == created | {
        "unit_price_minor": 199900,
        "reorder_level": 4,
        "updated_at": updated["updated_at"],
    }
    assert api.patch("/products/KB-001", json={"is_active": False}).json()["is_active"] is False


def test_list_pages_through_every_product(api):
    skus = [f"P-{number}" for number in range(5)]
    for sku in reversed(skus):
        create(api, sku)
    seen, cursor, pages = [], None, 0
    while pages == 0 or cursor:
        params = {"limit": 2} | ({"cursor": cursor} if cursor else {})
        page = api.get("/products", params=params).json()
        seen += [product["sku"] for product in page["items"]]
        cursor, pages = page["next_cursor"], pages + 1
    assert seen == skus
    assert pages == 3


def test_lookup_returns_only_the_requested_products_that_exist(api):
    for number in range(30):
        create(api, f"P-{number}")
    wanted = [f"P-{number}" for number in range(25)]
    page = api.get("/products", params={"skus": ",".join([*wanted, "NONE"])}).json()
    assert {product["sku"] for product in page["items"]} == set(wanted)
    assert page["next_cursor"] is None


# Adjustments and history


def test_adjustments_change_stock_and_are_recorded_newest_first(api):
    create(api, stock=10)
    assert adjust(api, 5, "delivery-1", "restock").status_code == 201
    assert adjust(api, -3, "damaged-1").status_code == 201
    assert on_hand(api) == 12
    assert movements(api) == [(-3, "correction"), (5, "restock"), (10, "initial")]


def test_repeated_adjustment_changes_stock_once(api):
    create(api, stock=10)
    first, second = adjust(api, 5, "same", "restock"), adjust(api, 5, "same", "restock")
    assert first.status_code == second.status_code == 201
    assert first.json() == second.json()
    assert on_hand(api) == 15


def test_reused_key_with_different_content_is_a_conflict(api):
    create(api, stock=10)
    adjust(api, 5, "same", "restock")
    for response in (adjust(api, 6, "same", "restock"), adjust(api, 5, "same", "correction")):
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "IDEMPOTENCY_CONFLICT"
    assert on_hand(api) == 15


def test_adjustment_cannot_make_stock_negative(api):
    create(api, stock=2)
    response = adjust(api, -3, "too-many")
    assert response.status_code == 409
    error = response.json()["error"]
    assert error["code"] == "INSUFFICIENT_STOCK"
    assert error["details"] == [{"sku": "KB-001", "requested": 3, "available": 2}]
    assert on_hand(api) == 2


def test_stock_has_an_upper_limit(api, database_url):
    create(api, stock=1_000_000)
    change = "UPDATE {} SET {} = 999999999 WHERE sku = 'KB-001'"
    run_sql(
        database_url,
        change.format("stock_levels", "on_hand"),
        change.format("stock_movements", "quantity_delta"),
    )
    response = adjust(api, 2, "overflow", "restock")
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "STOCK_LIMIT_EXCEEDED"


def test_movements_are_paged(api):
    create(api, stock=1)
    for number in range(4):
        adjust(api, 1, f"key-{number}", "restock")
    path = "/products/KB-001/stock-movements"
    first = api.get(path, params={"limit": 3}).json()
    second = api.get(path, params={"limit": 3, "cursor": first["next_cursor"]}).json()
    ids = [item["id"] for item in first["items"] + second["items"]]
    assert len(ids) == len(set(ids)) == 5
    assert second["items"][-1]["reason"] == "initial"
    assert second["next_cursor"] is None


# Deductions


def test_deduction_takes_every_item(api, engine):
    create(api, "A", 10), create(api, "B", 5)
    order_id = str(uuid.uuid4())
    response = deduct(api, engine, {"B": 5, "A": 2}, order_id)
    assert response.status_code == 200
    assert response.json()["status"] == "applied"
    assert (on_hand(api, "A"), on_hand(api, "B")) == (8, 0)
    assert movements(api, "A")[0] == (-2, "order")
    saved = api.get(f"/stock-deductions/{order_id}", headers=engine)
    assert saved.status_code == 200
    assert saved.json() == response.json()


def test_one_short_item_means_nothing_is_deducted(api, engine):
    create(api, "A", 10), create(api, "B", 1), create(api, "C", 0)
    order_id = str(uuid.uuid4())
    response = deduct(api, engine, {"A": 2, "B": 2, "C": 1, "NONE": 1}, order_id)
    assert response.status_code == 409
    error = response.json()["error"]
    assert error["code"] == "INSUFFICIENT_STOCK"
    assert error["details"] == [
        {"sku": "B", "requested": 2, "available": 1},
        {"sku": "C", "requested": 1, "available": 0},
        {"sku": "NONE", "requested": 1, "available": 0},
    ]
    assert [on_hand(api, sku) for sku in "ABC"] == [10, 1, 0]
    saved = api.get(f"/stock-deductions/{order_id}", headers=engine).json()
    assert saved["status"] == "rejected"
    assert saved["rejection_details"] == error["details"]


def test_repeated_deduction_changes_stock_once(api, engine):
    create(api, "A", 10), create(api, "B", 10)
    order_id = str(uuid.uuid4())
    first = deduct(api, engine, {"A": 2, "B": 1}, order_id)
    second = deduct(api, engine, {"B": 1, "A": 2}, order_id)  # Item order does not matter.
    assert first.status_code == second.status_code == 200
    assert first.json() == second.json()
    assert on_hand(api, "A") == 8


def test_rejected_deduction_stays_rejected_after_restocking(api, engine):
    create(api, stock=1)
    order_id = str(uuid.uuid4())
    first = deduct(api, engine, {"KB-001": 2}, order_id)
    adjust(api, 50, "delivery", "restock")
    second = deduct(api, engine, {"KB-001": 2}, order_id)
    assert second.status_code == 409
    assert second.json()["error"]["details"] == first.json()["error"]["details"]
    assert on_hand(api) == 51


def test_reused_order_with_different_items_is_a_conflict(api, engine):
    create(api)
    order_id = str(uuid.uuid4())
    deduct(api, engine, {"KB-001": 1}, order_id)
    response = deduct(api, engine, {"KB-001": 2}, order_id)
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "IDEMPOTENCY_CONFLICT"
    assert on_hand(api) == 9


def test_unlisted_product_can_still_fulfil_an_accepted_order(api, engine):
    create(api)
    api.patch("/products/KB-001", json={"is_active": False})
    assert deduct(api, engine, {"KB-001": 1}).status_code == 200


def test_unknown_deduction_is_not_found(api, engine):
    response = api.get(f"/stock-deductions/{uuid.uuid4()}", headers=engine)
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "DEDUCTION_NOT_FOUND"


# Many requests at once, against the packaged service


def at_once(function, arguments) -> list[int]:
    with ThreadPoolExecutor(len(arguments)) as pool:
        return sorted(response.status_code for response in pool.map(function, arguments))


def test_only_one_of_many_orders_gets_the_last_unit(container, engine):
    # Several rounds, because the first only opens database connections, one after another.
    for number in range(8):
        sku = f"LAST-{number}"
        create(container, sku, stock=1)
        statuses = at_once(lambda _, sku=sku: deduct(container, engine, {sku: 1}), range(12))
        assert statuses == [200] + [409] * 11
        assert on_hand(container, sku) == 0


def test_same_order_sent_many_times_at_once_is_deducted_once(container, engine):
    create(container, stock=10)
    order_id = str(uuid.uuid4())
    statuses = at_once(lambda _: deduct(container, engine, {"KB-001": 2}, order_id), range(8))
    assert statuses == [200] * 8
    assert on_hand(container) == 8


def test_orders_listing_items_in_opposite_order_do_not_deadlock(container, engine):
    create(container, "A", 100), create(container, "B", 100)
    baskets = [{"A": 1, "B": 1}, {"B": 1, "A": 1}] * 10
    assert at_once(lambda basket: deduct(container, engine, basket), baskets) == [200] * 20
    assert (on_hand(container, "A"), on_hand(container, "B")) == (80, 80)


def test_same_adjustment_sent_many_times_at_once_is_applied_once(container):
    create(container, stock=0)
    assert at_once(lambda _: adjust(container, 5, "same", "restock"), range(8)) == [201] * 8
    assert on_hand(container) == 5


def test_container_runs_as_a_normal_user(stack):
    result = run_compose(stack, "exec", "-T", "inventory-service", "id", "-u")
    assert result.stdout.strip().isdigit()
    assert result.stdout.strip() != "0"


# Database


def test_database_itself_refuses_negative_stock(api, database_url):
    create(api)
    with pytest.raises(IntegrityError):
        run_sql(database_url, "UPDATE stock_levels SET on_hand = -1")


def test_migrations_build_exactly_the_tables_the_code_uses(stack):
    """Runs forwards, backwards and forwards again in a temporary database."""
    password = stack["POSTGRES_ADMIN_PASSWORD"]
    server = f"postgresql+asyncpg://postgres:{password}@127.0.0.1:55432"
    run_sql(f"{server}/postgres", "CREATE DATABASE migration_check", isolation_level="AUTOCOMMIT")
    url = f"{server}/migration_check"

    def differences(connection):
        return compare_metadata(MigrationContext.configure(connection), metadata)

    async def compare():
        engine = create_async_engine(url)
        async with engine.connect() as connection:
            result = await connection.run_sync(differences)
        await engine.dispose()
        return result

    try:
        upgrade("inventory_service", url)
        assert asyncio.run(compare()) == []
        downgrade("inventory_service", url, "base")
        tables = "SELECT tablename FROM pg_tables WHERE schemaname = 'public'"
        assert run_sql(url, tables) == [("alembic_version",)]
        upgrade("inventory_service", url)
    finally:
        run_sql(f"{server}/postgres", "DROP DATABASE migration_check", isolation_level="AUTOCOMMIT")
