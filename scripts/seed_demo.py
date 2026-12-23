"""Add demo customers and products through the services' APIs. Safe to run again: what already
exists is left as it is.

Run after `docker compose up`: uv run python scripts/seed_demo.py
"""

from dataclasses import dataclass
from pathlib import Path

import httpx2

# Made-up people at example.com, a domain reserved for examples.
CUSTOMERS = [
    {"email": "asha.rao@example.com", "name": "Asha Rao"},
    {"email": "vikram.nair@example.com", "name": "Vikram Nair"},
    {"email": "meera.iyer@example.com", "name": "Meera Iyer"},
]
# Prices in paise: 249900 is ₹2,499.00.
PRODUCTS = [
    {"sku": "DEMO-KEYBOARD", "name": "Mechanical keyboard", "unit_price_minor": 249900},
    {"sku": "DEMO-MOUSE", "name": "Wireless mouse", "unit_price_minor": 89900},
    {"sku": "DEMO-MONITOR", "name": "27-inch monitor", "unit_price_minor": 1899900},
    {"sku": "DEMO-HEADSET", "name": "Headset", "unit_price_minor": 349900},
    {"sku": "DEMO-CABLE", "name": "USB-C cable", "unit_price_minor": 29900},
]
INITIAL_STOCK = 100


@dataclass(frozen=True)
class Urls:
    customers: str
    inventory: str


@dataclass(frozen=True)
class Result:
    created: int
    existing: int


def seed(urls: Urls, api_key: str) -> Result:
    created = existing = 0
    requests = [(f"{urls.customers}/customers", customer) for customer in CUSTOMERS] + [
        (f"{urls.inventory}/products", product | {"initial_stock": INITIAL_STOCK})
        for product in PRODUCTS
    ]
    with httpx2.Client(headers={"X-API-Key": api_key}, timeout=10) as http:
        for url, body in requests:
            response = http.post(url, json=body)
            if response.status_code == 201:
                created += 1
            elif response.status_code == 409:
                existing += 1
            else:
                raise RuntimeError(f"{url} answered {response.status_code}")
    return Result(created, existing)


def read_env(path: Path) -> dict[str, str]:
    lines = path.read_text(encoding="utf-8").splitlines()
    pairs = (line.split("=", 1) for line in lines if "=" in line and not line.startswith("#"))
    return {name.strip(): value.strip() for name, value in pairs}


if __name__ == "__main__":
    env = read_env(Path(__file__).parents[1] / ".env")
    urls = Urls(
        customers=f"http://127.0.0.1:{env.get('CUSTOMER_SERVICE_HOST_PORT', '8002')}/api/v1",
        inventory=f"http://127.0.0.1:{env.get('INVENTORY_SERVICE_HOST_PORT', '8004')}/api/v1",
    )
    result = seed(urls, env["EXTERNAL_CLIENT_API_KEY"])
    print(f"Added {result.created}; {result.existing} were already there.")
