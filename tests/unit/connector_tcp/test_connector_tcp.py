"""`hmz.connector_tcp`: standalone TCP + TLS 1.3 PSK connector."""

from __future__ import annotations

import logging
import threading
import time
from typing import TYPE_CHECKING, Any
from unittest import mock

import pytest

import hmz.connector_tcp
from hmz.connector_tcp import UNKEYED, TcpConnector, main

if TYPE_CHECKING:
    from collections.abc import Callable


def _store(*names: str) -> mock.Mock:
    store = mock.Mock()
    store.list.return_value = [{"name": n, "created": "", "used": None} for n in names]
    store.all.return_value = dict.fromkeys(names, "s")
    return store


def _until(what: Callable[[], object]) -> bool:
    deadline = time.monotonic() + 10
    while not what():
        if time.monotonic() > deadline:
            return False
        time.sleep(0.01)
    return True


def test_help_exits_0(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--help"]) == 0
    assert "hmz connector tcp" in capsys.readouterr().out


@pytest.mark.parametrize(
    "argv",
    [
        [],
        ["tcp://127.0.0.1:7443"],
        ["127.0.0.1:70000"],
        ["not-an-address"],
    ],
)
def test_invalid_or_missing_address_exits_2(argv: list[str]) -> None:
    assert main(argv) == 2


def test_waits_for_a_secret_and_says_so() -> None:
    one = TcpConnector(
        "127.0.0.1",
        0,
        secrets=_store(),
        opened=lambda _: None,
        present=False,
    )
    try:
        assert _until(lambda: one.state == UNKEYED)
    finally:
        one.close()


class _FakeListener:
    """In-memory stand-in for `TcpListener` (no real sockets opened)."""

    def __init__(self, host: str, port: int) -> None:
        self.route = f"tcp://{host}:{port or 7443}"
        self.closed = threading.Event()
        self.accepted: list[Any] = []
        self._gate = threading.Event()

    def accept(self) -> Any:
        self._gate.wait()
        if self.closed.is_set():
            raise OSError("closed")
        return self.accepted.pop(0)

    def close(self) -> None:
        self.closed.set()
        self._gate.set()


def test_opens_when_secret_appears_and_closes_when_none_remain(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    listeners: list[_FakeListener] = []

    def make(host: str, port: int) -> _FakeListener:
        inst = _FakeListener(host, port)
        listeners.append(inst)
        return inst

    monkeypatch.setattr(hmz.connector_tcp, "TcpListener", make)
    opened: list[str] = []
    one = TcpConnector(
        "127.0.0.1",
        0,
        secrets=_store("laptop"),
        opened=opened.append,
        present=True,
    )
    try:
        assert _until(lambda: opened == ["tcp://127.0.0.1:7443"])
        assert len(listeners) == 1
        assert not listeners[0].closed.is_set()

        one.secrets(present=False)
        assert listeners[0].closed.wait(10)
        assert _until(lambda: one.state == UNKEYED)

        one.secrets(present=True)
        assert _until(lambda: len(opened) == 2)
        assert len(listeners) == 2
        assert one.state == ""
    finally:
        one.close()
    assert listeners[1].closed.wait(10)


class _Stuck(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.writing = threading.Event()
        self.free = threading.Event()

    def emit(self, record: logging.LogRecord) -> None:
        del record
        self.writing.set()
        self.free.wait(30)


def test_secrets_notification_does_not_block_on_stuck_log(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(hmz.connector_tcp, "TcpListener", _FakeListener)
    stuck = _Stuck()
    log = logging.getLogger(hmz.connector_tcp.__name__)
    level = log.level
    log.setLevel(logging.INFO)
    log.addHandler(stuck)
    one = TcpConnector(
        "127.0.0.1",
        0,
        secrets=_store(),
        opened=lambda _: None,
        present=False,
    )
    try:
        assert stuck.writing.wait(10)
        telling = threading.Thread(target=one.secrets, kwargs={"present": True})
        telling.start()
        telling.join(5)
        assert not telling.is_alive()
    finally:
        one.close()
        stuck.free.set()
        log.removeHandler(stuck)
        log.setLevel(level)
