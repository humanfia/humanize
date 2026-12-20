"""Bounded background-work wait and teardown controller for coding agent turns.

A turn may return an answer while turn-owned background work is still running: structured
background tasks on a harness protocol (such as Claude Code tasks, Codex yielded
``exec_command`` / ``spawn_agent`` sub-agents, or Kimi background activity), or child
processes / process groups left behind by a CLI subprocess.

:class:`BackgroundWait` enforces one fixed total wait deadline (default 2 h 10 min) from
when the turn first holds its answer, shared across Stop-hook rounds via
``SessionBase._timer(..., across_rounds=True)`` and independent of the watchdog silence
clock so silence while waiting on own background work is not falsely flagged as a hang,
while heartbeats and new tasks never extend the deadline.

On interruption, cancellation, hard budget, session close, or deadline expiry, remaining
work is asked to stop and torn down within a bounded cleanup window (default 15 s) so no
orphaned background processes outlive the turn.
"""

# The controller coordinates with SessionBase's timer, cut-off, and watchdog internals.
# pyright: reportPrivateUsage=false
# ruff: noqa: SLF001

from __future__ import annotations

import contextlib
import os
import signal
import threading
import time
from typing import TYPE_CHECKING

import psutil

from hmz.coganchor.launch import Carried
from hmz.model.figures import lasting

from .event import Unrecoverable

if TYPE_CHECKING:
    import subprocess
    from collections.abc import Callable

    from .session import SessionBase

__all__ = [
    "BACKGROUND_CLEANUP",
    "BACKGROUND_WAIT",
    "BackgroundWait",
]

#: One fixed total wait limit across successive replies, tasks, and Stop-hook rounds,
#: measured from when the turn first holds its answer (2 h 10 min).
BACKGROUND_WAIT: float = 7800.0

#: Bounded grace window after deadline expiry for graceful stop confirmation / SIGTERM
#: before force-breaking the read or sending SIGKILL.
BACKGROUND_CLEANUP: float = 15.0

#: Polling interval for child-process / process-group completion checks.
_POLL_SECONDS: float = 0.05

#: Fast teardown grace when a turn is cut off / interrupted / closed by the caller.
_CUT_TEARDOWN_SECONDS: float = 2.0

#: Identity of a live OS process, resilient to PID reuse.
type _ProcKey = tuple[int, float]


def _proc_key(proc: psutil.Process) -> _ProcKey | None:
    """Returns ``(pid, create_time)`` for a live, non-zombie process, or None."""
    with contextlib.suppress(psutil.Error, OSError):
        if proc.is_running() and proc.status() != psutil.STATUS_ZOMBIE:
            return (proc.pid, proc.create_time())
    return None


def _descendants(proc: subprocess.Popen[str] | None) -> list[psutil.Process]:
    """Returns live recursive descendants of ``proc``, or ``[]`` when unavailable."""
    if proc is None or proc.poll() is not None:
        return []
    if isinstance(proc, Carried) and not proc.local:
        return []
    with contextlib.suppress(psutil.Error, OSError):
        return psutil.Process(proc.pid).children(recursive=True)
    return []


def _group_alive(pgid: int) -> bool:
    """Whether any process in POSIX process group ``pgid`` still exists."""
    if os.name == "nt" or pgid <= 0:
        return False
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def _terminate_group(pgid: int, grace: float) -> None:
    """Sends SIGTERM, waits up to ``grace`` seconds, then SIGKILLs POSIX process group ``pgid``."""
    if os.name == "nt" or pgid <= 0 or not _group_alive(pgid):
        return
    with contextlib.suppress(ProcessLookupError, PermissionError, OSError):
        os.killpg(pgid, signal.SIGTERM)
    deadline = time.monotonic() + max(0.0, grace)
    while _group_alive(pgid) and time.monotonic() < deadline:
        time.sleep(min(_POLL_SECONDS, max(0.0, deadline - time.monotonic())))
    if _group_alive(pgid):
        with contextlib.suppress(ProcessLookupError, PermissionError, OSError):
            os.killpg(pgid, signal.SIGKILL)


def _terminate_processes(procs: list[psutil.Process], grace: float) -> None:
    """Sends SIGTERM, waits up to ``grace`` seconds, then SIGKILLs any surviving processes."""
    live = [one for one in procs if _proc_key(one) is not None]
    if not live:
        return
    for one in live:
        with contextlib.suppress(psutil.Error, OSError):
            one.terminate()
    _, survivors = psutil.wait_procs(live, timeout=max(0.0, grace))
    for one in survivors:
        with contextlib.suppress(psutil.Error, OSError):
            one.kill()
    if survivors:
        psutil.wait_procs(survivors, timeout=0.5)


class BackgroundWait:
    """Reusable bounded wait and teardown controller for turn-owned background work.

    Supports both:

    1. **Structured protocol waits** (e.g. Codex app-server, Kimi daemon, Claude Code):
       call :meth:`arm` when a turn first holds its answer, :meth:`suspend_watchdog` /
       :meth:`resume_watchdog` as waiting transitions between idle background work and
       active follow-up replies, :meth:`settle` when the final answer arrives, and
       :meth:`finish` in a ``finally`` block.
    2. **Subprocess child-process / process-group waits** (for CLI harnesses that can leave
       background child jobs running after turn output completes): call
       :meth:`snapshot_children` before the turn starts and :meth:`await_children` (for
       long-lived processes) or :meth:`await_process_group` (for command-per-turn
       subprocesses) after the turn completes.
    """

    def __init__(
        self,
        session: SessionBase,
        *,
        limit: float | None = None,
        cleanup: float | None = None,
        on_due: Callable[[], None] | None = None,
        on_overdue: Callable[[], None] | None = None,
    ) -> None:
        """Initializes an unarmed background-wait controller for one turn attempt.

        Args:
          session: The session taking the turn; provides the shared across-rounds timer,
            the active watchdog, and cut-off state.
          limit: Total wait budget in seconds from first hold; defaults to
            :data:`BACKGROUND_WAIT`.
          cleanup: Grace window in seconds after deadline expiry; defaults to
            :data:`BACKGROUND_CLEANUP`.
          on_due: Optional callback invoked once when the wait deadline expires (outside
            ``guard``) to request graceful cancellation of outstanding background work.
          on_overdue: Optional callback invoked once when the cleanup grace window expires
            (outside ``guard``) to break a blocked read.
        """
        self._session = session
        self.limit = BACKGROUND_WAIT if limit is None else limit
        self.cleanup_limit = BACKGROUND_CLEANUP if cleanup is None else cleanup
        self._on_due = on_due
        self._on_overdue = on_overdue
        self.guard = threading.Lock()
        self.timer: threading.Timer | None = None
        self.cleanup_timer: threading.Timer | None = None
        self.overdue = False
        self.answer_in = False
        self.quiet = contextlib.ExitStack()
        self._active = True
        self._woken = threading.Event()

    @property
    def armed(self) -> bool:
        """Whether the bounded wait deadline timer has been started."""
        return self.timer is not None

    @property
    def cleaning(self) -> bool:
        """Whether the wait deadline has elapsed and teardown cleanup is underway."""
        return self.cleanup_timer is not None

    def arm(self, *, waiting: bool = True) -> None:
        """Starts the single total wait deadline (once) and optionally suspends the watchdog.

        Args:
          waiting: If True and a watchdog is active on the session, hold the watchdog
            silence clock so silence while waiting on own background work is not flagged.
        """
        with self.guard:
            if not self._active:
                return
            if self.timer is None:
                self.timer = self._session._timer(
                    self.limit, self._due, across_rounds=True
                )
                self.timer.start()
            if waiting and self._session._watching is not None:
                self.quiet.close()
                self.quiet.enter_context(self._session._watching.held())

    def suspend_watchdog(self) -> None:
        """Suspends the session watchdog while waiting silently on background work."""
        with self.guard:
            if self._active and self._session._watching is not None:
                self.quiet.close()
                self.quiet.enter_context(self._session._watching.held())

    def resume_watchdog(self) -> None:
        """Resumes the session watchdog once active output / follow-up reply resumes."""
        with self.guard:
            if self.cleanup_timer is None:
                self.quiet.close()

    def settle(self, *, outstanding: bool) -> None:
        """Records whether the turn's final answer has arrived before deadline expiry."""
        with self.guard:
            self.answer_in = not self.overdue and not outstanding

    def unfinished(self, *, outstanding: bool) -> bool:
        """Whether the turn must fail because background work or its final answer is missing."""
        settled = self.answer_in and not outstanding
        return (self.overdue or outstanding) and not settled

    def wake(self) -> None:
        """Wakes any polling loop waiting on :meth:`wait_tick`."""
        self._woken.set()

    def wait_tick(self, interval: float = _POLL_SECONDS) -> bool:
        """Sleeps up to ``interval`` seconds or until woken by expiry / cancellation."""
        return self._woken.wait(interval)

    def timeout_message(self, harness: str, detail: str = "") -> str:
        """Formats the standardized timeout error message for deadline expiry."""
        base = f"{harness} background wait exceeded {lasting(self.limit)}"
        return f"{base}: {detail}" if detail else base

    def finish(self, *, join_on_timeout: Callable[[], None] | None = None) -> tuple[bool, bool]:
        """Cancels timers, releases watchdog holds, and returns ``(waited, overdue)``.

        Args:
          join_on_timeout: Optional callback invoked if the wait timer thread is still
            alive after ``cleanup_limit`` seconds (e.g. to break a blocked write).

        Returns:
          ``(waited, overdue)`` where ``waited`` is True if the deadline elapsed and
          cleanup began, and ``overdue`` is True if the cleanup window also elapsed.
        """
        with self.guard:
            self._active = False
            timer = self.timer
            cleanup = self.cleanup_timer
            waited = cleanup is not None and timer is not None
            overdue = self.overdue
            if timer is not None:
                timer.cancel()
            if cleanup is not None:
                cleanup.cancel()
            self._woken.set()
        self.quiet.close()
        if waited and timer is not None and timer is not threading.current_thread():
            timer.join(self.cleanup_limit)
            if timer.is_alive() and join_on_timeout is not None:
                join_on_timeout()
                timer.join(1.0)
        return waited, overdue

    def _due(self) -> None:
        """Handles wait deadline expiry: holds watchdog, starts cleanup timer, calls ``on_due``."""
        with self.guard:
            if not self._active or self._session._cutting():
                return
            if self._session._watching is not None:
                self.quiet.enter_context(self._session._watching.held())
            self.cleanup_timer = self._session._timer(
                self.cleanup_limit, self._overdue
            )
            self.cleanup_timer.start()
            self._woken.set()
            callback = self._on_due
        if callback is not None:
            callback()

    def _overdue(self) -> None:
        """Handles cleanup window expiry: marks overdue and invokes ``on_overdue``."""
        with self.guard:
            if not self._active or self._session._cutting():
                return
            self.overdue = True
            self._woken.set()
            callback = self._on_overdue
        if callback is not None:
            callback()

    @staticmethod
    def snapshot_children(proc: subprocess.Popen[str] | None) -> frozenset[_ProcKey]:
        """Captures baseline live descendant process identities before a turn starts."""
        return frozenset(
            key for child in _descendants(proc) if (key := _proc_key(child)) is not None
        )

    @classmethod
    def await_children(
        cls,
        session: SessionBase,
        proc: subprocess.Popen[str] | None,
        baseline: frozenset[_ProcKey],
        *,
        limit: float | None = None,
        cleanup: float | None = None,
        poll: float = _POLL_SECONDS,
    ) -> None:
        """Waits for any turn-owned descendant processes of ``proc`` to exit, bounded.

        Only descendants whose ``(pid, create_time)`` is absent from ``baseline`` are
        considered turn-owned, so persistent helper processes (such as MCP servers started
        with a long-lived CLI) are never waited on or terminated.

        Raises:
          Unrecoverable: If turn-owned background processes are still running when the
            bounded wait deadline expires (after tearing them down).
        """
        tracked: dict[_ProcKey, psutil.Process] = {}
        for child in _descendants(proc):
            key = _proc_key(child)
            if key is not None and key not in baseline:
                tracked[key] = child
        if not tracked:
            return

        wait = cls(session, limit=limit, cleanup=cleanup)
        wait.arm(waiting=True)
        expired = False
        remaining_pids: list[int] = []
        try:
            while True:
                # Refresh descendants in case a running background child spawned another.
                for child in _descendants(proc):
                    key = _proc_key(child)
                    if key is not None and key not in baseline:
                        tracked.setdefault(key, child)
                alive = {
                    key: p for key, p in tracked.items() if _proc_key(p) == key
                }
                tracked = alive
                if not tracked:
                    wait.settle(outstanding=False)
                    return
                if session._cutting() or session._agent.stopped:
                    _terminate_processes(list(tracked.values()), _CUT_TEARDOWN_SECONDS)
                    return
                if wait.cleaning or wait.overdue:
                    expired = True
                    remaining_pids = sorted(pid for pid, _ in tracked)
                    _terminate_processes(list(tracked.values()), wait.cleanup_limit)
                    return
                wait.wait_tick(poll)
        finally:
            # Always clean up any tracked survivors on exception / generator close.
            survivors = [p for key, p in tracked.items() if _proc_key(p) == key]
            if survivors:
                _terminate_processes(survivors, _CUT_TEARDOWN_SECONDS)
            wait.finish()
            if expired and not session._cutting() and not session._agent.stopped:
                pids = ", ".join(str(pid) for pid in remaining_pids)
                backend = session._agent.backend
                raise Unrecoverable(
                    1,
                    [backend],
                    "",
                    wait.timeout_message(
                        backend,
                        f"background child process(es) still running ({pids})",
                    ),
                )

    @classmethod
    def await_process_group(
        cls,
        session: SessionBase,
        pgid: int,
        *,
        limit: float | None = None,
        cleanup: float | None = None,
        poll: float = _POLL_SECONDS,
    ) -> None:
        """Waits for surviving background processes in POSIX process group ``pgid``.

        Used by command-per-turn harnesses (``CommandSessionBase``) after the main CLI
        subprocess exits cleanly: if the CLI left background child processes in its
        process group, this waits for them under the shared bounded deadline and tears
        them down on interruption, cancellation, hard budget, session close, or expiry.

        Raises:
          Unrecoverable: If background processes in ``pgid`` are still running when the
            bounded wait deadline expires (after tearing down the process group).
        """
        if not _group_alive(pgid):
            return

        wait = cls(session, limit=limit, cleanup=cleanup)
        wait.arm(waiting=True)
        expired = False
        try:
            while _group_alive(pgid):
                if session._cutting() or session._agent.stopped:
                    _terminate_group(pgid, _CUT_TEARDOWN_SECONDS)
                    return
                if wait.cleaning or wait.overdue:
                    expired = True
                    _terminate_group(pgid, wait.cleanup_limit)
                    return
                wait.wait_tick(poll)
            wait.settle(outstanding=False)
        finally:
            if _group_alive(pgid):
                _terminate_group(pgid, _CUT_TEARDOWN_SECONDS)
            wait.finish()
            if expired and not session._cutting() and not session._agent.stopped:
                backend = session._agent.backend
                raise Unrecoverable(
                    1,
                    [backend],
                    "",
                    wait.timeout_message(
                        backend,
                        f"background process group {pgid} still running",
                    ),
                )

    @staticmethod
    def cleanup_process_group(pgid: int) -> None:
        """Terminates any surviving background processes in POSIX process group ``pgid``."""
        _terminate_group(pgid, _CUT_TEARDOWN_SECONDS)
