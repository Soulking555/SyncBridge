import hashlib
import hmac

import pytest
from syncbridge_common.webhooks import is_valid_signature, sign

SECRET = "s" * 32
BODY = b'{"event_id": "1"}'
NOW = 1_797_588_000


def test_signature_follows_the_documented_format():
    digest = hmac.new(SECRET.encode(), b"1797588000." + BODY, hashlib.sha256).hexdigest()
    assert sign(SECRET, BODY, NOW) == f"t=1797588000,v1={digest}"


@pytest.mark.parametrize("age", [-300, 0, 300])
def test_recent_signature_is_accepted(age):
    assert is_valid_signature(SECRET, BODY, sign(SECRET, BODY, NOW - age), NOW)


@pytest.mark.parametrize("age", [-301, 301])
def test_old_or_future_signature_is_rejected(age):
    assert not is_valid_signature(SECRET, BODY, sign(SECRET, BODY, NOW - age), NOW)


def test_changed_body_secret_or_time_is_rejected():
    signature = sign(SECRET, BODY, NOW)
    assert not is_valid_signature(SECRET, BODY + b" ", signature, NOW)
    assert not is_valid_signature("x" * 32, BODY, signature, NOW)
    later = signature.replace(str(NOW), str(NOW + 1))
    assert not is_valid_signature(SECRET, BODY, later, NOW)


@pytest.mark.parametrize(
    "header", ["", "nonsense", "t=1797588000", "t=abc,v1=00", "t=1797588000,v1=é", "v1=00,t="]
)
def test_unreadable_signature_is_rejected(header):
    assert not is_valid_signature(SECRET, BODY, header, NOW)
