"""The correlation ID of the work in progress."""

import uuid
from contextvars import ContextVar

CORRELATION_ID_HEADER = "X-Correlation-ID"

correlation_id_var: ContextVar[str | None] = ContextVar("correlation_id", default=None)


def get_correlation_id() -> str | None:
    return correlation_id_var.get()


def accept_or_create_correlation_id(value: str | None) -> str:
    """Keep a valid UUID. Replace anything else, since it would be copied into every log."""
    try:
        return str(uuid.UUID(value))
    except TypeError, ValueError, AttributeError:
        return str(uuid.uuid4())
