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

#: Reports a total no number holds, which the daemon sends as the text `Infinity`, and runs
#: until the file `go` beside it is there.
UNBOUNDED = """
import asyncio
from pathlib import Path

from hmz.flows import AgentCollection, EnvCollection, FlowParams, LocalEnv, flow


class Envs(EnvCollection):
    workspace: LocalEnv


@flow(agents=AgentCollection, envs=Envs, params=FlowParams, name="unbounded")
async def unbounded(task, *, agents, envs, params, ctx):
    ctx.progress(7, float("inf"))
    while not Path("go").exists():
        await asyncio.sleep(0.02)
"""


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, asking: None) -> Path:
    """The stand-in `claude` on `PATH`, and the flows of these tests written and set up.

    `measures` and `unbounded` say how far along they are; `waits` says nothing of it. Each is
    set up with a budget, which no flow may be run without.
    """
    del asking
    workspace = stand_in(tmp_path, monkeypatch)
    written(workspace, "measures", PROGRESS)
    written(workspace, "unbounded", UNBOUNDED)
    written(workspace, "waits", WAITS)
    settings = Settings(workspace)
    for name in ("measures", "unbounded", "waits"):
        settings.remember(str(workspace / name), {}, budget={"cost": 1.0})
    return workspace


@pytest.mark.parametrize(
    ("name", "said"),
    [("measures", "measures 7/10"), ("unbounded", "unbounded 7/Infinity")],
)
async def test_the_monitor_shows_how_far_along_the_call_says_it_is_beside_its_name(
    workspace: Path, name: str, said: str
) -> None:
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await opened(pilot)
        await typed(pilot, f"/flow {workspace / name} measuring")
        # The flow starts behind the line typed: wait until the monitor can be opened.
        await until(pilot, lambda: bool(app.check_action("monitor", ())), "the flow")
        await pilot.press("left")
        await on(pilot, Monitoring)

        drawn = await shows(pilot, said)

        assert re.search(rf"{re.escape(said)}\s+\d+s", drawn)


async def test_a_call_that_says_nothing_of_its_progress_has_nothing_beside_its_name(
    workspace: Path,
) -> None:
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await opened(pilot)
        await typed(pilot, f"/flow {workspace / 'waits'} forever")
        await until(pilot, lambda: bool(app.check_action("monitor", ())), "the flow")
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
