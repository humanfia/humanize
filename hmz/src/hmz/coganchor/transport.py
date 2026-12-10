"""Running a command on the machine a target names.

Seven spellings, and they are two kinds of thing. ``local[:REAL]`` is this machine, where
``REAL`` is the directory standing in for the target's copy of the workspace;
``ssh://[user@]host[:port]``, ``docker://container[?options][@endpoint]``,
``apple-container://container``, ``slurm://JOBID`` and ``exec://NAME?argv=WORD&...`` are
machines a command is run on through something this machine starts -- they differ in one thing
only, how a command is run over there, so they are one road with six prefixes, and
:class:`Road` is that road. A docker container's prefix names the daemon holding it, which
:class:`Endpoint` is, and whatever its options say of the user, the variables and the wrapper
each command there is run as, with and under; an Apple container's names none, Apple's
`container` reaching the containers of this Mac and no other; a Slurm job's is an `srun`
sharing that job's allocation, on the node it was given; and an ``exec://`` target's is
whatever its options say, for a machine reached by a program of somebody else's rather than
one this module knows. ``tcp://host:port`` is an anchor somebody else left listening, which
the coganchor controller dials; nothing is run on the far side of it.

Putting `coganchor` on a target is the coganchor controller's, which reaches every target
itself; what is here is for what runs a command of its own there -- a probe, a log tail, a
container's own tools. SSH uses the host's configured control socket or, when reuse is
enabled, a private socket for later commands to share.
"""

from __future__ import annotations

import contextlib
import hashlib
import logging
import os
import re
import shlex
import stat
import subprocess
import tempfile
from dataclasses import dataclass
from functools import cache, lru_cache
from pathlib import Path
from time import monotonic
from typing import TYPE_CHECKING

from hmz.coganchor.unix import sockets

if TYPE_CHECKING:
    from collections.abc import Sequence

__all__ = [
    "EXEC",
    "Endpoint",
    "Road",
    "Target",
    "idling",
    "reused",
    "ssh_flags",
]

log = logging.getLogger(__name__)

#: A far-side script leaving `$s` naming Humanize's state directory on a target reached over
#: ssh or Slurm: `hmz` in that user's XDG state directory, an `XDG_STATE_HOME` that is not
#: absolute being ignored as the XDG spec says. The `envs/` every release up to 0.3.0 kept
#: there in its home instead -- `$HUMANIZE_HOME`, a relative one under `$HOME`, or else
#: `~/.hmz` -- is moved in first, where nothing is at `$s/envs` yet: never
#: merged into one that is there, and only where `df` puts both on one filesystem, so that the
#: move is one rename rather than a copy a probe's deadline may cut in half. A move that fails
#: leaves it where it was. The home it leaves empty goes, and each worktree it held is repaired,
#: its repository having named it where it was. With `mv -T` where `mv` has it (GNU, busybox),
#: which is one rename that fails onto a directory something appeared at since it was looked
#: for, rather than moving the old one into it.
REMOTE_STATE = r"""s=${XDG_STATE_HOME:-}; case $s in /*) ;; *) s=$HOME/.local/state;; esac
s=$s/hmz; o=${HUMANIZE_HOME:-.hmz}; case $o in /*) ;; *) o=$HOME/$o;; esac
on() { df -P "$1" | awk 'NR == 2 { $2 = $3 = $4 = $5 = ""; print }'; }
{ [ ! -e "$s/envs" ] && [ -d "$o/envs" ] && mkdir -p "$s" \
    && [ "$(on "$o/envs")" = "$(on "$s")" ] && { mv -T -- "$o/envs" "$s/envs" \
      || { [ -e "$s/envs" ] || mv -- "$o/envs" "$s/envs"; }; } \
    && { rmdir -- "$o"
      for w in "$s"/envs/*/worktrees/*/; do git -C "$w" worktree repair >/dev/null; done; }
} 2>/dev/null
"""

#: What an Apple container's target is spelled with: `apple-container://NAME`, a container of
#: this Mac's, which Apple's `container` reaches and no daemon stands between.
APPLE = "apple-container"

#: What a Slurm job's target is spelled with: `slurm://JOBID`, a job of the cluster this
#: machine submits to, whose node `srun` reaches by sharing the job's allocation.
SLURM = "slurm"

#: What a target reached through an argv prefix of its own is spelled with:
#: `exec://NAME?argv=WORD&...`, `NAME` being what it is known by and the words, in order, what
#: is put in front of every command to have it run there.
EXEC = "exec"

#: What an `exec://` target may say after its `?`, each `KEY=VALUE`: `argv`, a word of the
#: prefix, any number of times; `cache` and `mirrors`, once each, the absolute directories
#: `coganchor` and a harness's mirrors are kept in there, which the far side's shell reads as
#: they are written; `quote=1`, after the prefix, that it hands what follows it to a shell,
#: which has to be given one quoted string; and `owned=1`, that those
#: directories are to be checked to be the far side's user's alone before anything goes in
#: them.
_EXEC_OPTIONS = ("argv", "cache", "mirrors", "quote", "owned")

#: What a docker target may say after a `?` ahead of its endpoint, each `KEY=VALUE`: `user`
#: once, the `UID[:GID]` every command there is run as; `env`, a `NAME=VALUE` each is run
#: with; and `exec`, a word of the wrapper each is run under, in the order they are written.
_DOCKER_OPTIONS = ("user", "env", "exec")

#: What every `ssh` this reaches for carries. `-T` because the far side is a pipe rather than a
#: terminal, and the keepalive so that a session held open across a long turn is not dropped by
#: something counting idle seconds.
_SSH_OPTIONS = ("-T", "-o", "BatchMode=no", "-o", "ServerAliveInterval=30")

#: And what makes the second command to a host cost nothing: the first one leaves a master
#: connection behind, and every later one rides it rather than paying for a TCP handshake, a
#: key exchange and an authentication of its own. A turn against a remote target opens several
#: -- ship the program, start the serving half, and whatever the harness itself needs -- so
#: this is most of the difference between an anchored turn starting now and starting in a
#: second. These defaults apply when `ssh_reuse` is on and the host has no reuse options of
#: its own.
_SSH_REUSE = ("-o", "ControlMaster=auto", "-o", "ControlPersist=120")

#: What a control socket's path spends after its directory: `%C`, ssh's 40-digit digest, the
#: `-<8 digits>` of a target's own options, and the `.<16 digits>` ssh binds it under first
#: and then renames it from.
_CONTROL = 40 + 9 + 17


def idling() -> list[str]:
    """What a container does while the turns come and go: nothing, for as long as it is let.

    The image needs no interpreter, `coganchor` being all that is shipped to it, so a `sleep`
    is all it does.

    Returns:
      The container's command.
    """
    return ["/bin/sh", "-c", "exec sleep 2147483647"]


#: What a `docker` sent to any daemon but this machine's default is run without. Each of them
#: would take the command somewhere its endpoint does not say: `DOCKER_HOST` and
#: `DOCKER_CONTEXT` name another daemon, and the other three turn TLS on -- which no flag can
#: turn off again, docker reading even `--tlsverify=false` as a request for it.
_DOCKER_AMBIENT = (
    "DOCKER_HOST",
    "DOCKER_CONTEXT",
    "DOCKER_TLS",
    "DOCKER_TLS_VERIFY",
    "DOCKER_CERT_PATH",
)


@dataclass(frozen=True, slots=True)
class Endpoint:
    """Which docker daemon a container is reached through.

    Written the way docker's own `--host` and `--context` write one, so that what a setting
    says is what `docker` is told: `local` for docker's default here, `unix:///PATH`,
    `tcp://HOST:PORT` with `?tls=DIR` for a verified one, `ssh://[USER@]HOST[:PORT]` with
    `?KEYWORD=VALUE&...` for what its `ssh` is told besides, or `context:NAME`. `ssh://` is
    docker's own transport, so it is the daemon's host that needs an sshd and a `docker`, and
    never the container.

    Attributes:
      host: docker's `--host` for it, or "" for a context or for the default.
      context: The docker context it is reached by, or "".
      certs: For a `tcp://` host, the directory holding its `ca.pem`, `cert.pem` and `key.pem`
        -- docker's own `DOCKER_CERT_PATH` layout -- or "" for plain TCP.
      options: For an `ssh://` host, what its `ssh` is told besides the login, the port and
        the host, as :attr:`Target.options` holds them. Docker dials with the `ssh` on `PATH`
        and tells it nothing else, so these reach it through an `ssh` of their own put in
        front of the real one: see :meth:`docker`.
    """

    host: str = ""
    context: str = ""
    certs: str = ""
    options: tuple[tuple[str, str], ...] = ()

    @classmethod
    def parse(cls, spec: str) -> Endpoint:
        """Reads an endpoint spelling.

        Args:
          spec: One of the five, or "" for `local`.

        Returns:
          The daemon it names.

        Raises:
          ValueError: If it is not one of them, or is one of them spelled wrongly.
        """
        if spec in ("", "local"):
            return cls()
        if spec.startswith("context:") and spec[len("context:") :]:
            return cls(context=spec[len("context:") :])
        if spec.startswith("unix:///"):
            return cls(host=spec)
        if spec.startswith("ssh://"):
            authority, _, query = spec[len("ssh://") :].partition("?")
            if authority.rpartition("@")[2] and not set("/#") & set(authority):
                try:
                    options = _ssh_options(query, spec)
                except ValueError:
                    options = None
                if options is not None:
                    return cls(host=f"ssh://{authority}", options=options)
        if spec.startswith("tcp://"):
            address, asks, certs = spec[len("tcp://") :].partition("?tls=")
            host, _, port = address.rpartition(":")
            if host and port.isdigit() and (not asks or certs.startswith("/")):
                return cls(host=f"tcp://{address}", certs=certs)
        raise ValueError(
            f"unsupported docker endpoint {spec!r}; expected local, unix:///PATH, "
            "tcp://HOST:PORT[?tls=DIR], ssh://[USER@]HOST[:PORT][?KEYWORD=VALUE&...] or "
            "context:NAME"
        )

    def __str__(self) -> str:
        """Its own spelling back, which :meth:`parse` reads as this endpoint again."""
        if self.context:
            return f"context:{self.context}"
        if self.certs:
            return f"{self.host}?tls={self.certs}"
        if self.options:
            from urllib.parse import quote, urlencode

            return f"{self.host}?" + urlencode(
                self.options, quote_via=quote, safe="/~:@,"
            )
        return self.host or "local"

    @property
    def here(self) -> bool:
        """Whether the daemon is this machine's, and so sees the files this one does.

        A socket is, and so is docker's default unless this process's `DOCKER_HOST` sends it
        somewhere that is not one. A daemon reached over the network, over ssh, or through a
        context -- which may be either -- is answered for as one that is not.
        """
        if self.context:
            return False
        host = self.host or os.environ.get("DOCKER_HOST", "")
        return not host or host.startswith("unix://")

    def docker(self, *argv: str) -> list[str]:
        """The `docker` command that runs `argv` against this daemon and no other.

        Docker's default is left to find itself, the way `docker` run by hand finds it. Any
        other is said on the command line, with the variables that would redirect it taken
        off on the way: every command for one container has to reach the daemon holding it,
        whatever the environment of whichever process happens to be asking. An `ssh://` one
        with options is dialled through an `ssh` told them, first on the `PATH` it runs with.

        Args:
          argv: The docker subcommand and its arguments.

        Returns:
          The argv to run here.

        Raises:
          OSError: If the `ssh` an endpoint's options need cannot be written.
        """
        if not self.host and not self.context:
            return ["docker", *argv]
        said = ["--context", self.context] if self.context else ["--host", self.host]
        if self.certs:
            said += ["--tlsverify"]
            for flag, pem in (
                ("--tlscacert", "ca"),
                ("--tlscert", "cert"),
                ("--tlskey", "key"),
            ):
                said += [flag, os.path.join(self.certs, f"{pem}.pem")]
        unset = [word for name in _DOCKER_AMBIENT for word in ("-u", name)]
        if self.options:
            shim = _ssh_shim(self.options)
            unset.append(f"PATH={shim}{os.pathsep}{os.environ.get('PATH', os.defpath)}")
        return ["env", *unset, "docker", *said, *argv]


def _ssh_shim(options: Sequence[tuple[str, str]]) -> str:
    """The directory holding an `ssh` that tells the real one these options first.

    Docker's own ssh transport runs whichever `ssh` is first on `PATH` and hands it the login,
    the port and the host alone, so what else a daemon's host needs -- a key, a jump host, a
    config of its own -- is said by one of these instead. One per set of options, named by
    their digest under Humanize's directory for this machine and this user's alone, written
    once and whole; it takes its own directory off `PATH` again before running the real one.
    That directory is a temporary one a cleaner may empty under a long-lived process, so one
    already written is touched each time it is used, and written again if it has gone.

    Args:
      options: `(KEYWORD, VALUE)` pairs, as :attr:`Target.options` holds them.

    Returns:
      The directory, for the front of `PATH`.

    Raises:
      OSError: If it cannot be written.
    """
    from hmz import machine

    flags = " ".join(shlex.quote(flag) for flag in ssh_flags(options))
    at = machine() / "docker-ssh" / hashlib.sha256(flags.encode()).hexdigest()[:16]
    if str(at) in _SHIMS and _touched(at / "ssh"):
        return str(at)
    script = (
        "#!/bin/sh\n"
        "# The ssh docker dials its daemon's host through, told what the endpoint says.\n"
        f"PATH=${{PATH#{shlex.quote(str(at) + os.pathsep)}}}\n"
        f'exec ssh {flags} "$@"\n'
    )
    ssh = at / "ssh"
    if _read(ssh) == script.strip():
        _SHIMS.add(str(at))
        return str(at)
    at.mkdir(mode=0o700, parents=True, exist_ok=True)
    handle, staged = tempfile.mkstemp(dir=at, prefix=".ssh.", suffix=".new")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as writing:
            writing.write(script)
        os.chmod(staged, 0o700)
        os.replace(staged, ssh)
    except OSError:
        Path(staged).unlink(missing_ok=True)
        raise
    _SHIMS.add(str(at))
    return str(at)


#: The `ssh` shims this process has written or found whole, so each is read once and touched after.
_SHIMS: set[str] = set()


def _touched(path: Path) -> bool:
    """Marks a file as just used, and says whether it was there to mark."""
    try:
        os.utime(path)
    except FileNotFoundError:
        return False
    return True


def _read(path: Path) -> str:
    """What a file says, stripped, or nothing at all where there is none to read."""
    try:
        return path.read_text().strip()
    except OSError:
        return ""


@dataclass(frozen=True, slots=True)
class Target:
    """Where the target is.

    Attributes:
      host: The host, the container, for a `slurm://` target the job's id, or for an
        `exec://` one the name it is known by.
      path: For a `local` target, the directory standing in for the workspace; for a
        `docker://` one, its daemon; for a `slurm://` one, the Python it names, `?python=PATH`,
        which is read and kept for the spelling and not used: `coganchor` needs none.
      options: For an ssh target, what its `ssh` is told besides the destination, as
        `(KEYWORD, VALUE)` pairs: each an ssh_config keyword, passed as `-o KEYWORD=VALUE`,
        but for `F`, the config file ssh reads instead of the user's own (`-F VALUE`).
        Spelled after a `?` in the target, `&` between them, each value URL-quoted. For a
        docker one, what each `docker exec` is told besides the container, as
        :data:`_DOCKER_OPTIONS` says, in the same pairs and spelled the same way, after a `?`
        ahead of the `@` of its endpoint. For an `exec://` one, its prefix and what else
        :data:`_EXEC_OPTIONS` says, spelled the same way again.
    """

    scheme: str
    host: str = ""
    port: int = 0
    path: str = ""
    options: tuple[tuple[str, str], ...] = ()

    @classmethod
    def parse(cls, spec: str) -> Target:
        """Reads a target spelling.

        Args:
          spec: One of the seven, as the command line and the settings both write them.

        Returns:
          The target it names.

        Raises:
          ValueError: If it is not one of them, or is one of them spelled wrongly.
        """
        if spec == "local" or spec.startswith("local:"):
            _, _, path = spec.partition(":")
            return cls("local", path=path)
        if spec.startswith("ssh://"):
            authority, _, query = spec[len("ssh://") :].partition("?")
            options = _ssh_options(query, spec)
            host, _, port = authority.rpartition(":")
            if host and port.isdigit():
                return cls("ssh", host=host, port=int(port), options=options)
            return cls("ssh", host=authority, options=options)
        if spec.startswith("docker://"):
            # At the first `@`: a container's name cannot hold one, its options are quoted
            # so as not to, and an endpoint's can.
            container, at, where = spec[len("docker://") :].partition("@")
            container, _, query = container.partition("?")
            if container and (where or not at):
                options = _docker_options(query, spec)
                # Kept as its own spelling, and none for the default -- so a target
                # naming its daemon `local` is the same target as one naming none.
                endpoint = Endpoint.parse(where)
                spelled = "" if endpoint == Endpoint() else str(endpoint)
                return cls("docker", host=container, path=spelled, options=options)
        if spec.startswith(f"{APPLE}://"):
            container = spec[len(f"{APPLE}://") :]
            if container and not set("@/?#") & set(container):
                return cls(APPLE, host=container)
        if spec.startswith(f"{SLURM}://"):
            job, _, query = spec[len(f"{SLURM}://") :].partition("?")
            python = _python_option(query, spec)
            if job.isdigit():
                return cls(SLURM, host=job, path=python)
        if spec.startswith(f"{EXEC}://"):
            name, _, query = spec[len(f"{EXEC}://") :].partition("?")
            if name and not set("@/?#") & set(name):
                return cls(EXEC, host=name, options=_exec_options(query, spec))
        if spec.startswith("tcp://"):
            host, _, port = spec[len("tcp://") :].rpartition(":")
            if not host or not port.isdigit():
                raise ValueError(f"malformed target {spec!r}; expected tcp://HOST:PORT")
            return cls("tcp", host=host, port=int(port))
        raise ValueError(
            f"unsupported target {spec!r}; expected ssh://HOST, "
            f"docker://CONTAINER[@ENDPOINT], {APPLE}://CONTAINER, "
            f"{SLURM}://JOBID[?python=PATH], {EXEC}://NAME[?argv=WORD&...], "
            "tcp://HOST:PORT or local[:PATH]"
        )

    def describe(self) -> str:
        """Its own spelling back, so that what is logged is what could be typed."""
        if self.scheme == "ssh":
            from urllib.parse import quote, urlencode

            said = f"ssh://{self.host}" + (f":{self.port}" if self.port else "")
            if self.options:
                said += "?" + urlencode(self.options, quote_via=quote, safe="/~:@,")
            return said
        if self.scheme == "docker":
            from urllib.parse import quote, urlencode

            said = f"docker://{self.host}"
            if self.options:
                # An `@` quoted, so that the container's part still ends at the first one.
                said += "?" + urlencode(self.options, quote_via=quote, safe="/~:,=")
            return said + (f"@{self.path}" if self.path else "")
        if self.scheme == APPLE:
            return f"{APPLE}://{self.host}"
        if self.scheme == SLURM:
            from urllib.parse import quote

            python = f"?python={quote(self.path, safe='/~:@,')}" if self.path else ""
            return f"{SLURM}://{self.host}{python}"
        if self.scheme == EXEC:
            from urllib.parse import quote, urlencode

            said = f"{EXEC}://{self.host}"
            if self.options:
                said += "?" + urlencode(self.options, quote_via=quote, safe="/~:@,")
            return said
        if self.scheme == "tcp":
            return f"tcp://{self.host}:{self.port}"
        return f"local{':' + self.path if self.path else ''}"

    @property
    def endpoint(self) -> Endpoint:
        """The daemon a `docker://` target's container is held by.

        Raises:
          ValueError: If this is not one, there being no daemon to answer with.
        """
        if self.scheme != "docker":
            raise ValueError(f"{self.describe()} is not a container")
        return Endpoint.parse(self.path)


#: What an ssh option may be called: an ssh_config keyword, or `F` for the config file.
_KEYWORD = re.compile(r"[A-Za-z][A-Za-z0-9]*\Z")


def _ssh_options(query: str, spec: str) -> tuple[tuple[str, str], ...]:
    """The options after the `?` of an ssh target, read.

    Raises:
      ValueError: For one that is not `KEYWORD=VALUE`, or whose value is empty, would be
        two lines, or holds a double quote, which ssh reads a value's quoting with.
    """
    from urllib.parse import parse_qsl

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


#: What a docker target's `user` may be: the numeric `UID[:GID]` docker's `-u` takes, numeric
#: so that the directories Humanize keeps there are named for whom they are without asking.
_DOCKER_USER = re.compile(r"[0-9]+(?::[0-9]+)?\Z")

#: What a variable a docker target's `env` sets may be called.
_VARIABLE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")


def _docker_options(query: str, spec: str) -> tuple[tuple[str, str], ...]:
    """The options after the `?` of a docker target, read.

    Raises:
      ValueError: For one that is not one of :data:`_DOCKER_OPTIONS`, a `user` that is not
        `UID[:GID]` or is said twice, an `env` that is not `NAME=VALUE`, an empty `exec`, or
        any value that would be two lines or holds a NUL.
    """
    from urllib.parse import parse_qsl

    if not query:
        return ()
    try:
        pairs = parse_qsl(query, keep_blank_values=True, strict_parsing=True)
    except ValueError as error:
        raise ValueError(
            f"malformed target {spec!r}; expected "
            "docker://CONTAINER?user=UID[:GID]&env=NAME=VALUE&exec=WORD&..."
        ) from error
    users = 0
    for key, value in pairs:
        name, equals, _ = value.partition("=")
        users += key == "user"
        if (
            set(value) & set("\n\r\0")
            or (key == "user" and (users > 1 or not _DOCKER_USER.match(value)))
            or (key == "env" and not (equals and _VARIABLE.match(name)))
            or (key == "exec" and not value)
            or key not in _DOCKER_OPTIONS
        ):
            raise ValueError(
                f"malformed target {spec!r}; {key}={value!r} is not a docker exec option"
            )
    return tuple(pairs)


def _exec_options(query: str, spec: str) -> tuple[tuple[str, str], ...]:
    """The options after the `?` of an `exec://` target, read.

    Raises:
      ValueError: For one that is not one of :data:`_EXEC_OPTIONS`, an empty `argv`, a
        `cache` or `mirrors` that is not absolute or holds what the far side's shell would
        expand (`$`, a backquote, a double quote or a backslash), a `quote` or `owned` that
        is not `1`, a `quote` before any `argv`, any but `argv` said twice, or any value that
        would be two lines or holds a NUL.
    """
    from urllib.parse import parse_qsl

    if not query:
        return ()
    try:
        pairs = parse_qsl(query, keep_blank_values=True, strict_parsing=True)
    except ValueError as error:
        raise ValueError(
            f"malformed target {spec!r}; expected "
            f"{EXEC}://NAME?argv=WORD&...&cache=DIR&mirrors=DIR&quote=1&owned=1"
        ) from error
    for at, (key, value) in enumerate(pairs):
        if key == "argv":
            fits = bool(value)
        elif key in ("cache", "mirrors"):
            fits = value.startswith("/") and not set(value) & set('$`"\\')
        elif key == "quote":
            fits = value == "1" and any(said == "argv" for said, _ in pairs[:at])
        else:
            fits = value == "1"
        again = key != "argv" and any(said == key for said, _ in pairs[:at])
        if set(value) & set("\n\r\0") or again or not fits or key not in _EXEC_OPTIONS:
            raise ValueError(
                f"malformed target {spec!r}; {key}={value!r} is not an exec option"
            )
    return tuple(pairs)


def _python_option(query: str, spec: str) -> str:
    """The Python a `slurm://` target names after its `?`, or "" for none.

    Raises:
      ValueError: For anything but one `python=PATH`, the path absolute or under `~/`.
    """
    from urllib.parse import parse_qsl

    if not query:
        return ""
    try:
        pairs = parse_qsl(query, strict_parsing=True)
    except ValueError:
        pairs = []
    if (
        len(pairs) != 1
        or pairs[0][0] != "python"
        or not pairs[0][1].startswith(("/", "~/"))
        or set(pairs[0][1]) & set('\n\r\0"')
    ):
        raise ValueError(
            f"malformed target {spec!r}; expected {SLURM}://JOBID[?python=PATH]"
        )
    return pairs[0][1]


def ssh_flags(options: Sequence[tuple[str, str]]) -> tuple[str, ...]:
    """What `ssh` is told for a target's options, in the order they were written.

    Args:
      options: `(KEYWORD, VALUE)` pairs, as :attr:`Target.options` holds them.

    Returns:
      `-F FILE` for the config file, and `-o KEYWORD=VALUE` for each of the rest -- the value
      in double quotes where it has a space in it, which ssh would otherwise read as two.
    """
    flags: list[str] = []
    for key, value in options:
        if key == "F":
            flags += ["-F", value]
        else:
            said = f'"{value}"' if any(one.isspace() for one in value) else value
            flags += ["-o", f"{key}={said}"]
    return tuple(flags)


@dataclass(frozen=True, slots=True)
class Road:
    """How a command is run on the machine a target names.

    The one thing the four bootstrapping targets differ in, and so the one thing written
    down per target rather than per caller. Given an argv it answers with the argv *this*
    machine runs to have it happen over there: nothing at all for a local target, an `ssh`
    carrying one quoted string for a host, a `docker exec` or a `container exec` carrying argv
    straight through for a container, and for an `exec://` target the words it names, carrying
    argv straight through or, where it says `quote=1`, as one quoted string.

    Attributes:
      target: The machine.
      prefix: What goes in front of a command to send it there.
      quotes: Whether the far side reads the line through a shell before running it, and so
        whether every word has to survive that reading.
    """

    target: Target
    prefix: tuple[str, ...]
    quotes: bool

    @classmethod
    def to(cls, target: Target) -> Road:
        """The road to one target.

        Args:
          target: Where the work lands.

        Returns:
          The road, for a target that is reached by starting something on it.

        Raises:
          ValueError: For a target that is not -- `tcp://` names an anchor somebody else
            started, and there is no command to run on the far side of it.
        """
        if target.scheme == "local":
            return cls(target, (), quotes=False)
        if target.scheme == EXEC:
            # Whatever the one who named it says reaches it, in the order said: with none,
            # a command is run here as it is.
            return cls(
                target,
                tuple(word for key, word in target.options if key == "argv"),
                quotes=("quote", "1") in target.options,
            )
        if target.scheme == "ssh":
            port = ("-p", str(target.port)) if target.port else ()
            # The target's own options first: ssh keeps the first value it is given for a
            # setting, so what somebody wrote for this host wins over what Humanize assumes.
            ssh_options = (*ssh_flags(target.options), *_SSH_OPTIONS)
            reuse = _reuse(target, (*ssh_options, *port))
            return cls(
                target,
                ("ssh", *ssh_options, *reuse, *port, target.host),
                quotes=True,
            )
        if target.scheme == "docker":
            # As the user the target names, with its variables, under its wrapper: every
            # command over there.
            flags: list[str] = []
            wrapper: list[str] = []
            for key, value in target.options:
                if key == "user":
                    flags += ["-u", value]
                elif key == "env":
                    flags += ["-e", value]
                else:
                    wrapper.append(value)
            return cls(
                target,
                (*target.endpoint.docker("exec", "-i", *flags, target.host), *wrapper),
                quotes=False,
            )
        if target.scheme == APPLE:
            return cls(
                target,
                ("container", "exec", "-i", target.host),
                quotes=False,
            )
        if target.scheme == SLURM:
            # A step of the job's own, sharing its allocation rather than waiting for a share
            # of it, on its one node: argv straight through, the bytes as they come, nothing of
            # this process's environment but whose it is, and none of its directory either --
            # which the node may not have.
            return cls(
                target,
                (
                    "srun",
                    f"--jobid={target.host}",
                    "--overlap",
                    "--nodes=1",
                    "--ntasks=1",
                    "--unbuffered",
                    "--quiet",
                    "--export=HOME,USER",
                    "--chdir=/",
                ),
                quotes=False,
            )
        raise ValueError(f"nothing is started on the far side of {target.describe()}")

    def line(self, argv: Sequence[str]) -> list[str]:
        """The argv this machine runs to have `argv` run over there.

        Args:
          argv: What to run on the target, as the target's own `execve` would take it.

        Returns:
          The local command. Every word of `argv` survives whatever reads it on the way,
          which is what makes a workspace path holding a space no different from one that
          does not.
        """
        if not self.quotes:
            return [*self.prefix, *argv]
        # One string for ssh, which hands it to the login shell there before anything runs.
        # Quoted whole, so that shell passes the words on rather than acting on them -- and
        # `exec` in front, so the shell becomes the command instead of waiting on it.
        return [*self.prefix, " ".join(["exec", *(shlex.quote(word) for word in argv)])]

    def run(
        self, argv: Sequence[str], feeding: bytes = b"", timeout: float | None = None
    ) -> subprocess.CompletedProcess[bytes]:
        """Runs one short command over there and waits for it.

        Args:
          argv: What to run.
          feeding: What to put on its input.
          timeout: How long to wait for it, in seconds, or None for as long as it takes.

        Returns:
          What it did, with both its streams captured.

        Raises:
          subprocess.TimeoutExpired: If it took longer than `timeout`.
        """
        return subprocess.run(
            self.line(argv),
            input=feeding,
            capture_output=True,
            check=False,
            timeout=timeout,
        )


def reused() -> bool:
    """Whether ssh connections are shared: the setting `ssh_reuse`, on unless it is `false`."""
    from hmz.coganchor import settings

    return settings.switch("ssh_reuse", otherwise=True)


def _ssh_config(flags: tuple[str, ...], login: str) -> bytes:
    return subprocess.run(
        ["ssh", "-G", *flags, "--", login],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        timeout=5,
        check=True,
    ).stdout


@lru_cache(maxsize=256)
def _configured_reuse(
    flags: tuple[str, ...],
    login: str,
    _path: str | None,
    _home: str | None,
    _minute: int,
) -> bool:
    """Cache valid dumps for at most a minute, scoped to the SSH invocation and environment."""
    values: dict[bytes, bytes] = {}
    for line in _ssh_config(flags, login).splitlines():
        fields = line.split(None, 1)
        if len(fields) == 2:  # noqa: PLR2004 -- keyword and value
            key, value = fields
            values[key.lower()] = value.strip().lower()
    if not values.get(b"hostname") or not values.get(b"controlmaster"):
        raise ValueError("incomplete ssh -G output")
    path = values.get(b"controlpath", b"")
    master = values[b"controlmaster"]
    return path not in (b"", b"none") or master not in (b"no", b"false")


def _reuse(target: Target, flags: tuple[str, ...]) -> tuple[str, ...]:
    if not reused() or any(
        key.lower() in ("controlpath", "controlmaster") for key, _ in target.options
    ):
        return ()
    with contextlib.suppress(OSError, subprocess.SubprocessError, ValueError):
        if _configured_reuse(
            flags,
            target.host,
            os.getenv("PATH"),
            os.getenv("HOME"),
            int(monotonic() // 60),
        ):
            return ()
    base = _private_reuse()
    if not target.options or not base:
        return base
    # Sessions with different keys, jump hosts or config files get different sockets.
    told = hashlib.sha256(repr(target.options).encode()).hexdigest()[:8]
    return (*base[:-1], f"{base[-1]}-{told}")


@cache
def _private_reuse() -> tuple[str, ...]:
    """The private socket directory, checked once per process for ownership and room."""
    name = f"hmz-ssh-{os.getuid()}"
    under = sockets(len(f"/{name}/") + _CONTROL, os.environ.get("XDG_RUNTIME_DIR", ""))
    control = os.path.join(under, name)
    with contextlib.suppress(OSError):
        os.mkdir(control, mode=0o700)
    try:
        found = os.lstat(control)
    except OSError:
        return ()
    # A directory under /tmp may have been created by someone else.
    if (
        stat.S_ISDIR(found.st_mode)
        and found.st_uid == os.getuid()
        and not found.st_mode & 0o077
    ):
        return (*_SSH_REUSE, "-o", f"ControlPath={control}/%C")
    return ()
