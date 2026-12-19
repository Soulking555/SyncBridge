"""Configuration of the Customer Service."""

from pydantic import SecretStr
from syncbridge_common.settings import ServiceSettings


class CustomerSettings(ServiceSettings):
    service_name: str = "customer-service"
    mongo_url: SecretStr
    """Includes the user, password and database name."""
    mongo_timeout_ms: int = 3000
    host: str = "127.0.0.1"
    port: int = 8002
