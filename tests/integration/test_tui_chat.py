"""A chat, read as Claude Code reads one: one conversation, running or done, never ended.

And as many of them as there are: each is a chat of its own and no epic, on a host of its own,
which goes on while another is had and folds away once nobody has looked at it for a while --
and is carried on, the same chat, from `/resume`. `/stop` interrupts its open turn. A flow
started from it goes on the workspace's own host, and `/chat` comes back to it. What its
harness takes at its own prompt -- a command, a skill, a shell command -- it takes too; a `$`
starts a flow only where a path or an id follows it, a skill's name being no flow's. The
daemon's chats are stood in for (:class:`Chats`).
"""

from __future__ import annotations

import asyncio
import inspect
import json
import re
import sqlite3
import sys
import threading
from dataclasses import asdict
from typing import TYPE_CHECKING, Any, cast
from unittest.mock import MagicMock

import pytest

from hmz.sdk._internal.model.agents import Runs
from hmz.sdk._internal.places import config
from hmz.sdk._internal.reach import local
from hmz.sdk.client import Client
from hmz.sdk.frontend import Ran
from hmz.tui import Humanize, complete
from hmz.tui.chats import Resumes
from hmz.tui.envs.pages import Envs
from hmz.tui.flows.menu import Flows
from hmz.tui.interface import chats as interface_chats
from hmz.tui.interface import state
from hmz.tui.interface.prompt import Editor
from hmz.tui.monitoring.screen import Monitoring
from hmz.tui.pick.agents import Agent, Catalogue, Clis
from hmz.tui.pick.aichan import AiAsked
from hmz.tui.pick.calls import LOCAL_DAEMON, _rpc, agents_here
from hmz.tui.settings import Adjusts
from tests.support.doubles_acp import PLAIN, install_plain, plainly
from tests.support.doubles_tui import (
    CODEX_RUNS,
    MODEL,
    OWN,
    PRINTED,
    RUNS,
    SIZE,
    Chats,
    claude_logged,
    ended,
    heard,
    install_codex,
    leaves,
    on,
    onto,
    opened,
    opens,
    own_flow,
    rows,
    screen,
    set_up_own_flow,
    shows,
    stand_in,
    started,
    status,
    typed,
    until,
)
from tests.support.homes import QUIET
from tests.support.kept import Settings
from tests.support.records import chats, epics, read

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from textual.pilot import Pilot

    from hmz.sdk.frontend import Link

#: Every epic here is held by a daemon of the test's own.
pytestmark = pytest.mark.usefixtures("daemon", "loops")


@pytest.fixture
def codex(tmp_path: Path, workspace: Path) -> Path:
    """The workspace, its chats set up to talk to the stand-in `codex`."""
    install_codex(tmp_path / "bin")
    Settings().chat_agent = Runs(CODEX_RUNS)
    return workspace


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The stand-in `claude` on `PATH`, really asked what it runs as the interface opens."""
    return stand_in(tmp_path, monkeypatch)


async def test_a_chat_is_running_while_the_assistant_answers_and_done_after(
    workspace: Path,
) -> None:
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await opened(pilot)
        await typed(pilot, "wait for it")

        drawn = await shows(pilot, "still on it", "Running…")
        assert "stop" not in status(drawn)
        assert "monitor" not in status(drawn)

        await typed(pilot, "now")

        drawn = await shows(pilot, "heard wait for it then now", "◉ Done")
        assert "Waiting for you" not in drawn
        assert "outworlder" not in drawn
    assert heard(workspace) == ["wait for it", "now"]


async def test_tool_rows_shown_in_detail_are_drawn_as_written_and_again_on_a_resize(
    workspace: Path, tmp_path: Path
) -> None:
    home = config()
    home.mkdir(parents=True, exist_ok=True)
    (home / "settings.toml").write_text(QUIET + "details = true\n")
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await opened(pilot)
        await typed(pilot, "tools")
        rows = ("Agent(look around) started", "Bash(foo\\ bar)", "heard tools")
        await shows(pilot, *rows)

        # Drawn again from what was kept, at the new width: what a row was written with is
        # read a second time, and a row that was not markup would fail every redraw after.
        await pilot.resize_terminal(SIZE[0] - 10, SIZE[1])

        await shows(pilot, *rows)


def holds_the_start(
    monkeypatch: pytest.MonkeyPatch, *, refusing: bool = False
) -> threading.Event:
    """Holds every `chat.start` until the event answered is set, refused if `refusing`."""
    chats = Chats().install(monkeypatch)
    chats.starting = threading.Event()
    chats.refusing = refusing
    return chats.starting


async def test_a_chat_says_it_is_starting_until_it_has_started(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    let_go = holds_the_start(monkeypatch)
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await opened(pilot)
        await typed(pilot, "hello")

        drawn = await shows(pilot, "Starting…")
        assert "Starting…" in status(drawn)
        assert f"◉ {RUNS}" not in drawn

        let_go.set()
        drawn = await shows(pilot, "heard hello", "◉ Done")
        assert "Starting…" not in drawn
    del workspace


@pytest.fixture
def installed(monkeypatch: pytest.MonkeyPatch) -> Iterator[threading.Event]:
    """Holds what the daemon says is installed until this is set, as one bringing drivers does."""
    let_go, asks = threading.Event(), state.agents_here

    def held(seconds: float | None = None) -> Any:
        let_go.wait()
        return asks(seconds)

    monkeypatch.setattr(state, "agents_here", held)
    yield let_go
    let_go.set()


async def test_a_line_entered_before_the_agents_are_known_is_sent_once_they_are(
    workspace: Path, installed: threading.Event
) -> None:
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        drawn = await shows(pilot, "Reading…")
        assert "No agent" not in drawn

        await typed(pilot, "hello")

        drawn = await shows(pilot, "❯ hello", "Starting…")
        assert "Starting…" in status(drawn)
        assert app.query_one("#editor", Editor).text == "hello"

        installed.set()
        drawn = await shows(pilot, "heard hello", "◉ Done")
        assert "No coding agent is installed." not in drawn
        assert app.query_one("#editor", Editor).text == ""
    assert heard(workspace) == ["hello"]


async def test_a_line_changed_before_the_agents_are_known_is_not_sent(
    workspace: Path, installed: threading.Event
) -> None:
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await shows(pilot, "Reading…")
        await typed(pilot, "hello")
        await shows(pilot, "Starting…")
        await pilot.press(*" there")
        drawn = await shows(pilot, "❯ hello there", "Reading…")
        assert "Starting…" not in drawn

        installed.set()
        await opened(pilot)
        await pilot.pause()

        assert app.query_one("#editor", Editor).text == "hello there"
        await pilot.press("enter")
        await shows(pilot, "heard hello there", "◉ Done")
    assert heard(workspace) == ["hello there"]


async def test_a_flow_started_before_the_agents_are_known_starts_once_they_are(
    workspace: Path, installed: threading.Event
) -> None:
    own_flow(workspace)
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await shows(pilot, "Reading…")
        await typed(pilot, f"${OWN} hello")
        await shows(pilot, f"❯ ${OWN} hello", "Starting…")
        assert started(workspace) == []

        installed.set()
        # With no budget here yet, `/flow` opens on it, as it would have at once.
        await on(pilot, Flows)
        assert app.query_one("#editor", Editor).text == ""


async def test_a_line_waiting_is_sent_once_the_settings_name_an_agent(
    workspace: Path, installed: threading.Event
) -> None:
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await shows(pilot, "Reading…")
        await typed(pilot, "hello")
        await shows(pilot, "Starting…")

        # The settings open whatever the daemon has yet to say, and hold the line back.
        await pilot.press("f2")
        await on(pilot, Adjusts)
        await opens(pilot, "workspace")
        # The sheet offers the models its CLI had said as it opened.
        while not (await asyncio.to_thread(agents_here))[0].get("claude"):
            await pilot.pause(0.05)
        await opens(pilot, "chat-agent")
        await on(pilot, Agent)
        await opens(pilot, "cli")
        await on(pilot, Clis)
        await opens(pilot, "claude")
        await on(pilot, Agent)
        await opens(pilot, "model")
        await on(pilot, Catalogue)
        await opens(pilot, MODEL)
        await on(pilot, Agent)
        assert app.query_one("#editor", Editor).text == "hello"
        await leaves(pilot)

        await shows(pilot, "heard hello", "◉ Done")
        assert not installed.is_set()
    assert heard(workspace) == ["hello"]


async def test_what_is_typed_on_as_a_line_is_kept_back_is_kept_with_it(
    workspace: Path, installed: threading.Event
) -> None:
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await shows(pilot, "Reading…")
        editor = app.query_one("#editor", Editor)
        # Both keys and the line before them in one read, the line handled last.
        editor.text = "more"
        cast("Any", app)._sent(Editor.Sent("hello"))  # noqa: SLF001 -- as enter does
        assert editor.text == "hello\nmore"

        installed.set()
        await opened(pilot)
        await pilot.pause(1)
        assert editor.text == "hello\nmore"
    assert heard(workspace) == []


async def test_a_line_waiting_does_not_become_the_task_of_ai_chan(
    workspace: Path, installed: threading.Event, monkeypatch: pytest.MonkeyPatch
) -> None:
    del installed
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await shows(pilot, "Reading…")
        await typed(pilot, "hello")
        await shows(pilot, "Starting…")

        # A new one picked from `/ai` meanwhile, whose task is the next line typed.
        new = AiAsked("workspace", str(workspace), "", "", "read-only")
        monkeypatch.setattr(app, "_ai_new", new)
        await pilot.pause(1)
        assert app.query_one("#editor", Editor).text == "hello"
        assert cast("Any", app)._ai_new is new  # noqa: SLF001
    assert heard(workspace) == []


async def test_the_chat_agent_stays_where_the_daemon_is_not_reached(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    del workspace
    Settings().chat_agent = Runs(CODEX_RUNS)
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await shows(pilot, CODEX_RUNS)
        await until(pilot, lambda: bool(cast("Any", app)._agents), "the agents")  # noqa: SLF001
        # What each answers for a daemon that is not reached.
        nothing: tuple[dict[str, Any], dict[str, Any]] = ({}, {})
        monkeypatch.setattr(state, "agents_here", MagicMock(return_value=nothing))
        monkeypatch.setattr(app, "_kept_here", dict)
        await cast("Any", app)._reads_agents().wait()  # noqa: SLF001
        await shows(pilot, CODEX_RUNS)


async def test_a_refused_start_puts_the_status_line_back_at_rest(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    let_go = holds_the_start(monkeypatch, refusing=True)
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await opened(pilot)
        await typed(pilot, "hello")
        await shows(pilot, "Starting…")

        let_go.set()
        drawn = await shows(pilot, "no room to start", f"◉ {RUNS}")
        assert "Starting…" not in drawn
    del workspace


async def test_a_chat_slow_to_open_holds_up_neither_another_nor_a_line_said_to_it(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    held = Chats().install(monkeypatch)
    # No word of this test's name, which is in paths that a notice may draw on the screen.
    held.starting, held.only = threading.Event(), "tardy"
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await opened(pilot)
        await typed(pilot, "tardy")
        await shows(pilot, "Starting…")
        await typed(pilot, "and then")

        # A new chat meanwhile, on a host of its own, which is reached and answers.
        app.starts_chat("quick", agent=RUNS, worktree=False)
        drawn = await shows(pilot, "heard quick", "◉ Done")
        assert "and then" not in drawn
        assert heard(workspace) == ["quick"]
        quick = app.chat_followed()

        held.starting.set()
        await until(pilot, lambda: "and then" in " ".join(heard(workspace)), "the line")
        # The one on the screen is still the one gone on to, with nothing of the other's in it.
        assert app.chat_followed() == quick
        await typed(pilot, "more")
        drawn = await shows(pilot, "heard more", "◉ Done")
        assert "tardy" not in drawn
    # Each once and in order, whether or not the second was put into the turn of the first.
    said = [line for one in heard(workspace) for line in one.split("\n\n")]
    assert said == ["quick", "tardy", "and then", "more"]
    assert len(chats(workspace)) == 2


@pytest.mark.parametrize("back", [False, True], ids=["stayed", "come-back-to"])
async def test_a_line_typed_as_a_chat_opens_is_on_the_screen_once_it_has_opened(
    workspace: Path, monkeypatch: pytest.MonkeyPatch, *, back: bool
) -> None:
    held = Chats().install(monkeypatch)
    held.starting, held.only = threading.Event(), "slow"
    own_flow(workspace)
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await set_up_own_flow(pilot)
        await typed(pilot, "slow")
        await shows(pilot, "Starting…")
        if back:
            await typed(pilot, f"/flow {OWN} do it")
            await shows(pilot, "Flow done")
            await typed(pilot, "/chat")
            await shows(pilot, "Starting…")
        await typed(pilot, "second")
        await typed(pilot, "third")
        await shows(pilot, "Starting…", "❯ second", "❯ third")

        held.starting.set()
        await until(pilot, lambda: "third" in " ".join(heard(workspace)), "the lines")
        drawn = await shows(pilot, "third", "✻ Worked for", "◉ Done")
        assert [drawn.count(f"❯ {one}") for one in ("slow", "second", "third")] == [
            1,
            1,
            1,
        ]
        assert drawn.index("❯ slow") < drawn.index("❯ second") < drawn.index("❯ third")


@pytest.mark.parametrize("queued", [False, True], ids=["alone", "with-a-line-waiting"])
async def test_a_chat_cleared_as_it_starts_gives_way_to_a_new_one(
    workspace: Path, monkeypatch: pytest.MonkeyPatch, *, queued: bool
) -> None:
    """And goes on where it is, with what was said to it, for /resume to list."""
    held = Chats().install(monkeypatch)
    held.starting, held.only = threading.Event(), "slow"
    said = ["slow", *(("and then",) if queued else ())]
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await opened(pilot)
        await typed(pilot, "slow")
        await shows(pilot, "Starting…")
        if queued:
            await typed(pilot, "and then")
        await typed(pilot, "/clear")
        await until(pilot, lambda: "slow" not in screen(app), "the chat to be left")
        assert "Starting…" not in screen(app)

        held.starting.set()
        await until(pilot, lambda: said[-1] in " ".join(heard(workspace)), "the lines")
        await typed(pilot, "fresh")
        drawn = await shows(pilot, "heard fresh", "◉ Done")
        assert "slow" not in drawn
        assert "and then" not in drawn
    lines = [line for one in heard(workspace) for line in one.split("\n\n")]
    assert lines == [*said, "fresh"]
    assert len(chats(workspace)) == 2


async def test_a_chat_left_as_it_opens_is_come_back_to_or_told_of_in_a_card(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    held = Chats().install(monkeypatch)
    held.starting, held.refusing, held.only = threading.Event(), True, "slow"
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await opened(pilot)
        await typed(pilot, "slow")
        await shows(pilot, "Starting…")
        app.starts_chat("quick", agent=RUNS, worktree=False)
        await shows(pilot, "heard quick", "◉ Done")

        held.starting.set()
        await until(pilot, lambda: len(app._notifications) == 1, "the card")  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]
        (card,) = app._notifications  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]
        assert (card.message, card.severity) == (
            "slow · no room to start",
            "error",
        )
        # In the card alone, and the chat gone on to goes on.
        app.clear_notifications()
        await typed(pilot, "more")
        assert "no room" not in await shows(pilot, "heard more", "◉ Done")
    assert heard(workspace) == ["quick", "more"]


async def test_ctrl_c_never_stops_a_chat_and_twice_leaves(workspace: Path) -> None:
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await opened(pilot)
        await typed(pilot, "wait for it")
        await shows(pilot, "still on it")

        await pilot.press(*"half")
        await pilot.press("ctrl+c")
        await until(pilot, lambda: "❯ half" not in screen(app), "the line to clear")
        await pilot.press("ctrl+c")
        await shows(pilot, "Press ctrl+c again to exit", "ctrl+c Again to exit")
        assert "stopping" not in screen(app)
        await typed(pilot, "still here")
        await shows(pilot, "heard wait for it then still here")

        await pilot.press("ctrl+c", "ctrl+c")

        await until(pilot, lambda: not app.is_running, "the interface to close")


async def test_a_chat_offers_no_monitor_or_views_and_stop_interrupts_its_turn(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked = Chats().install(monkeypatch).asked
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await opened(pilot)
        await typed(pilot, "wait for it")
        await shows(pilot, "still on it")

        await pilot.press("left")
        await pilot.press("tab")
        await pilot.press("shift+tab")
        await pilot.pause()
        assert not any(isinstance(one, Monitoring) for one in app.screen_stack)
        assert "reading" not in screen(app)

        await pilot.press(*"/st")
        await shows(pilot, "/stop", "Stop the turn, and go on with the chat")
        await pilot.press("ctrl+c")
        await typed(pilot, "/stop")

        # The turn alone: the chat is between turns, on its host, and goes on.
        await shows(pilot, "That turn was stopped.", "◉ Done")
        assert "topping the flow" not in screen(app)
        await typed(pilot, "/stop")
        await shows(pilot, "No turn is open, so there is nothing to stop")
        await typed(pilot, "go on")
        await shows(pilot, "go on", "◉ Done")
    assert [method for method, _ in asked].count("chat.stop") == 1
    assert len(chats(workspace)) == 1


async def test_clear_starts_another_chat_and_the_first_goes_on_to_go_back_to(
    workspace: Path,
) -> None:
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await opened(pilot)
        await typed(pilot, "wait for it")
        await shows(pilot, "still on it")

        await typed(pilot, "/clear")
        await shows(pilot, f"◉ {RUNS}")
        assert "still on it" not in screen(app)
        assert "stopping" not in screen(app)

        await typed(pilot, "again")
        await shows(pilot, "heard again", "◉ Done")
        assert len(started(workspace)) == 2  # a conversation of its own

        # Both going, each a chat of its own and neither an epic.
        first, _ = chats(workspace)
        assert epics(workspace) == []
        await typed(pilot, "/resume")
        await shows(pilot, "Resume chat", "wait for it")
        await opens(pilot, first.name)

        # Back in the first, as it stands, and talking to it.
        await shows(pilot, "still on it")
        await typed(pilot, "now")
        await shows(pilot, "heard wait for it then now")
    assert heard(workspace) == ["wait for it", "again", "now"]


@pytest.mark.usefixtures("bubblewrap")
async def test_an_ai_chan_conversation_is_not_among_the_chats_to_resume(
    workspace: Path,
) -> None:
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await opened(pilot)
        with Client.local() as hmz:
            hers = hmz.aichan.create(
                "hello there", scope="workspace", workspace=str(workspace), nous=RUNS
            )
        await until(pilot, lambda: len(chats(workspace)) == 1, "her chat")
        await typed(pilot, "again")
        await shows(pilot, "heard again", "◉ Done")
        await until(pilot, lambda: len(chats(workspace)) == 2, "the chat")
        # The first is hers, kept; and stays hers once her conversation is forgotten.
        _, second = chats(workspace)

        for forgotten in (False, True):
            if forgotten:
                with Client.local() as hmz:
                    hmz.aichan.forget(hers.id)
            await typed(pilot, "/resume")
            await on(pilot, Resumes)
            # The chat on the screen alone: hers is no chat to carry on from here.
            assert rows(app) == [second.name]
            await pilot.press("escape")
            await until(pilot, lambda: len(app.screen_stack) == 1, "the list to close")


@pytest.mark.usefixtures("folds_fast")
async def test_an_env_asked_of_a_chat_that_is_refused_opens_over_nothing_later(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    held = Chats().install(monkeypatch)
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await opened(pilot)
        await typed(pilot, "hello")
        await shows(pilot, "heard hello", "◉ Done")
        await typed(pilot, "/clear")
        await until(pilot, lambda: len(chats(workspace)) == 1, "the chat")
        (chat,) = chats(workspace)
        await until(pilot, lambda: bool((read(chat) or Ran(chat)).ended), "it to fold")
        await typed(pilot, "/resume")
        await shows(pilot, "Resume chat", "hello")
        await opens(pilot, chat.name)
        await shows(pilot, "Say something to continue")

        # Bringing it up for its environment is refused, and said so.
        held.starting, held.refusing = threading.Event(), True
        held.starting.set()
        await typed(pilot, "/env")
        await shows(pilot, "no room to start")

        # The next line still carries that chat on, and no sheet opens over it uninvited.
        held.starting = None
        await typed(pilot, "more")
        await shows(pilot, "heard more", "◉ Done")
        await pilot.pause(0.5)
        assert not isinstance(app.screen, Envs)
    assert [one["resume"] for one in held.started()] == [None, chat.name, chat.name]


@pytest.mark.usefixtures("bubblewrap")
@pytest.mark.parametrize("back", ["/chat", "/resume"])
async def test_the_chat_had_before_an_ai_chan_conversation_is_come_back_to(
    workspace: Path, back: str
) -> None:
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await chatting(pilot, "hello")
        (chat,) = chats(workspace)
        with looked_at(workspace), Client.local() as hmz:
            hers = hmz.aichan.create(
                "hi there", scope="workspace", workspace=str(workspace), nous=RUNS
            )
            app.follows_ai(asdict(hers))
            await shows(pilot, "Ai-chan#1")
            await typed(pilot, "/clear")
            await until(pilot, lambda: "Ai-chan#1" not in screen(app), "her to be left")
            assert "heard hello" not in screen(app)

            await typed(pilot, back)
            if back == "/resume":
                await shows(pilot, "Resume chat", "hello")
                await opens(pilot, chat.name)
            drawn = await shows(pilot, "❯ hello", "heard hello", "◉ Done")
        assert "already open" not in drawn
        assert app.chat_followed() == chat.name
        await typed(pilot, "more")
        await shows(pilot, "heard more", "◉ Done")
        # And there, it is on the screen already.
        await typed(pilot, "/chat")
        await shows(pilot, "The chat is already open.")


@pytest.mark.usefixtures("folds_fast")
async def test_a_chat_folded_away_is_carried_on_by_resume_as_the_same_chat(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked = Chats().install(monkeypatch).asked
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await opened(pilot)
        await typed(pilot, "hello")
        await shows(pilot, "heard hello", "◉ Done")
        await typed(pilot, "/clear")
        await until(pilot, lambda: len(chats(workspace)) == 1, "the chat")
        (chat,) = chats(workspace)
        await until(pilot, lambda: bool((read(chat) or Ran(chat)).ended), "it to fold")
        # Its session as Claude Code logs one, which the stand-in writes only the half of.
        (session,) = (read(chat) or Ran(chat)).sessions
        claude_logged(chat / "sessions" / "claude", workspace, session.ident, 0)

        # Listed by the daemon, by its title, and not among the epics.
        await typed(pilot, "/resume")
        await shows(pilot, "Resume chat", "hello")
        await opens(pilot, chat.name)
        await shows(pilot, "Say something to continue")
        # Drawn with what was said in it, above what carries it on.
        drawn = screen(app)
        assert (
            drawn.index("❯ fix the bug")
            < drawn.index("⏺ fixed" if sys.platform == "darwin" else "● fixed")
            < drawn.index("Say something to continue")
        )

        # Its environment opens with nothing said: no host holding it is no reason not to.
        await typed(pilot, "/env")
        await on(pilot, Envs)
        await shows(pilot, "Environments", "workspace")
        await pilot.press("escape")
        await until(pilot, lambda: len(app.screen_stack) == 1, "the sheet to close")
        assert (read(chat) or Ran(chat)).reopened == ""

        await typed(pilot, "more")
        await shows(pilot, "heard more", "◉ Done")
        assert "could not be carried on" not in screen(app)

    # One conversation, so one chat and no epic, carried on by its id, and the agent's
    # session carried on.
    assert chats(workspace) == [chat]
    assert epics(workspace) == []
    listed = [said for method, said in asked if method == "chat.list"]
    assert listed == [{"offset": 0, "limit": 200}]
    starts = [said for method, said in asked if method == "chat.start"]
    assert [one["resume"] for one in starts] == [None, chat.name]
    # Carried on with nothing said, for its environment; what was said then was said to it.
    assert starts[1]["task"] == ""
    began, carried = started(workspace)
    session = began[began.index("--session-id") + 1]
    assert carried[carried.index("--resume") + 1] == session
    assert "--fork-session" in carried


async def test_exit_leaves_a_chat_without_asking(workspace: Path) -> None:
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await opened(pilot)
        await typed(pilot, "wait for it")
        await shows(pilot, "still on it")

        await typed(pilot, "/exit")

        await until(pilot, lambda: not app.is_running, "the interface to close")


async def chatting(
    pilot: Pilot[None], said: str = "hello", *, runs: str = RUNS
) -> None:
    """Starts a chat on one line, and waits for its turn to be done."""
    await opened(pilot, runs)
    await typed(pilot, said)
    await shows(pilot, f"heard {said}", "◉ Done")


async def test_quit_leaves_a_chat_as_exit_does(workspace: Path) -> None:
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await chatting(pilot)

        await typed(pilot, "/quit")

        await until(pilot, lambda: not app.is_running, "the interface to close")


async def test_a_flow_started_from_a_chat_leaves_it_going_and_chat_brings_it_back(
    workspace: Path,
) -> None:
    own_flow(workspace)
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await set_up_own_flow(pilot)
        await chatting(pilot)

        await typed(pilot, f"${OWN} do it")

        # The flow on the screen, on the workspace's own host, and run to its end.
        await until(pilot, (workspace / "said.txt").exists, "the flow to write")
        await shows(pilot, "Flow done")
        assert "heard hello" not in screen(app)

        await typed(pilot, "/chat")

        await shows(pilot, "heard hello", "◉ Done")
        await typed(pilot, "/chat")
        await shows(pilot, "The chat is already open.")
        await typed(pilot, "more")
        await shows(pilot, "heard more")
    assert (workspace / "said.txt").read_text() == "started: heard do it\n"


async def test_a_line_said_after_a_flow_ends_goes_back_to_the_chat(
    workspace: Path,
) -> None:
    own_flow(workspace)
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await set_up_own_flow(pilot)
        await chatting(pilot)
        await typed(pilot, f"/flow {OWN} do it")
        await shows(pilot, "Flow done")

        await typed(pilot, "and now")

        await shows(pilot, "heard and now")
    # One flow, one chat: nothing said after the flow started another of either.
    assert heard(workspace) == ["hello", "do it", "and now"]


@pytest.mark.parametrize("back", [False, True])
async def test_a_line_said_after_a_flow_ends_goes_to_the_chat_that_opens_still(
    workspace: Path, monkeypatch: pytest.MonkeyPatch, *, back: bool
) -> None:
    held = Chats().install(monkeypatch)
    held.starting, held.only = threading.Event(), "slow"
    own_flow(workspace)
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await set_up_own_flow(pilot)
        await typed(pilot, "slow")
        await shows(pilot, "Starting…")
        await typed(pilot, f"/flow {OWN} do it")
        await shows(pilot, "Flow done")

        if back:
            await typed(pilot, "/chat")
            await shows(pilot, "Starting…")
        await typed(pilot, "and now")
        await shows(pilot, "Starting…", "and now")
        held.starting.set()

        await until(pilot, lambda: "and now" in " ".join(heard(workspace)), "the line")
        await shows(pilot, "◉ Done")
    said = [line for one in heard(workspace) for line in one.split("\n\n")]
    assert said == ["do it", "slow", "and now"]
    assert [one["task"] for one in held.started()] == ["slow"]


async def test_flow_with_a_task_starts_a_flow_set_up_at_once(workspace: Path) -> None:
    own_flow(workspace)
    async with Humanize().run_test(size=SIZE) as pilot:
        await set_up_own_flow(pilot)

        await typed(pilot, f"/flow {OWN} do it")

        await until(pilot, (workspace / "said.txt").exists, "the flow to write")
    assert heard(workspace) == ["do it"]


async def test_a_dollar_skill_is_said_to_the_chat_as_its_harness_takes_it(
    workspace: Path,
) -> None:
    async with Humanize().run_test(size=SIZE) as pilot:
        await chatting(pilot)

        await typed(pilot, "$review the diff")

        await shows(pilot, "heard $review the diff")
    assert heard(workspace)[-1] == "$review the diff"


async def test_a_dollar_name_is_the_skill_whatever_the_chats_preference(
    codex: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    chats = Chats().install(monkeypatch)
    own_flow(codex)
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await chatting(pilot, runs=CODEX_RUNS)
        await typed(pilot, "/prefer")
        await shows(pilot, "native, from the settings file")

        await typed(pilot, "$rlar go")
        await shows(pilot, "heard $rlar go")

        await typed(pilot, "/prefer flow")
        await shows(pilot, "runs the flow where it names both, in this chat")
        # Recorded by the chat's host, for the chat on the screen.
        (set_,) = [said for method, said in chats.asked if method == "chat.set"]
        assert set_["prefer"] == "flow"
        assert str(set_["slot"]).startswith("chat:")

        # A flow is named by a path or an id, never by a skill's name: the skill still.
        await typed(pilot, "$rlar again")
        await shows(pilot, "heard $rlar again")

        # A path after `$` is the flow: not set up here, so its menu, holding the task.
        await typed(pilot, f"${OWN} go")
        await on(pilot, Flows)
        await leaves(pilot, saving=False)
        await shows(pilot, "The flow is not set up, and nothing started.")
        await typed(pilot, "/prefer")
        await shows(pilot, "flow, from this chat")
    assert heard(codex).count("$rlar go") == 1
    assert heard(codex).count("$rlar again") == 1
    assert not [one for one in heard(codex) if OWN in one]


@pytest.mark.usefixtures("folds_fast")
async def test_a_preference_set_for_one_chat_is_not_another_carried_on_after_it(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked = Chats().install(monkeypatch).asked
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await opened(pilot)
        await typed(pilot, "first")
        await shows(pilot, "heard first", "◉ Done")
        await typed(pilot, "/clear")
        await until(pilot, lambda: len(chats(workspace)) == 1, "the chat")
        (first,) = chats(workspace)
        await until(
            pilot, lambda: bool((read(first) or Ran(first)).ended), "it to fold"
        )

        # Set before the second chat starts, so it is started with it.
        await typed(pilot, "/prefer flow")
        await shows(pilot, "runs the flow where it names both, in this chat")
        await typed(pilot, "second")
        await shows(pilot, "heard second", "◉ Done")

        await typed(pilot, "/resume")
        await shows(pilot, "Resume chat", "first")
        await opens(pilot, first.name)
        await shows(pilot, "Say something to continue")
        # The first chat's, which was never given one of its own.
        await typed(pilot, "/prefer")
        await shows(pilot, "native, from the settings file")
        await typed(pilot, "more")
        await shows(pilot, "heard more", "◉ Done")

    starts = [said for method, said in asked if method == "chat.start"]
    assert [one["prefer"] for one in starts] == [None, "flow", None]
    assert starts[-1]["resume"] == first.name
    assert (read(first) or Ran(first)).prefer == ""


@pytest.mark.usefixtures("folds_fast")
async def test_a_chat_carried_on_keeps_the_preference_set_for_it(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked = Chats().install(monkeypatch).asked
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await opened(pilot)
        await typed(pilot, "/prefer flow")
        await shows(pilot, "runs the flow where it names both, in this chat")
        await typed(pilot, "first")
        await shows(pilot, "heard first", "◉ Done")
        await typed(pilot, "/clear")
        await until(pilot, lambda: len(chats(workspace)) == 1, "the chat")
        (first,) = chats(workspace)
        await until(
            pilot, lambda: bool((read(first) or Ran(first)).ended), "it to fold"
        )
        await typed(pilot, "/prefer")
        await shows(pilot, "native, from the settings file")

        await typed(pilot, "/resume")
        await shows(pilot, "Resume chat", "first")
        await opens(pilot, first.name)
        await shows(pilot, "Say something to continue")
        # Its own, as the chat records it, before a word carries it on and after.
        await typed(pilot, "/prefer")
        await shows(pilot, "flow, from this chat")
        await typed(pilot, "more")
        await shows(pilot, "heard more", "◉ Done")
        said = screen(app).count("flow, from this chat")
        await typed(pilot, "/prefer")
        await until(
            pilot,
            lambda: screen(app).count("flow, from this chat") == said + 1,
            "its preference said again",
        )

    starts = [said for method, said in asked if method == "chat.start"]
    # Said once, to the chat it was set for: the chat keeps it from there on.
    assert [one["prefer"] for one in starts] == ["flow", None]
    assert (read(first) or Ran(first)).prefer == "flow"


def _harness_session(tmp_path: Path, workspace: Path, ident: str, said: str) -> Path:
    """A session the stand-in `claude` had of its own in the workspace, as it logs one."""
    workspace = workspace.resolve()
    plain = "".join(one if one.isalnum() else "-" for one in str(workspace))
    log = tmp_path / "claude-home" / "projects" / plain / f"{ident}.jsonl"
    log.parent.mkdir(parents=True, exist_ok=True)
    rows: list[dict[str, Any]] = [
        {
            "type": "user",
            "cwd": str(workspace),
            "timestamp": "2026-01-01T00:00:00+00:00",
            "message": {"role": "user", "content": said},
        },
        {
            "type": "assistant",
            "cwd": str(workspace),
            "timestamp": "2026-01-01T00:00:05+00:00",
            "message": {"model": MODEL, "role": "assistant", "content": []},
        },
    ]
    log.write_text("".join(json.dumps(one) + "\n" for one in rows))
    return log


@pytest.mark.usefixtures("folds_fast")
async def test_a_harness_session_is_offered_on_resume_where_set_and_goes_on_as_a_chat(
    workspace: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ident = "0b0b0b0b-1111-4222-8333-444444444444"
    log = _harness_session(tmp_path, workspace, ident, "the word is guava")
    before = log.read_bytes()
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await opened(pilot)
        await typed(pilot, "first")
        await shows(pilot, "heard first", "◉ Done")

        # Not listed until the setting says so: only the chats of Humanize's own are.
        await typed(pilot, "/resume")
        await on(pilot, Resumes)
        (mine,) = chats(workspace)
        assert rows(app) == [mine.name]
        await pilot.press("escape")
        await until(pilot, lambda: len(app.screen_stack) == 1, "the list to close")

        Settings().harness_sessions = True
        await typed(pilot, "/resume")
        await shows(
            pilot, "Resume chat", "the word is guava", "claude session, read-only"
        )
        # After the chats, and read-only: its row has no menu.
        listing = await on(pilot, Resumes)
        assert rows(app) == [mine.name, f"harness:claude:{ident}"]
        await onto(pilot, f"harness:claude:{ident}")
        assert listing.menu() is None
        await opens(pilot, f"harness:claude:{ident}")
        await shows(pilot, "Say something to continue")
        await typed(pilot, "more")
        await shows(pilot, "heard more", "◉ Done")

    made = [ran for at in chats(workspace) if (ran := read(at)) and ran.adopted]
    assert [(one.adopted, one.title) for one in made] == [
        (f"claude:{ident}", "the word is guava")
    ]
    assert log.read_bytes() == before
    assert heard(workspace) == ["first", "more"]


def _opencode_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, workspace: Path
) -> Path:
    """A session of an `opencode` that is only a name on PATH, in the database it keeps."""
    stub = tmp_path / "bin" / "opencode"
    stub.write_text("#!/bin/sh\n")
    stub.chmod(0o755)
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "share"))
    store = tmp_path / "share" / "opencode" / "opencode.db"
    store.parent.mkdir(parents=True)
    with sqlite3.connect(store) as held:
        held.execute(
            "create table session (id, parent_id, directory, title, time_created, "
            "time_updated)"
        )
        held.execute(
            "insert into session values ('ses_1', null, ?, 'The word is plum', 1, 2)",
            (str(workspace.resolve()),),
        )
    held.close()
    return store


async def test_a_harness_session_that_cannot_be_continued_says_so_and_is_refused(
    workspace: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = _opencode_session(tmp_path, monkeypatch, workspace)
    before = store.read_bytes()
    Settings().harness_sessions = True
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await opened(pilot)

        await typed(pilot, "/resume")
        await shows(
            pilot,
            "The word is plum",
            "opencode session, read-only; it cannot be continued in a chat",
        )
        await on(pilot, Resumes)
        assert rows(app) == ["harness:opencode:ses_1"]
        await opens(pilot, "harness:opencode:ses_1")

        await shows(pilot, "A session of opencode cannot be continued in a chat.")

    assert chats(workspace) == []
    assert store.read_bytes() == before


async def test_prefer_is_refused_an_argument_it_does_not_take(workspace: Path) -> None:
    async with Humanize().run_test(size=SIZE) as pilot:
        await opened(pilot)

        await typed(pilot, "/prefer neither")

        await shows(pilot, "`/prefer` takes `native` or `flow`")


async def test_a_shell_line_and_what_it_printed_are_drawn_as_a_shell_draws_them(
    workspace: Path,
) -> None:
    (workspace / PRINTED).touch()
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await chatting(pilot)

        await typed(pilot, "!ls")

        drawn = await shows(pilot, "!ls", f"⎿  {PRINTED}")
        assert "❯ !ls" not in drawn
        assert drawn.count("!ls") == 1
    # Run for the chat rather than said to its assistant.
    assert "!ls" not in heard(workspace)


async def test_a_command_only_the_harness_interface_serves_is_refused(
    workspace: Path,
) -> None:
    async with Humanize().run_test(size=SIZE) as pilot:
        await chatting(pilot)

        await typed(pilot, "/config")

        await shows(
            pilot, "/config is served only by the harness's own interactive interface"
        )
        await typed(pilot, "/nonsense")
        await shows(pilot, "no such command: /nonsense")
    assert heard(workspace) == ["hello"]


async def test_a_slash_line_is_said_as_text_before_the_harness_has_said_its_catalogue(
    workspace: Path,
) -> None:
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await chatting(pilot, "/nonsense please")

        assert "no such command" not in screen(app)
    assert heard(workspace) == ["/nonsense please"]


async def test_a_slash_line_is_said_as_text_to_a_harness_with_no_catalogue(
    tmp_path: Path, workspace: Path
) -> None:
    install_plain(tmp_path / "bin")
    Settings().chat_agent = Runs(PLAIN)
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await chatting(pilot, runs=PLAIN)

        await typed(pilot, "/nonsense please")

        await shows(pilot, "heard /nonsense please")
        assert "no such command" not in screen(app)
    assert plainly(workspace)[1] == ["hello", "/nonsense please"]


async def test_a_harness_command_is_said_to_the_chat(workspace: Path) -> None:
    async with Humanize().run_test(size=SIZE) as pilot:
        await chatting(pilot)

        await typed(pilot, "/compact")

        await shows(pilot, "heard /compact")


#: A flow the catalogue lists, by its id.
LISTED = "github.com/humanfia/flows/rlar"


async def test_the_chats_skills_and_the_flows_are_offered_and_told_apart(
    codex: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # What `catalog.list` answers, which no test fetches: the flows are offered from it.
    monkeypatch.setattr(complete, "_flows", lambda: (LISTED,))
    async with Humanize().run_test(size=SIZE) as pilot:
        await chatting(pilot, runs=CODEX_RUNS)

        await pilot.press("$")

        drawn = await shows(
            pilot,
            "skill · Review the change",
            "skill · A skill of the flow's name",
            f"${LISTED}",
        )
        # The skills the chat's harness has, then the flows, each said for what it is: a
        # skill's name is no flow's, whatever flow it shares it with.
        assert re.search(rf"\${re.escape(LISTED)} +flow\b", drawn), drawn
        assert "skill and flow" not in drawn
        assert drawn.index("$review") < drawn.index("$rlar") < drawn.index(f"${LISTED}")


def looked_at(workspace: Path) -> Link:
    """Looks at the one chat going from elsewhere, so that it does not fold away meanwhile.

    One that nobody looks at for a minute does, which a busy machine takes over a test: it is
    then drawn from its session's log, which the stand-in does not write.
    """
    (slot,) = [one.slot for one in local.daemons() if one.slot.startswith("chat:")]
    return local.attach("sdk", workspace=workspace, slot=slot)


async def test_resume_in_a_chat_carries_on_an_earlier_one(workspace: Path) -> None:
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await chatting(pilot, "first")
        with looked_at(workspace):
            await typed(pilot, "/clear")
            await chatting(pilot, "second")

            await typed(pilot, "/resume")
            await shows(pilot, "Resume chat", "first")
            first, second = chats(workspace)
            # Newest first, the one on the screen among them as the one already had.
            assert rows(app) == [second.name, first.name]
            await opens(pilot, first.name)

            await shows(pilot, "heard first")
        await typed(pilot, "more")
        await shows(pilot, "heard more")
    # Carried on as the chat it is: no third.
    assert chats(workspace) == [first, second]


async def picked_as_it_folds(
    pilot: Pilot[None],
    workspace: Path,
    folding: threading.Event,
    picking: threading.Event | None = None,
) -> Path:
    """Picks the first of two chats on `/resume`, its host gone since the list was opened.

    `picking` is set just before it is picked.
    """
    await chatting(pilot, "one")
    (chat,) = chats(workspace)
    (session,) = (read(chat) or Ran(chat)).sessions
    await typed(pilot, "/clear")
    await chatting(pilot, "other")
    await typed(pilot, "/resume")
    await shows(pilot, "Resume chat", "one")
    folding.set()
    await until(pilot, lambda: bool((read(chat) or Ran(chat)).ended), "it to fold")
    claude_logged(chat / "sessions" / "claude", workspace, session.ident, 0)
    await onto(pilot, chat.name)
    if picking is not None:
        picking.set()
    await pilot.press("enter")
    return chat


async def test_a_chat_that_folds_as_the_list_is_open_is_drawn_and_carried_on(
    workspace: Path, folding: threading.Event
) -> None:
    async with Humanize().run_test(size=SIZE) as pilot:
        chat = await picked_as_it_folds(pilot, workspace, folding)

        drawn = await shows(pilot, "❯ fix the bug", "Say something to continue")
        assert "folded away" not in drawn
        await typed(pilot, "more")
        await shows(pilot, "heard more", "◉ Done")
    assert heard(workspace) == ["one", "other", "more"]
    first, _ = chats(workspace)
    assert first == chat


@pytest.mark.parametrize("queued", [False, True], ids=["after", "queued"])
async def test_a_chat_another_host_holds_by_now_is_followed_there(
    workspace: Path,
    folding: threading.Event,
    monkeypatch: pytest.MonkeyPatch,
    *,
    queued: bool,
) -> None:
    held = Chats().install(monkeypatch)
    held.starting, held.only = threading.Event(), "again"
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        chat = await picked_as_it_folds(pilot, workspace, folding)
        await shows(pilot, "Say something to continue")
        # Taken up from elsewhere meanwhile, as the page does where its permission is set.
        folding.clear()
        made = await asyncio.to_thread(
            _rpc,
            LOCAL_DAEMON,
            "chat.start",
            {"workspace": str(workspace), "resume": chat.name, "task": ""},
            writes=True,
        )

        await typed(pilot, "again")
        if queued:
            await typed(pilot, "more")
        held.starting.set()
        if not queued:
            await shows(pilot, "❯ again", "heard again", "◉ Done")
            await typed(pilot, "more")

        # `more` on its own, or put into the turn of `again`.
        await until(pilot, lambda: "more" in " ".join(heard(workspace)), "the line")
        drawn = await shows(pilot, "❯ again", "❯ more", "more", "◉ Done")
        assert "Starting…" not in drawn
        assert "no chat is going here" not in drawn
        assert app.chat_followed() == chat.name
    assert made["slot"] not in [one["slot"] for one in held.started()]
    said = [line for one in heard(workspace) for line in one.split("\n\n")]
    assert said == ["one", "other", "again", "more"]
    assert len(chats(workspace)) == 2


async def test_a_line_typed_as_a_chat_that_folded_is_gone_back_to_carries_it_on(
    workspace: Path, folding: threading.Event
) -> None:
    async with Humanize().run_test(size=SIZE) as pilot:
        chat = await picked_as_it_folds(pilot, workspace, folding)
        # Before its host has been found gone, which is tried for more than a second.
        await typed(pilot, "more")

        drawn = await shows(pilot, "❯ more", "heard more", "◉ Done")
        assert "folded away" not in drawn
    assert heard(workspace) == ["one", "other", "more"]
    assert len(chats(workspace)) == 2
    assert chat in chats(workspace)


@pytest.mark.parametrize("at", ["reached", "read"])
async def test_a_chat_cleared_as_it_is_gone_back_to_gives_way_to_a_new_one(
    workspace: Path,
    folding: threading.Event,
    monkeypatch: pytest.MonkeyPatch,
    at: str,
) -> None:
    holding, begun, goes = threading.Event(), threading.Event(), threading.Event()
    reaches, rpc = inspect.getattr_static(Humanize, "_reaches"), _rpc

    def holds() -> None:
        if holding.is_set():
            begun.set()
            goes.wait()

    def reached(app: Humanize, slot: str, *there: Any) -> object:
        if at == "reached" and not begun.is_set():
            holds()
        return reaches(app, slot, *there)

    def asked(daemon: str, method: str, *said: Any, **given: Any) -> Any:
        if at == "read" and method == "chat.get":
            holds()
        return rpc(daemon, method, *said, **given)

    monkeypatch.setattr(Humanize, "_reaches", reached)
    monkeypatch.setattr(interface_chats, "_rpc", asked)
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        try:
            await picked_as_it_folds(pilot, workspace, folding, holding)
            await until(pilot, begun.is_set, "the chat to be gone back to")
            await typed(pilot, "/clear")
        finally:
            goes.set()
        # Whatever was asked of the hosts before the line is typed has been, and drawn.
        settled = threading.Event()
        app._requests.put(settled.set)  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]
        await until(pilot, settled.is_set, "the hosts to be reached")
        await until(
            pilot,
            lambda: not any(one.group == "said" for one in app.workers),
            "the chat to have been read",
        )
        await pilot.pause()

        drawn = screen(app)
        assert "folded away" not in drawn
        assert "Say something to continue" not in drawn
        await typed(pilot, "fresh")
        await shows(pilot, "heard fresh", "◉ Done")
    assert heard(workspace) == ["one", "other", "fresh"]
    assert len(chats(workspace)) == 3


async def test_a_chat_whose_host_refuses_the_interface_is_said_so_once(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with Humanize().run_test(size=SIZE) as pilot:
        await chatting(pilot, "one")
        (chat,) = chats(workspace)
        await typed(pilot, "/clear")
        await chatting(pilot, "other")
        tried: list[str] = []

        def refuses(_: Humanize, slot: str, *__: object) -> None:
            tried.append(slot)
            raise OSError("no way in")

        monkeypatch.setattr(Humanize, "_reaches", refuses)
        await typed(pilot, "/resume")
        await shows(pilot, "Resume chat", "one")
        await opens(pilot, chat.name)

        # Held still, so there is nothing else to draw it from: not tried again and again.
        assert (await shows(pilot, "no way in")).count("no way in") == 1
        await pilot.pause(1)
        assert len(tried) == 1


async def test_a_chat_gone_back_to_is_drawn_with_every_line_said_in_it(
    workspace: Path,
) -> None:
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await chatting(pilot, "one")
        await typed(pilot, "two")
        await shows(pilot, "heard two")
        await ended(pilot, 2)
        with looked_at(workspace):
            await typed(pilot, "/clear")
            await chatting(pilot, "other")

            await typed(pilot, "/resume")
            await shows(pilot, "Resume chat", "one")
            first, _ = chats(workspace)
            await opens(pilot, first.name)

            drawn = await shows(pilot, "heard one", "heard two")
    assert drawn.index("❯ one") < drawn.index("heard one") < drawn.index("❯ two")
    assert drawn.index("❯ two") < drawn.index("heard two")


async def test_a_line_another_frontend_says_in_a_chat_is_drawn_in_it(
    workspace: Path,
) -> None:
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await chatting(pilot, "one")
        (slot,) = [one.slot for one in local.daemons() if one.slot.startswith("chat:")]
        link = local.attach("sdk", workspace=workspace, slot=slot)
        try:
            link.chat_say("from elsewhere")

            drawn = await shows(pilot, "heard from elsewhere")
        finally:
            link.close()
        assert drawn.index("❯ from elsewhere") < drawn.index("heard from elsewhere")
        # And one typed here is drawn once, as it was typed.
        await typed(pilot, "two")
        drawn = await shows(pilot, "heard two", "◉ Done")
    assert drawn.count("❯ two") == 1


async def test_a_line_typed_as_the_agent_finishes_is_answered_after_it(
    workspace: Path,
) -> None:
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await opened(pilot)
        # Answered, and the turn not over until the next line has been put to it: where a line
        # typed as the agent finishes lands.
        await typed(pilot, "finish one")
        await shows(pilot, "heard finish one", "Running…")
        await typed(pilot, "two")
        await shows(pilot, "heard two")
        # Put to the turn its agent was done with, which took nothing: it is answered after.
        await until(pilot, lambda: "✻ Worked for" in screen(app), "its end")
        await typed(pilot, "three")
        drawn = await shows(pilot, "heard three")
    # And the turn after is answered as itself.
    assert "without acknowledging" not in drawn
    assert drawn.count("❯ two") == 1
    assert (
        drawn.index("heard two") < drawn.index("❯ three") < drawn.index("heard three")
    )
    assert heard(workspace) == ["finish one", "two", "three"]
