"""Checks the Compose stack: health, isolation between services, and required secrets."""

import json

import httpx2
import pytest

from conftest import SECRETS
from conftest import run_compose as compose

pytestmark = pytest.mark.infrastructure

POSTGRES_DATABASES = ["inventory", "payments", "integration"]
MONGO_DATABASES = ["customers", "orders"]


def query_postgres(env: dict[str, str], user: str, database: str, sql: str = "SELECT 1"):
    # Connecting through the service name requires a password; localhost inside the image does not.
    url = f"postgresql://{user}_user@postgres/{database}_db"
    password = f"PGPASSWORD={env[f'{user.upper()}_DB_PASSWORD']}"
    return compose(env, "exec", "-T", "-e", password, "postgres", "psql", url, "-tAc", sql)


def query_mongo(env: dict[str, str], user: str, database: str):
    password = env[f"{user.upper()}_DB_PASSWORD"]
    url = f"mongodb://{user}_user:{password}@localhost:27018/{user}_db"
    script = f"db.getSiblingDB('{database}_db').probe.countDocuments()"
    return compose(env, "exec", "-T", "mongo", "mongosh", url, "--quiet", "--eval", script)


def test_all_services_are_healthy(stack):
    result = compose(stack, "ps", "--format", "json")
    services = [json.loads(line) for line in result.stdout.splitlines()]

    assert {service["Service"]: service["Health"] for service in services} == {
        "postgres": "healthy",
        "mongo": "healthy",
        "rabbitmq": "healthy",
        "redis": "healthy",
        "customer-service": "healthy",
        "inventory-service": "healthy",
        "order-service": "healthy",
        "payment-service": "healthy",
        "engine-api": "healthy",
        "engine-worker": "healthy",
        "dashboard": "healthy",
        "mailpit": "healthy",
        "notification-service": "healthy",
        "shipping-service": "healthy",
    }


def test_dashboard_serves_its_pages_and_passes_api_calls_to_the_engine(stack):
    page = httpx2.get("http://127.0.0.1:55173/workflows/anything")
    assert page.status_code == 200
    assert '<div id="root">' in page.text
    assert "default-src 'self'" in page.headers["Content-Security-Policy"]
    api = httpx2.get("http://127.0.0.1:55173/api/v1/auth/me")
    assert api.status_code == 401
    assert api.json()["error"]["code"] == "UNAUTHENTICATED"


def test_ports_are_only_open_on_this_computer(stack):
    result = compose(stack, "ps", "--format", "json")
    for line in result.stdout.splitlines():
        for port in json.loads(line)["Publishers"]:
            if port["PublishedPort"]:
                assert port["URL"] == "127.0.0.1"


@pytest.mark.parametrize("database", POSTGRES_DATABASES)
@pytest.mark.parametrize("user", POSTGRES_DATABASES)
def test_postgres_user_reaches_only_its_own_database(stack, user, database):
    result = query_postgres(stack, user, database)
    if user == database:
        assert result.returncode == 0, result.stderr
        assert result.stdout.strip() == "1"
    else:
        assert result.returncode != 0
        assert "permission denied for database" in result.stderr


@pytest.mark.parametrize("user", POSTGRES_DATABASES)
def test_postgres_user_can_create_its_own_tables(stack, user):
    result = query_postgres(stack, user, user, "CREATE TABLE probe (id int); DROP TABLE probe")
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("database", MONGO_DATABASES)
@pytest.mark.parametrize("user", MONGO_DATABASES)
def test_mongo_user_reaches_only_its_own_database(stack, user, database):
    result = query_mongo(stack, user, database)
    if user == database:
        assert result.returncode == 0, result.stderr
        assert result.stdout.strip() == "0"
    else:
        assert result.returncode != 0
        assert "not authorized" in result.stderr + result.stdout


def test_redis_requires_a_password(stack):
    command = ("exec", "-T", "-e", "REDISCLI_AUTH=", "redis", "redis-cli", "ping")
    assert "NOAUTH" in compose(stack, *command).stdout


@pytest.mark.parametrize("missing", SECRETS)
def test_missing_secret_stops_startup_and_is_named(env, missing):
    incomplete = {name: value for name, value in env.items() if name != missing}
    result = compose(incomplete, "config", "--quiet")
    assert result.returncode != 0
    assert missing in result.stderr
