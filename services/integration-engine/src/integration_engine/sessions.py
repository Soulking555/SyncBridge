"""Operator sign-in: password check, session tokens and the limit on failed attempts."""

import hashlib
import hmac
import logging
import secrets
from datetime import UTC, datetime, timedelta

import jwt
from redis.asyncio import Redis
from redis.asyncio.retry import Retry
from redis.backoff import NoBackoff
from redis.exceptions import RedisError

ALGORITHM = "HS256"
REDIS_TIMEOUT_SECONDS = 0.25
SCRYPT = {"n": 2**14, "r": 8, "p": 1}

logger = logging.getLogger(__name__)


def hash_password(password: str, salt: bytes) -> bytes:
    return hashlib.scrypt(password.encode(), salt=salt, **SCRYPT)


def is_correct_password(password: str, salt: bytes, stored: bytes) -> bool:
    return hmac.compare_digest(hash_password(password, salt), stored)


class Operator:
    """The one operator account, from the settings. Only a salted hash of its password is kept."""

    def __init__(self, username: str, password: str) -> None:
        self.username = username
        self.salt = secrets.token_bytes(16)
        self.stored = hash_password(password, self.salt)

    def accepts(self, username: str, password: str) -> bool:
        # The password is always hashed, so the time taken does not reveal a wrong username.
        is_password = is_correct_password(password, self.salt, self.stored)
        return hmac.compare_digest(username.encode(), self.username.encode()) and is_password


class Sessions:
    """Signed tokens that expire. Nothing is stored, so signing out only removes the cookie."""

    def __init__(self, secret: str, minutes: int) -> None:
        self.secret = secret
        self.lifetime = timedelta(minutes=minutes)

    def create(self, username: str) -> str:
        now = datetime.now(UTC)
        claims = {"sub": username, "iat": now, "exp": now + self.lifetime}
        return jwt.encode(claims, self.secret, algorithm=ALGORITHM)

    def read(self, token: str) -> str | None:
        """The operator's name, or None if the token is not valid now."""
        try:
            claims = jwt.decode(
                token, self.secret, algorithms=[ALGORITHM], options={"require": ["exp", "sub"]}
            )
        except jwt.PyJWTError:
            return None
        username = claims["sub"]
        return username if isinstance(username, str) else None


class SignInLimiter:
    """Counts failed sign-ins for each address. If Redis is unavailable nothing is counted,
    because Redis holds no data the system needs to be correct (ADR-010)."""

    def __init__(self, url: str, attempts: int, block_seconds: int) -> None:
        self.attempts = attempts
        self.block_seconds = block_seconds
        self.redis = Redis.from_url(
            url,
            decode_responses=True,
            socket_timeout=REDIS_TIMEOUT_SECONDS,
            socket_connect_timeout=REDIS_TIMEOUT_SECONDS,
            retry=Retry(NoBackoff(), 0),
        )

    @staticmethod
    def _key(address: str) -> str:
        return f"engine:sign-in-failures:{address}"

    async def seconds_blocked(self, address: str) -> int:
        """How long this address must still wait; 0 if it may try."""
        try:
            key = self._key(address)
            failures, seconds = await self.redis.get(key), await self.redis.ttl(key)
        except (RedisError, OSError) as error:
            self._warn(error)
            return 0
        if failures is None or int(failures) < self.attempts:
            return 0
        return max(seconds, 1)

    async def add_failure(self, address: str) -> None:
        try:
            async with self.redis.pipeline(transaction=True) as pipeline:
                pipeline.incr(self._key(address))
                pipeline.expire(self._key(address), self.block_seconds, nx=True)
                await pipeline.execute()
        except (RedisError, OSError) as error:
            self._warn(error)

    async def clear(self, address: str) -> None:
        try:
            await self.redis.delete(self._key(address))
        except (RedisError, OSError) as error:
            self._warn(error)

    @staticmethod
    def _warn(error: Exception) -> None:
        logger.warning("Sign-in limit unavailable", extra={"error_type": type(error).__name__})

    async def close(self) -> None:
        await self.redis.aclose()
