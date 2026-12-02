"""This machine's EasyTier networks from the terminal: the EasyTier… button of the daemons page.

Written to the daemon of the test's own, as the page writes them, and read back over its
`easytier.list`: what the page and `hmz easytier` see.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from hmz.coganchor import easytier as tier
from hmz.daemon import where
from hmz.daemon.link import dialed
from hmz.tui import Humanize
from hmz.tui.pick import EasyTiering, EasyTierRemoves, EasyTiers
from hmz.tui.settings import Adjusts
from tests.integration.doubles_easytier import kuma
from tests.integration.doubles_tui import (
    SIZE,
    on,
    onto,
    opened,
    picks,
    screen,
    shows,
    stand_in,
    typed,
)

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.usefixtures("daemon", "asking")

_SECRET = "an easytier secret of many bytes"


def _networks() -> list[dict[str, object]]:
    """What this machine's daemon answers `easytier.list` with."""
    peer, _ = dialed(where.at(), kind="tui")
    try:
        return peer.call("easytier.list", {}, timeout=30)["networks"]
    finally:
        peer.close()


async def test_a_network_is_set_listed_and_removed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    stand_in(tmp_path, monkeypatch)
    shared = tier.KNOWN[0].url
    with kuma({"publicGroupList": []}, {}, monkeypatch):
        async with Humanize().run_test(size=SIZE) as pilot:
            await opened(pilot)
            await typed(pilot, "/settings daemons")
            await on(pilot, Adjusts)

            await pilot.click("#act-easytier")
            await on(pilot, EasyTiers)
            await shows(pilot, "No EasyTier network yet.")
            await pilot.click("#act-add")
            await on(pilot, EasyTiering)
            await pilot.press(*"lab", "enter", *_SECRET, "enter")
            await shows(pilot, shared)
            assert _SECRET not in screen(pilot.app)
            await picks(pilot, f"node:{shared}", "on")
            await pilot.click("#act-done")
            await on(pilot, Adjusts)
            await shows(pilot, "lab saved")

            assert _networks() == [{"name": "lab", "nodes": [shared], "secret": True}]

            await pilot.click("#act-easytier")
            await on(pilot, EasyTiers)
            await shows(pilot, "lab", shared, "secret written")
            await onto(pilot, "lab")
            await pilot.press("enter")
            await on(pilot, EasyTiering)
            await pilot.click("#act-remove")
            await on(pilot, EasyTierRemoves)
            await shows(pilot, "Remove lab?")
            await pilot.press("enter")
            await on(pilot, Adjusts)
            await shows(pilot, "lab removed")

    assert _networks() == []
