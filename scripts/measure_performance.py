"""Measure the two speed targets of docs/ARCHITECTURE.md on the running Docker stack.

NFR-3: POST /orders answers within 300 ms for 95% of requests, at 10 requests per second.
NFR-4: an order with immediate payment completes within 5 seconds.

Run after `docker compose up`: uv run python scripts/measure_performance.py
It adds one customer, one product and about 320 orders, all marked as measurement data.
"""

import asyncio
import math
import statistics
import time
import uuid
from pathlib import Path

import httpx2

from scripts.seed_demo import read_env

RATE = 10
SECONDS = 30
TIMED_ORDERS = 20


def percentile(values: list[float], share: float) -> float:
    """Nearest rank: the smallest value with at least `share` percent of values at or below."""
    ordered = sorted(values)
    return ordered[max(0, math.ceil(share / 100 * len(ordered)) - 1)]


class Shop:
    def __init__(self, env: dict[str, str]) -> None:
        port = lambda name, default: env.get(name, default)  # noqa: E731
        self.orders = f"http://127.0.0.1:{port('ORDER_SERVICE_HOST_PORT', '8001')}/api/v1"
        self.customers = f"http://127.0.0.1:{port('CUSTOMER_SERVICE_HOST_PORT', '8002')}/api/v1"
        self.inventory = f"http://127.0.0.1:{port('INVENTORY_SERVICE_HOST_PORT', '8004')}/api/v1"
        self.engine = f"http://127.0.0.1:{port('ENGINE_API_HOST_PORT', '8005')}/api/v1"
        self.key = {"X-API-Key": env["EXTERNAL_CLIENT_API_KEY"]}
        self.password = env["OPERATOR_PASSWORD"]

    async def prepare(self, http: httpx2.AsyncClient) -> tuple[str, str]:
        name = uuid.uuid4().hex[:8]
        customer = {"email": f"perf-{name}@example.com", "name": "Measurement"}
        response = await http.post(f"{self.customers}/customers", json=customer, headers=self.key)
        response.raise_for_status()
        sku = f"PERF-{name}".upper()
        product = {
            "sku": sku,
            "name": "Measurement",
            "unit_price_minor": 100,
            "initial_stock": 100000,
        }
        url = f"{self.inventory}/products"
        (await http.post(url, json=product, headers=self.key)).raise_for_status()
        return response.json()["id"], sku

    async def place(self, http: httpx2.AsyncClient, customer: str, sku: str) -> tuple[float, str]:
        body = {
            "customer_id": customer,
            "items": [{"sku": sku, "quantity": 1}],
            "payment_token": "tok_success",
        }
        headers = self.key | {"Idempotency-Key": str(uuid.uuid4())}
        started = time.perf_counter()
        response = await http.post(f"{self.orders}/orders", json=body, headers=headers)
        elapsed = (time.perf_counter() - started) * 1000
        return elapsed, response.json()["id"] if response.status_code == 201 else ""


async def measure() -> None:
    shop = Shop(read_env(Path(__file__).parents[1] / ".env"))
    limits = httpx2.Limits(max_connections=50)
    async with httpx2.AsyncClient(timeout=10, limits=limits) as http:
        customer, sku = await shop.prepare(http)
        await shop.place(http, customer, sku)  # Fills caches, as in normal use.

        async def later(delay: float):
            await asyncio.sleep(delay)
            return await shop.place(http, customer, sku)

        count = RATE * SECONDS
        results = await asyncio.gather(*(later(i / RATE) for i in range(count)))
        latencies = [ms for ms, order in results if order]
        failed = count - len(latencies)

        login = {"username": "operator", "password": shop.password}
        (await http.post(f"{shop.engine}/auth/login", json=login)).raise_for_status()
        await asyncio.sleep(10)  # Lets the load above finish first.
        completions = []
        for _ in range(TIMED_ORDERS):
            started = time.perf_counter()
            _, order = await shop.place(http, customer, sku)
            while time.perf_counter() - started < 30:
                url = f"{shop.engine}/workflows"
                found = (await http.get(url, params={"order_id": order})).json()
                if found["items"] and found["items"][0]["status"] == "completed":
                    break
                await asyncio.sleep(0.05)
            completions.append(time.perf_counter() - started)

    print(f"NFR-3: {count} orders at {RATE} per second, {failed} failed")
    print(
        f"  p50 {percentile(latencies, 50):.0f} ms, p95 {percentile(latencies, 95):.0f} ms,"
        f" max {max(latencies):.0f} ms, mean {statistics.mean(latencies):.0f} ms"
    )
    print(f"NFR-4: {TIMED_ORDERS} orders, one at a time, from placing to completed")
    print(
        f"  p50 {percentile(completions, 50):.2f} s, p95 {percentile(completions, 95):.2f} s,"
        f" max {max(completions):.2f} s"
    )


if __name__ == "__main__":
    asyncio.run(measure())
