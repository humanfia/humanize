"""The named secrets a daemon admits untrusted carriers by, and what each is derived into.

A secret is 20 random bytes the user carries to a client by hand, written as lowercase base32
in eight groups of four joined by `-`. Everything else is derived from those bytes: the
TLS-PSK and the identity it is offered under, the keys the p2p media sign and seal with, and
the room a client and its daemon meet in for each hour.

The daemon keeps its secrets by name in `<data>/secrets.json`, `0600`, as
`{name: {secret, created, used}}` (`protocol/daemon/schemas/secrets.schema.json`). It is read afresh
on every call, so a file the user deleted admits nothing from then on, nor does an entry not as
that schema states it or a secret two entries hold; and written whole and moved into place.
"""

from __future__ import annotations

import base64
import collections
import contextlib
import datetime
import hashlib
import hmac
import json
import math
import os
import re
import threading
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, TypedDict, cast

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from hmz.daemon._internal.places import data

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from pathlib import Path

__all__ = [
    "FILE",
    "LOCAL",
    "NAME",
    "USED_EVERY",
    "BadNameError",
    "Listed",
    "Secret",
    "SecretError",
    "Secrets",
    "TakenError",
    "UnknownError",
    "generate",
]

#: The file, inside the data directory.
FILE = "secrets.json"

#: What a secret's name is: a lowercase letter or digit, then up to 31 of those or `-`.
NAME = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")

#: The name no secret takes: the device of a session over a trusted route.
LOCAL = "local"

#: How often, in seconds, `used` is written for one secret at most.
USED_EVERY = 60

#: How many random bytes a secret is.
_BYTES = 20

#: How a secret's text is, once spaces and `-` are dropped: 32 base32 characters.
_TEXT = re.compile(r"[a-z2-7]{32}")

#: How a secret's text is written in the file: eight groups of four, joined by `-`.
_WRITTEN = re.compile(r"[a-z2-7]{4}(?:-[a-z2-7]{4}){7}")

#: How a moment is written in the file, digit for digit.
_MOMENT = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")

#: How a moment is written in the file: UTC, to the second.
_STAMP = "%Y-%m-%dT%H:%M:%SZ"


@dataclass(frozen=True)
class Secret:
    """One secret: its 20 bytes, and everything derived from them.

    Attributes:
      raw: The 20 bytes.
    """

    raw: bytes

    def __post_init__(self) -> None:
        """Refuses bytes of any other length.

        Raises:
          ValueError: If `raw` is not 20 bytes.
        """
        if len(self.raw) != _BYTES:
            raise ValueError(f"A secret is {_BYTES} bytes.")

    @classmethod
    def read(cls, text: str) -> Secret:
        """A secret as the user typed it, with or without its spaces, `-` and capitals.

        Raises:
          ValueError: If what is left is not 32 base32 characters.
        """
        said = re.sub(r"[\s-]", "", text).lower()
        if not _TEXT.fullmatch(said):
            raise ValueError("A secret is 32 letters and digits 2-7, in groups of 4.")
        return cls(base64.b32decode(said.upper()))

    @property
    def text(self) -> str:
        """The secret as it is shown and typed: `abcd-efgh-...`, eight groups of four."""
        said = base64.b32encode(self.raw).decode("ascii").lower()
        return "-".join(said[at : at + 4] for at in range(0, len(said), 4))

    def __str__(self) -> str:
        """The secret's text."""
        return self.text

    def __repr__(self) -> str:
        """Which secret this is, without saying it."""
        return f"Secret(identity={self.identity()!r})"

    def psk(self) -> bytes:
        """The TLS 1.3 external PSK: HKDF-SHA256 with info `hmz psk`, 32 bytes."""
        return self._derived("psk")

    def seed(self, purpose: str) -> bytes:
        """A key seed for one purpose (the DHT, IPNS, Nostr): HKDF with info `hmz <purpose>`."""
        return self._derived(purpose)

    def signal_key(self) -> bytes:
        """The key p2p signals are sealed with: HKDF with info `hmz signal`, 32 bytes."""
        return self._derived("signal")

    def identity(self) -> str:
        """The PSK identity a client offers: hex of `HMAC-SHA256(s, "hmz id")[:16]`."""
        return self._mac(b"hmz id")[:16].hex()

    def room(self, hour: int) -> bytes:
        """Where client and daemon meet in one hour: `HMAC-SHA256(s, "hmz room <hour>")[:20]`.

        Args:
          hour: `unix_time // 3600`.
        """
        return self._mac(f"hmz room {hour}".encode())[:20]

    def _derived(self, purpose: str) -> bytes:
        """HKDF-SHA256 over the secret, with info `hmz <purpose>`, 32 bytes."""
        return HKDF(
            algorithm=hashes.SHA256(),
            length=32,
            salt=None,
            info=f"hmz {purpose}".encode(),
        ).derive(self.raw)

    def _mac(self, message: bytes) -> bytes:
        """HMAC-SHA256 of a message under the secret."""
        return hmac.new(self.raw, message, hashlib.sha256).digest()


def generate() -> Secret:
    """A new secret, of 20 random bytes."""
    return Secret(os.urandom(_BYTES))


class SecretError(Exception):
    """A request about the named secrets that is refused, with the code it is refused with.

    Attributes:
      code: The JSON-RPC error code the daemon answers with.
    """

    code: int = 400


class BadNameError(SecretError):
    """A name that is not a secret's name."""

    code = 400

    def __init__(self, name: str) -> None:
        """Says which."""
        super().__init__(f"{name} is not a secret name.")


class UnknownError(SecretError):
    """A name no secret has."""

    code = 404

    def __init__(self, name: str) -> None:
        """Says which."""
        super().__init__(f"There is no secret {name}.")


class TakenError(SecretError):
    """A name a secret already has, asked to be generated."""

    code = 409

    def __init__(self, name: str) -> None:
        """Says which."""
        super().__init__(f"There is already a secret {name}; rotate it instead.")


class Listed(TypedDict):
    """One secret as it is listed: never the secret itself."""

    name: str
    created: str
    used: str | None


class Secrets:
    """The daemon's named secrets: listed, generated, rotated, revoked, and found by identity."""

    def __init__(
        self, at: Path | None = None, clock: Callable[[], float] = time.time
    ) -> None:
        """Reads nothing yet.

        Args:
          at: The file, or None for `secrets.json` in the data directory.
          clock: What says the time, in Unix seconds.
        """
        self._at = at
        self._clock = clock
        self._lock = threading.Lock()
        self._watching: list[Callable[[str], None]] = []

    @property
    def at(self) -> Path:
        """The file."""
        if self._at is None:
            self._at = data() / FILE
        return self._at

    def list(self) -> list[Listed]:
        """Every secret's name, when it was made and when it was last used, in name order."""
        return [
            {"name": name, "created": entry["created"], "used": entry["used"]}
            for name, entry in sorted(self._read().items())
        ]

    def all(self) -> dict[str, Secret]:
        """Every secret, by name."""
        return {
            name: Secret.read(entry["secret"]) for name, entry in self._read().items()
        }

    def find(self, identity: str) -> tuple[str, Secret] | None:
        """The secret a PSK identity is of, and its name.

        Only a lookup: the identity crosses in the clear, so whoever offers it has proved
        nothing until the handshake is over, which is when :meth:`used` is called.

        Args:
          identity: What a client offered, as :meth:`Secret.identity` makes it.

        Returns:
          Its name and the secret, or None where no secret has that identity.
        """
        entries = self._read()
        name = _found(entries, identity)
        if name is not None:
            return name, Secret.read(entries[name]["secret"])
        return None

    def generate(self, name: str) -> Secret:
        """Makes a secret under a name no secret has yet.

        Raises:
          BadNameError: If `name` is not a secret name.
          TakenError: If a secret already has it.
          OSError: If the file cannot be read or written.
          ValueError: If the file is not a JSON object.
        """
        return self._made(name, fresh=True)

    def rotate(self, name: str) -> Secret:
        """Replaces the secret of a name with a new one, and tells whoever is watching.

        Raises:
          BadNameError: If `name` is not a secret name.
          UnknownError: If no secret has it.
          OSError: If the file cannot be read or written.
          ValueError: If the file is not a JSON object.
        """
        return self._made(name, fresh=False)

    def revoke(self, name: str) -> None:
        """Removes the secret of a name, and tells whoever is watching.

        Raises:
          BadNameError: If `name` is not a secret name.
          UnknownError: If no secret has it.
          OSError: If the file cannot be read or written.
          ValueError: If the file is not a JSON object.
        """
        _check(name)
        with self._lock:
            held = self._held()
            if name not in held:
                raise UnknownError(name)
            gone = _identity(held.pop(name))
            self._wrote(held)
            watching = list(self._watching)
        _tells(watching, gone)

    def watch(self, told: Callable[[str], None]) -> Callable[[], None]:
        """Has every secret rotated or revoked told, once it is written.

        Told the identity of the value it replaced or removed, of which a daemon closes the
        sessions; a value that was no secret tells nothing.

        Args:
          told: Called with that identity, in the thread that changed it.

        Returns:
          What stops it being told.
        """
        with self._lock:
            self._watching.append(told)

        def unwatch() -> None:
            with self._lock:
                if told in self._watching:
                    self._watching.remove(told)

        return unwatch

    def _made(self, name: str, *, fresh: bool) -> Secret:
        """Writes a new secret under a name, which `fresh` says must not or must be taken."""
        _check(name)
        secret = generate()
        with self._lock:
            held = self._held()
            if fresh and name in held:
                raise TakenError(name)
            if not fresh and name not in held:
                raise UnknownError(name)
            gone = None if fresh else _identity(held[name])
            held[name] = {"secret": secret.text, "created": self._now(), "used": None}
            self._wrote(held)
            watching = list(self._watching)
        _tells(watching, gone)
        return secret

    def used(self, identity: str) -> None:
        """Writes down that a session opened with a secret just now.

        On the secret of that identity alone: one rotated since writes nothing on the secret
        that replaced it. At most once a minute for one secret, and where it can be: a file
        that cannot be written is no reason a session should not open.

        Args:
          identity: The PSK identity the session was opened under.
        """
        now = self._clock()
        with self._lock, contextlib.suppress(OSError, ValueError):
            held = self._held()
            name = _found(_valid(held), identity)
            if name is None:
                return
            entry = cast("dict[str, Any]", held[name])
            used: object = entry["used"]
            if isinstance(used, str) and now - _seconds(used) < USED_EVERY:
                return
            entry["used"] = self._now()
            self._wrote(held)

    def _now(self) -> str:
        """This moment, as the file writes one."""
        return datetime.datetime.fromtimestamp(self._clock(), datetime.UTC).strftime(
            _STAMP
        )

    def _read(self) -> dict[str, dict[str, Any]]:
        """Every secret of the file, as :func:`_valid` reads it; nothing where it cannot be read."""
        try:
            held = _decoded(self.at.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        if not isinstance(held, dict):
            return {}
        return _valid(cast("dict[str, object]", held))

    def _held(self) -> dict[str, Any]:
        """The file as it is, for a write to change and write back.

        Strict where :meth:`_read` is lenient: a write made from a file that could not be
        read would write every secret it could not see out of it.

        Raises:
          OSError: If the file is there and cannot be read.
          ValueError: If it is not a JSON object.
        """
        try:
            text = self.at.read_text(encoding="utf-8")
        except FileNotFoundError:
            return {}
        held = _decoded(text)
        if not isinstance(held, dict):
            raise ValueError(f"{self.at} is not a JSON object of secrets")  # noqa: TRY004
        return cast("dict[str, Any]", held)

    def _wrote(self, held: dict[str, Any]) -> None:
        """Writes the file whole, `0600`, in a directory `0700`. Called holding the lock."""
        from hmz.daemon._internal import atomic

        self.at.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        atomic.writes(
            self.at, json.dumps(held, indent=2, allow_nan=False) + "\n", mode=0o600
        )


def _check(name: str) -> None:
    """Refuses what cannot be a secret's name.

    Raises:
      BadNameError: If it does not match :data:`NAME`, or is :data:`LOCAL`.
    """
    if not _named(name):
        raise BadNameError(name)


def _named(name: str) -> bool:
    """Whether a text is a secret's name: :data:`NAME` whole, and not :data:`LOCAL`."""
    return NAME.fullmatch(name) is not None and name != LOCAL


def _decoded(text: str) -> object:
    """The file's JSON, read strictly: no member twice, and no `NaN` or `Infinity`.

    Raises:
      ValueError: If it is not that, however deep it goes.
    """
    try:
        return json.loads(
            text,
            object_pairs_hook=_once,
            parse_constant=_no_constant,
            parse_float=_finite,
        )
    except RecursionError as why:
        raise ValueError("it is nested too deep to be read") from why


def _once(pairs: list[tuple[str, object]]) -> dict[str, object]:
    """An object of the file, refused where it names a member twice.

    Raises:
      ValueError: If it does.
    """
    held = dict(pairs)
    if len(held) != len(pairs):
        raise ValueError("a member is named twice")
    return held


def _no_constant(said: str) -> object:
    """Refuses `NaN` and `Infinity`, which JSON has not.

    Raises:
      ValueError: Always.
    """
    raise ValueError(f"{said} is not JSON")


def _finite(said: str) -> float:
    """A JSON number with a fraction or an exponent, refused where no float holds it (`1e999`).

    Raises:
      ValueError: If it is too great to be one.
    """
    number = float(said)
    if not math.isfinite(number):
        raise ValueError(f"{said} is not a number this reads")
    return number


def _tells(watching: list[Callable[[str], None]], gone: str | None) -> None:
    """Tells each watcher the identity of a value no longer held, where it was a secret."""
    if gone is not None:
        for told in watching:
            told(gone)


def _identity(said: object) -> str | None:
    """The PSK identity of an entry's secret, however it is written; None where it has none."""
    raw = _raw(said)
    return None if raw is None else Secret(raw).identity()


def _valid(held: Mapping[str, object]) -> dict[str, dict[str, Any]]:
    """The entries of the file that are secrets as its schema states them, by name.

    But for a secret two entries hold, however either is written, which neither admits anything
    under: which of the two names a session came in under could not be told.
    """
    held_by = collections.Counter(_raw(entry) for entry in held.values())
    return {
        name: cast("dict[str, Any]", entry)
        for name, entry in held.items()
        if _named(name) and _entry(entry) and held_by[_raw(entry)] == 1
    }


def _raw(said: object) -> bytes | None:
    """The bytes the secret of an entry is, however it is written; None where it has none."""
    secret = (
        cast("dict[str, Any]", said).get("secret") if isinstance(said, dict) else None
    )
    if isinstance(secret, str):
        with contextlib.suppress(ValueError):
            return Secret.read(secret).raw
    return None


def _entry(said: object) -> bool:
    """Whether one entry of the file is a secret as the schema states it.

    Its text as the daemon writes it, the moment it was made, and that of its last use or null,
    and nothing else.
    """
    if not isinstance(said, dict):
        return False
    entry = cast("dict[str, Any]", said)
    if set(entry) != {"secret", "created", "used"}:
        return False
    secret: object = entry["secret"]
    used: object = entry["used"]
    return (
        isinstance(secret, str)
        and _WRITTEN.fullmatch(secret) is not None
        and _moment(entry["created"])
        and (used is None or _moment(used))
    )


def _moment(said: object) -> bool:
    """Whether a value is a moment as the file writes one: UTC, to the second, and real."""
    if not isinstance(said, str) or _MOMENT.fullmatch(said) is None:
        return False
    try:
        datetime.datetime.strptime(said, _STAMP)  # noqa: DTZ007 -- the Z is UTC, checked above
    except ValueError:
        return False
    return True


def _found(entries: Mapping[str, Mapping[str, Any]], identity: str) -> str | None:
    """The name of the secret of a PSK identity among entries :func:`_valid` kept, or None."""
    for name, entry in entries.items():
        if hmac.compare_digest(
            Secret.read(entry["secret"]).identity().encode(),
            identity.encode(errors="replace"),
        ):
            return name
    return None


def _seconds(stamp: str) -> float:
    """A moment the file wrote, in Unix seconds; 0 where it is not one."""
    try:
        moment = datetime.datetime.strptime(stamp, _STAMP).replace(tzinfo=datetime.UTC)
    except ValueError:
        return 0
    return moment.timestamp()
