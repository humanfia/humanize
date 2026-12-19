"""`hmz.tui.pick`: the ways into a CLI, as the form an account is made on drops them."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any
from unittest import mock

import pytest

from hmz.tui.pick import accounts

if TYPE_CHECKING:
    from collections.abc import Generator


def _way(name: str) -> dict[str, Any]:
    return {"name": name, "about": name, "terminal": True, "asks": []}


def _kept(names: tuple[str, ...] = ("login", "key", "env")) -> accounts.Kept:
    """What the daemon keeps: the ways into claude, in the order it offers them."""
    return accounts.Kept(
        {
            "accounts": [],
            "backends": [{"cli": "claude", "ways": [_way(one) for one in names]}],
        },
        frozenset({"claude"}),
    )


@pytest.fixture(autouse=True)
def _unnamed() -> Generator[None]:
    with mock.patch("hmz.tui.pick.accounts._rpc", return_value={"serves": []}):
        yield


def test_the_ways_are_dropped_in_the_order_the_daemon_offers_them_under_no_heading() -> (
    None
):
    dropped = accounts.Signing(_kept(), "claude").dropping("way")

    assert [(one.value, one.group) for one in dropped.values] == [
        ("login", ""),
        ("key", ""),
        ("env", ""),
    ]


def test_the_form_offers_the_clis_the_daemon_drives_installed_first() -> None:
    held = accounts.Kept(
        {
            "backends": [
                {"cli": "codex", "ways": [_way("login")]},
                {"cli": "claude", "ways": [_way("login")]},
            ]
        },
        frozenset({"claude"}),
    )

    assert list(accounts.Signing(held).choices("cli")) == ["claude", "codex"]
