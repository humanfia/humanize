"""The host's and the bridge's own words: the target the host spells, the bridge's usage."""

from __future__ import annotations

import sys
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

import pytest

from hmz.envbackends import bridge, host


def test_the_bridge_target_names_this_interpreter_the_package_and_the_machine() -> None:
    target = host.bridge(Path("/pkgs/my box"), "/site", "gpu", "box&1")

    said = urlsplit(target)
    words = [value for key, value in parse_qsl(said.query) if key == "argv"]

    assert said.scheme == "exec"
    assert said.netloc.startswith(f"{host.BRIDGED}-")
    assert words == [
        sys.executable,
        "-m",
        "hmz.envbackends.bridge",
        "--site",
        "/site",
        "/pkgs/my box",
        "gpu",
        "box&1",
        "--",
    ]


def test_a_machine_of_no_runtime_is_bridged_under_a_dash() -> None:
    words = [
        value
        for key, value in parse_qsl(
            urlsplit(host.bridge(Path("/p"), "", "", "h")).query
        )
        if key == "argv"
    ]

    assert words[3:] == ["/p", "-", "h", "--"]


def test_the_bridges_of_two_machines_are_two_targets() -> None:
    one = host.bridge(Path("/p"), "", "r", "a")
    other = host.bridge(Path("/p"), "", "r", "b")

    assert urlsplit(one).netloc != urlsplit(other).netloc


@pytest.mark.parametrize(
    "argv",
    [
        [],
        ["/p", "r", "h"],
        ["/p", "r", "h", "--"],
        ["/p", "r", "h", "x", "true"],
        ["--site"],
    ],
)
def test_a_bridge_told_too_little_says_how_and_fails(
    argv: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    assert bridge.main(argv) == bridge.FAILED
    assert "usage:" in capsys.readouterr().err


def test_every_method_the_host_serves_is_named() -> None:
    assert set(host.METHODS) == {
        "describe",
        "config-schema",
        "config-validate",
        "open",
        "close",
        "check",
        "sweep",
        "discover",
        "address",
    }
