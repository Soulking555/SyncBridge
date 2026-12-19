"""The envelope around every event sent through RabbitMQ."""

import uuid
from datetime import UTC, datetime
from typing import Any, Self

from pydantic import AwareDatetime, BaseModel

from syncbridge_common.context import get_correlation_id

EXCHANGE = "syncbridge.events"


class Event(BaseModel):
    event_id: uuid.UUID
    """Stays the same when an event is sent again, so receivers can recognise a duplicate."""
    event_type: str
    version: int = 1
    occurred_at: AwareDatetime
    source: str
    correlation_id: uuid.UUID
    data: dict[str, Any]

    @classmethod
    def create(cls, event_type: str, source: str, data: dict[str, Any]) -> Self:
        return cls(
            event_id=uuid.uuid4(),
            event_type=event_type,
            occurred_at=datetime.now(UTC),
            source=source,
            correlation_id=get_correlation_id() or uuid.uuid4(),
            data=data,
        )
