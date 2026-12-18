"""`hmz.tui.app`: the interface as it stands before it is mounted, with nothing running."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any
from unittest import mock

import pytest
from textual.app import App
from textual.binding import Binding

from hmz.model.flows import Declaration
from hmz.tui.app import Humanize
from hmz.tui.history import History
from hmz.tui.interface import state
from hmz.tui.interface.prompt import Editor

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
    """`hmz.daemon`, the flows and the agents, as the interface finds them, all stood in for."""
    held = _Opened()

    def declared_of(flow: str) -> None:
        held.declared.append(flow)

    def declaration(flow: str) -> Declaration:
        held.asked.append(flow)
        return Declaration(flow, remembered=held.remembered.get(flow, {}))

    # Nothing installed here, and nothing to add.
    hmz = mock.MagicMock()
    hmz.installed.return_value = {}
    hmz.installable.return_value = {}
    monkeypatch.setattr(state, "Hmz", lambda: hmz)
    monkeypatch.setattr(state, "declared_of", declared_of)

    def kept_here(workspace: str) -> dict[str, Any]:
        del workspace
        return dict(held.kept)

    monkeypatch.setattr(state, "kept_here", kept_here)
    monkeypatch.setattr(state, "declaration", declaration)

    def nothing(*_: object) -> None:
        """No params, as a flow that takes none has."""

    monkeypatch.setattr(state, "params_of", nothing)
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


def test_it_opens_on_what_this_workspace_was_last_set_up_to_run(
    opened: _Opened,
) -> None:
    opened.kept["flow"] = "rlar"
    opened.remembered["rlar"] = {
        "agents": {"coder": "claude/opus:high"},
        "envs": {"workspace": "local"},
        "budget": {"cost": 5.0},
        "profile_flow": True,
        "backup": ["origin"],
    }

    Humanize()

    assert opened.declared == ["rlar"]
    assert opened.asked == ["rlar"]


def test_with_nothing_remembered_no_flow_is_read(opened: _Opened) -> None:
    humanize = Humanize()

    assert opened.declared == []
    assert humanize.chatting()


def test_it_opens_on_a_chat_with_the_chat_agent_remembered(opened: _Opened) -> None:
    opened.kept |= {"flow": "rlar", "chat": "claude/opus:high"}

    humanize = Humanize()

    # On the chat, whatever flow is held ready.
    assert humanize.chatting()
    assert opened.declared == ["rlar"]


def test_a_flow_and_agents_handed_over_win_over_what_was_remembered(
    opened: _Opened,
) -> None:
    opened.kept["flow"] = "rlar"
    opened.remembered["review"] = {"agents": {"coder": "claude/opus:high"}}

    Humanize(flow="review", agents={})

    assert opened.declared == ["review"]
    assert opened.asked == ["review"]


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
