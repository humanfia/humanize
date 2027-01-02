"""What a harness is refused with that cannot run where its session was asked to have it."""

from __future__ import annotations

from typing import TYPE_CHECKING

from .configuring import GATES
from .faults import told, unsupported
from .placing import HERE, spelled

if TYPE_CHECKING:
    from hmz.drivers._internal.wire import Fault
    from hmz.harnessdrivers._engine.config import AgentConfig

    from .configuring import Agent
    from .placing import Placement

__all__ = ["refused", "remembering", "ungated"]


def ungated(agent: Agent, hung: frozenset[str]) -> None:
    """Refuses the hooks that gate a CLI's tools to a CLI run on another machine.

    Its hook table names a program on this machine, which a CLI there cannot run.

    Raises:
      Fault: UnsupportedOperation, where any of them is hung.
    """
    gating = hung & GATES
    if not gating:
        return
    blocking = (
        "pre_tool_use" in gating and "blocking-pre-tool-use-hook" in agent.served.mixins
    )
    instead = (
        "run the role in a LocalEnv or a local/PATH environment"
        if blocking
        else "pass harness_env=<a LocalEnv>"
    )
    raise unsupported(
        f"a {' and a '.join(sorted(gating))} hook cannot gate the tools of a CLI on "
        f"another machine; {instead}"
    )


def refused(agent: Agent, placement: Placement, why: Fault) -> Fault:
    """A refusal, in the words a harness that cannot run where it was asked is refused in."""
    said = (
        f"{placement.where}: {agent.named}'s harness cannot run where harness_env "
        f"({_choice(placement)}) says: {why}"
    )
    return told(why.kind, said, **{k: v for k, v in why.data.items() if k != "kind"})


def remembering(agent: Agent, placement: Placement, config: AgentConfig) -> Fault:
    """The refusal of a harness asked to run where it cannot keep its memory as it is asked to."""
    scoped = config.memory and config.memory_dir is not None
    keeps = (
        "scopes its own memory to this machine's run directory"
        if scoped
        else "keeps its own memory out of a turn"
    )
    return refused(
        agent,
        placement,
        unsupported(
            f"{agent.harness} {keeps} only where this machine starts it; "
            "pass no harness_env, or a LocalEnv"
        ),
    )


def _choice(placement: Placement) -> str:
    """Where a session's harness was asked to run, in a refusal's words."""
    asked = placement.harness
    if asked.kind == "auto":
        return asked.kind
    on = asked.on
    if on is None or on.same(placement):
        return "env"
    return HERE if on.driver == HERE else spelled(on.driver, on.provider)
