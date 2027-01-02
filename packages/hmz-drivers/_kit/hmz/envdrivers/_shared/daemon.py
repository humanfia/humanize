"""A docker daemon, as the drivers whose machines are containers of one reach it.

Where one is and how `docker` is pointed at it (:class:`Endpoint`), what a saved machine adds
to that (:func:`daemon_of`), what it says of itself (:func:`info`), and what is asked of it
before a container is given a directory of its host (:func:`whose`, :func:`bound`).
"""

from __future__ import annotations

import contextlib
import csv
import errno
import hashlib
import io
import json
import os
import re
import secrets
import shlex
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast
from urllib.parse import quote, urlencode

from hmz.envdrivers.sharing import OWNER

from . import asking, ssh
from .host import machines, places, settings

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

__all__ = [
    "MAKING",
    "REMOVING",
    "Endpoint",
    "bound",
    "daemon_of",
    "info",
    "node_of",
    "only_went",
    "target",
    "whose",
]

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

#: What docker says of a thing it has not got; but not of its own socket, or a host's name.
_WENT = re.compile(r"no such (?!file or directory|host\b)", re.IGNORECASE)

#: An ssh_config keyword, as `-o` takes one.
_KEYWORD = re.compile(r"[A-Za-z][A-Za-z0-9]*\Z")

#: Asking a container whose the directory it was given is, in its shell, the image holding no
#: more than that: the owner and group of `ls -n`'s long line, the third and fourth of its
#: fields.
_OWNER = 'set -f; said=$(ls -nd -- "$1") && set -- $said && echo "$3 $4"'

#: And what :data:`_OWNER` answers with.
_OWNED = re.compile(r"(\d+) (\d+)\s*\Z")

#: How long taking down a container that did not answer in time is given: the asking has
#: already waited as long as it was allowed to.
REMOVING = 10.0

#: How long a daemon is given to make a container and start it, which takes pulling its image
#: first where the daemon has not got it, and a registry saying which image that is: as long
#: as a swarm's task is given to come up.
MAKING = 600.0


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
        the host, as `(KEYWORD, VALUE)` pairs. Docker dials with the `ssh` on `PATH`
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
            host = authority.rpartition("@")[2]
            if (
                host
                and not set("/#") & set(authority)
                and _is_word(host)
                and _is_word(authority)
            ):
                try:
                    options = ssh.asked(query, spec)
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
        return self.host + ssh.spelled(self.options) or "local"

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
                said += [flag, str(Path(self.certs) / f"{pem}.pem")]
        unset = [word for name in _DOCKER_AMBIENT for word in ("-u", name)]
        if self.options:
            shim = _ssh_shim(self.options)
            unset.append(f"PATH={shim}{os.pathsep}{os.environ.get('PATH', os.defpath)}")
        return ["env", *unset, "docker", *said, *argv]


def _is_word(said: str) -> bool:
    """Whether what is handed it as one word reads it as a name, and never as an option."""
    return not said.startswith("-") and not any(
        one.isspace() or one == "\0" for one in said
    )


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
      options: `(KEYWORD, VALUE)` pairs.

    Returns:
      The directory, for the front of `PATH`.

    Raises:
      OSError: If it cannot be written.
    """
    flags = " ".join(shlex.quote(flag) for flag in ssh.flags(options))
    at = (
        places.machine()
        / "docker-ssh"
        / hashlib.sha256(flags.encode()).hexdigest()[:16]
    )
    if str(at) in _SHIMS and _touched(at / "ssh"):
        return str(at)
    script = (
        "#!/bin/sh\n"
        "# The ssh docker dials its daemon's host through, told what the endpoint says.\n"
        f"PATH=${{PATH#{shlex.quote(str(at) + os.pathsep)}}}\n"
        f'exec ssh {flags} "$@"\n'
    )
    shim = at / "ssh"
    if _read(shim) == script.strip():
        _SHIMS.add(str(at))
        return str(at)
    at.mkdir(mode=0o700, parents=True, exist_ok=True)
    handle, staged = tempfile.mkstemp(dir=at, prefix=".ssh.", suffix=".new")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as writing:
            writing.write(script)
        Path(staged).chmod(0o700)
        Path(staged).replace(shim)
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


def target(
    container: str, daemon: Endpoint, options: Sequence[tuple[str, str]] = ()
) -> str:
    """How coganchor reaches a container: `docker://NAME[?KEY=VALUE&...][@ENDPOINT]`.

    Args:
      container: Its name or its id.
      daemon: The daemon holding it, which is left out for docker's default here.
      options: What every command in it is run as, with and under, as `(KEY, VALUE)` pairs:
        `user` once, `env` for each variable and `exec` for each word of the wrapper.
    """
    said = f"docker://{container}"
    if options:
        # An `@` quoted, so that the container's part still ends at the first one.
        said += "?" + urlencode(options, quote_via=quote, safe="/~:,=")
    return said if daemon == Endpoint() else f"{said}@{daemon}"


# ---------------------------------------------------------------------- as a machine spells one


def node_of(via: str) -> str:
    """The daemon endpoint a swarm node is reached by, as a machine spells one.

    Args:
      via: As a swarm machine's `nodes` holds it: a saved ssh machine's name, or an ssh
        destination `[user@]host[:port]`.

    Returns:
      `ssh:<name>` for a saved ssh machine that is there, else `ssh://<destination>` --
      which :func:`daemon_of` reads.

    Raises:
      ValueError: For one that is neither.
    """
    if _saved(via) is not None:
        return f"ssh:{via}"
    if not machines.destination(via):
        raise ValueError(f"{via!r} is neither a saved ssh host nor [user@]host[:port]")
    return f"ssh://{via}"


def daemon_of(endpoint: str, tls_dir: str = "") -> Endpoint:
    """The daemon an endpoint names, as a machine spells it, for `docker` to be pointed at.

    What a machine adds to :class:`Endpoint`, which is the one place an endpoint becomes a
    command line: its certificates beside it rather than in it, and `ssh:<name>` for the saved
    ssh machine a daemon's host is reached as -- dialled with everything that machine says.

    Args:
      endpoint: As a docker machine's `endpoint` spells it.
      tls_dir: For `tcp://`, the directory of its certificates, or "" for none.

    Returns:
      The daemon.

    Raises:
      ValueError: For an endpoint that is none of them, `ssh:<name>` naming no saved
        ssh machine, or certificates under a home there is none of.
    """
    machines.docker_endpoint(endpoint)
    if not endpoint.startswith("ssh:") or endpoint.startswith("ssh://"):
        certs = (
            f"?tls={Path(machines.expanded(tls_dir, 'the TLS directory')).absolute()}"
            if tls_dir
            else ""
        )
        return Endpoint.parse(endpoint + certs)
    name = endpoint[len("ssh:") :]
    found = _saved(name)
    if found is None:
        raise ValueError(f"{endpoint}: ssh host {name!r} not found")
    login, port, options = _dialled(name, found)
    return Endpoint(host=f"ssh://{login}{f':{port}' if port else ''}", options=options)


def _saved(name: str) -> dict[str, Any] | None:
    """The settings of the ssh machine saved under a name, or None -- for no name of one too."""
    if not machines.NAMED.match(name):
        return None
    return settings.machines_in().get(machines.SSH, {}).get(name)


def _dialled(
    name: str, said: Mapping[str, Any]
) -> tuple[str, int, tuple[tuple[str, str], ...]]:
    """How `ssh` reaches a saved ssh machine, as its config says: the login, port, options.

    Read off the config as the ssh driver keeps it -- `host`, `user`, `port`,
    `identity_file`, `proxy_jump`, `options`, `alias`, `config` -- since a docker daemon's or
    a swarm node's host is reached as that machine says, and the driver checked it so when it
    was written.

    Returns:
      `[user@]destination`, the port or 0, and `(KEYWORD, VALUE)` pairs: the config file as `F`,
      then the fields that are options, then the options.

    Raises:
      ValueError: For a config file under a home there is no longer any of.
    """

    def text(key: str) -> str:
        value = said.get(key)
        return value if isinstance(value, str) else ""

    host, alias, user = text("host"), text("alias"), text("user")
    destination = alias or host
    port = said.get("port")
    options: list[tuple[str, str]] = []
    if config := text("config"):
        options.append(("F", machines.expanded(config, "the config file")))
    if alias and host:
        options.append(("HostName", host))
    if identity := text("identity_file"):
        options.append(("IdentityFile", identity))
    if jump := text("proxy_jump"):
        options.append(("ProxyJump", jump))
    more = said.get("options")
    if isinstance(more, dict):
        for key, value in cast("dict[Any, Any]", more).items():
            if not _KEYWORD.match(str(key)) or set(str(value)) & set("\n\r\0"):
                raise ValueError(f"ssh host {name!r}: invalid option {key!r}")
            options.append((str(key), str(value)))
    login = f"{user}@{destination}" if user else destination
    port = port if isinstance(port, int) and not isinstance(port, bool) else 0
    # What `ssh` would read as a flag is no destination: refused as the ssh driver refuses it.
    machines.docker_endpoint(f"ssh://{login}{f':{port}' if port else ''}")
    return login, port, tuple(options)


# ------------------------------------------------------------------------ what is asked of it


def only_went(said: str) -> bool:
    """Whether an `inspect` that failed says only that some of what it was asked of has gone.

    What went between two questions is named as missing while the rest is answered for.
    Anything else, or nothing said, is a daemon that was not asked, which is not the same as
    one with nothing on it.

    Args:
      said: What it said on its stderr.
    """
    lines = [line for line in said.splitlines() if line.strip()]
    return bool(lines) and all(_WENT.search(line) for line in lines)


def info(endpoint: str = "local", seconds: float | None = None) -> dict[str, Any]:
    """What a daemon says of itself, as `docker info` says it.

    Args:
      endpoint: The daemon to ask, as :meth:`Endpoint.parse` reads one.
      seconds: How long it may take, or None for as long as the daemon does.

    Returns:
      Everything it said.

    Raises:
      ValueError: If the endpoint cannot be read.
      OSError: If there is no `docker` here, the daemon could not be asked or did not answer
        in time, or it said it could not answer -- in its own words.
    """
    where = Endpoint.parse(endpoint)
    said = asking.run(where.docker("info", "--format", "{{json .}}"), seconds)
    told: object = None
    with contextlib.suppress(ValueError):
        told = json.loads(said.stdout) if said.stdout.strip() else None
    held = cast("dict[str, Any]", told) if isinstance(told, dict) else {}
    errors = [str(one) for one in cast("list[Any]", held.get("ServerErrors") or [])]
    if said.returncode or errors or not held.get("ServerVersion"):
        why = "; ".join(errors) or said.stderr.strip() or f"exit {said.returncode}"
        raise OSError(f"could not ask {where} what it has: {why}")
    return held


def whose(
    endpoint: Endpoint,
    image: str,
    workspace: str,
    told: Callable[[], Mapping[str, Any]],
) -> str:
    """Who a container given a workspace runs as: whoever owns it, as `uid:gid`.

    What a container's `start` asks before it is run, and a swarm's service before it is
    created -- the same question, of the daemon each is pointed at.

    Args:
      endpoint: The daemon.
      image: What a container asking it is started from, where one has to.
      workspace: The directory, as the daemon's host names it.
      told: What the daemon says of itself, asked only where it is this machine's.

    Raises:
      FileNotFoundError: If the daemon's host has no such directory.
      RuntimeError: If no container of the image could be asked.
      TimeoutError: If the daemon did not answer within 600 seconds, its image to pull
        among it -- when the container, named for this asking alone, is taken down rather
        than left behind made and never run.
    """
    if endpoint.here:
        security = cast("list[str]", told().get("SecurityOptions") or [])
        if any("name=rootless" in one for one in security):
            return "0:0"
        return f"{os.getuid()}:{os.getgid()}"
    name = f"{OWNER}-whose-{secrets.token_hex(4)}"
    removing = endpoint.docker("rm", "--force", name)
    try:
        asked = asking.run(
            endpoint.docker(
                "run",
                "--rm",
                "--name",
                name,
                "--label",
                f"{OWNER}={os.getuid()}",
                "--network",
                "none",
                "--mount",
                bound(workspace),
                "--",
                image,
                "/bin/sh",
                "-c",
                _OWNER,
                "humanize",
                workspace,
            ),
            MAKING,
            undoing=removing,
        )
    except TimeoutError:
        asking.removed(removing, REMOVING)
        raise
    # The last line, since an image's entrypoint may have said something first.
    owner = _OWNED.search(asked.stdout)
    if asked.returncode == 0 and owner is not None:
        return f"{owner[1]}:{owner[2]}"
    why = asked.stderr.strip()
    if "bind source path does not exist" in why:
        raise FileNotFoundError(
            errno.ENOENT,
            f"no directory to give the container on {endpoint}",
            workspace,
        )
    raise RuntimeError(
        f"could not start a container of {image} on {endpoint}: "
        f"{why or asked.stdout.strip()}"
    )


def bound(workspace: str) -> str:
    """The `--mount` giving a container the workspace at the path it already has.

    Written as the CSV row docker reads it as, so a path holding a comma or a quote is one
    field rather than several.
    """
    row = io.StringIO()
    csv.writer(row, lineterminator="").writerow(
        ["type=bind", f"source={workspace}", f"target={workspace}"]
    )
    return row.getvalue()
