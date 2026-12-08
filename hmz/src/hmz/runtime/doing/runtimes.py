"""The runtimes -- the machines a flow's environments may be put on -- and what each has.

A runtime is an ssh host, a docker daemon, a docker swarm, this Mac's Apple containers or the
Slurm cluster this machine submits to, written down under a name, which an `-e` then names
instead of spelling out how it is reached.
The store is :mod:`hmz.coganchor.machines.store` and reading an ssh config is
:mod:`hmz.coganchor.machines.sshconfig`; both are reached from here, and so is asking one of
them what it has -- which is the ssh probe a run itself makes, a swarm manager's `docker info`
and `docker node ls`, `container system status`, or the cluster's `sinfo`; or, for a backend
that is an env backend package -- docker's among them -- the package's own check, in the host
it runs in -- so that a runtime written down one way is one every way in offers a moment
later, and checked the same way wherever it is checked from.
"""

from __future__ import annotations

import json
import os
import subprocess
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, cast

from hmz.model import machines

if TYPE_CHECKING:
    from collections.abc import Iterable

    from hmz.envbackends import Check
    from hmz.model.machines import (
        AppleContainerRuntime,
        Runtime,
        SlurmRuntime,
        SSHHost,
        SSHRuntime,
        SwarmRuntime,
    )
    from hmz.runtime.backending.finding import Backend

__all__ = ["Checked", "Runtimes"]

#: How long a runtime is given to answer when it is checked.
CHECKING = 30.0

#: How long beyond that an env backend's host is given to start and carry the check: a
#: backend checks a runtime in its own time, the host's being no part of it.
_HOSTING = 15.0


@dataclass(frozen=True, slots=True)
class Checked:
    """What a runtime said when it was asked what it has.

    Attributes:
      reached: Whether it answered at all.
      said: Why it did not, in its own words, or "" where it did.
      home: Where the login's home is, for an ssh host.
      cpus: How many CPUs it has.
      memory: How many bytes of memory.
      gpus: Its GPUs, by device id: every one it lists, answering or not.
      usable: Those of `gpus` that answer, for a docker daemon whose host could be asked
        which do; None where nobody could ask.
      gpu_memory: The bytes the smallest of those GPUs has, or 0 where nothing said.
      runtimes: The OCI runtimes a docker daemon offers, its default first.
      version: The docker daemon's version, Apple's container system's, or Slurm's.
      short: What the runtime was written down as handing out and it has not got.
      nodes: A swarm's nodes that may be given a task -- ready, and not drained or paused --
        or a Slurm partition's that may be given a job -- up, and neither drained nor down
        --, each by its host name; `cpus` and `memory` are what those have all told.
    """

    reached: bool
    said: str = ""
    home: str = ""
    cpus: float = 0.0
    memory: int = 0
    gpus: tuple[str, ...] = ()
    usable: tuple[str, ...] | None = None
    gpu_memory: int = 0
    runtimes: tuple[str, ...] = ()
    version: str = ""
    short: tuple[str, ...] = ()
    nodes: tuple[str, ...] = ()


class Runtimes:
    """Every runtime there is, how to make one, and asking one what it has.

    A runtime is an ssh host, a docker daemon, a docker swarm, this Mac's Apple containers or
    the Slurm cluster this machine submits to, saved under a name: used as an environment when
    an `-e` names it, and moved off down its `fallback` -- other runtimes, each
    `<backend>:<name>` -- where it cannot hold one.
    """

    def kinds(self) -> list[str]:
        """Every backend an environment can be put on, as `-e` spells each, `local` first."""
        from hmz.flows import EnvBackendKind

        return [kind.value for kind in EnvBackendKind]

    def all(self, backend: str = "") -> list[Runtime]:
        """Every runtime, or one backend's: by backend, then by name."""
        from hmz.coganchor.machines import store

        return store.runtimes(backend)

    def find(self, backend: str, name: str) -> Runtime | None:
        """The runtime of that backend under that name, or None."""
        from hmz.coganchor.machines import store

        return store.find(backend, name)

    def saved(self, backend: str, name: str) -> bool:
        """Whether one is written down under that name, whether or not it reads.

        Raises:
          ValueError: If the backend is not `ssh`, `docker`, `swarm`, `apple-container` or
            `slurm`, or the name is not one a runtime may have -- which is what asks it of a
            name before it is made.
        """
        from hmz.coganchor.machines import store

        return store.saved(backend, name)

    def new(self, backend: str, name: str, **fields: Any) -> Runtime:
        """One runtime, checked, and written nowhere.

        Args:
          backend: `ssh`, `docker`, `swarm`, `apple-container` or `slurm`.
          name: What it is to be called.
          **fields: The rest of it, by field, as `held()` writes them.

        Returns:
          It, for :meth:`add` or :meth:`write`.

        Raises:
          ValueError: For a field that backend has not got, or a value it cannot take.
        """
        return machines.new(backend, name, **fields)

    def add(self, runtime: Runtime) -> Runtime:
        """Writes a new runtime down.

        Raises:
          ValueError: If there is one of that backend under that name already.
          OSError: If it cannot be written.
        """
        from hmz.coganchor.machines import store

        return store.add(runtime)

    def write(self, runtime: Runtime) -> Runtime:
        """Writes a runtime down, whole, over whatever was under its name.

        Raises:
          OSError: If it cannot be written.
        """
        from hmz.coganchor.machines import store

        return store.write(runtime)

    def remove(self, backend: str, name: str) -> bool:
        """Takes one away, and says whether there was one.

        Raises:
          ValueError: If the backend or the name is not one there could be.
        """
        from hmz.coganchor.machines import store

        return store.remove(backend, name)

    def hosts(self, config: str | os.PathLike[str] | None = None) -> list[SSHHost]:
        """Every host an ssh config names, each as `ssh -G` resolves it: what may be imported.

        Args:
          config: The config file, or None for the user's own.

        Raises:
          OSError: If there is no `ssh`, or it cannot read the config.
        """
        from hmz.coganchor.machines import sshconfig

        return sshconfig.hosts(config)

    def import_ssh(
        self,
        config: str | os.PathLike[str] | None = None,
        names: Iterable[str] | None = None,
        *,
        update: bool = False,
    ) -> list[SSHRuntime]:
        """Writes an ssh runtime down for each host an ssh config names.

        Args:
          config: The config file, or None for the user's own.
          names: The hosts to import, by their `Host`, or None for all of them.
          update: Whether to write over one of that name already there.

        Returns:
          What was written, in the order the config names them.

        Raises:
          ValueError: If `names` names a host the config does not.
          OSError: If one cannot be written.
        """
        from hmz.coganchor.machines import store

        return store.imports(config, names, update=update)

    def resolve(self, runtime: SSHRuntime) -> SSHHost:
        """What `ssh` makes of an ssh runtime -- machine, login, port, keys -- reaching nothing.

        Raises:
          OSError: If there is no `ssh`, or it cannot read the config it is told to.
        """
        from hmz.coganchor.machines import sshconfig
        from hmz.coganchor.transport import ssh_flags

        port = ("-p", str(runtime.port)) if runtime.port else ()
        return sshconfig.resolve(
            runtime.login(),
            (*ssh_flags(runtime.settings()), *port),
            alias=runtime.name,
        )

    def check(self, runtime: Runtime, seconds: float = CHECKING) -> Checked:
        """Asks a runtime what it has, waiting at most so long for it to answer.

        An ssh host is asked what a run asks one when it is first reached -- its home, CPUs,
        memory and GPUs -- down the road a run takes to it, with nobody to type a password;
        a swarm's manager is asked `docker info`, whether it manages an active swarm, and
        `docker node ls`, which of its nodes may take a task; Apple's container system is
        asked whether it is running, and held up against the Mac; and a Slurm cluster is
        asked `sinfo`, which nodes of its partition may take a job. A runtime of any other
        backend is its env backend package's to check -- a docker daemon is Humanize's own
        `docker` package's, which asks `docker info` and holds what the runtime was written
        down as handing out up against it -- in the host the package runs in.

        Args:
          runtime: The runtime.
          seconds: How long it is given.

        Returns:
          What it said, or why it said nothing -- never raising, even for a runtime that
          can no longer be reached the way it was written down.
        """
        from hmz.model.machines import (
            AppleContainerRuntime,
            SlurmRuntime,
            SSHRuntime,
            SwarmRuntime,
        )

        try:
            if isinstance(runtime, SSHRuntime):
                return _ssh(runtime, seconds)
            if isinstance(runtime, SwarmRuntime):
                return _swarm(runtime, seconds)
            if isinstance(runtime, AppleContainerRuntime):
                return _apple_container(runtime, seconds)
            if isinstance(runtime, SlurmRuntime):
                return _slurm(runtime, seconds)
        except (ValueError, OSError, RuntimeError) as error:
            return Checked(reached=False, said=str(error))
        found = _package(runtime.backend)
        if found is None:
            return Checked(
                reached=False, said=f"there is no env backend {runtime.backend} here"
            )
        return _packaged(found, runtime, seconds)


def _package(backend: str) -> Backend | None:
    """The env backend package a backend's id is answered by, or None for none."""
    from hmz.runtime.backending.finding import named

    try:
        return named(backend)
    except OSError:
        return None


def _packaged(found: Backend, runtime: Runtime, seconds: float) -> Checked:
    """A runtime of an env backend package, asked as the backend checks one.

    Through the host the backend runs in for this process, and given so long: what it found
    is what a check says, the amounts it may hand out among it, and what else it found by
    name -- the version, what it is short of, its GPUs -- where the backend said so.
    """
    import asyncio
    from concurrent.futures import ThreadPoolExecutor

    from hmz.runtime.backending.hosting import hosted
    from hmz.runtime.flowing.environing_backend import config_of

    config = config_of(runtime.held(), runtime.name)

    async def asked() -> Check:
        # Its own time, and the host's to start and answer besides.
        return await asyncio.wait_for(hosted(found).check(config), seconds + _HOSTING)

    def run() -> Check:
        # Not `asyncio.run`, which would wait on a host still starting once given up on.
        loop = asyncio.new_event_loop()
        try:
            return loop.run_until_complete(asked())
        finally:
            loop.close()

    # On a loop of its own, in a thread of its own: this may be called from one running.
    with ThreadPoolExecutor(1) as one:
        try:
            said = one.submit(run).result()
        except TimeoutError:
            return Checked(
                reached=False, said=f"it did not answer within {seconds + _HOSTING:g}s"
            )
        except Exception as error:  # noqa: BLE001 -- whatever it was is why it said nothing
            return Checked(reached=False, said=str(error) or type(error).__name__)
    if not said.ok:
        return Checked(reached=False, said=said.message)
    details = said.details
    has = said.resources

    def listed(key: str) -> tuple[str, ...]:
        value = details.get(key)
        return (
            tuple(str(one) for one in cast("list[Any]", value))
            if isinstance(value, list)
            else ()
        )

    return Checked(
        reached=True,
        home=str(details.get("home") or ""),
        cpus=float(has.cpu_count) if has is not None else 0.0,
        memory=has.memory if has is not None else 0,
        gpus=listed("gpus"),
        usable=listed("usable") if isinstance(details.get("usable"), list) else None,
        gpu_memory=has.gpu_memory if has is not None else 0,
        runtimes=listed("runtimes"),
        version=str(details.get("version") or ""),
        short=listed("short"),
        nodes=listed("nodes"),
    )


def _asked(argv: list[str], seconds: float) -> tuple[int, str, str]:
    """Runs one short command with nobody to answer it, for its status and both streams.

    In a session of its own, so that an `ssh` wanting a password or a host key confirmed has
    no terminal to ask on, and told never to ask a program instead, so that it fails rather
    than waits on nobody.
    """
    try:
        said = subprocess.run(
            argv,
            capture_output=True,
            text=True,
            timeout=seconds,
            stdin=subprocess.DEVNULL,
            start_new_session=True,
            env={**os.environ, "SSH_ASKPASS_REQUIRE": "never"},
            check=False,
        )
    except subprocess.TimeoutExpired:
        return 124, "", f"it did not answer within {seconds:g}s"
    except OSError as error:
        return 127, "", str(error)
    return said.returncode, said.stdout, said.stderr


def _last(said: str, status: int) -> str:
    """The last thing a command said, or its status where it said nothing."""
    lines = [line for line in said.strip().splitlines() if line.strip()]
    return lines[-1].strip() if lines else f"exit status {status}"


def _ssh(runtime: SSHRuntime, seconds: float) -> Checked:
    """An ssh host, asked what a run asks it on the way in."""
    from hmz.coganchor.machines import store
    from hmz.coganchor.transport import Road, Target
    from hmz.flows import EnvConnectionError
    from hmz.runtime.flowing.environing_ssh import PROBE_SCRIPT, facts_of

    road = Road.to(Target.parse(store.target(runtime)))
    status, out, err = _asked(road.line(["/bin/sh", "-c", PROBE_SCRIPT]), seconds)
    if status:
        return Checked(reached=False, said=_last(err, status))
    try:
        facts = facts_of(out)
    except EnvConnectionError as error:
        return Checked(reached=False, said=str(error))
    held = facts.resources
    return Checked(
        reached=True,
        home=str(facts.home),
        cpus=float(held.cpu_count),
        memory=held.memory,
        gpus=tuple(str(one) for one in range(held.gpu_count)),
        gpu_memory=held.gpu_memory,
    )


def _apple_container(saved: AppleContainerRuntime, seconds: float) -> Checked:
    """This Mac's Apple containers, asked `container system status`, and held up against it.

    Raises:
      OSError: If the container system could not be asked, or is not running.
    """
    from hmz.coganchor.machines.apple_container import capacity, status

    said = status(seconds)
    cpus, memory = capacity(said)
    short: list[str] = []
    if saved.cpus > cpus:
        short.append(f"it is to hand out {saved.cpus:g} CPUs and has {cpus:g}")
    if saved.memory > memory:
        short.append(f"it is to hand out {saved.memory} bytes and has {memory}")
    server = said.get("server")
    version = (
        cast("dict[str, Any]", server).get("version")
        if isinstance(server, dict)
        else ""
    )
    return Checked(
        reached=True,
        cpus=cpus,
        memory=memory,
        version=str(version or ""),
        short=tuple(short),
    )


def _swarm(saved: SwarmRuntime, seconds: float) -> Checked:
    """A swarm, asked of its manager: whether it is one, and which of its nodes take a task.

    `docker info` says whether the daemon is in a swarm and may manage it; `docker node ls`
    and `docker node inspect` what each node is and has. What it was written down as handing
    out is held up against what the nodes that may take a task have all told.
    """
    from hmz.coganchor.machines import store
    from hmz.coganchor.machines.swarm import nodes, swarm_of

    began = time.monotonic()
    daemon = store.daemon(saved)
    status, out, err = _asked(daemon.docker("info", "--format", "{{json .}}"), seconds)
    try:
        said: object = json.loads(out) if out.strip() else {}
    except ValueError:
        said = {}
    info = cast("dict[str, Any]", said) if isinstance(said, dict) else {}
    errors = [str(one) for one in cast("list[Any]", info.get("ServerErrors") or [])]
    if status or errors or not info.get("ServerVersion"):
        return Checked(reached=False, said="; ".join(errors) or _last(err, status))
    try:
        swarm_of(info, str(daemon))
        left = seconds - (time.monotonic() - began)
        if left <= 0:
            return Checked(reached=False, said=f"it did not answer within {seconds:g}s")
        listed = nodes(str(daemon), left)
    except OSError as error:
        return Checked(reached=False, said=str(error))
    ready = [one for one in listed if one.ready]
    cpus = sum(one.cpus for one in ready)
    memory = sum(one.memory for one in ready)
    short: list[str] = []
    if not ready:
        short.append("none of its nodes may take a task")
    if saved.cpus > cpus:
        short.append(f"it is to hand out {saved.cpus:g} CPUs and has {cpus:g}")
    if saved.memory > memory:
        short.append(f"it is to hand out {saved.memory} bytes and has {memory}")
    if saved.gpu_resource and not any(
        saved.gpu_resource in one.resources for one in ready
    ):
        short.append(f"no node advertises {saved.gpu_resource}")
    return Checked(
        reached=True,
        cpus=cpus,
        memory=memory,
        version=str(info.get("ServerVersion") or ""),
        short=tuple(short),
        nodes=tuple(one.hostname for one in ready),
    )


#: The states of a Slurm node that may be given a job, as `sinfo` names them, less the `~`,
#: `#`, `!`, `%`, `$`, `@` and `^` it adds for a node powered down, powering up or down,
#: rebooting or reserved -- but not the `*` of one that is not responding, which may not.
_TAKING = frozenset(
    {"idle", "mix", "mixed", "alloc", "allocated", "comp", "completing"}
)


def _slurm(saved: SlurmRuntime, seconds: float) -> Checked:
    """A Slurm cluster, asked `sinfo` which nodes of its partition may take a job.

    `sinfo --version` says whether there is a Slurm here to ask at all; the nodes of the
    runtime's partition -- the cluster's default where it names none -- and what each has
    are then held up against what it was written down as handing out.
    """
    began = time.monotonic()
    status, out, err = _asked(["sinfo", "--version"], seconds)
    if status:
        return Checked(reached=False, said=_last(err, status))
    version = out.strip().removeprefix("slurm").strip()
    left = seconds - (time.monotonic() - began)
    if left <= 0:
        return Checked(reached=False, said=f"it did not answer within {seconds:g}s")
    partition = ["--partition", saved.partition] if saved.partition else []
    status, out, err = _asked(
        ["sinfo", "--noheader", "--Node", *partition, "--format", "%N|%c|%m|%t"], left
    )
    if status:
        return Checked(reached=False, said=_last(err, status))
    seen: dict[str, tuple[float, int]] = {}
    for line in out.splitlines():
        name, cpus, memory, state = [*line.strip().split("|"), "", "", "", ""][:4]
        if (
            not name
            or state.endswith("*")
            or state.rstrip("~#!%$@^").lower() not in _TAKING
        ):
            continue
        try:
            seen[name] = (float(cpus), int(memory.rstrip("+")) << 20)
        except ValueError:
            continue
    cpus = sum(one[0] for one in seen.values())
    memory = sum(one[1] for one in seen.values())
    short: list[str] = []
    if not seen:
        short.append(
            f"no node of partition {saved.partition} may take a job"
            if saved.partition
            else "no node of the cluster may take a job"
        )
    if saved.cpus > cpus:
        short.append(f"it is to hand out {saved.cpus:g} CPUs and has {cpus:g}")
    if saved.memory > memory:
        short.append(f"it is to hand out {saved.memory} bytes and has {memory}")
    return Checked(
        reached=True,
        cpus=cpus,
        memory=memory,
        version=version,
        short=tuple(short),
        nodes=tuple(sorted(seen)),
    )
