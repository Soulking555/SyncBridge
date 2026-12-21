"""Signatures that prove who sent a webhook, and when."""

import hashlib
import hmac
import time

SIGNATURE_HEADER = "X-SyncBridge-Signature"
TOLERANCE_SECONDS = 300


def _digest(secret: str, timestamp: int, body: bytes) -> str:
    return hmac.new(secret.encode(), f"{timestamp}.".encode() + body, hashlib.sha256).hexdigest()


def sign(secret: str, body: bytes, now: float | None = None) -> str:
    timestamp = int(time.time() if now is None else now)
    return f"t={timestamp},v1={_digest(secret, timestamp, body)}"


def is_valid_signature(secret: str, body: bytes, header: str, now: float | None = None) -> bool:
    """The body must be the exact bytes received. The signed time limits how long a copied
    request can be sent again."""
    try:
        parts = dict(part.split("=", 1) for part in header.split(","))
        timestamp, signature = int(parts["t"]), parts["v1"]
    except KeyError, ValueError:
        return False
    if abs((time.time() if now is None else now) - timestamp) > TOLERANCE_SECONDS:
        return False
    expected = _digest(secret, timestamp, body)
    return hmac.compare_digest(expected.encode(), signature.encode())
