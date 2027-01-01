"""What a driver whose owner starts its CLI asks of where that runs and what holds it there.

An agent driven by hand has no owner (`agent.runs` is None): its CLI runs here on work that is
here, and nobody holds it to anything. Nor has one of a copy of such a driver's package, which
starts its CLI itself as any package that is not of Humanize's own does: it is where the engine's
anchor has it and held by the engine's fence, which are asked here and nowhere else of these
drivers, and go with the last driver that starts its own.
"""

from __future__ import annotations

import logging
import os
import posixpath
import stat
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, NamedTuple

from hmz.coganchor.agents.config import Unserved
from hmz.coganchor.agents.hooks import UNTABLED
from hmz.coganchor.beneath import brought, unlinked

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Mapping, Sequence

    from hmz.coganchor.anchor import AnchorConfig
    from hmz.coganchor.owned import Housed
    from hmz.drivers._internal.model.accounts import Provider
    from hmz.harnessdrivers.engine import AgentBase, AgentConfig, Fence, Permit

__all__ = [
    "Grant",
    "Reach",
    "account_of",
    "directory",
    "goes_back",
    "grant",
    "granted",
    "hosts_needed",
    "in_mirror",
    "is_here",
    "is_local",
    "is_mirrored",
    "is_online",
    "is_permitted",
    "is_there",
    "ported",
    "program",
    "reach",
    "reads_of_home",
    "refuses_gate",
    "sign_in",
    "signed",
    "starts_in",
    "stays",
    "straight",
    "trusts_own_sandbox",
    "users_own",
    "work_of",
    "writes",
]

_log = logging.getLogger(__name__)


def directory(
    among: str | Path | None = None, prefix: str = "hmz."
) -> tempfile.TemporaryDirectory[str]:
    """A directory that this user alone enters, gone once it is cleaned up or let go of.

    Args:
      among: The one that it is made in, or None for the temporary directory.
      prefix: What its name begins with.
    """
    return tempfile.TemporaryDirectory(
        prefix=prefix, dir=among, ignore_cleanup_errors=True
    )


def stays(agent: AgentBase) -> None:
    """Refuses a session whose owner runs its CLI on another machine, for a CLI only driven here.

    Raises:
      NotImplementedError: For such a session, which its owner may open again with the CLI here.
    """
    if agent.runs is not None and agent.runs.where != "here":
        raise NotImplementedError(
            f"{agent.backend} is driven only where this machine starts it; "
            "pass no harness_env, or a LocalEnv"
        )


def account_of(agent: AgentBase, config: AgentConfig) -> Provider | None:
    """The account that an agent is to run as at a config, or None for one that names none."""
    from hmz.coganchor import providers

    return providers.find(agent.backend, config.provider) if config.provider else None


def _anchored(agent: AgentBase, config: AgentConfig | None) -> AnchorConfig | None:
    """Its anchor, or at a config not settled yet the one that says, which brings nothing up."""
    return agent.anchor if config is None else getattr(config.machine, "anchor", None)


def is_here(agent: AgentBase, config: AgentConfig | None = None) -> bool:
    """Whether this machine runs its CLI, on work of this machine or in a mirror of another's.

    Args:
      agent: The agent.
      config: What it is to run at, or None for what it runs at now.
    """
    if agent.runs is not None:
        return agent.runs.where == "here"
    from hmz.coganchor.anchor import elsewhere

    anchor = _anchored(agent, config)
    return anchor is None or not (anchor.native or elsewhere(anchor))


def straight(path: str) -> int:
    """A descriptor of a directory of this machine that is reached through no link, to be closed.

    Raises:
      OSError: It is not there, or a name on the way to it is a link or no directory.
    """
    return unlinked(path)


def goes_back(
    agent: AgentBase, home: Housed, whence: str, names: Sequence[str]
) -> None:
    """Has what a program changes of what its home has a copy of go back as the home closes.

    Its owner copies and brings nothing back. What is new or changed goes to where it was copied
    from, each file whole or not at all: out of no link and through none, only where the agent may
    write, and never over what is newer by then. What cannot is logged and left.

    Args:
      agent: The agent.
      home: The home, in which nothing has been started yet.
      whence: The directory it stands for.
      names: What is copied, each a file or a directory, as it is called in both.

    Raises:
      OSError: Something on the way to one of them is a link, which nothing would go back through.
    """
    assert home.at is not None  # noqa: S101 -- only a CLI of this machine is copied from here
    root, held = os.path.realpath(whence), os.path.realpath(home.at)
    was: dict[str, tuple[int, int]] = {}
    for name in names:
        if os.path.realpath(f"{root}/{name}") != f"{root}/{name}":
            raise OSError(f"{name} is or is in a link")
        was |= {file: _as(seen) for file, seen in _files(root, name)}

    def does() -> None:
        allowed = agent.permits(write=True)
        for file, seen in (one for name in names for one in _files(held, name)):
            if was.get(file) == _as(seen):
                continue
            try:
                _returned(f"{held}/{file}", f"{root}/{file}", seen, allowed)
            except OSError as why:
                _log.warning("could not write %s back: %s", file, why)

    home.ending(does)


def _as(seen: os.stat_result) -> tuple[int, int]:
    """What tells whether a file was changed, in a copy of it too, which keeps its times."""
    return seen.st_mtime_ns, seen.st_size


def _files(root: str, name: str) -> Iterator[tuple[str, os.stat_result]]:
    """The files at a path in a directory and beneath it, by their path there, no link followed."""
    try:
        seen = os.lstat(f"{root}/{name}")
        if stat.S_ISREG(seen.st_mode):
            yield name, seen
        elif stat.S_ISDIR(seen.st_mode):
            for one in os.listdir(f"{root}/{name}"):  # noqa: PTH208 -- names
                yield from _files(root, f"{name}/{one}")
    except OSError:  # Which is gone, or is not this user's to read.
        return


def _returned(
    source: str, into: str, seen: os.stat_result, allowed: Callable[[str], bool]
) -> None:
    """Writes one file to where its copy was taken from, unless what is there is newer."""
    try:
        there = os.lstat(into)
    except FileNotFoundError:
        pass
    else:
        if _as(there) == _as(seen) or there.st_mtime_ns > seen.st_mtime_ns:
            return
        if not stat.S_ISREG(there.st_mode):
            raise OSError("what is there is no file")
    # Judged where links lead, which is elsewhere where there is any.
    brought(
        source,
        into,
        lambda at: at == source,
        lambda at: (at == into or into.startswith(f"{at}/")) and allowed(at),
        replace=True,
    )


def is_mirrored(agent: AgentBase) -> bool:
    """Whether this machine runs its CLI in a mirror of work that is on another."""
    return is_here(agent) and agent.works_afar


def is_local(agent: AgentBase) -> bool:
    """Whether this machine runs its CLI on work of its own."""
    if agent.runs is not None:
        return agent.runs.where == "here" and not agent.works_afar
    return agent.config.machine is None


def is_there(agent: AgentBase, config: AgentConfig | None = None) -> bool:
    """Whether its CLI is the one of the machine its work is on, which is not brought up for it.

    Args:
      agent: The agent.
      config: What it is to run at, or None for what it runs at now.
    """
    if agent.runs is not None:
        return agent.runs.where == "there"
    from hmz.coganchor.machines import AnchoredConfig

    of: Any = agent
    if config is None and (anchor := of._anchor) is not None:  # noqa: SLF001
        return bool(anchor.native)
    # Not up yet, which only one named outright says of before.
    machine = (config or agent.config).machine
    return isinstance(machine, AnchoredConfig) and machine.anchor.native


def trusts_own_sandbox(agent: AgentBase, cli: str) -> bool:
    """Whether `sandbox.native` names a CLI, and this machine runs it on work of its own.

    As the settings are now: an owner says what they were as its session was opened, which is
    not enough once the person has taken the name away, and is needed all the same, since that
    owner starts none without a fence otherwise.

    Args:
      agent: The agent.
      cli: What the settings call its CLI, which another package that drives it does not change.
    """
    if not is_local(agent) or (agent.runs is not None and not agent.runs.native):
        return False
    from hmz.coganchor.fence import natives

    return cli in natives()


def refuses_gate(agent: AgentBase) -> None:
    """Refuses a gate to a turn whose CLI runs in a mirror of the machine its work is on.

    Raises:
      Unserved: For such a turn, saying what to do instead.
    """
    if is_mirrored(agent):
        raise Unserved(UNTABLED)


def is_online(agent: AgentBase, config: AgentConfig | None = None) -> bool:
    """Whether what holds its CLI leaves it the network, as nothing at all does.

    Args:
      agent: The agent.
      config: What it is to run at, or None for what it runs at now.
    """
    held = (config or agent.config).fence if agent.permit is None else agent.permit
    return held is None or held.online


def is_permitted(agent: AgentBase) -> bool:
    """Whether it has a permission, an open one too: only an agent driven by hand has none.

    What tells a CLI to ask for no approval, which nobody watching a flow's turn would give.
    """
    return agent.permit is not None or agent.config.fence is not None


def writes(agent: AgentBase, config: AgentConfig | None = None) -> bool | None:
    """Whether what holds its CLI lets anything be written, or None where nothing does.

    What tells a CLI whether to have its file-writing tools: one that may write nowhere has none
    of them, and one that may write somewhere has them all, held to where by its fence.

    Args:
      agent: The agent.
      config: What it is to run at, or None for what it runs at now.
    """
    if agent.permit is not None:
        return _writes(agent.permit)
    fence = (config or agent.config).fence
    return None if fence is None else fence.writes


def _writes(permit: Permit) -> bool:
    return not permit.fenced or "write" in _standing(permit).values()


def _standing(permit: Permit) -> dict[str, str]:
    """The rules that no later one takes away, each path with its access."""
    rules = permit.rules
    return {
        path: access
        for at, (path, access) in enumerate(rules)
        if not any(_holds(later, path) for later, _ in rules[at + 1 :])
    }


def _holds(root: str, path: str) -> bool:
    return root in ("/", path) or path.startswith(f"{root}/")


def sign_in(agent: AgentBase, name: str) -> Path | None:
    """The file of its account that answers a credential file of its CLI's, by that one's name.

    None where its account has none for it, or it runs as the user does.
    """
    from hmz.coganchor import providers

    account = agent.provider
    kept = () if account is None else providers.swaps(account)
    return next((Path(at) for real, at in kept if Path(real).name == name), None)


@dataclass(frozen=True, slots=True, kw_only=True)
class Grant:
    """What an agent is held to, as a sandbox that a CLI has of its own is told it.

    Attributes:
      online: Whether it may reach the network.
      open: Whether it is held to nothing.
      writes: Whether it may write anywhere.
      outward: Whether it may write anywhere but where it works.
      plain: Whether it reads everything, and writes all that is beneath each of `roots`: what a
        list of directories to write says in full.
      roots: The directories it writes.
    """

    online: bool
    open: bool
    writes: bool
    outward: bool
    plain: bool
    roots: tuple[str, ...]

    def may_write(self, path: str) -> bool:
        """Whether a path is one of its roots, or beneath one."""
        at = posixpath.normpath(path)
        return any(_holds(root, at) for root in self.roots)


def grant(agent: AgentBase) -> Grant | None:
    """What an agent is held to, by whatever holds it, or None for one driven by hand."""
    if agent.permit is not None:
        return _permitted(agent.permit)
    fence = agent.config.fence
    return None if fence is None else granted(fence)


def _permitted(permit: Permit) -> Grant:
    if not permit.fenced:
        return Grant(
            online=permit.online,
            open=True,
            writes=True,
            outward=True,
            plain=True,
            roots=("/",),
        )
    standing = _standing(permit)
    written = [path for path, access in standing.items() if access == "write"]
    # A fence that writes where it works writes the temporary directories too, whatever a rule at
    # one of them says.
    own = (permit.cwd, *_temporary()) if permit.writes(permit.cwd) else ()
    whole = ("/",) if permit.whole else ()
    roots = tuple(dict.fromkeys((*own, *whole, *written)))
    taken = any(
        any(root != path and _holds(root, path) for root in roots)
        if access == "read"
        else access == "none"
        for path, access in standing.items()
        if path not in roots
    )
    return Grant(
        online=permit.online,
        open=permit.online and "/" in roots and not taken,
        writes=bool(written),
        outward=any(not _holds(permit.cwd, path) for path in (*whole, *written)),
        plain=not taken and ("/" in roots or standing.get("/") == "read"),
        roots=roots,
    )


def granted(fence: Fence) -> Grant:
    """What a fence grants the CLI it is put around."""
    return Grant(
        online=fence.online,
        open=fence.open,
        writes=fence.writes,
        outward=fence.outward,
        plain=not (fence.keep or fence.deny) and fence.allows("/"),
        roots=fence.write,
    )


def _temporary() -> tuple[str, ...]:
    """The directories for what is temporary, each as it is spelled and with its links followed."""
    named = os.environ.get("TMPDIR", "")
    spelled = ("/tmp", "/var/tmp", *((named,) if named.startswith("/") else ()))  # noqa: S108
    return tuple(
        dict.fromkeys(one for path in spelled for one in (path, os.path.realpath(path)))
    )


def program(command: str) -> str:
    """What a CLI is asked for as, for a question no session has: an owner knows where it is."""
    from hmz.coganchor import backends, owned

    if owned.bound() is not None:
        return command
    return backends.elsewhere(command) or command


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
        # What a permission says of where the CLI works says nothing of the home that is in, but
        # for one that is said of the home itself.
        rules=[
            ("." if path == runs.cwd and not permit.whole else path, one)
            for path, one in permit.rules
        ],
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


def signed(agent: AgentBase) -> dict[str, str]:
    """The variables its CLI is signed in and configured by, which alone are to open a host.

    Those of its account, over this process's own less what would sign it in as another: never one
    that a flow sets for its turns.
    """
    from hmz.coganchor.backends import named
    from hmz.coganchor.providers import composed

    return composed(agent.provider, named(agent.backend))


def hosts_needed(
    agent: AgentBase,
    hosts: Callable[[Mapping[str, str], str | None], list[str]],
    work: str,
) -> list[str]:
    """The hosts that the owner of an agent's CLI is asked to let it reach.

    Those that the CLI is configured to call, by all that it reads, and of them the ones that its
    user configures it to call: never one that a flow or a project says alone, nor one that it is
    configured away from.

    Args:
      agent: The agent.
      hosts: Those that an environment has it call, by every file it names; or by its user's own
        alone, given where the CLI works.
      work: Where that is.
    """
    of: Any = agent
    environ = of._environ() or os.environ  # noqa: SLF001
    trusted = hosts(signed(agent), work)
    return [one for one in hosts(environ, None) if one in trusted]


def users_own(path: str | os.PathLike[str], work: str | None = "") -> str | None:
    """A file that its user configures a CLI by, as text, or None where there is none.

    None too for one that a relative path names, which is wherever the CLI works, and for one that
    lies in `work`, links followed, unless the user's home does as well: a project's, and so for
    whoever writes in it to change, which is not to open a host. With None for `work`, whoever's
    it is.

    Raises:
      OSError: If it is there and cannot be read.
      ValueError: If it is not text.
    """
    at = Path(path)
    if work is not None and not at.is_absolute():
        return None
    if work:
        real, root = at.resolve(), Path(work).resolve()
        home = Path("~").expanduser().resolve()
        if real.is_relative_to(root) and not home.is_relative_to(root):
            return None
    try:
        return at.read_text(encoding="utf-8")
    except FileNotFoundError:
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
