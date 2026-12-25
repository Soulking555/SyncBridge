"""Repeats background work for as long as the service runs."""

import asyncio
import logging
from collections.abc import Awaitable, Callable

logger = logging.getLogger(__name__)


async def repeat(name: str, work: Callable[[], Awaitable[None]], interval_seconds: float) -> None:
    """Runs until cancelled. After a failure, the same work is simply tried again."""
    is_failing = False
    while True:
        try:
            await work()
            if is_failing:
                logger.info("%s works again", name)
            is_failing = False
        except Exception as error:
            # Logged once per outage, not once per attempt.
            if not is_failing:
                logger.warning("%s failed", name, extra={"error_type": type(error).__name__})
            is_failing = True
        await asyncio.sleep(interval_seconds)
