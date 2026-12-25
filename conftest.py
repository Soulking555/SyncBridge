"""A disposable copy of the Compose stack, shared by every test that needs real containers.

It uses its own project name, ports, secrets and volumes, so development data is untouched.
"""

import logging
import os
import secrets
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).parent
PROJECT = "syncbridge-test"
SECRETS = [
    "POSTGRES_ADMIN_PASSWORD",
    "INVENTORY_DB_PASSWORD",
    "PAYMENTS_DB_PASSWORD",
    "INTEGRATION_DB_PASSWORD",
    "NOTIFICATIONS_DB_PASSWORD",
    "SHIPPING_DB_PASSWORD",
    "MONGO_ADMIN_PASSWORD",
    "CUSTOMERS_DB_PASSWORD",
    "ORDERS_DB_PASSWORD",
    "RABBITMQ_PASSWORD",
    "REDIS_PASSWORD",
    "EXTERNAL_CLIENT_API_KEY",
    "ORDER_SERVICE_API_KEY",
    "INTEGRATION_ENGINE_API_KEY",
    "NOTIFICATION_SERVICE_API_KEY",
    "WEBHOOK_SECRET",
    "OPERATOR_PASSWORD",
    "SESSION_SECRET",
]


def run_compose(env: dict[str, str], *args: str) -> subprocess.CompletedProcess[str]:
    command = ["docker", "compose", "--env-file", os.devnull, "-p", PROJECT, *args]
    return subprocess.run(
        command, cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8", timeout=600
    )


def create_vhost(env: dict[str, str], name: str) -> str:
    """A separate area of RabbitMQ, where the packaged Engine does not take the messages.
    Return its address."""
    for command in (
        ("add_vhost", name),
        ("set_permissions", "-p", name, "syncbridge", *[".*"] * 3),
    ):
        result = run_compose(env, "exec", "-T", "rabbitmq", "rabbitmqctl", *command)
        assert result.returncode == 0, result.stderr
    return f"amqp://syncbridge:{env['RABBITMQ_PASSWORD']}@127.0.0.1:55672/{name}"


@pytest.fixture(autouse=True)
def keep_logging_configuration():
    """Building an application replaces the log handlers."""
    root = logging.getLogger()
    handlers, level = root.handlers[:], root.level
    yield
    root.handlers[:] = handlers
    root.setLevel(level)


@pytest.fixture(scope="session")
def env() -> dict[str, str]:
    clean = {name: value for name, value in os.environ.items() if name not in SECRETS}
    return clean | {
        **{name: secrets.token_hex(16) for name in SECRETS},
        "POSTGRES_HOST_PORT": "55432",
        "MONGO_HOST_PORT": "57017",
        "RABBITMQ_HOST_PORT": "55672",
        "RABBITMQ_UI_HOST_PORT": "55673",
        "REDIS_HOST_PORT": "56379",
        "ORDER_SERVICE_HOST_PORT": "58001",
        "CUSTOMER_SERVICE_HOST_PORT": "58002",
        "PAYMENT_SERVICE_HOST_PORT": "58003",
        "INVENTORY_SERVICE_HOST_PORT": "58004",
        "ENGINE_API_HOST_PORT": "58005",
        "DASHBOARD_HOST_PORT": "55173",
        "NOTIFICATION_SERVICE_HOST_PORT": "58006",
        "MAILPIT_HOST_PORT": "58025",
        "SHIPPING_SERVICE_HOST_PORT": "58007",
        "PACK_AFTER_SECONDS": "1",
        "SHIP_AFTER_SECONDS": "1",
        "DELIVER_AFTER_SECONDS": "2",
        # Shorter than normal, but tok_delayed (15 seconds) is still settled by its webhook.
        "RETRY_DELAYS_SECONDS": "[2, 8, 15]",
        "RECONCILE_AFTER_SECONDS": "20",
        "RECONCILE_EVERY_SECONDS": "1",
    }


@pytest.fixture(scope="session")
def stack(env):
    remove = ("down", "--volumes", "--rmi", "local")
    run_compose(env, *remove)
    try:
        result = run_compose(env, "up", "--detach", "--build", "--wait")
        assert result.returncode == 0, result.stderr
        yield env
    finally:
        run_compose(env, *remove)
