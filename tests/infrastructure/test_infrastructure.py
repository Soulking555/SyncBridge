"""Checks the Compose infrastructure in a separate, disposable project.

It uses its own project name, ports, secrets and volumes, so development data is untouched.
"""

import json
import os
import secrets
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.infrastructure

ROOT = Path(__file__).parents[2]
PROJECT = "syncbridge-test"
SECRETS = [
    "POSTGRES_ADMIN_PASSWORD",
    "INVENTORY_DB_PASSWORD",
    "PAYMENTS_DB_PASSWORD",
    "INTEGRATION_DB_PASSWORD",
    "MONGO_ADMIN_PASSWORD",
    "CUSTOMERS_DB_PASSWORD",
    "ORDERS_DB_PASSWORD",
    "RABBITMQ_PASSWORD",
    "REDIS_PASSWORD",
]
POSTGRES_DATABASES = ["inventory", "payments", "integration"]
MONGO_DATABASES = ["customers", "orders"]


def compose(env: dict[str, str], *args: str) -> subprocess.CompletedProcess[str]:
    command = ["docker", "compose", "--env-file", os.devnull, "-p", PROJECT, *args]
    return subprocess.run(
        command, cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8", timeout=300
    )


@pytest.fixture(scope="module")
def env() -> dict[str, str]:
    clean = {name: value for name, value in os.environ.items() if name not in SECRETS}
    return clean | {
        **{name: secrets.token_hex(16) for name in SECRETS},
        "POSTGRES_HOST_PORT": "55432",
        "MONGO_HOST_PORT": "57017",
        "RABBITMQ_HOST_PORT": "55672",
        "RABBITMQ_UI_HOST_PORT": "55673",
        "REDIS_HOST_PORT": "56379",
    }


@pytest.fixture(scope="module")
def stack(env):
    compose(env, "down", "--volumes")
    try:
        result = compose(env, "up", "--detach", "--wait")
        assert result.returncode == 0, result.stderr
        yield env
    finally:
        compose(env, "down", "--volumes")


def query_postgres(env: dict[str, str], user: str, database: str, sql: str = "SELECT 1"):
    # Connecting through the service name requires a password; localhost inside the image does not.
    url = f"postgresql://{user}_user@postgres/{database}_db"
    password = f"PGPASSWORD={env[f'{user.upper()}_DB_PASSWORD']}"
    return compose(env, "exec", "-T", "-e", password, "postgres", "psql", url, "-tAc", sql)


def query_mongo(env: dict[str, str], user: str, database: str):
    password = env[f"{user.upper()}_DB_PASSWORD"]
    url = f"mongodb://{user}_user:{password}@localhost/{user}_db"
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
    }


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
