"""`hmz.coganchor.agents.callbacks`: an agent's turns' callbacks, answered by what it holds."""

from __future__ import annotations

import gc
import json
import time
from typing import Any

import pytest

from hmz.coganchor.agents.callbacks import Callbacks
from hmz.coganchor.agents.config import AgentConfig
from hmz.coganchor.agents.hooks import Moment, Occasion, Verdict
from tests.unit.coganchor.agents.doubles_core import Scripted


class _Served:
    """A callbacks handle of a session that reaches nothing."""

    def __init__(self) -> None:
        self.closed = 0

    def handle(self) -> str:
        return "callbacks-9"

    def close(self) -> None:
        self.closed += 1


class _Session:
    def __init__(self) -> None:
        self.served = _Served()
        self.answering: list[Any] = []

    def serving(self, answering: Any) -> _Served:
        self.answering.append(answering)
        return self.served


@pytest.fixture
def session(monkeypatch: pytest.MonkeyPatch) -> _Session:
    from hmz.coganchor import controller

    held = _Session()
    monkeypatch.setattr(controller, "shared", lambda: held)
    return held


def test_a_turn_is_given_the_handle_and_what_its_directory_holds(
    session: _Session,
) -> None:
    callbacks = Callbacks(Scripted(AgentConfig(model="m", effort="")))
    assert callbacks.given() == {"callbacks": "callbacks-9"}
    assert callbacks.given(clis=["b", "a"], preload="NODE_OPTIONS") == {
        "callbacks": "callbacks-9",
        "clis": ["a", "b"],
        "preload": "NODE_OPTIONS",
    }
    assert len(session.answering) == 1, "one handle, opened once"


def test_a_hook_and_a_report_are_answered_by_the_agents_hooks() -> None:
    agent = Scripted(AgentConfig(model="m", effort=""))
    told: list[Occasion] = []

    def refuse(occasion: Occasion) -> Verdict:
        told.append(occasion)
        return Verdict(refused=True, because="no")

    agent.hooks.on(Moment.PRE_TOOL_USE, refuse)
    callbacks = Callbacks(agent)

    said = callbacks.answer(
        "hook", '{"hook_event_name": "PreToolUse", "tool_name": "Bash"}'
    )
    assert said is not None
    assert json.loads(said)["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert callbacks.answer("said", '{"did": "spawn", "what": "ls"}') is None
    assert [(one.tool, one.about) for one in told] == [("Bash", ""), ("spawn", "ls")]


def test_an_unknown_kind_and_an_agent_gone_are_refused() -> None:
    agent = Scripted(AgentConfig(model="m", effort=""))
    callbacks = Callbacks(agent)
    with pytest.raises(LookupError, match="no callbacks of kind"):
        callbacks.answer("nope", "{}")
    del agent
    gc.collect()
    with pytest.raises(LookupError, match="has gone"):
        callbacks.answer("tools", "{}")


def test_closing_ends_the_handle_once(session: _Session) -> None:
    callbacks = Callbacks(Scripted(AgentConfig(model="m", effort="")))
    callbacks.close()
    callbacks.given()
    callbacks.close()
    callbacks.close()
    for _ in range(100):
        if session.served.closed:
            break
        time.sleep(0.01)
    assert session.served.closed == 1
