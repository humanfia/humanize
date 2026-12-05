"""`hmz.daemon.listening`: listener specs, and listeners open only while a secret exists."""

from __future__ import annotations

import threading
from types import SimpleNamespace
from typing import Any
from unittest import mock

import pytest

from hmz.coganchor import settings
from hmz.daemon import listening
from hmz.daemon.listening import NO_P2P, NO_SECRET, Listener, spec


@pytest.mark.parametrize(
    ("text", "read"),
    [
        ("tcp://0.0.0.0:0", ("0.0.0.0", 0)),  # noqa: S104 -- a spec, not a bind
        ("tcp://[::1]:8080", ("::1", 8080)),
        ("tcp://box.example:41817", ("box.example", 41817)),
        ("p2p", ("", 0)),
    ],
)
def test_a_listener_spec_is_a_tcp_address_and_port_or_p2p(
    text: str, read: tuple[str, int]
) -> None:
    assert spec(text) == read


@pytest.mark.parametrize(
    "text",
    [
        "unix:",
        "ssh://box",
        "ws://127.0.0.1:8080",
        "relay:wss://relay.example/x",
        "webrtc:ws://relay.example",
        "easytier:home",
        "tcp://h",
        "tcp://h:70000",
        "tcp://h:1/x",
        "p2p:x",
        "",
    ],
)
def test_anything_else_is_no_listener(text: str) -> None:
    with pytest.raises(ValueError, match=f"^{text} is not a listener.$"):
        spec(text)


def _store(*names: str) -> mock.Mock:
    """The daemon's secrets, stood in: these names, each of the one secret `s`."""
    store = mock.Mock()
    store.list.return_value = [{"name": one} for one in names]
    store.all.return_value = dict.fromkeys(names, "s")
    return store


def _nobody(*_: object) -> Any:
    raise AssertionError("no client joins a listener that never opened")


def test_a_listener_waits_for_a_secret_and_says_so() -> None:
    one = Listener("tcp://127.0.0.1:0", _nobody, _nobody, _store())
    try:
        assert one.settled(10)
        assert (one.route, one.state) == ("", NO_SECRET)
    finally:
        one.close()


def test_a_listener_closed_is_settled() -> None:
    one = Listener("tcp://127.0.0.1:0", _nobody, _nobody, _store())
    one.close()
    assert one.settled(0)


class _Serving:
    """What `hmz.p2p.serve` answers: closed once the listener lets go."""

    def __init__(self) -> None:
        self.closed = threading.Event()

    def close(self) -> None:
        self.closed.set()


@pytest.fixture
def p2p(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """`hmz.p2p`, `hmz.trust.secrets` and `hmz.trust.psk`, stood in."""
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
    psk = SimpleNamespace(answer=mock.Mock())
    monkeypatch.setattr(listening, "p2p", stood)
    monkeypatch.setattr(listening, "psk", psk)
    stood.store = store
    ice = [{"urls": "turn:turn.example", "username": "u", "credential": "c"}]
    monkeypatch.setattr(settings, "read", lambda: {"ice_servers": ice})
    stood.psk = psk
    stood.ice = ice
    return stood


def test_p2p_needs_its_extra(p2p: SimpleNamespace) -> None:
    p2p.available = lambda: False
    one = Listener("p2p", _nobody, _nobody, p2p.store)
    try:
        assert one.settled(10)
        assert (one.route, one.state) == ("", NO_P2P)
        assert p2p.served == []
    finally:
        one.close()


def test_p2p_serves_every_secret_and_admits_a_client_under_its_name(
    p2p: SimpleNamespace,
) -> None:
    admitted: list[tuple[object, str]] = []
    joined = threading.Event()

    def admit(pipe: object, device: str) -> Any:
        admitted.append((pipe, device))
        joined.set()

    opened: list[str] = []
    p2p.psk.answer.return_value = SimpleNamespace(device="laptop")
    one = Listener("p2p", admit, opened.append, p2p.store)
    try:
        assert one.settled(10)
        assert (one.route, one.state, opened) == ("p2p", "", ["p2p"])
        (given,) = p2p.served
        assert given["ice"] == p2p.ice
        # Every secret itself, which p2p derives each room and seed from.
        assert list(given["secrets"]()) == ["s"]

        given["accept"]("pipe")

        assert joined.wait(10)
        assert admitted == [(p2p.psk.answer.return_value, "laptop")]
        assert p2p.psk.answer.call_args.args[0] == "pipe"
        # Written down as used once its handshake was accepted, never before.
        p2p.store.used.assert_called_once_with("laptop")
    finally:
        one.close()
    assert p2p.servings[0].closed.wait(10)


def test_a_client_refused_is_let_go_unadmitted(p2p: SimpleNamespace) -> None:
    pipe = mock.Mock()
    p2p.psk.answer.side_effect = ConnectionError("laptop did not accept this secret.")
    one = Listener("p2p", _nobody, mock.Mock(), p2p.store)
    try:
        assert one.settled(10)
        p2p.served[0]["accept"](pipe)
        for _ in range(1000):
            if pipe.close.called:
                break
            threading.Event().wait(0.01)
        pipe.close.assert_called_once_with()
    finally:
        one.close()


def test_a_listener_closes_once_no_secret_is_left_and_opens_again_on_one(
    p2p: SimpleNamespace,
) -> None:
    one = Listener("p2p", _nobody, mock.Mock(), p2p.store)
    try:
        assert one.settled(10)
        assert one.route == "p2p"

        one.secrets(present=False)

        assert p2p.servings[0].closed.wait(10)
        assert one.settled(10)
        assert (one.route, one.state) == ("", NO_SECRET)

        one.secrets(present=True)

        assert one.settled(10)
        assert (one.route, one.state) == ("p2p", "")
        assert len(p2p.served) == 2
    finally:
        one.close()
