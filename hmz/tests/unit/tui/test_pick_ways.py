"""`hmz.tui.pick`: the ways into a CLI, as the form an account is made on drops them."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any
from unittest import mock

import pytest

from hmz.tui import pick
from hmz.tui.dropdown import Value

if TYPE_CHECKING:
    from collections.abc import Generator


def _way(name: str) -> dict[str, Any]:
    return {"name": name, "about": name, "terminal": True, "asks": []}


def _kept(
    names: tuple[str, ...] = ("login", "via-openai", "via-bedrock", "env"),
    wants: str = "",
) -> pick.Kept:
    """What the daemon keeps: the ways into claude, its own then those through the gateway."""
    return pick.Kept(
        {
            "gateway": "LiteLLM",
            "accounts": [],
            "backends": [
                {"cli": "claude", "ways": [_way(one) for one in names], "wants": wants}
            ],
        },
        frozenset({"claude"}),
    )


@pytest.fixture(autouse=True)
def _gateway() -> Generator[None]:
    # A way through the gateway is one called `via-` something, as far as the form is told.
    def upstream(way: str) -> str:
        return way.removeprefix("via-") if way.startswith("via-") else ""

    with (
        mock.patch("hmz.coganchor.backends.upstream", upstream),
        mock.patch("hmz.coganchor.backends.named", return_value=None),
    ):
        yield


def test_the_ways_through_the_gateway_are_dropped_last_under_one_heading() -> None:
    dropped = pick.Signing(_kept(), "claude").dropping("way")

    assert [(one.value, one.group) for one in dropped.values] == [
        ("login", ""),
        ("env", ""),
        ("via-openai", "LiteLLM"),
        ("via-bedrock", "LiteLLM"),
    ]


def test_a_cli_wanting_the_extra_has_the_line_that_adds_it_said_under_the_heading() -> (
    None
):
    held = _kept(("login", "env"), wants="litellm is not installed; run: it")

    dropped = pick.Signing(held, "claude").dropping("way")

    assert dropped.values[-1] == Value(
        "", "litellm is not installed; run: it", group="LiteLLM", inert=True
    )


def test_a_cli_with_no_ways_through_the_gateway_has_no_heading() -> None:
    dropped = pick.Signing(_kept(("login", "env")), "claude").dropping("way")

    assert {one.group for one in dropped.values} == {""}


def test_the_form_offers_the_clis_the_daemon_drives_installed_first() -> None:
    held = pick.Kept(
        {
            "backends": [
                {"cli": "codex", "ways": [_way("login")]},
                {"cli": "claude", "ways": [_way("login")]},
            ]
        },
        frozenset({"claude"}),
    )

    assert list(pick.Signing(held).choices("cli")) == ["claude", "codex"]
