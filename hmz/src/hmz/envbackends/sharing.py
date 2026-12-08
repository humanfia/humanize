"""Sharing what a runtime may hand out between every run on this machine that asks it.

What a backend whose runtime is a pool -- a docker daemon, a swarm, a cluster -- does before it
brings a machine up for a role: hold the runtime against every other run here
(:func:`held`), read what its running machines already hold off their labels
(:func:`allocation`), take down those a run that died left (:func:`stale`), work out the
share this one gets of what is left (:func:`shared`), and bring the machine up labelled with
it (:func:`labels`) before letting go. Nothing here knows any backend: the labels are
key-value pairs a backend writes on a machine however its platform lets it, and reads back
however it lists them.

A machine is marked as Humanize's, and whose, by :data:`OWNER` holding the uid; with the
runtime it was handed out by (:data:`PROVIDER`), the role it is for (:data:`ROLE`), the host
and process that brought it up (:data:`HOST`, :data:`PID`); and what it holds, as
:data:`CPUS`, :data:`MEMORY` and :data:`GPUS`. A machine whose process is gone from this host
is one a run left behind when it died; one brought up from another host, or by another user,
is never taken for one. The process is the hmz process the machine is brought up for: the one
:func:`labels` is called in, or, in a backend's host, the process that host serves. hmz runs
a backend in a host process of its own per process that opens environments of it -- the
daemon, a run, a worker -- which ends exactly when that process does
(:mod:`hmz.envbackends.host`); a host that died is started again for the same process, whose
machines its first host brought up are still that process's. So a machine is stale once the
process whose run brought it up is gone.

Importing this module imports nothing of Humanize's but the flow API's errors; taking a lock
asks `hmz.machine` where the machine directory is.
"""

from __future__ import annotations

import asyncio
import contextlib
import fcntl
import math
import os
import socket
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal
from urllib.parse import quote

from hmz.flows import ResourceUnmet

if TYPE_CHECKING:
    from collections.abc import (
        AsyncGenerator,
        Callable,
        Generator,
        Mapping,
        Sequence,
    )
    from pathlib import Path

__all__ = [
    "CPUS",
    "GPUS",
    "HOST",
    "MEMORY",
    "OWNER",
    "PID",
    "PROVIDER",
    "ROLE",
    "Allocation",
    "Asked",
    "Has",
    "Share",
    "allocation",
    "held",
    "held_async",
    "here",
    "labels",
    "shared",
    "stale",
]

#: Marks a machine as Humanize's, holding the uid of the user whose run brought it up.
OWNER = "humanize"

#: The runtime a machine was handed out by.
PROVIDER = "humanize.provider"

#: The role of the flow it is for.
ROLE = "humanize.role"

#: The host the run that brought it up ran on.
HOST = "humanize.host"

#: The process of that run, on that host.
PID = "humanize.pid"

#: What it holds: CPUs as a number, memory in bytes, GPUs as their ids joined by commas or
#: `all`. Absent for none of that kind.
CPUS = "humanize.cpus"
MEMORY = "humanize.memory"
GPUS = "humanize.gpus"


# ---------------------------------------------------------------------------- what is free


@dataclass(frozen=True, slots=True)
class Asked:
    """What a role asks of a machine: each amount 0 where it asks for none.

    Attributes:
      cpus: CPUs.
      memory: Bytes of memory.
      gpus: GPUs.
      gpu_memory: Bytes of memory each of those GPUs has.
    """

    cpus: int = 0
    memory: int = 0
    gpus: int = 0
    gpu_memory: int = 0


@dataclass(frozen=True, slots=True)
class Has:
    """What a runtime may hand out, all told.

    Attributes:
      cpus: CPUs.
      memory: Bytes of memory.
      gpus: GPUs, by id, in the order they are handed out: those that answer, where its
        host was asked which do.
      gpu_memory: Bytes of memory each GPU has, or 0 where nothing says.
      machines: How many machines may run at once, or 0 for no limit.
      listed: How many GPUs it lists, answering or not, or None for as many as `gpus`.
      known: Every other id a GPU of `gpus` is known by -- its index, its UUID -- mapped to
        the one it is handed out by, so that a machine labelled with either holds it.
    """

    cpus: float
    memory: int
    gpus: tuple[str, ...] = ()
    gpu_memory: int = 0
    machines: int = 0
    listed: int | None = None
    known: Mapping[str, str] = field(default_factory=dict[str, str])

    @property
    def bound(self) -> int:
        """How many GPUs it lists, answering or not."""
        return len(self.gpus) if self.listed is None else self.listed


@dataclass(frozen=True, slots=True)
class Share:
    """What one machine is given: the hard limits it runs under.

    Attributes:
      cpus: CPUs, or None for no limit.
      memory: Bytes of memory, or None for no limit.
      gpus: The GPUs it is given, by id; none for none.
    """

    cpus: float | None
    memory: int | None
    gpus: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Allocation:
    """One of Humanize's machines running on a runtime, and what it was given there.

    Attributes:
      name: The machine, as its platform names it.
      cpus: The CPUs it may use, or None for no limit.
      memory: The bytes of memory it may use, or None for no limit.
      gpus: The GPUs it was given, or `all`.
      labels: Every label it carries, Humanize's own among them.
    """

    name: str
    cpus: float | None = None
    memory: int | None = None
    gpus: tuple[str, ...] | Literal["all"] = ()
    labels: Mapping[str, str] = field(default_factory=dict[str, str])


def shared(
    asked: Asked,
    has: Has,
    held: Sequence[Allocation],
    *,
    where: str,
    role: str,
) -> Share:
    """What a machine for a role is given out of what is left of a runtime, or why not.

    Args:
      asked: What the role asks.
      has: What the runtime may hand out, all told.
      held: What each of its running machines already holds -- those :func:`stale` says a
        dead run left already taken out.
      where: The runtime, as a message names it: `docker@<name>`, say.
      role: The role, as a message names it.

    Returns:
      The share: exactly what was asked, and the first GPUs nobody holds.

    Raises:
      ResourceUnmet: Naming everything that is short, and who holds it.
    """
    short: list[str] = []
    if has.machines and len(held) >= has.machines:
        short.append(
            f"{where} runs {len(held)} of the {has.machines} machines it may"
            + _by(held, lambda _: "one")
        )
    holding = [one for one in held if one.cpus]
    free = has.cpus - sum(one.cpus or 0 for one in holding)
    if asked.cpus > free + 1e-9:
        short.append(
            f"{where} has {max(free, 0):g} of {has.cpus:g} CPUs free, and {role!r} asks "
            f"for {asked.cpus}" + _by(holding, lambda one: f"{one.cpus:g} CPUs")
        )
    holding = [one for one in held if one.memory]
    left = has.memory - sum(one.memory or 0 for one in holding)
    if asked.memory > left:
        short.append(
            f"{where} has {_bytes(max(left, 0))} of {_bytes(has.memory)} of memory free, "
            f"and {role!r} asks for {_bytes(asked.memory)}"
            + _by(holding, lambda one: _bytes(one.memory or 0))
        )
    taken: set[str] = set()
    holding = [one for one in held if one.gpus]
    for one in holding:
        taken.update(
            has.gpus
            if one.gpus == "all"
            else (has.known.get(id_, id_) for id_ in one.gpus)
        )
    gpus = tuple(one for one in has.gpus if one not in taken)
    if asked.gpus > len(gpus):
        failed = has.bound - len(has.gpus)
        short.append(
            f"{where} has {len(gpus)} of {len(has.gpus)} GPUs free, and {role!r} asks "
            f"for {asked.gpus}"
            + (
                f" ({len(has.gpus)} of the {has.bound} GPUs it lists are usable: {failed} "
                + ("is bound but does" if failed == 1 else "are bound but do")
                + " not answer)"
                if failed > 0
                else ""
            )
            + (
                _by(holding, _gpus_of)
                if has.bound
                else " (no GPU of its host answers)"
                if has.listed is not None
                else " (it lists no GPU by name: say which in the runtime's gpus)"
            )
        )
    if asked.gpus and asked.gpu_memory and 0 < has.gpu_memory < asked.gpu_memory:
        short.append(
            f"{where}'s GPUs have {_bytes(has.gpu_memory)} each, and {role!r} asks for "
            f"{_bytes(asked.gpu_memory)}"
        )
    if short:
        raise ResourceUnmet("; ".join(short))
    return Share(
        float(asked.cpus) if asked.cpus else None,
        asked.memory or None,
        gpus[: asked.gpus],
    )


def _gpus_of(one: Allocation) -> str:
    """The GPUs a machine holds, in words."""
    return "every GPU" if one.gpus == "all" else f"GPU {', '.join(one.gpus)}"


def _by(held: Sequence[Allocation], what: Callable[[Allocation], str]) -> str:
    """Who holds what is short, for the end of a message: what each holds, and whose it is.

    Args:
      held: The machines holding it.
      what: What one of them holds of it, in words.
    """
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


# ----------------------------------------------------------------------------- the labels


#: The hmz process the machines labelled here are brought up for, where this process is a
#: backend's host serving it; 0 for this process itself.
_serving = 0


def _serves(pid: int) -> None:  # pyright: ignore[reportUnusedFunction] -- the host calls it
    """Says which hmz process this one -- a backend's host -- brings machines up for."""
    global _serving  # noqa: PLW0603 -- one per process, set once as the host starts
    _serving = pid


def labels(
    provider: str,
    role: str,
    share: Share,
    extra: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """What to label a machine brought up for a role with, by this process of this user's.

    Args:
      provider: The runtime it is handed out by.
      role: The role it is for.
      share: What :func:`shared` gave it.
      extra: Labels besides, as :attr:`hmz.envbackends.OpenRequest.labels` says them. One
        that would say whose the machine is or what it holds is dropped: a limit that is
        only a label is one :func:`allocation` would count as taken.

    Returns:
      The labels, Humanize's own among them.
    """
    ours = (OWNER, PROVIDER, ROLE, HOST, PID, CPUS, MEMORY, GPUS)
    said = {key: value for key, value in (extra or {}).items() if key not in ours}
    said |= {
        OWNER: str(os.getuid()),
        PROVIDER: provider,
        ROLE: role,
        HOST: socket.gethostname(),
        PID: str(_serving or os.getpid()),
    }
    if share.cpus is not None:
        said[CPUS] = f"{share.cpus:g}"
    if share.memory is not None:
        said[MEMORY] = str(share.memory)
    if share.gpus:
        said[GPUS] = ",".join(share.gpus)
    return said


def allocation(name: str, marks: Mapping[str, str]) -> Allocation:
    """What a machine holds, read off the labels it carries.

    A label written wrong is read as holding none of that kind rather than raising: a label
    is anybody's to write on a machine, and one written wrong on somebody else's must not
    stop every reader of the runtime from counting the rest.

    Args:
      name: The machine.
      marks: Every label it carries.
    """
    gpus = marks.get(GPUS, "")
    return Allocation(
        name=name,
        cpus=_number(marks.get(CPUS), float),
        memory=_number(marks.get(MEMORY), int),
        gpus="all" if gpus == "all" else tuple(one for one in gpus.split(",") if one),
        labels=dict(marks),
    )


def _number[N: (int, float)](label: str | None, kind: type[N]) -> N | None:
    """A label read as the amount it should hold, or None where it holds none.

    An amount is finite and not below 0: `nan`, `inf` or a negative one would throw off
    every sum :func:`shared` makes of what is held.
    """
    try:
        read = kind(label) if label is not None else None
    except (ValueError, OverflowError):
        return None
    return read if read is not None and math.isfinite(read) and read >= 0 else None


# --------------------------------------------------------------------------- who holds it


#: How long :func:`held_async` waits between two tries at a lock somebody else holds.
_RETRY = 0.05


def _lock(backend: str, runtime: str) -> Path:
    """The lock file of a runtime, each name %-quoted so that none of it climbs elsewhere."""
    from hmz import machine

    return machine() / f".{quote(backend, safe='')}.{quote(runtime, safe='')}.lock"


@contextlib.contextmanager
def held(backend: str, runtime: str) -> Generator[None]:
    """Holds a runtime against every other run on this machine asking it for a machine.

    A lock file in the machine directory -- `.<backend>.<runtime>.lock` in `hmz` under
    `XDG_RUNTIME_DIR`, or `hmz-<uid>` in the temporary directory, each name %-quoted where it
    holds what a file's name cannot -- held while what is free is worked out and the machine
    that takes its share is brought up, and let go of by the kernel however the process
    holding it ends. It blocks the thread until it is held: an async backend holds it with
    :func:`held_async`, which a cancelled `open` lets go of.

    Args:
      backend: The backend's id.
      runtime: The runtime's name.

    Raises:
      PermissionError: If the machine directory is not this user's alone.
    """
    with _lock(backend, runtime).open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


@contextlib.asynccontextmanager
async def held_async(backend: str, runtime: str) -> AsyncGenerator[None]:
    """:func:`held`, waited for without blocking the event loop.

    Tried again every little while until it is held. Cancelled while waiting, it holds
    nothing; cancelled while held, it lets go.

    Raises:
      PermissionError: If the machine directory is not this user's alone.
    """
    with _lock(backend, runtime).open("a") as lock:
        while True:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                await asyncio.sleep(_RETRY)
        yield


def here(marks: Mapping[str, str]) -> bool:
    """Whether what carries these labels is this user's, brought up from this host."""
    return (
        marks.get(OWNER) == str(os.getuid()) and marks.get(HOST) == socket.gethostname()
    )


def stale(one: Allocation) -> bool:
    """Whether a machine was left by a process of this user's on this host that is gone.

    Only such a one is a run's that died: one of another host's or another user's, or one
    whose process cannot be told gone, is somebody's still.
    """
    marks = one.labels
    if not here(marks):
        return False
    pid = marks.get(PID, "")
    if not (pid.isascii() and pid.isdecimal()):
        return False
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return True
    except (OSError, OverflowError):
        return False
    return False
