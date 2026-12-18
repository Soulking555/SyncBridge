"""Configuration read from environment variables and checked at startup."""

from typing import Literal

from pydantic import SecretStr, ValidationError, field_validator
from pydantic_settings import BaseSettings, SettingsError

MIN_KEY_LENGTH = 32
PLACEHOLDER = "change-me"


class ConfigurationError(Exception):
    """Configuration is missing or unsafe. The message never contains a value."""


class ServiceSettings(BaseSettings):
    service_name: str
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    api_keys: dict[str, SecretStr]
    """Caller name to key, as JSON: {"order-service": "..."}"""

    @field_validator("api_keys")
    @classmethod
    def check_api_keys(cls, api_keys: dict[str, SecretStr]) -> dict[str, SecretStr]:
        values = [key.get_secret_value() for key in api_keys.values()]
        if not values:
            raise ValueError("at least one caller is required")
        if any(value.startswith(PLACEHOLDER) for value in values):
            raise ValueError("a placeholder was not replaced")
        if any(len(value) < MIN_KEY_LENGTH for value in values):
            raise ValueError(f"each key needs at least {MIN_KEY_LENGTH} characters")
        if len(set(values)) != len(values):
            raise ValueError("each caller needs its own key")
        return api_keys


def load_settings[T: BaseSettings](cls: type[T]) -> T:
    """Load settings, or raise an error that names the variables but not their values."""
    try:
        return cls()
    except ValidationError as error:
        problems = [
            f"{str(item['loc'][0]).upper() if item['loc'] else 'settings'}: {item['msg']}"
            for item in error.errors(include_input=False, include_context=False)
        ]
    except SettingsError as error:
        # This message names the field; the unreadable value is only in its cause.
        problems = [str(error)]
    # Raised outside the handlers so the original error, which holds values, is not attached.
    raise ConfigurationError("Invalid configuration: " + "; ".join(problems))
