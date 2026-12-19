"""Cursors that tell a list where the next page starts."""

import base64
import json
from collections.abc import Callable

from syncbridge_common.errors import AppError


def encode_cursor(*parts: str) -> str:
    return base64.urlsafe_b64encode(json.dumps(parts).encode()).decode()


def decode_cursor[T](cursor: str, parse: Callable[..., T]) -> T:
    """Pass the parts to parse, which raises ValueError if they are unusable. Clients can send
    anything, so every failure becomes the same error."""
    try:
        return parse(*json.loads(base64.urlsafe_b64decode(cursor)))
    except ValueError, TypeError, AttributeError:
        raise AppError(422, "INVALID_CURSOR", "The cursor is not valid.") from None
