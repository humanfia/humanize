"""What a runtime is, written down: the machines a flow's environments may be put on.

A runtime is one machine something can be put on, named by what somebody called it, of one
env driver -- an ssh host, a docker daemon, a docker swarm, this Mac's Apple containers, the
Slurm cluster this machine submits to, or any driver found as a package. Every one is the
same record (:class:`Runtime`): its driver, its name, its config -- whatever that driver's
`Config` reads, which only the driver checks -- and what is Humanize's own beside it, the
workdir an `-e` naming it with none works in and the runtimes it falls back to. Where it is
written down and what it is when it is reached are :mod:`hmz.coganchor.machines.store`'s and
the driver's, which a client asks the daemon.

Here, at the bottom, because every end reads one: the daemon keeps them, the terminal
interface writes one on a form, and the SDK hands them out.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, cast

from .kinds import ENV_DRIVER_ID

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping
    from pathlib import Path

__all__ = [
    "APPLE_CONTAINER",
    "DOCKER",
    "DRIVERS",
    "HUMANIZE",
    "IMPORTED",
    "NAMED",
    "SLURM",
    "SPELLING",
    "SSH",
    "SWARM",
    "TYPED",
    "Machine",
    "Runtime",
    "SSHHost",
    "check_fallback",
    "check_workdir",
    "destination",
    "docker_endpoint",
    "expanded",
    "imported_as",
    "keeps",
    "named",
    "new",
    "respelled",
]

#: The one driver no runtime is for: the machine hmz runs on, which `-e local/...` names.
_LOCAL = "local"

#: Humanize's own env drivers, by the id `-e` gives each.
SSH = "ssh"
DOCKER = "docker"
SWARM = "swarm"
APPLE_CONTAINER = "apple-container"
SLURM = "slurm"

#: The drivers whose runtimes were written down before env drivers were packages: what an
#: `-e` kept from before an `@` was a provider's alone may name
#: (:func:`respelled`). A runtime of any of them is the same record as one of any other
#: driver.
DRIVERS = (SSH, DOCKER, SWARM, APPLE_CONTAINER, SLURM)

#: How what is kept spells an `-e`, written beside it: `2` since an `@` is written before a
#: provider alone. What has no such mark was kept before, and is read through
#: :func:`respelled` -- and only that: `ssh@gpu/x` kept since is the runtime `gpu` whatever
#: becomes of it, where kept before it was the host `ssh` was handed if nothing was saved.
SPELLING = 2

#: How a runtime was made: typed in field by field, or found by its driver's `discover` --
#: as a driver that keeps it in its config says it, under `made`.
TYPED = "typed"
IMPORTED = "imported"

#: What a machine's entry holds that is Humanize's and not its driver's: the workdir an `-e`
#: naming it with none works in, the machines it falls back to, and whether it opts in to
#: automatic selection.
HUMANIZE = ("workdir", "fallback", "auto")

#: Where a harness ran was once a runtime's to say, as `harness` or, earlier, `affinity`: now a
#: flow's, so either is read past where an older Humanize left it, and never written again.
_HARNESS = ("harness", "affinity")

#: What a runtime may be called: one path component, holding nothing a shell or a filesystem
#: reads as something else, which cannot climb out of the directory it names.
NAMED = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*\Z")

#: A host or a login: a word `ssh` takes as one, never read as an option.
_WORD = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._%+-]*\Z")

#: The largest port there is.
_PORT_MAX = 65535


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


def check_workdir(value: str) -> str:
    """A default workdir: absolute, or under the login's home, or none at all, or ValueError."""
    if set(value) & set('\n\r\0"'):
        raise ValueError(f"the workdir {value!r} cannot contain newlines or quotes")
    if value and value != "~" and not value.startswith(("/", "~/")):
        raise ValueError(f"the workdir {value!r} must be absolute or under ~/")
    return value


def check_fallback(driver: str, name: str, fallback: tuple[str, ...]) -> None:
    """Refuses a fallback list that is not one: each a `<driver>:<name>` once, never itself.

    Whether the runtimes it names are there is asked when one is fallen back to, not here: a
    runtime taken away is one an environment cannot be held on, which is a refusal like any
    other, and the list may well be written before the runtimes it names are -- or before the
    env driver they are of is installed.

    Raises:
      ValueError: For an entry that names no driver, or a name no runtime may have; for one
        named twice; and for the runtime itself.
    """
    seen: set[str] = set()
    for one in fallback:
        kind, colon, called = one.partition(":")
        if not colon or not ENV_DRIVER_ID.match(kind) or not NAMED.match(called):
            raise ValueError(
                f"{name}: fallback {one!r} must be <driver>:<name>, the driver an env "
                f"driver's id, as {', '.join(DRIVERS)} are"
            )
        if kind == _LOCAL:
            raise ValueError(
                f"{name}: fallback {one!r} names local, which has no runtimes: the "
                "machine hmz runs on is never fallen back to"
            )
        if (kind, called) == (driver, name):
            raise ValueError(f"{name}: a runtime cannot fall back to itself")
        if one in seen:
            raise ValueError(f"{name}: fallback {one} is named twice")
        seen.add(one)


def respelled(spec: str, saved: Callable[[str, str], bool]) -> str:
    """An `-e` kept from before an `@` was a provider's alone, as `-e` spells it now.

    Which turns on what was saved beside it. `ssh@gpu/x` is the runtime `gpu` where one is
    written down under that name -- read or not -- and otherwise the host `ssh` was handed,
    which `-e` takes in brackets now: `ssh@[gpu]/x`. `docker@local/x`, `swarm@local/x`,
    `apple-container@local/x` and `slurm@local/x` are docker's default here, the swarm this
    machine manages, this Mac's Apple containers and the cluster this machine submits to,
    `docker/x`, `swarm/x`, `apple-container/x` and `slurm/x`, unless a runtime of theirs is
    saved as `local`, which was taken first. `local@/x` is `local/x`.
    For what was kept before :data:`SPELLING` was written beside it -- settings, and the record
    of a run -- and for what a machine calls itself; never for a line, which is refused saying
    the same.

    Args:
      spec: What followed `<role>=`.
      saved: Whether a runtime of a driver is saved beside it under a name, asked only of a
        spec that turns on it; ValueError for a name no runtime may have, which is none.

    Returns:
      The spec as `-e` takes it now: the one given wherever it already was, or is none.
    """
    said = spec.strip()
    cut = min((at for at in (said.find("@"), said.find("/")) if at >= 0), default=-1)
    if cut < 0 or said[cut] != "@":
        return spec  # no provider, which is no `@` to have been read the old way
    driver = said[:cut].strip()
    provider, slash, workdir = said[cut + 1 :].partition("/")
    provider, at = provider.strip(), slash + workdir
    if driver == _LOCAL and not provider and at:
        return f"{driver}{at}"
    if driver not in DRIVERS or not provider or provider.startswith("["):
        return spec
    try:
        if saved(driver, provider):
            return spec
    except ValueError:
        pass  # a name no runtime may have, which a destination like `me@box` is
    if driver == SSH:
        return f"{driver}@[{provider}]{at}"
    return f"{driver}{at}" if provider == "local" else spec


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


@dataclass(frozen=True, slots=True, kw_only=True)
class Runtime:
    """One runtime of an env driver, written down under a name: whatever its `Config` takes.

    Its config is the driver's, and only the driver knows it: kept as it was written, and
    checked by the driver's `Config` -- through the host it runs in -- where it is written,
    opened or checked. What is Humanize's own is beside it.

    Attributes:
      driver: The driver's id, as `-e <driver>@<name>/<workdir>` names it.
      name: What it is called.
      config: Its settings as its driver's `Config` reads them, but its name: every field
        as JSON holds it -- `made` among them, for a driver that keeps it.
      workdir: Where an `-e` naming it with no workdir works, or "" for nowhere said.
      fallback: The runtimes an environment an `-e` puts here moves to, in order, where this
        one cannot hold it -- each `<driver>:<name>`, as `ssh:gpu2` or `docker:box`.
    """

    driver: str
    name: str
    config: Mapping[str, Any] = field(default_factory=dict[str, Any], hash=False)
    workdir: str = ""
    fallback: tuple[str, ...] = ()
    auto: bool = False

    def __post_init__(self) -> None:
        if not ENV_DRIVER_ID.match(self.driver):
            raise ValueError(f"{self.driver!r} is not an env driver id")
        if self.driver == _LOCAL:
            raise ValueError(f"{self.name}: local has no runtimes")
        named(self.name)
        check_workdir(self.workdir)
        check_fallback(self.driver, self.name, self.fallback)
        if not isinstance(self.auto, bool):
            raise ValueError(f"{self.name}: auto cannot be {self.auto!r}")  # noqa: TRY004
        for key in self.config:
            if key in ("driver", "name", *HUMANIZE):
                raise ValueError(f"{self.name}: {key} is no field of its config")

    @property
    def made(self) -> str:
        """How it was made, where its config says: :data:`TYPED`, :data:`IMPORTED`, or ""."""
        said = self.config.get("made")
        return said if isinstance(said, str) else ""

    @property
    def at(self) -> Path:
        """The file it is kept in.

        Raises:
          LookupError: Where nothing that keeps runtimes is loaded in this process.
        """
        return _kept()

    def settings(self) -> dict[str, Any]:
        """Its settings as its driver's `Config` reads them: its config, its name under `name`."""
        return {**self.config, "name": self.name}

    def held(self) -> dict[str, Any]:
        """It as an answer says it: `driver`, `name`, `config`, `workdir`, `fallback` and `auto`."""
        return {
            "driver": self.driver,
            "name": self.name,
            "config": dict(self.config),
            "workdir": self.workdir,
            "fallback": list(self.fallback),
            "auto": self.auto,
        }

    def entry(self) -> dict[str, Any]:
        """It as the settings file keeps it under `machines.<driver>.<name>`.

        Its config's fields, then its workdir where it has one, then its fallback list, then
        `auto = true` where opted in -- the one table every driver's machines are kept as.
        """
        return {
            **self.config,
            **({"workdir": self.workdir} if self.workdir else {}),
            "fallback": list(self.fallback),
            **({"auto": True} if self.auto else {}),
        }


Machine = Runtime


def new(driver: str, name: str, **fields: Any) -> Runtime:
    """One machine, as an entry of the settings file holds it, checked as far as Humanize can.

    What only its driver can check -- each field of its config -- is not checked here.

    Args:
      driver: The driver's id.
      name: What it is called.
      **fields: The entry's fields: `workdir` a string, `fallback` a list of strings, and
        `auto` a boolean (default False), Humanize's own; every other one its config's.
        `harness` and `affinity`, which an older Humanize wrote for its own drivers, are read
        past for those.

    Raises:
      ValueError: For an id no driver may have, `local`, a name no runtime may have, a
        workdir that is not one, or a fallback that is not a list of `<driver>:<name>`.
    """
    fallback = fields.pop("fallback", ())
    if not isinstance(fallback, (list, tuple)):
        raise ValueError(f"{name}: fallback cannot be {fallback!r}")  # noqa: TRY004
    workdir = fields.pop("workdir", "")
    if not isinstance(workdir, str):
        raise ValueError(f"{name}: workdir cannot be {workdir!r}")  # noqa: TRY004
    auto = fields.pop("auto", False) is True
    if driver in DRIVERS:
        for one in _HARNESS:
            fields.pop(one, None)
    return Runtime(
        driver=driver,
        name=name,
        config=fields,
        workdir=workdir,
        fallback=tuple(str(one) for one in cast("Iterable[Any]", fallback)),
        auto=auto,
    )
