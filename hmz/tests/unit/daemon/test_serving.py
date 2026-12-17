"""`hmz.daemon.serving`: this machine's daemon as a process of its own."""

from __future__ import annotations

import errno
import signal
from typing import Any
from unittest import mock

import pytest

import hmz.daemon.detaching
import hmz.daemon.routing
import hmz.where
from hmz.daemon.serving import listener, serve


@pytest.fixture(autouse=True)
def signals(monkeypatch: pytest.MonkeyPatch) -> mock.Mock:
    held = mock.Mock()
    monkeypatch.setattr("signal.signal", held)
    return held


@pytest.fixture
def settled(monkeypatch: pytest.MonkeyPatch) -> mock.Mock:
    held = mock.Mock()
    monkeypatch.setattr(hmz.daemon.detaching, "settles", held)
    return held


@pytest.mark.parametrize("spec", ["tcp://127.0.0.1:0", "tcp://[::1]:4100", "p2p"])
def test_a_listener_is_taken_as_it_is_said(spec: str) -> None:
    assert listener(spec) == spec


@pytest.mark.parametrize("spec", ["unix:", "tcp://127.0.0.1:70000", ""])
def test_what_is_not_a_listener_says_so(spec: str) -> None:
    with pytest.raises(ValueError, match="is not a listener"):
        listener(spec)


@pytest.mark.usefixtures("settled")
def test_serve_says_a_daemon_is_already_running(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(
        hmz.daemon.routing,
        "serves",
        mock.Mock(side_effect=BlockingIOError(errno.EAGAIN, "locked")),
    )
    monkeypatch.setattr(hmz.where, "held", mock.Mock(return_value={"pid": 77}))

    assert serve() == 1
    assert capsys.readouterr().err == "hmz: a daemon is already running (pid 77)\n"


@pytest.mark.usefixtures("settled")
def test_serve_says_a_listener_it_cannot_open(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    failed = OSError(errno.EADDRNOTAVAIL, "not here")
    monkeypatch.setattr(hmz.daemon.routing, "serves", mock.Mock(side_effect=failed))

    assert serve(["tcp://192.0.2.1:0"]) == 1
    said = capsys.readouterr()
    assert said.out == ""
    assert said.err == f"hmz: the daemon cannot be reached: {failed}\n"


def test_serve_hands_its_listeners_to_its_connector_and_ends_with_it(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    settled: mock.Mock,
) -> None:
    def serves(**said: Any) -> bool:
        # The environment every host takes is settled before the daemon serves.
        settled.assert_called_once_with()
        assert said == {"connector": ["tcp://127.0.0.1:0"]}
        # Its network connector ended by itself.
        return True

    monkeypatch.setattr(hmz.daemon.routing, "serves", serves)

    assert serve(["tcp://127.0.0.1:0"]) == 1
    said = capsys.readouterr()
    assert said.err == "hmz: the network connector ended; so did the daemon\n"


@pytest.mark.usefixtures("settled")
def test_serve_stopped_by_sigterm_exits_0_and_ignores_sighup(
    monkeypatch: pytest.MonkeyPatch, signals: mock.Mock
) -> None:
    monkeypatch.setattr(
        hmz.daemon.routing, "serves", mock.Mock(side_effect=KeyboardInterrupt)
    )

    assert serve() == 0
    signals.assert_any_call(signal.SIGHUP, signal.SIG_IGN)
    (term,) = [one for one in signals.call_args_list if one.args[0] == signal.SIGTERM]
    with pytest.raises(KeyboardInterrupt):
        term.args[1](signal.SIGTERM, None)
