"""`hmz.trust.secrets`: a secret, and what it is derived into."""

from __future__ import annotations

import base64
import hashlib
import hmac

import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from hmz.sdk._internal.trust import secrets

RAW = bytes(range(20))
SECRET = secrets.Secret(RAW)


def hkdf(info: bytes) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=info).derive(RAW)


def test_a_secret_is_written_as_eight_groups_of_four_in_lowercase_base32() -> None:
    said = base64.b32encode(RAW).decode().lower()
    assert SECRET.text.split("-") == [said[at : at + 4] for at in range(0, 32, 4)]
    assert str(SECRET) == SECRET.text


def test_a_secret_is_read_back_without_spaces_dashes_or_capitals() -> None:
    typed = " " + SECRET.text.upper().replace("-", " - ") + "\n"
    assert secrets.Secret.read(typed) == SECRET
    assert secrets.Secret.read(SECRET.text.replace("-", "")) == SECRET


@pytest.mark.parametrize(
    "typed", ["", "abcd", SECRET.text + "a", "1" * 32, "0" * 32, "a" * 31 + "!"]
)
def test_what_is_not_a_secret_is_refused(typed: str) -> None:
    with pytest.raises(ValueError, match="A secret is 32"):
        secrets.Secret.read(typed)


def test_a_secret_is_twenty_bytes() -> None:
    with pytest.raises(ValueError, match="20 bytes"):
        secrets.Secret(b"short")


def test_repr_never_says_the_secret() -> None:
    assert SECRET.text not in repr(SECRET)
    assert SECRET.identity() in repr(SECRET)


def test_the_derivations_are_as_the_protocol_states() -> None:
    assert SECRET.psk() == hkdf(b"hmz psk")
    mac = hmac.new(RAW, b"hmz id", hashlib.sha256).digest()
    assert SECRET.identity() == mac[:16].hex()
