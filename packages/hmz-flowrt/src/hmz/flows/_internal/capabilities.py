"""The mixins a role may be declared with, and the names a driver says it serves them by."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from hmz.flows import agents, envs

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

__all__ = [
    "AGENT_CAPABILITIES",
    "ENV_CAPABILITIES",
    "MACHINE_MIXINS",
    "capabilities_of",
    "machine_mixins_of",
    "mixins_named",
    "names_of",
]

#: Every mixin an agent role can be declared with.
AGENT_CAPABILITIES: frozenset[type] = frozenset(
    {
        agents.AskUserHookAgentMixin,
        agents.BlockingPreToolUseHookAgentMixin,
        agents.ForkAgentMixin,
        agents.ForkInPlaceAgentMixin,
        agents.GoalCommandAgentMixin,
        agents.LoopCommandAgentMixin,
        agents.MemoryAgentMixin,
        agents.PermissionRequestHookAgentMixin,
        agents.SteeringAgentMixin,
        agents.SubagentStartHookAgentMixin,
        agents.SubagentStopHookAgentMixin,
    }
)

#: Every behavior an environment role can be declared with. CPUs, memory and GPUs are amounts
#: rather than behavior, and `RewindableEnvMixin` is an interface other mixins implement.
ENV_CAPABILITIES: frozenset[type] = frozenset(
    {
        envs.BashEnvMixin,
        envs.FilesEnvMixin,
        envs.GitEnvMixin,
        envs.GitWorktreeEnvMixin,
        envs.ScratchDirEnvMixin,
        envs.ShellEnvMixin,
        envs.SubdirEnvMixin,
        envs.TemporaryClonedDirEnvMixin,
    }
)

#: The mixins that ask something of an environment's machine. They are told of a role, whose
#: machine is held to them, and grant nothing.
MACHINE_MIXINS: frozenset[type] = frozenset(
    {
        envs.CPUEnvMixin,
        envs.GPUEnvMixin,
        envs.ImageEnvMixin,
        envs.MemoryEnvMixin,
    }
)

_CAPABILITIES = AGENT_CAPABILITIES | ENV_CAPABILITIES


def _spelled(mixin: type) -> str:
    """The name a driver's `hmz.toml` gives an agent mixin, `fork-in-place` say."""
    bare = mixin.__name__.removesuffix("AgentMixin")
    return re.sub(r"(?<!^)(?=[A-Z])", "-", bare).lower()


#: Each mixin by its class's name, and each of an agent by the name a driver gives it too.
_NAMED: Mapping[str, type] = {
    **{one.__name__: one for one in _CAPABILITIES},
    **{_spelled(one): one for one in AGENT_CAPABILITIES},
}


def capabilities_of(declared: type) -> frozenset[type]:
    """Every agent or environment capability among a declared type's bases."""
    return frozenset(one for one in declared.__mro__ if one in _CAPABILITIES)


def machine_mixins_of(declared: type) -> frozenset[type]:
    """Every mixin among a declared type's bases that asks something of its machine."""
    return frozenset(one for one in declared.__mro__ if one in MACHINE_MIXINS)


def names_of(capabilities: Iterable[type]) -> list[str]:
    """Capabilities as the contract names them: by class, sorted."""
    return sorted(one.__name__ for one in capabilities)


def mixins_named(names: Iterable[str]) -> frozenset[type]:
    """The capabilities of those names; one no flow can declare is passed over."""
    return frozenset(_NAMED[one] for one in names if one in _NAMED)
