"""Humanize's own ssh driver: a host reached over ssh, which nothing here brings up.

A runtime of it is a host and everything `ssh` is to be told to reach it -- the login, the
port, the key, the jump host, any other option, or an alias of an ssh config that says all of
that instead -- kept under `machines.ssh.<name>` as it always was. Opening one brings nothing
up: the host is there already, so the sandbox answered is the coganchor target that reaches it,
`ssh://[user@]host[:port][?KEYWORD=VALUE&...]`, and is never taken down (`managed` False).
Everything done there is coganchor's, over an ssh connection its commands share
(`ControlMaster`), and so is finding that it is out of reach.

A host nobody saved is written in brackets, `-e box=ssh@[me@gpu-box:2222]/srv/x`, as the
package's `[driver] address` says it may be: :meth:`SSHDriver.address` reads it as the
runtime it would be saved as. The hosts of an ssh config are what :meth:`SSHDriver.discover`
finds, each as importing it would save it -- by its alias, which `ssh` goes on resolving
through that config. :meth:`SSHDriver.check` asks the host what a run asks it on the way in:
where home is, its CPUs, memory and GPUs, over the same connection, with nobody to type a
password.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import re
from pathlib import Path

from pydantic import Field, field_validator, model_validator

from hmz.envdrivers import (
    Check,
    Config,
    EnvUnavailable,
    OpenRequest,
    Resources,
    Sandbox,
    hints,
)
from hmz.envdrivers._shared.host import machines
from hmz.envdrivers._shared.ssh import spelled

from .line import over_there

__all__ = ["SSHConfig", "SSHDriver"]

#: A host, a login or an ssh config alias: a word `ssh` takes as one, never read as an option.
_WORD = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._%+-]*\Z")

#: A jump host, which may be several, as `ProxyJump` takes them.
_JUMP = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._%+@:,\[\]-]*\Z")

#: What an env driver may be called, before the `:` of a runtime fallen back to.
_ENV_DRIVER_ID = re.compile(r"[a-z][a-z0-9-]*\Z")

#: An ssh_config keyword, as `-o` takes one.
_KEYWORD = re.compile(r"[A-Za-z][A-Za-z0-9]*\Z")

#: The options a runtime has a field for, which are set there rather than as options.
_FIELDS = {
    "hostname": "host",
    "user": "user",
    "port": "port",
    "identityfile": "identity_file",
    "proxyjump": "proxy_jump",
}

#: The largest port there is.
_PORT_MAX = 65535

#: What `-e ssh@[...]` may hold, as `[driver] address` in this package's `hmz.toml` says.
_ADDRESS = re.compile(
    r"(?:(?P<user>[A-Za-z0-9_][A-Za-z0-9._%+-]*)@)?"
    r"(?P<host>[A-Za-z0-9_][A-Za-z0-9._-]*)(?::(?P<port>[0-9]{1,5}))?"
)

#: How long a host is given to answer a check.
_CHECKING = 30.0

#: What a host is asked when it is checked, in POSIX sh, as `key=value` lines: its home, its
#: CPUs, its memory, `CUDA_VISIBLE_DEVICES` if it is set, and its GPUs as `nvidia-smi` lists
#: them -- what a run asks it on the way in.
_PROBE = r"""
printf 'home=%s\n' "$HOME"
printf 'cpus=%s\n' "$(nproc 2>/dev/null || getconf _NPROCESSORS_ONLN 2>/dev/null \
  || sysctl -n hw.ncpu 2>/dev/null)"
if [ -r /proc/meminfo ]; then
  printf 'memkb=%s\n' "$(sed -n 's/^MemTotal: *\([0-9]*\) kB$/\1/p' /proc/meminfo)"
else
  printf 'memory=%s\n' "$(sysctl -n hw.memsize 2>/dev/null)"
fi
[ -z "${CUDA_VISIBLE_DEVICES+set}" ] || printf 'cuda=%s\n' "$CUDA_VISIBLE_DEVICES"
if command -v nvidia-smi >/dev/null 2>&1; then
  nvidia-smi --query-gpu=index,uuid,memory.total --format=csv,noheader,nounits \
    2>/dev/null | sed 's/^/gpu=/'
fi
exit 0
"""


def _text(value: str, what: str) -> str:
    """A value that is one line of text holding no double quote, or ValueError.

    Not a quote because ssh reads its options' quoting with them, and there is no way to
    tell it one that is part of a value.
    """
    if set(value) & set('\n\r\0"'):
        raise ValueError(f"{what} {value!r} cannot contain newlines or quotes")
    return value


class SSHConfig(Config):
    """A host reached over ssh, and everything `ssh` is to be told to reach it.

    Every field that is set is passed to `ssh`, on top of whatever the user's own config says
    for that destination -- and before it, so that what is written here wins.

    Attributes:
      host: The machine: a host name or an address. With an alias as well, what the alias is
        pointed at instead of the machine the config names (`HostName`).
      user: Who to log in as, or "" for whoever the config or this machine says.
      port: The port to dial, or 0 for the config's or 22.
      identity_file: The key to log in with (`IdentityFile`), by path; its contents are never
        read here.
      proxy_jump: The host or hosts it is reached through (`ProxyJump`).
      options: Anything else, as `-o KEYWORD=VALUE`.
      alias: The `Host` of an ssh config it was imported as, which `ssh` then resolves through
        that config -- so the config goes on being what it says.
      config: The ssh config file it was imported from, where that is not the user's own:
        `ssh` is told to read it instead (`-F`).
      workdir: Where an `-e` naming it with no workdir works.
      fallback: The runtimes an environment an `-e` puts here moves to, in order, where this
        one cannot hold it -- each `<driver>:<name>`, as `ssh:gpu2` or `docker:box`.
      path: Extra directories put ahead of the host's resolved `PATH` when locating and
        running native CLIs, in order; each absolute or `~`/`~/...` without `:`.
      made: How it was made: `typed` in, or `imported` off an ssh config.
    """

    host: str = Field(default="", json_schema_extra=hints(label="Host", order=0))
    user: str = Field(default="", json_schema_extra=hints(label="User", order=1))
    port: int = Field(default=0, json_schema_extra=hints(label="Port", order=2))
    identity_file: str = Field(
        default="", json_schema_extra=hints(label="Identity file", order=3, file=True)
    )
    proxy_jump: str = Field(
        default="", json_schema_extra=hints(label="Jump host", order=4)
    )
    options: dict[str, str] = Field(
        default_factory=dict[str, str],
        json_schema_extra=hints(label="Options", order=5),
    )
    alias: str = Field(
        default="", json_schema_extra=hints(label="Alias", order=6, advanced=True)
    )
    config: str = Field(
        default="",
        json_schema_extra=hints(label="SSH config", order=7, file=True, advanced=True),
    )
    workdir: str = Field(default="", json_schema_extra=hints(label="Workdir", order=8))
    fallback: tuple[str, ...] = Field(
        default=(), json_schema_extra=hints(label="Falls back to", order=9)
    )
    path: tuple[str, ...] = Field(
        default=(), json_schema_extra=hints(label="PATH", order=10, advanced=True)
    )
    made: str = Field(default=machines.TYPED, json_schema_extra={"readOnly": True})

    @field_validator("host", "alias", "user")
    @classmethod
    def _word(cls, value: str) -> str:
        if value and not _WORD.match(value):
            raise ValueError(f"invalid ssh word {value!r}")
        return value

    @field_validator("port")
    @classmethod
    def _port(cls, value: int) -> int:
        if not 0 <= value <= _PORT_MAX:
            raise ValueError(f"invalid port {value}")
        return value

    @field_validator("proxy_jump")
    @classmethod
    def _jump(cls, value: str) -> str:
        if value and not _JUMP.match(value):
            raise ValueError(f"invalid jump host {value!r}")
        return value

    @field_validator("identity_file")
    @classmethod
    def _identity(cls, value: str) -> str:
        return _text(value, "the identity file")

    @field_validator("config")
    @classmethod
    def _config(cls, value: str) -> str:
        return _text(value, "the config file")

    @field_validator("workdir")
    @classmethod
    def _workdir(cls, value: str) -> str:
        _text(value, "the workdir")
        if value and value != "~" and not value.startswith(("/", "~/")):
            raise ValueError(f"the workdir {value!r} must be absolute or under ~/")
        return value

    @field_validator("path")
    @classmethod
    def _path(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        for entry in value:
            _text(entry, "the path")
            if ":" in entry or (entry != "~" and not entry.startswith(("/", "~/"))):
                raise ValueError(
                    f"the path {entry!r} must be absolute or under ~/ without a colon"
                )
        return value

    @field_validator("made")
    @classmethod
    def _made(cls, value: str) -> str:
        if value not in (machines.TYPED, machines.IMPORTED):
            raise ValueError(
                f"made must be {machines.TYPED} or {machines.IMPORTED}, not {value!r}"
            )
        return value

    @field_validator("options")
    @classmethod
    def _options(cls, value: dict[str, str]) -> dict[str, str]:
        for key, said in value.items():
            if not _KEYWORD.match(key) or key == "F":
                raise ValueError(f"invalid ssh option {key!r}")
            if key.lower() in _FIELDS:
                raise ValueError(
                    f"{key} must be set with {_FIELDS[key.lower()]}, not as an option"
                )
            if not said:
                raise ValueError(f"option {key} cannot be empty")
            _text(said, f"the option {key}")
        return value

    @model_validator(mode="after")
    def _whole(self) -> SSHConfig:
        if self.name and not machines.NAMED.match(self.name):
            raise ValueError(
                f"invalid runtime name {self.name!r}: must start with a letter or digit "
                "and contain only letters, digits, dots, dashes, and underscores"
            )
        if not self.host and not self.alias:
            raise ValueError("an ssh host requires a hostname or an alias")
        seen: set[str] = set()
        for one in self.fallback:
            kind, colon, called = one.partition(":")
            if (
                not colon
                or not _ENV_DRIVER_ID.match(kind)
                or not machines.NAMED.match(called)
            ):
                raise ValueError(
                    f"fallback {one!r} must be <driver>:<name>, the driver an env "
                    "driver's id"
                )
            if kind == "local":
                raise ValueError(
                    f"fallback {one!r} names local, which has no runtimes: the machine "
                    "hmz runs on is never fallen back to"
                )
            if (kind, called) == ("ssh", self.name):
                raise ValueError("a runtime cannot fall back to itself")
            if one in seen:
                raise ValueError(f"fallback {one} is named twice")
            seen.add(one)
        return self

    def destination(self) -> str:
        """What `ssh` is given to connect to: the alias where there is one, else the host."""
        return self.alias or self.host

    def login(self) -> str:
        """The destination with the user in front, as `ssh` and a URL both take it."""
        return f"{self.user}@{self.destination()}" if self.user else self.destination()

    def settings(self) -> tuple[tuple[str, str], ...]:
        """Everything `ssh` is told besides the login, the port and the destination.

        Returns:
          `(KEYWORD, VALUE)` pairs as a coganchor target holds them: the config file as `F`,
          then the fields that are options, then the options.

        Raises:
          ValueError: For a config file under a home there is no longer any of.
        """
        said: list[tuple[str, str]] = []
        if self.config:
            said.append(("F", machines.expanded(self.config, "the config file")))
        if self.alias and self.host:
            said.append(("HostName", self.host))
        if self.identity_file:
            said.append(("IdentityFile", self.identity_file))
        if self.proxy_jump:
            said.append(("ProxyJump", self.proxy_jump))
        said.extend(self.options.items())
        return tuple(said)

    def reaching(self) -> tuple[tuple[str, str], ...]:
        """:meth:`settings`, for a run that is to reach it now.

        Raises:
          EnvUnavailable: For a config file under a home there is no longer any of.
        """
        try:
            return self.settings()
        except ValueError as why:
            raise EnvUnavailable(
                f"the ssh host {self.name or self.login()}: {why}"
            ) from None

    def target(self) -> str:
        """The coganchor target that reaches it: `ssh://[user@]dest[:port][?K=V&...]`.

        Raises:
          EnvUnavailable: For a config file under a home there is no longer any of.
        """
        port = f":{self.port}" if self.port else ""
        return f"ssh://{self.login()}{port}{spelled(self.reaching())}"


def _facts(said: str) -> Resources:
    """What the probe printed, as what the host has.

    Raises:
      ValueError: If it printed no home, which is no answer from a shell.
    """
    held: dict[str, str] = {}
    gpus: list[tuple[str, str, int]] = []
    for line in said.splitlines():
        key, eq, value = line.partition("=")
        if not eq:
            continue
        if key == "gpu":
            fields = [one.strip() for one in value.split(",")]
            if len(fields) >= 3 and fields[0].isdigit():  # noqa: PLR2004 -- index, uuid, MiB
                mib = int(fields[2]) if fields[2].isdigit() else 0
                gpus.append((fields[0], fields[1], mib * 1024 * 1024))
        else:
            held.setdefault(key, value.strip())
    if not held.get("home"):
        raise ValueError(f"the host said nothing of its home: {said.strip()[:200]!r}")
    visible = held.get("cuda")
    if visible is not None:
        chosen: list[tuple[str, str, int]] = []
        for token in (one.strip() for one in visible.split(",")):
            found = [
                gpu
                for gpu in gpus
                if gpu[0] == token
                or (token.startswith("GPU-") and gpu[1].startswith(token))
            ]
            if not token or not found:
                break
            if found[0] not in chosen:
                chosen.append(found[0])
        gpus = chosen
    cpus = held.get("cpus", "")
    memory = (
        int(held["memkb"]) * 1024
        if held.get("memkb", "").isdigit()
        else int(held["memory"])
        if held.get("memory", "").isdigit()
        else 0
    )
    return Resources(
        cpu_count=int(cpus) if cpus.isdigit() else 0,
        memory=memory,
        gpu_count=len(gpus),
        gpu_memory=min((one[2] for one in gpus), default=0),
    )


def _home(said: str) -> str:
    """Where the probe said home is."""
    for line in said.splitlines():
        if line.startswith("home="):
            return line.removeprefix("home=").strip()
    return ""


def _last(said: str, status: int) -> str:
    """The last thing a command said, or its status where it said nothing."""
    lines = [line for line in said.strip().splitlines() if line.strip()]
    return lines[-1].strip() if lines else f"exit status {status}"


def _imported_as(alias: str) -> str:
    """What a host of an ssh config is saved as once imported: its `Host`, made a name.

    Anything a runtime name cannot hold is made a dash, and what it may not start with is
    left off; "" for an alias with nothing of a name in it.
    """
    return re.sub(r"[^A-Za-z0-9._-]", "-", alias).lstrip("._-")


def _offered(source: str) -> list[SSHConfig]:
    """The hosts of an ssh config as :meth:`SSHDriver.discover` offers them, read here."""
    from . import sshconfig

    config = machines.expanded(source, "the config") if source else None
    where = str(Path(config).resolve()) if config is not None else ""
    own = bool(where) and where != str(sshconfig.default().resolve())
    found: list[SSHConfig] = []
    for alias in sshconfig.aliases(config):
        with contextlib.suppress(ValueError):  # pydantic's, for what cannot be one
            found.append(
                SSHConfig(
                    name=_imported_as(alias),
                    alias=alias,
                    config=where if own else "",
                    made=machines.IMPORTED,
                )
            )
    return found


class SSHDriver:
    """Hosts reached over ssh: opened as they are, never brought up or taken down."""

    config = SSHConfig

    async def open(self, config: SSHConfig, req: OpenRequest) -> Sandbox:
        """The host the runtime names, as the coganchor target that reaches it.

        Raises:
          EnvUnavailable: For a runtime naming an ssh config under a home that is gone.
        """
        return Sandbox(
            handle=config.name or config.login(),
            target=config.target(),
            workdir=req.workdir,
            managed=False,
            path=config.path,
        )

    async def close(self, sandbox: Sandbox) -> None:
        """Nothing: the host was there before it was opened, and is left so."""
        del sandbox

    async def check(self, config: SSHConfig) -> Check:
        """Asks the host what a run asks it on the way in, with nobody to type a password.

        Works the ssh line out in a worker thread because it can run a configuration probe.
        Runs `ssh` in its own session and disables askpass so authentication and host key
        prompts fail immediately.
        """
        try:
            argv = await asyncio.to_thread(
                over_there,
                config.login(),
                config.port,
                config.reaching(),
                ["/bin/sh", "-c", _PROBE],
            )
        except EnvUnavailable as why:
            return Check(ok=False, message=str(why))
        try:
            process = await asyncio.create_subprocess_exec(
                *argv,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                start_new_session=True,
                env={**os.environ, "SSH_ASKPASS_REQUIRE": "never"},
            )
        except OSError as why:
            return Check(ok=False, message=str(why))
        try:
            out, err = await asyncio.wait_for(process.communicate(), _CHECKING)
        except TimeoutError:
            with contextlib.suppress(ProcessLookupError):
                process.kill()
            await process.wait()
            return Check(ok=False, message=f"it did not answer within {_CHECKING:g}s")
        except asyncio.CancelledError:
            with contextlib.suppress(ProcessLookupError):
                process.kill()
            raise
        status = process.returncode or 0
        if status:
            return Check(
                ok=False, message=_last(err.decode("utf-8", "replace"), status)
            )
        said = out.decode("utf-8", "replace")
        try:
            resources = _facts(said)
        except ValueError as why:
            return Check(ok=False, message=str(why))
        home = _home(said)
        return Check(
            ok=True,
            message=f"home: {home}",
            resources=resources,
            details={"home": home},
        )

    async def discover(self, source: str = "") -> list[SSHConfig]:
        """Every host an ssh config names, each as importing it saves it.

        Called after its `Host`, with anything no runtime name may hold made a dash, and
        holding the alias rather than what it resolves to: `ssh` goes on reading the config
        for it. A host whose alias leaves nothing of a name is offered under none; one no
        runtime could hold is left out.

        Args:
          source: The ssh config file, or "" for the user's own.

        Raises:
          ValueError: For a config file under a home there is none of.
        """
        return await asyncio.to_thread(_offered, source)

    async def address(self, address: str) -> SSHConfig:
        """A host nobody saved, `[user@]host[:port]` or an alias of the user's ssh config.

        Raises:
          EnvUnavailable: If that is not one.
        """
        said = _ADDRESS.fullmatch(address)
        if said is None:
            raise EnvUnavailable(
                f"{address!r} is not an ssh host, as [user@]host[:port]"
            )
        try:
            return SSHConfig(
                host=said["host"],
                user=said["user"] or "",
                port=int(said["port"] or 0),
            )
        except ValueError as why:
            raise EnvUnavailable(f"{address!r} is not an ssh host: {why}") from None
