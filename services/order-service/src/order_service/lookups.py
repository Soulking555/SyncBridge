"""Reads customers and products from other services, through a short-lived cache."""

import logging
from typing import Any, Literal

import httpx2
from pydantic import BaseModel, TypeAdapter
from redis.asyncio import Redis
from redis.asyncio.retry import Retry
from redis.backoff import NoBackoff
from redis.exceptions import RedisError
from syncbridge_common.context import CORRELATION_ID_HEADER, get_correlation_id

from order_service.models import Customer, LookupUnavailable, Product

CACHE_TIMEOUT_SECONDS = 0.25

logger = logging.getLogger(__name__)


class ProductReply(BaseModel):
    sku: str
    name: str
    unit_price_minor: int
    currency: Literal["INR"]
    is_active: bool


class ProductsReply(BaseModel):
    items: list[ProductReply]


class Cache:
    """Only saves time. Every failure is treated as finding nothing."""

    def __init__(self, url: str, seconds: int) -> None:
        self.seconds = seconds
        self.redis = Redis.from_url(
            url,
            decode_responses=True,
            socket_timeout=CACHE_TIMEOUT_SECONDS,
            socket_connect_timeout=CACHE_TIMEOUT_SECONDS,
            retry=Retry(NoBackoff(), 0),
        )

    async def get[T](self, kind: type[T], keys: list[str]) -> list[T | None]:
        try:
            values = await self.redis.mget(keys)
        except (RedisError, OSError) as error:
            self._warn(error)
            return [None] * len(keys)
        return [self._read(kind, value) for value in values]

    @staticmethod
    def _read[T](kind: type[T], value: str | None) -> T | None:
        try:
            return TypeAdapter(kind).validate_json(value) if value else None
        except ValueError:
            return None

    async def put(self, entries: dict[str, Any]) -> None:
        try:
            async with self.redis.pipeline(transaction=False) as pipeline:
                for key, value in entries.items():
                    pipeline.set(key, TypeAdapter(type(value)).dump_json(value), ex=self.seconds)
                await pipeline.execute()
        except (RedisError, OSError) as error:
            self._warn(error)

    @staticmethod
    def _warn(error: Exception) -> None:
        logger.warning("Cache unavailable", extra={"error_type": type(error).__name__})

    async def close(self) -> None:
        await self.redis.aclose()


class ServiceLookups:
    def __init__(
        self, cache: Cache, http: httpx2.AsyncClient, customer_url: str, inventory_url: str
    ) -> None:
        self.cache = cache
        self.http = http
        self.customer_url = customer_url
        self.inventory_url = inventory_url

    async def get_customer(self, customer_id: str) -> Customer | None:
        key = f"order-service:customer:{customer_id}"
        [cached] = await self.cache.get(Customer, [key])
        if cached:
            return cached
        url = f"{self.customer_url}/api/v1/customers/{customer_id}"
        customer = await self._fetch(TypeAdapter(Customer), "customer-service", url)
        if customer:
            await self.cache.put({key: customer})
        return customer

    async def get_products(self, skus: list[str]) -> dict[str, Product]:
        """Return the products that exist. Unknown ones are not cached, so a new product can be
        ordered at once."""
        cached = await self.cache.get(Product, [self._product_key(sku) for sku in skus])
        products = {product.sku: product for product in cached if product}
        missing = [sku for sku in skus if sku not in products]
        if missing:
            url = f"{self.inventory_url}/api/v1/products"
            params = {"skus": ",".join(missing)}
            reply = await self._fetch(
                TypeAdapter(ProductsReply), "inventory-service", url, params=params
            )
            found = {
                item.sku: Product(**item.model_dump(exclude={"currency"}))
                for item in (reply.items if reply else [])
            }
            await self.cache.put({self._product_key(sku): item for sku, item in found.items()})
            products |= found
        return products

    @staticmethod
    def _product_key(sku: str) -> str:
        return f"order-service:product:{sku}"

    async def _fetch[T](
        self, adapter: TypeAdapter[T], service: str, url: str, params: dict | None = None
    ) -> T | None:
        """Return None for 404. Any other failure means the order cannot be checked now."""
        headers = {CORRELATION_ID_HEADER: get_correlation_id() or ""}
        try:
            response = await self.http.get(url, params=params, headers=headers)
            if response.status_code == 404:
                return None
            response.raise_for_status()
            return adapter.validate_json(response.content)
        except (httpx2.HTTPError, ValueError) as error:
            logger.warning(
                "Lookup failed",
                extra={"target_service": service, "error_type": type(error).__name__},
            )
            raise LookupUnavailable from None
