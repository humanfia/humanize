"""What a driver that has its owner start its CLI still starts it itself with, in a copy of it.

A copy of such a driver's package is none of Humanize's own, and an agent driven by hand has no
owner: both start their CLI themselves, held and placed by the engine as they always were. What
that takes beyond the engine, and an owner does otherwise, is here and nowhere in the drivers. It
goes with the last driver that starts its own.
"""

from __future__ import annotations

import base64
import contextlib
import os
import signal
import subprocess
from typing import TYPE_CHECKING, Any

from hmz.coganchor.agents.event import Unrecoverable
from hmz.coganchor.beneath import copied, unlinked
from hmz.coganchor.homes import merged, named_merger
from hmz.coganchor.launch import Launch, signalled, spawnable
from hmz.coganchor.owned import Process, Refused
from hmz.coganchor.relaying import relayed

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

__all__ = [
    "Refused",
    "answers",
    "binding",
    "ends",
    "explicit",
    "handed",
    "migrating",
    "rewriting",
]


def rewriting(
    name: str, path: str, says: Callable[[str | bytes | None, Any, str], str]
) -> Callable[[Any], tuple[str, str]]:
    """What has a file of a home say what `files` of its driver's edits would have it say.

    Args:
      name: What the engine is to know it by.
      path: The file, in the home.
      says: Its text, of what it has or None where it is not there, what it is given, and where
        it is.

    Returns:
      What answers, for what it is given, what a session merges into its home.
    """

    @named_merger(name)
    def does(
        home: Path,
        given: Any,
        readable: Callable[[str], bool],
        writable: Callable[[str], bool],
    ) -> None:
        del readable, writable  # The copy is the home's own.
        at = home / path
        text = None
        with contextlib.suppress(FileNotFoundError):
            text = at.read_bytes()
        at.write_text(says(text, given, str(at)), encoding="utf-8")

    return lambda given: merged(does, given)


def binding(fence: Any, port: int | None) -> Any:
    """A fence that lets one port of loopback be bound, where it lets none and one is needed."""
    if port is None or fence.online:
        return fence
    return fence.granting(listen=[port])


def handed(launch: Launch) -> list[str]:
    """The command that a library which starts the CLI itself is given: of an owner's, `relayed`."""
    return spawnable(launch) if launch.owned is None else relayed(launch)


def ends(proc: subprocess.Popen[Any], grace: float) -> None:
    """Ends a process and all it started, that which outlived it too, and waits for it.

    An owner does so by itself. Of one this process started: its group first, then what of its
    tree had left that, as a command does that a CLI puts in a session of its own.

    Args:
      proc: The process, which leads a group where this process started it.
      grace: How many seconds it is given to go by itself.
    """
    if isinstance(proc, Process):
        with contextlib.suppress(OSError):
            proc.stops(grace)
        return
    if os.name == "nt":
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=grace)
            except subprocess.TimeoutExpired:
                proc.kill()
        proc.wait()
        return

    import psutil

    kin: list[psutil.Process] = []
    if proc.poll() is None:
        # Only while it is ours: the pid of one already gone and reaped is anybody's.
        with contextlib.suppress(psutil.Error):
            kin = psutil.Process(proc.pid).children(recursive=True)
    with contextlib.suppress(ProcessLookupError):
        signalled(proc, signal.SIGTERM)
    with contextlib.suppress(subprocess.TimeoutExpired):
        proc.wait(timeout=grace)
    with contextlib.suppress(ProcessLookupError):
        signalled(proc, signal.SIGKILL)
    proc.wait()
    for one in kin:
        with contextlib.suppress(psutil.Error):
            one.kill()


def _subdirectories(at: Path) -> list[Path]:
    """The directories directly in `at`, by name: each a directory there, never a link to one."""
    return sorted(one for one in at.iterdir() if one.is_dir(follow_symlinks=False))


@named_merger("mcode:state")
def _migrated(
    home: Path,
    given: dict[str, Any],
    readable: Callable[[str], bool],
    writable: Callable[[str], bool],
) -> tuple[str, ...]:
    """Makes the runtime's state in a virtual home a directory of that home's own.

    MiniMax Code refuses to start on a data directory whose `v2` is a link, and to write a
    record of a migration or anything of a session along a path with a link on it -- checked
    against 0.7.9 and 0.8.7, which stop a turn with `Unsafe migration lock symlink path`. So
    the link the virtual home was built with is made a directory: what it reaches only through
    its database is linked, as the rest of the home is; what it has migrated is copied in, the
    lock it takes there being the turn's own; and its sessions are a directory a day of the
    home's own, every session in it a link but the one this turn carries on, which is copied in
    whole. What it writes there is written back as the home is dropped: a file at a time, each
    new or changed one, to where the link led -- the user's home, or where this agent's
    sessions are kept.

    This runs outside the agent's fence, on state its CLI changes: so only where the agent may
    read where the link leads, and what is copied in is reached and copied through no link, a
    file of it only where the agent may read it (:func:`~hmz.coganchor.beneath.copied`);
    the directory a day is listed only where it is one, never through a link, so a day, month
    or year that is a link is left out; and the directory of databases, where nothing is there
    yet, is made where the link leads only where the agent may write, through no link
    (:func:`~hmz.coganchor.beneath.unlinked`).

    Args:
      home: The virtual home, built moments ago and not yet started in.
      given: `session`, the session the turn carries on, or None for one opening a new one.
      readable: What the agent may read, judging a path where its links lead.
      writable: What it may write, judged the same way.

    Returns:
      `v2`, whose files are still the user's, where it was a link; nothing otherwise.

    Raises:
      Unrecoverable: Where the agent may not read where the link leads or a directory to be
        copied in, the directory of databases is not there and may not be made, or anything
        could not be copied -- which is no home to start the CLI in, however often it is tried.
    """
    state = home / "v2"
    if not state.is_symlink():
        return ()
    theirs = state.resolve()
    try:
        if not readable(str(theirs)):
            raise PermissionError(f"the agent may not read {theirs}")
        databases = theirs / "sqlite"
        if not databases.exists(follow_symlinks=False):
            made = str(databases)
            if not writable(made):
                raise PermissionError(f"the agent may not make {made}")
            os.close(unlinked(made, make=lambda at: at == made and writable(at)))
        state.unlink()
        state.mkdir()
        for entry in sorted(theirs.iterdir()):
            if entry.name not in ("migration", "sessions"):
                (state / entry.name).symlink_to(entry)
        if (theirs / "migration").is_dir():
            copied(str((theirs / "migration").resolve()), state / "migration", readable)
            for lock in ("migration.lock", "migration.lock.reclaim"):
                (state / "migration" / lock).unlink(missing_ok=True)
        kept = theirs / "sessions"
        session = given.get("session")
        named = base64.urlsafe_b64encode(str(session).encode()).decode().rstrip("=")
        carried = f"-session_{named}" if session else None
        if not kept.is_dir(follow_symlinks=False):
            return ("v2",)
        for year in _subdirectories(kept):
            for month in _subdirectories(year):
                for day in _subdirectories(month):
                    into = state / "sessions" / year.name / month.name / day.name
                    into.mkdir(parents=True)
                    for one in sorted(day.iterdir()):
                        if carried is not None and one.name.endswith(carried):
                            copied(str(one.resolve()), into / one.name, readable)
                        else:
                            (into / one.name).symlink_to(one)
    except OSError as refused:
        # Before anything was started, and the same however often it is tried: never a CLI
        # that is not installed, as a spawn that raised would be taken for.
        said = (
            f"mcode: the state its home links to cannot be taken in as the agent may "
            f"read and write it ({refused})"
        )
        raise Unrecoverable(1, ["mcode"], "", said) from refused
    return ("v2",)


def migrating(given: Any) -> tuple[str, str]:
    """What gives a home of MiniMax Code's its state, given the `session` that a turn carries on."""
    return merged(_migrated, given)


#: What has a home's `config.yaml` be there, for an account of MiniMax Code with none yet.
_explicit = rewriting(
    "mcode:config",
    "config.yaml",
    lambda theirs, _given, _at: (
        theirs.decode() if isinstance(theirs, bytes) else theirs or "{}\n"
    ),
)


def explicit() -> tuple[str, str]:
    """What a home of MiniMax Code's that is its `config.yaml` alone has merged into it."""
    return _explicit(None)


def answers() -> bool:
    """Whether a program started here can be answered one path with another."""
    from hmz.harnessdrivers.engine import supervises

    return supervises()
