"""Slurm: a job of its own on the cluster this machine submits to, for each environment.

One job per environment a run is given, submitted with `sbatch` from this machine as a runtime
asks for one -- its partition, account, quality of service, time and features; no runtime
named (`slurm/<workdir>`) being the cluster's defaults -- asking for the CPUs, memory and GPUs
the role declares, which the cluster confines it to. The cluster puts it on whichever node has
them; the workdir is the path it has there, which a cluster's shared filesystem makes the path
it has here too. The job itself only holds the allocation (:mod:`hmz.coganchor.machines.slurm`):
once it runs it is the target `slurm://<job>`, which coganchor's controller reaches as the
cluster reaches a running job, `srun --overlap`, and opens an anchor there. An agent working on
it runs here, in the mirror Humanize keeps of a machine it brought up, never the workdir
itself, which is the same directory on this machine.

What a runtime may hand out -- how many jobs, how many CPUs and bytes all told -- is shared
between every run on this machine by a lock on the runtime (:func:`hmz.envdrivers.sharing.held`)
and read off the comments of the jobs it already has, waiting or running, where each job's
labels are written. The lock is held while that is worked out and the job submitted, and not
while it waits for a node: a cluster's queue is the cluster's to keep, and a run waiting in it
must not keep every other run here out of it. While it waits, how it waits is reported -- the
job's state and Slurm's reason, then its node -- and a job that waits longer than the runtime's
`max_wait` is cancelled and the run told why Slurm said it was waiting; one whose `open` is
given up on is cancelled too. A run that died without cancelling its jobs leaves them labelled
with its host and process -- the hmz process the driver is imported into -- and
:meth:`SlurmDriver.sweep` cancels any whose process is gone.
"""

from __future__ import annotations

import asyncio
import logging
import math
import os
import re
import secrets
import shutil
import time
from typing import TYPE_CHECKING, Any, cast

from pydantic import Field, JsonValue, field_validator, model_validator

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
from hmz.envdrivers._leaving import LeftUpError
from hmz.envdrivers._threads import over, to_its_end

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from pathlib import Path

    from hmz.coganchor.machines import Slurm

__all__ = ["NAME", "ClusterConfig", "SlurmDriver"]

_log = logging.getLogger(__name__)

#: The driver's id, which its lock and its messages name it by.
_ID = "slurm"

#: What the runtime is called in a job's labels where none is named: the cluster's defaults.
_DEFAULTS = "local"

#: The label a job carries the name of what it was opened as, which its mirrors here are kept
#: by: the request's name, or the job's own for a job an older Humanize submitted.
NAME = "humanize.name"

#: How long the cluster is given to answer each question asked of it while its runtime is held.
_ASKING = 60.0

#: How long a runtime is given to answer when it is checked.
_CHECKING = 30.0

#: How long `--time` may be: minutes, `MM:SS`, `HH:MM:SS`, or days and a part of one,
#: `D-HH[:MM[:SS]]`; or no limit beyond the partition's.
_TIME = re.compile(
    r"(\d+(:\d{1,2}){0,2}|\d+-\d{1,2}(:\d{1,2}){0,2}|UNLIMITED|INFINITE)\Z"
)

#: A partition, an account or a quality of service: one word Slurm takes as a name.
_SLURM_NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._-]*\Z")

#: The states of a Slurm node that may be given a job, as `sinfo` names them, less the `~`,
#: `#`, `!`, `%`, `$`, `@` and `^` it adds for a node powered down, powering up or down,
#: rebooting or reserved -- but not the `*` of one that is not responding, which may not.
_TAKING = frozenset(
    {"idle", "mix", "mixed", "alloc", "allocated", "comp", "completing"}
)


class ClusterConfig(Config):
    """A Slurm runtime: how a job of Humanize's is asked of the cluster this machine submits to.

    The fields a runtime under `runtimes.slurm.<name>` has always had, read as they were.

    Attributes:
      partition: The partition a job is submitted to, or "" for the cluster's default.
      account: The account a job is charged to, or "" for the user's default.
      qos: Its quality of service, or "" for the default.
      time: How long a job may run, as `--time` takes it, or "" for the partition's default.
      constraint: The node features a job needs, as `--constraint` takes them, or "".
      python: Accepted and not used: `coganchor` needs no Python on a node. If set,
        absolute or under `~/`.
      via: `srun` or `tcp`, accepted and not used: the coganchor controller picks the edge
        to a job's node itself.
      run_args: What else `sbatch` is told.
      cpus: How many CPUs its jobs may hold all told, or 0 for as many as the cluster gives.
      memory: How many bytes of memory, likewise.
      max_jobs: How many jobs it may have at once, waiting or running, or 0 for no limit.
      max_wait: How many seconds a job may wait for a node before the environment is given
        up on, or 0 for as long as it waits.
      made: How it was made, which is `typed`.
    """

    partition: str = Field(
        default="", json_schema_extra=hints(label="Partition", order=0)
    )
    account: str = Field(default="", json_schema_extra=hints(label="Account", order=1))
    qos: str = Field(
        default="", json_schema_extra=hints(label="Quality of service", order=2)
    )
    time: str = Field(default="", json_schema_extra=hints(label="Time limit", order=3))
    constraint: str = Field(
        default="", json_schema_extra=hints(label="Constraint", order=4)
    )
    cpus: float = Field(
        default=0.0, ge=0, json_schema_extra=hints(label="CPUs", order=5)
    )
    memory: int = Field(
        default=0, ge=0, json_schema_extra=hints(label="Memory", order=6)
    )
    max_jobs: int = Field(
        default=0, ge=0, json_schema_extra=hints(label="Max jobs", order=7)
    )
    max_wait: int = Field(
        default=0, ge=0, json_schema_extra=hints(label="Max wait (s)", order=8)
    )
    python: str = Field(default="", json_schema_extra=hints(label="Python", order=9))
    run_args: tuple[str, ...] = Field(
        default=(), json_schema_extra=hints(label="sbatch arguments", order=10)
    )
    via: str = Field(default="srun", json_schema_extra=hints(label="Via", order=11))
    made: str = Field(default="typed", json_schema_extra={"readOnly": True})

    @field_validator("cpus", "memory", "max_jobs", "max_wait", mode="before")
    @classmethod
    def _amount(cls, value: object) -> object:
        """A number as JSON holds one; a whole one where the field is whole."""
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"{value!r} is not a number")  # noqa: TRY004 -- pydantic's
        return value

    @field_validator("memory", "max_jobs", "max_wait", mode="before")
    @classmethod
    def _whole(cls, value: object) -> object:
        if isinstance(value, float) and value.is_integer():
            return int(value)
        return value

    @field_validator("run_args", mode="before")
    @classmethod
    def _listed(cls, value: object) -> object:
        if not isinstance(value, (list, tuple)):
            raise ValueError(f"{value!r} is not a list")  # noqa: TRY004 -- pydantic's
        listed = cast("Sequence[object]", value)
        return tuple(str(one) for one in listed)

    @model_validator(mode="after")
    def _checked(self) -> ClusterConfig:
        """Refuses what `sbatch` would, as a runtime always refused it."""
        name = self.name
        for value, what in (
            (self.partition, "partition"),
            (self.account, "account"),
            (self.qos, "quality of service"),
        ):
            if value and not _SLURM_NAME.match(value):
                raise ValueError(f"{name}: invalid {what} {value!r}")
        if self.time and not _TIME.match(self.time):
            raise ValueError(
                f"{name}: invalid time {self.time!r}: expected minutes, MM:SS, "
                "HH:MM:SS or D-HH[:MM[:SS]]"
            )
        if self.constraint and (
            self.constraint.startswith("-") or not re.fullmatch(r"\S+", self.constraint)
        ):
            raise ValueError(f"{name}: invalid constraint {self.constraint!r}")
        if self.via not in ("srun", "tcp"):
            raise ValueError(f"{name}: via must be srun or tcp, not {self.via!r}")
        if set(self.python) & set('\n\r\0"'):
            raise ValueError(
                f"the Python {self.python!r} cannot contain newlines or quotes"
            )
        if self.python and not self.python.startswith(("/", "~/")):
            raise ValueError(
                f"{name}: the Python {self.python!r} must be absolute or under ~/"
            )
        for said in self.run_args:
            if set(said) & set("\n\r\0"):
                raise ValueError(f"{name}: argument {said!r} cannot contain newlines")
        if self.made != "typed":
            raise ValueError(
                f"{name}: made must be typed for a Slurm cluster, not {self.made!r}"
            )
        return self


class SlurmDriver:
    """Slurm, as an env driver: a job per environment, reached by `srun` once it runs."""

    config = ClusterConfig

    def __init__(self) -> None:
        #: What each name was opened as, which asking again under it answers.
        self._opened: dict[str, Sandbox] = {}
        self._opening: dict[str, asyncio.Lock] = {}

    # --- bringing one up

    async def open(self, config: ClusterConfig, req: OpenRequest) -> Sandbox:
        """Submits a job for a role, waits for a node to take it, and answers its target.

        Raises:
          ResourceUnmet: If the runtime has not got what the role asks left, or no node
            took the job within the runtime's `max_wait`.
          EnvUnavailable: If there is no Slurm here, or the job could not be submitted or
            ended before it ran.
          EnvConnectionError: If the cluster, or the job's node, cannot be asked.
        """
        lock = self._opening.setdefault(req.name, asyncio.Lock())
        async with lock:
            box = self._opened.get(req.name)
            if box is None:
                try:
                    box = await self._brought_up(config, req)
                except BaseException:
                    self._opening.pop(req.name, None)
                    raise
                self._opened[req.name] = box
            return box

    async def _brought_up(self, config: ClusterConfig, req: OpenRequest) -> Sandbox:
        from hmz.coganchor.machines import SlurmConfig
        from hmz.coganchor.machines.slurm import jobs

        provider = config.name or _DEFAULTS
        where = _spelled(config)
        role = req.role or "the environment"
        tell: Callable[[str], None] = req.progress or (lambda _: None)
        if shutil.which("sbatch") is None:
            raise EnvUnavailable(f"{where}: sbatch was not found on this machine")
        # The job's own name, as Humanize has always called it: the runtime, then the role.
        name = "-".join(
            one for one in ("humanize", provider, req.role, secrets.token_hex(4)) if one
        )
        # Under the home of this machine's user, who is whom the job runs as on its node.
        workdir = _expanded(req.workdir or "~")
        slurm: Slurm | None = None
        try:
            async with sharing.held_async(_ID, provider):
                try:
                    held = await to_its_end(
                        asyncio.to_thread(
                            jobs, {sharing.PROVIDER: provider}, seconds=_ASKING
                        )
                    )
                except OSError as error:
                    raise EnvConnectionError(
                        f"could not connect to {where}: {error}"
                    ) from error
                live = await to_its_end(_swept(held))
                share = _shared(config, req, live, where=where, role=role)
                cpus = math.ceil(share.cpus) if share.cpus else None
                try:
                    slurm = SlurmConfig(
                        workspace=workdir,
                        name=name,
                        partition=config.partition,
                        account=config.account,
                        qos=config.qos,
                        time=config.time,
                        cpus=cpus,
                        memory=share.memory,
                        gpus=req.gpu_count,
                        constraint=config.constraint,
                        python=config.python,
                        via=config.via,
                        sbatch_args=config.run_args,
                        labels=sharing.labels(
                            provider, req.role, share, {**req.labels, NAME: req.name}
                        ),
                        placing=float(config.max_wait) if config.max_wait else None,
                    ).create()
                except ValueError as error:
                    raise EnvUnavailable(f"{where}: {error}") from error
                job = await _finished(slurm.submit, where)
            tell(f"job {job} submitted to {where}, waiting for a node")
            await _placed(slurm, config, where, tell)
            anchor = await _finished(slurm.start, where)
        except BaseException as error:
            if slurm is not None:
                # Whether it was given up on or failed: a job left waiting holds its share.
                why = await asyncio.shield(asyncio.to_thread(slurm.stop))
                if why is not None:
                    box = Sandbox(
                        handle=f"{slurm.job}:{name}",
                        target=f"slurm://{slurm.job}",
                        workdir=workdir,
                    )
                    raise LeftUpError(box, why, error) from error
            raise
        given: dict[str, int] = {"gpu_count": req.gpu_count}
        if cpus is not None:
            given["cpu_count"] = max(1, math.floor(cpus))
        if share.memory is not None:
            given["memory"] = share.memory
        if not req.gpu_count:
            given["gpu_memory"] = 0
        return Sandbox(
            handle=f"{slurm.job}:{name}",
            target=anchor.target,
            workdir=workdir,
            resources=Resources(**given),
        )

    async def close(self, sandbox: Sandbox) -> None:
        """Cancels a job `open` submitted; Humanize takes away the mirrors kept of it here.

        Raises:
          EnvConnectionError: If it may still be there. It may be closed again.
        """
        job, _, name = sandbox.handle.partition(":")
        for opened, box in list(self._opened.items()):
            if box.handle == sandbox.handle:
                del self._opened[opened]
                self._opening.pop(opened, None)
        del name
        if job.isdigit():
            why = await to_its_end(asyncio.to_thread(_cancelled, job))
            if why is not None:
                raise EnvConnectionError(f"job {job} may still be there: {why}")

    async def sweep(self, config: ClusterConfig) -> None:
        """Cancels every job of this user's runs on the runtime whose run is gone.

        Each found by its labels: from this host, by this user, whose process is no more.
        """
        from hmz.coganchor.machines.slurm import jobs

        if shutil.which("squeue") is None:
            return
        provider = config.name or _DEFAULTS
        async with sharing.held_async(_ID, provider):
            try:
                held = await to_its_end(
                    asyncio.to_thread(
                        jobs, {sharing.PROVIDER: provider}, seconds=_ASKING
                    )
                )
            except OSError:
                return  # what cannot be asked now is swept by the next run
            await to_its_end(_swept(held))

    # --- saying whether one is usable

    async def check(self, config: ClusterConfig) -> Check:
        """Asks `sinfo` which nodes of the runtime's partition may take a job.

        `sinfo --version` says whether there is a Slurm here to ask at all; the nodes of the
        runtime's partition -- the cluster's default where it names none -- and what each has
        are then held up against what it was written down as handing out.
        """
        return await to_its_end(asyncio.to_thread(_checked, config, _CHECKING))


def _expanded(path: str) -> str:
    """A path with this user's home for its `~`: whom the job runs as, of the same home there."""
    return os.path.expanduser(path)  # noqa: PTH111 -- a string in, a string out


async def _swept(held: Sequence[Any]) -> list[Any]:
    """Cancels the jobs a run that died left among a runtime's, and answers the others.

    Each with the mirrors kept of it here. Called holding the runtime, as the jobs were
    listed.
    """
    from hmz.coganchor.machines import asking

    live: list[Any] = []
    for one in held:
        if not sharing.stale(sharing.allocation(one.name, one.labels)):
            live.append(one)
            continue
        asking.goes_on()
        why = await asyncio.to_thread(_cancelled, one.name)
        if why is not None:
            _log.warning(
                "job %s, which a dead run left, may still be there: %s", one.name, why
            )
        named = one.labels.get(NAME, "") or one.name
        await asyncio.to_thread(shutil.rmtree, _mirrors(named), ignore_errors=True)
    return live


def _spelled(config: ClusterConfig) -> str:
    """The runtime as `-e` names it, and a message: `slurm@<name>`, or `slurm` for none."""
    return f"{_ID}@{config.name}" if config.name else _ID


def _shared(
    config: ClusterConfig,
    req: OpenRequest,
    held: Sequence[Any],
    *,
    where: str,
    role: str,
) -> sharing.Share:
    """What a job for a role asks out of what is left of a runtime, or why not.

    What is left of the runtime, and not of the cluster: whether a node has room is the
    scheduler's to say once the job is submitted, as whether it has the GPUs asked for is.
    The cluster's defaults hand out whatever the cluster gives.

    Raises:
      ResourceUnmet: Naming everything that is short, and who holds it.
    """
    allocated = [sharing.allocation(one.name, one.labels) for one in held]
    short: list[str] = []
    # Said in jobs, as a Slurm runtime's limit always was, rather than as `shared`'s machines.
    if config.name and config.max_jobs and len(allocated) >= config.max_jobs:
        holders = "; ".join(_held_by(one) for one in allocated)
        short.append(
            f"{where} has {len(allocated)} of the {config.max_jobs} jobs it may"
            + (f" ({holders})" if holders else "")
        )
    has = sharing.Has(
        cpus=config.cpus if config.name and config.cpus else math.inf,
        memory=config.memory if config.name and config.memory else 1 << 62,
    )
    try:
        share = sharing.shared(
            sharing.Asked(cpus=req.cpu_count, memory=req.memory),
            has,
            allocated,
            where=where,
            role=role,
        )
    except ResourceUnmet as why:
        short.append(str(why))
    else:
        if not short:
            return share
    raise ResourceUnmet("; ".join(short))


def _held_by(one: sharing.Allocation) -> str:
    """Who holds a job, for a message: `one held by <job>[, pid <pid> on <host>]`."""
    marks = one.labels
    run = (
        f", pid {marks[sharing.PID]} on {marks[sharing.HOST]}"
        if sharing.PID in marks and sharing.HOST in marks
        else ""
    )
    return f"one held by {one.name}{run}"


def _mirrors(name: str) -> Path:
    """Where the agents working on a job keep their mirrors of its workdir, on this machine.

    Under Humanize's state directory rather than the system's temporary directory, so that
    nobody else here can have made it first; it goes with the job.
    """
    from hmz.drivers._internal.places import state

    return state() / "envs" / "mirrors" / name


async def _finished[T](call: Callable[[], T], where: str) -> T:
    """Runs one blocking step of bringing a job up on a thread, to its end even if cancelled.

    A step given up on half way -- `sbatch` answered after nobody waited -- would leave a job
    nobody knows of; so a cancelled caller waits for the step to finish before it is
    cancelled, and whatever the step brought up is there to be taken down.

    Raises:
      ResourceUnmet: If no node took the job in time.
      EnvUnavailable: If Slurm is not here, refused the job, or the job ended.
      EnvConnectionError: If the cluster or the job's node could not be asked.
    """
    from hmz.coganchor.machines.slurm import Unplaced

    running = asyncio.ensure_future(asyncio.to_thread(call))
    try:
        return await asyncio.shield(running)
    except asyncio.CancelledError:
        await over(running)
        raise
    except Unplaced as error:
        raise ResourceUnmet(f"{where}: {error}") from error
    except FileNotFoundError as error:
        raise EnvUnavailable(f"{where}: {error.strerror or error}") from error
    except (RuntimeError, ValueError) as error:
        raise EnvUnavailable(f"{where}: {error}") from error
    except OSError as error:
        raise EnvConnectionError(f"{where}: {error}") from error


async def _placed(
    slurm: Slurm, config: ClusterConfig, where: str, tell: Callable[[str], None]
) -> None:
    """Waits for a submitted job to run, telling each state it is seen in.

    Asked less and less often while it waits, as :meth:`Slurm.start` asks, and given up on
    once the runtime's `max_wait` is over.

    Raises:
      ResourceUnmet: If it was still waiting once `max_wait` was over.
      EnvUnavailable: If it ended, or went, before it ran.
    """
    from hmz.coganchor.machines.slurm import POLL, POLL_MOST

    began = time.monotonic()
    pause, told = POLL, ("", "")
    state, reason = "", ""
    while True:
        try:
            seen = await to_its_end(asyncio.to_thread(slurm.poll))
        except RuntimeError as error:
            raise EnvUnavailable(f"{where}: {error}") from error
        if seen is not None:
            state, reason, node = seen
            if state == "RUNNING":
                tell(f"job {slurm.job} is running on {node or 'its node'}")
                return
            if (state, reason) != told:
                told = (state, reason)
                tell(
                    f"job {slurm.job} is {state.lower()}"
                    + (f" ({reason})" if reason and reason != "None" else "")
                )
        if config.max_wait and time.monotonic() - began > config.max_wait:
            raise ResourceUnmet(
                f"{where}: job {slurm.job} was not given a node within "
                f"{config.max_wait:g}s: it is {state.lower() or 'waiting'} for "
                f"{reason or 'no reason Slurm gave'}"
            )
        await asyncio.sleep(pause)
        pause = min(pause * 2, POLL_MOST)


def _cancelled(job: str) -> str | None:
    """Cancels a job, asking for so long at most.

    Returns:
      None where it is over, or why it may still be there.
    """
    from hmz.coganchor.machines.slurm import cancelled

    # In a session of its own: an interrupt typed at a terminal the process opening
    # environments runs in must not end the cleanup it is doing.
    return cancelled(job, start_new_session=True)


def _asked(argv: list[str], seconds: float) -> tuple[int, str, str]:
    """Runs one short question for the cluster, for its status and both streams.

    Raises:
      GivenUpError: If whoever checks gave it up.
    """
    from hmz.coganchor.machines import asking

    try:
        said = asking.run(argv, seconds)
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


def _checked(config: ClusterConfig, seconds: float) -> Check:
    """What :meth:`SlurmDriver.check` answers, asked on a thread."""
    began = time.monotonic()
    status, out, err = _asked(["sinfo", "--version"], seconds)
    if status:
        return Check(ok=False, message=_last(err, status))
    version = out.strip().removeprefix("slurm").strip()
    left = seconds - (time.monotonic() - began)
    if left <= 0:
        return Check(ok=False, message=f"it did not answer within {seconds:g}s")
    partition = ["--partition", config.partition] if config.partition else []
    status, out, err = _asked(
        ["sinfo", "--noheader", "--Node", *partition, "--format", "%N|%c|%m|%t"], left
    )
    if status:
        return Check(ok=False, message=_last(err, status))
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
            f"no node of partition {config.partition} may take a job"
            if config.partition
            else "no node of the cluster may take a job"
        )
    if config.cpus > cpus:
        short.append(f"it is to hand out {config.cpus:g} CPUs and has {cpus:g}")
    if config.memory > memory:
        short.append(f"it is to hand out {config.memory} bytes and has {memory}")
    resources = Resources(cpu_count=math.floor(cpus), memory=memory)
    nodes = sorted(seen)
    details: dict[str, JsonValue] = {
        "version": version,
        "nodes": list[JsonValue](nodes),
        "short": list[JsonValue](short),
    }
    if short:
        return Check(
            ok=False, message="; ".join(short), resources=resources, details=details
        )
    return Check(
        ok=True,
        details=details,
        message=(
            f"Slurm {version}; {len(nodes)} node{'s' if len(nodes) != 1 else ''} may "
            f"take a job: {', '.join(nodes)}"
        ),
        resources=resources,
    )
