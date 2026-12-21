"""Configuration of the Payment Service."""

from pydantic import SecretStr
from syncbridge_common.settings import ServiceSettings, StrongSecret


class PaymentSettings(ServiceSettings):
    service_name: str = "payment-service"
    database_url: SecretStr
    """Starts with postgresql+asyncpg:// and includes the user, password and database name."""
    connect_timeout_seconds: float = 3
    webhook_url: str
    webhook_secret: StrongSecret
    """Shared with the Integration Engine, which uses it to check signatures."""
    webhook_timeout_seconds: float = 5
    webhook_retry_delays_seconds: tuple[float, ...] = (5, 30, 120, 600)
    """Waits between attempts. After the last one, delivery is given up."""
    payment_delay_seconds: float = 1
    delayed_payment_seconds: float = 15
    worker_interval_seconds: float = 0.5
    host: str = "127.0.0.1"
    port: int = 8003
