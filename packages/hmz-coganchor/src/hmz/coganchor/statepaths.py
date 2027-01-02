"""Knowing which files belong to the agent rather than to the project.

An agent's own runtime and state directory live on this machine and must keep
working here: rerouting ``~/.codex`` to the target would lose the session, and
rerouting one of the agent's runtime executables would make it impossible to
start or use its tools.  Everything else the agent touches belongs to the target.

The same split is what a fence draws: the agent writes its own state and only reads its own
programs (:func:`programs`, :func:`held`).
"""

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from hmz.coganchor.fence.judged import Judged

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

    from hmz.coganchor.fence import Fence
    from hmz.coganchor.harnessed import Mirroring

__all__ = [
    "AgentProfile",
    "ResolvedAgent",
    "held",
    "made",
    "profile_for",
    "programs",
    "resolve",
    "runtime",
]

#: How many links :func:`_led` follows on one path before it stops, as the kernel does.
_LINKS = 40


@dataclass(frozen=True, slots=True)
class AgentProfile:
    """What coganchor knows about one coding agent."""

    name: str
    #: Paths holding the agent's own state; always served from this machine.
    state_paths: tuple[str, ...] = ()


#: Directories that hold per-user state for *any* agent and should never be
#: mirrored, even when the workspace happens to contain them: Humanize's own
#: configuration, data, state and cache, where the XDG specification puts them
#: by default -- the providers a turn may be run as among them, credentials that
#: belong to this machine, never to the one the work lands on. ``~/.hmz`` and
#: ``~/.cache/humanize`` are where releases up to 0.3.0 kept their home and their
#: cache, which is not moved where it cannot be and is no less this machine's for
#: that. Wherever an ``XDG_*`` variable moves one of the four, ``_XDG_HOMES``
#: says, and the directory it names is kept here too.
COMMON_STATE_PATHS: tuple[str, ...] = (
    "~/.hmz",
    "~/.cache/humanize",
    "~/.cache/hmz",
    "~/.config/hmz",
    "~/.local/share/hmz",
    "~/.local/state/hmz",
)

#: The variables that move those four, each a directory Humanize's own is ``hmz`` in.
_XDG_HOMES: tuple[str, ...] = (
    "XDG_CONFIG_HOME",
    "XDG_DATA_HOME",
    "XDG_STATE_HOME",
    "XDG_CACHE_HOME",
)


@dataclass(slots=True)
class ResolvedAgent:
    """A launchable agent plus the paths that stay on this machine."""

    profile: AgentProfile
    program: str
    argv: list[str]
    local_paths: list[str] = field(default_factory=list[str])
    local_programs: list[str] = field(default_factory=list[str])


def profile_for(name: str) -> AgentProfile:
    """Return the profile its harness driver says ``name`` has, or a permissive generic one."""
    basename = os.path.basename(name)
    packaged = _mirrored(basename)
    if packaged is not None:
        return AgentProfile(name=packaged[0], state_paths=packaged[1].state_paths)
    return AgentProfile(name=basename)


def _mirrored(basename: str) -> tuple[str, Mirroring] | None:
    """The harness driver a program is, and what of it stays here, where a driver says so.

    A harness driver that keeps state of its own says which
    (:class:`~hmz.coganchor.harnessed.CanMirror`), by its names and the programs it launches.
    """
    from hmz.coganchor import harnessed

    try:
        held = harnessed.described()
    except Exception:  # noqa: BLE001 -- no registry: every program is a generic one
        return None
    for one in held.values():
        if basename in one.names or any(
            basename.startswith(prefix) for prefix in _launched(one.id)
        ):
            packaged = harnessed.capable(one.id, harnessed.CanMirror)
            if packaged is not None:
                return one.id, packaged.mirroring()
    return None


def _launched(id_: str) -> tuple[str, ...]:
    """The prefixes of the other programs a harness driver says are its CLI."""
    from hmz.coganchor import harnessed

    packaged = harnessed.capable(id_, harnessed.CanMirror)
    return packaged.mirroring().launched if packaged is not None else ()


def resolve(command: list[str]) -> ResolvedAgent:
    """Locate the agent named by ``command`` and classify its own files.

    Raises :class:`FileNotFoundError` if the program is not on ``PATH``.
    """
    if not command:
        raise ValueError("no agent command given")
    name = command[0]
    found = _found(name)
    if found is None:
        raise FileNotFoundError(f"{name}: not found on PATH")
    located = os.path.abspath(found)
    program = os.path.realpath(located)

    profile = profile_for(name)
    local_paths = [
        _expand(path) for path in (*profile.state_paths, *COMMON_STATE_PATHS)
    ]
    # A relative value is ignored, as the XDG specification has it.
    local_paths.extend(
        os.path.normpath(os.path.join(moved, "hmz"))
        for variable in _XDG_HOMES
        if os.path.isabs(moved := os.environ.get(variable, ""))
    )
    # Only the agent's own runtime stays here. Work helpers such as ripgrep
    # deliberately go to the target: running them against the partly materialised
    # mirror would return quietly wrong answers, which is worse than a visible failure.
    # A program the agent keeps in its own state directory is its own runtime, not a helper
    # for the work: grok installs its native binary under `~/.grok/bin` and re-execs it, and
    # sending that to the target sends the agent there with it. Those directories are
    # already answered from this machine as paths; this is the same claim about executing
    # them.
    local_programs = [
        located,
        program,
        *(_expand(path) for path in profile.state_paths),
    ]
    shebang = _shebang(program)
    if shebang:
        local_programs.append(shebang[0])
        local_programs.extend(_interpreter(shebang))
    local_programs.extend(runtime(name, program, shebang))
    local_programs.extend(_beside(program))

    return ResolvedAgent(
        profile=profile,
        program=program,
        argv=[found, *command[1:]],
        local_paths=sorted({path for path in local_paths if path}),
        local_programs=sorted({path for path in local_programs if path}),
    )


def runtime(name: str, program: str = "", shebang: tuple[str, ...] = ()) -> list[str]:
    """What a CLI's harness driver says its runtime is made of besides the program started.

    :attr:`Mirroring.programs <hmz.coganchor.harnessed.Mirroring.programs>`, asked about the
    program as :func:`resolve` found it -- or about none, for a CLI not installed here, which
    is then answered with what a driver can say without one: where a CLI keeps the versions
    it installs is not read off the one running.

    Args:
      name: The CLI's command, by its name or a path.
      program: The program it runs, its links followed, or "" for none found.
      shebang: The command that program's first line names.

    Returns:
      The paths, each absolute, or nothing where its driver says nothing.

    Raises:
      Exception: What the driver's hook raises, which stops a fence being drawn without the
        program it would have kept.
    """
    packaged = _mirrored(os.path.basename(name))
    if packaged is None or (asked := packaged[1].programs) is None:
        return []
    return [one for one in asked(program, shebang) if os.path.isabs(one)]


def programs(name: str, fence: Fence | None = None) -> list[str]:
    """What a fence has to let a CLI read for it to run: its programs and where they live.

    The programs :func:`resolve` finds the CLI is made of -- the command, the file its links
    lead to, the interpreter its first line names, what its driver names of its runtime
    besides -- each with where its links lead and the tree it was installed as a part of
    (:func:`_trees`), and the CLI's state that the fence does not write. No read is granted
    for, or resolved from, a path at or beneath what `fence` writes, its scratch included: it
    reads that already, and the agent may have put anything there. So none of the stores the
    driver names in the CLI's state, which are kept instead (:func:`made`); nor the links on
    the way to any of these, which a grant would read whole where they lead (:func:`held`
    keeps them).

    Args:
      name: The CLI's command, as its driver runs it.
      fence: The fence the reads are granted in; None for the CLI's own state alone, which
        every fence of it writes.

    Returns:
      The paths; nothing for a command not found where this looks, which then fails to start
      as it would have unfenced, rather than failing here.
    """
    resolved = _resolved(name)
    if resolved is None:
        return []
    written = resolved.local_paths if fence is None else (*fence.write, fence.tmp)
    # Each as the system judges it: on a Mac one path goes by many names.
    roots = _judged(one for one in written if one)

    def reached(path: str) -> bool:
        is_ = Judged.of(os.path.normpath(path))
        return any(is_.is_under(root) for root in roots)

    state = set(resolved.local_paths)
    found = [
        one for one in resolved.local_programs if one in state and not reached(one)
    ]
    trees = _trees(
        one for one in resolved.local_programs if one not in state and not reached(one)
    )
    found.extend(one for one in trees if not reached(one))
    return found


def made(name: str) -> list[str]:
    """What a CLI is made of, to keep to reading where its own grants would let it be written.

    Its programs, as :func:`programs` finds them, each with where its links lead and its tree,
    wherever they lie; and every store its driver names, a store the CLI fills on its first run
    among them, which is not there yet. :func:`held` chooses from these, and from the links on
    the way to them.

    Args:
      name: The CLI's command, as its driver runs it.

    Returns:
      The paths; for a command not found where this looks, the stores its driver names that
      are here.
    """
    resolved = _resolved(name)
    if resolved is None:
        return [one for one in runtime(name) if os.path.lexists(one)]
    stores = runtime(name, resolved.program, _shebang(resolved.program))
    state = set(resolved.local_paths)
    return [
        *_trees(one for one in resolved.local_programs if one not in state),
        *(one for one in stores if not os.path.lexists(one)),
    ]


def _resolved(name: str) -> ResolvedAgent | None:
    """The CLI a driver's command names, as :func:`resolve` finds it; None where it is not here.

    Args:
      name: The command, as its driver runs it.

    Returns:
      What :func:`resolve` says of it, or None for a command not found where this looks.
    """
    from hmz.coganchor.backends import elsewhere

    command = elsewhere(name) or name
    return resolve([command]) if _found(command) is not None else None


def _trees(paths: Iterable[str]) -> list[str]:
    """Each of `paths` that is here, where its links lead, and the tree it was installed in.

    The tree of a file is the npm package it is in, the install prefix a `bin` directory with
    a `lib` beside it is part of -- with each of the two, for a prefix that is itself a CLI's
    state, which no fence keeps whole -- or the directory it sits in, which is where a CLI that
    re-executes a native binary of its own keeps it. A directory is that tree itself. Never the
    home, as it is named or where it leads, nor a directory above it, `/` among them: a program
    kept loose in one would otherwise hand the whole of it over.

    Args:
      paths: The paths.

    Returns:
      Those paths, and what they stand for.
    """
    from pathlib import Path

    home = os.path.normpath(Path.home())
    homes = _judged([home])

    def holding_home(directory: Path) -> bool:
        at = Judged.of(os.path.normpath(directory))
        return any(one.is_under(at) for one in homes)

    found: list[str] = []
    for program in paths:
        if not os.path.lexists(program):
            continue
        found.append(program)
        real = Path(program).resolve()
        if not real.exists():
            continue
        found.append(str(real))
        if real.is_dir():
            continue
        parts = real.parts
        if "node_modules" in parts:
            # The package: `node_modules/NAME`, or `node_modules/@SCOPE/NAME`.
            at = len(parts) - parts[::-1].index("node_modules")
            width = 2 if at < len(parts) and parts[at].startswith("@") else 1
            found.append(str(Path(*parts[: at + width])))
            continue
        directory = real.parent
        if directory.name == "bin" and (directory.parent / "lib").is_dir():
            # An install prefix, `bin` beside the `lib` its programs load from, which is where
            # node keeps the packages a CLI installed with npm is made of.
            directory = directory.parent
            if not holding_home(directory):
                found.extend((str(directory / "bin"), str(directory / "lib")))
        if not holding_home(directory):
            found.append(str(directory))
    return found


def _found(name: str) -> str | None:
    """Where a command is run from: itself where it names a path, else where `PATH` has it.

    Args:
      name: The command.

    Returns:
      That path, or None where it is not there.
    """
    found = shutil.which(name) if os.path.sep not in name else name
    return found if found and os.path.exists(found) else None


def _led(path: str) -> list[str]:
    """Every name on the way to a path, the path included, that is a symbolic link.

    Each as it is named where the walk reaches it: beneath the directory the names before it
    lead to, links followed, a link's own target walked name by name in turn -- as
    `bubblewrap::links` walks it in `coganchor`. So a launcher on `PATH` that leads through the
    link an installer moves to the version that runs names that link too.

    Args:
      path: The absolute path.

    Returns:
      The links, in the order the walk meets them.
    """
    todo = [one for one in path.split(os.sep) if one not in ("", ".")]
    at = os.sep
    found: list[str] = []
    while todo and len(found) <= _LINKS:
        name = todo.pop(0)
        if name == "..":
            at = os.path.dirname(at)
            continue
        here = os.path.join(at, name)
        try:
            led = os.readlink(here)
        except OSError:
            at = here
            continue
        found.append(here)
        if led.startswith(os.sep):
            at = os.sep
        todo[:0] = [one for one in led.split(os.sep) if one not in ("", ".")]
    return found


def held(
    paths: Iterable[str],
    own: Iterable[str | os.PathLike[str]],
    fence: Fence,
    *,
    here: bool,
) -> list[str]:
    """What of a CLI's programs its own grants would let be written: to keep to reading.

    Each of `paths` (:func:`made`), and each link on the way to one (:func:`_led`), beneath a
    path the fence writes for the CLI whatever its rules -- its state, its home, its sign-in --
    and holding none of them, so that its state stays written: as it is named, and where its
    links lead. Never one at or beneath a write the rules asked for: a workdir the CLI is
    installed in is the person's to grant, as is every write of a fence drawn path by path.

    Where the fence is put up on this machine, a path that is not there only where it lies
    directly in one of those grants: a store the CLI fills on its first run, which its driver
    names (:func:`made`) and which is made before the CLI starts, since bubblewrap holds
    only what is there. For a CLI another machine runs, each is kept as it is named, whether or
    not it is here.

    Args:
      paths: The program's paths.
      own: What the fence writes for the CLI whatever its rules.
      fence: The fence the rules drew, which says what they asked to write.
      here: Whether the fence is put up on this machine.

    Returns:
      The paths to keep to reading.
    """
    # Each as the system judges it, where the fence is put up here: on a Mac one path goes by
    # many names. One of another machine is compared as it is said, as all of that fence is.
    judge = Judged.of if here else Judged.elsewhere
    roots = _judged(own, judge)
    asked = _judged(fence.requested if fence.drawn else fence.write, judge)

    def kept(path: str) -> bool:
        is_ = judge(path)
        if (
            not any(is_.is_under(root) for root in roots)
            or any(root.is_under(is_) for root in roots)
            or any(is_.is_granted_by(one) for one in asked)
        ):
            return False
        return (
            not here or os.path.lexists(path) or judge(os.path.dirname(path)) in roots
        )

    paths = list(paths)
    led = [link for one in paths for link in _led(one)]
    return sorted(path for path in _spelled([*paths, *led]) if kept(path))


def _spelled(named: Iterable[str | os.PathLike[str]]) -> set[str]:
    """These, each as it is named and where its links lead."""
    normal = {os.path.normpath(str(one)) for one in named}
    return normal | {os.path.realpath(one) for one in normal}


def _judged(
    named: Iterable[str | os.PathLike[str]],
    judge: Callable[[str], Judged] = Judged.of,
) -> list[Judged]:
    """These, each as it is named and where its links lead, as the system judges it."""
    return [judge(one) for one in sorted(_spelled(named))]


def _expand(path: str) -> str:
    return os.path.normpath(os.path.expanduser(path))


def _shebang(program: str) -> tuple[str, ...]:
    """Return the command naming a script's interpreter."""
    try:
        with open(program, "rb") as handle:
            first = handle.readline(256)
    except OSError:
        return ()
    if not first.startswith(b"#!"):
        return ()
    return tuple(first[2:].decode("utf-8", "replace").strip().split())


def _interpreter(shebang: tuple[str, ...]) -> list[str]:
    """Every path an ``#!/usr/bin/env NAME`` line could reach its interpreter at.

    Every agent installed by npm starts with one, and keeping only the ``env`` keeps the
    wrong program on this machine: ``env`` runs here and then searches ``PATH`` for the
    interpreter, one ``execve`` per directory. The first of those names a path that does not
    exist here -- which is not the agent's own by name, so it is sent to the target, where
    the name resolves and the agent itself ends up running. It then reads the target's copy
    of its state directory and cannot reach the account it was signed in with. Codex is
    spared this only because its runtime is listed by hand.

    So the whole search is claimed, not just the directory the interpreter is really in: a
    candidate kept here fails here, with the ``ENOENT`` that makes ``env`` try the next one.

    Args:
      shebang: The command the script's first line names.

    Returns:
      Each path the search may name, or nothing when the line names the interpreter
      directly -- that one is already kept by its own path.
    """
    if not shebang or os.path.basename(shebang[0]) != "env":
        return []
    words: list[str] = []
    for word in shebang[1:]:
        # `env -S "node --flag"` carries the whole command in one word, and
        # `env NAME=VALUE prog` sets variables before naming one.
        words.extend(word.split())
    name = next(
        (word for word in words if not word.startswith("-") and "=" not in word), ""
    )
    if not name:
        return []
    if os.path.sep in name:
        return [os.path.abspath(name), os.path.realpath(name)]
    found = [
        os.path.join(directory, name)
        for directory in os.environ.get("PATH", os.defpath).split(os.pathsep)
        if directory
    ]
    resolved = shutil.which(name)
    if resolved:
        found.extend((os.path.abspath(resolved), os.path.realpath(resolved)))
    return found


def _beside(program: str) -> list[str]:
    """The programs an npm package keeps in the directory its agent's own program is in.

    A package's launcher hands over to a native binary kept beside it -- mimo's `bin/mimo`
    runs the `bin/.mimocode` its install put there -- and that binary is the agent, so it stays
    on this machine with the launcher. Only a package's own directory is read this way: a
    program kept in a directory every other program shares, `/usr/bin` among them, has no
    neighbours of its own.

    Args:
      program: The agent's program, its links followed.

    Returns:
      Every executable file in the same directory, where that is inside `node_modules`.
    """
    directory = os.path.dirname(program)
    parts = directory.split(os.sep)
    if "node_modules" not in parts:
        return []
    # Inside a package, not the `.bin` every package of a project puts its commands in.
    within = parts[len(parts) - parts[::-1].index("node_modules") :]
    if not within or within[0] == ".bin":
        return []
    try:
        names = os.listdir(directory)
    except OSError:
        return []
    beside = (os.path.join(directory, name) for name in names)
    return [one for one in beside if os.path.isfile(one) and os.access(one, os.X_OK)]
