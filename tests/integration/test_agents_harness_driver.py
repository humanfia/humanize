"""What the flow API says of every harness of Humanize's own, held to the driver it is of.

Read of the daemon as any client reads it: `harnessdrivers.list` answers each harness's driver,
and `hmz.flows` names each harness, the mixins its agents serve and the modes of reflective
tool they take.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from hmz.flows import (
    HARNESS_AGENTS,
    REFLECTIVE_MODES,
    AskUserHookAgentMixin,
    BlockingPreToolUseHookAgentMixin,
    FlowRuntimeError,
    ForkAgentMixin,
    ForkInPlaceAgentMixin,
    GoalCommandAgentMixin,
    HarnessKind,
    LoopCommandAgentMixin,
    MemoryAgentMixin,
    PermissionRequestHookAgentMixin,
    SteeringAgentMixin,
    SubagentStartHookAgentMixin,
    SubagentStopHookAgentMixin,
)
from hmz.sdk.client import Client

if TYPE_CHECKING:
    from hmz.sdk.families.harnessdrivers import HarnessDriverPackage

pytestmark = pytest.mark.usefixtures("daemon")

#: Every agent mixin a driver may serve, by the name `agent-mixins` of its `hmz.toml` gives it.
MIXINS: dict[str, type] = {
    "ask-user-hook": AskUserHookAgentMixin,
    "blocking-pre-tool-use-hook": BlockingPreToolUseHookAgentMixin,
    "fork": ForkAgentMixin,
    "fork-in-place": ForkInPlaceAgentMixin,
    "goal-command": GoalCommandAgentMixin,
    "loop-command": LoopCommandAgentMixin,
    "memory": MemoryAgentMixin,
    "permission-request-hook": PermissionRequestHookAgentMixin,
    "steering": SteeringAgentMixin,
    "subagent-start-hook": SubagentStartHookAgentMixin,
    "subagent-stop-hook": SubagentStopHookAgentMixin,
}


def _builtin() -> dict[str, HarnessDriverPackage]:
    with Client.local() as client:
        listed = client.harnessdrivers.list().harness_drivers
    return {one.id: one for one in listed if one.origin == "builtin"}


def _served(serving: type) -> set[type]:
    """Every mixin a class serves: `fork` is a `fork-in-place` too."""
    return {one for one in serving.__mro__ if one in MIXINS.values()}


def test_every_constant_of_harness_kind_is_a_builtin_driver_and_each_driver_one() -> (
    None
):
    """`HarnessKind`'s constants are the flow API's names for the built-in drivers, no more."""
    assert {str(one) for one in HarnessKind} == set(_builtin())


def test_each_harness_protocol_serves_what_its_driver_says() -> None:
    """A protocol of `hmz.flows` written for a built-in is its `hmz.toml`, not a second say."""
    builtin = _builtin()
    for kind in HarnessKind:
        said, protocol = builtin[str(kind)], HARNESS_AGENTS[kind]
        assert getattr(protocol, "driver", "") == str(kind)
        named = [_served(MIXINS[one]) for one in said.agent_mixins]
        assert _served(protocol) == set[type]().union(*named), kind


@pytest.mark.xfail(
    strict=True,
    raises=FlowRuntimeError,
    reason="hmz.flows asks the daemon of a flow worker for the modes, which a test is not",
)
def test_each_harness_takes_the_modes_of_reflective_tool_its_driver_says() -> None:
    for name, said in _builtin().items():
        assert REFLECTIVE_MODES[HarnessKind(name)] == frozenset(said.reflective), name
