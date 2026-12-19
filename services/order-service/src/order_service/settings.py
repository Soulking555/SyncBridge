"""Configuration of the Order Service."""

from pydantic import SecretStr
from syncbridge_common.settings import ServiceSettings


class OrderSettings(ServiceSettings):
    service_name: str = "order-service"
    service_api_key: SecretStr
    """The key this service uses to call others."""
    mongo_url: SecretStr
    mongo_timeout_ms: int = 3000
    rabbitmq_url: SecretStr
    redis_url: SecretStr
    customer_service_url: str
    inventory_service_url: str
    lookup_timeout_seconds: float = 2
    cache_seconds: int = 60
    relay_interval_seconds: float = 5
    """How often waiting events are retried. New orders are announced at once."""
    host: str = "127.0.0.1"
    port: int = 8001
