"""The bridge's own words: the `exec://` target it is spelled as, and its usage."""

from __future__ import annotations

import sys
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

import pytest

from hmz.envdrivers import bridge


def test_the_bridge_target_names_this_interpreter_the_package_and_the_machine() -> None:
    target = bridge.target(Path("/pkgs/my box"), "/site", "gpu", "box&1")

    said = urlsplit(target)
    words = [value for key, value in parse_qsl(said.query) if key == "argv"]

    assert said.scheme == "exec"
    assert said.netloc.startswith(f"{bridge.BRIDGED}-")
    assert words == [
        sys.executable,
        "-EPm",
        "hmz.envdrivers.bridge",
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
            urlsplit(bridge.target(Path("/p"), "", "", "h")).query
        )
        if key == "argv"
    ]

    assert words[3:] == ["/p", "-", "h", "--"]


def test_the_bridges_of_two_machines_are_two_targets() -> None:
    one = bridge.target(Path("/p"), "", "r", "a")
    other = bridge.target(Path("/p"), "", "r", "b")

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
