"""Where Humanize keeps its files: the user's directories, a project's own, and this machine's.

The config, data, state and cache directories are `hmz` in the user's base directories; `.hmz`
in the directory being run in is a project's own; the machine directory is where this machine's
processes find each other; and a scratch directory is one process's alone. And where a flow's
own files are: the `hmz.toml` it is described by, and the file its package keeps its code in,
which a program and the runtime both look for. Under every layer, and naming none.
"""

from __future__ import annotations

import contextlib
import contextvars
import os
import pathlib
import stat
import tempfile
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Generator, Mapping

__all__ = [
    "FLOW_ENTRY",
    "MANIFEST",
    "cache",
    "config",
    "data",
    "former_homes",
    "here",
    "imported_from",
    "location_environment",
    "machine",
    "machine_found",
    "machine_path",
    "placed",
    "private_directory",
    "private_roots",
    "scratch",
    "state",
    "working_in",
]

#: The file a flow, a flowverse or a driver is described by, at its root.
MANIFEST = "hmz.toml"

#: What a package keeps its own code in. A flow's `__init__` entry point is this file of its
#: directory.
FLOW_ENTRY = "__init__.py"

#: What a project's own directory is called -- as was the home directory's own, which every
#: release up to 0.3.0 kept everything in.
_NAME = ".hmz"

#: The variable that moved that home in every release up to 0.3.0: read only to find what such
#: a release kept.
_FORMER = "HUMANIZE_HOME"

#: What Humanize's directory in each of the user's base directories is called, and the prefix
#: of every directory it makes for itself alone in the temporary directory.
_OURS = "hmz"

#: Each kind of directory, by the variable naming its base and the base where that names none.
_BASES = {
    "config": ("XDG_CONFIG_HOME", ".config"),
    "data": ("XDG_DATA_HOME", ".local/share"),
    "state": ("XDG_STATE_HOME", ".local/state"),
    "cache": ("XDG_CACHE_HOME", ".cache"),
}

_RUNTIME = "XDG_RUNTIME_DIR"

#: Where a private daemon of this process keeps each kind of directory, while one is up
#: (:mod:`hmz.daemon.faking`): told to this process alone, rather than in its environment, which
#: every program it starts -- a coding agent keeping its own in the same bases -- reads too.
_INSTEAD: dict[str, pathlib.Path] = {}

#: The workspace a thread is working in, where it is not the directory being run in.
_WORKING: contextvars.ContextVar[pathlib.Path | None] = contextvars.ContextVar(
    "hmz_working", default=None
)


def config() -> pathlib.Path:
    """Where Humanize keeps what the user set: the settings file.

    `hmz` in `XDG_CONFIG_HOME`, or in `~/.config` where that names no absolute path.

    Returns:
      The directory. It is not made here: it is made by whatever writes into it.
    """
    return _kept("config")


def data() -> pathlib.Path:
    """Where Humanize keeps what it would lose something by losing.

    Epics and chats, accounts, flowverses and the user's own flows, this machine's identity
    and Ai-chan's conversations: `hmz` in `XDG_DATA_HOME`, or in `~/.local/share` where
    that names no absolute path.

    Returns:
      The directory. It is not made here: it is made by whatever writes into it.
    """
    return _kept("data")


def state(*, lasting: bool = False) -> pathlib.Path:
    """Where Humanize keeps what outlives a run and is no loss to lose.

    The prompt history, the port the web interface last listened on, what environments
    derive from a workdir, folderless workspaces: `hmz` in `XDG_STATE_HOME`, or in
    `~/.local/state` where that names no absolute path.

    Args:
      lasting: The user's own even while this process's private daemons keep one of their
        own (:mod:`hmz.daemon.faking`), removed as the last of them closes: for what must
        outlive this process.

    Returns:
      The directory. It is not made here: it is made by whatever writes into it.
    """
    return _kept("state", lasting=lasting)


def cache() -> pathlib.Path:
    """Where Humanize keeps what it can fetch again.

    `hmz` in `XDG_CACHE_HOME`, or in `~/.cache` where that names no absolute path.

    Returns:
      The directory. It is not made here: it is made by whatever writes into it.
    """
    return _kept("cache")


def here() -> pathlib.Path:
    """Where Humanize keeps what is this project's own: its flows, and the runs exported here.

    `.hmz` in the directory Humanize is being run in.

    Returns:
      The directory, relative to the one being run in -- or under the workspace
      :func:`working_in` names -- kept unresolved, so that a directory since removed is one
      holding nothing rather than a reason to fail. It is not made here.
    """
    working = _WORKING.get()
    return working / _NAME if working is not None else pathlib.Path(_NAME)


def machine() -> pathlib.Path:
    """Where Humanize keeps what this machine's processes find each other by.

    The daemon's socket and record, its hosts', the locks every process takes: what is no
    longer there after the machine restarts, and must be where every process of this user's on
    this machine looks for it. `hmz` in `XDG_RUNTIME_DIR`, where that names a directory of this
    user's; else `hmz-<uid>` in the temporary directory, which is the machine's and not the
    home directory's, which many machines may share.

    Returns:
      The directory, made private where it is not yet.

    Raises:
      PermissionError: If what is there under its name is not a directory of this user's
        that nobody else can write. In a temporary directory everybody shares, that is
        somebody else's way of handing this user a file to trust as their own.
    """
    mine = machine_path()
    with contextlib.suppress(FileExistsError):
        mine.mkdir(mode=0o700)
    return _ours_alone(mine)


def machine_found() -> pathlib.Path:
    """:func:`machine`, only where it is there already: nothing is made.

    For what looks for something another process keeps there. While `hmz-<uid>` is in the
    temporary directory, Landlock can hold no fence that writes that directory.

    Raises:
      FileNotFoundError: If nothing is there.
      PermissionError: As :func:`machine` does.
    """
    return _ours_alone(machine_path())


def _ours_alone(mine: pathlib.Path) -> pathlib.Path:
    """The machine directory, once it is known to be this user's alone."""
    if not private_directory(mine):
        raise PermissionError(
            f"{mine} is not a directory only this user can write; remove it"
        )
    return mine


def private_directory(path: pathlib.Path) -> bool:
    """Whether `path`, not followed, is a directory of this user's that nobody else can write.

    What :func:`machine` must be.

    Raises:
      OSError: If nothing is there, or it could not be looked at.
    """
    found = path.lstat()
    return (
        stat.S_ISDIR(found.st_mode)
        and found.st_uid == os.getuid()
        and not found.st_mode & 0o022
    )


def machine_path() -> pathlib.Path:
    """Where :func:`machine` is, without making it or looking at what is there.

    For what only reads, such as judging what Humanize may do for an agent: `hmz` in
    `XDG_RUNTIME_DIR`, where that names a directory of this user's, else `hmz-<uid>` in the
    temporary directory -- or where a private daemon of this process keeps its own.

    Returns:
      Its path, whether or not anything is there.
    """
    if (instead := _INSTEAD.get("machine")) is not None:
        return instead
    if (run := _running()) is not None:
        return run / _OURS
    return _fallback(pathlib.Path(tempfile.gettempdir()))


def _fallback(temporary: pathlib.Path) -> pathlib.Path:
    return temporary / f"{_OURS}-{os.getuid()}"


def private_roots() -> Generator[tuple[str, pathlib.Path, OSError | None]]:
    """The SDK's additional roots and the user's original temporary machine store, as looked at.

    Each root a private daemon of this process keeps, and each machine store that may be
    Humanize's, with what looking at it said: None for a root, and for a machine store that is
    a directory of this user's; the error for one that could not be looked at, which could be
    one, for the caller to decide on. A machine store that is not there, or is there and is not
    a directory of this user's, is left out.

    Yields:
      `(kind, path, error)`.
    """
    for kind, path in _INSTEAD.items():
        if kind not in ("machine", "host_tmp"):
            yield kind, path, None
            continue
        candidate = _fallback(path) if kind == "host_tmp" else path
        try:
            found = candidate.lstat()
        except FileNotFoundError:
            continue
        except OSError as why:
            yield "machine", candidate, why
            continue
        if stat.S_ISDIR(found.st_mode) and found.st_uid == os.getuid():
            yield "machine", candidate, None


def _running() -> pathlib.Path | None:
    """`XDG_RUNTIME_DIR`, where it names an absolute directory of this user's, else None."""
    said = os.environ.get(_RUNTIME, "")
    if not os.path.isabs(said):  # noqa: PTH117
        return None
    try:
        found = os.stat(said)  # noqa: PTH116
    except OSError:
        return None
    if not stat.S_ISDIR(found.st_mode) or found.st_uid != os.getuid():
        return None
    return pathlib.Path(said)


def location_environment() -> dict[str, str | None]:
    """The caller's daemon locations, with None for each variable it leaves unset.

    When the machine directory uses the temporary directory, pass the effective
    directory explicitly so a service manager or login profile cannot move it.
    """
    names = (_FORMER, _RUNTIME, *(variable for variable, _ in _BASES.values()))
    locations = {name: os.environ.get(name) for name in names}
    if _running() is None:
        locations["TMPDIR"] = tempfile.gettempdir()
    return locations


def scratch(at: str | os.PathLike[str] | None = None) -> pathlib.Path:
    """Makes a directory of the calling process's alone: `hmz.XXXXXXXX`, mode 0700.

    Args:
      at: The directory it is made in -- made, of mode 0700, where it is not there yet -- or
        None for the temporary directory.

    Returns:
      The directory, which its maker removes.
    """
    if at is not None:
        pathlib.Path(at).mkdir(mode=0o700, parents=True, exist_ok=True)
    return pathlib.Path(tempfile.mkdtemp(prefix=f"{_OURS}.", dir=at))


def _kept(kind: str, *, lasting: bool = False) -> pathlib.Path:
    """One of the current roots, under its XDG base: the user's own where `lasting`."""
    if not lasting and (instead := _INSTEAD.get(kind)) is not None:
        return instead
    variable, otherwise = _BASES[kind]
    said = pathlib.Path(os.environ.get(variable, ""))
    return (said if said.is_absolute() else pathlib.Path.home() / otherwise) / _OURS


def former_homes() -> tuple[pathlib.Path, ...]:
    """The earlier home as named by its environment, and the default."""
    default = pathlib.Path.home() / _NAME
    if said := os.environ.get(_FORMER):
        return tuple(dict.fromkeys((pathlib.Path(said).absolute(), default)))
    return (default,)


@contextlib.contextmanager
def working_in(workspace: str | os.PathLike[str]) -> Generator[None]:
    """Answers :func:`here` under one workspace rather than the directory being run in.

    For this thread, and whatever it calls, until the block ends: what lets one process -- the
    web interface, serving every workspace of a machine -- find each one's own flows without
    moving the directory everything else in the process is run in.

    Args:
      workspace: The workspace.

    Yields:
      Nothing; inside the block, :func:`here` is `<workspace>/.hmz`.
    """
    token = _WORKING.set(pathlib.Path(workspace))
    try:
        yield
    finally:
        _WORKING.reset(token)


def placed(file: str | os.PathLike[str]) -> pathlib.Path:
    """Where a flow's file is, the one way every flow's file is said, links followed.

    Every link is followed, the file's own included -- one flow is one file, however many
    links lead to it -- but an `__init__.py`'s own: that is what makes its directory a
    package, and a link standing in for one leads to a file of some other name in some other
    directory. So for one, only the directory it is in is followed.

    Args:
      file: The file, as found or as the code defined in it says.

    Returns:
      The path, absolute.
    """
    file = pathlib.Path(file)
    if file.name != FLOW_ENTRY:
        return pathlib.Path(os.path.realpath(file))
    return pathlib.Path(os.path.realpath(file.parent)) / FLOW_ENTRY


def imported_from(namespace: Mapping[str, object]) -> str | None:
    """The flow a module was imported out of, as a daemon loads it: the directory of its flow.

    Args:
      namespace: The module's globals.

    Returns:
      The nearest directory above the module's file holding an `hmz.toml`; None for a module
      of `__main__`, with no file, or in no flow's directory, which a daemon cannot load.
    """
    said = namespace.get("__file__")
    if namespace.get("__name__") == "__main__" or not isinstance(said, str):
        return None
    return next(
        (str(one) for one in placed(said).parents if (one / MANIFEST).is_file()), None
    )
