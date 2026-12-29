"""The ssh line: how a command is run on a host through `ssh`, and how its connections are shared.

One line for every `ssh` Humanize starts to run something over there: a client's carrier to a
daemon on an `ssh` route, a probe or an install on a route's host, and the anchor's roads to an
``ssh://`` target. :func:`prefix` is what goes in front -- the host's own options first, which ssh
keeps, then what every one carries -- and :func:`remote` the one string after it, which ssh hands
to the login shell there. When reuse is enabled, ssh uses the host's configured control socket or
a private socket for later commands to share.
"""

from __future__ import annotations

import contextlib
import hashlib
import os
import shlex
import stat
import subprocess
from functools import cache, lru_cache
from subprocess import check_output
from time import monotonic
from typing import TYPE_CHECKING

from hmz.coganchor._internal.reach.unix import sockets

if TYPE_CHECKING:
    from collections.abc import Sequence

__all__ = ["flags", "prefix", "remote", "reused"]

#: What every `ssh` this reaches for carries. `-T` because the far side is a pipe rather than a
#: terminal, and the keepalive so that a session held open across a long turn is not dropped by
#: something counting idle seconds.
_OPTIONS = ("-T", "-o", "BatchMode=no", "-o", "ServerAliveInterval=30")

#: And what makes the second command to a host cost nothing: the first one leaves a master
#: connection behind, and every later one rides it rather than paying for a TCP handshake, a
#: key exchange and an authentication of its own. A turn against a remote target opens several
#: -- ship the program, start the serving half, and whatever the harness itself needs -- so
#: this is most of the difference between an anchored turn starting now and starting in a
#: second. These defaults apply when reuse is enabled and the host has no control path.
_REUSE = ("-o", "ControlMaster=auto", "-o", "ControlPersist=120")

#: What a control socket's path spends after its directory: `%C`, ssh's 40-digit digest, the
#: `-<8 digits>` of a host's own options, and the `.<16 digits>` ssh binds it under first
#: and then renames it from.
_CONTROL = 40 + 9 + 17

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


def flags(options: Sequence[tuple[str, str]]) -> tuple[str, ...]:
    """What `ssh` is told for a host's options, in the order they were written.

    Args:
      options: `(KEYWORD, VALUE)` pairs, as a target or a route holds them.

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


def prefix(
    host: str, port: int = 0, options: Sequence[tuple[str, str]] = ()
) -> tuple[str, ...]:
    """What goes in front of a command to have it run on a host through `ssh`.

    Args:
      host: Where, as ssh takes it: `[user@]host`, or a `Host` of the ssh config.
      port: The port, or 0 for whatever ssh would use.
      options: `(KEYWORD, VALUE)` pairs told to ssh before anything of Humanize's.

    Returns:
      `ssh`, its options and the host; :func:`remote` gives what follows them.
    """
    port_flags = ("-p", str(port)) if port else ()
    said = (*flags(options), *_OPTIONS)
    # OpenSSH keeps the first value. Disabling sharing overrides the host's options,
    # while private socket defaults yield to them.
    if reused():
        said += _reuse(host, options, (*said, *port_flags))
    else:
        said = ("-o", "ControlPath=none", *said)
    return ("ssh", *said, *port_flags, host)


def remote(argv: Sequence[str]) -> str:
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


def reused() -> bool:
    """Whether ssh connections are shared: the setting `ssh_reuse`, on unless it is `false`."""
    from hmz.coganchor._internal import settings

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
    under = sockets(len(f"/{name}/") + _CONTROL, os.environ.get("XDG_RUNTIME_DIR", ""))
    control = under / name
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
