"""Humanize's docker driver: a container of its own per environment, on a docker daemon.

One container per environment a run is given: brought up from the image the role declares --
else the runtime's, else :data:`IMAGE` -- on the daemon a docker runtime names, holding the
workdir at the path it has on the daemon's host, and given exactly the CPUs, memory and GPUs
the role declares as hard limits. Everything derived from that environment -- a subdirectory, a
worktree, a temporary copy, a scratch directory -- is inside the same container; what is not
under the workdir is the container's own, and goes with it.

It is reached over coganchor's road, as `docker://NAME@ENDPOINT`: the controller puts an anchor
in the container and starts it with `docker exec`, which is all an image needs besides
`/bin/sh` -- no sshd, and no Python -- and an agent working there is anchored to the same
container, supervised on this machine in a mirror of the workdir of its own
(:attr:`~hmz.envdrivers.Sandbox.mirrored`), with every command it runs landing in there.

What a runtime may hand out is shared between every run on this machine by a lock on the
runtime (:mod:`hmz.envdrivers.sharing`): what its running containers already hold is read off
their labels, what the role asks is checked against what is left, and the container that takes
it is running -- labelled with what it took -- before the next run is let ask. A run that died
without taking its containers down leaves them labelled with its host and its process -- the
one that had this driver's started -- and the next run to ask the runtime takes down any whose
process is gone (:meth:`DockerDriver.sweep`, and again before it counts what is held). A daemon
that stops answering is given up on rather than waited for, as a daemon that cannot be
reached; a container it goes on to make after all is looked for by its name, and taken down
where it is this process's.

Or a container already running, where the runtime names one: every environment put there works
in it, as whatever user, with whatever variables and under whatever wrapper the runtime says.
Nothing of the above is done to it -- it is not started, held against what the runtime may hand
out, labelled, taken down or stopped -- and what an environment was given is what the
container says it has. Each environment keeps its mirrors apart from every other one's, and
closing it removes those alone.

The lock files, the labels and the containers' names are those Humanize gave containers before
this was a package of its own, so that a container an older Humanize left is still told apart,
counted and swept.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import math
import os
import re
import secrets
import shutil
import subprocess
import time
from dataclasses import replace
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any, Literal, cast

from pydantic import Field, JsonValue, field_validator, model_validator

from hmz.envdrivers import (
    Check,
    Config,
    EnvConnectionError,
    EnvUnavailable,
    OpenRequest,
    Resources,
    Sandbox,
    hints,
    sharing,
)
from hmz.envdrivers._shared.leaving import LeftUpError, Names, taken_down
from hmz.envdrivers._shared.owner import owner
from hmz.envdrivers._shared.threads import over, to_its_end

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from hmz.coganchor.machines import Docker
    from hmz.coganchor.transport import Endpoint

__all__ = [
    "DRIVER",
    "IMAGE",
    "LOCAL",
    "TRACING",
    "DockerConfig",
    "DockerDriver",
    "has_of",
]

_log = logging.getLogger(__name__)

#: The driver's id, which its lock files are named by.
DRIVER = "docker"

#: What a container is started from where neither the role nor the runtime says: small, and
#: holding the `/bin/sh` the anchor needs.
IMAGE = "python:3.12-slim"

#: What docker's default here is called where a name is wanted -- in a lock file, a label, a
#: container's name -- since no runtime is written down under it.
LOCAL = "local"

#: What a container a harness runs in is started with besides what its runtime says. The
#: supervisor there borrows each command's descriptors from the agent with `pidfd_getfd`,
#: which docker's default seccomp profile refuses a container not given `CAP_SYS_PTRACE`.
#: One opened again through `/proc` stands in for a pipe or a tty, but not for a socket --
#: which is what opencode and Claude Code hand theirs -- and a command whose output could
#: not be borrowed runs and says nothing. Within the container and nowhere else: its
#: processes are the harness's own.
TRACING = ("--cap-add", "SYS_PTRACE")

#: How long a daemon is given to answer each question asked of it while its runtime is held
#: against every other run: one that has stopped answering must not hold them all.
_ASKING = 60.0

#: How long a runtime is given to answer, all told, when it is checked.
_CHECKING = 30.0

#: Marks a container that only asks which GPUs answer: none of those the runtime hands out.
_PROBE = "humanize.probe"

#: A container as docker names one, by its name or its id.
_CONTAINER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*\Z")

#: What a daemon says of a container it has not got.
_MISSING = re.compile(r"no such (container|object)", re.IGNORECASE)

#: Who a command in a container runs as: the numeric `UID[:GID]` docker's `-u` takes.
_EXEC_USER = re.compile(r"[0-9]+(?::[0-9]+)?\Z")

#: What a variable a command in a container is given may be called.
_VARIABLE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")

#: An OCI runtime's name: a word, never read as an option.
_WORD = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._%+-]*\Z")

#: What a container's name may start with in place of Humanize's own: one word of letters,
#: digits, dashes and underscores, from a letter or a digit to a letter or a digit.
_PREFIX = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9_-]*[A-Za-z0-9])?\Z")

#: How long a name prefix may be: what 63 characters leave once the dash and the 8 hex digits
#: every name ends with are added.
_PREFIX_MAX = 63 - len("-01234567")

#: A GPU, as a runtime names one it may hand out: an index, a UUID or a CDI name.
_GPU = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]*\Z")

#: What a value that is one line holds none of.
_LINES = frozenset("\n\r\0")


# ------------------------------------------------------------------------------ a runtime


class DockerConfig(Config):
    """A docker daemon a container may be started on, and what it may hand out.

    What `runtimes.docker.<name>` keeps, each key as Humanize has always kept it, and read
    with the same checks.

    Attributes:
      endpoint: Where the daemon is: `local` for whatever `docker` here reaches,
        `unix:///path.sock`, `tcp://host:port`, `ssh://[user@]host[:port]`, `ssh:<name>` for
        the stored ssh runtime of that name, or `context:<name>` for a docker context.
      tls_dir: For `tcp://`, the directory holding `ca.pem`, `cert.pem` and `key.pem`.
      container: A container already running on the daemon, by name or id, that every
        environment put here works in -- never started, counted, taken down or stopped
        here -- or "" for a container of its own per environment.
      exec_user: The `UID[:GID]` every command in an environment's container runs as, or ""
        for the container's own user.
      exec_env: `NAME=VALUE` variables every such command runs with.
      exec_wrapper: The words of a program in the container every such command runs under,
        which runs the command it is given after them.
      image: What a container is started from where the flow says nothing.
      runtime: The OCI runtime to start a container under, e.g. `nvidia`, or "" for the
        daemon's default.
      run_args: What else `docker run` is told.
      name_prefix: What the name of a container it starts begins with, before the role's
        name and 8 hex digits; "" for `humanize-<name>`.
      cpus: How many CPUs it may hand out, or 0 for as many as it has.
      memory: How many bytes of memory, or 0 for as many as it has.
      gpus: The GPUs it may hand out, by device id -- `("0", "1")` -- or none.
      gpu_memory: How many bytes each of those GPUs has, or 0 for unsaid.
      max_containers: How many containers it may run at once, or 0 for no limit.
      made: How it was made, which is `typed`: kept beside the rest by Humanize's store.
    """

    endpoint: str = Field(
        default="local", json_schema_extra=hints(label="Endpoint", order=0)
    )
    tls_dir: str = Field(
        default="", json_schema_extra=hints(label="TLS directory", order=1, file=True)
    )
    container: str = Field(
        default="",
        json_schema_extra=hints(label="Running container", order=2, advanced=True),
    )
    exec_user: str = Field(
        default="", json_schema_extra=hints(label="Exec user", order=3, advanced=True)
    )
    exec_env: tuple[str, ...] = Field(
        default=(),
        json_schema_extra=hints(label="Exec variables", order=4, advanced=True),
    )
    exec_wrapper: tuple[str, ...] = Field(
        default=(),
        json_schema_extra=hints(label="Exec wrapper", order=5, advanced=True),
    )
    image: str = Field(default="", json_schema_extra=hints(label="Image", order=6))
    runtime: str = Field(
        default="", json_schema_extra=hints(label="OCI runtime", order=7)
    )
    run_args: tuple[str, ...] = Field(
        default=(), json_schema_extra=hints(label="Run arguments", order=8)
    )
    name_prefix: str = Field(
        default="", json_schema_extra=hints(label="Name prefix", order=9, advanced=True)
    )
    cpus: float = Field(default=0.0, json_schema_extra=hints(label="CPUs", order=10))
    memory: int = Field(default=0, json_schema_extra=hints(label="Memory", order=11))
    gpus: tuple[str, ...] = Field(
        default=(), json_schema_extra=hints(label="GPUs", order=12)
    )
    gpu_memory: int = Field(
        default=0, json_schema_extra=hints(label="GPU memory", order=13, advanced=True)
    )
    max_containers: int = Field(
        default=0, json_schema_extra=hints(label="Max containers", order=14)
    )
    made: Literal["typed"] = Field(
        default="typed", json_schema_extra={"readOnly": True}
    )

    @field_validator("exec_env", "exec_wrapper", "run_args", "gpus", mode="before")
    @classmethod
    def _words(cls, value: object) -> object:
        """A list read as the words it holds, numbers among them: `gpus = [0, 1]`."""
        if isinstance(value, (list, tuple)):
            return tuple(
                one if isinstance(one, str) else str(one)
                for one in cast("Sequence[object]", value)
            )
        return value

    @model_validator(mode="after")
    def _checked(self) -> DockerConfig:
        """Refuses what Humanize's store has always refused of a docker runtime.

        Raises:
          ValueError: For a name, endpoint, container, exec setting, image, OCI runtime,
            argument, name prefix, GPU or amount no runtime may have; or, beside a running
            container, anything to start one with.
        """
        from hmz.coganchor.types import machines as known

        name = self.name
        if name:
            known.named(name)
        known.docker_endpoint(self.endpoint)
        if self.tls_dir and not self.endpoint.startswith("tcp://"):
            raise ValueError(f"{name}: TLS certificates require a tcp:// endpoint")
        if set(self.tls_dir) & {*_LINES, '"'}:
            raise ValueError(
                f"the TLS directory {self.tls_dir!r} cannot contain newlines or quotes"
            )
        _exec(self)
        if self.image and not re.fullmatch(r"[^\s]+", self.image):
            raise ValueError(f"{name}: invalid image {self.image!r}")
        if self.runtime and not _WORD.match(self.runtime):
            raise ValueError(f"{name}: invalid OCI runtime {self.runtime!r}")
        for said in self.run_args:
            if set(said) & _LINES:
                raise ValueError(f"{name}: argument {said!r} cannot contain newlines")
        _prefixed(name, self.name_prefix)
        for gpu in self.gpus:
            if not _GPU.match(gpu):
                raise ValueError(f"{name}: invalid GPU id {gpu!r}")
        if len(set(self.gpus)) != len(self.gpus):
            raise ValueError(f"{name}: duplicate GPU specified")
        for amount, what in (
            (self.cpus, "CPUs"),
            (self.memory, "memory"),
            (self.gpu_memory, "GPU memory"),
            (self.max_containers, "containers"),
        ):
            if amount < 0:
                raise ValueError(f"{name}: {what} cannot be negative: {amount}")
        return self

    def exec_options(self) -> tuple[tuple[str, str], ...]:
        """What every `docker exec` into an environment's container is told besides it.

        Returns:
          `(KEY, VALUE)` pairs, as `Target.options` in :mod:`hmz.coganchor.transport` holds a
          docker target's: the user, then each variable, then each word of the wrapper.
        """
        return (
            *((("user", self.exec_user),) if self.exec_user else ()),
            *(("env", one) for one in self.exec_env),
            *(("exec", one) for one in self.exec_wrapper),
        )


def _exec(config: DockerConfig) -> None:
    """Refuses a runtime's container, or what is run in it, that is not one.

    A runtime naming a running container starts none, so what it would start one with or
    hand out of its daemon is refused beside it rather than left to say nothing.
    """
    name = config.name
    if config.container and not _CONTAINER.match(config.container):
        raise ValueError(f"{name}: invalid container {config.container!r}")
    if config.exec_user and not _EXEC_USER.match(config.exec_user):
        raise ValueError(f"{name}: exec user {config.exec_user!r} is not UID[:GID]")
    for said in config.exec_env:
        variable, equals, _ = said.partition("=")
        if not equals or not _VARIABLE.match(variable) or set(said) & _LINES:
            raise ValueError(f"{name}: exec variable {said!r} is not NAME=VALUE")
    for said in config.exec_wrapper:
        if not said or set(said) & _LINES:
            raise ValueError(
                f"{name}: exec wrapper word {said!r} is empty or two lines"
            )
    if not config.container:
        return
    starting = [
        what
        for given, what in (
            (config.image, "an image"),
            (config.runtime, "an OCI runtime"),
            (config.run_args, "run arguments"),
            (config.name_prefix, "a name prefix"),
            (
                config.cpus or config.memory or config.gpus or config.gpu_memory,
                "what it may hand out",
            ),
            (config.max_containers, "a container limit"),
        )
        if given
    ]
    if starting:
        raise ValueError(
            f"{name}: a runtime working in the running container {config.container} "
            f"starts none, so it cannot say {' or '.join(starting)}"
        )


def _prefixed(name: str, prefix: str) -> None:
    """Refuses a name prefix that is not one, or that leaves no room for the rest of a name."""
    if prefix and not _PREFIX.match(prefix):
        raise ValueError(
            f"{name}: invalid name prefix {prefix!r}: letters, digits, dashes and "
            "underscores, starting and ending with a letter or a digit"
        )
    if len(prefix) > _PREFIX_MAX:
        raise ValueError(
            f"{name}: name prefix {prefix!r} is longer than {_PREFIX_MAX} characters: "
            "with a dash and 8 hex digits after it, a name would be longer than 63"
        )


# ---------------------------------------------------------------------------- what is free


def has_of(
    config: DockerConfig,
    info: Mapping[str, Any],
    usable: Sequence[tuple[str, str]] | None = None,
) -> sharing.Has:
    """What a runtime may hand out: as written down, the daemon's own for what is 0.

    Args:
      config: The runtime; docker's default here, with nothing written down, may hand out
        all of what its daemon has.
      info: What `docker info` said of the daemon.
      usable: The GPUs of its host that answer, as
        :func:`~hmz.coganchor.machines.gpus_usable` says them, or None where nobody asked --
        which leaves every GPU listed to be handed out.
    """
    from hmz.coganchor.machines.docker import CDI, gpus_listed

    cpus = float(info.get("NCPU") or 0)
    memory = int(info.get("MemTotal") or 0)
    # NVIDIA's alone, being the one kind a container is handed a GPU of.
    devices = cast("list[Any]", info.get("DiscoveredDevices") or [])
    named = config.gpus or gpus_listed(devices, CDI)
    if usable is not None and not named:
        # A daemon that lists none by name, but hands a container every GPU it is asked
        # for: what answers there is what it has.
        named = tuple(name for name, _ in usable)
    gpus, known = (named, {}) if usable is None else _answering(named, usable, devices)
    return sharing.Has(
        config.cpus or cpus,
        config.memory or memory,
        gpus,
        config.gpu_memory,
        config.max_containers,
        listed=None if usable is None else len(named),
        known=known,
    )


def _answering(
    named: Sequence[str], usable: Sequence[tuple[str, str]], devices: Sequence[Any]
) -> tuple[tuple[str, ...], dict[str, str]]:
    """Which of the GPUs named answer, each by the id it is handed out by, and its aliases.

    A GPU that answered under a CDI name is handed out by that name, which a container was
    just given it by; one the daemon lists no name for is handed out by its UUID, the one id
    that is the same GPU however `nvidia-smi` numbers them by then.

    Args:
      named: The GPUs the runtime may hand out, by name or by UUID.
      usable: The GPUs that answer, as `(name, uuid)`.
      devices: `DiscoveredDevices`, as `docker info` says it.

    Returns:
      Those that answer, in the order named, and every id each is known by, mapped to the
      one it is handed out by.
    """
    from hmz.coganchor.machines.docker import CDI, gpus_listed

    listed = set(gpus_listed(devices, CDI))
    by_name = dict(usable)
    at = {uuid: name for name, uuid in usable}
    gpus: list[str] = []
    known: dict[str, str] = {}
    for one in named:
        uuid = one if one in at else by_name.get(one)
        if uuid is None or uuid in known:
            continue
        name = at[uuid]
        handed = name if name in listed else uuid
        gpus.append(handed)
        known.update({name: handed, uuid: handed, one: handed})
    return tuple(gpus), known


def _told_apart(has: sharing.Has, held: Sequence[sharing.Allocation]) -> sharing.Has:
    """What a runtime may hand out where no GPU answered: none a container may hold already.

    Which name is which UUID is known of a GPU that answers alone. So one held by an index is
    any of those named by UUID, for all that is known, and one held by UUID any of the others.
    """
    kinds = {_kind(id_) for one in held if one.gpus != "all" for id_ in one.gpus}
    gpus = tuple(one for one in has.gpus if kinds <= {_kind(one)})
    # Those left out are listed, and did not answer.
    return replace(has, gpus=gpus, listed=has.bound) if gpus != has.gpus else has


def _kind(gpu: str) -> str:
    """How a GPU is named: two of one kind that differ are two GPUs, two of two may be one."""
    if gpu.startswith(("GPU-", "MIG-")):
        return "uuid"
    return "index" if gpu.isdigit() else "name"


# --------------------------------------------------------------------------- the daemon


def _spelled(config: DockerConfig) -> str:
    """The runtime as a message names it, as `-e` does: `docker@<name>`, or `docker` here."""
    return f"{DRIVER}@{config.name}" if config.name else DRIVER


def _endpoint(config: DockerConfig) -> Endpoint:
    """The daemon a runtime names, as every `docker` is pointed at it.

    Raises:
      EnvUnavailable: If it cannot be reached as it is written: `ssh:<name>` naming no
        stored ssh runtime, say.
    """
    from hmz.coganchor.machines import store

    try:
        return store.daemon_of(config.endpoint, config.tls_dir)
    except ValueError as error:
        raise EnvUnavailable(f"{_spelled(config)}: {error}") from error


def _workdir(workdir: str, endpoint: Endpoint) -> PurePosixPath:
    """The workdir as a path of the daemon's host: `~/…` under this user's home, here.

    Raises:
      EnvUnavailable: If it is under a home on a daemon elsewhere, whose home nobody here
        knows.
    """
    path = PurePosixPath(workdir or "~")
    if path.is_absolute():
        return path
    if not endpoint.here:
        raise EnvUnavailable(
            f"{path} is on a remote docker host, so it must be an absolute path"
        )
    return PurePosixPath(Path(str(path)).expanduser())


def _target(name: str, endpoint: Endpoint, config: DockerConfig) -> str:
    """How coganchor reaches a container: `docker://NAME@ENDPOINT?user=…&env=…&exec=…`."""
    from hmz.coganchor.transport import Target

    reached = Target.parse(f"docker://{name}@{endpoint}")
    return replace(reached, options=config.exec_options()).describe()


def _handle(endpoint: Endpoint, name: str) -> str:
    """What a container is known by in any process: its daemon, and its name there."""
    return json.dumps({"endpoint": str(endpoint), "name": name}, sort_keys=True)


def _called(provider: str, role: str, prefix: str = "", key: str = "") -> str:
    """A name of its own for the container brought up for a role.

    `<prefix>-<role>-<8 hex>`, the prefix being the runtime's `name_prefix` where it says
    one and `humanize-<provider>` otherwise; a role of no name is left out. The hex digits
    are those of `key` -- what `open` is idempotent by -- where there is one.
    """
    head = (prefix,) if prefix else ("humanize", provider)
    tail = (
        hashlib.blake2b(key.encode(), digest_size=4).hexdigest()
        if key
        else secrets.token_hex(4)
    )
    return "-".join(one for one in (*head, role, tail) if one)


def _info(endpoint: Endpoint, where: str) -> dict[str, Any]:
    """What a daemon says of itself, asked for so long at most.

    Raises:
      EnvUnavailable: If there is no `docker` here.
      EnvConnectionError: If the daemon could not be asked, or did not answer in time.
    """
    from hmz.coganchor import machines

    if shutil.which("docker") is None:
        raise EnvUnavailable(f"{where}: docker was not found on this machine")
    try:
        return machines.info(str(endpoint), _ASKING)
    except OSError as error:
        raise EnvConnectionError(f"could not connect to {where}: {error}") from error


def _running(endpoint: Endpoint, container: str, where: str) -> None:
    """Refuses a container a runtime names that its daemon is not running.

    Raises:
      EnvUnavailable: If there is no `docker` here, or the daemon has no such container or
        has it stopped.
      EnvConnectionError: If the daemon could not be asked, or did not answer in time.
    """
    from hmz.coganchor.machines import asking

    _info(endpoint, where)
    try:
        said = asking.run(
            endpoint.docker(
                "inspect",
                "--type",
                "container",
                "--format",
                "{{.State.Running}}",
                container,
            ),
            _ASKING,
        )
    except OSError as error:
        raise EnvConnectionError(f"could not connect to {where}: {error}") from error
    if said.returncode != 0 or said.stdout.strip() != "true":
        why = said.stderr.strip() or "it is not running"
        raise EnvUnavailable(
            f"{where}: cannot work in the container {container}: {why}"
        )


def _removed(endpoint: Endpoint, name: str, *, mine: bool) -> str | None:
    """Removes the container of exactly this name, where it is this user's from this host.

    Args:
      endpoint: Its daemon.
      name: Its name.
      mine: Whether it must also have been brought up by this very process.

    Returns:
      None where none such is up, or why one may still be.
    """
    from hmz.coganchor.machines import asking

    try:
        said = subprocess.run(
            endpoint.docker("inspect", "--type", "container", name),
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
            timeout=_ASKING,
            check=False,
        )
        if said.returncode:
            told = said.stderr.strip() or f"docker exited {said.returncode}"
            return None if _MISSING.search(told) else told
        found = cast("list[dict[str, Any]]", json.loads(said.stdout or "[]"))
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        return str(error)
    why = None
    for one in found:
        spec = cast("dict[str, Any]", one.get("Config") or {})
        named = str(one.get("Name") or "").removeprefix("/")
        made = str(one.get("Id") or "")
        labels = cast("dict[str, str]", spec.get("Labels") or {})
        if named != name or not made or not sharing.here(labels):
            continue  # somebody else's of the same name, which is not this one's to remove
        if mine and labels.get(sharing.PID) != _opener():
            continue
        # In a session of its own: an interrupt typed at a terminal the process opening
        # environments runs in must not end the cleanup it is doing.
        why = asking.removed(
            endpoint.docker("rm", "--force", made), _ASKING, start_new_session=True
        )
    return why


def _opener() -> str:
    """The process a container is labelled as brought up by: the one that opened it.

    The process of Humanize's that had this one started -- the daemon, a run -- which works in
    the container for as long as it lives.
    """
    return str(owner())


def _held(
    endpoint: Endpoint, where: str, provider: str, *, stopped: bool = False
) -> list[sharing.Allocation]:
    """What the runtime's running containers hold, read off their labels.

    Those too that run no more where `stopped`, though they hold nothing.

    Raises:
      EnvConnectionError: If the daemon could not be asked, or did not answer in time.
    """
    from hmz.coganchor import machines

    try:
        found = machines.allocations(
            str(endpoint),
            {sharing.PROVIDER: provider},
            seconds=_ASKING,
            stopped=stopped,
        )
    except OSError as error:
        raise EnvConnectionError(f"could not connect to {where}: {error}") from error
    return [
        sharing.Allocation(one.name, one.cpus, one.memory, one.gpus, one.labels)
        for one in found
    ]


# ------------------------------------------------------------------------ the driver


class DockerDriver:
    """Containers on docker daemons, each runtime one daemon or one running container."""

    config = DockerConfig

    def __init__(self) -> None:
        """Initializes a driver that has brought nothing up."""
        #: What `open` answered, by the name it was asked under.
        self._open: dict[str, Sandbox] = {}
        #: The containers this process brought up, by handle: what takes each down.
        self._made: dict[str, Docker] = {}
        #: Those it took down since, by handle: there is nothing to ask of one again.
        self._closed: set[str] = set()
        #: The handles being brought up and taken down.
        self._names = Names()
        #: Held while a container is opened, by the name it is asked for under.
        self._opening: dict[str, asyncio.Lock] = {}

    async def open(self, config: DockerConfig, req: OpenRequest) -> Sandbox:
        """Starts a container of its own for a role, or finds the running one named.

        Raises:
          ResourceUnmet: If the runtime has not got what the role asks left.
          EnvUnavailable: If the container cannot be started there, the one the runtime
            names is not running, or the workdir is under a home on a daemon elsewhere.
          EnvConnectionError: If the daemon cannot be asked, or does not answer in time.
        """
        async with self._opening.setdefault(req.name, asyncio.Lock()):
            known = self._open.get(req.name)
            return known or await self._opened(config, req)

    async def _opened(self, config: DockerConfig, req: OpenRequest) -> Sandbox:
        where = _spelled(config)
        endpoint = _endpoint(config)
        workdir = _workdir(req.workdir, endpoint)
        if config.container:
            name = config.container
            await to_its_end(asyncio.to_thread(_running, endpoint, name, where))
            # One of its own in a container others work in too, which may hold this
            # machine's own directory at the same path: mirrored apart, here.
            box = Sandbox(
                handle=_handle(endpoint, name),
                target=_target(name, endpoint, config),
                workdir=str(workdir),
                managed=False,
                mirrored=True,
            )
        else:
            box = await self._started(config, req, endpoint, workdir)
        if box.managed:
            self._open[req.name] = box
        return box

    async def _started(
        self,
        config: DockerConfig,
        req: OpenRequest,
        endpoint: Endpoint,
        workdir: PurePosixPath,
    ) -> Sandbox:
        """Works out a container's share and starts it, holding the runtime while it does.

        Cancelled while it starts, the container is taken down again once it is up.
        """
        provider = config.name or LOCAL
        name = _called(provider, req.role, config.name_prefix, req.name)
        handle = _handle(endpoint, name)
        async with self._names.opening(handle), sharing.held_async(DRIVER, provider):
            # What comes up is another of that name than one that was closed, or could not be.
            self._closed.discard(handle)
            self._made.pop(handle, None)
            starting = asyncio.ensure_future(
                asyncio.to_thread(
                    _brought_up, config, req, endpoint, workdir, provider, name
                )
            )
            try:
                docker, share = await asyncio.shield(starting)
            except asyncio.CancelledError as error:
                await over(starting)
                failed = starting.exception()
                if isinstance(failed, LeftUpError):
                    raise LeftUpError(failed.box, str(failed), error) from None
                if failed is None:
                    late, _ = starting.result()
                    # Closed by its id, unless another comes up under its name.
                    self._made[handle] = late
                    await taken_down(
                        late.stop,
                        lambda: _left(endpoint, name, config, workdir),
                        error,
                    )
                    del self._made[handle]
                raise
        self._made[handle] = docker
        given: dict[str, int] = {"gpu_count": len(share.gpus)}
        if share.cpus:
            given["cpu_count"] = max(1, math.floor(share.cpus))
        if share.memory:
            given["memory"] = share.memory
        # What it was not limited to is what it sees, found once it is reached.
        if not share.gpus:
            given["gpu_memory"] = 0
        elif config.gpu_memory:
            given["gpu_memory"] = config.gpu_memory
        return Sandbox(
            handle=handle,
            target=_target(name, endpoint, config),
            workdir=str(workdir),
            resources=Resources(**given),
        )

    async def close(self, sandbox: Sandbox) -> None:
        """Takes a container it started down, leaving the workdir; leaves a named one be.

        Raises:
          EnvConnectionError: If it may still be up. It may be closed again.
        """
        for name, one in list(self._open.items()):
            if one.handle == sandbox.handle:
                del self._open[name]
                self._opening.pop(name, None)
        if not sandbox.managed:
            return
        async with self._names.closing(sandbox.handle):
            await self._taken_down(sandbox)

    async def _taken_down(self, sandbox: Sandbox) -> None:
        docker = self._made.pop(sandbox.handle, None)
        if docker is not None:
            why = await to_its_end(asyncio.to_thread(docker.stop))
            if why is not None:
                self._made.setdefault(sandbox.handle, docker)
                raise EnvConnectionError(f"{sandbox.handle} may still be up: {why}")
            self._closed.add(sandbox.handle)
            return
        if sandbox.handle in self._closed:
            return
        # Brought up by another process of this driver's: found by its name, and removed
        # where it is this user's, from this host.
        from hmz.coganchor.transport import Endpoint

        try:
            said = cast("dict[str, str]", json.loads(sandbox.handle))
            endpoint = Endpoint.parse(said["endpoint"])
            name = said["name"]
        except (ValueError, KeyError, TypeError):
            return
        why = await to_its_end(asyncio.to_thread(_removed, endpoint, name, mine=False))
        if why is not None:
            raise EnvConnectionError(f"{sandbox.handle} may still be up: {why}")

    async def sweep(self, config: DockerConfig) -> None:
        """Takes down the containers on a runtime whose run's process is gone.

        Raises:
          EnvUnavailable: If there is no `docker` here, or the daemon cannot be reached as
            the runtime is written.
          EnvConnectionError: If the daemon cannot be asked, or does not answer in time.
        """
        if config.container:
            return
        endpoint = _endpoint(config)
        provider = config.name or LOCAL
        async with sharing.held_async(DRIVER, provider):
            await to_its_end(
                asyncio.to_thread(_swept, endpoint, _spelled(config), provider)
            )

    async def check(self, config: DockerConfig) -> Check:
        """Asks the daemon `docker info`, and holds it up against what the runtime says.

        And, where it lists a GPU, which of them answer: a GPU that has failed since the
        daemon's CDI specs were written is listed still, and is handed to nobody -- asked of
        containers of the runtime's image, as a run asks before it hands one out. A runtime
        naming a running container hands out nothing and starts nothing, so it is asked only
        whether that container is running.
        """
        try:
            return await to_its_end(asyncio.to_thread(_checked, config, _CHECKING))
        except (ValueError, OSError, RuntimeError) as error:
            return Check(ok=False, message=str(error))


def _brought_up(
    config: DockerConfig,
    req: OpenRequest,
    endpoint: Endpoint,
    workdir: PurePosixPath,
    provider: str,
    name: str,
) -> tuple[Docker, sharing.Share]:
    """Works out a container's share of the runtime, and starts it with that share.

    Raises:
      ResourceUnmet: If the runtime has not got what the role asks left.
      EnvUnavailable: If the container cannot be started there.
      EnvConnectionError: If the daemon cannot be asked, or does not answer in time.
      LeftUpError: If any of those, and the container may be up all the same.
    """
    from hmz.coganchor import machines
    from hmz.coganchor.machines import asking

    where = _spelled(config)
    info = _info(endpoint, where)
    held: list[sharing.Allocation] = []
    for one in _held(endpoint, where, provider):
        if sharing.stale(one):
            # A dead run's, even where nothing swept the runtime: it holds nothing.
            _taken_down(endpoint, one.name)
        elif _PROBE not in one.labels:
            held.append(one)
    image = req.image or config.image or IMAGE
    asked = sharing.Asked(req.cpu_count, req.memory, req.gpu_count, req.gpu_memory)
    usable = (
        machines.gpus_usable(
            str(endpoint),
            image,
            cast("list[Any]", info.get("DiscoveredDevices") or []),
            seconds=_ASKING,
            labels=_probing(provider),
        )
        if asked.gpus
        else None
    )
    has = has_of(config, info, usable)
    share = sharing.shared(
        asked,
        _told_apart(has, held) if usable is None else has,
        held,
        where=where,
        role=req.role or "the environment",
    )
    docker = machines.DockerConfig(
        image=image,
        workspace=str(workdir),
        endpoint=str(endpoint),
        name=name,
        cpus=share.cpus,
        memory=share.memory,
        gpus=share.gpus,
        runtime=config.runtime or None,
        run_args=(*(TRACING if "ptrace" in req.needs else ()), *config.run_args),
        labels=sharing.labels(provider, req.role, share, req.labels),
    ).create()
    asking.goes_on()
    try:
        docker.start()
    except Exception as error:
        why = docker.stop()
        if isinstance(error, TimeoutError):
            # A daemon that is slow rather than gone -- one busy taking down a large
            # container, say -- may still make the container it was asked for after the
            # `docker` asking was given up on, whose id came back to nobody.
            why = _removed(endpoint, name, mine=True) or why
        told = _worded(error, where)
        if why is not None:
            box = _left(endpoint, name, config, workdir)
            raise LeftUpError(box, why, told) from error
        if told is error:
            raise
        raise told from error
    return docker, share


def _worded(error: Exception, where: str) -> Exception:
    """What a container that did not start is told of as."""
    match error:
        case TimeoutError():
            return EnvConnectionError(f"could not connect to {where}: {error}")
        case FileNotFoundError():
            return EnvUnavailable(
                f"{where} has no {error.filename or 'docker'} to run a "
                f"container: {error.strerror or error}"
            )
        case RuntimeError() | ValueError():
            return EnvUnavailable(f"{where}: {error}")
        case OSError():
            return EnvConnectionError(f"{where}: {error}")
        case _:
            return error


def _left(
    endpoint: Endpoint, name: str, config: DockerConfig, workdir: PurePosixPath
) -> Sandbox:
    """A container that may be up though nobody was answered it, for `close` to take."""
    return Sandbox(
        handle=_handle(endpoint, name),
        target=_target(name, endpoint, config),
        workdir=str(workdir),
    )


def _probing(provider: str) -> dict[str, str]:
    """The labels of a container asking which GPUs answer, by which a sweep finds it."""
    nothing = sharing.Share(None, None)
    return {**sharing.labels(provider, "", nothing), _PROBE: "gpus"}


def _swept(endpoint: Endpoint, where: str, provider: str) -> None:
    """Removes every container of the runtime a process that is gone left.

    One that runs no more is left as well: its host was started again, or it was stopped there.
    """
    from hmz.coganchor.machines import asking

    _info(endpoint, where)
    for one in _held(endpoint, where, provider, stopped=True):
        asking.goes_on()
        if sharing.stale(one):
            _taken_down(endpoint, one.name)


def _taken_down(endpoint: Endpoint, name: str) -> None:
    """Removes a container a dead run left; one that stays is the next sweep's."""
    from hmz.coganchor.machines import asking

    # In a session of its own: an interrupt typed at a terminal the process opening
    # environments runs in must not end the cleanup it is doing.
    why = asking.removed(
        endpoint.docker("rm", "--force", name), _ASKING, start_new_session=True
    )
    if why is not None:
        _log.warning("%s, which a dead run left, may still be up: %s", name, why)


# ------------------------------------------------------------------------------- checking


def _asked(argv: list[str], seconds: float) -> tuple[int, str, str]:
    """Runs one short command with nobody to answer it, for its status and both streams.

    In a session of its own, so that an `ssh` to a daemon's host wanting a password has no
    terminal to ask on, and told never to ask a program instead, so that it fails rather
    than waits on nobody.

    Raises:
      GivenUpError: If whoever checks gave it up.
    """
    from hmz.coganchor.machines import asking

    try:
        said = asking.run(
            argv,
            seconds,
            start_new_session=True,
            env={**os.environ, "SSH_ASKPASS_REQUIRE": "never"},
        )
    except asking.GivenUpError:
        raise
    except TimeoutError:
        return 124, "", f"it did not answer within {seconds:g}s"
    except OSError as error:
        return 127, "", str(error)
    return said.returncode, said.stdout, said.stderr


def _last(said: str, status: int) -> str:
    """The last thing a command said, or its status where it said nothing."""
    lines = [line for line in said.strip().splitlines() if line.strip()]
    return lines[-1].strip() if lines else f"exit status {status}"


def _checked(config: DockerConfig, seconds: float) -> Check:
    """A daemon, asked `docker info`, and held up against what the runtime says.

    Raises:
      ValueError: If the daemon cannot be reached as the runtime is written.
      GivenUpError: If whoever checks gave it up.
    """
    from hmz.coganchor import machines
    from hmz.coganchor.machines import store

    began = time.monotonic()
    daemon = store.daemon_of(config.endpoint, config.tls_dir)
    status, out, err = _asked(daemon.docker("info", "--format", "{{json .}}"), seconds)
    try:
        said: object = json.loads(out) if out.strip() else {}
    except ValueError:
        said = {}
    info = cast("dict[str, Any]", said) if isinstance(said, dict) else {}
    errors = [str(one) for one in cast("list[Any]", info.get("ServerErrors") or [])]
    if status or errors or not info.get("ServerVersion"):
        return Check(ok=False, message="; ".join(errors) or _last(err, status))
    version = str(info.get("ServerVersion") or "")
    cpus, memory = int(info.get("NCPU") or 0), int(info.get("MemTotal") or 0)
    left = seconds - (time.monotonic() - began)
    if left <= 0:
        return Check(ok=False, message=f"it did not answer within {seconds:g}s")
    if config.container:
        return _attached(config, daemon, cpus, memory, version, left)
    runtimes = [str(one) for one in cast("dict[str, Any]", info.get("Runtimes") or {})]
    default = str(info.get("DefaultRuntime") or "")
    if default in runtimes:
        runtimes.remove(default)
        runtimes.insert(0, default)
    devices = cast("list[Any]", info.get("DiscoveredDevices") or [])
    gpus = machines.gpus_listed(devices)
    # Asked afresh: somebody checking may have just seen to a GPU a run was told had failed.
    answered = (
        machines.gpus_usable(
            str(daemon),
            config.image or IMAGE,
            devices,
            seconds=left,
            fresh=True,
            labels=_probing(config.name or LOCAL),
        )
        if gpus
        else None
    )
    known = {id_ for pair in answered or () for id_ in pair}
    usable = None if answered is None else [one for one in gpus if one in known]
    short: list[str] = []
    if config.cpus > cpus:
        short.append(f"it is to hand out {config.cpus:g} CPUs and has {cpus:g}")
    if config.memory > memory:
        short.append(f"it is to hand out {config.memory} bytes and has {memory}")
    if gpus and (missing := [one for one in config.gpus if one not in gpus]):
        short.append(f"it has no GPU {', '.join(missing)}")
    if usable is not None and (
        failed := [one for one in config.gpus if one in gpus and one not in usable]
    ):
        short.append(
            f"GPU {', '.join(failed)} "
            + ("does not answer" if len(failed) == 1 else "do not answer")
        )
    if config.runtime and config.runtime not in runtimes:
        short.append(f"it has no OCI runtime {config.runtime}")
    return Check(
        ok=True,
        message=f"docker {version}",
        resources=Resources(cpu_count=cpus, memory=memory, gpu_count=len(gpus)),
        details={
            "version": version,
            "gpus": list[JsonValue](gpus),
            "usable": None if usable is None else list[JsonValue](usable),
            "runtimes": list[JsonValue](runtimes),
            "short": list[JsonValue](short),
        },
    )


def _attached(
    config: DockerConfig,
    daemon: Endpoint,
    cpus: int,
    memory: int,
    version: str,
    seconds: float,
) -> Check:
    """A runtime naming a running container, whose daemon answered: whether it is running."""
    status, out, err = _asked(
        daemon.docker(
            "inspect",
            "--type",
            "container",
            "--format",
            "{{.State.Running}}",
            config.container,
        ),
        seconds,
    )
    if status or out.strip() != "true":
        return Check(
            ok=False,
            message=_last(err, status)
            if status
            else f"the container {config.container} is not running",
        )
    return Check(
        ok=True,
        message=f"docker {version}",
        resources=Resources(cpu_count=cpus, memory=memory, gpu_count=0),
        details={"version": version},
    )
