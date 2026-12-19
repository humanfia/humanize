"""`hmz.connector_p2p`: standalone WebRTC + 5-medium signaling + TLS 1.3 PSK connector."""

from __future__ import annotations

import threading
import time
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any
from unittest import mock

import pytest

import hmz.connector_p2p
from hmz import settings
from hmz.connector_p2p import NO_P2P, UNKEYED, P2pConnector, main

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


class _Serving:
    def __init__(self) -> None:
        self.closed = threading.Event()

    def close(self) -> None:
        self.closed.set()


@pytest.fixture
def p2p(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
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
    monkeypatch.setattr(hmz.connector_p2p, "p2p", stood)
    stood.store = store
    ice = [{"urls": "turn:turn.example", "username": "u", "credential": "c"}]
    monkeypatch.setattr(settings, "read", lambda: {"ice_servers": ice})
    stood.ice = ice
    return stood


def test_help_exits_0(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--help"]) == 0
    assert "hmz connector p2p" in capsys.readouterr().out


def test_extra_arguments_exit_2() -> None:
    assert main(["unexpected"]) == 2


def test_missing_p2p_extra_exits_1(
    p2p: SimpleNamespace, capsys: pytest.CaptureFixture[str]
) -> None:
    p2p.available = lambda: False
    assert main([]) == 1
    assert NO_P2P in capsys.readouterr().err


def test_p2p_needs_its_extra(p2p: SimpleNamespace) -> None:
    p2p.available = lambda: False
    one = P2pConnector(secrets=p2p.store, opened=lambda _: None, present=True)
    try:
        assert _until(lambda: one.state == NO_P2P)
        assert p2p.served == []
    finally:
        one.close()


def test_p2p_serves_every_secret_and_reloads_ice_servers(
    p2p: SimpleNamespace,
) -> None:
    opened: list[str] = []
    one = P2pConnector(secrets=p2p.store, opened=opened.append, present=True)
    try:
        assert _until(lambda: opened == ["p2p"])
        (given,) = p2p.served
        assert given["ice"] == p2p.ice
        assert list(given["secrets"]()) == ["s"]

        new_ice = [{"urls": "stun:stun.example:3478"}]
        one.reload_ice(new_ice)
        assert p2p.servings[0].closed.wait(10)
        assert _until(lambda: len(p2p.served) == 2)
        assert p2p.served[1]["ice"] == new_ice
    finally:
        one.close()
    assert p2p.servings[1].closed.wait(10)


def test_p2p_closes_when_no_secret_remains_and_reopens_on_new_secret(
    p2p: SimpleNamespace,
) -> None:
    opened: list[str] = []
    one = P2pConnector(secrets=p2p.store, opened=opened.append, present=True)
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
