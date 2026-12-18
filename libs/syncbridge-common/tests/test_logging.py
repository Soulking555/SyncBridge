import json
import logging
import sys

from syncbridge_common.context import correlation_id_var
from syncbridge_common.logging import JsonFormatter, configure_logging


def make_record(**kwargs) -> logging.LogRecord:
    defaults = {
        "name": "demo",
        "level": logging.INFO,
        "pathname": __file__,
        "lineno": 1,
        "msg": "hello %s",
        "args": ("world",),
        "exc_info": None,
    }
    return logging.LogRecord(**(defaults | kwargs))


def test_formats_json_with_service_level_and_correlation_id():
    token = correlation_id_var.set("abc")
    try:
        entry = json.loads(JsonFormatter("demo-service").format(make_record()))
    finally:
        correlation_id_var.reset(token)

    assert entry["service"] == "demo-service"
    assert entry["level"] == "INFO"
    assert entry["message"] == "hello world"
    assert entry["correlation_id"] == "abc"
    assert entry["timestamp"].endswith("+00:00")


def test_includes_extra_fields():
    record = make_record()
    record.order_id = "order-1"

    assert json.loads(JsonFormatter("demo").format(record))["order_id"] == "order-1"


def test_exception_is_logged_without_its_message():
    email = "ada@example.com"
    try:
        raise ValueError(f"{email} already exists")
    except ValueError:
        record = make_record(exc_info=sys.exc_info())

    output = JsonFormatter("demo").format(record)

    assert "ada@example.com" not in output
    entry = json.loads(output)
    assert entry["exception_type"] == "ValueError"
    assert "test_logging.py" in entry["stack"]


def test_configuring_twice_does_not_duplicate_handlers():
    root = logging.getLogger()
    original_handlers, original_level = root.handlers[:], root.level
    try:
        configure_logging("demo", "INFO")
        configure_logging("demo", "WARNING")
        assert len(root.handlers) == 1
        assert root.level == logging.WARNING
    finally:
        root.handlers[:] = original_handlers
        root.setLevel(original_level)
