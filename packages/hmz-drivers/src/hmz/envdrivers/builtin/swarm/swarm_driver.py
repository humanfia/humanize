"""A task of its own on a docker swarm: Humanize's own `swarm` env driver.

One service of one task per environment a run is given, created on the swarm a swarm runtime
names -- the swarm this machine manages where `-e swarm/<path>` names no runtime -- from the
image the role declares, else the runtime's, else :data:`IMAGE`. The swarm's scheduler puts it
on whichever node has room for the CPUs, memory and GPUs the role declares, which it reserves
and is limited to; the workdir is the path it has on that node, bind-mounted at that path.

Once it is running it is a container like any other, and the sandbox says so: its target is
`docker://<container>@<daemon>`, the daemon being the one of the node it landed on -- the
manager's own where it landed on the manager, the one the runtime's `nodes` names for that
node's host, and the node's over ssh otherwise -- which coganchor reaches as it reaches any
container.

What the runtime may hand out -- how many tasks, how many CPUs and bytes all told, and GPUs as
a count of the generic resource its nodes advertise them as -- is shared between every run on
this machine by a lock on the runtime (:func:`hmz.envdrivers.sharing.held_async`), and read
off the labels of the services it already runs. A GPU of a swarm is a count of a generic
resource rather than a device by id, which :func:`hmz.envdrivers.sharing.shared` hands out, so
the share is worked out here (:func:`shared`). The lock is held while that is worked out and
the service created, and not while its task waits for a node and comes up: the service counts
against the runtime from the moment it is created, and a run waiting on the swarm's scheduler
must not keep every other run here out of it. Whether a node has room is the scheduler's to
say: a task it leaves pending for want of one is given up on, its service removed, and the run
told what the scheduler said. A run that died without taking its services down leaves them
labelled with its host and pid, and the next run on that runtime removes any whose process is
gone. A manager that stops answering is given up on, and a service it goes on to create after
all is removed by its name.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import math
import re
import secrets
import shutil
import socket
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any, cast

from pydantic import Field, JsonValue, model_validator

from hmz.drivers._internal.model import machines
from hmz.envdrivers import (
    Check,
    Config,
    EnvConnectionError,
    EnvUnavailable,
    OpenRequest,
    Resources,
    ResourceUnmet,
    Sandbox,
    hints,
)
from hmz.envdrivers._leaving import LeftUpError
from hmz.envdrivers._owner import owner
from hmz.envdrivers._threads import over, to_its_end
from hmz.envdrivers.sharing import (
    HOST,
    PID,
    PROVIDER,
    ROLE,
    allocation,
    held_async,
    here,
    stale,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Mapping, Sequence

    from hmz.coganchor.machines import Allocation, Swarm
    from hmz.coganchor.transport import Endpoint

__all__ = ["IMAGE", "LOCAL", "Share", "SwarmConfig", "SwarmDriver", "shared"]

_log = logging.getLogger(__name__)

#: The runtime the swarm this machine manages is named by, where none is written down.
LOCAL = "local"

#: What a task is started from where neither the role nor the runtime says.
IMAGE = "python:3.12-slim"

#: The driver's id, which its lock and its messages are named by.
SWARM = "swarm"

#: What no value of a runtime may hold: a value of one line is passed to `docker` as one word.
_LINES = frozenset("\n\r\0")

#: A host name `ssh` takes as one word, never read as an option.
_WORD = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._%+-]*\Z")

#: What a service's name may start with in place of Humanize's own: one word of letters,
#: digits, dashes and underscores, from a letter or a digit to a letter or a digit.
_PREFIX = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9_-]*[A-Za-z0-9])?\Z")

#: How long a name prefix may be: what the 63 characters a swarm takes in a service's name
#: leave once the dash and the 8 hex digits every name ends with are added.
_PREFIX_MAX = 63 - len("-01234567")

#: What a placement constraint is, as `docker service create --constraint` takes one: an
#: attribute of a node, compared to a value.
_CONSTRAINT = re.compile(r"[A-Za-z][A-Za-z0-9._/-]*\s*(==|!=)\s*\S.*\Z")

#: What a generic resource is called, as a node advertises one: `NVIDIA-GPU`, `GPU`.
_RESOURCE = re.compile(r"[A-Za-z][A-Za-z0-9._-]*\Z")

#: How long a manager is given to answer each question asked of it while its runtime is held.
_ASKING = 60.0

#: How long a runtime is given to answer when it is checked.
_CHECKING = 30.0


class SwarmConfig(Config):
    """A docker swarm a service may be created on, and what its tasks may hold of it.

    Exactly what `runtimes.swarm.<name>` has always held, read and refused as it always was,
    but for what is Humanize's own -- the workdir and the fallback list -- which never reaches
    a driver.

    Attributes:
      endpoint: Where a manager of the swarm is: `local` for a swarm this machine manages,
        else the daemon of one that does, spelled as a docker runtime's is.
      tls_dir: For `tcp://`, the directory holding `ca.pem`, `cert.pem` and `key.pem`.
      image: What a task is started from where the flow says nothing.
      run_args: What else `docker service create` is told.
      name_prefix: What a service's name begins with, before the role's name and 8 hex
        digits; "" for `humanize-<name>`.
      cpus: How many CPUs its tasks may reserve all told, or 0 for as many as its nodes have.
      memory: How many bytes of memory, likewise.
      gpu_resource: The generic resource its nodes advertise their GPUs as, or "" for none.
      constraints: Where its tasks may be placed, as `--constraint` takes each.
      max_tasks: How many tasks it may run at once, or 0 for no limit.
      nodes: How a node is reached, by its host name, where it is not `ssh://<its address>`:
        a saved ssh runtime's name, or an ssh destination `[user@]host[:port]`.
      made: How it was made: `typed`, as every swarm runtime is.
    """

    endpoint: str = Field(
        default="local", json_schema_extra=hints(label="Manager", order=0)
    )
    tls_dir: str = Field(
        default="", json_schema_extra=hints(label="TLS directory", order=1, file=True)
    )
    image: str = Field(default="", json_schema_extra=hints(label="Image", order=2))
    run_args: tuple[str, ...] = Field(
        default=(), json_schema_extra=hints(label="Run arguments", order=3)
    )
    name_prefix: str = Field(
        default="", json_schema_extra=hints(label="Name prefix", order=4, advanced=True)
    )
    cpus: float = Field(default=0.0, json_schema_extra=hints(label="CPUs", order=5))
    memory: int = Field(default=0, json_schema_extra=hints(label="Memory", order=6))
    gpu_resource: str = Field(
        default="", json_schema_extra=hints(label="GPU resource", order=7)
    )
    constraints: tuple[str, ...] = Field(
        default=(), json_schema_extra=hints(label="Constraints", order=8)
    )
    max_tasks: int = Field(default=0, json_schema_extra=hints(label="Tasks", order=9))
    nodes: dict[str, str] = Field(
        default_factory=dict[str, str], json_schema_extra=hints(label="Nodes", order=10)
    )
    made: str = Field(default=machines.TYPED, json_schema_extra={"readOnly": True})

    @model_validator(mode="after")
    def _checked(self) -> SwarmConfig:
        """Refuses what a swarm runtime written down has always been refused for.

        Raises:
          ValueError: Saying what is wrong, as the settings page always said it.
        """
        name = self.name or LOCAL
        machines.named(name)
        machines.docker_endpoint(self.endpoint)
        if self.tls_dir and not self.endpoint.startswith("tcp://"):
            raise ValueError(f"{name}: TLS certificates require a tcp:// endpoint")
        if set(self.tls_dir) & {*_LINES, '"'}:
            raise ValueError(
                f"the TLS directory {self.tls_dir!r} cannot contain newlines or quotes"
            )
        if self.image and not re.fullmatch(r"[^\s]+", self.image):
            raise ValueError(f"{name}: invalid image {self.image!r}")
        for said in self.run_args:
            if set(said) & _LINES:
                raise ValueError(f"{name}: argument {said!r} cannot contain newlines")
        if self.name_prefix and not _PREFIX.match(self.name_prefix):
            raise ValueError(
                f"{name}: invalid name prefix {self.name_prefix!r}: letters, digits, "
                "dashes and underscores, starting and ending with a letter or a digit"
            )
        if len(self.name_prefix) > _PREFIX_MAX:
            raise ValueError(
                f"{name}: name prefix {self.name_prefix!r} is longer than {_PREFIX_MAX} "
                "characters: with a dash and 8 hex digits after it, a swarm service's "
                "name would be longer than 63"
            )
        for amount, what in (
            (self.cpus, "CPUs"),
            (self.memory, "memory"),
            (self.max_tasks, "tasks"),
        ):
            if amount < 0:
                raise ValueError(f"{name}: {what} cannot be negative: {amount}")
        if self.gpu_resource and not _RESOURCE.match(self.gpu_resource):
            raise ValueError(f"{name}: invalid generic resource {self.gpu_resource!r}")
        for constraint in self.constraints:
            if not _CONSTRAINT.match(constraint) or set(constraint) & _LINES:
                raise ValueError(
                    f"{name}: invalid constraint {constraint!r}: expected "
                    "<attribute>==<value> or <attribute>!=<value>"
                )
        for node, via in self.nodes.items():
            if not _WORD.match(node):
                raise ValueError(f"{name}: invalid node host name {node!r}")
            if not machines.NAMED.match(via) and not machines.destination(via):
                raise ValueError(
                    f"{name}: node {node}: {via!r} is neither a saved ssh host "
                    "nor [user@]host[:port]"
                )
        if self.made != machines.TYPED:
            raise ValueError(
                f"{name}: made must be {machines.TYPED} for a docker swarm, not "
                f"{self.made!r}"
            )
        return self

    def daemon(self) -> Endpoint:
        """The manager, as every `docker` is pointed at it.

        Raises:
          ValueError: For `ssh:<name>` naming no saved ssh runtime.
        """
        from hmz.coganchor.machines import store

        return store.daemon_of(self.endpoint, self.tls_dir)


# ---------------------------------------------------------------------------- what is shared


@dataclass(frozen=True, slots=True)
class Share:
    """What one task reserves of its node, which is what it may take of it.

    Attributes:
      cpus: CPUs, or None for none reserved and no limit.
      memory: Bytes of memory, likewise.
      gpus: GPUs: how many of the runtime's generic resource it reserves.
    """

    cpus: float | None
    memory: int | None
    gpus: int


def shared(
    config: SwarmConfig | None,
    asked: tuple[int, int, int],
    held: Sequence[Allocation],
    *,
    where: str,
    role: str,
) -> Share:
    """What a task for a role reserves out of what is left of a runtime, or why not.

    What is left of the runtime, and not of its nodes: whether a node has room is the
    scheduler's to say once the service is created.

    Args:
      config: The runtime, or None for the swarm this machine manages, which may hand out
        whatever its nodes have room for.
      asked: What the role asks: CPUs, bytes of memory, GPUs.
      held: What each of the runtime's running services already holds.
      where: The runtime, as a message names it: `swarm@<name>`, or `swarm` here.
      role: The role, as a message names it.

    Raises:
      ResourceUnmet: Naming everything that is short, and who holds it.
    """
    cpus, memory, gpus = asked
    short: list[str] = []
    if config is not None and config.max_tasks and len(held) >= config.max_tasks:
        short.append(
            f"{where} runs {len(held)} of the {config.max_tasks} tasks it may"
            + _by(held, lambda _: "one")
        )
    if config is not None and config.cpus:
        holding = [one for one in held if one.cpus]
        free = config.cpus - sum(one.cpus or 0 for one in holding)
        if cpus > free + 1e-9:
            short.append(
                f"{where} has {max(free, 0):g} of {config.cpus:g} CPUs free, and "
                f"{role!r} asks for {cpus}"
                + _by(holding, lambda one: f"{one.cpus:g} CPUs")
            )
    if config is not None and config.memory:
        holding = [one for one in held if one.memory]
        left = config.memory - sum(one.memory or 0 for one in holding)
        if memory > left:
            short.append(
                f"{where} has {_bytes(max(left, 0))} of {_bytes(config.memory)} of "
                f"memory free, and {role!r} asks for {_bytes(memory)}"
                + _by(holding, lambda one: _bytes(one.memory or 0))
            )
    if gpus and (config is None or not config.gpu_resource):
        short.append(
            f"{where} hands out no GPUs, and {role!r} asks for {gpus}: say which generic "
            "resource its nodes advertise them as in the runtime's gpu_resource"
        )
    if short:
        raise ResourceUnmet("; ".join(short))
    return Share(float(cpus) if cpus else None, memory or None, gpus)


def _by(held: Sequence[Allocation], what: Callable[[Allocation], str]) -> str:
    """Who holds what is short, for the end of a message: what each holds, and whose it is."""
    if not held:
        return ""
    said: list[str] = []
    for one in held:
        marks = one.labels
        run = (
            f", pid {marks[PID]} on {marks[HOST]}"
            if PID in marks and HOST in marks
            else ""
        )
        said.append(f"{what(one)} held by {one.name}{run}")
    return f" ({'; '.join(said)})"


def _bytes(amount: int) -> str:
    """An amount of memory, as a person reads one."""
    for unit, size in (("TiB", 1 << 40), ("GiB", 1 << 30), ("MiB", 1 << 20)):
        if amount >= size:
            return f"{amount / size:.3g} {unit}"
    return f"{amount} bytes"


# ------------------------------------------------------------------------------ the driver


@dataclass(frozen=True, slots=True)
class _Up:
    """A task this process brought up: its service, what it reserved, and the sandbox."""

    swarm: Swarm
    share: Share
    box: Sandbox


class SwarmDriver:
    """Tasks of their own on docker swarms, each a service of one task.

    Attributes:
      config: What a swarm runtime is read as.
    """

    config = SwarmConfig

    def __init__(self) -> None:
        """Initializes a driver that has brought nothing up."""
        #: What this process brought up, by the name it was opened under.
        self._up: dict[str, _Up] = {}
        #: The handles of what it took down since: there is nothing to ask of one again.
        self._closed: set[str] = set()
        #: What is being brought up, by that name, however many ask at once.
        self._opening: dict[str, asyncio.Future[Sandbox]] = {}
        #: How many wait on each of those.
        self._waiting: dict[asyncio.Future[Sandbox], int] = {}
        #: What gives up the questions each of those asks.
        self._giving_up: dict[asyncio.Future[Sandbox], threading.Event] = {}

    # --- opening

    async def open(self, config: SwarmConfig, req: OpenRequest) -> Sandbox:
        """Creates a service of one task for a role, and waits for it to be running.

        Raises:
          ResourceUnmet: If the runtime has not got what the role asks left, or no node of
            the swarm took the task.
          EnvUnavailable: If the manager manages no swarm, the workdir is no path of its
            nodes, or the task could not run there.
          EnvConnectionError: If the manager, or the node the task landed on, cannot be asked.
        """
        up = self._up.get(req.name)
        if up is not None:
            return up.box
        from hmz.coganchor.machines import asking

        opening = self._opening.get(req.name)
        if opening is None:
            # Its questions are given up with it, and not with the first who asked for it.
            given_up = threading.Event()
            with asking.until(given_up):
                opening = asyncio.ensure_future(self._opened(config, req, given_up))
            self._opening[req.name] = opening
            self._giving_up[opening] = given_up

            def landed(task: asyncio.Future[Sandbox]) -> None:
                self._giving_up.pop(task, None)
                if self._opening.get(req.name) is task:
                    del self._opening[req.name]

            opening.add_done_callback(landed)
        # Given up by everyone waiting on it, it is given up itself, and waited for till its
        # service is removed: one created for nobody is not left holding its share.
        self._waiting[opening] = self._waiting.get(opening, 0) + 1
        try:
            return await asyncio.shield(opening)
        except asyncio.CancelledError:
            if opening.done() and not opening.cancelled() and not opening.exception():
                return opening.result()  # up already, for whoever asked to close
            if self._waiting[opening] == 1 and not opening.done():
                # Asked again under that name meanwhile, another is opened.
                self._opening.pop(req.name, None)
                self._giving_up[opening].set()
                opening.cancel()
                await over(opening)
                if not opening.cancelled():
                    left = opening.exception()
                    if isinstance(left, LeftUpError):
                        raise left from None
            raise
        finally:
            self._waiting[opening] -= 1
            if not self._waiting[opening]:
                del self._waiting[opening]

    async def _opened(
        self, config: SwarmConfig, req: OpenRequest, given_up: threading.Event
    ) -> Sandbox:
        """Creates the service holding the runtime, then waits for its task without it."""
        from hmz.coganchor.transport import Target

        provider = config.name or LOCAL
        where = f"swarm@{config.name}" if config.name else "swarm"
        try:
            endpoint = config.daemon()
        except ValueError as error:
            raise EnvUnavailable(f"{where}: {error}") from error
        workdir = _workdir(req.workdir, endpoint)
        name = _called(provider, req.role, config.name_prefix)
        progress = req.progress or _unheard
        progress(f"creating the service {name} on {where}")
        async with held_async(SWARM, provider):
            made = asyncio.ensure_future(
                asyncio.to_thread(
                    self._submitted, config, req, endpoint, name, workdir, where
                )
            )
            try:
                swarm, share = await asyncio.shield(made)
            except asyncio.CancelledError as error:
                await over(made)
                failed = made.exception()
                if isinstance(failed, LeftUpError):
                    raise LeftUpError(failed.box, str(failed), error) from None
                if failed is None:
                    late, _ = made.result()
                    why = await asyncio.to_thread(late.stop)
                    if why is not None:
                        box = _left(endpoint, name, workdir)
                        raise LeftUpError(box, why, error) from None
                raise
        progress(f"waiting for a node of {where} to take {name}")
        started = asyncio.ensure_future(
            asyncio.to_thread(_started, swarm, where, given_up)
        )
        try:
            await asyncio.shield(started)
        except (Exception, asyncio.CancelledError) as error:
            # Its service gone, what waits for its task ends by itself, unheard.
            given_up.set()
            started.add_done_callback(lambda one: one.cancelled() or one.exception())
            why = await asyncio.to_thread(swarm.stop)
            if why is not None:
                box = _left(endpoint, name, workdir)
                raise LeftUpError(box, why, error) from error
            raise
        placed = swarm.placed
        if placed is None:  # pragma: no cover -- `start` returned, so it landed
            swarm.stop()
            raise EnvUnavailable(f"{where}: the task of {name} landed nowhere")
        progress(f"{name} is running on {placed.node.hostname or placed.node.id}")
        given: dict[str, int] = {"gpu_count": share.gpus}
        if share.cpus:
            given["cpu_count"] = max(1, math.floor(share.cpus))
        if share.memory:
            given["memory"] = share.memory
        if not share.gpus:
            given["gpu_memory"] = 0
        box = Sandbox(
            handle=_handle(endpoint, name),
            target=Target.parse(
                f"docker://{placed.container}@{placed.daemon}"
            ).describe(),
            workdir=str(workdir),
            resources=Resources(**given),
        )
        self._up[req.name] = _Up(swarm, share, box)
        return box

    def _submitted(
        self,
        config: SwarmConfig,
        req: OpenRequest,
        endpoint: Endpoint,
        name: str,
        workdir: PurePosixPath,
        where: str,
    ) -> tuple[Swarm, Share]:
        """Works out the task's share and creates its service, the runtime held by the caller.

        Raises:
          ResourceUnmet: If the runtime has not got what the role asks left.
          EnvUnavailable: If the manager manages no swarm, or the service cannot be created.
          EnvConnectionError: If the manager cannot be asked.
          LeftUpError: If any of those, and the service may be there all the same.
        """
        from hmz.coganchor.machines import SwarmConfig as Making
        from hmz.coganchor.machines import info
        from hmz.coganchor.machines.swarm import services, swarm_of

        provider = config.name or LOCAL
        if shutil.which("docker") is None:
            raise EnvUnavailable(f"{where}: docker was not found on this machine")
        try:
            told = info(str(endpoint), _ASKING)
        except OSError as error:
            raise EnvConnectionError(
                f"could not connect to {where}: {error}"
            ) from error
        try:
            swarm_of(told, where)
        except OSError as error:
            raise EnvUnavailable(str(error)) from error
        try:
            held = services(str(endpoint), {PROVIDER: provider}, seconds=_ASKING)
        except OSError as error:
            raise EnvConnectionError(
                f"could not connect to {where}: {error}"
            ) from error
        # What runs that died left was taken down by `sweep`, which hmz asks for first --
        # but not from a host started again after one of its process's ended, whose
        # services, labelled with that host, are a run's still: so they all count here.
        live = held
        stored = config if config.name else None
        share = shared(
            stored,
            (req.cpu_count, req.memory, req.gpu_count),
            live,
            where=where,
            role=req.role or "the environment",
        )
        ours = (PROVIDER, ROLE, HOST, PID, "humanize")
        try:
            swarm = Making(
                image=req.image or config.image or IMAGE,
                workspace=str(workdir),
                endpoint=str(endpoint),
                name=name,
                cpus=share.cpus,
                memory=share.memory,
                generic=(
                    ((config.gpu_resource, share.gpus),)
                    if share.gpus and config.gpu_resource
                    else ()
                ),
                constraints=config.constraints,
                nodes=_nodes(config, where),
                traced="ptrace" in req.needs,
                run_args=config.run_args,
                labels={
                    **{
                        key: value
                        for key, value in req.labels.items()
                        if key not in ours
                    },
                    PROVIDER: provider,
                    ROLE: req.role,
                    HOST: socket.gethostname(),
                    PID: str(owner()),
                },
            ).create()
        except ValueError as error:
            raise EnvUnavailable(f"{where}: {error}") from error
        why: str | None = None
        try:
            with _told(where):
                try:
                    swarm.submit()
                except Exception as error:
                    why = swarm.stop()
                    if isinstance(error, TimeoutError):
                        why = _unmade(endpoint, name) or why
                    raise
        except Exception as told:
            if why is not None:
                box = _left(endpoint, name, workdir)
                raise LeftUpError(box, why, told) from told
            raise
        return swarm, share

    # --- closing

    async def close(self, sandbox: Sandbox) -> None:
        """Removes a task's service, leaving its workdir; one already gone is closed.

        Raises:
          EnvConnectionError: If it may still be there. It may be closed again.
        """
        if sandbox.handle in self._closed:
            return
        for key, up in list(self._up.items()):
            if up.box.handle == sandbox.handle:
                del self._up[key]
                why = await to_its_end(asyncio.to_thread(up.swarm.stop))
                if why is not None:
                    # From here on it is found by the name its handle says.
                    raise EnvConnectionError(f"{sandbox.handle} may still be up: {why}")
                self._closed.add(sandbox.handle)
                return
        try:
            said = cast("dict[str, Any]", json.loads(sandbox.handle))
            from hmz.coganchor.transport import Endpoint

            endpoint = Endpoint.parse(str(said["endpoint"]))
            service = str(said["service"])
        except (ValueError, KeyError, TypeError):
            return  # no handle of this driver's: nothing of it to take down
        why = await to_its_end(asyncio.to_thread(_removed, endpoint, service))
        if why is not None:
            raise EnvConnectionError(f"{sandbox.handle} may still be up: {why}")

    async def sweep(self, config: SwarmConfig) -> None:
        """Removes the services runs on this host left on a runtime whose process is gone.

        What :meth:`open` does anyway, holding the runtime, before it works out a share: done
        here too for a runtime somebody opens nothing on.
        """
        from hmz.coganchor.machines import asking
        from hmz.coganchor.machines.swarm import services

        try:
            endpoint = config.daemon()
        except ValueError:
            return
        provider = config.name or LOCAL

        def swept() -> None:
            if shutil.which("docker") is None:
                return
            try:
                held = services(str(endpoint), {PROVIDER: provider}, seconds=_ASKING)
            except OSError:
                return
            for one in held:
                asking.goes_on()
                if stale(allocation(one.name, one.labels)) and (
                    why := _removed(endpoint, one.name)
                ):
                    _log.warning(
                        "%s, which a dead run left, may still be up: %s", one.name, why
                    )

        async with held_async(SWARM, provider):
            await to_its_end(asyncio.to_thread(swept))

    # --- checking

    async def check(self, config: SwarmConfig) -> Check:
        """A swarm, asked of its manager: whether it is one, and which nodes take a task.

        `docker info` says whether the daemon is in a swarm and may manage it; `docker node
        ls` and `docker node inspect` what each node is and has. What it was written down as
        handing out is held up against what the nodes that may take a task have all told:
        what it has not got is why it is not usable, its resources being what was found.
        """
        try:
            return await to_its_end(asyncio.to_thread(_checked, config, _CHECKING))
        except (ValueError, OSError, RuntimeError) as error:
            return Check(ok=False, message=str(error))


def _checked(config: SwarmConfig, seconds: float) -> Check:
    """What :meth:`SwarmDriver.check` answers, asked for so long at most."""
    from hmz.coganchor.machines import asking
    from hmz.coganchor.machines.swarm import nodes, swarm_of

    began = time.monotonic()
    daemon = config.daemon()
    try:
        said = asking.run(
            daemon.docker("info", "--format", "{{json .}}"),
            seconds,
            start_new_session=True,
        )
    except TimeoutError:
        return Check(ok=False, message=f"it did not answer within {seconds:g}s")
    except OSError as error:
        return Check(ok=False, message=error.strerror or str(error))
    try:
        read: object = json.loads(said.stdout) if said.stdout.strip() else {}
    except ValueError:
        read = {}
    info = cast("dict[str, Any]", read) if isinstance(read, dict) else {}
    errors = [str(one) for one in cast("list[Any]", info.get("ServerErrors") or [])]
    if said.returncode or errors or not info.get("ServerVersion"):
        last = [line for line in said.stderr.splitlines() if line.strip()]
        return Check(
            ok=False,
            message="; ".join(errors)
            or (last[-1].strip() if last else f"it exited {said.returncode}"),
        )
    try:
        swarm_of(info, str(daemon))
        left = seconds - (time.monotonic() - began)
        if left <= 0:
            return Check(ok=False, message=f"it did not answer within {seconds:g}s")
        listed = nodes(str(daemon), left)
    except OSError as error:
        return Check(ok=False, message=str(error))
    ready = [one for one in listed if one.ready]
    cpus = sum(one.cpus for one in ready)
    memory = sum(one.memory for one in ready)
    short: list[str] = []
    if not ready:
        short.append("none of its nodes may take a task")
    if config.cpus > cpus:
        short.append(f"it is to hand out {config.cpus:g} CPUs and has {cpus:g}")
    if config.memory > memory:
        short.append(f"it is to hand out {config.memory} bytes and has {memory}")
    if config.gpu_resource and not any(
        config.gpu_resource in one.resources for one in ready
    ):
        short.append(f"no node advertises {config.gpu_resource}")
    found = Resources(cpu_count=math.floor(cpus), memory=memory)
    details: dict[str, JsonValue] = {
        "version": str(info.get("ServerVersion") or ""),
        "nodes": [one.hostname for one in ready],
        "short": list(short),
    }
    if short:
        return Check(
            ok=False, message="; ".join(short), resources=found, details=details
        )
    return Check(
        ok=True,
        message=(
            f"docker {info.get('ServerVersion')}: "
            f"{', '.join(one.hostname for one in ready)} may take a task"
        ),
        resources=found,
        details=details,
    )


# ------------------------------------------------------------------------------ helpers


def _unheard(line: str) -> None:
    """Where progress goes that nobody listens for."""
    del line


def _workdir(asked: str, endpoint: Endpoint) -> PurePosixPath:
    """The workdir as every node names it: absolute, `~/...` read as this machine's home.

    Raises:
      EnvUnavailable: For one under a home where the manager is not this machine, whose
        nodes nobody here knows the homes of.
    """
    workdir = PurePosixPath(asked or "~")
    if workdir.is_absolute():
        return workdir
    if not endpoint.here:
        raise EnvUnavailable(
            f"{workdir} is on a remote docker swarm, so it must be an absolute path"
        )
    # Under the home of this machine's user, where the manager is this machine -- whose
    # nodes are then taken to share it.
    return PurePosixPath(Path(str(workdir)).expanduser())


def _called(provider: str, role: str, prefix: str = "") -> str:
    """A name of its own for the service brought up for a role.

    `<prefix>-<role>-<8 hex>`, the prefix being the runtime's `name_prefix` where it says
    one and `humanize-<provider>` otherwise; a role of no name is left out.
    """
    head = (prefix,) if prefix else ("humanize", provider)
    return "-".join(one for one in (*head, role, secrets.token_hex(4)) if one)


def _nodes(config: SwarmConfig, where: str) -> dict[str, str]:
    """The daemon of each node the runtime says how to reach, spelled as an endpoint is.

    Raises:
      EnvUnavailable: For one naming nothing that reaches it.
    """
    from hmz.coganchor.machines import store

    reached: dict[str, str] = {}
    for node, via in config.nodes.items():
        try:
            reached[node] = str(store.daemon_of(store.node_of(via)))
        except ValueError as error:
            raise EnvUnavailable(f"{where}: node {node}: {error}") from error
    return reached


def _started(swarm: Swarm, where: str, given_up: threading.Event) -> None:
    """Waits for a created service's task to be running, saying what went wrong as a run is."""
    if given_up.is_set():
        return  # starting a machine whose service was removed creates another
    with _told(where):
        swarm.start()


@contextlib.contextmanager
def _told(where: str) -> Generator[None]:
    """Says what went wrong creating a task's service, or waiting for it, as a run is told it.

    Raises:
      ResourceUnmet: If no node of the swarm took the task.
      EnvUnavailable: If there is no `docker` here, the service could not be created, its task
        did not run, or the node it landed on has no workdir.
      EnvConnectionError: If the manager, or the node the task landed on, could not be asked
        or did not answer in time.
    """
    from hmz.coganchor.machines.swarm import Unplaced

    try:
        yield
    except Unplaced as error:
        raise ResourceUnmet(f"{where}: {error}") from error
    except TimeoutError as error:
        raise EnvConnectionError(f"could not connect to {where}: {error}") from error
    except FileNotFoundError as error:
        raise EnvUnavailable(
            f"{where}: {error.strerror or error}"
            + (f": {error.filename}" if error.filename else "")
        ) from error
    except (RuntimeError, ValueError) as error:
        raise EnvUnavailable(f"{where}: {error}") from error
    except OSError as error:
        raise EnvConnectionError(f"{where}: {error}") from error


def _handle(endpoint: Endpoint, name: str) -> str:
    """What `close` finds a service by."""
    return json.dumps({"service": name, "endpoint": str(endpoint)})


def _left(endpoint: Endpoint, name: str, workdir: PurePosixPath) -> Sandbox:
    """A service that may be there though nobody was answered it, for `close` to take."""
    return Sandbox(
        handle=_handle(endpoint, name),
        target=f"docker://{name}@{endpoint}",
        workdir=str(workdir),
    )


def _unmade(endpoint: Endpoint, name: str) -> str | None:
    """Removes the service of exactly this name, where this process made it.

    A manager that is slow rather than gone may still make a service after the `docker`
    asking was given up on, and no id came back for it. So it is looked for by its exact name,
    and removed by its id where its labels say it is this user's, from this host and this
    process; anything else of that name is left alone.

    Returns:
      None where none such is there, or why one may still be.
    """
    from hmz.coganchor.machines.swarm import gone

    try:
        said = subprocess.run(
            endpoint.docker("service", "inspect", name),
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
            timeout=_ASKING,
            check=False,
        )
        if said.returncode:
            told = said.stderr.strip() or f"docker exited {said.returncode}"
            return None if any(one in told.lower() for one in gone(name)) else told
        found = cast("list[dict[str, Any]]", json.loads(said.stdout or "[]"))
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        return str(error)
    why = None
    for one in found:
        spec = cast("dict[str, Any]", one.get("Spec") or {})
        named, made = str(spec.get("Name") or ""), str(one.get("ID") or "")
        labels = cast("Mapping[str, str]", spec.get("Labels") or {})
        if named != name or not made:
            continue
        if not here(labels) or labels.get(PID) != str(owner()):
            continue  # somebody else's of the same name, which is not this run's to remove
        why = _removed(endpoint, made)
    return why


def _removed(endpoint: Endpoint, service: str) -> str | None:
    """Removes a service, asking for so long at most.

    Returns:
      None where it is gone, or why it may still be there.
    """
    from hmz.coganchor.machines import asking
    from hmz.coganchor.machines.swarm import gone

    removing = endpoint.docker("service", "rm", service)
    return asking.removed(removing, _ASKING, gone(service))
