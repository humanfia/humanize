"""`files.*`: files carried a piece at a time."""

from __future__ import annotations

import base64
from typing import TYPE_CHECKING

from records import Record, began

from . import case

if TYPE_CHECKING:
    from sides import Side

LARGEST = 1 << 30


def coded(said: bytes) -> str:
    return base64.b64encode(said).decode()


@case(
    differs={
        "/calls/8/error/code": (
            "REQ-DAEMON-002: bytes that are no base64 are bad params",
            "-32602",
        )
    }
)
def refusals(on: Side) -> None:
    client = on.start()
    for size in (-1, 0, LARGEST, LARGEST + 1):
        client.call("files.create", name="x", size=size)
    made = client.call("files.create", name="x", size=5)["handle"]
    client.call("files.read", handle=made)
    client.call("files.write", handle=made, offset=1, data=coded(b"a"))
    client.call("files.write", handle=made, offset=0, data="?")
    client.call("files.write", handle=made, offset=0, data=coded(b"abc"))
    client.call("files.write", handle=made, offset=0, data=coded(b"abc"))
    client.call("files.write", handle=made, offset=3, data=coded(b"defg"))
    client.call("runs.import", handle=made)
    other = on.session("other")
    other.call("files.write", handle=made, offset=3, data=coded(b"de"))
    other.call("files.close", handle=made)
    client.call("files.close", handle=made)
    client.call("files.close", handle=made)
    client.call("files.write", handle="none", offset=0, data="")


@case()
def read(on: Side) -> None:
    epic = Record(on, "20260102T000000.000Z-aaaaaa", began(on))
    digest = epic.registers("out.txt", bytes(range(256)) * 9)
    client = on.start()
    got = client.call("runs.artifact", name=epic.at.name, digest=digest)["handle"]
    client.call("files.read", handle=got, offset=0, length=300)
    client.call("files.read", handle=got, offset=300, length=1 << 20)
    client.call("files.read", handle=got, offset=9999, length=1)
    client.call("files.read", handle=got, offset=0, length=0)
    client.call("files.read", handle=got, offset=0, length=(1 << 20) + 1)
    client.call("files.write", handle=got, offset=0, data="")
    client.call("files.close", handle=got)
    client.call("files.read", handle=got)
