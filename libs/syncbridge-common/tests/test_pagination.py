import pytest
from syncbridge_common.errors import AppError
from syncbridge_common.pagination import decode_cursor, encode_cursor


def test_cursor_returns_the_parts_it_was_made_from():
    cursor = encode_cursor("2026-01-01", "a|b,é")
    assert cursor.isascii()
    assert decode_cursor(cursor, lambda first, second: (first, second)) == ("2026-01-01", "a|b,é")


@pytest.mark.parametrize("cursor", ["nonsense", "é", "", encode_cursor("x", "y"), "bnVsbA=="])
def test_unusable_cursor_is_rejected(cursor):
    with pytest.raises(AppError) as caught:
        decode_cursor(cursor, int)
    assert (caught.value.status_code, caught.value.code) == (422, "INVALID_CURSOR")
