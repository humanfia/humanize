"""What a driver asks of where the owner of its session runs the CLI, and of what holds it there.

Of an agent with a session only: one that is made to be asked about has neither.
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

from hmz.drivers._internal.beneath import brought, unlinked
from hmz.harnessdrivers._engine.config import Unserved
from hmz.harnessdrivers._engine.hooks import UNTABLED

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Mapping, Sequence

    from hmz.drivers._internal.fence import Fence
    from hmz.drivers._internal.model.accounts import Provider
    from hmz.harnessdrivers._engine.owned import Housed
    from hmz.harnessdrivers.engine import AgentBase, AgentConfig, Permit

__all__ = [
    "Grant",
    "Reach",
    "account_of",
    "directory",
    "goes_back",
    "grant",
    "granted",
    "hosts_needed",
    "is_here",
    "is_local",
    "is_mirrored",
    "is_online",
    "is_there",
    "names_own_sandbox",
    "permit_writes",
    "reach",
    "reads_of_home",
    "refuses_gate",
    "sign_in",
    "signed",
    "stays",
    "straight",
    "trusts_own_sandbox",
    "users_own",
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
    if agent.runs.where != "here":
        raise NotImplementedError(
            f"{agent.backend} is driven only where this machine starts it; "
            "pass no harness_env, or a LocalEnv"
        )


def account_of(agent: AgentBase, config: AgentConfig) -> Provider | None:
    """The account that an agent is to run as at a config, or None for one that names none."""
    from hmz.harnessdrivers._engine import providers

    return providers.find(agent.backend, config.provider) if config.provider else None


def is_here(agent: AgentBase) -> bool:
    """Whether this machine runs its CLI, on work of this machine or in a mirror of another's."""
    return agent.runs.where == "here"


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
    return is_here(agent) and not agent.works_afar


def is_there(agent: AgentBase) -> bool:
    """Whether its CLI is the one of the machine its work is on, which is not brought up for it."""
    return agent.runs.where == "there"


def trusts_own_sandbox(agent: AgentBase, cli: str) -> bool:
    """Whether `sandbox.native` names a CLI, and this machine runs it on work of its own.

    As the settings are now: an owner says what they were as its session was opened, which is
    not enough once the person has taken the name away, and is needed all the same, since that
    owner starts none without a fence otherwise.

    Args:
      agent: The agent.
      cli: What the settings call its CLI, which another package that drives it does not change.
    """
    return is_local(agent) and agent.runs.native and names_own_sandbox(cli)


def names_own_sandbox(cli: str) -> bool:
    """Whether `sandbox.native` of this machine's settings names a CLI, as they are now."""
    from hmz.drivers._internal.fence import natives

    return cli in natives()


def refuses_gate(agent: AgentBase) -> None:
    """Refuses a gate to a turn whose CLI runs in a mirror of the machine its work is on.

    Raises:
      Unserved: For such a turn, saying what to do instead.
    """
    if is_mirrored(agent):
        raise Unserved(UNTABLED)


def is_online(agent: AgentBase) -> bool:
    """Whether what holds its CLI leaves it the network, as nothing at all does."""
    return agent.permit.online


def writes(agent: AgentBase) -> bool:
    """Whether what holds its CLI lets anything be written, as nothing at all does.

    What tells a CLI whether to have its file-writing tools: one that may write nowhere has none
    of them, and one that may write somewhere has them all, held to where by its fence.
    """
    return permit_writes(agent.permit)


def permit_writes(permit: Permit) -> bool:
    """The same of a permission alone."""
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
    from hmz.harnessdrivers._engine import providers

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


def grant(agent: AgentBase) -> Grant:
    """What an agent is held to, by whatever holds it."""
    permit = agent.permit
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
    permit, runs = agent.permit, agent.runs
    if not permit.fenced:
        return None
    from hmz.drivers._internal.fence import Fence
    from hmz.harnessdrivers._engine import statepaths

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
    if is_here(agent):
        return str(Path("~").expanduser())
    from hmz.harnessdrivers._engine.backends import named

    profile, at = named(agent.backend), agent.runs.home
    under = f"/{profile.home_dir}" if profile is not None and profile.home_dir else ""
    return at.removesuffix(under) if at and under and at.endswith(under) else ""


def reads_of_home(agent: AgentBase, name: str) -> bool:
    """Whether what holds its CLI lets it read a file of its user's home, or nothing holds it."""
    permit = agent.permit
    return not permit.fenced or permit.reads(f"{_users_home(agent)}/{name}")


def signed(agent: AgentBase) -> dict[str, str]:
    """The variables its CLI is signed in and configured by, which alone are to open a host.

    Those of its account, over this process's own less what would sign it in as another: never one
    that a flow sets for its turns.
    """
    from hmz.harnessdrivers._engine.backends import named
    from hmz.harnessdrivers._engine.providers import composed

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
