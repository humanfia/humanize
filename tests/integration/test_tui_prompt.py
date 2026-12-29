"""The prompt: opening the interface, typing at it, and what it says back before anything runs."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any
from unittest import mock

import pytest
from textual import events
from textual.widgets import OptionList

from hmz.tui import Humanize
from hmz.tui._internal.places import state
from hmz.tui._internal.reach import link
from hmz.tui.interface.prompt import Editor
from tests.support.doubles_tui import (
    RUNS,
    SIZE,
    nothing_installed,
    opened,
    screen,
    shows,
    stand_in,
    status,
    typed,
    until,
)

if TYPE_CHECKING:
    from pathlib import Path

    from textual.pilot import Pilot

#: Every epic here is held by a daemon of the test's own.
pytestmark = pytest.mark.usefixtures("daemon")


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, asking: None) -> Path:
    """The stand-in `claude` on `PATH`, really asked what it runs as the interface opens."""
    del asking
    return stand_in(tmp_path, monkeypatch)


async def test_it_opens_on_chat_with_the_model_the_installed_agent_says_it_runs(
    workspace: Path,
) -> None:
    async with Humanize().run_test(size=SIZE) as pilot:
        drawn = await shows(pilot, RUNS)

    # The chat's agent, as its one role and at rest on the status line.
    assert f"assistant · {RUNS}" in drawn
    assert f"◉ {RUNS}" in status(drawn)


async def test_it_opens_on_a_new_chat_whatever_flow_is_held(
    workspace: Path,
) -> None:
    from tests.support.doubles_tui import OWN, own_flow, set_up_own_flow

    own_flow(workspace)
    async with Humanize().run_test(size=SIZE) as pilot:
        await set_up_own_flow(pilot)
    async with Humanize().run_test(size=SIZE) as pilot:
        drawn = await shows(pilot, RUNS)

        # The flow is held for `$` and `/flow`, and what is said starts the chat.
        assert f"◉ {RUNS}" in status(drawn)
        assert f"◉ {OWN}" not in drawn
        await typed(pilot, "hello")
        await shows(pilot, "heard hello", "◉ Done")


async def test_with_no_agent_installed_a_line_is_answered_with_why_it_cannot_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    nothing_installed(tmp_path, monkeypatch)
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await typed(pilot, "hello")
        await shows(pilot, "No coding agent is installed")

        assert app.is_running


async def test_a_command_that_is_not_one_is_said_so(workspace: Path) -> None:
    async with Humanize().run_test(size=SIZE) as pilot:
        # Past the chat's first turn: before it, such a line is said as text.
        await opened(pilot)
        await typed(pilot, "hello")
        await shows(pilot, "heard hello", "◉ Done")
        await typed(pilot, "/fly")

        await shows(pilot, "no such command")


async def test_a_flow_named_as_names_were_said_before_the_at_is_told_its_name_now(
    workspace: Path,
) -> None:
    async with Humanize().run_test(size=SIZE) as pilot:
        await opened(pilot)
        await typed(pilot, "/flow local/nowhere tidy up")

        await shows(pilot, "a flow of local is called @local/nowhere now")


async def test_a_half_typed_command_is_offered_and_tab_takes_it(
    workspace: Path,
) -> None:
    async with Humanize().run_test(size=SIZE) as pilot:
        await pilot.press(*"/se")
        await shows(pilot, "/settings [page]")

        await pilot.press("tab")

        drawn = await shows(pilot, "❯ /settings", "themes")
        assert "general" in drawn  # and now its pages are offered


async def test_shift_enter_breaks_the_line_and_enter_sends_both_lines(
    workspace: Path,
) -> None:
    from tests.support.doubles_tui import heard

    async with Humanize().run_test(size=SIZE) as pilot:
        await opened(pilot)
        await pilot.press(*"first", "shift+enter", *"second")
        drawn = await shows(pilot, "❯ first")
        assert "heard" not in drawn  # broken, not sent

        await pilot.press("enter")
        await shows(pilot, "heard second")

    assert heard(workspace) == ["first\nsecond"]


async def test_what_was_typed_is_kept_and_up_brings_it_back_in_the_next_interface(
    workspace: Path, tmp_path: Path
) -> None:
    async with Humanize().run_test(size=SIZE) as pilot:
        await typed(pilot, "/fly")
        await typed(pilot, "/flew")
        await shows(pilot, "/flew")

    kept = (state() / "history.jsonl").read_text().splitlines()
    assert [json.loads(one)["text"] for one in kept] == ["/fly", "/flew"]

    async with Humanize().run_test(size=SIZE) as pilot:
        await pilot.press("up")
        await shows(pilot, "❯ /flew")
        await pilot.press("up")
        await shows(pilot, "❯ /fly")
        await pilot.press("down")
        await shows(pilot, "❯ /flew")


async def test_clear_empties_the_transcript(workspace: Path) -> None:
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await opened(pilot)
        await typed(pilot, "hello")
        await shows(pilot, "heard hello", "◉ Done")
        await typed(pilot, "/fly")
        await shows(pilot, "no such command")

        await typed(pilot, "/clear")

        await until(pilot, lambda: "no such command" not in screen(app), "a clear")
        assert app.is_running


async def test_exit_leaves(workspace: Path) -> None:
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await typed(pilot, "/exit")
        await until(pilot, lambda: not app.is_running, "the interface to close")


async def test_two_ctrl_c_with_nothing_running_leave(workspace: Path) -> None:
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await opened(pilot)
        await pilot.press("ctrl+c")
        await pilot.pause()
        assert app.is_running  # one press only says what the next does

        await pilot.press("ctrl+c")
        await until(pilot, lambda: not app.is_running, "the interface to close")


async def test_ctrl_c_takes_back_a_half_typed_line(workspace: Path) -> None:
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await opened(pilot)
        await pilot.press(*"never mind")
        await shows(pilot, "❯ never mind")

        await pilot.press("ctrl+c")

        await until(pilot, lambda: "never mind" not in screen(app), "the line to go")
        assert app.is_running


async def test_a_newer_release_is_said_as_it_opens(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    del workspace

    # As a daemon of an earlier release says it: this checkout's own is of none, and so never
    # behind one.
    def behind(*given: Any, **options: Any) -> tuple[Any, dict[str, Any]]:
        peer, said = dialed(*given, **options)
        return peer, said | {"newer": "99.0.0"}

    dialed = link.dialed
    monkeypatch.setattr(link, "dialed", behind)
    async with Humanize().run_test(size=SIZE) as pilot:
        await shows(pilot, "hmz 99.0.0 is out; run `hmz update` to update.")


async def at_once(pilot: Pilot[None], line: str, *keys: str) -> None:
    """Has a line, and the keys after it, arrive in one read of the terminal."""
    for one in line:
        pilot.app.post_message(events.Key("space" if one == " " else one, one))
    for key in keys:
        pilot.app.post_message(events.Key(key, key if len(key) == 1 else None))
    for _ in range(4):
        await pilot.pause()


async def test_a_key_that_comes_with_letters_is_of_what_they_are_offered(
    workspace: Path,
) -> None:
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await opened(pilot)
        editor = app.query_one(Editor)
        offers = app.query_one("#offers", OptionList)

        # Taken, and what is typed after it goes after it.
        await at_once(pilot, "/flo", "tab", "x")
        assert editor.text == "/flow x"
        await pilot.press("ctrl+c")

        # Walked, rather than what was typed here before.
        await at_once(pilot, "/", "down")
        assert editor.text == "/"
        assert offers.highlighted == 1
        await pilot.press("ctrl+c")

        # Put away, and not brought back by the line they were of.
        await at_once(pilot, "/flo", "escape")
        assert editor.text == "/flo"
        assert not offers.has_class("offering")
        await pilot.press("ctrl+c")

        # And with nothing offered, tab types nothing and leaves the keys at the prompt.
        await at_once(pilot, "hello", "tab", "x")
        assert editor.text == "hellox"
        assert editor.has_focus


async def test_tab_that_comes_with_letters_offered_nothing_reads_the_view_before(
    workspace: Path,
) -> None:
    app = Humanize()
    stepped: list[int] = []
    async with app.run_test(size=SIZE) as pilot:
        await opened(pilot)
        with mock.patch.object(app, "_attach_by", stepped.append):
            await at_once(pilot, "hello", "tab")
            assert stepped == [-1]
            await pilot.press("tab")
            assert stepped == [-1, -1]
