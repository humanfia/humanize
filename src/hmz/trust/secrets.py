"""The named secrets a daemon admits untrusted carriers by, and what each is derived into.

A secret is 20 random bytes the user carries to a client by hand, written as lowercase base32
in eight groups of four joined by `-`. Everything else is derived from those bytes: the
TLS-PSK and the identity it is offered under, the keys the p2p media sign and seal with, and
the room a client and its daemon meet in for each hour.

The daemon keeps its secrets by name in `<data>/secrets.json`, `0600`, as
`{name: {secret, created, used}}`. It is read afresh on every call, so a file the user deleted
admits nothing from then on; and written whole and moved into place.
"""

from __future__ import annotations

import base64
import contextlib
import datetime
import hashlib
import hmac
import json
import os
import re
import threading
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, TypedDict, cast

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from hmz import data

if TYPE_CHECKING:
    from collections.abc import Callable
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
        for name, secret in self.all().items():
            if hmac.compare_digest(
                secret.identity().encode(), identity.encode(errors="replace")
            ):
                return name, secret
        return None

    def generate(self, name: str) -> Secret:
        """Makes a secret under a name no secret has yet, and tells whoever is watching.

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
            del held[name]
            self._wrote(held)
            watching = list(self._watching)
        for told in watching:
            told(name)

    def watch(self, told: Callable[[str], None]) -> Callable[[], None]:
        """Has every secret generated, rotated or revoked told by name, once it is written.

        A daemon closes the sessions of the name it is told -- a generated one has none --
        and opens or closes what listens on whether any secret is left.

        Args:
          told: Called with the name, in the thread that changed it.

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
            held[name] = {"secret": secret.text, "created": self._now(), "used": None}
            self._wrote(held)
            watching = list(self._watching)
        for told in watching:
            told(name)
        return secret

    def used(self, name: str) -> None:
        """Writes down that a session opened with a secret just now.

        At most once a minute for one secret, and where it can be: a file that cannot be
        written is no reason a session should not open.

        Args:
          name: The secret's name. One that is not there is not written.
        """
        now = self._clock()
        with self._lock, contextlib.suppress(OSError, ValueError):
            held = self._held()
            entry = held.get(name)
            if not isinstance(entry, dict):
                return
            used = cast("dict[str, Any]", entry).get("used")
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
        """Every well-formed entry of the file; nothing where it cannot be read."""
        try:
            held: object = json.loads(self.at.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, ValueError):
            return {}
        if not isinstance(held, dict):
            return {}
        return {
            name: cast("dict[str, Any]", entry)
            for name, entry in cast("dict[object, object]", held).items()
            if isinstance(name, str) and _entry(entry)
        }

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
        held: object = json.loads(text)
        if not isinstance(held, dict):
            raise ValueError(f"{self.at} is not a JSON object of secrets")  # noqa: TRY004
        return cast("dict[str, Any]", held)

    def _wrote(self, held: dict[str, Any]) -> None:
        """Writes the file whole, `0600`, in a directory `0700`. Called holding the lock."""
        from hmz.coganchor import atomic

        self.at.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        atomic.writes(self.at, json.dumps(held, indent=2) + "\n", mode=0o600)


def _check(name: str) -> None:
    """Refuses what cannot be a secret's name.

    Raises:
      BadNameError: If it does not match :data:`NAME`, or is :data:`LOCAL`.
    """
    if not NAME.fullmatch(name) or name == LOCAL:
        raise BadNameError(name)


def _entry(said: object) -> bool:
    """Whether one entry of the file is a secret, its moment of making and of last use."""
    if not isinstance(said, dict):
        return False
    entry = cast("dict[str, Any]", said)
    if not isinstance(entry.get("created"), str):
        return False
    if not (entry.get("used") is None or isinstance(entry.get("used"), str)):
        return False
    secret = entry.get("secret")
    if not isinstance(secret, str):
        return False
    try:
        Secret.read(secret)
    except ValueError:
        return False
    return True


def _seconds(stamp: str) -> float:
    """A moment the file wrote, in Unix seconds; 0 where it is not one."""
    try:
        moment = datetime.datetime.strptime(stamp, _STAMP).replace(tzinfo=datetime.UTC)
    except ValueError:
        return 0
    return moment.timestamp()
