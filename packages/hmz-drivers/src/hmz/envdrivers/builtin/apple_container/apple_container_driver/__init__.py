"""This Mac's Apple `container`, as an env driver: a Linux container of its own per environment.

What `-e apple-container[@<runtime>]/<path>` names. Apple's `container` runs each container as a
small Linux virtual machine of this Mac; :meth:`AppleContainerDriver.open` brings one up per
environment a run is given, from the image the role declares -- else the runtime's, else
:data:`IMAGE` -- holding the workdir at the path it has here, and given exactly the CPUs and
memory the role declares as its virtual machine's size. It is reached at its
`apple-container://<name>` target, over coganchor's road: the controller puts an anchor in the
container and starts it with `container exec`, which is all an image needs besides `/bin/sh` --
no sshd, and no Python. Starting it is :mod:`hmz.coganchor.machines.apple_container`'s.

What a runtime may hand out is shared between every run on this Mac by
:mod:`hmz.envdrivers.sharing`: the runtime is held against every other run, what its running
containers already hold is read off `container list`, what the role asks is checked against what
is left, and the container that takes it is running -- labelled with what it took -- before the
next run is let ask. A run that died without taking its containers down leaves them labelled
with its host and process, and the next run on that runtime takes down any whose process is gone
(:meth:`AppleContainerDriver.sweep`). There are no GPUs to share: a role asking for one is
refused.

A runtime is what `runtimes.apple-container.<name>` holds, read as :class:`ContainerConfig`;
naming none is this Mac's containers with nothing saved, which may hand out all of the Mac.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import logging
import math
import os
import shutil
from typing import TYPE_CHECKING, Any, Literal, cast

from pydantic import Field, JsonValue, field_validator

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
    sharing,
)
from hmz.envdrivers._shared.leaving import Names, taken_down
from hmz.envdrivers._shared.threads import over, to_its_end

if TYPE_CHECKING:
    from hmz.coganchor.machines import AppleContainer

__all__ = [
    "ID",
    "IMAGE",
    "LOCAL",
    "TRACING",
    "AppleContainerDriver",
    "ContainerConfig",
]

_log = logging.getLogger(__name__)

#: The driver, as `-e` and `runtimes.<id>` name it.
ID = "apple-container"

#: The runtime this Mac's containers are handed out by, where none is written down: what their
#: labels and their names say.
LOCAL = "local"

#: What a container is started from where neither the role nor its runtime says.
IMAGE = "python:3.12-slim"

#: What a container a harness may run in is started with besides what its runtime says: the
#: supervisor there borrows each command's descriptors with `pidfd_getfd`, which a container
#: not given `CAP_SYS_PTRACE` refuses. Within the container and nowhere else.
TRACING = ("--cap-add", "SYS_PTRACE")

#: How long `container` is given to answer each question asked of it while its runtime is held
#: against every other run: one that has stopped answering must not hold them all.
_ASKING = 60.0

#: How long it is given when a runtime is checked.
_CHECKING = 30.0

#: What every container this driver names is called first, which is what lets one be taken
#: down by its name alone.
_PREFIX = "humanize-"


def _whole(value: object) -> object:
    """A count as JSON may hold it: `2.0` is 2; a flag or a string is refused, not read."""
    if isinstance(value, bool | str):
        raise ValueError(f"expected a number, not {value!r}")  # noqa: TRY004 -- what pydantic reads
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


class ContainerConfig(Config):
    """This Mac's Apple containers, and how much of the Mac they may have between them.

    The fields `runtimes.apple-container.<name>` has always held, each as it always has: a
    settings file written for an earlier hmz reads the same.

    Attributes:
      image: What a container is started from where the flow says nothing; "" for
        :data:`IMAGE`.
      run_args: What else `container run` is told.
      cpus: How many CPUs its containers may be given all told, or 0 for as many as the Mac
        has.
      memory: How many bytes of memory, likewise.
      max_containers: How many containers it may run at once, or 0 for no limit.
      made: How it was made, which is `typed` for every runtime of Apple's.
    """

    image: str = Field(
        default="",
        pattern=r"^\S*$",
        json_schema_extra=hints(label="Image", order=0),
    )
    run_args: tuple[str, ...] = Field(
        default=(), json_schema_extra=hints(label="Run arguments", order=1)
    )
    cpus: float = Field(
        default=0.0, ge=0, json_schema_extra=hints(label="CPUs", order=2)
    )
    memory: int = Field(
        default=0, ge=0, json_schema_extra=hints(label="Memory (bytes)", order=3)
    )
    max_containers: int = Field(
        default=0, ge=0, json_schema_extra=hints(label="Max containers", order=4)
    )
    made: Literal["typed"] = Field(
        default="typed", json_schema_extra={"readOnly": True}
    )

    @field_validator("cpus", mode="before")
    @classmethod
    def _cpus(cls, value: object) -> object:
        if isinstance(value, bool | str):
            raise ValueError(f"expected a number, not {value!r}")  # noqa: TRY004 -- what pydantic reads
        return value

    @field_validator("memory", "max_containers", mode="before")
    @classmethod
    def _counted(cls, value: object) -> object:
        return _whole(value)

    @field_validator("run_args", mode="before")
    @classmethod
    def _words(cls, value: object) -> object:
        if not isinstance(value, list | tuple):
            raise ValueError(f"expected a list of arguments, not {value!r}")  # noqa: TRY004 -- see above
        words = tuple(str(one) for one in cast("list[object]", value))
        for word in words:
            if set(word) & set("\n\r\0"):
                raise ValueError(f"argument {word!r} cannot contain newlines")
        return words


class AppleContainerDriver:
    """Apple's containers on this Mac, one brought up per environment.

    One instance lives in each hmz process that opens environments of it, and remembers what
    it brought up there; a container another process brought up is taken down by its name
    alone.
    """

    config = ContainerConfig

    def __init__(self) -> None:
        """Initializes a driver that has brought nothing up."""
        #: What is up, by the name `open` was asked under: the container and its sandbox.
        self._up: dict[str, tuple[AppleContainer, Sandbox]] = {}
        #: Who is bringing up the one of each name, so that two asks of one name bring up one.
        self._bringing: dict[str, asyncio.Lock] = {}
        #: The containers being brought up and taken down, by name.
        self._names = Names()

    # --- bringing one up

    async def open(self, config: ContainerConfig, req: OpenRequest) -> Sandbox:
        """Brings a container up for a role, with its share of the runtime as its size.

        Raises:
          ResourceUnmet: If the runtime has not got what the role asks left, or the role asks
            for a GPU.
          EnvUnavailable: If there is no `container` here, the workdir is no directory of this
            Mac, or the container cannot be started.
          EnvConnectionError: If Apple's container system cannot be asked.
        """
        async with self._bringing.setdefault(req.name, asyncio.Lock()):
            up = self._up.get(req.name)
            if up is not None:
                return up[1]
            async with self._names.opening(_called(config.name or LOCAL, req)):
                container, box = await self._brought_up(config, req)
            self._up[req.name] = (container, box)
            return box

    async def _brought_up(
        self, config: ContainerConfig, req: OpenRequest
    ) -> tuple[AppleContainer, Sandbox]:
        """Works out the container's share and starts it, holding the runtime while it does."""
        from hmz.coganchor.machines import AppleContainerConfig
        from hmz.coganchor.machines.apple_container import CONTAINER, capacity, status
        from hmz.coganchor.transport import APPLE, Target

        provider = config.name or LOCAL
        where = _where(config)
        role = req.role or "the environment"
        workdir = _workdir(req.workdir)
        if workdir is None:
            raise EnvUnavailable(
                f"{where}: {req.workdir} is neither absolute nor under ~"
            )
        async with sharing.held_async(ID, provider):
            if shutil.which(CONTAINER) is None:
                raise EnvUnavailable(
                    f"{where}: Apple's container was not found on this machine"
                )
            try:
                has = capacity(await to_its_end(asyncio.to_thread(status, _ASKING)))
                live = await to_its_end(
                    asyncio.to_thread(_swept, provider, sweeping=False)
                )
            except OSError as error:
                raise EnvConnectionError(
                    f"could not connect to {where}: {error}"
                ) from error
            if req.gpu_count:
                raise ResourceUnmet(
                    f"{where} has no GPU to hand out, Apple's containers being given "
                    f"none, and {role!r} asks for {req.gpu_count}"
                )
            share = sharing.shared(
                sharing.Asked(req.cpu_count, req.memory),
                sharing.Has(
                    config.cpus or has[0],
                    config.memory or has[1],
                    machines=config.max_containers,
                ),
                live,
                where=where,
                role=role,
            )
            name = _called(provider, req)
            try:
                container = AppleContainerConfig(
                    image=req.image or config.image or IMAGE,
                    workspace=workdir,
                    name=name,
                    cpus=math.ceil(share.cpus) if share.cpus else None,
                    memory=share.memory,
                    run_args=(
                        *(TRACING if "ptrace" in req.needs else ()),
                        *config.run_args,
                    ),
                    labels=sharing.labels(provider, req.role, share, req.labels),
                ).create()
            except ValueError as error:
                raise EnvUnavailable(f"{where}: {error}") from error
            starting = asyncio.ensure_future(asyncio.to_thread(container.start))
            left = Sandbox(
                handle=name,
                target=Target.parse(f"{APPLE}://{name}").describe(),
                workdir=workdir,
            )
            try:
                await asyncio.shield(starting)
            except asyncio.CancelledError as error:
                # Given up on while it starts: it is taken down once it has, never left up
                # for nobody.
                await over(starting)
                await taken_down(container.stop, lambda: left, error)
                raise
            except Exception as error:
                told = _worded(error, where)
                await taken_down(container.stop, lambda: left, told)
                if told is error:
                    raise
                raise told from error
        try:
            given = await asyncio.to_thread(_given, name, share)
            # Its resources left unsaid where nothing says them: what it has is then probed.
            box = Sandbox.model_validate(
                {
                    "handle": name,
                    "target": Target.parse(f"{APPLE}://{name}").describe(),
                    "workdir": workdir,
                    **({"resources": given} if given is not None else {}),
                }
            )
        except BaseException as error:
            # Given up on once it is up: taken down, never left up for nobody.
            await taken_down(container.stop, lambda: left, error)
            raise
        return container, box

    # --- taking one down

    async def close(self, sandbox: Sandbox) -> None:
        """Takes a container down, leaving the workdir it held as its turns left it.

        Raises:
          EnvConnectionError: If it may still be up. It may be closed again.
        """
        async with self._names.closing(sandbox.handle):
            why = await self._taken_down(sandbox)
        if why is not None:
            raise EnvConnectionError(f"{sandbox.handle} may still be up: {why}")

    async def _taken_down(self, sandbox: Sandbox) -> str | None:
        """Takes a container down, and says why it may still be up where it may."""
        for key, (container, box) in list(self._up.items()):
            if box.handle == sandbox.handle:
                del self._up[key]
                self._bringing.pop(key, None)
                return await to_its_end(asyncio.to_thread(container.stop))
        if sandbox.handle.startswith(_PREFIX):
            # Another host's: by its name, which only this driver's containers are called.
            return await to_its_end(asyncio.to_thread(_deleted, sandbox.handle))
        return None

    async def sweep(self, config: ContainerConfig) -> None:
        """Takes down every container a run on this runtime left when it died.

        Says nothing where Apple's container system cannot be asked: bringing one up says why.
        """
        from hmz.coganchor.machines.apple_container import CONTAINER

        if shutil.which(CONTAINER) is None:
            return
        provider = config.name or LOCAL
        async with sharing.held_async(ID, provider):
            with contextlib.suppress(OSError):
                await to_its_end(asyncio.to_thread(_swept, provider, sweeping=True))

    # --- checking a runtime

    async def check(self, config: ContainerConfig) -> Check:
        """Asks Apple's container system whether it is running, and holds it up against the Mac.

        Its message is the container system's version where the runtime is usable; what the
        runtime is written down as handing out and the Mac has not got, where it is short;
        and why the system could not be asked, where it could not.
        """
        from hmz.coganchor.machines.apple_container import CONTAINER, capacity, status

        if shutil.which(CONTAINER) is None:
            return Check(
                ok=False, message="Apple's container was not found on this machine"
            )
        try:
            said = await to_its_end(asyncio.to_thread(status, _CHECKING))
        except OSError as error:
            return Check(ok=False, message=str(error))
        cpus, memory = capacity(said)
        has = Resources(cpu_count=math.floor(cpus), memory=memory)
        short: list[str] = []
        if config.cpus > cpus:
            short.append(f"it is to hand out {config.cpus:g} CPUs and has {cpus:g}")
        if config.memory > memory:
            short.append(f"it is to hand out {config.memory} bytes and has {memory}")
        server = said.get("server")
        version = str(
            (
                cast("dict[str, Any]", server).get("version")
                if isinstance(server, dict)
                else ""
            )
            or ""
        )
        details: dict[str, JsonValue] = {"version": version, "short": list(short)}
        if short:
            return Check(
                ok=False, message="; ".join(short), resources=has, details=details
            )
        return Check(ok=True, message=version, resources=has, details=details)


def _worded(error: Exception, where: str) -> Exception:
    """What a container that did not start is told of as."""
    from hmz.coganchor.machines.apple_container import CONTAINER

    match error:
        case FileNotFoundError():
            return EnvUnavailable(
                f"{where} has no {error.filename or CONTAINER} to run a "
                f"container: {error.strerror or error}"
            )
        case RuntimeError() | ValueError():
            return EnvUnavailable(f"{where}: {error}")
        case OSError():
            return EnvConnectionError(f"{where}: {error}")
        case _:
            return error


def _where(config: ContainerConfig) -> str:
    """The runtime, as `-e` names it and a message says it."""
    return f"{ID}@{config.name}" if config.name else ID


def _workdir(asked: str) -> str | None:
    """The workdir as this Mac names it, `~` its user's home -- the container holds it -- or None.

    None for one neither absolute nor under `~`.
    """
    workdir = os.path.expanduser(asked)  # noqa: PTH111 -- this Mac's, as a string
    return workdir if os.path.isabs(workdir) else None  # noqa: PTH117


def _called(provider: str, req: OpenRequest) -> str:
    """The container's own name: `humanize-<runtime>-<role>-<8 hex>`, as it always was.

    The hex is of the name `open` was asked under, so that one name is one container.
    """
    token = hashlib.blake2b(req.name.encode(), digest_size=4).hexdigest()
    return "-".join(one for one in (_PREFIX + provider, req.role, token) if one)


def _swept(provider: str, *, sweeping: bool) -> list[sharing.Allocation]:
    """What the runtime's running containers hold.

    Called holding the runtime. Sweeping, those a dead run left are taken down first and not
    counted, one that runs no more among them, as after the Mac was started again; otherwise
    every one that runs is counted and none taken down -- bringing one up is not
    sweeping: a host started again in place of one that ended would take the containers the
    first brought up, still its run's, for a dead run's.

    Raises:
      OSError: If the containers could not be listed.
    """
    from hmz.coganchor.machines import asking
    from hmz.coganchor.machines.apple_container import allocations

    live: list[sharing.Allocation] = []
    marks = {sharing.PROVIDER: provider}
    for one in allocations(marks, seconds=_ASKING, stopped=sweeping):
        held = sharing.Allocation(
            name=one.name,
            cpus=one.cpus,
            memory=one.memory,
            labels=dict(one.labels),
        )
        if sweeping and sharing.stale(held):
            asking.goes_on()
            why = _deleted(one.name)
            if why is not None:
                _log.warning(
                    "%s, which a dead run left, may still be up: %s", one.name, why
                )
        else:
            live.append(held)
    return live


def _deleted(name: str) -> str | None:
    """Takes a container down by its name.

    Returns:
      None where it is down, or why it may still be up.
    """
    from hmz.coganchor.machines.apple_container import deleted

    # In a session of its own: an interrupt typed at a terminal the process opening
    # environments runs in must not end the cleanup it is doing.
    return deleted(name, _ASKING, start_new_session=True)


def _given(name: str, share: sharing.Share) -> Resources | None:
    """What a container was given: its share, and its virtual machine's size where it has none.

    None where neither says: what it has is then what it is found to have.
    """
    from hmz.coganchor.machines.apple_container import allocations

    cpus: float | None = share.cpus
    memory = share.memory
    if cpus is None or memory is None:
        try:
            sized = next(
                (one for one in allocations(seconds=_ASKING) if one.name == name), None
            )
        except OSError:
            sized = None
        if sized is not None:
            cpus = cpus if cpus is not None else sized.cpus
            memory = memory if memory is not None else sized.memory
    if not cpus or not memory:
        return None
    return Resources(cpu_count=max(1, math.floor(cpus)), memory=memory)
