"""What a driver whose owner starts its CLI asks of where that runs and what holds it there.

An agent driven by hand has no owner (`agent.runs` is None): its CLI runs here on work that is
here, and nobody holds it to anything. Nor has one of a copy of such a driver's package, which
starts its CLI itself as any package that is not of Humanize's own does: it is where the engine's
anchor has it and held by the engine's fence, which are asked here and nowhere else of these
drivers, and go with the last driver that starts its own.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any, NamedTuple

from hmz.coganchor.agents.config import Unserved
from hmz.coganchor.agents.hooks import UNTABLED

if TYPE_CHECKING:
    import os
    from collections.abc import Callable, Mapping

    from hmz.harnessdrivers.engine import AgentBase, Permit

__all__ = [
    "Reach",
    "in_mirror",
    "is_here",
    "is_mirrored",
    "is_online",
    "is_permitted",
    "ported",
    "reach",
    "reads_of_home",
    "refuses_gate",
    "signed",
    "starts_in",
    "users_own",
    "users_said",
    "work_of",
    "writes",
]


def is_here(agent: AgentBase) -> bool:
    """Whether this machine runs its CLI, on work of this machine or in a mirror of another's."""
    if agent.runs is not None:
        return agent.runs.where == "here"
    from hmz.coganchor.anchor import elsewhere

    anchor = agent.anchor
    return anchor is None or not (anchor.native or elsewhere(anchor))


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


def is_permitted(agent: AgentBase) -> bool:
    """Whether it has a permission, an open one too: only an agent driven by hand has none.

    What tells a CLI to ask for no approval, which nobody watching a flow's turn would give.
    """
    return agent.permit is not None or agent.config.fence is not None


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


class Reach(NamedTuple):
    """The files that what holds a CLI leaves it, for one whose own tools are told of them.

    Attributes:
      reads: Absolute paths of the CLI's machine it may read, with all beneath each.
      writes: Those it may write.
    """

    reads: tuple[str, ...]
    writes: tuple[str, ...]


def reach(agent: AgentBase) -> Reach | None:
    """What of its machine a CLI may reach, its own state included, or None where nothing holds it.

    To tell the CLI's tools what they are refused, in words: whoever starts the CLI holds it. What
    is carved out of a path is not said, nor is its scratch directory, which an owner makes and
    says to the CLI alone: most permissions that write have the temporary directory it is in.
    """
    if agent.permit is None:
        if (fence := agent.fenced()) is None:
            return None
        return Reach(fence.read, (*fence.write, *([fence.tmp] if fence.tmp else ())))
    permit, runs = agent.permit, agent.runs
    if runs is None or not permit.fenced:
        return None
    from hmz.coganchor import statepaths
    from hmz.coganchor.fence import Fence

    home = _users_home(agent)
    reads = [one for one in (runs.given, runs.skills) if one]
    if is_here(agent):
        reads += (str(one.at) for one in agent.loaded)
    state = statepaths.profile_for(agent.backend).state_paths
    writes = [one for one in (runs.home, runs.unpacked) if one]
    if home:
        writes += (f"{home}{one[1:]}" for one in state if one.startswith("~/"))
    if is_here(agent) and runs.kept:
        writes.append(runs.kept)
    fence = Fence.of(
        # What a permission says of where the CLI works says nothing of the home that is in.
        rules=[("." if path == runs.cwd else path, one) for path, one in permit.rules],
        online=permit.online,
        workdir=runs.cwd,
        home=home,
        read=reads,
        write=writes,
    )
    return Reach(fence.read, fence.write)


def _users_home(agent: AgentBase) -> str:
    """The home of the user its CLI runs as, on the CLI's machine, or "" where that is not known."""
    if is_here(agent) or agent.runs is None:
        return str(Path("~").expanduser())
    from hmz.coganchor.backends import named

    profile, at = named(agent.backend), agent.runs.home
    under = f"/{profile.home_dir}" if profile is not None and profile.home_dir else ""
    return at.removesuffix(under) if at and under and at.endswith(under) else ""


def reads_of_home(agent: AgentBase, name: str) -> bool:
    """Whether what holds its CLI lets it read a file of its user's home, or nothing holds it."""
    if agent.permit is None:
        fence = agent.config.fence
        return fence is None or fence.allows(Path.home() / name)
    permit = agent.permit
    return not permit.fenced or permit.reads(f"{_users_home(agent)}/{name}")


def ported(
    name: str,
    file: str,
    says: Callable[[Mapping[str, Any], Callable[[], str | None]], str],
) -> Callable[[Mapping[str, Any]], tuple[tuple[str, str], ...]]:
    """What a driver that starts its CLI itself merges into one file of a virtual home.

    Args:
      name: What the cog, which has a port of it, knows it by.
      file: The file.
      says: The text of it, of what is to be merged and what reads what the user's own says,
        None for none. That raises OSError or ValueError for one that cannot be read as text.

    Returns:
      What makes a session's `_merges` of what is to be merged.
    """
    from hmz.harnessdrivers._shared.host import named_merger
    from hmz.harnessdrivers.engine import merged

    @named_merger(name)
    def merging(
        home: Path,
        given: dict[str, Any],
        readable: Callable[[str], bool],
        writable: Callable[[str], bool],
    ) -> None:
        del readable, writable
        at = home / file

        def theirs() -> str | None:
            return at.read_text(encoding="utf-8") if at.exists() else None

        at.write_text(says(given, theirs), encoding="utf-8")

    return lambda given: (merged(merging, given),)


def users_said(
    agent: AgentBase, read: Mapping[str, str | None], name: str
) -> str | None:
    """What a file of the user's says that a home is made from, or None for none.

    None too for one that its permission keeps from the CLI.

    Args:
      agent: The agent whose owner builds the home.
      read: What the owner read of the user's own home.
      name: The file, relative to that.

    Raises:
      ValueError: If it is there, on this machine, and the owner could not read it as text: what
        it says would go missing from the turn unsaid.
    """
    said, runs = read.get(name), agent.runs
    if said is None and runs is not None and runs.home and is_here(agent):
        at = f"{runs.home}/{name}"
        if Path(at).is_file() and agent.permits(write=False)(at):
            raise ValueError(f"{at} is not text that can be read")
    return said


def signed(agent: AgentBase) -> dict[str, str]:
    """The variables its CLI is signed in and configured by, which alone are to open a host.

    Those of its account, over this process's own less what would sign it in as another: never one
    that a flow sets for its turns.
    """
    from hmz.coganchor.backends import named
    from hmz.coganchor.providers import composed

    return composed(agent.provider, named(agent.backend))


def users_own(path: str | os.PathLike[str], work: str = "") -> str | None:
    """A file that its user configures a CLI by, as text, or None where there is none.

    None too for one that a relative path names, which is wherever the CLI works, and for one that
    lies in `work`, links followed, unless the user's home does as well: a project's, and so for
    whoever writes in it to change, which is not to open a host.
    """
    at = Path(path)
    if not at.is_absolute():
        return None
    if work:
        real, root = at.resolve(), Path(work).resolve()
        home = Path("~").expanduser().resolve()
        if real.is_relative_to(root) and not home.is_relative_to(root):
            return None
    try:
        return at.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return None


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
