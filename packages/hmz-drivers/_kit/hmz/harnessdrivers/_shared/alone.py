"""What a driver that has its owner start its CLI still starts it itself with, in a copy of it.

A copy of such a driver's package is none of Humanize's own, and an agent driven by hand has no
owner: both start their CLI themselves, held and placed by the engine as they always were. What
that takes beyond the engine, and an owner does otherwise, is here and nowhere in the drivers. It
goes with the last driver that starts its own.
"""

from __future__ import annotations

import contextlib
import os
import signal
import subprocess
from typing import TYPE_CHECKING, Any

from hmz.coganchor.homes import merged, named_merger
from hmz.coganchor.launch import Launch, signalled, spawnable
from hmz.coganchor.owned import Process
from hmz.coganchor.relaying import relayed

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

__all__ = ["binding", "ends", "handed", "rewriting"]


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
