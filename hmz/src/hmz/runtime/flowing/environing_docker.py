"""What the Slurm machine, not a package yet, shares with what docker's was: kept for it.

Docker's own backend is the `docker` env backend package
(`hmz/src/hmz/envbackends/builtin/docker/`), which shares a runtime out through
:mod:`hmz.envbackends.sharing`. The Slurm machine still shares its own through what is left
here -- the same labels, lock files and accounting -- until it is a package of its own, when
this goes.
"""

from __future__ import annotations

import contextlib
import fcntl
import os
import secrets
import socket
from typing import TYPE_CHECKING

from hmz.model import machines

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Mapping, Sequence
    from pathlib import Path

    from hmz.coganchor.machines import Allocation


__all__ = ["HOST", "PID", "PROVIDER", "ROLE"]

#: What a container is labelled with besides what it holds: the runtime it was handed out
#: by, the role it is for, and the host and process that brought it up -- which is what tells
#: a container a run left behind when it died from one a run is still using.
PROVIDER = "humanize.provider"

ROLE = "humanize.role"
HOST = "humanize.host"
PID = "humanize.pid"


# Imported by the Slurm machine.
def _by(held: Sequence[Allocation], what: Callable[[Allocation], str]) -> str:  # pyright: ignore[reportUnusedFunction]
    """Who holds what is short, for the end of a message: what each holds, and whose it is.

    Args:
      held: The containers holding it.
      what: What one of them holds of it, in words.
    """
    if not held:
        return ""
    said: list[str] = []
    for one in held:
        labels = one.labels
        run = (
            f", pid {labels[PID]} on {labels[HOST]}"
            if PID in labels and HOST in labels
            else ""
        )
        said.append(f"{what(one)} held by {one.name}{run}")
    return f" ({'; '.join(said)})"


# Imported by the Slurm machine.
def _bytes(amount: int) -> str:  # pyright: ignore[reportUnusedFunction]
    """An amount of memory, as a person reads one."""
    for unit, size in (("TiB", 1 << 40), ("GiB", 1 << 30), ("MiB", 1 << 20)):
        if amount >= size:
            return f"{amount / size:.3g} {unit}"
    return f"{amount} bytes"


# ------------------------------------------------------------------------ bringing one up


@contextlib.contextmanager
def _held(provider: str, backend: str = "") -> Generator[None]:
    """Holds a runtime against every other run on this machine asking it for a container.

    A lock file among what is this machine's alone, one per runtime, held while what is free
    is worked out and the container that takes its share is started, and let go of by the
    kernel however the process holding it ends. A docker runtime's unless another backend is
    named: a swarm's is held the same way, while its service is created.
    """
    from hmz import machine

    at = machine() / f".{backend or machines.DOCKER}.{provider}.lock"
    with at.open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


# Imported by the swarm, Apple container and Slurm machines.
def _mirrors(name: str) -> Path:  # pyright: ignore[reportUnusedFunction]
    """Where the agents working in a container keep their mirrors of it, on this machine.

    Under Humanize's state directory rather than the system's temporary directory, so that
    nobody else here can have made it first; nothing is made here, and it goes with the
    container.
    """
    from hmz import state

    from .environing import ENVS

    return state() / ENVS / "mirrors" / name


# Imported by the swarm, Apple container and Slurm machines.
def _called(provider: str, role: str, prefix: str = "") -> str:  # pyright: ignore[reportUnusedFunction]
    """A name of its own for the container, service or job brought up for a role.

    `<prefix>-<role>-<8 hex>`, the prefix being the runtime's `name_prefix` where it says
    one and `humanize-<provider>` otherwise; a role of no name is left out.
    """
    head = (prefix,) if prefix else ("humanize", provider)
    return "-".join(one for one in (*head, role, secrets.token_hex(4)) if one)


# Imported by the swarm, Apple container and Slurm machines.
def _stale(one: Allocation) -> bool:  # pyright: ignore[reportUnusedFunction]
    """Whether a container was left by a process of this user's on this host that is gone."""
    said = one.labels
    if not _here(said):
        return False
    pid = said.get(PID, "")
    if not pid.isdigit():
        return False
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return True
    except OSError:
        return False
    return False


def _here(labels: Mapping[str, str]) -> bool:
    """Whether what carries these labels is this user's, brought up from this host."""
    return (
        labels.get("humanize") == str(os.getuid())
        and labels.get(HOST) == socket.gethostname()
    )
