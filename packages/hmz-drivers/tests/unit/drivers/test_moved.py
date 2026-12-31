"""What a session keeps and what it leaves as its next turns are to work somewhere else."""

from __future__ import annotations

import json
import threading
from typing import TYPE_CHECKING, Any

import pytest

from hmz.coganchor import controller, crossing
from hmz.coganchor.agents import ToolFailed
from hmz.drivers._internal.wire import Fault
from hmz.drivers.harnessdriving import landing, moments, params, placing
from hmz.drivers.harnessdriving.faults import told

from ...support.harness_talk import agent, steps
from .harness_here import (
    AUTO,
    BOX,
    ENV,
    GPU,
    HERE,
    NATIVE,
    SHADOW,
    Asking,
    Host,
    moves,
    refusal,
    runs,
    scripted,
    serving,
    there,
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
def asking(monkeypatch: pytest.MonkeyPatch) -> Asking:
    """Every machine has the CLI and can fence, and no project there starts anything."""

    def nothing(*_: Any) -> list[str]:
        return []

    ask = Asking()
    monkeypatch.setattr(controller.shared(), "start_turn", ask)
    monkeypatch.setattr(crossing, "found", nothing)
    return ask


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
    """REQ-HRNDRV-025."""
    session = host.opens(None, workdir=desks[0])
    host.turn(session, "remember me")
    assert moves(session, None, workdir=desks[1])
    assert moves(session, None, workdir=desks[2])
    assert host.turn(session, "recall")["text"] == "remember me"


def test_a_fork_of_a_session_moved_since_its_last_turn_knows_what_was_said(
    host: Host, desks: list[str]
) -> None:
    """REQ-HRNDRV-009."""
    session = host.opens(None, workdir=desks[0])
    host.turn(session, "remember me")
    named = session.conversation.named
    assert moves(session, None, workdir=desks[1])
    origin = session.origin()
    assert (origin.landed, origin.conversation.named) == (True, named)
    copy = host.opens(None, workdir=desks[1], forked=origin)
    assert host.turn(copy, "recall")["text"] == "remember me"


@pytest.mark.parametrize(
    ("anchor", "at", "why"),
    [
        (BOX, 0, "scripted cannot fork a session onto another machine"),
        (None, 1, "scripted cannot fork a session into another workdir"),
    ],
)
def test_a_copy_is_refused_where_its_harness_cannot_carry_it(
    host: Host,
    desks: list[str],
    monkeypatch: pytest.MonkeyPatch,
    anchor: dict[str, Any] | None,
    at: int,
    why: str,
) -> None:
    """REQ-HRNDRV-009."""
    session = host.opens(None, workdir=desks[0])
    host.turn(session)
    monkeypatch.setattr(type(session.conversation), "forks_elsewhere", False)
    origin = session.origin()
    assert host.opens(None, workdir=desks[0], forked=origin)
    said = refusal(
        lambda: host.opens(anchor, workdir=desks[at], forked=origin),
        "UnsupportedOperation",
    )
    assert said == why


@pytest.mark.parametrize("harness", [ENV, GPU, HERE])
def test_a_session_of_a_cli_run_there_goes_on_wherever_its_work_is_mirrored_here(
    host: Host, asking: Asking, harness: dict[str, Any]
) -> None:
    """REQ-HRNDRV-009: two environments of one directory there have each its own mirror here."""
    del asking
    session = host.opens(SHADOW, harness)
    host.turn(session)
    other = {**SHADOW, "shadow": "/mirrors/other"}
    if harness is HERE:
        said = refusal(
            lambda: host.opens(other, harness, forked=session.origin()),
            "UnsupportedOperation",
        )
        assert "onto another machine" in said
        return
    assert host.opens(other, harness, forked=session.origin())
    assert moves(session, other, harness)


def test_a_copy_not_cut_yet_is_refused_once_its_original_goes_on(
    host: Host, desks: list[str]
) -> None:
    """REQ-HRNDRV-009."""
    session = host.opens(None, workdir=desks[0])
    host.turn(session)
    copy, cut = (
        host.opens(None, workdir=desks[0], forked=session.origin()) for _ in range(2)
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
    """REQ-HRNDRV-025: and is off the agent it left."""
    hooks = ("pre_tool_use",)
    session = host.opens(None, workdir=desks[0], hooks=list(hooks))
    host.turn(session, GATE, hooks=hooks)
    left = session.conversation
    assert moves(session, None, workdir=desks[1])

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
    """REQ-HRNDRV-025: under a fence drawn for them, and only where they do change."""
    session = host.opens(None, workdir=desks[0])
    host.turn(session)
    did: list[str] = []
    monkeypatch.setattr(
        session.conversation, "starts_again", lambda: did.append("started")
    )
    configures = session.engine.reconfigure

    def reconfigure(now: Any) -> None:
        did.append("fenced")
        configures(now)

    monkeypatch.setattr(session.engine, "reconfigure", reconfigure)
    named = {**AUTO, "env_vars": {"SCRIPTED_TONE": "warm"}}
    assert not moves(session, None, named, workdir=desks[0])
    assert did == ["fenced", "started"]
    where = json.loads(host.turn(session, "where")["text"])
    assert where["env"]["SCRIPTED_TONE"] == "warm"
    assert not moves(session, None, named, workdir=desks[0])
    assert did == ["fenced", "started"]


# ------------------------------------------------------------------------------ its fence


@pytest.mark.parametrize("backend", ["landlock", "bwrap"])
def test_a_command_beside_a_session_is_held_by_the_sandbox_its_agent_names(
    host: Host, desks: list[str], backend: str
) -> None:
    held = {"preset": "workspace-write", "network": False}
    session = host.opens(
        None,
        workdir=desks[0],
        permission=held,
        agent=agent(fence_backend=backend),
    )
    fence = session.fence()
    assert fence is not None
    assert fence["sandbox"] == backend


def test_a_command_beside_a_session_that_may_do_all_is_held_to_nothing(
    host: Host, desks: list[str]
) -> None:
    all_ = {"preset": "danger-full-access", "network": True}
    session = host.opens(None, workdir=desks[0], permission=all_)
    fence = session.engine.fenced()
    assert fence is None or fence.open
    assert session.fence() is None


# ----------------------------------------------------------------- where its harness runs


def test_a_harness_asked_for_on_the_machine_of_the_work_runs_there_by_any_way(
    host: Host, desks: list[str]
) -> None:
    """REQ-FLOW-008: this machine, reached over ssh as another environment of the run."""
    here = {"machine_id": "m-1", "uid": 7}
    on = {
        "driver": "ssh",
        "provider": "me",
        "workdir": "/",
        "anchor": BOX,
        **here,
    }
    session = host.opens(
        None, {"kind": "env", "on": on}, workdir=desks[0], where=dict(here)
    )
    assert runs(session) is None
    elsewhere = {**on, "machine_id": "m-2"}
    said = refusal(
        lambda: host.opens(
            None, {"kind": "env", "on": elsewhere}, workdir=desks[0], where=dict(here)
        ),
        "UnsupportedOperation",
    )
    assert "the work is on this machine" in said


def test_a_fork_of_a_cli_driven_there_takes_no_hook_that_gates_its_tools(
    host: Host, asking: Asking
) -> None:
    session = host.opens(SHADOW)
    assert runs(session) == NATIVE
    host.turn(session)
    said = refusal(
        lambda: host.opens(SHADOW, forked=session.origin(), hooks=["pre_tool_use"]),
        "UnsupportedOperation",
    )
    assert "cannot gate the tools of a CLI on another machine" in said
    assert asking.asked


def test_a_session_held_to_a_fence_is_refused_a_harness_on_a_third_machine(
    host: Host,
) -> None:
    """A fence is drawn around this machine's paths, and no CLI elsewhere is held to one."""
    held = {"preset": "workspace-write", "network": False}
    with pytest.raises(Fault) as why:
        host.opens(SHADOW, GPU, permission=held)
    assert str(why.value).startswith(
        "ssh@[box]: scripted's harness cannot run where harness_env (ssh@[gpu]) says: "
    )


def test_a_refusal_of_where_a_harness_was_asked_to_run_keeps_what_it_is_about(
    host: Host, desks: list[str]
) -> None:
    session = host.opens(None, workdir=desks[0])
    at = placing.placed(params.Placement.model_validate(there(BOX, ENV)))
    why = landing.refused(
        session.agent, at, told("HarnessMissing", "no such rung", fault="missing")
    )
    assert (why.kind, why.data["fault"]) == ("HarnessMissing", "missing")
    assert str(why).endswith("says: no such rung")


def test_an_anchor_says_where_its_coganchor_is_and_which_mirror_is_apart() -> None:
    def machine(**over: Any) -> Any:
        said = there({"target": "ssh://box", **over})
        return placing.placed(params.Placement.model_validate(said)).machine

    assert machine(remote_path="/opt/cog").anchor.remote_path == "/opt/cog"
    # A mirror kept at the work's own path is where the work is.
    apart = [
        placing.apart(machine(**one)) for one in ({**BOX, "shadow": "/w"}, SHADOW, BOX)
    ]
    assert apart == [False, True, False]


# ------------------------------------------------------------------- what it reaches for


def test_a_tool_the_flow_says_failed_fails_for_the_agent(
    host: Host, desks: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    says = {"text": "no such row", "failed": True}

    def call(method: str, *_: Any, **__: Any) -> dict[str, Any]:
        assert method == "tool.invoke"
        return says

    note: dict[str, Any] = {"name": "note", "about": "Notes.", "takes": {}}
    session = host.opens(None, workdir=desks[0], tools=[note])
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
    """REQ-HRNDRV-008: past its own time, with its call cancelled."""
    given_up: list[bool] = []
    answered = threading.Event()

    def call(method: str, cancelled: Any, **_: Any) -> dict[str, Any]:
        assert method == "hook.invoke"
        given_up.append(cancelled.wait(10))
        answered.set()
        return {}

    monkeypatch.setattr(moments, "HOOK_SECONDS", 0.05)
    hooks = ("pre_tool_use",)
    session = host.opens(None, workdir=desks[0], hooks=list(hooks))
    host.turn(session)
    monkeypatch.setattr(host.peer, "call", call)
    host.turn(session, GATE, hooks=hooks)
    assert answered.wait(20)
    assert given_up == [True]
    assert ("turn.event", "ran Bash") in [
        (how, one.get("text")) for how, one in host.peer.told
    ]
