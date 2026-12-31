"""What a machine written down under `machines.<driver>.<name>` may be called and hold.

What an env driver of Humanize's own checks its config with. What a machine is, whole, is the
daemon's.
"""

from __future__ import annotations

import os
import re

__all__ = [
    "IMPORTED",
    "NAMED",
    "SSH",
    "TYPED",
    "destination",
    "docker_endpoint",
    "expanded",
    "named",
]

#: The driver of an ssh host, which a docker daemon or a swarm's node may be reached as.
SSH = "ssh"

#: How a runtime was made: typed in field by field, or found by its driver's `discover` --
#: as a driver that keeps it in its config says it, under `made`.
TYPED = "typed"
IMPORTED = "imported"

#: What a runtime may be called: one path component, holding nothing a shell or a filesystem
#: reads as something else, which cannot climb out of the directory it names.
NAMED = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*\Z")

#: A host or a login: a word `ssh` takes as one, never read as an option.
_WORD = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._%+-]*\Z")

#: The largest port there is.
_PORT_MAX = 65535


def expanded(value: str, what: str) -> str:
    """A path on this machine with its `~` or `~user` expanded, or ValueError.

    Args:
      value: The path, as a runtime holds it.
      what: What it is, as a refusal says it.

    `Path.expanduser` raises `RuntimeError` for a `~user` there is no such user for, which
    would crash whatever reads the runtime; that is a value it cannot take instead.
    """
    home = os.path.expanduser(value)  # noqa: PTH111 -- which raises for one
    if home.startswith("~"):
        raise ValueError(f"{what} {value!r}: home directory not found")
    return home


def named(name: str) -> str:
    """A runtime's name, or ValueError for one no runtime may have.

    Args:
      name: What it is to be called.
    """
    if not NAMED.match(name):
        raise ValueError(
            f"invalid runtime name {name!r}: must start with a "
            "letter or digit and contain only letters, digits, dots, dashes, "
            "and underscores"
        )
    return name


def destination(via: str) -> bool:
    """Whether something is an ssh destination a docker endpoint may be: `[user@]host[:port]`."""
    try:
        docker_endpoint(f"ssh://{via}")
    except ValueError:
        return False
    return True


def docker_endpoint(spelled: str) -> str:
    """A docker endpoint as a runtime spells it, checked.

    `local`, `unix:///PATH`, `tcp://HOST:PORT`, `ssh://[USER@]HOST[:PORT]`,
    `ssh:<ssh runtime>` or `context:<docker context>`, and nothing after a `?`: what else a
    daemon needs -- its certificates, how ssh reaches its host -- is said beside it.

    Returns:
      It.

    Raises:
      ValueError: For one that is none of them.
    """
    if spelled.startswith("ssh:") and not spelled.startswith("ssh://"):
        if NAMED.match(spelled[len("ssh:") :]):
            return spelled
    elif spelled.startswith("ssh://"):
        # A word ssh reads as a login or a host, never as an option, and nothing after it:
        # what else a daemon's host needs is said by an ssh runtime, `ssh:<name>`.
        login, _, at = spelled[len("ssh://") :].rpartition("@")
        host, _, port = at.partition(":")
        if (
            _WORD.match(host)
            and (not login or _WORD.match(login))
            and (not port or (port.isdigit() and 0 < int(port) <= _PORT_MAX))
        ):
            return spelled
    elif "?" not in spelled:
        if spelled == "local" or spelled.startswith("unix:///"):
            return spelled
        if spelled.startswith("context:") and NAMED.match(spelled[len("context:") :]):
            return spelled
        if spelled.startswith("tcp://"):
            host, _, port = spelled[len("tcp://") :].rpartition(":")
            if host and port.isdigit() and 0 < int(port) <= _PORT_MAX:
                return spelled
    raise ValueError(
        f"{spelled!r} is not a docker endpoint: local, unix:///PATH, "
        "tcp://HOST:PORT, ssh://[USER@]HOST[:PORT], ssh:<ssh host> or "
        "context:<docker context>"
    )
