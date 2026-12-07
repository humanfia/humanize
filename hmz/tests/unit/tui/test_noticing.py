"""`hmz.tui.noticing`: each daemon's notices, subscribed to and taken up again after the last."""

from __future__ import annotations

import threading
import time
from typing import TYPE_CHECKING, Any

from hmz.tui.noticing import Noticed

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

#: How long a test waits for what a thread does.
_PATIENCE = 5.0


class _Daemon:
    """A daemon's session as the interface holds one: its calls kept, its notices told."""

    def __init__(self, last: int = 0) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.last = last
        self._listener: Callable[[str, dict[str, Any]], None] | None = None
        self._ended = threading.Event()
        self.closed = False
        self._count = 0

    def call(
        self,
        method: str,
        params: Mapping[str, Any] | None = None,
        *,
        idem: str | None = None,
        seconds: float | None = None,
    ) -> Any:
        del idem, seconds
        self.calls.append((method, dict(params or {})))
        if method == "notices.subscribe":
            self._count += 1
            return {"sub": f"notices-{self._count}", "last": self.last}
        return {}

    def heard(self, listener: Callable[[str, dict[str, Any]], None]) -> None:
        self._listener = listener

    def wait(self, timeout: float | None = None) -> bool:
        return self._ended.wait(timeout)

    def close(self) -> None:
        self.closed = True

    def says(self, params: dict[str, Any], method: str = "notices.event") -> None:
        assert self._listener is not None
        self._listener(method, params)

    def tells(self, number: int, kind: str = "done", sub: str = "") -> None:
        self.says(
            {
                "sub": sub or f"notices-{self._count}",
                "notice": {"id": number, "kind": kind, "epic": f"e{number}"},
            }
        )

    def ends(self) -> None:
        self._ended.set()


def _until(what: Callable[[], bool], why: str) -> None:
    until = time.monotonic() + _PATIENCE
    while not what():
        assert time.monotonic() < until, why
        time.sleep(0.01)


def _subscribed(one: _Daemon, times: int = 1) -> bool:
    return sum(name == "notices.subscribe" for name, _ in one.calls) >= times


def test_each_notice_of_a_kind_there_is_is_told_once_and_from_now() -> None:
    local = _Daemon(last=7)
    told: list[tuple[str, dict[str, Any]]] = []
    noticed = Noticed(
        lambda name, notice: told.append((name, notice)),
        lambda: local,
        lambda name: _Daemon(),
        list,
        every=0.05,
    )
    noticed.start()
    try:
        _until(lambda: _subscribed(local), "the subscription")
        # From now: nothing kept before is asked for.
        assert local.calls[0] == ("notices.subscribe", {})
        local.tells(8)
        local.tells(8)
        local.tells(9, kind="something new")
        local.tells(10, kind="asked", sub="notices-elsewhere")
        local.says({"sub": "notices-1", "notice": {"kind": "done"}})
        local.says({"sub": "notices-1", "message": {}}, method="epic.event")
        local.tells(11, kind="failed")
        _until(lambda: len(told) == 2, "two notices told")
        assert [(name, notice["id"]) for name, notice in told] == [("", 8), ("", 11)]
        assert [notice["kind"] for _, notice in told] == ["done", "failed"]
    finally:
        noticed.close()
    assert ("notices.unsubscribe", {"sub": "notices-1"}) in local.calls
    assert local.closed


def test_a_session_ended_is_reached_again_after_the_last_notice_heard() -> None:
    first, second = _Daemon(last=3), _Daemon(last=99)
    sessions = [first, second]
    told: list[int] = []
    noticed = Noticed(
        lambda name, notice: told.append(notice["id"]),
        lambda: sessions.pop(0) if sessions else _Daemon(),
        lambda name: _Daemon(),
        list,
        every=0.05,
    )
    noticed.start()
    try:
        _until(lambda: _subscribed(first), "the first subscription")
        first.tells(4)
        _until(lambda: told == [4], "the first notice")
        first.ends()
        _until(lambda: _subscribed(second), "the second subscription")
        # What was said while it was away is told first.
        assert second.calls[0] == ("notices.subscribe", {"after": 4})
        assert first.closed
        second.tells(4)
        second.tells(5)
        _until(lambda: told == [4, 5], "the next notice, once")
    finally:
        noticed.close()


def test_a_subscription_fallen_behind_is_taken_up_again_after_the_last() -> None:
    local = _Daemon(last=0)
    told: list[int] = []
    noticed = Noticed(
        lambda name, notice: told.append(notice["id"]),
        lambda: local,
        lambda name: _Daemon(),
        list,
        every=0.05,
    )
    noticed.start()
    try:
        _until(lambda: _subscribed(local), "the subscription")
        local.tells(1)
        local.says({"sub": "notices-1", "gone": "too far behind"})
        _until(lambda: _subscribed(local, 2), "the subscription again")
        assert local.calls[-1] == ("notices.subscribe", {"after": 1})
        local.tells(2)
        _until(lambda: told == [1, 2], "the notice after it")
    finally:
        noticed.close()


def test_every_other_daemon_up_is_followed_by_its_name() -> None:
    local, there = _Daemon(), _Daemon(last=5)
    told: list[tuple[str, int]] = []
    reached: list[str] = []
    noticed = Noticed(
        lambda name, notice: told.append((name, notice["id"])),
        lambda: local,
        lambda name: there if name == "box" else _Daemon(),
        lambda: list(reached),
        every=0.05,
    )
    noticed.start()
    try:
        _until(lambda: _subscribed(local), "this machine's daemon")
        assert not there.calls
        reached.append("box")
        _until(lambda: _subscribed(there), "the other one, once it is up")
        there.tells(6, kind="asked")
        _until(lambda: told == [("box", 6)], "its notice, by its name")
    finally:
        noticed.close()
    assert ("notices.unsubscribe", {"sub": "notices-1"}) in there.calls


def test_a_daemon_not_reached_is_tried_again() -> None:
    local = _Daemon()
    tries: list[int] = []

    def reaches() -> _Daemon:
        tries.append(1)
        if len(tries) < 3:
            raise OSError("not there yet")
        return local

    noticed = Noticed(
        lambda name, notice: None, reaches, lambda name: _Daemon(), list, every=0.02
    )
    noticed.start()
    try:
        _until(lambda: _subscribed(local), "the subscription, once it is reached")
    finally:
        noticed.close()
