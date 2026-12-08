"""What a runtime is, written down: the machines a flow's environments may be put on.

A runtime is one machine something can be put on, named by what somebody called it: an ssh
host with the login, port, key and jump host it takes, a docker daemon with what it may hand
out, a docker swarm, this Mac's Apple containers, or the Slurm cluster this machine submits
to. Each is a record of its fields, refused where one of them is not one it can take, and
nothing more: where it is written down and what it is when it is reached are
:mod:`hmz.coganchor.machines.store`'s and the runtime's, which a client asks the daemon.

Here, at the bottom, because every end reads one: the daemon keeps them, the terminal
interface writes one on a form and checks it as it is typed, and the SDK hands them out --
and a form that says a port is not one should not load what reaches a machine to say so.
"""

from __future__ import annotations

import dataclasses
import os
import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, ClassVar, cast

from .kinds import ENV_BACKEND_ID

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping
    from pathlib import Path

__all__ = [
    "APPLE_CONTAINER",
    "BACKENDS",
    "DOCKER",
    "IMPORTED",
    "NAMED",
    "SLURM",
    "SSH",
    "SWARM",
    "TYPED",
    "AppleContainerRuntime",
    "BackendRuntime",
    "DockerRuntime",
    "Runtime",
    "SSHHost",
    "SSHRuntime",
    "SlurmRuntime",
    "SwarmRuntime",
    "backend_runtime",
    "destination",
    "docker_endpoint",
    "expanded",
    "imported_as",
    "keeps",
    "named",
    "new",
]

#: The one backend no runtime is for: the machine hmz runs on, which `-e local/...` names.
_LOCAL = "local"

#: The backends a runtime may be for, by the name `-e` gives each.
SSH = "ssh"
DOCKER = "docker"
SWARM = "swarm"
APPLE_CONTAINER = "apple-container"
SLURM = "slurm"
BACKENDS = (SSH, DOCKER, SWARM, APPLE_CONTAINER, SLURM)

#: How a runtime was made: typed in field by field, or read off an ssh config.
TYPED = "typed"
IMPORTED = "imported"

#: What a runtime may be called: one path component, holding nothing a shell or a filesystem
#: reads as something else, which cannot climb out of the directory it names.
NAMED = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*\Z")


#: A host, a login or an ssh config alias: a word `ssh` takes as one, never read as an option.
_WORD = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._%+-]*\Z")

#: A jump host, which may be several, as `ProxyJump` takes them.
_JUMP = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._%+@:,\[\]-]*\Z")

#: An ssh_config keyword, as `-o` takes one.
_KEYWORD = re.compile(r"[A-Za-z][A-Za-z0-9]*\Z")

#: The options an ssh runtime has a field for, which are set there rather than as options.
_FIELDS = {
    "hostname": "host",
    "user": "user",
    "port": "port",
    "identityfile": "identity_file",
    "proxyjump": "proxy_jump",
}

#: The largest port there is.
_PORT_MAX = 65535

#: The fields a runtime holds as a mapping of one string to another.
_MAPPINGS = ("options", "nodes")

#: What the name of a container or a service a runtime brings up may start with in place of
#: Humanize's own: one word of letters, digits, dashes and underscores, from a letter or a
#: digit to a letter or a digit -- which a swarm takes in a service's name, as docker does in
#: a container's.
_PREFIX = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9_-]*[A-Za-z0-9])?\Z")

#: How long a name prefix may be: what the 63 characters a swarm takes in a service's name leave
#: once the dash and the 8 hex digits every name ends with are added.
_PREFIX_MAX = 63 - len("-01234567")

#: A container as docker names one, by its name or its id.
_CONTAINER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*\Z")

#: Who a command in a container runs as: the numeric `UID[:GID]` docker's `-u` takes.
_EXEC_USER = re.compile(r"[0-9]+(?::[0-9]+)?\Z")

#: What a variable a command in a container is given may be called.
_VARIABLE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")


@dataclass(frozen=True, slots=True)
class SSHHost:
    """One host of an ssh config, as `ssh` itself resolves it.

    Attributes:
      alias: The name it was asked for by.
      host: The machine it reaches (`HostName`), which is the alias where nothing renames it.
      user: Who it logs in as.
      port: The port it dials.
      identity_files: The keys named for it, and none where it is left to ssh's own.
      proxy_jump: The host it is reached through, or "".
    """

    alias: str
    host: str
    user: str
    port: int
    identity_files: tuple[str, ...] = ()
    proxy_jump: str = ""


#: What says where the runtimes are written down, once whatever keeps them is loaded: the
#: file is the keeper's to know, and a record only says it is kept there.
_KEPT: list[Callable[[], Path]] = []


def keeps(where: Callable[[], Path] | None) -> Callable[[], Path] | None:
    """Says where every runtime is written down, which is what each one's `at` answers.

    Args:
      where: What answers the file, asked each time, since where it is may move; or None
        for nowhere, which is what a process that keeps no runtime says.

    Returns:
      What said it before, or None for nothing.
    """
    was = _KEPT[0] if _KEPT else None
    _KEPT[:] = [where] if where is not None else []
    return was


def _kept() -> Path:
    """The file every runtime is written down in.

    Raises:
      LookupError: Where nothing that keeps them is loaded in this process.
    """
    if not _KEPT:
        raise LookupError("nothing keeps runtimes in this process")
    return _KEPT[0]()


def imported_as(alias: str) -> str:
    """What a host of an ssh config is saved as once imported: its `Host`, made a name.

    Anything a runtime name cannot hold is made a dash, and what it may not start with is
    left off; "" for an alias with nothing of a name in it.
    """
    return re.sub(r"[^A-Za-z0-9._-]", "-", alias).lstrip("._-")


def _text(value: str, what: str) -> str:
    """A value that is one line of text holding no double quote, or ValueError.

    Not a quote because ssh reads its options' quoting with them, and there is no way to
    tell it one that is part of a value.
    """
    if set(value) & set('\n\r\0"'):
        raise ValueError(f"{what} {value!r} cannot contain newlines or quotes")
    return value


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


def _workdir(value: str) -> str:
    """A default workdir: absolute, or under the login's home, or none at all."""
    _text(value, "the workdir")
    if value and value != "~" and not value.startswith(("/", "~/")):
        raise ValueError(f"the workdir {value!r} must be absolute or under ~/")
    return value


def _falls_back(backend: str, name: str, fallback: tuple[str, ...]) -> None:
    """Refuses a fallback list that is not one: each a `<backend>:<name>` once, never itself.

    Whether the runtimes it names are there is asked when one is fallen back to, not here: a
    runtime taken away is one an environment cannot be held on, which is a refusal like any
    other, and the list may well be written before the runtimes it names are -- or before the
    env backend they are of is installed.

    Raises:
      ValueError: For an entry that names no backend, or a name no runtime may have; for one
        named twice; and for the runtime itself.
    """
    seen: set[str] = set()
    for one in fallback:
        kind, colon, called = one.partition(":")
        if not colon or not ENV_BACKEND_ID.match(kind) or not NAMED.match(called):
            raise ValueError(
                f"{name}: fallback {one!r} must be <backend>:<name>, the backend an env "
                f"backend's id, as {', '.join(BACKENDS)} are"
            )
        if kind == _LOCAL:
            raise ValueError(
                f"{name}: fallback {one!r} names local, which has no runtimes: the "
                "machine hmz runs on is never fallen back to"
            )
        if (kind, called) == (backend, name):
            raise ValueError(f"{name}: a runtime cannot fall back to itself")
        if one in seen:
            raise ValueError(f"{name}: fallback {one} is named twice")
        seen.add(one)


def _prefixed(name: str, prefix: str) -> None:
    """Refuses a name prefix that is not one, or that leaves no room for the rest of a name.

    Raises:
      ValueError: For one that :data:`_PREFIX` does not match, or one longer than
        :data:`_PREFIX_MAX`.
    """
    if prefix and not _PREFIX.match(prefix):
        raise ValueError(
            f"{name}: invalid name prefix {prefix!r}: letters, digits, dashes and "
            "underscores, starting and ending with a letter or a digit"
        )
    if len(prefix) > _PREFIX_MAX:
        raise ValueError(
            f"{name}: name prefix {prefix!r} is longer than {_PREFIX_MAX} characters: "
            "with a dash and 8 hex digits after it, a swarm service's name would be "
            "longer than 63"
        )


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


@dataclass(frozen=True, slots=True, kw_only=True)
class SSHRuntime:
    """A host reached over ssh, and everything `ssh` is to be told to reach it.

    Every field that is set is passed to `ssh`, on top of whatever the user's own config says
    for that destination -- and before it, so that what is written here wins.

    Attributes:
      name: What it is called, which is what `-e <role>=ssh@<name>/<workdir>` names.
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
        one cannot hold it -- each `<backend>:<name>`, as `ssh:gpu2` or `docker:box`.
      made: How it was made: :data:`TYPED` or :data:`IMPORTED`.
    """

    backend: ClassVar[str] = SSH

    name: str
    host: str = ""
    user: str = ""
    port: int = 0
    identity_file: str = ""
    proxy_jump: str = ""
    options: Mapping[str, str] = field(default_factory=dict[str, str], hash=False)
    alias: str = ""
    config: str = ""
    workdir: str = ""
    fallback: tuple[str, ...] = ()
    made: str = TYPED

    def __post_init__(self) -> None:
        named(self.name)
        if not self.host and not self.alias:
            raise ValueError(
                f"{self.name}: an ssh host requires a hostname or an alias"
            )
        for value, what in (
            (self.host, "host"),
            (self.alias, "alias"),
            (self.user, "user"),
        ):
            if value and not _WORD.match(value):
                raise ValueError(f"{self.name}: invalid ssh {what} {value!r}")
        if not 0 <= self.port <= _PORT_MAX:
            raise ValueError(f"{self.name}: invalid port {self.port}")
        if self.proxy_jump and not _JUMP.match(self.proxy_jump):
            raise ValueError(f"{self.name}: invalid jump host {self.proxy_jump!r}")
        _text(self.identity_file, "the identity file")
        _text(self.config, "the config file")
        _workdir(self.workdir)
        _falls_back(SSH, self.name, self.fallback)
        if self.made not in (TYPED, IMPORTED):
            raise ValueError(
                f"{self.name}: made must be {TYPED} or {IMPORTED}, not {self.made!r}"
            )
        for key, value in self.options.items():
            if not _KEYWORD.match(key) or key == "F":
                raise ValueError(f"{self.name}: invalid ssh option {key!r}")
            if key.lower() in _FIELDS:
                raise ValueError(
                    f"{self.name}: {key} must be set with "
                    f"{_FIELDS[key.lower()]}, not as an option"
                )
            if not value:
                raise ValueError(f"{self.name}: option {key} cannot be empty")
            _text(value, f"the option {key}")

    @property
    def at(self) -> Path:
        """The file it is kept in.

        Raises:
          LookupError: Where nothing that keeps runtimes is loaded in this process.
        """
        return _kept()

    def destination(self) -> str:
        """What `ssh` is given to connect to: the alias where there is one, else the host."""
        return self.alias or self.host

    def login(self) -> str:
        """The destination with the user in front, as `ssh` and a URL both take it."""
        return f"{self.user}@{self.destination()}" if self.user else self.destination()

    def settings(self) -> tuple[tuple[str, str], ...]:
        """Everything `ssh` is told besides the login, the port and the destination.

        Returns:
          `(KEYWORD, VALUE)` pairs as `Target.options` in :mod:`hmz.coganchor.transport` holds
          them: the config file as `F`, then the fields that are options, then the options.

        Raises:
          ValueError: For a config file under a home there is no longer any of.
        """
        said: list[tuple[str, str]] = []
        if self.config:
            said.append(("F", expanded(self.config, "the config file")))
        if self.alias and self.host:
            said.append(("HostName", self.host))
        if self.identity_file:
            said.append(("IdentityFile", self.identity_file))
        if self.proxy_jump:
            said.append(("ProxyJump", self.proxy_jump))
        said.extend(self.options.items())
        return tuple(said)

    def held(self) -> dict[str, Any]:
        """It as it is written down."""
        return {"backend": SSH, **_fields(self)}


@dataclass(frozen=True, slots=True, kw_only=True)
class DockerRuntime:
    """A docker daemon a container may be started on, and what it may hand out.

    Attributes:
      name: What it is called, which is what an environment on it names.
      endpoint: Where the daemon is: `local` for whatever `docker` here reaches,
        `unix:///path.sock`, `tcp://host:port`, `ssh://[user@]host[:port]`,
        `ssh:<name>` for the stored ssh runtime of that name, or `context:<name>` for a
        docker context.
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
      workdir: Where an `-e` naming it with no workdir works.
      fallback: The runtimes an environment an `-e` puts here moves to, in order, where this
        one cannot hold it -- each `<backend>:<name>`.
      made: How it was made, which is :data:`TYPED`.
    """

    backend: ClassVar[str] = DOCKER

    name: str
    endpoint: str = "local"
    tls_dir: str = ""
    container: str = ""
    exec_user: str = ""
    exec_env: tuple[str, ...] = ()
    exec_wrapper: tuple[str, ...] = ()
    image: str = ""
    runtime: str = ""
    run_args: tuple[str, ...] = ()
    name_prefix: str = ""
    cpus: float = 0.0
    memory: int = 0
    gpus: tuple[str, ...] = ()
    gpu_memory: int = 0
    max_containers: int = 0
    workdir: str = ""
    fallback: tuple[str, ...] = ()
    made: str = TYPED

    def __post_init__(self) -> None:
        named(self.name)
        docker_endpoint(self.endpoint)
        if self.tls_dir and not self.endpoint.startswith("tcp://"):
            raise ValueError(f"{self.name}: TLS certificates require a tcp:// endpoint")
        _text(self.tls_dir, "the TLS directory")
        _exec(self)
        if self.image and not re.fullmatch(r"[^\s]+", self.image):
            raise ValueError(f"{self.name}: invalid image {self.image!r}")
        if self.runtime and not _WORD.match(self.runtime):
            raise ValueError(f"{self.name}: invalid OCI runtime {self.runtime!r}")
        for said in self.run_args:
            if set(said) & set("\n\r\0"):
                raise ValueError(
                    f"{self.name}: argument {said!r} cannot contain newlines"
                )
        _prefixed(self.name, self.name_prefix)
        for gpu in self.gpus:
            if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]*", gpu):
                raise ValueError(f"{self.name}: invalid GPU id {gpu!r}")
        if len(set(self.gpus)) != len(self.gpus):
            raise ValueError(f"{self.name}: duplicate GPU specified")
        for amount, what in (
            (self.cpus, "CPUs"),
            (self.memory, "memory"),
            (self.gpu_memory, "GPU memory"),
            (self.max_containers, "containers"),
        ):
            if amount < 0:
                raise ValueError(f"{self.name}: {what} cannot be negative: {amount}")
        _workdir(self.workdir)
        _falls_back(DOCKER, self.name, self.fallback)
        if self.made != TYPED:
            raise ValueError(
                f"{self.name}: made must be {TYPED} for a docker host, not {self.made!r}"
            )

    @property
    def at(self) -> Path:
        """The file it is kept in.

        Raises:
          LookupError: Where nothing that keeps runtimes is loaded in this process.
        """
        return _kept()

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

    def held(self) -> dict[str, Any]:
        """It as it is written down."""
        return {"backend": DOCKER, **_fields(self)}


def _exec(runtime: DockerRuntime) -> None:
    """Refuses a docker runtime's container, or what is run in it, that is not one.

    A runtime naming a running container starts none, so what it would start one with or
    hand out of its daemon is refused beside it rather than left to say nothing.

    Raises:
      ValueError: For a container docker would not name so, an exec user that is not
        `UID[:GID]`, a variable that is not `NAME=VALUE`, an empty word of a wrapper, a
        value of more than one line; or, beside a container, anything to start one with.
    """
    name = runtime.name
    if runtime.container and not _CONTAINER.match(runtime.container):
        raise ValueError(f"{name}: invalid container {runtime.container!r}")
    if runtime.exec_user and not _EXEC_USER.match(runtime.exec_user):
        raise ValueError(f"{name}: exec user {runtime.exec_user!r} is not UID[:GID]")
    for said in runtime.exec_env:
        variable, equals, _ = said.partition("=")
        if not equals or not _VARIABLE.match(variable) or set(said) & set("\n\r\0"):
            raise ValueError(f"{name}: exec variable {said!r} is not NAME=VALUE")
    for said in runtime.exec_wrapper:
        if not said or set(said) & set("\n\r\0"):
            raise ValueError(
                f"{name}: exec wrapper word {said!r} is empty or two lines"
            )
    if runtime.container:
        starting = [
            what
            for given, what in (
                (runtime.image, "an image"),
                (runtime.runtime, "an OCI runtime"),
                (runtime.run_args, "run arguments"),
                (runtime.name_prefix, "a name prefix"),
                (
                    runtime.cpus
                    or runtime.memory
                    or runtime.gpus
                    or runtime.gpu_memory,
                    "what it may hand out",
                ),
                (runtime.max_containers, "a container limit"),
            )
            if given
        ]
        if starting:
            raise ValueError(
                f"{name}: a runtime working in the running container "
                f"{runtime.container} starts none, so it cannot say "
                f"{' or '.join(starting)}"
            )


#: What a placement constraint is, as `docker service create --constraint` takes one: an
#: attribute of a node, compared to a value.
_CONSTRAINT = re.compile(r"[A-Za-z][A-Za-z0-9._/-]*\s*(==|!=)\s*\S.*\Z")

#: What a generic resource is called, as a node advertises one: `NVIDIA-GPU`, `GPU`.
_RESOURCE = re.compile(r"[A-Za-z][A-Za-z0-9._-]*\Z")


@dataclass(frozen=True, slots=True, kw_only=True)
class SwarmRuntime:
    """A docker swarm a service may be created on, and what its tasks may hold of it.

    Every environment on it is a service of one task, which the swarm's scheduler places on
    whichever node has room for what the role reserves -- and which is then reached through
    the docker daemon of that node: the manager's own where the task landed on the manager,
    else over ssh to the node.

    Attributes:
      name: What it is called, which is what an environment on it names.
      endpoint: Where a manager of the swarm is, spelled as :attr:`DockerRuntime.endpoint`
        is: `local` for a swarm this machine manages, else the daemon of one that does.
      tls_dir: For `tcp://`, the directory holding `ca.pem`, `cert.pem` and `key.pem`.
      image: What a task is started from where the flow says nothing. Every node it may land
        on has to be able to pull it.
      run_args: What else `docker service create` is told.
      name_prefix: What the name of a service it creates begins with, before the role's
        name and 8 hex digits; "" for `humanize-<name>`.
      cpus: How many CPUs its tasks may reserve all told, or 0 for as many as the swarm's
        nodes have room for.
      memory: How many bytes of memory, likewise.
      gpu_resource: The generic resource its nodes advertise their GPUs as -- `NVIDIA-GPU` --
        which a role asking for GPUs reserves that many of; "" where it hands out none.
      constraints: Where its tasks may be placed, as `--constraint` takes each:
        `node.labels.gpu==true`, `node.role!=manager`.
      max_tasks: How many tasks it may run at once, or 0 for no limit.
      nodes: How a node is reached, by its host name, where it is not `ssh://<its address>`:
        the name of a saved ssh runtime, or an ssh destination `[user@]host[:port]`.
      workdir: Where an `-e` naming it with no workdir works -- a directory every node it
        may land on has, at the same path.
      fallback: The runtimes an environment an `-e` puts here moves to, in order, where this
        one cannot hold it -- each `<backend>:<name>`.
      made: How it was made, which is :data:`TYPED`.
    """

    backend: ClassVar[str] = SWARM

    name: str
    endpoint: str = "local"
    tls_dir: str = ""
    image: str = ""
    run_args: tuple[str, ...] = ()
    name_prefix: str = ""
    cpus: float = 0.0
    memory: int = 0
    gpu_resource: str = ""
    constraints: tuple[str, ...] = ()
    max_tasks: int = 0
    nodes: Mapping[str, str] = field(default_factory=dict[str, str], hash=False)
    workdir: str = ""
    fallback: tuple[str, ...] = ()
    made: str = TYPED

    def __post_init__(self) -> None:
        named(self.name)
        docker_endpoint(self.endpoint)
        if self.tls_dir and not self.endpoint.startswith("tcp://"):
            raise ValueError(f"{self.name}: TLS certificates require a tcp:// endpoint")
        _text(self.tls_dir, "the TLS directory")
        if self.image and not re.fullmatch(r"[^\s]+", self.image):
            raise ValueError(f"{self.name}: invalid image {self.image!r}")
        for said in self.run_args:
            if set(said) & set("\n\r\0"):
                raise ValueError(
                    f"{self.name}: argument {said!r} cannot contain newlines"
                )
        _prefixed(self.name, self.name_prefix)
        for amount, what in (
            (self.cpus, "CPUs"),
            (self.memory, "memory"),
            (self.max_tasks, "tasks"),
        ):
            if amount < 0:
                raise ValueError(f"{self.name}: {what} cannot be negative: {amount}")
        if self.gpu_resource and not _RESOURCE.match(self.gpu_resource):
            raise ValueError(
                f"{self.name}: invalid generic resource {self.gpu_resource!r}"
            )
        for constraint in self.constraints:
            if not _CONSTRAINT.match(constraint) or set(constraint) & set("\n\r\0"):
                raise ValueError(
                    f"{self.name}: invalid constraint {constraint!r}: expected "
                    "<attribute>==<value> or <attribute>!=<value>"
                )
        for node, via in self.nodes.items():
            if not _WORD.match(node):
                raise ValueError(f"{self.name}: invalid node host name {node!r}")
            if not NAMED.match(via) and not destination(via):
                raise ValueError(
                    f"{self.name}: node {node}: {via!r} is neither a saved ssh host "
                    "nor [user@]host[:port]"
                )
        _workdir(self.workdir)
        _falls_back(SWARM, self.name, self.fallback)
        if self.made != TYPED:
            raise ValueError(
                f"{self.name}: made must be {TYPED} for a docker swarm, not {self.made!r}"
            )

    @property
    def at(self) -> Path:
        """The file it is kept in.

        Raises:
          LookupError: Where nothing that keeps runtimes is loaded in this process.
        """
        return _kept()

    def held(self) -> dict[str, Any]:
        """It as it is written down."""
        return {"backend": SWARM, **_fields(self)}


def destination(via: str) -> bool:
    """Whether something is an ssh destination a docker endpoint may be: `[user@]host[:port]`."""
    try:
        docker_endpoint(f"ssh://{via}")
    except ValueError:
        return False
    return True


@dataclass(frozen=True, slots=True, kw_only=True)
class AppleContainerRuntime:
    """This Mac's Apple containers, and how much of the Mac they may have between them.

    Apple's `container` runs each container as a small Linux virtual machine of its own, on
    this Mac and no other: there is no daemon elsewhere to name, and no GPU to hand out.

    Attributes:
      name: What it is called, which is what an environment on it names.
      image: What a container is started from where the flow says nothing.
      run_args: What else `container run` is told.
      cpus: How many CPUs its containers may be given all told, or 0 for as many as the Mac
        has.
      memory: How many bytes of memory, likewise.
      max_containers: How many containers it may run at once, or 0 for no limit.
      workdir: Where an `-e` naming it with no workdir works.
      fallback: The runtimes an environment an `-e` puts here moves to, in order, where this
        one cannot hold it -- each `<backend>:<name>`.
      made: How it was made, which is :data:`TYPED`.
    """

    backend: ClassVar[str] = APPLE_CONTAINER

    name: str
    image: str = ""
    run_args: tuple[str, ...] = ()
    cpus: float = 0.0
    memory: int = 0
    max_containers: int = 0
    workdir: str = ""
    fallback: tuple[str, ...] = ()
    made: str = TYPED

    def __post_init__(self) -> None:
        named(self.name)
        if self.image and not re.fullmatch(r"[^\s]+", self.image):
            raise ValueError(f"{self.name}: invalid image {self.image!r}")
        for said in self.run_args:
            if set(said) & set("\n\r\0"):
                raise ValueError(
                    f"{self.name}: argument {said!r} cannot contain newlines"
                )
        for amount, what in (
            (self.cpus, "CPUs"),
            (self.memory, "memory"),
            (self.max_containers, "containers"),
        ):
            if amount < 0:
                raise ValueError(f"{self.name}: {what} cannot be negative: {amount}")
        _workdir(self.workdir)
        _falls_back(APPLE_CONTAINER, self.name, self.fallback)
        if self.made != TYPED:
            raise ValueError(
                f"{self.name}: made must be {TYPED} for Apple containers, "
                f"not {self.made!r}"
            )

    @property
    def at(self) -> Path:
        """The file it is kept in.

        Raises:
          LookupError: Where nothing that keeps runtimes is loaded in this process.
        """
        return _kept()

    def held(self) -> dict[str, Any]:
        """It as it is written down."""
        return {"backend": APPLE_CONTAINER, **_fields(self)}


#: How long a Slurm job may run, as `--time` takes it: minutes, `MM:SS`, `HH:MM:SS`, or days
#: and a part of one, `D-HH[:MM[:SS]]`; or no limit beyond the partition's.
_TIME = re.compile(
    r"(\d+(:\d{1,2}){0,2}|\d+-\d{1,2}(:\d{1,2}){0,2}|UNLIMITED|INFINITE)\Z"
)

#: A partition, an account or a quality of service: one word Slurm takes as a name.
_SLURM_NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._-]*\Z")


@dataclass(frozen=True, slots=True, kw_only=True)
class SlurmRuntime:
    """The Slurm cluster this machine submits to, and how a job of Humanize's is asked for.

    Every environment on it is a job of its own, submitted with `sbatch` from here and held
    while the environment is, which the cluster places on whichever node has what the role
    asks for -- and which is then reached by `srun` as a step of that job. There is no daemon
    to name: the cluster is the one this machine's `sbatch` submits to.

    Attributes:
      name: What it is called, which is what an environment on it names.
      partition: The partition a job is submitted to, or "" for the cluster's default.
      account: The account a job is charged to, or "" for the user's default.
      qos: Its quality of service, or "" for the default.
      time: How long a job may run, as `--time` takes it, or "" for the partition's default.
      constraint: The node features a job needs, as `--constraint` takes them, or "".
      python: A Python of at least 3.12 on its nodes, absolute or under `~/`, for a cluster
        whose nodes have none; "" for whatever they have.
      via: `srun` or `tcp`, accepted and not used: the coganchor controller picks the edge
        to a job's node itself.
      run_args: What else `sbatch` is told.
      cpus: How many CPUs its jobs may hold all told, or 0 for as many as the cluster gives.
      memory: How many bytes of memory, likewise.
      max_jobs: How many jobs it may have at once, waiting or running, or 0 for no limit.
      max_wait: How many seconds a job may wait for a node before the environment is given
        up on, or 0 for as long as it waits.
      workdir: Where an `-e` naming it with no workdir works -- a directory every node a job
        may land on has, at the same path.
      fallback: The runtimes an environment an `-e` puts here moves to, in order, where this
        one cannot hold it -- each `<backend>:<name>`.
      made: How it was made, which is :data:`TYPED`.
    """

    backend: ClassVar[str] = SLURM

    name: str
    partition: str = ""
    account: str = ""
    qos: str = ""
    time: str = ""
    constraint: str = ""
    python: str = ""
    via: str = "srun"
    run_args: tuple[str, ...] = ()
    cpus: float = 0.0
    memory: int = 0
    max_jobs: int = 0
    max_wait: int = 0
    workdir: str = ""
    fallback: tuple[str, ...] = ()
    made: str = TYPED

    def __post_init__(self) -> None:
        named(self.name)
        for value, what in (
            (self.partition, "partition"),
            (self.account, "account"),
            (self.qos, "quality of service"),
        ):
            if value and not _SLURM_NAME.match(value):
                raise ValueError(f"{self.name}: invalid {what} {value!r}")
        if self.time and not _TIME.match(self.time):
            raise ValueError(
                f"{self.name}: invalid time {self.time!r}: expected minutes, MM:SS, "
                "HH:MM:SS or D-HH[:MM[:SS]]"
            )
        if self.constraint and (
            self.constraint.startswith("-") or not re.fullmatch(r"\S+", self.constraint)
        ):
            raise ValueError(f"{self.name}: invalid constraint {self.constraint!r}")
        if self.via not in ("srun", "tcp"):
            raise ValueError(f"{self.name}: via must be srun or tcp, not {self.via!r}")
        _text(self.python, "the Python")
        if self.python and not self.python.startswith(("/", "~/")):
            raise ValueError(
                f"{self.name}: the Python {self.python!r} must be absolute or under ~/"
            )
        for said in self.run_args:
            if set(said) & set("\n\r\0"):
                raise ValueError(
                    f"{self.name}: argument {said!r} cannot contain newlines"
                )
        for amount, what in (
            (self.cpus, "CPUs"),
            (self.memory, "memory"),
            (self.max_jobs, "jobs"),
            (self.max_wait, "the wait"),
        ):
            if amount < 0:
                raise ValueError(f"{self.name}: {what} cannot be negative: {amount}")
        _workdir(self.workdir)
        _falls_back(SLURM, self.name, self.fallback)
        if self.made != TYPED:
            raise ValueError(
                f"{self.name}: made must be {TYPED} for a Slurm cluster, not {self.made!r}"
            )

    @property
    def at(self) -> Path:
        """The file it is kept in.

        Raises:
          LookupError: Where nothing that keeps runtimes is loaded in this process.
        """
        return _kept()

    def held(self) -> dict[str, Any]:
        """It as it is written down."""
        return {"backend": SLURM, **_fields(self)}


@dataclass(frozen=True, slots=True, kw_only=True)
class BackendRuntime:
    """A runtime of an env backend other than the five above: whatever its own Config takes.

    Its fields are the backend's, and only the backend knows them: they are kept as they
    were written, and checked by its Config where it is opened or checked.

    Attributes:
      backend: The backend's id, as `-e <backend>@<name>/<workdir>` names it.
      name: What it is called.
      config: Its fields but `fallback`, as JSON holds them.
      fallback: The runtimes an environment an `-e` puts here moves to, in order, where this
        one cannot hold it -- each `<backend>:<name>`.
    """

    backend: str
    name: str
    config: Mapping[str, Any] = field(default_factory=dict[str, Any], hash=False)
    fallback: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not ENV_BACKEND_ID.match(self.backend):
            raise ValueError(f"{self.backend!r} is not an env backend id")
        if self.backend == _LOCAL:
            raise ValueError(f"{self.name}: local has no runtimes")
        if self.backend in BACKENDS:
            raise ValueError(
                f"{self.name}: a {self.backend} runtime is a "
                f"{_KINDS[self.backend].__name__}, not a BackendRuntime"
            )
        named(self.name)
        _falls_back(self.backend, self.name, self.fallback)
        for key in self.config:
            if key in ("backend", "name", "fallback"):
                raise ValueError(f"{self.name}: {key} is no field of its config")

    @property
    def workdir(self) -> str:
        """Where an `-e` naming it with no workdir works: its config's `workdir`, if a path."""
        said = self.config.get("workdir")
        return said if isinstance(said, str) else ""

    @property
    def at(self) -> Path:
        """The file it is kept in.

        Raises:
          LookupError: Where nothing that keeps runtimes is loaded in this process.
        """
        return _kept()

    def held(self) -> dict[str, Any]:
        """It as it is written down."""
        return {
            "backend": self.backend,
            "name": self.name,
            **self.config,
            "fallback": list(self.fallback),
        }


def backend_runtime(backend: str, name: str, **fields: Any) -> BackendRuntime:
    """A runtime of an env backend other than the five above, checked, and written nowhere.

    Args:
      backend: The backend's id.
      name: What it is called.
      **fields: Its fields, as :meth:`BackendRuntime.held` writes them: `fallback` a list of
        strings, every other one the backend's.

    Raises:
      ValueError: For an id no backend may have, one of the five above, a name no runtime may
        have, or a fallback that is not a list of `<backend>:<name>`.
    """
    fallback = fields.pop("fallback", ())
    if not isinstance(fallback, (list, tuple)):
        raise ValueError(f"{name}: fallback cannot be {fallback!r}")  # noqa: TRY004
    return BackendRuntime(
        backend=backend,
        name=name,
        config=fields,
        fallback=tuple(str(one) for one in cast("Iterable[Any]", fallback)),
    )


#: One runtime, of whichever backend.
type Runtime = (
    SSHRuntime | DockerRuntime | SwarmRuntime | AppleContainerRuntime | SlurmRuntime
)


#: The record of each of the five backends whose runtimes Humanize still reads itself.
_KINDS: Mapping[str, type[Runtime]] = {
    SSH: SSHRuntime,
    DOCKER: DockerRuntime,
    SWARM: SwarmRuntime,
    APPLE_CONTAINER: AppleContainerRuntime,
    SLURM: SlurmRuntime,
}


def _fields(runtime: Runtime) -> dict[str, Any]:
    """Every field of one, as JSON holds it."""
    held: dict[str, Any] = {}
    for one in dataclasses.fields(runtime):
        value: object = getattr(runtime, one.name)
        if isinstance(value, tuple):
            value = [str(each) for each in cast("tuple[object, ...]", value)]
        elif one.name in _MAPPINGS:
            value = dict(cast("Mapping[str, str]", value))
        held[one.name] = value
    return held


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


def new(backend: str, name: str, **fields: Any) -> Runtime:
    """One runtime, checked, and written nowhere.

    Args:
      backend: :data:`SSH`, :data:`DOCKER`, :data:`SWARM`, :data:`APPLE_CONTAINER` or
        :data:`SLURM`.
      name: What it is called.
      **fields: The rest of it, by field -- as :meth:`SSHRuntime.held` writes them, lists and
        numbers as JSON has them.

    Returns:
      It.

    Raises:
      ValueError: If it is not a runtime of that backend: a field it has not got, or a
        value it cannot take.
    """
    if backend not in BACKENDS:
        raise ValueError(f"{backend!r} is not a runtime backend: {', '.join(BACKENDS)}")
    kind = _KINDS[backend]
    known = {one.name: one for one in dataclasses.fields(kind)}
    given: dict[str, Any] = {"name": name}
    for key, value in fields.items():
        if key not in known or key == "name":
            raise ValueError(f"{name}: unknown {backend} host setting {key!r}")
        given[key] = _typed(key, known[key].default, value, name)
    return kind(**given)


def _typed(key: str, default: object, value: object, name: str) -> object:
    """One field's value, as the field holds it.

    Raises:
      ValueError: For one of another type.
    """
    wrong = ValueError(f"{name}: {key} cannot be {value!r}")
    if key in _MAPPINGS:
        if not isinstance(value, dict):
            raise wrong
        return {str(k): str(v) for k, v in cast("dict[Any, Any]", value).items()}
    if isinstance(default, tuple):
        if not isinstance(value, (list, tuple)):
            raise wrong
        return tuple(str(one) for one in cast("Iterable[Any]", value))
    if isinstance(value, bool):
        raise wrong
    if isinstance(default, float):
        if not isinstance(value, (int, float)):
            raise wrong
        return float(value)
    if isinstance(default, int):
        if isinstance(value, float) and value.is_integer():
            return int(value)
        if not isinstance(value, int):
            raise wrong
        return value
    if not isinstance(value, str):
        raise wrong
    return value
