"""Asking the command of a platform something, which whoever waits for it may give up.

A question only reads, so that it may be ended half way. What makes or removes a machine is no
question: it is run to its end, and whether a machine is gone is read off how it ended.
"""

from __future__ import annotations

import contextlib
import ctypes
import errno
import os
import signal
import subprocess
import sys
import time
from contextvars import ContextVar
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Mapping, Sequence
    from threading import Event

__all__ = [
    "GivenUpError",
    "ends_with_us",
    "giving_up",
    "goes_on",
    "removed",
    "run",
    "until",
]

#: `PR_SET_PDEATHSIG`, by which a process asks Linux for a signal as its parent dies.
_SET_PDEATHSIG = 1

#: How often a question looks whether it was given up.
_LOOKS = 0.05

#: How long undoing one that is given up may take, all told and each time.
_UNDOING = 10.0

#: How long after undoing it once it is undone again.
_AGAIN = 0.2

#: What gives up the questions asked now, or None where nothing does.
_given_up: ContextVar[Event | None] = ContextVar("given_up", default=None)


class GivenUpError(OSError):
    """Whoever waited for an answer waits no longer."""


def ends_with_us() -> Callable[[], None] | None:
    """What has a process started with it as its `preexec_fn` killed as its parent dies.

    However it dies. Its parent is the thread that starts it: one that ends takes the process
    with it, so that only a thread that outlives the process may start it so.

    Returns:
      It, all it needs found before the fork; or None where the system has no such thing.
    """
    if sys.platform != "linux":
        return None
    prctl, parent = ctypes.CDLL(None, use_errno=True).prctl, os.getpid()

    def before() -> None:
        prctl(_SET_PDEATHSIG, int(signal.SIGKILL))
        if os.getppid() != parent:  # It died before that was asked for.
            os._exit(1)

    return before


@contextlib.contextmanager
def until(given_up: Event | None) -> Generator[None]:
    """Has every question asked within be given up once an event is set.

    Within is this thread or task, and what is started of it by :func:`asyncio.to_thread`.
    """
    token = _given_up.set(given_up)
    try:
        yield
    finally:
        _given_up.reset(token)


def giving_up() -> Event | None:
    """What gives up the questions asked now: to ask some of them on another thread."""
    return _given_up.get()


def goes_on() -> None:
    """Goes on only while whoever waits still does.

    Raises:
      GivenUpError: Nobody waits any longer.
    """
    given_up = _given_up.get()
    if given_up is not None and given_up.is_set():
        raise GivenUpError(errno.ECANCELED, "nobody waits for the answer any longer")


def run(
    argv: Sequence[str],
    seconds: float | None,
    *,
    undoing: Sequence[str] | None = None,
    **more: Any,
) -> subprocess.CompletedProcess[str]:
    """Asks one question, with nothing on its stdin, for so long at most.

    Args:
      argv: The command.
      seconds: How long it may take, or None for as long as it does.
      undoing: What undoes a question that starts something to ask it of. Given up, it is
        undone again and again until it ends by itself: a daemon still making a container
        has none to remove yet, and starts it whoever has gone since.
      more: What else :func:`subprocess.run` takes.

    Raises:
      GivenUpError: If it was given up. Nothing of it is running.
      TimeoutError: If it did not answer in time: an `OSError` of `ETIMEDOUT`.
      OSError: If it could not be run.
    """
    goes_on()
    given_up = _given_up.get()
    try:
        if given_up is not None:
            return _run(given_up, argv, seconds, undoing, more)
        return subprocess.run(
            argv,
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
            timeout=seconds,
            check=False,
            **more,
        )
    except subprocess.TimeoutExpired as error:
        raise TimeoutError(
            errno.ETIMEDOUT, f"{argv[0]} did not answer within {seconds:g}s"
        ) from error


def _run(
    given_up: Event,
    argv: Sequence[str],
    seconds: float | None,
    undoing: Sequence[str] | None,
    more: Mapping[str, Any],
) -> subprocess.CompletedProcess[str]:
    ends = None if seconds is None else time.monotonic() + seconds
    # So that its group is it and what it starts, such as an `ssh`, and no more.
    how: dict[str, Any] = {**more, "start_new_session": True}
    with subprocess.Popen(
        argv,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        **how,
    ) as process:
        try:
            while not given_up.is_set():
                try:
                    out, err = process.communicate(timeout=_LOOKS)
                except subprocess.TimeoutExpired:
                    if ends is not None and time.monotonic() >= ends:
                        raise
                else:
                    return subprocess.CompletedProcess(
                        argv, process.returncode, out, err
                    )
            if undoing is not None:
                _undone(process, undoing)
        finally:
            if process.returncode is None:  # Not waited for, so its group is its own.
                with contextlib.suppress(ProcessLookupError, PermissionError):
                    os.killpg(process.pid, signal.SIGKILL)
    raise GivenUpError(errno.ECANCELED, f"{argv[0]} was given up")


def _undone(process: subprocess.Popen[str], undoing: Sequence[str]) -> None:
    """Undoes a question until it ends by itself, or for :data:`_UNDOING`."""
    ends = time.monotonic() + _UNDOING
    while process.poll() is None and time.monotonic() < ends:
        removed(undoing, _UNDOING)
        with contextlib.suppress(subprocess.TimeoutExpired):
            process.wait(_AGAIN)


def removed(
    argv: Sequence[str],
    seconds: float | None,
    gone: Sequence[str] = ("no such container",),
    **more: Any,
) -> str | None:
    """Runs what takes a machine down, to its end whoever waits for it.

    Args:
      argv: The command.
      seconds: How long it may take.
      gone: What it says, in lower case, of a machine that is down already.
      more: What else :func:`subprocess.run` takes.

    Returns:
      None where the machine is down, or why it may still be up.
    """
    try:
        said = subprocess.run(
            argv,
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
            timeout=seconds,
            check=False,
            **more,
        )
    except subprocess.TimeoutExpired:
        return f"{argv[0]} did not answer within {seconds:g}s"
    except OSError as error:
        return str(error)
    if said.returncode == 0:
        return None
    why = said.stderr.strip() or f"{argv[0]} exited {said.returncode}"
    return None if any(one in why.lower() for one in gone) else why
