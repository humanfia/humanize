"""A named secret of a daemon, as a client holds it, and what it is derived into.

A secret is 20 random bytes the user carries to a client by hand, written as lowercase base32
in eight groups of four joined by `-`. The TLS-PSK and the identity it is offered under are
derived from those bytes.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import re
from dataclasses import dataclass

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

__all__ = ["Secret"]

#: How many random bytes a secret is.
_BYTES = 20

#: How a secret's text is, once spaces and `-` are dropped: 32 base32 characters.
_TEXT = re.compile(r"[a-z2-7]{32}")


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
        return HKDF(
            algorithm=hashes.SHA256(), length=32, salt=None, info=b"hmz psk"
        ).derive(self.raw)

    def identity(self) -> str:
        """The PSK identity a client offers: hex of `HMAC-SHA256(s, "hmz id")[:16]`."""
        return hmac.new(self.raw, b"hmz id", hashlib.sha256).digest()[:16].hex()
