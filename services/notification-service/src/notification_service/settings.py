"""Configuration of the Notification Service."""

from pydantic import SecretStr
from syncbridge_common.settings import ServiceSettings, StrongSecret


class NotificationSettings(ServiceSettings):
    service_name: str = "notification-service"
    database_url: SecretStr
    """Starts with postgresql+asyncpg:// and includes the user, password and database name."""
    connect_timeout_seconds: float = 3
    customer_service_url: str
    service_api_key: StrongSecret
    """This service's key, for reading a customer's name and email address."""
    call_timeout_seconds: float = 5
    # The mail server. The defaults suit the Mailpit test inbox; a real provider needs its own
    # host, port, user name, password and STARTTLS (ADR-024).
    smtp_host: str = "localhost"
    smtp_port: int = 1025
    smtp_username: str | None = None
    smtp_password: SecretStr | None = None
    smtp_starttls: bool = False
    smtp_timeout_seconds: float = 10
    mail_from: str = "orders@syncbridge.local"
    retry_delays_seconds: tuple[float, ...] = (5, 30, 120, 600)
    """Waits between attempts. After the last one, the email is given up."""
    worker_interval_seconds: float = 1
    host: str = "127.0.0.1"
    port: int = 8006
