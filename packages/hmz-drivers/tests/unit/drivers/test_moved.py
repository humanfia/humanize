"""What a session keeps and what it leaves as its next turns are to work somewhere else."""

from __future__ import annotations

import json
import threading
from typing import TYPE_CHECKING, Any

import pytest

from hmz.drivers.harnessdriving import landing, moments, params, placing
from hmz.drivers.harnessdriving.faults import told
from hmz.harnessdrivers._engine.tools import ToolFailed

from ...support.harness_talk import steps
from .harness_here import (
    APART,
    ENV,
    LOCAL,
    MIRRORED,
    THERE,
    At,
    Host,
    refusal,
    runs,
    scripted,
    serving,
)

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

GATE = steps(["gate", "Bash", {"command": "ls"}])


@pytest.fixture
def package(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    return scripted(tmp_path, monkeypatch)


@pytest.fixture
def host(package: Path) -> Iterator[Host]:
    with serving(package) as one:
        yield one


@pytest.fixture
def desks(tmp_path: Path) -> list[str]:
    made = [tmp_path / name for name in ("one", "two", "three")]
    for one in made:
        one.mkdir()
    return [str(one) for one in made]


# --------------------------------------------------------------------- its conversation


def test_a_session_moved_twice_before_a_turn_still_knows_what_was_said(
    host: Host, desks: list[str]
) -> None:
    session = host.opens(workdir=desks[0])
    host.turn(session, "remember me")
    assert host.moves(session, workdir=desks[1])
    assert host.moves(session, workdir=desks[2])
    assert host.turn(session, "recall")["text"] == "remember me"


def test_a_fork_of_a_session_moved_since_its_last_turn_knows_what_was_said(
    host: Host, desks: list[str]
) -> None:
    session = host.opens(workdir=desks[0])
    host.turn(session, "remember me")
    named = session.conversation.named
    assert host.moves(session, workdir=desks[1])
    origin = session.origin()
    assert (origin.landed, origin.conversation.named) == (True, named)
    copy = host.opens(workdir=desks[1], forked=origin)
    assert host.turn(copy, "recall")["text"] == "remember me"


@pytest.mark.parametrize(
    ("to", "at", "why"),
    [
        (MIRRORED, 0, "scripted cannot fork a session onto another machine"),
        (LOCAL, 1, "scripted cannot fork a session into another workdir"),
    ],
)
def test_a_copy_is_refused_where_its_harness_cannot_carry_it(
    host: Host,
    desks: list[str],
    monkeypatch: pytest.MonkeyPatch,
    to: At,
    at: int,
    why: str,
) -> None:
    session = host.opens(workdir=desks[0])
    host.turn(session)
    monkeypatch.setattr(type(session.conversation), "forks_elsewhere", False)
    origin = session.origin()
    assert host.opens(workdir=desks[0], forked=origin)
    said = refusal(
        lambda: host.opens(to, workdir=desks[at], forked=origin),
        "UnsupportedOperation",
    )
    assert said == why


@pytest.mark.parametrize("at", [THERE, APART])
def test_a_session_of_a_cli_run_on_another_machine_goes_on_there(
    host: Host, desks: list[str], at: At
) -> None:
    session = host.opens(at, workdir=desks[0])
    host.turn(session, "remember me")
    copy = host.opens(at, workdir=desks[1], forked=session.origin())
    assert host.moves(session, at, workdir=desks[1])
    for one in (copy, session):
        assert runs(one) == (at.where, desks[1])
        assert host.turn(one, "recall")["text"] == "remember me"


def test_a_copy_not_cut_yet_is_refused_once_its_original_goes_on(
    host: Host, desks: list[str]
) -> None:
    session = host.opens(workdir=desks[0])
    host.turn(session)
    copy, cut = (
        host.opens(workdir=desks[0], forked=session.origin()) for _ in range(2)
    )
    host.turn(cut)
    host.turn(session)
    said = refusal(lambda: host.turn(copy), "SessionError")
    assert said.endswith("has taken a turn since; fork it again")
    assert host.turn(cut)["text"] == "did: go"


# ------------------------------------------------------------------------------ its hooks


def test_a_hook_that_gates_tools_goes_with_the_session_that_moves(
    host: Host, desks: list[str]
) -> None:
    """And is off the agent it left."""
    hooks = ("pre_tool_use",)
    session = host.opens(workdir=desks[0], hooks=list(hooks))
    host.turn(session, GATE, hooks=hooks)
    left = session.conversation
    assert host.moves(session, workdir=desks[1])

    def gated() -> int:
        return sum(how == "hook.invoke" for how, _ in host.peer.told)

    before = gated()
    host.turn(session, GATE, hooks=hooks)
    assert gated() == before + 1
    session.channel = session.turns("next")
    left(GATE)
    assert gated() == before + 1


# ---------------------------------------------------------------------- its environment


def test_variables_of_an_environment_that_change_start_the_cli_again(
    host: Host, desks: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only where they do change."""
    session = host.opens(workdir=desks[0])
    host.turn(session)
    did: list[str] = []
    monkeypatch.setattr(
        session.conversation, "starts_again", lambda: did.append("started")
    )
    named = LOCAL.asks(env_vars={"SCRIPTED_TONE": "warm"})
    assert not host.moves(session, named, workdir=desks[0])
    assert did == ["started"]
    where = json.loads(host.turn(session, "where")["text"])
    assert where["env"]["SCRIPTED_TONE"] == "warm"
    assert not host.moves(session, named, workdir=desks[0])
    assert did == ["started"]


# ----------------------------------------------------------------- where its harness runs


def test_a_fork_of_a_cli_driven_there_takes_no_hook_that_gates_its_tools(
    host: Host,
) -> None:
    session = host.opens(THERE)
    host.turn(session)
    said = refusal(
        lambda: host.opens(THERE, forked=session.origin(), hooks=["pre_tool_use"]),
        "UnsupportedOperation",
    )
    assert "cannot gate the tools of a CLI on another machine" in said


def test_a_refusal_of_where_a_harness_was_asked_to_run_keeps_what_it_is_about(
    host: Host, desks: list[str]
) -> None:
    session = host.opens(workdir=desks[0])
    at = placing.placed(
        params.Placement.model_validate(At(harness=ENV).placement("/w"))
    )
    why = landing.refused(
        session.agent, at, told("HarnessMissing", "no such rung", fault="missing")
    )
    assert (why.kind, why.data["fault"]) == ("HarnessMissing", "missing")
    assert str(why).endswith("says: no such rung")


# ------------------------------------------------------------------- what it reaches for


def test_a_tool_the_flow_says_failed_fails_for_the_agent(
    host: Host, desks: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    says = {"text": "no such row", "failed": True}

    def call(method: str, *_: Any, **__: Any) -> dict[str, Any]:
        assert method == "tool.invoke"
        return says

    note: dict[str, Any] = {"name": "note", "about": "Notes.", "takes": {}}
    session = host.opens(workdir=desks[0], tools=[note])
    session.channel = session.turns("now")
    monkeypatch.setattr(host.peer, "call", call)
    (tool,) = session.conversation.tools
    with pytest.raises(ToolFailed, match="no such row"):
        tool.called({})
    says["failed"] = False
    assert tool.called({}) == "no such row"


def test_a_hook_that_never_answers_lets_the_turn_go_on(
    host: Host, desks: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Past its own time, with its call cancelled."""
    given_up: list[bool] = []
    answered = threading.Event()

    def call(method: str, cancelled: Any, **_: Any) -> dict[str, Any]:
        assert method == "hook.invoke"
        given_up.append(cancelled.wait(10))
        answered.set()
        return {}

    monkeypatch.setattr(moments, "HOOK_SECONDS", 0.05)
    hooks = ("pre_tool_use",)
    session = host.opens(workdir=desks[0], hooks=list(hooks))
    host.turn(session)
    monkeypatch.setattr(host.peer, "call", call)
    host.turn(session, GATE, hooks=hooks)
    assert answered.wait(20)
    assert given_up == [True]
    assert ("turn.event", "ran Bash") in [
        (how, one.get("text")) for how, one in host.peer.told
    ]
