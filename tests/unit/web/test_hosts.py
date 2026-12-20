"""Validation of `--host` and `--allow-host` values for `hmz web`."""

from __future__ import annotations

import pytest

from hmz.web import is_allowed_host, is_host, is_loopback_host


@pytest.mark.parametrize(
    ("addr", "loopback"),
    [
        ("127.0.0.1", True),
        ("127.0.0.2", True),
        ("::1", True),
        ("localhost", True),
        ("LOCALHOST", True),
        ("0.0.0.0", False),  # noqa: S104
        ("::", False),
        ("192.168.1.10", False),
        ("100.64.0.1", False),
        ("2001:db8::1", False),
    ],
)
def test_valid_listen_hosts_and_loopback_classification(
    addr: str, loopback: bool
) -> None:
    assert is_host(addr)
    assert is_loopback_host(addr) is loopback


def test_empty_host_is_loopback_default_but_not_explicit_host() -> None:
    assert not is_host("")
    assert is_loopback_host("")


@pytest.mark.parametrize(
    "bad",
    [
        "",
        " ",
        "127.0.0.1 ",
        " 127.0.0.1",
        "127.0.0.1:8080",
        "[::1]",
        "http://127.0.0.1",
        "hmz.example.com",
        "999.999.999.999",
        "not a host",
    ],
)
def test_invalid_listen_hosts_are_rejected(bad: str) -> None:
    assert not is_host(bad)


@pytest.mark.parametrize(
    "entry",
    [
        "hmz.example.com",
        "HMZ.Example.COM",
        "hmz.example.com:8443",
        "localhost",
        "localhost:8080",
        "127.0.0.1",
        "127.0.0.1:8080",
        "192.168.1.10:443",
        "[::1]",
        "[::1]:8080",
        "[2001:db8::1]:8443",
        "a-b.c-d.example",
    ],
)
def test_valid_allow_host_entries_are_accepted(entry: str) -> None:
    assert is_allowed_host(entry)


@pytest.mark.parametrize(
    "bad",
    [
        "",
        " ",
        "hmz.example.com ",
        "https://hmz.example.com",
        "http://hmz.example.com:8080",
        "hmz.example.com/path",
        "hmz.example.com?a=1",
        "hmz.example.com#frag",
        "user@hmz.example.com",
        "hmz.example.com:",
        "hmz.example.com:0",
        "hmz.example.com:65536",
        "hmz.example.com:abc",
        "::1",
        "2001:db8::1",
        "[::1]:",
        "[not-ipv6]",
        ".example.com",
        "example.com.",
        "evil..example",
        "-bad.example",
        "bad-.example",
        "bad_host.example",
    ],
)
def test_invalid_allow_host_entries_are_rejected(bad: str) -> None:
    assert not is_allowed_host(bad)
