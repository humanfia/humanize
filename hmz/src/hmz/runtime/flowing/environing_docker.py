"""What the container backends that are not packages yet share with docker's: kept for them.

Docker's own backend is the `docker` env backend package
(`hmz/src/hmz/envbackends/builtin/docker/`), which shares a runtime out through
:mod:`hmz.envbackends.sharing`. The swarm and Slurm machines still share theirs
through what is left here -- the same labels, lock files and accounting, so that each
tells a container of another's apart as it always did -- until each is a package of its own,
when this goes.
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import os
import secrets
import shutil
import socket
import subprocess
from typing import TYPE_CHECKING, Any, cast

from hmz.flows import (
    EnvConnectionError,
    EnvUnavailable,
)
from hmz.model import machines

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Mapping, Sequence
    from pathlib import Path

    from hmz.coganchor.machines import Allocation
    from hmz.coganchor.transport import Endpoint


__all__ = ["HOST", "IMAGE", "PID", "PROVIDER", "ROLE"]

#: What a container is started from where neither the role nor the runtime says: small, and
#: holding the `/bin/sh` the anchor needs.
IMAGE = "python:3.12-slim"

#: What a container is labelled with besides what it holds: the runtime it was handed out
#: by, the role it is for, and the host and process that brought it up -- which is what tells
#: a container a run left behind when it died from one a run is still using.
PROVIDER = "humanize.provider"

#: How long a daemon is given to answer each question asked of it while its runtime is held
#: against every other run: one that has stopped answering must not hold them all.
_ASKING = 60.0
ROLE = "humanize.role"
HOST = "humanize.host"
PID = "humanize.pid"


# Imported by the swarm and Slurm machines.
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


# Imported by the swarm and Slurm machines.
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
def _info(endpoint: Endpoint, where: str) -> dict[str, Any]:  # pyright: ignore[reportUnusedFunction]
    """What a daemon says of itself, asked for so long at most.

    Raises:
      EnvUnavailable: If there is no `docker` here.
      EnvConnectionError: If the daemon could not be asked, or did not answer in time.
    """
    from hmz.coganchor.machines import info

    if shutil.which("docker") is None:
        raise EnvUnavailable(f"{where}: docker was not found on this machine")
    try:
        return info(str(endpoint), _ASKING)
    except OSError as error:
        raise EnvConnectionError(f"could not connect to {where}: {error}") from error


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


@contextlib.contextmanager
def _unanswered(
    endpoint: Endpoint, name: str, *, service: bool = False
) -> Generator[None]:
    """Takes back what a daemon made after all, once asking it to was given up on.

    A daemon that is slow rather than gone -- one busy taking down a large container, say --
    may still make the container or the service it was asked for after the `docker` asking
    was given up on. Nothing that takes an environment down then knows of it: no id came
    back for it, and a container left made and never started is not among the running ones
    the next run sweeps for leftovers. So it is looked for by its exact name, and removed by
    the id it has where its labels say it is this user's, from this host and this process;
    anything else of that name is left alone, as is one the daemon gets round to later still.

    Args:
      endpoint: The daemon, or the swarm's manager.
      name: What the container or the service was to be called.
      service: Whether it is a swarm's service rather than a container.
    """
    try:
        yield
    except TimeoutError:
        _unmade(endpoint, name, service=service)
        raise


def _unmade(endpoint: Endpoint, name: str, *, service: bool) -> None:
    """Removes the container or service of exactly this name, where this process made it."""
    kind = ("service",) if service else ()
    try:
        said = subprocess.run(
            endpoint.docker(
                *kind, "inspect", *(() if service else ("--type", "container")), name
            ),
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
            timeout=_ASKING,
            check=False,
        )
        found = cast(
            "list[dict[str, Any]]",
            json.loads(said.stdout or "[]") if said.returncode == 0 else [],
        )
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return  # still not answering: what it makes later is past finding from here
    for one in found:
        if service:
            spec = cast("dict[str, Any]", one.get("Spec") or {})
            named, made = str(spec.get("Name") or ""), str(one.get("ID") or "")
        else:
            spec = cast("dict[str, Any]", one.get("Config") or {})
            named = str(one.get("Name") or "").removeprefix("/")
            made = str(one.get("Id") or "")
        labels = cast("dict[str, str]", spec.get("Labels") or {})
        if named != name or not made:
            continue
        if not _here(labels) or labels.get(PID) != str(os.getpid()):
            continue  # somebody else's of the same name, which is not this run's to remove
        with contextlib.suppress(OSError, subprocess.TimeoutExpired):
            subprocess.run(
                endpoint.docker(*kind, "rm", *(() if service else ("--force",)), made),
                capture_output=True,
                stdin=subprocess.DEVNULL,
                timeout=_ASKING,
                check=False,
            )
