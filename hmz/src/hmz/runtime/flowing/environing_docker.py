"""What the container backends that are not packages yet share with docker's: kept for them.

Docker's own backend is the `docker` env backend package
(`hmz/src/hmz/envbackends/builtin/docker/`), which shares a runtime out through
:mod:`hmz.envbackends.sharing`. The swarm, Apple container and Slurm machines still share
theirs through what is left here -- the same labels, lock files and accounting, so that each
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
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, cast

from hmz.flows import (
    EnvConnectionError,
    EnvUnavailable,
    ResourceUnmet,
)
from hmz.model import machines

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Mapping, Sequence
    from pathlib import Path

    from hmz.coganchor.machines import Allocation
    from hmz.coganchor.transport import Endpoint


__all__ = [
    "HOST",
    "IMAGE",
    "LOCAL",
    "PID",
    "PROVIDER",
    "ROLE",
    "Asked",
    "Has",
    "Share",
    "shared",
]

#: What a container is started from where neither the role nor the runtime says: small, and
#: holding the `/bin/sh` the anchor needs.
IMAGE = "python:3.12-slim"

#: The runtime docker's default here is named by, where no runtime is written down under it.
LOCAL = "local"

#: What a container a harness runs in is started with besides what its runtime says. The
#: supervisor there borrows each command's descriptors from the agent with `pidfd_getfd`,
#: which docker's default seccomp profile refuses a container not given `CAP_SYS_PTRACE`.
#: One opened again through `/proc` stands in for a pipe or a tty, but not for a socket --
#: which is what opencode and Claude Code hand theirs -- and a command whose output could
#: not be borrowed runs and says nothing. Within the container and nowhere else: its
#: processes are the harness's own.
TRACING = ("--cap-add", "SYS_PTRACE")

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


# ---------------------------------------------------------------------------- what is free


@dataclass(frozen=True, slots=True)
class Asked:
    """What a role asks of a container: each amount 0 where it asks for none.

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
        daemon's host was asked which do.
      gpu_memory: Bytes of memory each GPU has, or 0 where nothing says.
      containers: How many containers may run at once, or 0 for no limit.
      listed: How many GPUs it lists, answering or not, or None for as many as `gpus`.
      known: Every other id a GPU of `gpus` is known by -- its index, its UUID -- mapped to
        the one it is handed out by, so that a container labelled with either holds it.
    """

    cpus: float
    memory: int
    gpus: tuple[str, ...]
    gpu_memory: int = 0
    containers: int = 0
    listed: int | None = None
    known: Mapping[str, str] = field(default_factory=dict[str, str])

    @property
    def bound(self) -> int:
        """How many GPUs it lists, answering or not."""
        return len(self.gpus) if self.listed is None else self.listed


@dataclass(frozen=True, slots=True)
class Share:
    """What one container is given: the hard limits it runs under.

    Attributes:
      cpus: CPUs, or None for no limit.
      memory: Bytes of memory, or None for no limit.
      gpus: The GPUs it is given, by id; none for none.
    """

    cpus: float | None
    memory: int | None
    gpus: tuple[str, ...]


def shared(
    asked: Asked,
    has: Has,
    held: Sequence[Allocation],
    *,
    where: str,
    role: str,
) -> Share:
    """What a container for a role is given out of what is left of a provider, or why not.

    Args:
      asked: What the role asks.
      has: What the runtime may hand out, all told.
      held: What each of its running containers already holds.
      where: The provider, as a message names it: `docker@<name>`, or `docker` here.
      role: The role, as a message names it.

    Returns:
      The share: exactly what was asked, and the first GPUs nobody holds.

    Raises:
      ResourceUnmet: Naming everything that is short, and who holds it.
    """
    short: list[str] = []
    if has.containers and len(held) >= has.containers:
        short.append(
            f"{where} runs {len(held)} of the {has.containers} containers it may"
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
                else " (its daemon lists no GPU by name: say which in the runtime's gpus)"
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
    """The GPUs a container holds, in words."""
    return "every GPU" if one.gpus == "all" else f"GPU {', '.join(one.gpus)}"


def _by(held: Sequence[Allocation], what: Callable[[Allocation], str]) -> str:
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


def _bytes(amount: int) -> str:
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
