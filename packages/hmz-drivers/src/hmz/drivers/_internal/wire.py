"""The lines a flow worker and a driver process speak, and the values too large for one.

A message is one line of JSON. A string or a value of JSON that would make its line longer than
the wire allows is kept as a blob on the daemon's side, and `{"$blob": {id, size, sha256}}`
stands in its place. What a blob holds is told by where it stands -- the text of a string, the
bytes of base64, the JSON of anything else -- which only the contract knows, so every value here
goes with its :class:`Shape`.

Nothing here reads or writes: :func:`fit` says what is to be kept, and :func:`named` what is to be
fetched, and whoever holds the connection does that.

Written by `packages/hmz-flowrt/scripts/wire_shapes.py` from the copy `hmz-flowrt` ships.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import math
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Self, cast

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Mapping
    from importlib.resources.abc import Traversable

__all__ = [
    "CANCELLED",
    "CONFLICT",
    "INTERNAL",
    "INVALID_PARAMS",
    "INVALID_REQUEST",
    "METHOD_NOT_FOUND",
    "PARSE",
    "PROTOCOL_MISMATCH",
    "TOO_LARGE",
    "Fault",
    "Moved",
    "Named",
    "Shape",
    "Shapes",
    "bytes_of",
    "encode",
    "fit",
    "named",
]

PARSE = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL = -32603
CANCELLED = -32800
CONFLICT = 409
TOO_LARGE = 413
PROTOCOL_MISMATCH = 426

_KEY = "$blob"
#: What a blob's name takes up in a line, about: moving less than that gains nothing.
_NAME = 256
#: How many of the largest parts, about, may be moved one by one to make a value fit.
_APART = 16
#: What stands for the id of a blob not kept yet, as long as an id may be.
_UNKEPT = "0" * 128


class Fault(Exception):  # noqa: N818 -- what a call is answered with, which is no error here
    """What a call is refused with.

    Attributes:
      code: The JSON-RPC error's code.
      message: Its message.
      data: Its data, whose `kind` is what the contracts decide by.
    """

    def __init__(self, code: int, kind: str, message: str, **fields: object) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.data: dict[str, Any] = {"kind": kind, **fields}

    @property
    def kind(self) -> str:
        kind = self.data.get("kind")
        return kind if isinstance(kind, str) else ""

    @classmethod
    def cancelled(cls) -> Self:
        return cls(CANCELLED, "Cancelled", "The call was cancelled.")

    def said(self) -> dict[str, Any]:
        """The `error` of an answer."""
        return {"code": self.code, "message": self.message, "data": self.data}

    @classmethod
    def read(cls, error: object) -> Self:
        """The `error` of an answer, whatever it is; one that says no kind has none."""
        said = _object(error)
        code, message = said.get("code"), said.get("message")
        fault = cls(
            code if isinstance(code, int) else INTERNAL,
            "",
            message if isinstance(message, str) else "",
        )
        fault.data = {"kind": "", **_object(said.get("data"))}
        return fault


def _object(value: object) -> dict[str, Any]:
    return cast("dict[str, Any]", value) if isinstance(value, dict) else {}


def encode(message: Mapping[str, Any]) -> bytes:
    """A message as its line.

    A lone surrogate is written as U+FFFD, and a number JSON has no word for as its name.
    """
    try:
        return _dumps(message).encode() + b"\n"
    except ValueError:  # Which an encoding error is as well.
        return _dumps(_sayable(message)).encode() + b"\n"


def _dumps(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def _sayable(value: object) -> object:
    match value:
        case str():
            return value.encode("utf-16", "surrogatepass").decode("utf-16", "replace")
        case float() if not math.isfinite(value):
            if math.isnan(value):
                return "NaN"
            return "Infinity" if value > 0 else "-Infinity"
        case dict():
            members = cast("dict[object, object]", value)
            return {_sayable(key): _sayable(one) for key, one in members.items()}
        case list() | tuple():
            return [_sayable(one) for one in cast("list[object]", value)]
        case _:
            return value


class Shape:
    """What a contract says of one place in a message.

    Attributes:
      holds: What a blob there holds: `text`, `bytes`, `json` of a shape the contract states, or
        `free`, JSON of any shape, nothing within which has a place the contract knows.
    """

    def __init__(
        self, node: object = None, shapes: Mapping[str, Any] | None = None
    ) -> None:
        #: What the contract states within itself, by name.
        self._shapes: Mapping[str, Any] = shapes or {}
        self._node: dict[str, Any] = _object(node)
        if "as" in self._node:
            self._node = _object(self._shapes[self._node["as"]])
        said = node if isinstance(node, str) else self._node.get("holds")
        self.holds: str = said if isinstance(said, str) else "free"
        if self._node and self.holds == "free":
            self.holds = "json"

    def member(self, name: str) -> Shape:
        """The shape of a member of an object here."""
        members = _object(self._node.get("members"))
        return Shape(members.get(name, self._node.get("rest")), self._shapes)

    def item(self) -> Shape:
        """The shape of an item of a list here."""
        return Shape(self._node.get("item"), self._shapes)


class Shapes:
    """What a contract says of every message.

    Out of the file `packages/hmz-flowrt/scripts/wire_shapes.py` writes.
    """

    def __init__(self, at: Traversable) -> None:
        self._said: dict[str, Any] = json.loads(at.read_text(encoding="utf-8"))

    def params(self, method: str) -> Shape:
        return self._of(method, "params")

    def result(self, method: str) -> Shape:
        return self._of(method, "result")

    def error(self) -> Shape:
        """`data` of an error."""
        return Shape(self._said["error"], self._said["shapes"])

    def _of(self, method: str, which: str) -> Shape:
        said = _object(self._said["methods"].get(method))
        return Shape(said.get(which), self._said["shapes"])


@dataclass(frozen=True)
class Moved:
    """A value to be kept as a blob, whose place in its message waits for the blob's id."""

    data: bytes
    place: dict[str, Any]
    #: What stood there.
    was: object = None

    @property
    def sha256(self) -> str:
        return self.place[_KEY]["sha256"]

    def kept(self, blob: str) -> None:
        """Names the blob the data was written to."""
        self.place[_KEY]["id"] = blob


def fit(
    value: Mapping[str, Any], shape: Shape, room: int
) -> tuple[dict[str, Any], list[Moved]]:
    """Makes a value fit in so many bytes of a line, its largest parts moved into blobs first.

    Many small parts go together, as the list or object that holds them.

    A value of no stated shape that a blob's name could be read in goes as one, whatever its
    size. The value itself is never moved, being no value within a message but a part of it, and
    is not changed: what is answered is a copy, where it has to differ.

    Returns:
      The value to say, and what it names that is to be kept before it is said. It may still not
      fit, where what is left is too much of too small a kind to move.
    """
    text = encode(value)
    if len(text) <= room and b'"$blob"' not in text:
        return dict(value), []
    said = cast("dict[str, Any]", _sayable(value))
    moved: dict[int, Moved] = {}
    _guard(said, shape, moved, top=True)
    while (over := len(encode(said)) - room) > 0:
        found = _Largest(said, shape).found(over)
        if found is None:
            break
        within, key, stands = found
        # Nobody searches what a blob holds for others.
        _stays(within[key], moved)
        try:
            place = _move(within[key], stands)
        except ValueError:
            break
        within[key] = place.place
        moved[id(place.place)] = place
    return said, list(moved.values())


def _stays(value: object, moved: dict[int, Moved]) -> None:
    """Puts back what was moved out of a value."""
    for within, key, one in _within(value):
        if (held := moved.pop(id(one), None)) is not None:
            within[key] = held.was
        else:
            _stays(one, moved)


def _move(value: object, stands: Shape) -> Moved:
    if isinstance(value, str) and stands.holds == "bytes":
        data = base64.b64decode(value, validate=True)
    elif isinstance(value, str) and stands.holds == "text":
        data = value.encode()
    else:
        data = _dumps(value).encode()
    name = {
        "id": _UNKEPT,
        "size": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
    }
    return Moved(data, {_KEY: name}, value)


def _within(value: object) -> Iterator[tuple[Any, Any, object]]:
    """Each part of a value: what holds it, by what, and the part."""
    if isinstance(value, dict):
        members = cast("dict[str, object]", value)
        for name in list(members):
            yield members, name, members[name]
    elif isinstance(value, list):
        items = cast("list[object]", value)
        for at in range(len(items)):
            yield items, at, items[at]


def _shape(within: object, key: object, shape: Shape) -> Shape:
    return shape.member(str(key)) if isinstance(within, dict) else shape.item()


def _name(value: object) -> dict[str, Any] | None:
    """The blob a value names, where it is such a name."""
    said = _object(value)
    return _object(said[_KEY]) if len(said) == 1 and _KEY in said else None


def _names(value: object) -> bool:
    return _name(value) is not None or any(_names(one) for *_, one in _within(value))


def _guard(value: object, shape: Shape, moved: dict[int, Moved], *, top: bool) -> None:
    for within, key, one in _within(value):
        stands = _shape(within, key, shape)
        if stands.holds == "free" and not (top and shape.holds == "free"):
            if _names(one):
                place = _move(one, stands)
                within[key] = place.place
                moved[id(place.place)] = place
        else:
            _guard(one, stands, moved, top=False)


class _Largest:
    """The part of a value worth moving first.

    That is the largest string or value of no stated shape or, where that is a small part of what
    has to go, the largest list or object.
    """

    def __init__(self, value: object, shape: Shape) -> None:
        self._leaf: tuple[int, tuple[Any, Any, Shape]] | None = None
        self._other: tuple[int, tuple[Any, Any, Shape]] | None = None
        self._measures(value, shape, None)

    def found(self, over: int) -> tuple[Any, Any, Shape] | None:
        """That part of a value so many bytes too large, or None where no part is worth it."""
        small = self._leaf is None or self._leaf[0] * _APART < over
        found = (self._other or self._leaf) if small else self._leaf
        return found[1] if found else None

    def _measures(
        self, value: object, shape: Shape, place: tuple[Any, Any] | None
    ) -> int:
        if _name(value) is not None:
            return _NAME
        if isinstance(value, (dict, list)) and (place is None or shape.holds != "free"):
            size = 2
            for within, key, one in _within(cast("object", value)):
                stands = _shape(within, key, shape)
                size += self._measures(one, stands, (within, key))
                size += len(key) + 4 if isinstance(key, str) else 1
            if self._worth(self._other, size, place):
                self._other = size, (*cast("tuple[Any, Any]", place), shape)
            return size
        size = len(_dumps(cast("object", value)).encode())
        if self._worth(self._leaf, size, place):
            self._leaf = size, (*cast("tuple[Any, Any]", place), shape)
        return size

    @staticmethod
    def _worth(
        held: tuple[int, tuple[Any, Any, Shape]] | None,
        size: int,
        place: tuple[Any, Any] | None,
    ) -> bool:
        # What a contract decides by is never moved, nor is the whole of what is said.
        if place is None or place[1] == "kind" or size <= _NAME:
            return False
        return held is None or size > held[0]


@dataclass(frozen=True)
class Named:
    """A blob a message names, to be put back where it stands."""

    id: str
    size: int
    sha256: str
    _put: Callable[[bytes], None]

    def put(self, data: bytes) -> None:
        """Puts what the blob holds in the place of its name.

        Raises:
          Fault: It is not what the name says, or does not hold what stands there.
        """
        if len(data) != self.size or hashlib.sha256(data).hexdigest() != self.sha256:
            raise Fault(CONFLICT, "Conflict", f"Blob {self.id} is not as it is named.")
        try:
            self._put(data)
        except ValueError as why:
            said = f"A blob does not hold what stands there: {why}."
            raise Fault(INVALID_PARAMS, "InvalidParams", said) from None


def named(value: object, shape: Shape) -> list[Named]:
    """The blobs a value that was read names, in the places of a shape.

    What a blob holds is not searched for further ones. One where the contract knows of no shape
    is read as the list or object its text is JSON of, or else as text.
    """
    return list(_found(value, shape, inside=False))


def _found(value: object, shape: Shape, *, inside: bool) -> Iterator[Named]:
    for within, key, one in _within(value):
        stands = Shape() if inside else _shape(within, key, shape)
        name = _name(one)
        if name is None:
            free = inside or stands.holds == "free"
            yield from _found(one, stands, inside=free)
            continue

        def put(
            data: bytes, within: Any = within, key: Any = key, stands: Shape = stands
        ) -> None:
            within[key] = _held(data, stands, inside=inside)

        said, size, sha256 = name.get("id"), name.get("size"), name.get("sha256")
        if (
            not isinstance(said, str)
            or not isinstance(sha256, str)
            or type(size) is not int
        ):
            raise Fault(INVALID_PARAMS, "InvalidParams", "A blob is not named so.")
        yield Named(said, size, sha256, put)


def _held(data: bytes, stands: Shape, *, inside: bool) -> object:
    if stands.holds == "bytes":
        return base64.b64encode(data).decode()
    text = data.decode()
    if stands.holds == "text":
        return text
    if not inside:
        return json.loads(text)
    try:
        held: object = json.loads(text)
    except ValueError:
        return text
    return cast("object", held) if isinstance(held, (dict, list)) else text


def bytes_of(text: str) -> bytes:
    """What base64 says.

    Raises:
      Fault: It is no base64.
    """
    try:
        return base64.b64decode(text, validate=True)
    except binascii.Error:
        raise Fault(INVALID_PARAMS, "InvalidParams", "data is no base64.") from None
