"""What a driver whose owner starts its CLI asks of where that runs and what holds it there.

An agent driven by hand has no owner (`agent.runs` is None): its CLI runs here on work that is
here, and nobody holds it to anything. Nor has one of a copy of such a driver's package, which
starts its CLI itself as any package that is not of Humanize's own does: it is where the engine's
anchor has it and held by the engine's fence, which are asked here and nowhere else of these
drivers, and go with the last driver that starts its own.
"""

from __future__ import annotations

import os
import stat
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

from hmz.coganchor.agents.config import Unserved
from hmz.coganchor.agents.hooks import UNTABLED
from hmz.coganchor.beneath import brought, copied, unlinked

if TYPE_CHECKING:
    from hmz.harnessdrivers.engine import AgentBase, Permit

__all__ = [
    "directory",
    "in_mirror",
    "is_here",
    "is_mirrored",
    "is_online",
    "refuses_gate",
    "starts_in",
    "stays",
    "straight",
    "takes_in",
    "work_of",
    "writes",
]


def directory(
    among: str | Path, prefix: str = "hmz."
) -> tempfile.TemporaryDirectory[str]:
    """A directory made in one that the CLI is given, gone once it is cleaned up or let go of."""
    return tempfile.TemporaryDirectory(
        prefix=prefix, dir=among, ignore_cleanup_errors=True
    )


def is_here(agent: AgentBase) -> bool:
    """Whether this machine runs its CLI, on work of this machine or in a mirror of another's."""
    if agent.runs is not None:
        return agent.runs.where == "here"
    from hmz.coganchor.anchor import elsewhere

    anchor = agent.anchor
    return anchor is None or not (anchor.native or elsewhere(anchor))


def stays(agent: AgentBase) -> None:
    """Refuses a session whose owner runs its CLI on another machine, for a CLI only driven here.

    Raises:
      NotImplementedError: For such a session, which its owner may open again with the CLI here.
    """
    if agent.runs is not None and agent.runs.where != "here":
        raise NotImplementedError(
            f"{agent.backend} is driven only where it runs on this machine: leave where the "
            "harness runs unsaid, or have it run here"
        )


def straight(path: str) -> int:
    """A descriptor of a directory of this machine that is reached through no link, to be closed.

    Raises:
      OSError: It is not there, or a name on the way to it is a link or no directory.
    """
    return unlinked(path)


def takes_in(agent: AgentBase, source: str, home: str, name: str) -> None:
    """Copies what an agent may read of this machine into a home that its owner made.

    Reached through no link, with its times, and there whole or not at all, as what is changed
    in a home may go back to where it came from. Of a directory, what the agent may not read is
    left out.

    Args:
      agent: The agent.
      source: The file or the directory, which is no link itself.
      home: The home, where its CLI has not been started.
      name: What it is to be in there, where nothing is yet.

    Raises:
      OSError: It could not be.
    """
    readable = agent.permits(write=False)
    beside = Path(home, ".hmz-taken")
    if stat.S_ISDIR(os.lstat(source).st_mode):
        copied(source, beside, readable)
    else:
        brought(source, beside, readable, lambda at: at == os.path.realpath(beside))
    beside.rename(Path(home, name))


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


def is_online(agent: AgentBase) -> bool:
    """Whether what holds its CLI leaves it the network, as nothing at all does."""
    held = agent.config.fence if agent.permit is None else agent.permit
    return held is None or held.online


def writes(agent: AgentBase) -> bool | None:
    """Whether what holds its CLI lets anything be written, or None where nothing does.

    What tells a CLI whether to have its file-writing tools: one that may write nowhere has none
    of them, and one that may write somewhere has them all, held to where by its fence.
    """
    if agent.permit is not None:
        return _writes(agent.permit)
    fence = agent.config.fence
    return None if fence is None else fence.writes


def _writes(permit: Permit) -> bool:
    """By the rules that no later one takes away."""
    rules = permit.rules
    return not permit.fenced or any(
        access == "write"
        and not any(_holds(later, path) for later, _ in rules[at + 1 :])
        for at, (path, access) in enumerate(rules)
    )


def _holds(root: str, path: str) -> bool:
    return root in ("/", path) or path.startswith(f"{root}/")


def starts_in(session: Any) -> str | None:
    """Where a program of a session of its own is started, or None for where one is anyway."""
    if session._agent.anchor is not None:  # noqa: SLF001
        return None
    return session._workspace()  # noqa: SLF001


def in_mirror(session: Any, where: str) -> str:
    """A directory of the work as the CLI of a session has it. An owner says it as that already."""
    anchor = session._agent.anchor  # noqa: SLF001
    return where if anchor is None else session._mirrored(anchor, where)  # noqa: SLF001


def work_of(session: Any, path: str) -> bytes | None:
    """One file of a machine of the work that is not asked here, or None where nothing is there.

    Args:
      session: The session whose work it is of, which has an owner or works on another machine.
      path: The file, relative to where it works.

    Raises:
      OSError: It cannot be read, or that machine cannot be reached.
    """
    from hmz.harnessdrivers.engine import fetched, work_file

    if (anchor := session._agent.anchor) is None:  # noqa: SLF001
        return work_file(session, path)
    try:
        return fetched(anchor, f"{session.cwd}/{path}")
    except ValueError as why:
        raise OSError(str(why)) from why
