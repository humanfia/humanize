"""`hmz.tui.app`: the interface as it stands before it is mounted, with nothing running."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
from pydantic import BaseModel
from textual.app import App
from textual.binding import Binding

from hmz.tui.app import Humanize
from hmz.tui.history import History
from hmz.tui.interface import state
from hmz.tui.interface.prompt import Editor
from hmz.tui.model.flows import Declaration, EnvRole
from hmz.tui.pick import flowsetup
from hmz.tui.pick.flowsetup import Declared

if TYPE_CHECKING:
    from collections.abc import Callable


@dataclass
class _Opened:
    """What the interface asked of everything around it while it opened.

    `kept` is what the daemon answers `settings.get` with, and `remembered` what it answers
    `flows.get` with under `remembered`, by flow; `asked` the flows it was asked about.
    """

    kept: dict[str, Any] = field(default_factory=dict[str, Any])
    remembered: dict[str, dict[str, Any]] = field(
        default_factory=dict[str, dict[str, Any]]
    )
    asked: list[str] = field(default_factory=list[str])
    declared: list[str] = field(default_factory=list[str])


@pytest.fixture
def opened(monkeypatch: pytest.MonkeyPatch) -> _Opened:
    """The flows and the agents, as the interface finds them, all stood in for."""
    held = _Opened()

    def declaration(flow: str, daemon: str | None = None) -> str:
        del daemon
        held.declared.append(flow)
        return "not loaded here"

    def told(flow: str) -> Declaration:
        held.asked.append(flow)
        return Declaration(flow, remembered=held.remembered.get(flow, {}))

    # A load: `flows.get` with `load`, which fetches the flow and runs its code.
    monkeypatch.setattr(flowsetup, "declaration", declaration)

    def kept_here(workspace: str, flow: str | None = None) -> dict[str, Any]:
        del workspace
        if flow is not None:
            return {**held.kept, "remembered": held.remembered.get(flow, {})}
        return dict(held.kept)

    monkeypatch.setattr(state, "kept_here", kept_here)
    monkeypatch.setattr(state, "told", told)

    monkeypatch.delenv("TEXTUAL_THEME", raising=False)
    return held


@pytest.fixture
def humanize(opened: _Opened) -> Humanize:
    return Humanize()


def test_the_interface_is_an_app_without_a_command_palette() -> None:
    assert issubclass(Humanize, App)
    assert Humanize.ENABLE_COMMAND_PALETTE is False


@pytest.mark.parametrize(
    ("key", "action"),
    [("ctrl+c", "interrupt"), ("ctrl+q", "exit"), ("left", "monitor")],
)
def test_its_own_keys_are_bound(key: str, action: str) -> None:
    bound = [one for one in Humanize.BINDINGS if isinstance(one, Binding)]

    assert any((one.key, one.action) == (key, action) for one in bound)


def test_it_opens_on_what_this_workspace_was_last_set_up_to_run_and_loads_none_of_it(
    opened: _Opened,
) -> None:
    opened.kept["flow"] = "./rlar"
    opened.remembered["./rlar"] = {
        "agents": {"coder": "claude/opus:high"},
        "envs": {"workspace": "local"},
        "budget": {"cost": 5.0},
        "profile_flow": True,
        "backup": ["origin"],
    }

    Humanize()

    # Read off what its hmz.toml says and what was kept for it; nothing of it fetched or run.
    assert opened.declared == []
    assert opened.asked == ["./rlar"]


def test_with_nothing_remembered_no_flow_is_read(opened: _Opened) -> None:
    humanize = Humanize()

    assert opened.declared == []
    assert humanize.chatting()


def test_it_opens_on_a_chat_with_the_chat_agent_remembered(opened: _Opened) -> None:
    opened.kept |= {"flow": "./rlar", "chat": "claude/opus:high"}

    humanize = Humanize()

    # On the chat, whatever flow is held ready.
    assert humanize.chatting()
    assert opened.declared == []


def test_a_flow_and_agents_handed_over_win_over_what_was_remembered(
    opened: _Opened,
) -> None:
    opened.kept["flow"] = "./rlar"
    opened.remembered["./review"] = {"agents": {"coder": "claude/opus:high"}}

    Humanize(flow="./review", agents={})

    assert opened.declared == []
    assert opened.asked == ["./review"]


def test_it_keeps_what_was_typed_here_before(humanize: Humanize) -> None:
    assert isinstance(humanize.history, History)


@pytest.mark.parametrize(
    ("environ", "theme"),
    [
        ({}, "humanfia-dark"),
        ({"COLORFGBG": "0;15"}, "humanfia-light"),
        ({"COLORFGBG": "15;0"}, "humanfia-dark"),
        ({"NO_COLOR": "1"}, "terminal"),
        ({"TEXTUAL_THEME": "nord"}, "nord"),
        ({"TEXTUAL_THEME": "terminal"}, "terminal"),
        ({"TEXTUAL_THEME": "nord", "NO_COLOR": "1"}, "nord"),
        ({"TEXTUAL_THEME": "no-such-theme"}, "humanfia-dark"),
    ],
)
def test_it_is_drawn_in_humanfias_colours_unless_asked_otherwise(
    opened: _Opened,
    monkeypatch: pytest.MonkeyPatch,
    environ: dict[str, str],
    theme: str,
) -> None:
    for name in ("TEXTUAL_THEME", "NO_COLOR", "COLORFGBG"):
        monkeypatch.delenv(name, raising=False)
    for name, value in environ.items():
        monkeypatch.setenv(name, value)

    assert Humanize().theme == theme


@pytest.mark.parametrize(
    ("chosen", "theme"), [("", "terminal"), ("nord", "nord"), ("gone", "terminal")]
)
def test_no_color_asked_for_draws_as_the_variable_does_and_does_not_set_it(
    opened: _Opened, monkeypatch: pytest.MonkeyPatch, chosen: str, theme: str
) -> None:
    def drawn(app: Humanize) -> tuple[object, ...]:
        filters = [type(one) for one in app.get_line_filters()]
        return app.theme, app.no_color, filters, app.error_console.no_color

    monkeypatch.setenv("TEXTUAL_THEME", chosen)
    monkeypatch.delenv("NO_COLOR", raising=False)
    coloured = drawn(Humanize())
    asked = drawn(Humanize(no_color=True))
    assert "NO_COLOR" not in os.environ
    monkeypatch.setenv("NO_COLOR", "1")

    assert asked == drawn(Humanize()) == drawn(Humanize(no_color=True)) != coloured
    assert asked[0] == theme


@pytest.mark.parametrize(
    ("ask", "answer"),
    [
        (Humanize.flow_running, False),
        (Humanize.nothing_to_resume, False),
        (Humanize.in_btw, False),
        (Humanize.leaves_btw, False),
        # On a chat with no turn open, as its host would refuse it.
        (Humanize.refused_stop, "No turn is open, so there is nothing to stop."),
        (Humanize.refused_resume, ""),
        (Humanize.refused_chat, "The chat is already open."),
        (Humanize.refused_prefer, ""),
    ],
)
def test_with_nothing_running_the_command_table_reads_as_much(
    humanize: Humanize, ask: Callable[[Humanize], object], answer: object
) -> None:
    assert ask(humanize) == answer


def test_a_run_picked_up_works_where_its_own_environment_was_put(
    humanize: Humanize, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A `LocalEnv` role given a place is given it again; a role no longer there is not."""
    said: dict[str, Any] = {}

    def asks(_what: str, **given: Any) -> None:
        said.update(given)

    stood: dict[str, Any] = {
        "_asks": asks,
        "_draw": lambda: None,
        "_flow_named": "loop",
        "_declared": Declared((), (EnvRole("box"),), BaseModel, own=("here", "docs")),
        "_envs": {"box": "local/a", "here": "ssh@lab/b", "gone": "local/c"},
    }
    for name, stands in stood.items():
        monkeypatch.setattr(humanize, name, stands)

    humanize._flow("go on", resume=Path("20260101T000000.000Z-ab"))  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]

    assert said["envs"] == {"box": "local/a", "here": "ssh@lab/b"}


@pytest.mark.parametrize("action", ["flow", "settings", "stop", "interrupt"])
def test_keys_that_mean_the_same_anywhere_are_always_live(
    humanize: Humanize, action: str
) -> None:
    assert humanize.check_action(action, ()) is True


def test_what_was_sent_is_carried_by_the_message() -> None:
    assert Editor.Sent("fix the bug").text == "fix the bug"


def test_the_editor_sends_on_enter_and_breaks_the_line_on_shift_enter() -> None:
    bound = {
        (one.key, one.action) for one in Editor.BINDINGS if isinstance(one, Binding)
    }

    assert ("enter", "send") in bound
    assert ("shift+enter", "newline") in bound
    assert ("ctrl+j", "newline") in bound
