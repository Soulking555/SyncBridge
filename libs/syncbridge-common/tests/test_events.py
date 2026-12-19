import uuid
from datetime import UTC, datetime

import pytest
from pydantic import ValidationError
from syncbridge_common.context import correlation_id_var
from syncbridge_common.events import Event


def test_event_carries_the_current_correlation_id():
    correlation_id = str(uuid.uuid4())
    token = correlation_id_var.set(correlation_id)
    try:
        event = Event.create("order.created", "order-service", {"order_id": "1"})
    finally:
        correlation_id_var.reset(token)

    assert str(event.correlation_id) == correlation_id
    assert event.version == 1
    assert event.occurred_at.tzinfo == UTC
    assert Event.model_validate_json(event.model_dump_json()) == event


def test_event_made_outside_a_request_still_gets_a_correlation_id():
    assert Event.create("order.created", "order-service", {}).correlation_id


def test_time_without_a_zone_is_rejected():
    event = Event.create("order.created", "order-service", {}).model_dump()
    with pytest.raises(ValidationError):
        Event.model_validate(event | {"occurred_at": datetime(2026, 1, 1)})
