"""Configuration of the Engine's two programs."""

from pydantic import NonNegativeFloat, PositiveFloat, PositiveInt, SecretStr
from syncbridge_common.settings import ProcessSettings, ServiceSettings, StrongSecret


class ApiSettings(ServiceSettings):
    service_name: str = "engine-api"
    database_url: SecretStr
    """Starts with postgresql+asyncpg:// and includes the user, password and database name."""
    rabbitmq_url: SecretStr
    connect_timeout_seconds: float = 3
    webhook_secret: StrongSecret
    """Shared with the Payment Service, which uses it to sign."""
    host: str = "127.0.0.1"
    port: int = 8005
    # Operators
    operator_username: str = "operator"
    operator_password: StrongSecret
    session_secret: StrongSecret
    """Signs the session cookies. Changing it signs every operator out."""
    session_minutes: PositiveInt = 60
    secure_cookies: bool = True
    """Send the cookie over HTTPS only. Switched off for local development over HTTP."""
    redis_url: SecretStr
    """Counts failed sign-ins. Sign-in still works when Redis is unavailable."""
    sign_in_attempts: PositiveInt = 5
    sign_in_block_seconds: PositiveInt = 900
    # The other services, for health checks and demo orders
    service_api_key: StrongSecret
    order_service_url: str
    customer_service_url: str
    payment_service_url: str
    inventory_service_url: str
    notification_service_url: str
    shipping_service_url: str
    call_timeout_seconds: float = 5


class WorkerSettings(ProcessSettings):
    service_name: str = "engine-worker"
    database_url: SecretStr
    rabbitmq_url: SecretStr
    connect_timeout_seconds: float = 3
    service_api_key: StrongSecret
    """The key the Engine uses to call the other services."""
    order_service_url: str
    customer_service_url: str
    payment_service_url: str
    inventory_service_url: str
    notification_service_url: str
    shipping_service_url: str
    call_timeout_seconds: float = 5
    messages_at_once: int = 10
    """For each queue."""
    retry_seconds: float = 2
    """Wait before reconnecting, or before a message is tried again, during an outage."""
    retry_delays_seconds: tuple[PositiveFloat, ...] = (5, 30, 120)
    """Waits before each new attempt after a temporary failure of another service."""
    reconcile_after_seconds: NonNegativeFloat = 120
    """How long to wait for a payment's webhook before asking the Payment Service."""
    reconcile_every_seconds: PositiveFloat = 30
    alive_file: str | None = None
    """Touched every few seconds while the worker can do its job. Docker checks its age."""
