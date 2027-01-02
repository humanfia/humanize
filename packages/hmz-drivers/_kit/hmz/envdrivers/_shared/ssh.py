"""What `ssh` is told of a host besides its login and its port, and how a target spells it."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING
from urllib.parse import parse_qsl, quote, urlencode

if TYPE_CHECKING:
    from collections.abc import Sequence

__all__ = ["asked", "flags", "spelled"]

#: The options whose value is one path or one name, which may hold a space. Of these ssh reads
#: one word and refuses a second, so such a value goes in double quotes. No other does: ssh
#: keeps the quotes of a command (`ProxyCommand`), and reads several words of a list (`SendEnv`,
#: `LocalForward`, `UserKnownHostsFile`), where single quotes hold one word together.
_ONE_WORD = frozenset(
    (
        "certificatefile",
        "controlpath",
        "forwardagent",
        "hostkeyalias",
        "identityagent",
        "identityfile",
        "pkcs11provider",
        "revokedhostkeys",
        "securitykeyprovider",
        "tag",
        "user",
        "xauthlocation",
    )
)

#: What an ssh option may be called: an ssh_config keyword, or `F` for the config file.
_KEYWORD = re.compile(r"[A-Za-z][A-Za-z0-9]*\Z")


def asked(query: str, spec: str) -> tuple[tuple[str, str], ...]:
    """The options after the `?` of an `ssh://` spelling, read.

    Args:
      query: What follows the `?`, or "" for none.
      spec: The whole of it, as a refusal says it.

    Returns:
      `(KEYWORD, VALUE)` pairs.

    Raises:
      ValueError: For one that is not `KEYWORD=VALUE`, or whose value is empty, would be
        two lines, or holds a double quote, which ssh reads a value's quoting with.
    """
    if not query:
        return ()
    try:
        pairs = parse_qsl(query, keep_blank_values=True, strict_parsing=True)
    except ValueError as error:
        raise ValueError(
            f"malformed target {spec!r}; expected ssh://HOST?KEYWORD=VALUE&..."
        ) from error
    for key, value in pairs:
        if not _KEYWORD.match(key) or not value or set(value) & set('\n\r\0"'):
            raise ValueError(
                f"malformed target {spec!r}; {key}={value!r} is not an ssh option"
            )
    return tuple(pairs)


def spelled(options: Sequence[tuple[str, str]]) -> str:
    """Options as a target or an endpoint spells them after its host: "" for none."""
    if not options:
        return ""
    return "?" + urlencode(options, quote_via=quote, safe="/~:@,")


def flags(options: Sequence[tuple[str, str]]) -> tuple[str, ...]:
    """What `ssh` is told for a host's options, in the order they were written.

    Args:
      options: `(KEYWORD, VALUE)` pairs, as a machine holds them.

    Returns:
      `-F FILE` for the config file, and `-o KEYWORD=VALUE` for each of the rest -- one path
      or name in double quotes where it has a space in it, which ssh would otherwise read as
      two words, and any other value as it is written.
    """
    said: list[str] = []
    for key, value in options:
        if key == "F":
            said += ["-F", value]
        else:
            split = key.lower() in _ONE_WORD and any(one.isspace() for one in value)
            said += ["-o", f'{key}="{value}"' if split else f"{key}={value}"]
    return tuple(said)
