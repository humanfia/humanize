"""Knowing which files belong to the agent rather than to the project.

An agent's own runtime and state directory live on this machine and must keep
working here: rerouting ``~/.codex`` to the target would lose the session, and
rerouting one of the agent's runtime executables would make it impossible to
start or use its tools.  Everything else the agent touches belongs to the target.
"""

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from hmz.coganchor.harnessed import Mirroring

__all__ = ["PROFILES", "AgentProfile", "ResolvedAgent", "profile_for", "resolve"]


@dataclass(frozen=True, slots=True)
class AgentProfile:
    """What coganchor knows about one coding agent."""

    name: str
    #: Paths holding the agent's own state; always served from this machine.
    state_paths: tuple[str, ...] = ()


PROFILES: tuple[AgentProfile, ...] = (
    AgentProfile(
        name="agy",
        state_paths=("~/.gemini",),
    ),
    AgentProfile(
        name="claude",
        state_paths=(
            "~/.claude",
            "~/.claude.json",
            "~/.local/share/claude",
            "~/.cache/claude-cli-nodejs",
        ),
    ),
    AgentProfile(
        name="codex",
        state_paths=("~/.codex",),
    ),
    # Cursor Agent keeps its settings, its rules and its login under one directory, and the
    # versions of the CLI itself under another -- the second being where it re-execs from, so
    # it stays on this machine like every other agent's own program.
    AgentProfile(
        name="cursor-agent",
        state_paths=("~/.cursor", "~/.local/share/cursor-agent"),
    ),
    AgentProfile(
        name="dsh",
        state_paths=("~/.dsh",),
    ),
    AgentProfile(
        name="grok",
        state_paths=("~/.grok",),
    ),
    AgentProfile(
        name="kimi",
        state_paths=("~/.kimi-code", "~/.kimi"),
    ),
    # MiniMax Code keeps its settings, its sign-in, its sessions and the runtime it serves
    # them from under one directory, and read the one it used to be called before that.
    # litellm is a model called from this process rather than a program, and keeps nothing
    # but the conversations Humanize writes for it.
    AgentProfile(
        name="litellm",
        state_paths=("~/.local/state/hmz/litellm",),
    ),
    AgentProfile(
        name="mcode",
        state_paths=("~/.minimax", "~/.mavis"),
    ),
    AgentProfile(
        name="qwen",
        state_paths=("~/.qwen",),
    ),
    AgentProfile(
        name="pi",
        state_paths=("~/.pi",),
    ),
    # omp keeps its home, its caches, its logs and the native addons it unpacks under one
    # directory, its sessions and sign-ins among them.
    AgentProfile(
        name="omp",
        state_paths=("~/.omp",),
    ),
    # opencode and mimocode are one program under two names, and each keeps its install, its
    # settings, its cached model catalogue and the database its sessions are rows of in four
    # directories of its own -- and the locks it takes around refreshing that catalogue in a
    # fifth.
    AgentProfile(
        name="opencode",
        state_paths=(
            "~/.opencode",
            "~/.config/opencode",
            "~/.local/share/opencode",
            "~/.cache/opencode",
            "~/.local/state/opencode",
        ),
    ),
    AgentProfile(
        name="mimo",
        state_paths=(
            "~/.mimocode",
            "~/.config/mimocode",
            "~/.local/share/mimocode",
            "~/.cache/mimocode",
            "~/.local/state/mimocode",
        ),
    ),
)

_BY_NAME = {profile.name: profile for profile in PROFILES}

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

_CODEX_VENDOR_BIN = os.path.join("vendor", "x86_64-unknown-linux-musl", "bin")


@dataclass(slots=True)
class ResolvedAgent:
    """A launchable agent plus the paths that stay on this machine."""

    profile: AgentProfile
    program: str
    argv: list[str]
    local_paths: list[str] = field(default_factory=list[str])
    local_programs: list[str] = field(default_factory=list[str])


def profile_for(name: str) -> AgentProfile:
    """Return the known profile for ``name``, or a permissive generic one."""
    basename = os.path.basename(name)
    packaged = _mirrored(basename)
    if packaged is not None:
        return AgentProfile(name=packaged[0], state_paths=packaged[1].state_paths)
    # The Python SDK launches this bundled executable directly rather than through the
    # `dsh` CLI, but it owns the same durable session state.
    if basename.startswith("dsh-jsonrpc-agent-"):
        return _BY_NAME["dsh"]
    return _BY_NAME.get(basename, AgentProfile(name=basename))


def _mirrored(basename: str) -> tuple[str, Mirroring] | None:
    """The harness driver a program is, and what of it stays here, where a driver says so.

    Asked before :data:`PROFILES`: a harness driver that keeps state of its own says which
    (:class:`~hmz.coganchor.harnessed.CanMirror`), by its names and the programs it launches.
    """
    from hmz.coganchor import harnessed

    try:
        held = harnessed.described()
    except Exception:  # noqa: BLE001 -- no registry hides no legacy profile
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
    found = shutil.which(name) if os.path.sep not in name else name
    if not found or not os.path.exists(found):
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
    packaged = _mirrored(os.path.basename(name))
    if packaged is not None:
        if (programs := packaged[1].programs) is not None:
            local_programs.extend(programs(program, shebang))
    elif profile.name == "codex":
        local_programs.extend(_codex_runtime_programs(program, shebang))
    local_programs.extend(_beside(program))

    return ResolvedAgent(
        profile=profile,
        program=program,
        argv=[found, *command[1:]],
        local_paths=sorted({path for path in local_paths if path}),
        local_programs=sorted({path for path in local_programs if path}),
    )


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


def _codex_runtime_programs(program: str, shebang: tuple[str, ...]) -> list[str]:
    """Return the Node, native CLI and code-mode host that implement Codex."""
    programs: list[str] = []
    node = next((part for part in shebang if os.path.basename(part) == "node"), None)
    if node:
        found = shutil.which(node) if os.path.sep not in node else node
        if found and os.path.exists(found):
            programs.extend((os.path.abspath(found), os.path.realpath(found)))

    package = os.path.dirname(os.path.dirname(program))
    candidates = [
        program,
        os.path.join(package, _CODEX_VENDOR_BIN, "codex"),
        os.path.join(
            package,
            "node_modules",
            "@openai",
            "codex-linux-x64",
            _CODEX_VENDOR_BIN,
            "codex",
        ),
        os.path.join(
            os.path.dirname(package),
            "codex-linux-x64",
            _CODEX_VENDOR_BIN,
            "codex",
        ),
    ]
    for candidate in candidates:
        if os.path.basename(candidate) != "codex" or not os.path.isfile(candidate):
            continue
        native = os.path.realpath(candidate)
        programs.extend((os.path.abspath(candidate), native))
        for directory in {os.path.dirname(candidate), os.path.dirname(native)}:
            host = os.path.join(directory, "codex-code-mode-host")
            if os.path.isfile(host):
                programs.extend((os.path.abspath(host), os.path.realpath(host)))
    return programs
