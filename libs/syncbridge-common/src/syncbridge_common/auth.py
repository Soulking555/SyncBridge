"""Identifies the calling service or client by its API key."""

import hmac
from collections.abc import Awaitable, Callable, Mapping
from typing import Annotated

from fastapi import Request, Security
from fastapi.security import APIKeyHeader
from pydantic import SecretStr

from syncbridge_common.errors import AppError

api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


def identify_caller(key: str, api_keys: Mapping[str, SecretStr]) -> str | None:
    """Compare against every key, so timing does not reveal which one is close."""
    caller = None
    for name, expected in api_keys.items():
        # Bytes, because compare_digest rejects non-ASCII text.
        if hmac.compare_digest(key.encode(), expected.get_secret_value().encode()):
            caller = name
    return caller


def require_caller(*allowed: str) -> Callable[..., Awaitable[str]]:
    """Dependency returning the caller's name. With no arguments, any known caller may enter."""

    async def dependency(
        request: Request, key: Annotated[str | None, Security(api_key_header)]
    ) -> str:
        caller = identify_caller(key, request.app.state.api_keys) if key else None
        if caller is None:
            raise AppError(401, "UNAUTHENTICATED", "A valid API key is required.")
        if allowed and caller not in allowed:
            raise AppError(403, "FORBIDDEN", "This caller may not use this operation.")
        return caller

    return dependency
