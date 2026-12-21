"""Configuration of the Payment Service."""

from pydantic import SecretStr, field_validator
from syncbridge_common.settings import MIN_KEY_LENGTH, PLACEHOLDER, ServiceSettings


class PaymentSettings(ServiceSettings):
    service_name: str = "payment-service"
    database_url: SecretStr
    """Starts with postgresql+asyncpg:// and includes the user, password and database name."""
    connect_timeout_seconds: float = 3
    webhook_url: str
    webhook_secret: SecretStr
    """Shared with the Integration Engine, which uses it to check signatures."""
    webhook_timeout_seconds: float = 5
    webhook_retry_delays_seconds: tuple[float, ...] = (5, 30, 120, 600)
    """Waits between attempts. After the last one, delivery is given up."""
    payment_delay_seconds: float = 1
    delayed_payment_seconds: float = 15
    worker_interval_seconds: float = 0.5
    host: str = "127.0.0.1"
    port: int = 8003

    @field_validator("webhook_secret")
    @classmethod
    def check_webhook_secret(cls, secret: SecretStr) -> SecretStr:
        value = secret.get_secret_value()
        if value.startswith(PLACEHOLDER) or len(value) < MIN_KEY_LENGTH:
            raise ValueError(f"needs at least {MIN_KEY_LENGTH} characters and no placeholder")
        return secret
