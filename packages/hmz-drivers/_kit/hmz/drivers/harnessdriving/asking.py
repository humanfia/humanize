"""What another machine is asked before a harness is put on it: its CLI, and a fence."""

from __future__ import annotations

import contextlib
import dataclasses
import posixpath
import signal
import subprocess
import threading
import time
from typing import TYPE_CHECKING, Any, Final

from hmz.drivers._internal.wire import Fault

from .faults import told, unrecoverable
from .waiting import Late, waited

if TYPE_CHECKING:
    from collections.abc import Callable

    from hmz.coganchor import AnchorConfig
    from hmz.coganchor.fence import Fence
    from hmz.drivers._internal.peer import Cancelled

__all__ = ["Machines"]

#: Asks whether a CLI is there, by its name and then by the last part of its path -- the two a
#: native turn looks for -- exiting with :data:`_NOT_FOUND` where it is not.
_HAS: Final = 'command -v -- "$1" >/dev/null 2>&1 || command -v -- "$2" >/dev/null 2>&1 || exit 69'

#: `EX_UNAVAILABLE`, and not the 127 of a shell, which is also what reaching a machine at all
#: exits with where a turn cannot be served there.
_NOT_FOUND: Final = 69

#: How many seconds a machine is given to say whether it has a CLI, which holds putting
#: Humanize there the first time.
_ASKING: Final = 300.0

#: How many seconds a machine that cannot is taken at its word: what it lacked may be there by
#: then, where what it has stays.
_LACKS: Final = 60.0


@dataclasses.dataclass(slots=True)
class _Answer:
    """What a machine said, and when."""

    refusal: Fault | None
    at: float


class Machines:
    """What each machine said, kept for every session of this process.

    One at a time, so that sessions opened together on a machine wait for one answer.
    """

    def __init__(self, now: Callable[[], float] = time.monotonic) -> None:
        self._now = now
        self._lock = threading.Lock()
        self._said: dict[tuple[object, ...], _Answer] = {}
        self._asked: dict[tuple[object, ...], threading.Lock] = {}

    def refuses(
        self,
        anchor: AnchorConfig,
        fence: Fence | None,
        *,
        program: str,
        named: str,
        harness: str,
        where: str,
        cancelled: Cancelled,
    ) -> Fault | None:
        """Why a CLI cannot be driven natively on the machine an anchor reaches, or None.

        Args:
          anchor: What reaches it.
          fence: What the session is held to, or None for nothing.
          program: The program the CLI is run as.
          named: What the CLI is called.
          harness: The harness, for how it is installed.
          where: The machine, as `-e` spells it.
          cancelled: Whether the call asking was given up.

        Raises:
          Fault: Cancelled.
        """
        why = self._once(
            ("has", anchor.target, anchor.target_paths, program),
            lambda: _has(anchor, program, named, harness, where, cancelled),
            cancelled,
        )
        if why is not None or fence is None or fence.open:
            return why
        return self._once(
            ("fences", anchor.target, fence.online),
            lambda: _fences(anchor, fence, where, cancelled),
            cancelled,
        )

    def _once(
        self,
        key: tuple[object, ...],
        asks: Callable[[], Fault | None],
        cancelled: Cancelled,
    ) -> Fault | None:
        with self._lock:
            asked = self._asked.setdefault(key, threading.Lock())
        while not asked.acquire(timeout=0.1):
            if cancelled:
                raise Fault.cancelled()
        try:
            held = self._said.get(key)
            if held is not None and (
                held.refusal is None or self._now() - held.at < _LACKS
            ):
                return held.refusal
            refusal = asks()
            self._said[key] = _Answer(refusal, self._now())
            return refusal
        finally:
            asked.release()


def _has(
    anchor: AnchorConfig,
    program: str,
    named: str,
    harness: str,
    where: str,
    cancelled: Cancelled,
) -> Fault | None:
    """Whether a machine has the CLI, asked over the road a native turn would take."""
    from hmz.coganchor import backends
    from hmz.coganchor.launch import popen

    asking = dataclasses.replace(anchor, native=True, shadow=None, fence=None)
    argv = asking.command(
        ["/bin/sh", "-c", _HAS, "humanize", program, posixpath.basename(program)]
    )
    said = f"{where} could not be asked whether {named} is there"

    def starts() -> subprocess.Popen[bytes]:
        return popen(
            argv,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            # What it starts goes with it, where nothing else holds the two together.
            start_new_session=True,
        )

    late = unrecoverable(
        f"{where} did not say within {_ASKING:.0f}s whether {named} is there"
    )
    until = time.monotonic() + _ASKING
    try:
        asked = waited(starts, cancelled, undo=_down, timeout=_ASKING)
    except Late:
        return late
    except OSError as why:
        return unrecoverable(f"{said}: {str(why) or type(why).__name__}")
    try:
        left = max(until - time.monotonic(), 0.0)
        _, err = waited(asked.communicate, cancelled, timeout=left)
    except Late:
        return late
    except OSError as why:
        return unrecoverable(f"{said}: {str(why) or type(why).__name__}")
    finally:
        if asked.returncode is None:
            _down(asked)
    if asked.returncode == _NOT_FOUND:
        return told(
            "HarnessNotInstalled",
            f"{named} is not installed on {where}: {backends.installing(harness)} there, "
            "or run it with harness_env=<a LocalEnv>",
        )
    if asked.returncode:
        lines = (err or b"").decode(errors="replace").strip().splitlines()
        last = lines[-1] if lines else f"exit status {asked.returncode}"
        return unrecoverable(f"{said}: {last}")
    return None


def _fences(
    anchor: AnchorConfig, fence: Fence, where: str, cancelled: Cancelled
) -> Fault | None:
    """Whether a machine can hold a fence of a kind, as it says at the handshake."""
    from hmz.coganchor import check
    from hmz.coganchor.paths import hello_fences

    try:
        said = waited(lambda: check(anchor), cancelled)
    except (OSError, ValueError) as why:
        return unrecoverable(f"{where} could not be asked whether it can fence: {why}")
    if hello_fences(said, net=not fence.online):
        return None
    apart = "" if fence.online else " with a network namespace of its own"
    return told(
        "HarnessSandboxed",
        f"{where} cannot fence the agent to its permission: it needs Landlock"
        f"{' ABI 3' if fence.online else ' ABI 4'} and seccomp, or a bubblewrap that starts "
        f"there{apart}; grant the agent everything, or run it with "
        "harness_env=<a LocalEnv>",
    )


def _down(asked: subprocess.Popen[Any]) -> None:
    """Takes a question's turn down with everything it started, and lets go of its streams."""
    from hmz.coganchor.launch import signalled

    with contextlib.suppress(OSError):
        signalled(asked, signal.SIGKILL)
    for stream in (asked.stdout, asked.stderr):
        if stream is not None:
            with contextlib.suppress(OSError, ValueError):
                stream.close()
