"""Routes are read by their grammar, and written back as read."""

import pytest

from hmz.daemon._internal.reach import KINDS, TRUSTED, Route
from hmz.daemon._internal.reach.routes import listener


@pytest.mark.parametrize(
    ("text", "route"),
    [
        ("unix:", Route("unix")),
        ("unix:/run/a%20b/daemon.sock", Route("unix", path="/run/a b/daemon.sock")),
        ("ssh://box", Route("ssh", host="box")),
        (
            (
                "ssh://me@box.example:2222?identity=~%2F.ssh%2Fid&jump=j%40hop"
                "&option=ServerAliveInterval=5"
            ),
            Route(
                "ssh",
                host="box.example",
                port=2222,
                user="me",
                options=(
                    ("IdentityFile", "~/.ssh/id"),
                    ("ProxyJump", "j@hop"),
                    ("ServerAliveInterval", "5"),
                ),
            ),
        ),
        ("ssh://[::1]:22", Route("ssh", host="::1", port=22)),
        ("wsl", Route("wsl")),
        ("wsl:Ubuntu-22.04", Route("wsl", name="Ubuntu-22.04")),
        ("tcp://10.0.0.2:7000", Route("tcp", host="10.0.0.2", port=7000)),
        ("tcp://box:65535", Route("tcp", host="box", port=65535)),
        ("tcp://[fe80::1]:7000", Route("tcp", host="fe80::1", port=7000)),
        ("p2p", Route("p2p")),
    ],
)
def test_a_route_is_read_into_its_parts_and_written_back_as_it_was(
    text: str, route: Route
) -> None:
    assert Route.parse(text) == route
    assert str(route) == text
    assert route.kind in KINDS


@pytest.mark.parametrize(
    "text",
    [
        "",
        "unix",
        "unix:relative/path",
        "ssh://box?",
        "ssh://box?port=22",
        "ssh://box?identity=~/.ssh/id",  # a slash is percent-encoded in a parameter
        "ssh://box?option=NoEquals",
        "ssh://box?option=1Bad=x",
        "ssh://box?option=Quoted=%22x%22",
        "ssh://box?identity=%0A",
        "ssh://a@b@c",
        "wsl:",
        "wsl:a/b",
        "tcp://box",
        "tcp://box:port",
        "tcp://[not-an-address]:1",
        "tcp://[fe80::1%25eth0]:1",
        "p2p:",
        "p2p://box",
        "unix:/%ff",
        # What there is no longer.
        "stdio:local",
        "stdio:ssh://box",
        "stdio:wsl",
        "ws://box:80/hmz",
        "wss://box",
        "easytier:home",
        "relay:wss://relay.example/r",
        "webrtc:ws://relay:8080",
        # A port from 1 to 65535, and a host that is not empty.
        "tcp://box:",
        "tcp://box:0",
        "tcp://box:65536",
        "tcp://:1",
        "ssh://",
        "ssh://box:",
        "ssh://me@:22",
    ],
)
def test_text_the_grammar_does_not_match_is_not_a_route(text: str) -> None:
    with pytest.raises(ValueError, match=r"is not a route\.$") as refused:
        Route.parse(text)
    assert str(refused.value) == f"{text} is not a route."


def test_unix_ssh_and_wsl_are_trusted_and_tcp_and_p2p_are_not() -> None:
    assert {"unix", "ssh", "wsl"} == TRUSTED
    assert {"unix", "tcp", "ssh", "wsl", "p2p"} == KINDS
    for kind in KINDS:
        assert Route(kind).trusted == (kind in TRUSTED)


def test_an_option_naming_an_identity_or_a_jump_is_written_as_that_parameter() -> None:
    route = Route.parse("ssh://box?option=IdentityFile=k&option=ProxyJump=j")
    assert route.options == (("IdentityFile", "k"), ("ProxyJump", "j"))
    assert str(route) == "ssh://box?identity=k&jump=j"
    assert Route.parse(str(route)) == route


def test_a_name_holding_a_colon_is_written_encoded_not_as_an_ip_literal() -> None:
    route = Route.parse("tcp://a%3Ab:1")
    assert route.host == "a:b"
    assert str(route) == "tcp://a%3Ab:1"
    assert Route.parse(str(route)) == route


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
    assert listener(text) == read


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
        # Digits of another script, which the settings schema's `[0-9]` does not take.
        "tcp://h:\u0664\u0661",
        "tcp://h:1/x",
        "p2p:x",
        "",
    ],
)
def test_anything_else_is_no_listener(text: str) -> None:
    with pytest.raises(ValueError, match=f"^{text} is not a listener.$"):
        listener(text)
