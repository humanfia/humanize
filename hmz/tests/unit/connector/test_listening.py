"""`hmz.connector.listening`: listeners open only while a secret exists."""

from __future__ import annotations

import logging
import threading
import time
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any
from unittest import mock

import pytest

from hmz import settings
from hmz.connector import listening
from hmz.connector.listening import NO_P2P, UNKEYED, Listener

if TYPE_CHECKING:
    from collections.abc import Callable


def _store(*names: str) -> mock.Mock:
    """The daemon's secrets, stood in: these names, each of the one secret `s`."""
    store = mock.Mock()
    store.all.return_value = dict.fromkeys(names, "s")
    return store


def _nobody(*_: object) -> Any:
    raise AssertionError("no client joins a listener that never opened")


def _until(what: Callable[[], object]) -> bool:
    """Whether `what` came true within 10 seconds."""
    deadline = time.monotonic() + 10
    while not what():
        if time.monotonic() > deadline:
            return False
        time.sleep(0.01)
    return True


def test_a_listener_waits_for_a_secret_and_says_so() -> None:
    one = Listener("tcp://127.0.0.1:0", _nobody, _nobody, _store(), present=False)
    try:
        assert _until(lambda: one.state == UNKEYED)
    finally:
        one.close()


class _Stuck(logging.Handler):
    """A log nothing is written to until it is let go: a full pipe of standard error."""

    def __init__(self) -> None:
        super().__init__()
        self.writing = threading.Event()
        self.free = threading.Event()

    def emit(self, record: logging.LogRecord) -> None:
        del record
        self.writing.set()
        self.free.wait(30)


def test_a_listener_is_told_of_a_secret_while_its_state_is_being_logged() -> None:
    stuck = _Stuck()
    log = logging.getLogger(listening.__name__)
    level = log.level
    log.setLevel(logging.INFO)
    log.addHandler(stuck)
    one = Listener(
        "tcp://127.0.0.1:0", mock.Mock(), mock.Mock(), _store(), present=False
    )
    try:
        # Writing down that it waits for a secret, which the log does not take.
        assert stuck.writing.wait(10)
        telling = threading.Thread(target=one.secrets, kwargs={"present": True})
        telling.start()
        telling.join(5)
        assert not telling.is_alive()
    finally:
        # Closed before its log is let go: it never opens.
        one.close()
        stuck.free.set()
        log.removeHandler(stuck)
        log.setLevel(level)


class _Serving:
    """What `hmz.p2p.serve` answers: closed once the listener lets go."""

    def __init__(self) -> None:
        self.closed = threading.Event()

    def close(self) -> None:
        self.closed.set()


@pytest.fixture
def p2p(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """`hmz.p2p` and `hmz.trust.secrets`, stood in."""
    served: list[dict[str, Any]] = []
    servings: list[_Serving] = []

    def serve(**given: Any) -> _Serving:
        served.append(given)
        servings.append(_Serving())
        return servings[-1]

    stood = SimpleNamespace(
        available=lambda: True, serve=serve, served=served, servings=servings
    )
    store = _store("laptop")
    monkeypatch.setattr(listening, "p2p", stood)
    stood.store = store
    ice = [{"urls": "turn:turn.example", "username": "u", "credential": "c"}]
    monkeypatch.setattr(settings, "read", lambda: {"ice_servers": ice})
    stood.ice = ice
    return stood


def test_p2p_needs_its_extra(p2p: SimpleNamespace) -> None:
    p2p.available = lambda: False
    one = Listener("p2p", _nobody, _nobody, p2p.store, present=True)
    try:
        assert _until(lambda: one.state == NO_P2P)
        assert p2p.served == []
    finally:
        one.close()


def test_p2p_serves_every_secret_and_hands_each_client_to_the_daemon_to_secure(
    p2p: SimpleNamespace,
) -> None:
    admitted: list[tuple[object, str]] = []

    def admit(pipe: object, carrier: str) -> None:
        admitted.append((pipe, carrier))

    opened: list[str] = []
    one = Listener("p2p", admit, opened.append, p2p.store, present=True)
    try:
        assert _until(lambda: opened == ["p2p"])
        (given,) = p2p.served
        assert given["ice"] == p2p.ice
        # Every secret itself, which p2p derives each room and seed from.
        assert list(given["secrets"]()) == ["s"]

        given["accept"]("pipe")

        # As it came: the daemon completes its TLS itself.
        assert admitted == [("pipe", "p2p")]
    finally:
        one.close()
    assert p2p.servings[0].closed.wait(10)


def test_p2p_opens_again_on_a_secret_made_as_the_last_one_goes(
    p2p: SimpleNamespace,
) -> None:
    opened: list[str] = []
    one = Listener("p2p", _nobody, opened.append, p2p.store, present=True)
    try:
        assert _until(lambda: opened == ["p2p"])

        # At once, as a revoke and a generate told one after the other.
        one.secrets(present=False)
        one.secrets(present=True)

        assert p2p.servings[0].closed.wait(10)
        assert _until(lambda: opened == ["p2p", "p2p"])
        assert len(p2p.served) == 2
        assert not p2p.servings[1].closed.is_set()
        assert one.state == ""
    finally:
        one.close()


def test_a_listener_closes_once_no_secret_is_left_and_opens_again_on_one(
    p2p: SimpleNamespace,
) -> None:
    opened: list[str] = []
    one = Listener("p2p", _nobody, opened.append, p2p.store, present=True)
    try:
        assert _until(lambda: opened == ["p2p"])

        one.secrets(present=False)

        assert p2p.servings[0].closed.wait(10)
        assert _until(lambda: one.state == UNKEYED)

        one.secrets(present=True)

        assert _until(lambda: opened == ["p2p", "p2p"])
        assert one.state == ""
        assert len(p2p.served) == 2
    finally:
        one.close()
