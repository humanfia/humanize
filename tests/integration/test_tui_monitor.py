"""Watching a run: the monitor `←` goes up to, the views tab steps between, and `/btw` beside it."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

import pytest
from textual import events
from textual.app import App

from hmz.tui import Humanize
from hmz.tui._internal.model.watching import Figures
from hmz.tui.interface.prompt import Editor
from hmz.tui.monitoring.screen import Monitoring
from hmz.tui.monitoring.sheets import Details, Halts
from tests.support.doubles_daemon import WAITS, written
from tests.support.doubles_tui import (
    OWN,
    RUNS,
    SIZE,
    TALKS,
    heard,
    on,
    onto,
    opened,
    own_flow,
    screen,
    set_up_own_flow,
    shows,
    stand_in,
    started,
    talks_set_up,
    typed,
    until,
)
from tests.support.kept import Settings

if TYPE_CHECKING:
    from pathlib import Path

    from textual.pilot import Pilot

#: Every epic here is held by a daemon of the test's own.
pytestmark = pytest.mark.usefixtures("daemon")


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, asking: None) -> Path:
    """The stand-in `claude` on `PATH`, really asked what it runs as the interface opens."""
    del asking
    workspace = stand_in(tmp_path, monkeypatch)
    talks_set_up(workspace)
    return workspace


async def working(pilot: Pilot[None], flow: str = TALKS) -> None:
    """Starts chat, under another name, on a turn held open until it is told more.

    Or, with no flow named, a chat itself: what a line said starts.
    """
    await opened(pilot)
    await typed(pilot, f"/flow {flow} wait a moment" if flow else "wait a moment")
    await shows(pilot, "still on it")


async def test_left_goes_up_to_the_monitor_of_the_run_and_right_comes_back(
    workspace: Path,
) -> None:
    app = Humanize(flow=TALKS)
    async with app.run_test(size=SIZE) as pilot:
        await working(pilot)

        await pilot.press("left")
        await on(pilot, Monitoring)
        drawn = await shows(pilot, "◫ epic · running · 1 of 1 working · 1 turn")
        # No node reads every agent at once: the cursor starts on the agent being read.
        assert "all agents" not in drawn
        assert re.search(r"❯ ┃█ ▸ ● \S+", drawn)
        assert RUNS in drawn

        await pilot.press("right")
        await until(pilot, lambda: len(app.screen_stack) == 1, "the prompt")
        # Reading it stopped nothing: the agent is still working, by its own name.
        working_as = re.search(r"(\S+) is working", screen(app))
        assert working_as is not None
        await shows(pilot, f"{working_as[1]}…", f"{working_as[1]} · assistant · ")

        await typed(pilot, "go on")
        await shows(pilot, "heard wait a moment then go on")


async def test_the_monitor_counts_the_tokens_a_finished_turn_spent(
    workspace: Path,
) -> None:
    async with Humanize(flow=TALKS).run_test(size=SIZE) as pilot:
        await opened(pilot)
        await typed(pilot, f"/flow {TALKS} hello")
        await shows(pilot, "heard hello")

        await pilot.press("left")
        await on(pilot, Monitoring)

        await shows(pilot, "1 turn · 1.2k to", "1.0k", "200")


async def test_a_node_opened_on_the_monitor_is_the_view_the_prompt_then_reads(
    workspace: Path,
) -> None:
    app = Humanize(flow=TALKS)
    async with app.run_test(size=SIZE) as pilot:
        await working(pilot)
        await pilot.press("left")
        await on(pilot, Monitoring)
        await shows(pilot, "1 of 1 working")

        await onto(pilot, "outworlder:human", "#graph")
        await pilot.press("enter")

        await until(pilot, lambda: len(app.screen_stack) == 1, "the prompt")
        await shows(pilot, "Reading outworlder human")


async def test_shift_tab_and_tab_step_between_the_views_of_a_run(
    workspace: Path,
) -> None:
    app = Humanize(flow=TALKS)
    async with app.run_test(size=SIZE) as pilot:
        await working(pilot)
        assert "all agents" not in screen(app)

        await pilot.press("tab")
        await shows(pilot, "Reading outworlder human")
        assert "still on it" not in screen(app)

        await pilot.press("shift+tab")
        await shows(pilot, "· conversation 1 ─", "still on it")

        await pilot.press("shift+tab")
        await shows(pilot, "Reading outworlder human")


async def test_btw_asks_a_side_copy_of_the_session_and_leaves_the_run_alone(
    workspace: Path,
) -> None:
    async with Humanize(flow=TALKS).run_test(size=SIZE) as pilot:
        await working(pilot)
        await pilot.press("tab")
        await shows(pilot, "Reading outworlder human")
        await pilot.press("shift+tab")
        await shows(pilot, "· conversation 1 ─")

        await typed(pilot, "/btw what is it doing")
        await shows(pilot, "btw · what is it doing")
        await shows(pilot, "heard what is it doing")
        await pilot.press("escape")
        await shows(pilot, "btw: Side questions ended")

        await typed(pilot, "carry on")
        await shows(pilot, "heard wait a moment then carry on")

    # The question went to a side copy of the session, and never into the run's own. That copy
    # ran inside a fence that writes nothing: it could not keep, in the workspace, that it was
    # asked.
    assert heard(workspace) == ["wait a moment", "carry on"]


async def test_btw_with_no_session_read_is_refused(workspace: Path) -> None:
    async with Humanize().run_test(size=SIZE) as pilot:
        await opened(pilot)

        await typed(pilot, "/btw hey")

        await shows(pilot, "`/btw` is only available on an agent's", "`/ai` asks")


async def test_btw_over_the_monitor_is_refused_and_opens_nothing(
    workspace: Path,
) -> None:
    own_flow(workspace)
    async with Humanize().run_test(size=SIZE) as pilot:
        await set_up_own_flow(pilot)
        await typed(pilot, f"${OWN} wait a moment")
        await shows(pilot, "still on it")
        # Over the monitor, where there is no session a side question is of.
        await pilot.press("left")
        await on(pilot, Monitoring)

        await typed(pilot, "/btw what is it doing")

        await shows(pilot, "`/btw` is only available on an agent's", "`/ai` asks")
    assert _asides(workspace) == []


async def waiting(pilot: Pilot[None], workspace: Path) -> None:
    """Runs a flow that asks nothing of any agent, which leaves the monitor to be opened."""
    written(workspace, "waits", WAITS)
    flow = str(workspace / "waits")
    Settings(workspace).remember(flow, {}, budget={"cost": 1.0})
    await opened(pilot)
    await typed(pilot, f"/flow {flow} forever")
    app = pilot.app
    await until(pilot, lambda: bool(app.check_action("monitor", ())), "the flow")


async def at_once(pilot: Pilot[None], line: str, *keys: str) -> None:
    """Has a line, and the keys after it, arrive in one read of the terminal.

    Unlike `pilot.press`, which waits for each key to be handled before it presses the next.
    """
    for one in line:
        pilot.app.post_message(events.Key("space" if one == " " else one, one))
    for key in keys:
        pilot.app.post_message(events.Key(key, None))
    await pilot.pause()


async def test_a_line_typed_at_once_over_the_monitor_is_sent_whole(
    workspace: Path,
) -> None:
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await waiting(pilot, workspace)
        await pilot.press("left")
        await on(pilot, Monitoring)
        editor = app.screen.query_one(Editor)
        await until(pilot, lambda: editor.has_focus, "the prompt to have the keys")

        await at_once(pilot, "/btw what is it doing")
        await until(pilot, lambda: editor.text.endswith("doing"), "the line")
        assert editor.text == "/btw what is it doing"
        await pilot.press("ctrl+c")

        await at_once(pilot, "/btw what is it doing", "enter")
        await shows(pilot, "`/btw` is only available on an agent's", "`/ai` asks")
        assert editor.text == ""


async def test_left_at_once_after_letters_moves_along_the_line(
    workspace: Path,
) -> None:
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await waiting(pilot, workspace)
        editor = app.screen.query_one(Editor)

        await at_once(pilot, "ab", "left")
        await until(pilot, lambda: editor.text == "ab", "the letters")
        await pilot.pause()

        assert not isinstance(app.screen, Monitoring)
        assert editor.cursor_location == (0, 1)


def _asides(workspace: Path) -> list[list[str]]:
    """The stand-ins started read-only for a side question, oldest first.

    Told `--tools`, which is said only where the file-writing tools are withheld.
    """
    return [one for one in started(workspace) if "--tools" in one]


async def test_the_epic_opens_from_the_monitor_and_is_stopped_there(
    workspace: Path,
) -> None:
    own_flow(workspace)
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await set_up_own_flow(pilot)
        await typed(pilot, f"${OWN} wait a moment")
        await shows(pilot, "still on it")
        await pilot.press("left")
        await on(pilot, Monitoring)
        await shows(pilot, "◫ epic · running · 1 of 1 working", "· cost $0.00 of $1.00")

        await onto(pilot, "\x06", "#graph")
        await pilot.press("enter")
        await on(pilot, Details)
        await shows(
            pilot,
            "Figures",
            "time",
            "Budget",
            "cost              $0.00 of $1.00",
            "when spent        the last turn finishes",
            "Set up",
            "task              wait a moment",
            "coder=",
            "profiled          no",
            "Flows",
            "Stop",
        )

        await pilot.press("tab", "enter")
        await on(pilot, Halts)
        await shows(pilot, "Stop this epic?")
        await pilot.press("enter")
        await on(pilot, Details)
        # Stopping, or over already: the stand-in lets its turn go the moment it is told.
        await until(
            pilot,
            lambda: "Stopping" in screen(app) or "Ended" in screen(app),
            "the epic to stop",
        )
        await pilot.press("escape")
        await on(pilot, Monitoring)
        await shows(pilot, "topping the flow")


class _Holding(App[None]):
    """An epic's page alone, over an epic that is stopping until it is forced."""

    def __init__(self) -> None:
        super().__init__()
        self.forced: list[bool] = []
        self.state = "stopping"

    def epic(self) -> dict[str, object]:
        return {"run": 1, "flow": "@local/writes", "state": self.state}

    def stops(self, force: bool) -> None:
        self.forced.append(force)
        self.state = ""

    def on_mount(self) -> None:
        self.push_screen(Details(self.epic, Figures, tuple, self.stops))


async def test_an_epic_stopping_is_forced_from_its_page_once_asked() -> None:
    app = _Holding()
    async with app.run_test(size=SIZE) as pilot:
        await until(pilot, lambda: "Force stop" in screen(app), "the button")

        await pilot.press("tab", "enter")
        await until(pilot, lambda: isinstance(app.screen, Halts), "the box")
        assert "Close every session now?" in screen(app)
        await pilot.press("enter")

        await until(pilot, lambda: "Ended" in screen(app), "the epic to be over")
        assert app.forced == [True]
        assert "Force stop" not in screen(app)
