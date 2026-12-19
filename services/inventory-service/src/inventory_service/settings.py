"""Configuration of the Inventory Service."""

from pydantic import SecretStr
from syncbridge_common.settings import ServiceSettings


class InventorySettings(ServiceSettings):
    service_name: str = "inventory-service"
    database_url: SecretStr
    """Starts with postgresql+asyncpg:// and includes the user, password and database name."""
    connect_timeout_seconds: float = 3
    host: str = "127.0.0.1"
    port: int = 8004
