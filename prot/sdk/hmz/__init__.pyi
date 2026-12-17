# ruff: noqa: PYI021 -- the docstrings are the protocol's statement of behaviour
"""The package `hmz`: where Humanize keeps its files, handed through for flows and programs.

`hmz.__all__` lists exactly the names below, each importable from `hmz`. Naming a directory
makes none, save the machine directory. An `XDG_*` variable that is empty, or names no absolute
path, counts as unset. While private daemons of this process are up (`hmz.sdk`), `config`,
`data`, `state` and `cache` answer the directories of their temporary home, and `machine` their
machine directory, all removed as the last of them closes; `state(lasting=True)` alone answers
the user's own then.
"""

import contextlib
import os
import pathlib

__all__ = [
    "cache",
    "config",
    "data",
    "former_homes",
    "here",
    "location_environment",
    "machine",
    "scratch",
    "state",
    "working_in",
]

def config() -> pathlib.Path:
    """Where Humanize keeps what the user set, the settings file.

    `hmz` in `XDG_CONFIG_HOME`, or in `~/.config`.
    """

def data() -> pathlib.Path:
    """Where Humanize keeps what it would lose something by losing.

    Epics and chats, accounts, flowverses and the user's own flows: `hmz` in `XDG_DATA_HOME`,
    or in `~/.local/share`.
    """

def state(*, lasting: bool = False) -> pathlib.Path:
    """Where Humanize keeps what outlives a run and is no loss to lose.

    `hmz` in `XDG_STATE_HOME`, or in `~/.local/state`. With `lasting`, the user's own even
    while private daemons of this process are up, for what must outlive the process.
    """

def cache() -> pathlib.Path:
    """Where Humanize keeps what it can fetch again.

    `hmz` in `XDG_CACHE_HOME`, or in `~/.cache`.
    """

def here() -> pathlib.Path:
    """A project's own directory, of its flows and the runs exported to it.

    `.hmz` in the directory being run in, or in the workspace `working_in` names for this
    thread: relative to the directory being run in where no workspace is named, and
    unresolved.
    """

def machine() -> pathlib.Path:
    """Where this machine's processes find each other.

    `hmz` in `XDG_RUNTIME_DIR`, where that names a directory of this user's, else `hmz-<uid>`
    in the temporary directory; made, of mode 0700, where it is not there.

    Raises:
      PermissionError: If what is there is not a directory of this user's that nobody else
        can write.
    """

def location_environment() -> dict[str, str | None]:
    """The variables that say where Humanize's directories are, as this process has them.

    `HUMANIZE_HOME`, `XDG_RUNTIME_DIR` and the four `XDG_*_HOME`, None for each it leaves
    unset; and `TMPDIR`, the temporary directory in effect, where `XDG_RUNTIME_DIR` names no
    absolute directory of this user's.
    """

def scratch(at: str | os.PathLike[str] | None = None) -> pathlib.Path:
    """Makes a directory of the calling process's alone, `hmz.<random>` of mode 0700.

    In `at` -- made of mode 0700 where it is not there, each directory missing above it of the
    default mode -- or in the temporary directory. Its maker removes it.
    """

def former_homes() -> tuple[pathlib.Path, ...]:
    """Humanize's earlier home, which nothing here moves.

    The one `HUMANIZE_HOME` names, made absolute, where it names one, and `~/.hmz`; each once.
    """

def working_in(
    workspace: str | os.PathLike[str],
) -> contextlib.AbstractContextManager[None]:
    """Within the block, for this thread and what it calls, `here()` is `<workspace>/.hmz`."""
