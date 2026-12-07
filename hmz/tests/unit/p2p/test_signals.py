"""What a sealed signal is, and which blobs open to one."""

from __future__ import annotations

import hashlib
import os

import pytest

from hmz import p2p
from hmz.p2p import signals

_KEY = os.urandom(32)

_ROOM = bytes(20)


def test_a_signal_opens_under_its_key_and_data_alone() -> None:
    blob = signals.seal(_KEY, {"v": 1, "type": "offer", "sdp": "v=0"}, _ROOM)
    assert signals.open(_KEY, blob, _ROOM) == {"v": 1, "type": "offer", "sdp": "v=0"}
    assert signals.open(os.urandom(32), blob, _ROOM) is None
    assert signals.open(_KEY, blob, bytes(16)) is None


def test_an_offer_id_is_the_head_of_the_blobs_digest() -> None:
    blob = signals.seal(_KEY, {"v": 1}, _ROOM)
    assert signals.offer_id(blob) == hashlib.sha256(blob).digest()[:16]


def test_each_seal_has_a_fresh_nonce() -> None:
    one = signals.seal(_KEY, {"v": 1}, _ROOM)
    assert one[:12] != signals.seal(_KEY, {"v": 1}, _ROOM)[:12]


@pytest.mark.parametrize("blob", [b"", b"short", bytes(80)])
def test_what_no_key_sealed_opens_to_nothing(blob: bytes) -> None:
    assert signals.open(_KEY, blob, _ROOM) is None


def test_a_tampered_signal_opens_to_nothing() -> None:
    blob = bytearray(signals.seal(_KEY, {"v": 1, "type": "answer", "sdp": "x"}, _ROOM))
    blob[-1] ^= 1
    assert signals.open(_KEY, bytes(blob), _ROOM) is None


@pytest.mark.parametrize(
    ("obj", "kind", "sdp"),
    [
        ({"v": 1, "type": "offer", "sdp": "v=0"}, "offer", "v=0"),
        ({"v": 1, "type": "offer", "sdp": "v=0"}, "answer", None),
        ({"v": 2, "type": "offer", "sdp": "v=0"}, "offer", None),
        ({"v": 1, "type": "offer", "sdp": 3}, "offer", None),
        ({"v": 1, "type": "offer", "sdp": "v=0", "more": 1}, "offer", None),
        ([1], "offer", None),
    ],
)
def test_a_signal_carries_the_description_of_its_kind(
    obj: object, kind: str, sdp: str | None
) -> None:
    assert signals.signal(_KEY, signals.seal(_KEY, obj, _ROOM), kind, _ROOM) == sdp


def test_the_channel_is_as_the_protocol_has_it() -> None:
    assert p2p.LABEL == "hmz"
    assert p2p.CHUNK == 16384
    assert all(url.startswith("stun:") for url in p2p.STUN)
    assert "[p2p]" in p2p.EXTRA
