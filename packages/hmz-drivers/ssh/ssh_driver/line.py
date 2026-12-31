"""The ssh line: how a command is run on a host through `ssh`, and how its connections are shared.

The host's own options come first, which ssh keeps, then what every line of Humanize's carries,
and last the one string ssh hands to the login shell there. When reuse is enabled, ssh uses the
host's configured control socket or a private socket, the one Humanize's other lines to the host
use, so that a check of a host leaves a connection behind for the run after it.
"""

from __future__ import annotations

import contextlib
import hashlib
import os
import shlex
import stat
import subprocess
import tempfile
from functools import cache, lru_cache
from pathlib import Path
from subprocess import check_output
from time import monotonic
from typing import TYPE_CHECKING

from hmz.envdrivers._shared.host import settings
from hmz.envdrivers._shared.ssh import flags

if TYPE_CHECKING:
    from collections.abc import Sequence

__all__ = ["over_there"]

#: What every `ssh` this reaches for carries. `-T` because the far side is a pipe rather than a
#: terminal, and the keepalive so that a session held open across a long turn is not dropped by
#: something counting idle seconds.
_OPTIONS = ("-T", "-o", "BatchMode=no", "-o", "ServerAliveInterval=30")

#: And what makes the second command to a host cost nothing: the first one leaves a master
#: connection behind, and every later one rides it rather than paying for a TCP handshake, a
#: key exchange and an authentication of its own. These defaults
#: apply when reuse is enabled and the host has no control path.
_REUSE = ("-o", "ControlMaster=auto", "-o", "ControlPersist=120")

#: What a control socket's path spends after its directory: `%C`, ssh's 40-digit digest, the
#: `-<8 digits>` of a host's own options, and the `.<16 digits>` ssh binds it under first
#: and then renames it from.
_CONTROL = 40 + 9 + 17

#: The longest path a Unix socket is bound or reached by, in bytes: macOS's, the shorter.
_LONGEST = 103

#: Where the sockets go whose directory would be too long a way to them.
_SHORT = "/tmp"  # noqa: S108 -- what is made under it is checked to be this user's alone


def over_there(
    host: str, port: int, options: Sequence[tuple[str, str]], argv: Sequence[str]
) -> list[str]:
    """The command this machine runs to have `argv` run on a host.

    Args:
      host: Where, as ssh takes it: `[user@]host`, or a `Host` of the ssh config.
      port: The port, or 0 for whatever ssh would use.
      options: `(KEYWORD, VALUE)` pairs told to ssh before anything of Humanize's.
      argv: What to run, as the far side's own `execve` would take it.
    """
    return [*_prefix(host, port, options), _remote(argv)]


def _prefix(
    host: str, port: int, options: Sequence[tuple[str, str]]
) -> tuple[str, ...]:
    """What goes in front of a command to have it run on a host through `ssh`.

    Args:
      host: Where, as ssh takes it: `[user@]host`, or a `Host` of the ssh config.
      port: The port, or 0 for whatever ssh would use.
      options: `(KEYWORD, VALUE)` pairs told to ssh before anything of Humanize's.

    Returns:
      `ssh`, its options and the host; :func:`_remote` gives what follows them.
    """
    port_flags = ("-p", str(port)) if port else ()
    said = (*flags(options), *_OPTIONS)
    # OpenSSH keeps the first value. Disabling sharing overrides the host's options,
    # while private socket defaults yield to them.
    if _reused():
        said += _reuse(host, options, (*said, *port_flags))
    else:
        said = ("-o", "ControlPath=none", *said)
    return ("ssh", *said, *port_flags, host)


def _remote(argv: Sequence[str]) -> str:
    """The one string ssh hands the login shell over there to have `argv` run.

    Args:
      argv: What to run, as the far side's own `execve` would take it.

    Returns:
      The line. Every word of `argv` survives the login shell's reading, which is what makes
      a workspace path holding a space no different from one that does not.
    """
    # Quoted whole, so that shell passes the words on rather than acting on them -- and
    # `exec` in front, so the shell becomes the command instead of waiting on it.
    line = shlex.join(["exec", *argv])
    if "\n" in line or "!" in line or any(word.startswith("=") for word in argv):
        # csh expands history and rejects quoted newlines. zsh expands =program.
        # Fill all three octal digits after \0 so printf %b leaves the next byte alone.
        escaped = line.replace("\\", "\\\\").replace("\n", "\\n").replace("!", "\\0041")
        line = shlex.join(
            ["exec", "/bin/sh", "-c", 'eval "$(printf %b "$0")"', escaped]
        )
    return line


def _reused() -> bool:
    """Whether ssh connections are shared: the setting `ssh_reuse`, on unless it is `false`."""
    return settings.switch("ssh_reuse", otherwise=True)


@lru_cache(maxsize=256)
def _configured_reuse(
    told: tuple[str, ...],
    login: str,
    _path: str | None,
    _home: str | None,
    _minute: int,
) -> bool:
    """Cache valid dumps for at most a minute, scoped to the SSH invocation and environment."""
    dump = check_output(
        ["ssh", "-G", *told, "--", login],
        stdin=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=5,
    )
    values: dict[bytes, bytes] = {}
    for line in dump.splitlines():
        fields = line.split(None, 1)
        if len(fields) == 2:  # noqa: PLR2004 -- keyword and value
            key, value = fields
            values[key.lower()] = value.strip().lower()
    if not values.get(b"hostname") or not values.get(b"controlmaster"):
        raise ValueError("incomplete ssh -G output")
    return values.get(b"controlpath", b"") not in (b"", b"none")


def _reuse(
    host: str, options: Sequence[tuple[str, str]], told: tuple[str, ...]
) -> tuple[str, ...]:
    master = next(
        (value.lower() for key, value in options if key.lower() == "controlmaster"),
        None,
    )
    if master in ("no", "false") or any(
        key.lower() == "controlpath" for key, _ in options
    ):
        return ()
    with contextlib.suppress(OSError, subprocess.SubprocessError, ValueError):
        if _configured_reuse(
            told,
            host,
            os.getenv("PATH"),
            os.getenv("HOME"),
            int(monotonic() // 60),
        ):
            return ()
    base = _private_reuse()
    if not options or not base:
        return base
    # Sessions with different keys, jump hosts or config files get different sockets.
    digest = hashlib.sha256(repr(tuple(options)).encode()).hexdigest()[:8]
    return (*base[:-1], f"{base[-1]}-{digest}")


@cache
def _private_reuse() -> tuple[str, ...]:
    """The private socket directory, checked once per process for ownership and room."""
    name = f"hmz-ssh-{os.getuid()}"
    under = os.environ.get("XDG_RUNTIME_DIR", "") or tempfile.gettempdir()
    # Short enough for a socket's path to fit, or in `/tmp`, which is short on every Unix.
    if len(f"{under}/{name}/".encode()) + _CONTROL > _LONGEST and os.access(
        _SHORT, os.W_OK | os.X_OK
    ):
        under = _SHORT
    control = Path(under) / name
    with contextlib.suppress(OSError):
        control.mkdir(mode=0o700)
    try:
        found = control.lstat()
    except OSError:
        return ()
    # A directory under /tmp may have been created by someone else.
    if (
        stat.S_ISDIR(found.st_mode)
        and found.st_uid == os.getuid()
        and not found.st_mode & 0o077
    ):
        return (*_REUSE, "-o", f"ControlPath={control}/%C")
    return ()
