"""What each installed driver states of itself, as the daemon answers it."""

from __future__ import annotations

import functools
from dataclasses import dataclass
from typing import Any

from hmz.flows.agents import HARNESS_AGENTS, HarnessKind
from hmz.flows.errors import FlowRuntimeError
from hmz.flows.wire import Fault

from .capabilities import capabilities_of, mixins_named
from .client import LostError
from .link import daemon, linked

__all__ = ["EnvDriver", "Harness", "env", "harness", "nowhere"]


@dataclass(frozen=True, slots=True)
class Harness:
    """What a harness driver serves.

    Attributes:
      mixins: The agent mixins.
      reflective: The modes of reflective tool it takes.
      environment: Whether its turns work in an environment.
    """

    mixins: frozenset[type]
    reflective: frozenset[str]
    environment: bool


@dataclass(frozen=True, slots=True)
class EnvDriver:
    """What an env driver serves.

    Attributes:
      id: What `-e` names it by.
      env_mixins: The machine mixins -- `cpu`, `memory`, `gpu`, `image` -- an environment on
        it may be declared with.
      pool: The pool roles it fills: `accelerated` those capping GPUs too, `compute` those
        capping CPUs and memory alone, `none` no pool at all.
    """

    id: str
    env_mixins: frozenset[str]
    pool: str


def _said(kind: str, id_: str) -> dict[str, Any] | None:
    try:
        return daemon().asks("driver.get", {"type": kind, "id": id_})
    except Fault as fault:
        if fault.kind == "NotFound":
            return None
        raise FlowRuntimeError(fault.message) from None
    except LostError as lost:
        raise FlowRuntimeError(str(lost)) from None


def _own(kind: HarnessKind) -> Harness:
    """What one of Humanize's own harness drivers serves, as its `hmz.toml` states it."""
    called = kind is HarnessKind.LITELLM  # a model called directly: it has no shell
    return Harness(
        capabilities_of(HARNESS_AGENTS[kind]),
        frozenset({"mcp"} if called else {"cli", "mcp"}),
        environment=not called,
    )


@functools.cache
def harness(id_: str) -> Harness | None:
    """The harness driver of an id, or None for one not installed.

    With no daemon to ask, Humanize's own are answered for here.

    Raises:
      FlowRuntimeError: No daemon is there to ask of any other.
    """
    if not linked():
        for kind in HARNESS_AGENTS:
            if kind == id_:
                return _own(kind)
    said = _said("harness", id_)
    if said is None:
        return None
    return Harness(
        mixins_named(said["agent_mixins"]),
        frozenset(said["reflective"]),
        said["environment"],
    )


@functools.cache
def env(id_: str) -> EnvDriver | None:
    """The env driver of an id, or None for one not installed.

    Raises:
      FlowRuntimeError: No daemon is there to ask.
    """
    said = _said("env", id_)
    if said is None:
        return None
    return EnvDriver(id_, frozenset(said["env_mixins"]), said["pool"])


def nowhere(id_: str) -> bool:
    """Whether a harness's turns work nowhere, and are given no environment."""
    said = harness(id_)
    return said is not None and not said.environment
