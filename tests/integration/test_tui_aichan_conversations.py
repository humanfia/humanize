"""`/ai`: Ai-chan's conversations, made, followed as a chat, carried on and forgotten.

`aichan.*` is answered by the test's own daemon as any daemon answers it -- a host of its own
slot, `ai:<hex>`, its task the first message -- over the stand-in agent: what is under test is
the interface, which reads her conversation as it reads any chat.
"""

from __future__ import annotations

from dataclasses import asdict
from typing import TYPE_CHECKING, Any

import pytest
from textual.widgets import OptionList

from hmz.sdk._internal.places import data
from hmz.sdk.client import Client
from hmz.tui import Humanize
from hmz.tui.pick.aichan import AiChanNew, AiChans, AiForgets
from hmz.tui.pick.sheet import Acts
from tests.support.doubles_tui import (
    MODEL,
    OWN,
    RUNS,
    SIZE,
    ended,
    heard,
    on,
    onto,
    opened,
    opens,
    own_flow,
    picks,
    screen,
    set_up_own_flow,
    shows,
    stand_in,
    typed,
    until,
)
from tests.support.kept import Settings

if TYPE_CHECKING:
    from pathlib import Path

    from textual.pilot import Pilot


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, daemon: None) -> Path:
    """The stand-in `claude` on `PATH`, and the `ai_chan` setting naming it."""
    del daemon
    here = stand_in(tmp_path, monkeypatch)
    Settings().ai_chan = RUNS
    return here


#: What the interface marks a line the person said with.
_YOURS = "\N{HEAVY RIGHT-POINTING ANGLE QUOTATION MARK ORNAMENT}"

#: What a conversation is kept with that the interface chose.
_KEPT = ("id", "title", "scope", "workspace", "epic", "nous", "preset")


def _made() -> list[dict[str, Any]]:
    """Each conversation the daemon keeps, as it lists it."""
    with Client.local() as hmz:
        return [asdict(one) for one in hmz.aichan.list()]


def _heard() -> list[str]:
    """What her first conversation was told, oldest first: the last line of each message.

    Her harness works in the conversation's own directory, which is deleted with it, and is told
    who she is ahead of the first.
    """
    (hers,) = (data() / "ai").glob("*/1")
    return [said.splitlines()[-1] for said in heard(hers)]


async def _new(pilot: Pilot[None]) -> AiChanNew:
    """Opens `/ai` and its New form.

    The list reads each conversation as it stands as it opens, and not again: after an answer
    it is opened once the turn is done, which is later than what was said is on the screen.
    """
    await typed(pilot, "/ai")
    await on(pilot, AiChans)
    await shows(pilot, "New")
    await onto(pilot, "new")
    await pilot.press("enter")
    return await on(pilot, AiChanNew)


async def _done(pilot: Pilot[None]) -> None:
    """Answers the form on the screen, leaving the log screen waiting on the conversation."""
    app = pilot.app
    await pilot.click("#act-done")
    await until(pilot, lambda: len(app.screen_stack) == 1, "the log screen")


@pytest.mark.usefixtures("bubblewrap")
async def test_new_asks_the_scope_nous_and_permission_and_the_first_line_makes_it(
    workspace: Path,
) -> None:
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await opened(pilot)
        await _new(pilot)
        # Nothing has been run here, so the scope is this directory; the nous the setting.
        drawn = await shows(pilot, "Scope", "workspace", "Nous", RUNS, "read-only")
        # Her network is hers always: the form asks nothing of it.
        assert "network" not in drawn
        await _done(pilot)
        await shows(pilot, "Ai-chan · New · workspace", "Ai-chan: Your next line")
        assert _made() == []

        await typed(pilot, "hello there")

        await shows(pilot, "heard hello there", "Ai-chan#1 · workspace")
        await typed(pilot, "go on")
        await shows(pilot, "heard go on", "◉ Done")

    (made,) = _made()
    assert {key: made[key] for key in _KEPT} == {
        "id": 1,
        "title": "hello there",
        "scope": "workspace",
        "workspace": str(workspace),
        "epic": "",
        "nous": RUNS,
        "preset": "read-only",
    }
    # Hers always, and so no conversation keeps one.
    assert "network" not in made
    assert _heard() == ["hello there", "go on"]


@pytest.mark.usefixtures("bubblewrap")
async def test_every_line_said_to_her_is_drawn_before_what_she_answers_it(
    workspace: Path,
) -> None:
    del workspace
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await opened(pilot)
        await _new(pilot)
        await _done(pilot)
        await typed(pilot, "hello there")
        await shows(pilot, "heard hello there", "◉ Done")

        # Her next turn, which answers what her flow waits on.
        await typed(pilot, "go on")
        drawn = await shows(pilot, f"{_YOURS} go on", "heard go on")
        assert drawn.index(f"{_YOURS} go on") < drawn.index("heard go on")

        # And a word put into the turn she is taking.
        await typed(pilot, "wait here")
        await shows(pilot, "still on it")
        await typed(pilot, "more words")
        drawn = await shows(
            pilot, f"{_YOURS} more words", "heard wait here then more words"
        )
        # Each of them once: the first line is drawn as it is typed, the rest as her host
        # says them.
        for line in ("hello there", "go on", "wait here", "more words"):
            assert drawn.count(f"{_YOURS} {line}") == 1
        await ended(pilot, 3)

        # And as it is told from its start, to an interface that reads it again.
        await typed(pilot, "/clear")
        await until(pilot, lambda: "Ai-chan#1" not in screen(app), "her to be left")
        await typed(pilot, "/ai")
        await on(pilot, AiChans)
        await onto(pilot, "1")
        await pilot.press("enter")
        drawn = await shows(pilot, "heard go on", "Ai-chan#1 \N{MIDDLE DOT} workspace")
        assert drawn.index(f"{_YOURS} go on") < drawn.index("heard go on")


@pytest.mark.usefixtures("bubblewrap")
async def test_the_scope_defaults_to_the_epic_last_on_the_host_and_takes_the_daemon(
    workspace: Path,
) -> None:
    own_flow(workspace)
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        # A chat is no epic, and a conversation made over one is the workspace's.
        await opened(pilot)
        await typed(pilot, "hello")
        await shows(pilot, "heard hello", "◉ Done")
        form = await _new(pilot)
        assert form.shown(form.asked()[0]) == "workspace"
        await pilot.press("escape")

        await set_up_own_flow(pilot)
        await typed(pilot, f"${OWN} make it so")
        await shows(pilot, "Flow done")

        form = await _new(pilot)
        # The flow just run is the epic last on the host followed.
        assert form.shown(form.asked()[0]) == "epic"
        await shows(pilot, "the epic ")
        await picks(pilot, "scope", "daemon")
        await picks(pilot, "preset", "danger-full-access")
        await shows(pilot, "Every workspace and epic here")
        await _done(pilot)
        await typed(pilot, "look around")
        await shows(pilot, "heard look around", "Ai-chan#1 · daemon")

    (made,) = _made()
    assert {key: made[key] for key in _KEPT} == {
        "id": 1,
        "title": "look around",
        "scope": "daemon",
        "workspace": str(next((data() / "ai").iterdir()).resolve()),
        "epic": "",
        "nous": RUNS,
        "preset": "danger-full-access",
    }


@pytest.mark.usefixtures("bubblewrap")
async def test_her_tools_are_shown_and_btw_and_stop_are_hers(workspace: Path) -> None:
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await opened(pilot)
        await _new(pilot)
        await _done(pilot)
        # Details are off, and every tool she calls is still shown.
        await typed(pilot, "tools")
        await shows(pilot, "Bash(foo\\ bar)", "heard tools", "◉ Done")

        await typed(pilot, "/btw what is she doing")
        await shows(pilot, "not on an Ai-chan conversation", "`/ai` asks")
        await typed(pilot, "/stop")
        await shows(pilot, "Ai-chan is not answering, so there is nothing to stop")

        # And /clear leaves her to her host, for this directory's own.
        await typed(pilot, "/clear")
        await until(pilot, lambda: "Ai-chan#1" not in screen(app), "her to be left")


@pytest.mark.usefixtures("bubblewrap")
async def test_a_conversation_is_carried_on_from_the_list_and_forgotten_there(
    workspace: Path,
) -> None:
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await opened(pilot)
        await _new(pilot)
        await _done(pilot)
        await typed(pilot, "hello there")
        await shows(pilot, "heard hello there", "◉ Done")
        await typed(pilot, "/clear")
        await until(pilot, lambda: "Ai-chan#1" not in screen(app), "her to be left")

        await typed(pilot, "/ai")
        await on(pilot, AiChans)
        # Wherever its row is broken, which the workspace's own length says.
        drawn = await shows(pilot, "Ai-chan#1 · hello there", "between")
        assert "network" not in drawn
        await onto(pilot, "1")
        await pilot.press("enter")
        await shows(pilot, "heard hello there", "Ai-chan#1 · workspace")
        await typed(pilot, "and again")
        await shows(pilot, "heard and again")
        await ended(pilot, 2)
        assert _heard()[-1] == "and again"

        await typed(pilot, "/ai")
        await on(pilot, AiChans)
        await onto(pilot, "1")
        await pilot.press("m")
        await on(pilot, Acts)
        await opens(pilot, "forget")
        await on(pilot, AiForgets)
        await shows(pilot, "Ai-chan#1 · Delete this conversation?")
        # Keeping it is the answer the keys open on: deleting is one step along.
        await pilot.press("right", "enter")
        await on(pilot, AiChans)
        await shows(pilot, "Deleted")
    assert _made() == []


async def _names(pilot: Pilot[None], nous: str) -> None:
    """Writes the nous of the New form on the screen, which asks for one where none was used."""
    pilot.app.screen.query_one("#choices", OptionList).focus()
    await onto(pilot, "nous")
    await pilot.press("enter", *nous, "enter")
    await pilot.pause()


@pytest.mark.usefixtures("bubblewrap")
async def test_the_next_form_opens_on_the_nous_the_last_conversation_was_made_with(
    workspace: Path,
) -> None:
    del workspace
    # No conversation was made yet: the setting names no nous, and the form asks for one.
    Settings().ai_chan = ""
    other = f"claude/{MODEL}:low"
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await opened(pilot)
        form = await _new(pilot)
        assert form.asked()[1].needed
        await _names(pilot, other)
        assert form.shown(form.asked()[1]) == other
        await _done(pilot)
        await typed(pilot, "hello there")
        await shows(pilot, "heard hello there", "Ai-chan#1", "◉ Done")
        await typed(pilot, "/clear")
        await until(pilot, lambda: "Ai-chan#1" not in screen(app), "her to be left")

        # Made with it, it is the nous last used: the next form opens on it.
        form = await _new(pilot)
        assert form.shown(form.asked()[1]) == other
        assert not form.asked()[1].needed

    assert [one["nous"] for one in _made()] == [other]
    assert Settings().ai_chan == other


async def test_a_nous_the_daemon_refused_is_not_the_one_the_next_form_opens_on(
    workspace: Path,
) -> None:
    del workspace
    Settings().ai_chan = ""
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await opened(pilot)
        await _new(pilot)
        await _names(pilot, "no/such nous")
        await _done(pilot)
        await typed(pilot, "hello there")
        await shows(pilot, "no/such nous is not a nous or an agent spec.")
        await typed(pilot, "/clear")

        # Nothing was made with it: the form still asks which nous she thinks with.
        form = await _new(pilot)
        assert form.shown(form.asked()[1]) == ""
        assert form.asked()[1].needed

    assert _made() == []
    assert Settings().ai_chan == ""


@pytest.mark.usefixtures("bubblewrap")
async def test_f3_lists_her_conversations_beside_the_log_and_enter_follows_one(
    workspace: Path,
) -> None:
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await opened(pilot)
        await _new(pilot)
        await _done(pilot)
        await typed(pilot, "hello there")
        await shows(pilot, "heard hello there", "◉ Done")
        await typed(pilot, "/clear")
        await until(pilot, lambda: "Ai-chan#1" not in screen(app), "her to be left")

        await pilot.press("f3")
        # In the context zone, headed in capitals, the log still drawn beside it.
        drawn = await shows(pilot, "AI-CHAN", "+ New conversation", "Ai-chan#1 · hello")
        assert "Humanize" in drawn
        # Its keys are the hint line's while it has them.
        await shows(pilot, "enter Open", "N New", "R Rename", "P Pin", "delete Delete")

        await pilot.press("down", "p")
        await shows(pilot, "■ Ai-chan#1")
        await pilot.press("enter")
        await shows(pilot, "Ai-chan#1 · workspace")
        await typed(pilot, "and again")
        await shows(pilot, "heard and again")
    assert len(_made()) == 1
    assert _heard()[-1] == "and again"

    # What was pinned is pinned the next time the interface opens.
    again = Humanize()
    async with again.run_test(size=SIZE) as pilot:
        await opened(pilot)
        await pilot.press("f3")
        await shows(pilot, "■ Ai-chan#1")
