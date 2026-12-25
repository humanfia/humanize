"""3-layer placement resolver for `flow_env`, environment roles, and agent roles.

Layers:
  1. **Hard Requirements** — Every selected machine or agent MUST satisfy the role's
     declared driver/harness binding, capability mixins, and resource floors
     (`cpu_count`, `memory`, `gpu_count`, `gpu_memory`). Violations raise
     :class:`~hmz.flows.CapabilityMissing`, :class:`~hmz.flows.HarnessMismatch`, or
     :class:`~hmz.flows.ResourceUnmet`.
  2. **Flow Defaults + Opt-In Auto-Selection** — When no explicit override is given,
     ONLY machines with ``auto=True`` and default/opt-in nous participate. A flow's
     declared soft default (``default_env`` / ``default_agent``) is preferred when it
     identifies an eligible opt-in candidate; non-opt-in machines are NEVER auto-selected.
  3. **Explicit Override** — An explicit ``flow_env``, ``-e``, or ``-a`` override always
     takes precedence over Layer 2 (even when targeting a machine with ``auto=False``),
     while still being validated strictly against Layer 1.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Any

from hmz.daemon._internal.model import EnvSpecError
from hmz.flows import (
    CapabilityMissing,
    EnvDriverKind,
    HarnessKind,
    HarnessMismatch,
    ResourceUnmet,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from hmz.daemon._internal.model.kinds import EnvSpec

    from .declaring import AgentRole, EnvRole

__all__ = [
    "AgentCandidate",
    "MachineCandidate",
    "PlacementDecision",
    "check_agent_hard_requirements",
    "check_env_hard_requirements",
    "parse_flow_env_spec",
    "resolve_agent_placement",
    "resolve_env_placement",
]


@dataclass(frozen=True, slots=True)
class MachineCandidate:
    """One candidate machine / environment available to the placement resolver."""

    spec: str
    driver: EnvDriverKind
    provider: str = ""
    workdir: PurePosixPath = field(default_factory=lambda: PurePosixPath("/"))
    auto: bool = False
    cpu_count: int = 1
    memory: int = 0
    gpu_count: int = 0
    gpu_memory: int = 0
    capabilities: frozenset[type[Any]] = field(default_factory=frozenset[type[Any]])


@dataclass(frozen=True, slots=True)
class AgentCandidate:
    """One candidate agent / nous available to the placement resolver."""

    spec: str
    harness: HarnessKind
    auto: bool = False
    is_default: bool = False
    capabilities: frozenset[type[Any]] = field(default_factory=frozenset[type[Any]])


@dataclass(frozen=True, slots=True)
class PlacementDecision[T]:
    """Result of 3-layer placement resolution."""

    selected: T
    layer: int
    reason: str


def parse_flow_env_spec(spec: str) -> EnvSpec:
    """Parse a standalone ``flow_env`` spec using the unified ``-e`` grammar.

    Accepts ``DRIVER[@MACHINE][/WORKDIR]`` or ``DRIVER@[ADDRESS]/WORKDIR`` without a
    leading ``role=`` prefix.
    """
    from .specs import parse_envs

    cleaned = spec.strip()
    if not cleaned or "=" in cleaned.split("/", 1)[0].split("@", 1)[0]:
        raise EnvSpecError(
            f"flow_env {spec!r}: expected <driver>[@<machine>][/<workdir>]"
        )
    parsed = parse_envs([f"flow_env={cleaned}"])
    return parsed[0]


def check_env_hard_requirements(
    role: EnvRole,
    candidate: MachineCandidate,
    *,
    label: str | None = None,
) -> None:
    """Layer 1: Validate a candidate machine against an ``EnvRole``'s hard requirements.

    Raises:
      CapabilityMissing: If the candidate's driver or capabilities do not satisfy ``role``.
      ResourceUnmet: If the candidate's CPU, memory, or GPU resources are below ``role``.
    """
    who = label or role.name
    if role.driver is not None and candidate.driver != role.driver:
        raise CapabilityMissing(
            f"{who}: requires driver {role.driver}, but {candidate.spec!r} uses {candidate.driver}"
        )
    if role.capabilities:
        lacking = role.capabilities - candidate.capabilities
        if lacking:
            names = ", ".join(sorted(one.__name__ for one in lacking))
            raise CapabilityMissing(
                f"{who}: requires {names}, which {candidate.spec!r} does not support"
            )
    for asked, has, what in (
        (role.cpu_count, candidate.cpu_count, "CPUs"),
        (role.memory, candidate.memory, "bytes of memory"),
        (role.gpu_count, candidate.gpu_count, "GPUs"),
        (role.gpu_memory, candidate.gpu_memory, "bytes of memory per GPU"),
    ):
        if has < asked:
            raise ResourceUnmet(
                f"{who}: requires {asked} {what}, but {candidate.spec!r} has {has}"
            )


def check_agent_hard_requirements(
    role: AgentRole,
    candidate: AgentCandidate,
    *,
    label: str | None = None,
) -> None:
    """Layer 1: Validate a candidate agent against an ``AgentRole``'s hard requirements.

    Raises:
      HarnessMismatch: If the candidate's harness does not match ``role.harness``.
      CapabilityMissing: If the candidate lacks required mixins or reflective tool modes.
    """
    who = label or role.name
    if role.harness is not None and candidate.harness != role.harness:
        raise HarnessMismatch(
            f"{who}: requires harness {role.harness}, but {candidate.spec!r} uses "
            f"{candidate.harness}"
        )
    if role.capabilities:
        lacking = role.capabilities - candidate.capabilities
        if lacking:
            names = ", ".join(sorted(one.__name__ for one in lacking))
            raise CapabilityMissing(
                f"{who}: requires {names}, which {candidate.harness} does not support"
            )
    unserved = role.unserved(candidate.harness)
    if unserved is not None:
        raise CapabilityMissing(f"{who}: {unserved}")


def _env_meets(role: EnvRole, candidate: MachineCandidate) -> Exception | None:
    try:
        check_env_hard_requirements(role, candidate)
    except (CapabilityMissing, ResourceUnmet) as error:
        return error
    return None


def _agent_meets(role: AgentRole, candidate: AgentCandidate) -> Exception | None:
    try:
        check_agent_hard_requirements(role, candidate)
    except (HarnessMismatch, CapabilityMissing) as error:
        return error
    return None


def resolve_env_placement(
    role: EnvRole,
    candidates: Sequence[MachineCandidate],
    *,
    explicit: MachineCandidate | None = None,
) -> PlacementDecision[MachineCandidate]:
    """Resolve placement for ``flow_env`` or an environment role across all 3 layers.

    - **Layer 3 (Explicit override):** If ``explicit`` is provided, validate it against
      Layer 1 and return it (regardless of ``explicit.auto``).
    - **Layer 2 (Flow defaults + opt-in auto-selection):** Filter strictly to candidates
      with ``candidate.auto is True``. Prefer a candidate matching ``role.default_env``
      if it satisfies Layer 1; otherwise select the first eligible ``auto=True`` candidate.
    - **Layer 1 (Hard requirements):** If no eligible candidate satisfies Layer 1, raise
      ``ResourceUnmet`` (or ``CapabilityMissing`` if every failure was capability/driver).
    """
    if explicit is not None:
        check_env_hard_requirements(role, explicit)
        return PlacementDecision(
            selected=explicit,
            layer=3,
            reason=f"explicit override {explicit.spec!r}",
        )

    opt_in = [c for c in candidates if c.auto is True]
    if not opt_in:
        raise ResourceUnmet(
            f"{role.name}: no opt-in (auto=True) machine available for auto-selection"
        )

    # Layer 2a: prefer flow soft default if it matches an opt-in candidate meeting Layer 1.
    if role.default_env:
        for candidate in opt_in:
            if (
                candidate.spec == role.default_env
                and _env_meets(role, candidate) is None
            ):
                return PlacementDecision(
                    selected=candidate,
                    layer=2,
                    reason=f"flow default {candidate.spec!r}",
                )

    # Layer 2b: auto-select first eligible opt-in candidate meeting Layer 1.
    errors: list[Exception] = []
    for candidate in opt_in:
        err = _env_meets(role, candidate)
        if err is None:
            return PlacementDecision(
                selected=candidate,
                layer=2,
                reason=f"auto-selected opt-in machine {candidate.spec!r}",
            )
        errors.append(err)

    # Prefer reporting ResourceUnmet if any opt-in candidate failed on resources.
    for err in errors:
        if isinstance(err, ResourceUnmet):
            raise err
    raise errors[0]


def resolve_agent_placement(
    role: AgentRole,
    candidates: Sequence[AgentCandidate],
    *,
    explicit: AgentCandidate | None = None,
) -> PlacementDecision[AgentCandidate]:
    """Resolve placement for an agent role across all 3 layers.

    - **Layer 3 (Explicit override):** If ``explicit`` is provided, validate against Layer 1.
    - **Layer 2 (Flow defaults + opt-in/default auto-selection):** Restrict exclusively
      to candidates with ``candidate.auto is True or candidate.is_default is True``.
      Prefer a candidate matching ``role.default_agent`` when eligible.
    """
    if explicit is not None:
        check_agent_hard_requirements(role, explicit)
        return PlacementDecision(
            selected=explicit,
            layer=3,
            reason=f"explicit override {explicit.spec!r}",
        )

    opt_in = [c for c in candidates if c.auto is True or c.is_default is True]
    if not opt_in:
        raise CapabilityMissing(
            f"{role.name}: no default or opt-in nous available for auto-selection"
        )

    if role.default_agent:
        for candidate in opt_in:
            if (
                candidate.spec == role.default_agent
                and _agent_meets(role, candidate) is None
            ):
                return PlacementDecision(
                    selected=candidate,
                    layer=2,
                    reason=f"flow default {candidate.spec!r}",
                )

    errors: list[Exception] = []
    for candidate in opt_in:
        err = _agent_meets(role, candidate)
        if err is None:
            return PlacementDecision(
                selected=candidate,
                layer=2,
                reason=f"auto-selected opt-in nous {candidate.spec!r}",
            )
        errors.append(err)

    raise errors[0]
