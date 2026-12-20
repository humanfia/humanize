"""The signals of a p2p join, sealed with a secret's signal key before any medium carries them.

A medium is public: anybody may read what crosses it, and write to it. So each signal is sealed
with ChaCha20-Poly1305 under the key a secret derives for signalling, an offer bound to its room
and an answer to its offer's id as associated data, and a blob that does not open so is nobody's
to answer. A sealed blob is a 12-byte random nonce, then the ciphertext and tag of the JSON
`{"v": 1, "type": ..., "sdp": ...}`.
"""

from __future__ import annotations

import hashlib
import json
import os
from typing import Any, cast

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305

__all__ = ["VERSION", "offer_id", "open", "seal", "signal"]

#: The version of a signal, its `v`.
VERSION = 1

#: The bytes of the nonce a sealed blob opens with.
_NONCE = 12

#: The keys of a signal, and no others.
_KEYS = {"v", "type", "sdp"}


def seal(key: bytes, obj: Any, aad: bytes) -> bytes:
    """Seals a signal under a key.

    Args:
      key: The secret's signal key, 32 bytes.
      obj: The signal, a JSON value.
      aad: The associated data: the room for an offer, the offer id for an answer.

    Returns:
      A random 12-byte nonce, then the ciphertext and tag of the compact JSON of `obj`.
    """
    nonce = os.urandom(_NONCE)
    text = json.dumps(obj, separators=(",", ":")).encode()
    return nonce + ChaCha20Poly1305(key).encrypt(nonce, text, aad)


def open(key: bytes, blob: bytes, aad: bytes) -> Any:  # noqa: A001 -- the pair of seal
    """Opens a sealed blob, or answers None where it was not sealed under this key and data.

    Args:
      key: The secret's signal key, 32 bytes.
      blob: What a medium carried.
      aad: The associated data it must have been sealed with.

    Returns:
      The signal, a JSON value, or None where `blob` does not open or is not JSON.
    """
    try:
        text = ChaCha20Poly1305(key).decrypt(blob[:_NONCE], blob[_NONCE:], aad)
        return json.loads(text)
    except (InvalidTag, ValueError):
        return None


def offer_id(blob: bytes) -> bytes:
    """The id of a sealed offer: the first 16 bytes of the SHA-256 of the blob."""
    return hashlib.sha256(blob).digest()[:16]


def signal(key: bytes, blob: bytes, kind: str, aad: bytes) -> str | None:
    """The description a sealed blob of one kind carries, or None where it carries none.

    Args:
      key: The secret's signal key.
      blob: What a medium carried.
      kind: `offer` or `answer`.
      aad: The room for an offer, the offer id for an answer.

    Returns:
      Its `sdp`, where `blob` opens to exactly `{"v": 1, "type": kind, "sdp": text}`.
    """
    obj = open(key, blob, aad)
    if not isinstance(obj, dict):
        return None
    got = cast("dict[str, object]", obj)
    if (
        set(got) == _KEYS
        and got["v"] == VERSION
        and got["type"] == kind
        and isinstance(sdp := got["sdp"], str)
    ):
        return sdp
    return None
