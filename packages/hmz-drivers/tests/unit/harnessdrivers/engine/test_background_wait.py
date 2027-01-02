"""Unit tests for the shared bounded ``BackgroundWait`` controller."""

from __future__ import annotations

import contextlib
import threading
from typing import TYPE_CHECKING, Any

from hmz.harnessdrivers._engine.background import (
    BACKGROUND_CLEANUP,
    BACKGROUND_WAIT,
    BackgroundWait,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Generator


class _FakeWatchdog:
    """Tracks watchdog hold enter/exit counts without spawning threads."""

    def __init__(self) -> None:
        self.holds = 0
        self.entered = 0

    @contextlib.contextmanager
    def held(self) -> Generator[None]:
        self.holds += 1
        self.entered += 1
        try:
            yield
        finally:
            self.holds -= 1


class _FakeTimer:
    """Manual timer double so deadline & cleanup callbacks fire deterministically."""

    def __init__(self, after: float, callback: Callable[[], None]) -> None:
        self.after = after
        self.callback = callback
        self.started = False
        self.cancelled = False

    def start(self) -> None:
        self.started = True

    def cancel(self) -> None:
        self.cancelled = True

    def is_alive(self) -> bool:
        return False

    def join(self, timeout: float | None = None) -> None:
        del timeout

    def fire(self) -> None:
        if not self.cancelled:
            self.callback()


class _FakeSession:
    """Minimal session double exposing the timer, watchdog, and cut-off hooks."""

    def __init__(self, *, watchdog: _FakeWatchdog | None = None) -> None:
        self._watching = watchdog
        self.cut_flag = False
        self.timers: list[tuple[_FakeTimer, bool]] = []

    def _timer(
        self,
        after: float,
        callback: Callable[[], None],
        *,
        across_rounds: bool = False,
    ) -> _FakeTimer:
        timer = _FakeTimer(after, callback)
        self.timers.append((timer, across_rounds))
        return timer

    def _cutting(self) -> bool:
        return self.cut_flag


def _as_session(session: _FakeSession) -> Any:
    return session


def test_default_limits_match_two_hours_ten_minutes_and_fifteen_seconds() -> None:
    assert BACKGROUND_WAIT == 7800.0
    assert BACKGROUND_CLEANUP == 15.0


def test_arm_starts_single_across_rounds_timer_and_suspends_watchdog() -> None:
    watch = _FakeWatchdog()
    session = _FakeSession(watchdog=watch)
    wait = BackgroundWait(_as_session(session))

    wait.arm(waiting=True)
    wait.arm(waiting=True)

    assert wait.armed
    assert len(session.timers) == 1
    timer, across_rounds = session.timers[0]
    assert across_rounds is True
    assert timer.after == BACKGROUND_WAIT
    assert timer.started is True
    assert watch.holds == 1

    wait.resume_watchdog()
    assert watch.holds == 0

    wait.suspend_watchdog()
    assert watch.holds == 1

    waited, overdue = wait.finish()
    assert (waited, overdue) == (False, False)
    assert timer.cancelled is True
    assert watch.holds == 0


def test_deadline_expiry_runs_on_due_then_cleanup_then_on_overdue() -> None:
    watch = _FakeWatchdog()
    session = _FakeSession(watchdog=watch)
    events: list[str] = []
    wait = BackgroundWait(
        _as_session(session),
        limit=120.0,
        cleanup=10.0,
        on_due=lambda: events.append("due"),
        on_overdue=lambda: events.append("overdue"),
    )

    wait.arm(waiting=False)
    assert watch.holds == 0
    assert len(session.timers) == 1

    # Main deadline fires: holds watchdog, schedules cleanup timer, invokes on_due.
    main_timer, _ = session.timers[0]
    main_timer.fire()
    assert events == ["due"]
    assert wait.cleaning is True
    assert wait.overdue is False
    assert watch.holds == 1
    assert len(session.timers) == 2

    cleanup_timer, across = session.timers[1]
    assert across is False
    assert cleanup_timer.after == 10.0
    assert cleanup_timer.started is True

    # Cleanup window expires: marks overdue and invokes on_overdue.
    cleanup_timer.fire()
    assert events == ["due", "overdue"]
    assert wait.overdue is True
    assert wait.unfinished(outstanding=True) is True
    assert "2m00s" in wait.timeout_message("codex", "commands cmd-1")

    waited, overdue = wait.finish()
    assert (waited, overdue) == (True, True)
    assert watch.holds == 0


def test_settle_before_expiry_marks_turn_finished() -> None:
    session = _FakeSession()
    wait = BackgroundWait(_as_session(session), limit=60.0, cleanup=5.0)
    wait.arm(waiting=False)
    wait.settle(outstanding=False)

    assert wait.unfinished(outstanding=False) is False
    waited, overdue = wait.finish()
    assert (waited, overdue) == (False, False)


def test_finish_prevents_late_expiry_callbacks_and_wakes_polling() -> None:
    session = _FakeSession()
    called: list[str] = []
    wait = BackgroundWait(
        _as_session(session),
        limit=60.0,
        cleanup=5.0,
        on_due=lambda: called.append("due"),
    )
    wait.arm(waiting=False)

    woke = threading.Event()

    def _poller() -> None:
        if wait.wait_tick(5.0):
            woke.set()

    thread = threading.Thread(target=_poller, daemon=True)
    thread.start()
    wait.finish()
    thread.join(timeout=2.0)

    assert woke.is_set()
    # Firing the timer after finish does nothing.
    session.timers[0][0].callback()
    assert called == []


def test_cut_session_suppresses_due_callback() -> None:
    session = _FakeSession()
    called: list[Any] = []
    wait = BackgroundWait(
        _as_session(session),
        limit=60.0,
        cleanup=5.0,
        on_due=lambda: called.append("due"),
    )
    wait.arm(waiting=False)
    session.cut_flag = True
    session.timers[0][0].fire()

    assert called == []
    assert wait.cleaning is False
    wait.finish()
