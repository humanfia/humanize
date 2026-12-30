# ruff: noqa: PYI021 -- the docstrings are the protocol's statement of behaviour
"""Sharing what a runtime hands out between the runs on this machine asking it.

For a driver whose runtime is a pool of machines: hold the runtime (`held`), read what
its running machines hold off their labels (`allocation`), take out those `stale` says a
dead run left, work out the share (`shared`), and bring the machine up labelled with
`labels`, all while held. Labels are string key-value pairs a driver stores on a machine
however its platform allows.

`PID` is the owner of the process `labels` is called in: the process of hmz's -- the daemon,
a flow runner -- that opens environments of the driver and had it started, or, where none
did, the process `labels` is called in itself. That is the process whose run brought the
machine up: a machine whose `PID` is gone was left by a run that is gone. A driver that marks
a machine itself takes `PID` from `labels`, never from `os.getpid()`.

Importing it imports no hmz module but `hmz.envdrivers`. `__all__` lists exactly the names
below.
"""

from collections.abc import AsyncGenerator, Generator, Mapping, Sequence
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass
from typing import Literal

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

OWNER: str
"""`"humanize"`: the uid, in decimal, of the user whose run brought the machine up."""
PROVIDER: str
"""`"humanize.provider"`: the runtime the machine was handed out by."""
ROLE: str
"""`"humanize.role"`: the role it is for."""
HOST: str
"""`"humanize.host"`: `socket.gethostname()` of the run that brought it up."""
PID: str
"""`"humanize.pid"`: the process of that run, in decimal."""
CPUS: str
"""`"humanize.cpus"`: CPUs it holds, as `f"{cpus:g}"`; absent for no limit."""
MEMORY: str
"""`"humanize.memory"`: bytes of memory it holds, in decimal; absent for no limit."""
GPUS: str
"""`"humanize.gpus"`: GPU ids it holds joined by `,`, or `all`; absent for none."""

@dataclass(frozen=True, slots=True)
class Asked:
    """What a role asks: CPUs, bytes of memory, GPUs, bytes per GPU; 0 for not asked."""

    cpus: int = 0
    memory: int = 0
    gpus: int = 0
    gpu_memory: int = 0

@dataclass(frozen=True, slots=True)
class Has:
    """What a runtime may hand out, all told.

    `gpus`: the usable GPU ids in the order handed out. `gpu_memory`: bytes per GPU, 0 for
    unknown. `machines`: most machines at once, 0 for no limit. `listed`: GPUs listed
    usable or not, None for `len(gpus)`. `known`: other ids of a GPU of `gpus` mapped to
    its id in `gpus`.
    """

    cpus: float
    memory: int
    gpus: tuple[str, ...] = ()
    gpu_memory: int = 0
    machines: int = 0
    listed: int | None = None
    known: Mapping[str, str] = ...

    @property
    def bound(self) -> int:
        """`listed`, or `len(gpus)` where `listed` is None."""

@dataclass(frozen=True, slots=True)
class Share:
    """The hard limits one machine is given: None for no limit, `gpus` the ids given."""

    cpus: float | None
    memory: int | None
    gpus: tuple[str, ...] = ()

@dataclass(frozen=True, slots=True)
class Allocation:
    """A running machine of a runtime and what it holds: None for no limit, `all` GPUs."""

    name: str
    cpus: float | None = None
    memory: int | None = None
    gpus: tuple[str, ...] | Literal["all"] = ()
    labels: Mapping[str, str] = ...

def shared(
    asked: Asked,
    has: Has,
    held: Sequence[Allocation],
    *,
    where: str,
    role: str,
) -> Share:
    """The share of a machine for `role` out of what `held` leaves of `has`.

    A GPU is free when no allocation holds it by any id `has.known` maps to it, and none
    holds `all`. The share is `Share(float(asked.cpus) or None, asked.memory or None,
    <the first asked.gpus free GPUs of has.gpus>)`.

    Raises:
        hmz.envdrivers.ResourceUnmet: When `has.machines` is reached, or CPUs, memory, GPUs or
            the memory of each GPU are short. The message joins with `"; "` one clause
            per shortage, each naming `where`, `role` and the amounts, and, where
            allocations hold it, `(<what> held by <name>[, pid <PID> on <HOST>]; ...)`.
    """

def labels(
    provider: str,
    role: str,
    share: Share,
    extra: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """The labels of a machine this process brings up.

    `extra` without any of the eight keys above, then `OWNER`, `PROVIDER`, `ROLE`, `HOST`,
    `PID` of this process's owner, and `CPUS`, `MEMORY`, `GPUS` for what `share` limits.
    """

def allocation(name: str, marks: Mapping[str, str]) -> Allocation:
    """The allocation a machine's labels say.

    A `CPUS` or `MEMORY` label that does not parse as a finite number `>= 0` is None.
    """

@contextmanager
def held(driver: str, runtime: str) -> Generator[None]:
    """Holds an exclusive `flock` on `<machine directory>/.<driver>.<runtime>.lock`.

    `driver` and `runtime` are written `urllib.parse.quote(name, safe="")`. Blocks the
    calling thread until held; released on exit or when the process ends. The machine
    directory is `${XDG_RUNTIME_DIR}/hmz`, else `${TMPDIR}/hmz-<uid>`, created mode 0700
    where missing.

    Raises:
        PermissionError: The machine directory is not a directory only this user can write.
    """

@asynccontextmanager
def held_async(driver: str, runtime: str) -> AsyncGenerator[None]:
    """`held`, waited for without blocking the event loop.

    Tries the lock without waiting, and again after an `asyncio.sleep` of 0.05 s, until it
    is held. Cancelled while trying, it holds nothing.

    Raises:
        PermissionError: The machine directory is not a directory only this user can write.
    """

def here(marks: Mapping[str, str]) -> bool:
    """Whether `OWNER` is this user's uid and `HOST` this host's name."""

def stale(one: Allocation) -> bool:
    """Whether the machine is here and the process its `PID` label names is gone.

    True when `here(one.labels)` and signal 0 to that process answers
    `ProcessLookupError`; False for a `PID` not of ASCII digits, or any other answer.
    """
