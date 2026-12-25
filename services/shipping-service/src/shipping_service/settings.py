"""Configuration of the Shipping Service."""

from pydantic import SecretStr
from syncbridge_common.settings import ServiceSettings


class ShippingSettings(ServiceSettings):
    service_name: str = "shipping-service"
    database_url: SecretStr
    """Starts with postgresql+asyncpg:// and includes the user, password and database name."""
    rabbitmq_url: SecretStr
    connect_timeout_seconds: float = 3
    # How long each stage takes in the simulation.
    pack_after_seconds: float = 3
    ship_after_seconds: float = 5
    deliver_after_seconds: float = 10
    worker_interval_seconds: float = 0.5
    host: str = "127.0.0.1"
    port: int = 8007
