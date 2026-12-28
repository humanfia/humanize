"""Notifications: the interface tells of another epic or chat, never of the one it shows."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from textual.widgets import OptionList

from hmz.tui import Humanize
from hmz.tui._internal import settings
from hmz.tui._internal.reach import local
from hmz.tui.pick.epics import Epics
from hmz.tui.settings import Adjusts
from tests.support.doubles_tui import (
    OWN,
    RUNS,
    SIZE,
    heard,
    leaves,
    on,
    onto,
    opened,
    own_flow,
    picks,
    screen,
    shows,
    stand_in,
    typed,
    until,
)
from tests.support.records import Epic

if TYPE_CHECKING:
    from pathlib import Path

#: Every epic here is held by a daemon of the test's own.
pytestmark = pytest.mark.usefixtures("daemon")


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, asking: None) -> Path:
    """The stand-in `claude` on `PATH`, asked what it runs."""
    del asking
    return stand_in(tmp_path, monkeypatch)


@pytest.fixture
def elsewhere(tmp_path: Path) -> Path:
    """Another workspace, where somebody else is at work."""
    other = tmp_path / "elsewhere"
    other.mkdir()
    return other


#: The host of a chat had there.
CHAT = "chat:0a1b2c3d4e5f"


async def test_another_chat_is_told_with_no_epic_to_dot_and_this_one_never(
    workspace: Path, elsewhere: Path
) -> None:
    app = Humanize()
    async with app.run_test(size=SIZE, notifications=True) as pilot:
        await opened(pilot)
        # The chat on the screen: its turn ends, and is told of nowhere.
        await typed(pilot, "hello")
        await shows(pilot, "heard hello")
        with local.attach("sdk", workspace=elsewhere, slot=CHAT) as someone:
            someone.chat(RUNS, "hello there")
            await until(pilot, lambda: heard(elsewhere) == ["hello there"], "its turn")
            await shows(pilot, "chat · elsewhere")
        await pilot.pause(2.5)
        assert "chat · workspace" not in screen(app)

        # A chat is no epic: none is listed, and none dotted.
        await typed(pilot, "/epics")
        await on(pilot, Epics)
        await pilot.press("ctrl+t")
        await shows(pilot, "No epics yet.")
        assert "●" not in screen(app)


async def test_another_epic_is_told_and_dotted_until_opened(
    workspace: Path, elsewhere: Path
) -> None:
    for each in (workspace, elsewhere):
        own_flow(each)
    # An epic of this directory, told of nothing, which is never dotted.
    with Epic(OWN, "here", workspace):
        pass
    app = Humanize()
    async with app.run_test(size=SIZE, notifications=True) as pilot:
        await opened(pilot)
        with local.attach("sdk", workspace=elsewhere) as someone:
            someone.start(
                OWN, "wait for it", agents={"coder": RUNS}, budget={"cost": 100}
            )
            await until(pilot, lambda: heard(elsewhere) == ["wait for it"], "its turn")
            someone.stop()
            # It stopped, which is told of.
            await shows(pilot, f"{OWN} · elsewhere")

            await typed(pilot, "/epics")
            await on(pilot, Epics)
            await pilot.press("ctrl+t")
            await until(pilot, lambda: "●" in screen(app), "the dot on its epic")
            assert screen(app).count("●") == 1

            listed = app.screen.query_one("#choices", OptionList)
            (dotted,) = [
                str(one.id).removeprefix("=")
                for one in listed.options
                if "●" in str(one.prompt)
            ]
            await onto(pilot, dotted)
            await pilot.press("enter")
            await shows(pilot, "Export")
            await pilot.press("escape")
            await on(pilot, Epics)
            await until(pilot, lambda: "●" not in screen(app), "the dot gone")


async def test_a_kind_turned_off_on_notifications_is_told_of_nowhere(
    workspace: Path, elsewhere: Path
) -> None:
    app = Humanize()
    async with app.run_test(size=SIZE, notifications=True) as pilot:
        await opened(pilot)
        await typed(pilot, "/settings notifications")
        await on(pilot, Adjusts)
        await shows(pilot, "Done", "Questions", "Waiting", "System")
        for kind in ("done", "listening"):
            await picks(pilot, kind, "off")
        await leaves(pilot)
        wanted = settings.read()["notifications"]
        assert wanted["kinds"]["done"] is False
        assert wanted["kinds"]["listening"] is False

        with local.attach("sdk", workspace=elsewhere, slot=CHAT) as someone:
            someone.chat(RUNS, "hello there")
            await until(pilot, lambda: heard(elsewhere) == ["hello there"], "its turn")
            await pilot.pause(4.5)
        assert "elsewhere" not in screen(app)


async def test_a_chat_the_daemon_holds_is_told_by_its_notices_with_no_host_asked(
    workspace: Path, elsewhere: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    del workspace
    # The daemon asks its own hosts how they stand; the interface asks none.
    monkeypatch.setattr(local, "daemons", list)
    app = Humanize()
    async with app.run_test(size=SIZE, notifications=True) as pilot:
        await opened(pilot)
        with local.attach("sdk", workspace=elsewhere, slot=CHAT) as one:
            one.chat(RUNS, "hello there")
            await until(pilot, lambda: heard(elsewhere) == ["hello there"], "its turn")
            await shows(pilot, "chat · elsewhere")
