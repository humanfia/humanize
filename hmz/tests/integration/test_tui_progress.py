"""How far along a running call says it is, beside its name on the monitor."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

import pytest

from hmz.runtime.settings import Settings
from hmz.tui import Humanize
from hmz.tui.monitoring.screen import Monitoring
from tests.integration.doubles_daemon import PROGRESS, WAITS, written
from tests.integration.doubles_tui import (
    SIZE,
    on,
    opened,
    screen,
    shows,
    stand_in,
    typed,
    until,
)

if TYPE_CHECKING:
    from pathlib import Path

#: Every epic here is held by a daemon of the test's own, in this process.
pytestmark = pytest.mark.usefixtures("daemon")


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, asking: None) -> Path:
    """The stand-in `claude` on `PATH`, and the two flows of these tests written and set up.

    `measures` says how far along it is; `waits` says nothing of it. Each is set up with a
    budget, which no flow may be run without.
    """
    del asking
    workspace = stand_in(tmp_path, monkeypatch)
    written(workspace, "measures", PROGRESS)
    written(workspace, "waits", WAITS)
    settings = Settings(workspace)
    settings.remember(str(workspace / "measures"), {}, budget={"cost": 1.0})
    settings.remember(str(workspace / "waits"), {}, budget={"cost": 1.0})
    return workspace


async def test_the_monitor_shows_how_far_along_the_call_says_it_is_beside_its_name(
    workspace: Path,
) -> None:
    async with Humanize().run_test(size=SIZE) as pilot:
        await opened(pilot)
        await typed(pilot, f"/flow {workspace / 'measures'} measuring")
        await pilot.press("left")
        await on(pilot, Monitoring)

        drawn = await shows(pilot, "measures 7/10")

        assert re.search(r"measures 7/10\s+\d+s", drawn)


async def test_a_call_that_says_nothing_of_its_progress_has_nothing_beside_its_name(
    workspace: Path,
) -> None:
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await opened(pilot)
        await typed(pilot, f"/flow {workspace / 'waits'} forever")
        await pilot.press("left")
        await on(pilot, Monitoring)

        await until(
            pilot,
            lambda: re.search(r"waits +.*\d+s", screen(app)) is not None,
            "the call's row",
        )
        drawn = screen(app)

        # The row is as it always was: the call's name, and how long it has been going.
        assert re.search(r"waits +\d+s", drawn), drawn
        assert not re.search(r"waits +[\d./]+ +\d+s", drawn), drawn
