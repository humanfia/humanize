"""What a driver whose owner starts its CLI asks of where that runs and what holds it there.

For an agent driven by hand, which has no owner (`agent.runs` is None), its CLI runs here on work
that is here, and nobody holds it to anything.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from hmz.coganchor.agents.config import Unserved
from hmz.coganchor.agents.hooks import UNTABLED

if TYPE_CHECKING:
    from hmz.harnessdrivers.engine import AgentBase, Permit

__all__ = ["is_here", "is_mirrored", "is_online", "refuses_gate", "writes"]


def is_here(agent: AgentBase) -> bool:
    """Whether this machine runs its CLI, on work of this machine or in a mirror of another's."""
    return agent.runs is None or agent.runs.where == "here"


def is_mirrored(agent: AgentBase) -> bool:
    """Whether this machine runs its CLI in a mirror of work that is on another."""
    return is_here(agent) and agent.works_afar


def refuses_gate(agent: AgentBase) -> None:
    """Refuses a gate to a turn whose CLI runs in a mirror of the machine its work is on.

    Raises:
      Unserved: For such a turn, saying what to do instead.
    """
    if is_mirrored(agent):
        raise Unserved(UNTABLED)


def is_online(permit: Permit | None) -> bool:
    """Whether a permission leaves the network; None is no permission, which cuts nothing."""
    return permit is None or permit.online


def writes(permit: Permit) -> bool:
    """Whether a permission lets anything be written, by the rules that no later one takes away.

    What tells a CLI whether to have its file-writing tools: one that may write nowhere has none
    of them, and one that may write somewhere has them all, held to where by its fence.
    """
    rules = permit.rules
    return not permit.fenced or any(
        access == "write"
        and not any(_holds(later, path) for later, _ in rules[at + 1 :])
        for at, (path, access) in enumerate(rules)
    )


def _holds(root: str, path: str) -> bool:
    return root in ("/", path) or path.startswith(f"{root}/")
