"""The host of one harness driver, over the wire: its sessions and their turns.

Against a harness that runs no CLI and does what its prompt says, so that what a turn does is
the test's to say. Every line either side sends is held to `protocol/harnessdriver/openrpc.json`
by the `Owner` of `packages/hmz-drivers/tests/support/harness_owner.py`.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
from typing import TYPE_CHECKING, Any

import psutil
import pytest

from ..support.harness_owner import SCRIPTED, Owner, unchanged
from ..support.harness_talk import Talk, agent, homed, opening, placement

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path


@pytest.fixture
def work(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    return homed(tmp_path, monkeypatch, "scripted")


@pytest.fixture
def owner(work: Path) -> Iterator[Owner]:
    del work
    with Owner(SCRIPTED) as one:
        yield one


# --------------------------------------------------------------------------- the conversation


def test_a_call_before_hello_is_refused_and_the_process_goes_on(work: Path) -> None:
    """REQ-HRNDRV-009."""
    del work
    with Owner(SCRIPTED, hello=False) as owner:
        assert owner.refused("driver.info").kind == "InvalidRequest"
        other = owner.raw(
            "driver.hello",
            {"protocol": "2", "owner": {}, "plugin": {}},
        )
        assert other.refused().kind == "ProtocolMismatch"
        assert owner.hello() == {"protocol": "1"}
        assert owner.start("driver.info").result()["profile"]["name"] == "scripted"


def test_what_the_document_does_not_declare_is_refused(
    owner: Owner, work: Path
) -> None:
    """REQ-HRNDRV-008."""
    talk = Talk(owner, work)
    assert owner.raw("driver.dance", {}).refused().kind == "MethodNotFound"
    extra = {"session_id": "s1", "again": True}
    assert owner.raw("session.natives", extra).refused().kind == "InvalidParams"
    assert owner.raw("session.natives", {}).refused().kind == "InvalidParams"
    wrong = {**opening(work, "s2"), "hooks": ["stop"]}
    assert owner.raw("session.open", wrong).refused().kind == "InvalidParams"
    null = {**opening(work, "s2"), "fork_of": None}
    assert owner.raw("session.open", null).refused().kind == "InvalidParams"
    turn: dict[str, Any] = {
        "session_id": "s1",
        "turn_id": "x",
        "prompt": 3,
        "hooks": [],
    }
    assert owner.raw("turn.start", turn).refused().kind == "InvalidParams"
    assert talk.turn(prompt="hi")["text"] == "did: hi"


def test_a_session_nobody_opened_is_not_found(owner: Owner, work: Path) -> None:
    """REQ-HRNDRV-008."""
    del work
    assert owner.refused("session.natives", session_id="none").kind == "NotFound"
    turn: dict[str, Any] = {
        "session_id": "none",
        "turn_id": "t",
        "prompt": "",
        "hooks": [],
    }
    assert owner.refused("turn.start", **turn).kind == "NotFound"
    assert owner.call("session.close", session_id="none") == {}


def test_an_id_is_used_once(owner: Owner, work: Path) -> None:
    """REQ-HRNDRV-008."""
    talk = Talk(owner, work)
    assert owner.refused("session.open", **opening(work)).kind == "Conflict"
    going = talk.start(["wait"])
    second: dict[str, Any] = {
        "session_id": "s1",
        "turn_id": "other",
        "prompt": "",
        "hooks": [],
    }
    assert owner.refused("turn.start", **second).kind == "Conflict"
    going.cancel()
    assert going.refused().kind == "Cancelled"
    again: dict[str, Any] = {**second, "turn_id": talk.turn_id}
    assert owner.refused("turn.start", **again).kind == "Conflict"


# ----------------------------------------------------------------------------------- a turn


def test_a_turn_says_what_the_agent_says_and_answers(owner: Owner, work: Path) -> None:
    """REQ-HRNDRV-008, INV-HRNDRV-003."""
    talk = Talk(owner, work)
    landed = talk.turn(
        ["say", "on it"],
        ["think", "hmm"],
        ["tool", "Bash ls"],
        ["child", "looker looks"],
        ["childs-end", "looker found"],
        ["end", " done \n"],
    )
    assert landed == {"text": " done \n", "model": "counted-one", "effort": "low"}
    assert owner.events("s1-t1") == [
        ("text", "on it"),
        ("reasoning", "hmm"),
        ("tool", "Bash ls"),
        ("subagent", "looker looks"),
        ("subagent-ends", "looker found"),
    ]
    assert owner.of("turn.event", kind="subagent")[0]["whose"] == "child-1"
    methods = [name for name, _ in owner.heard]
    assert (
        "answer"
        not in methods[methods.index("turn.event") : methods.index("turn.event") + 5]
    )


def test_a_turn_cut_short_by_its_harness_says_why(owner: Owner, work: Path) -> None:
    """REQ-HRNDRV-008."""
    landed = Talk(owner, work).turn(["end", "so far", "out of turns"])
    assert (landed["text"], landed["cut"]) == ("so far", "out of turns")


def test_a_schema_is_asked_of_the_agent_and_the_answer_is_its_text(
    owner: Owner, work: Path
) -> None:
    """REQ-HRNDRV-008."""
    schema: dict[str, Any] = {
        "title": "Report",
        "type": "object",
        "properties": {"done": {}},
    }
    talk = Talk(owner, work)
    landed = talk.turn(prompt="look", output_schema=schema)
    assert '"title": "Report"' in landed["text"]


def test_two_sessions_are_taken_at_once(owner: Owner, work: Path) -> None:
    """REQ-HRNDRV-008."""
    one, two = Talk(owner, work, "s1"), Talk(owner, work, "s2")
    first = one.start(["say", "here"], ["wait"])
    owner.waits(lambda: owner.events("s1-t1"))
    assert two.turn(prompt="hi")["text"] == "did: hi"
    assert not first.done
    first.cancel()
    assert first.refused().kind == "Cancelled"


def test_an_effort_of_one_turn_alone(owner: Owner, work: Path) -> None:
    """REQ-HRNDRV-010."""
    talk = Talk(owner, work)
    assert (
        json.loads(talk.turn(prompt="where", effort="high")["text"])["effort"] == "high"
    )
    assert talk.turn(prompt="where", effort="")["effort"] == "low"
    why = talk.start(prompt="never", effort="ludicrous").refused()
    assert (why.kind, why.data["fault"]) == ("HarnessMissing", "missing")
    assert "never" not in talk.turn(prompt="recall")["text"]


@pytest.mark.parametrize(
    ("step", "kind", "fault", "status"),
    [
        (["fail", 1, "too many requests"], "HarnessThrottled", "throttled", 1),
        (["fail", 1, "connection lost"], "HarnessDropped", "dropped", 1),
        (["fail", 1, "no such model"], "ModelUnavailable", "unlisted", 1),
        (["fail", 3, "who knows"], "HarnessUnrecoverable", None, 3),
        (["fail", 127, "not found"], "HarnessNotInstalled", "missing", 127),
    ],
)
def test_a_failure_is_classified_and_leaves_the_conversation_open(
    owner: Owner, work: Path, step: list[Any], kind: str, fault: str | None, status: int
) -> None:
    """REQ-HRNDRV-010, REQ-HRNDRV-011."""
    talk = Talk(owner, work)
    talk.turn(prompt="first")
    why = talk.start(["say", "trying"], step).refused()
    assert (why.kind, why.data.get("fault")) == (kind, fault)
    assert why.data["returncode"] == status
    assert why.data["said"] == "trying"
    if fault == "unlisted":
        assert "fix" not in why.data
    assert owner.events("s1-t2").count(("text", "trying")) == 1
    assert talk.turn(prompt="recall", onward=True)["text"].startswith("first\n")


def test_a_goal_is_the_harness_s_own(owner: Owner, work: Path) -> None:
    """REQ-HRNDRV-024."""
    talk = Talk(owner, work)
    assert talk.turn(prompt="all green", goal=True)["text"] == "goal met: all green"
    assert owner.of("turn.usage")[-1]["models"]["goal-model"]["kinds"] == {"output": 2}
    assert {one["turn_id"] for one in owner.of("turn.usage")} == {"s1-t1"}


def test_native_input_changes_the_conversation(owner: Owner, work: Path) -> None:
    """REQ-HRNDRV-019."""
    talk = Talk(owner, work)
    (offered,) = owner.call("session.natives", session_id="s1")["commands"]
    assert (offered["sigil"], offered["name"], offered["how"]) == ("/", "model", "pass")
    assert talk.turn(prompt="/model other")["model"] == "counted-one"
    assert talk.turn(prompt="/model other", native=True)["model"] == "other"
    assert talk.turn(prompt="hi")["model"] == "other"


# ------------------------------------------------------------------------- what it spends


def test_what_a_turn_spends_replaces_what_was_said_of_it(
    owner: Owner, work: Path
) -> None:
    """REQ-HRNDRV-012."""
    talk = Talk(owner, work)
    talk.turn(
        ["spend", "dear", {"input": 5, "output": 1000}],
        ["state", {"dear": {"input": 5, "output": 600}, "cheap": {"output": 400}}],
    )
    said = owner.of("turn.usage")
    assert said[0]["models"] == {"dear": {"kinds": {"input": 5, "output": 1000}}}
    assert said[-1]["models"] == {
        "dear": {"kinds": {"input": 5, "output": 600}},
        "cheap": {"kinds": {"output": 400}},
    }
    assert (said[-1]["counting"], said[-1]["billing"]) == ("exact", "metered")
    names = [
        name
        for name, one in owner.heard
        if name == "turn.usage"
        or (name == "answer" and "text" in one.get("result", {}))
    ]
    assert names[-1] == "answer"


def test_every_kind_a_turn_is_priced_by_is_said(owner: Owner, work: Path) -> None:
    """REQ-HRNDRV-012: the caches, the hour of one, and what a dearer price applies to."""
    talk = Talk(owner, work)
    kinds = {"input": 7, "output": 3, "cache_read": 50, "cache_write": 20}
    dear = {"hour": 15, "tiered": {"input>200000": 7, "cache_read>200000": 50}}
    talk.turn(
        ["spend", "m", kinds, dear], ["spend", "m", kinds, dear], ["spend", "n", kinds]
    )
    twice = {
        "kinds": {name: 2 * count for name, count in kinds.items()},
        "hour": 30,
        "tiered": {"input>200000": 14, "cache_read>200000": 100},
    }
    said = owner.of("turn.usage")[-1]["models"]
    assert said == {"m": twice, "n": {"kinds": kinds}}


def test_what_is_reported_late_is_of_the_turn_that_spent_it(
    owner: Owner, work: Path
) -> None:
    """REQ-HRNDRV-012."""
    talk = Talk(owner, work)
    talk.turn(["late", 0.4, "m", {"output": 9}])
    assert not owner.of("turn.usage")
    talk.turn(["spend", "m", {"output": 1}], ["sleep", 1.0])
    (late,) = owner.of("turn.usage", turn_id="s1-t1")
    assert late["models"] == {"m": {"kinds": {"output": 9}}}
    assert all(
        one["models"]["m"]["kinds"] == {"output": 1}
        for one in owner.of("turn.usage", turn_id="s1-t2")
    )


def test_a_subscription_is_said(owner: Owner, work: Path) -> None:
    """REQ-HRNDRV-012."""
    talk = Talk(owner, work)
    talk.turn(["spend", "m", {"output": 1}], ["subscribed"], ["accounted"])
    said = owner.of("turn.usage")
    assert [one["billing"] for one in said][-1] == "subscribed"
    assert [one["counting"] for one in said][-1] == "accounted"


def test_a_strict_cap_refuses_what_cannot_be_counted_so(
    owner: Owner, work: Path
) -> None:
    """REQ-HRNDRV-013."""
    exact = agent(strictness="exact")
    talk = Talk(owner, work, agent=exact)
    assert talk.turn(prompt="hi", strictly_capped=True)["text"] == "did: hi"
    vague = Talk(owner, work, "s2", agent={**exact, "model": "vague"})
    why = vague.start(["spend", "m", {"output": 1}], strictly_capped=True).refused()
    assert why.kind == "HarnessUnrecoverable"
    assert not owner.of("turn.usage", session_id="s2")
    assert vague.turn(prompt="recall")["text"] == ""


# -------------------------------------------------------------------- cancelling and steering


def test_an_interrupted_turn_leaves_its_conversation(owner: Owner, work: Path) -> None:
    """REQ-HRNDRV-014."""
    talk = Talk(owner, work)
    going = talk.start(["name", "conv"], ["say", "half"], ["wait"])
    owner.waits(lambda: ("text", "half") in owner.events("s1-t1"))
    going.cancel()
    why = going.refused()
    assert (why.kind, why.data["said"]) == ("Cancelled", "half")
    assert '"half"' in talk.turn(prompt="recall", onward=True)["text"]
    assert [one["conversation"] for one in owner.of("session.record")] == ["conv"]


def test_a_turn_cut_off_before_a_word_says_whether_its_cli_had_it(
    owner: Owner, work: Path
) -> None:
    """REQ-HRNDRV-012, REQ-HRNDRV-014: that it spent nothing is said of one that was sent."""
    going = Talk(owner, work).start(["name", "conv"], ["wait"])
    owner.waits(lambda: owner.of("session.record"))
    going.cancel()
    assert going.refused().kind == "Cancelled"
    (said,) = owner.of("turn.usage")
    assert (said["models"], said["counting"]) == ({}, "exact")
    assert {kind for kind, _ in owner.events("s1-t1")} <= {"notice"}


def test_a_cli_that_does_not_stop_may_go_on_spending(work: Path) -> None:
    """REQ-HRNDRV-014."""
    short = "from hmz.drivers.harnessdriving import turn; turn.DRAIN_SECONDS = 0.3"
    with Owner(SCRIPTED, before=short) as owner:
        talk = Talk(owner, work)
        going = talk.start(["spend", "m", {"output": 3}], ["say", "here"], ["deaf", 3])
        owner.waits(lambda: owner.events("s1-t1"))
        going.cancel()
        assert going.refused().kind == "Cancelled"
        (*_, last) = owner.of("turn.usage")
        assert last["counting"] == "unknown"
        assert last["models"]["m"]["kinds"] == {"output": 3}
        # The next one waits behind it, and is not what is cut.
        assert talk.turn(prompt="hi")["text"] == "did: hi"


def test_what_a_turn_given_up_still_does_is_not_the_next_one_s(work: Path) -> None:
    """REQ-HRNDRV-013, REQ-HRNDRV-014, INV-HRNDRV-003."""
    short = "from hmz.drivers.harnessdriving import turn; turn.DRAIN_SECONDS = 0.3"
    takes: dict[str, Any] = {"type": "object", "properties": {}}
    with Owner(SCRIPTED, before=short) as owner:
        owner.on["tool.invoke"] = lambda _params: {"text": "ok", "failed": False}
        tools = [{"name": "count", "about": "Counts.", "takes": takes}]
        talk = Talk(owner, work, tools=tools)
        going = talk.start(
            ["say", "here"],
            ["deaf", 3],
            ["say", "late"],
            ["gate", "Bash", {}],
            ["call", "count", {}],
        )
        owner.waits(lambda: owner.events("s1-t1"))
        going.cancel()
        assert going.refused().kind == "Cancelled"
        # One given up while it waits for the CLI is let go of at once.
        waits = talk.start(prompt="never")
        waits.cancel()
        assert waits.refused(timeout=2).kind == "Cancelled"
        assert not owner.of("turn.usage", turn_id=talk.turn_id)
        after = talk.start(["say", "mine"])
        why = owner.refused(
            "turn.steer", session_id="s1", turn_id=talk.turn_id, text="a word"
        )
        assert why.data["refusal"] == "between-turns"
        after.result()
        assert owner.events(talk.turn_id) == [("text", "mine")]
        assert ("text", "late") not in owner.events("s1-t1")
        assert not owner.of("hook.invoke") + owner.of("tool.invoke")


def test_an_answer_is_given_once_whatever_is_cancelled(
    owner: Owner, work: Path
) -> None:
    """REQ-HRNDRV-014, INV-HRNDRV-004."""
    talk = Talk(owner, work)
    landed = talk.start(prompt="hi")
    assert landed.result()["text"] == "did: hi"
    landed.cancel()
    assert talk.turn(prompt="recall")["text"] == "hi"


def test_a_word_is_put_into_the_turn_it_is_for(owner: Owner, work: Path) -> None:
    """REQ-HRNDRV-015."""
    talk = Talk(owner, work)
    going = talk.start(["say", "listening"], ["word"], ["say", "heard"])
    owner.waits(lambda: owner.events("s1-t1"))
    steer = {"session_id": "s1", "turn_id": "s1-t1", "text": "louder"}
    assert owner.call("turn.steer", **steer) == {}
    going.result()
    assert ("took", "louder") in owner.events("s1-t1")
    late = owner.refused("turn.steer", **steer)
    assert (late.kind, late.data["refusal"]) == ("SessionError", "no-turn")
    after = talk.start(["say", "next"], ["wait"])
    owner.waits(lambda: owner.events("s1-t2"))
    assert owner.refused("turn.steer", **steer).data["refusal"] == "no-turn"
    no = owner.refused("turn.steer", **{**steer, "turn_id": "s1-t2", "text": "no"})
    assert (no.data["refusal"], no.message) == ("refused", "it will not have it")
    after.cancel()
    after.refused()


def test_a_turn_whose_cli_has_answered_takes_no_word(owner: Owner, work: Path) -> None:
    """REQ-HRNDRV-015."""
    answers = threading.Event()

    def later(_params: dict[str, Any]) -> dict[str, Any]:
        answers.wait(30)
        return {}

    talk = Talk(owner, work)
    owner.on["session.record"] = later
    going = talk.start(prompt="hi")
    owner.waits(lambda: owner.of("session.record"))
    steer = {"session_id": "s1", "turn_id": "s1-t1", "text": "wait"}
    try:
        late = owner.refused("turn.steer", **steer)
    finally:
        answers.set()
    assert (late.kind, late.data["refusal"]) == ("SessionError", "between-turns")
    going.result()
    assert talk.turn(prompt="recall")["text"] == "hi"


# ------------------------------------------------------------------------- hooks and tools


def test_a_hook_decides_whether_a_tool_runs(owner: Owner, work: Path) -> None:
    """REQ-HRNDRV-016."""
    moments: list[dict[str, Any]] = []

    def hook(params: dict[str, Any]) -> dict[str, Any]:
        moment = params["moment"]
        moments.append(moment)
        block = moment.get("input") == {"command": "rm"}
        if moment["hook"] == "pre_tool_use":
            return {"hook": "pre_tool_use", "block": block, "reason": "not that"}
        return {"hook": "permission_request", "allow": not block, "reason": "nor that"}

    owner.on["hook.invoke"] = hook
    talk = Talk(owner, work, hooks=["pre_tool_use"])
    talk.turn(
        ["gate", "Bash", {"command": "rm"}],
        ["gate", "Bash", {"command": "ls"}],
        ["permit", "Bash", {"command": "rm"}],
        hooks=["pre_tool_use"],
    )
    assert owner.events("s1-t1") == [
        ("text", "refused: not that"),
        ("text", "ran Bash"),
        ("text", "refused: nor that"),
    ]
    assert moments[0] == {
        "hook": "pre_tool_use",
        "tool": "Bash",
        "input": {"command": "rm"},
    }
    moments.clear()
    # Hung no more, a tool is not asked about; the other moments always are.
    talk.turn(["gate", "Bash", {"command": "rm"}], ["child", "looker looks"])
    assert owner.events("s1-t2")[0] == ("text", "ran Bash")
    assert moments == [
        {"hook": "subagent_start", "subagent": "looker", "task": "looks"}
    ]


def test_a_question_waits_for_its_answer(owner: Owner, work: Path) -> None:
    """REQ-HRNDRV-016."""

    def hook(params: dict[str, Any]) -> dict[str, Any]:
        moment = params["moment"]
        if moment["hook"] == "notification":
            return {"hook": "notification"}
        assert moment["options"] == ["red", "blue"]
        return {"hook": "ask_user", "answer": "blue"}

    owner.on["hook.invoke"] = hook
    talk = Talk(owner, work, hooks=["ask_user"])
    talk.turn(["ask", "which?", ["red", "blue"]], hooks=["ask_user"])
    assert owner.events("s1-t1") == [("asks", "which?"), ("text", "answered: blue")]
    order = [
        (name, one.get("moment", {}).get("hook") or one.get("kind"))
        for name, one in owner.heard
        if name in ("hook.invoke", "turn.event")
    ]
    assert order[:3] == [
        ("turn.event", "asks"),
        ("hook.invoke", "notification"),
        ("hook.invoke", "ask_user"),
    ]


def test_a_turn_cut_off_while_a_hook_waits(owner: Owner, work: Path) -> None:
    """REQ-HRNDRV-016, REQ-HRNDRV-014."""
    asked = threading.Event()
    held: list[Any] = []

    def hook(params: dict[str, Any]) -> dict[str, Any]:
        held.append(params["id"])
        asked.set()
        owner.waits(lambda: params["id"] in owner.cancelled)
        return {"error": {"code": -32000, "message": "", "data": {"kind": "Cancelled"}}}

    owner.on["hook.invoke"] = hook
    talk = Talk(owner, work, hooks=["pre_tool_use"])
    going = talk.start(["gate", "Bash", {}], ["wait"], hooks=["pre_tool_use"])
    assert asked.wait(30)
    going.cancel()
    assert going.refused().kind == "Cancelled"
    assert ("text", "ran Bash") not in owner.events("s1-t1")
    heard = [name for name, _ in owner.heard]
    last = max(at for at, name in enumerate(heard) if name == "answer")
    assert heard.index("rpc.cancel") < last


def test_a_hook_that_fails_has_its_tool_refused(owner: Owner, work: Path) -> None:
    """REQ-HRNDRV-016."""
    error = {"code": -32603, "message": "oops", "data": {"kind": "InternalError"}}
    owner.on["hook.invoke"] = lambda _params: {"error": error}
    talk = Talk(owner, work, hooks=["pre_tool_use"])
    talk.turn(["gate", "Bash", {}], hooks=["pre_tool_use"])
    assert owner.events("s1-t1") == [("text", "refused: oops")]


def test_a_hook_never_answered_counts_as_not_hung(work: Path) -> None:
    """REQ-HRNDRV-016."""
    asked = threading.Event()
    done = threading.Event()

    def hook(params: dict[str, Any]) -> dict[str, Any]:
        moment = params["moment"]
        if moment["hook"] == "ask_user":
            asked.wait(2)
            return {"hook": "ask_user", "answer": "late"}
        if moment["hook"] == "pre_tool_use":
            done.wait(30)
        return unchanged(moment)

    short = (
        "from hmz.drivers.harnessdriving import moments\n"
        "assert moments.HOOK_SECONDS == 900\n"
        "moments.HOOK_SECONDS = 0.5"
    )
    with Owner(SCRIPTED, before=short) as owner:
        owner.on["hook.invoke"] = hook
        hung = ["pre_tool_use", "ask_user"]
        talk = Talk(owner, work, hooks=hung)
        talk.turn(["gate", "Bash", {}], ["ask", "which?", ["a"]], hooks=hung)
        assert [text for _, text in owner.events("s1-t1")] == [
            "ran Bash",
            "which?",
            "answered: late",
        ]
        assert len(owner.cancelled) == 1
        done.set()


def test_the_flow_s_own_tools_are_the_owner_s_to_run(owner: Owner, work: Path) -> None:
    """REQ-HRNDRV-016."""

    def tool(params: dict[str, Any]) -> dict[str, Any]:
        call = params["call"]
        if call["mode"] == "cli":
            return {"code": 3, "out": " ".join(call["argv"]), "err": "hm"}
        if call["arguments"] == {"n": 0}:
            return {"text": "ValueError: nothing", "failed": True}
        return {"text": "n=" + str(call["arguments"]["n"]), "failed": False}

    owner.on["tool.invoke"] = tool
    takes = {"type": "object", "properties": {"n": {"type": "integer"}}}
    talk = Talk(
        owner,
        work,
        tools=[{"name": "count", "about": "Counts.", "takes": takes}],
        clis=["tix"],
    )
    talk.turn(
        ["call", "count", {"n": 4}],
        ["call", "count", {"n": 0}],
        ["run", "tix", ["file", "--title", "x"]],
    )
    assert [text for _, text in owner.events("s1-t1")] == [
        "said: n=4",
        "failed: ValueError: nothing",
        json.dumps([3, "file --title x", "hm"]),
    ]


# ------------------------------------------------------------------------- the run's record


def test_a_conversation_is_recorded_as_it_is_named(owner: Owner, work: Path) -> None:
    """REQ-HRNDRV-018."""
    talk = Talk(owner, work)
    talk.turn(["name", "conv"])
    talk.turn(prompt="hi")
    (said,) = owner.of("session.record")
    assert said["conversation"] == "conv"
    heard = [name for name, _ in owner.heard]
    assert heard.index("session.record") < len(heard) - 1


def test_a_name_the_run_cannot_write_lands_no_turn(owner: Owner, work: Path) -> None:
    """REQ-HRNDRV-018."""
    error = {"code": -32603, "message": "disk full", "data": {"kind": "InternalError"}}
    owner.on["session.record"] = lambda _params: {"error": error}
    talk = Talk(owner, work)
    why = talk.start(["name", "conv"]).refused()
    assert why.kind == "HarnessUnrecoverable"
    assert "disk full" in why.message
    assert len(owner.of("session.record", conversation="conv")) > 1
    owner.on["session.record"] = lambda _params: {}
    assert talk.turn(prompt="hi")["text"] == "did: hi"


def test_what_holds_a_conversation_is_said_again_where_it_was_not_written(
    owner: Owner, work: Path
) -> None:
    """REQ-HRNDRV-018."""
    talk = Talk(owner, work)
    talk.turn(["name", "conv"], ["held", "native"])
    error = {"code": -32603, "message": "full", "data": {"kind": "InternalError"}}
    owner.on["session.record"] = lambda _params: {"error": error}
    assert talk.turn(["held", "none"], ["end", "on"])["text"] == "on"
    owner.on["session.record"] = lambda _params: {}
    before = len(owner.of("session.record"))
    talk.turn(prompt="hi")
    talk.turn(prompt="hi")
    (again,) = owner.of("session.record")[before:]
    assert again["holder"] == {"kind": "none", "limitations": []}


# ------------------------------------------------------------------- forks, moves and copies


def test_a_fork_knows_what_was_said_and_is_its_own(owner: Owner, work: Path) -> None:
    """REQ-HRNDRV-017."""
    talk = Talk(owner, work)
    talk.turn(prompt="alpha")
    other = work.parent / "other"
    other.mkdir()
    fork = Talk(owner, other, "s2", fork_of="s1")
    assert fork.turn(prompt="recall")["text"] == "alpha"
    assert json.loads(fork.turn(prompt="where")["text"])["cwd"] == str(other)
    fork.turn(prompt="beta")
    assert talk.turn(prompt="recall")["text"] == "alpha"
    names = {one["conversation"] for one in owner.of("session.record")}
    assert len(names) == 2


def test_a_fork_is_offered_what_it_is_opened_with(owner: Owner, work: Path) -> None:
    """REQ-HRNDRV-016, REQ-HRNDRV-017."""
    takes: dict[str, Any] = {"type": "object", "properties": {}}
    count = {"name": "count", "about": "Counts.", "takes": takes}
    talk = Talk(owner, work, tools=[count], clis=["tix"])

    def offered(one: Talk) -> list[str]:
        return json.loads(one.turn(prompt="where")["text"])["offered"]

    assert offered(talk) == ["count", "tix"]
    assert offered(Talk(owner, work, "s2", fork_of="s1")) == []
    fork = Talk(owner, work, "s3", fork_of="s1", tools=[count])
    assert offered(fork) == ["count"]
    owner.on["tool.invoke"] = lambda _params: {"text": "1", "failed": False}
    fork.turn(["call", "count", {}])
    assert [one["session_id"] for one in owner.of("tool.invoke")] == ["s3"]


def test_a_fork_outlives_its_original(owner: Owner, work: Path) -> None:
    """REQ-HRNDRV-017."""
    talk = Talk(owner, work)
    talk.turn(prompt="alpha")
    fork = Talk(owner, work, "s2", fork_of="s1")
    owner.call("session.close", session_id="s1")
    assert fork.turn(prompt="recall")["text"] == "alpha"


def test_what_cannot_be_forked_is_refused(owner: Owner, work: Path) -> None:
    """REQ-HRNDRV-017."""
    talk = Talk(owner, work)

    def fork(**over: Any) -> str:
        asked = opening(work, "f", fork_of="s1", **over)
        return owner.refused("session.open", **asked).kind

    assert fork() == "SessionError"  # it has landed no turn
    talk.turn(prompt="alpha")
    assert fork(sessions=str(work)) == "InvalidParams"
    named = {"cli": "scripted", "name": "mine"}
    assert fork(agent=agent(account=named)) == "InvalidParams"
    anchor = {"target": "ssh://elsewhere", "workspace": "/w"}
    there = placement(work, driver="ssh", provider="elsewhere", anchor=anchor)
    assert fork(placement=there) == "UnsupportedOperation"
    unknown = opening(work, "f", fork_of="nobody")
    assert owner.refused("session.open", **unknown).kind == "SessionError"


def test_a_fork_whose_original_went_on_is_refused(owner: Owner, work: Path) -> None:
    """REQ-HRNDRV-017."""
    talk = Talk(owner, work)
    talk.turn(prompt="alpha")
    fork = Talk(owner, work, "s2", fork_of="s1")
    talk.turn(prompt="beta")
    assert fork.start(prompt="gamma").refused().kind == "SessionError"


def test_a_fork_is_of_its_original_as_it_was_asked_for(work: Path) -> None:
    """REQ-HRNDRV-017."""
    slow = (
        "import time; from hmz.drivers.harnessdriving import opening; "
        "opens = opening.opened; "
        "opening.opened = lambda *said: (time.sleep(1), opens(*said))[1]"
    )
    with Owner(SCRIPTED, before=slow) as owner:
        talk = Talk(owner, work)
        talk.turn(prompt="alpha")
        opens = owner.start("session.open", **opening(work, "s2", fork_of="s1"))
        assert talk.turn(prompt="beta")["text"] == "did: beta"
        assert opens.result() == {}
        asked: dict[str, Any] = {"session_id": "s2", "turn_id": "f1", "hooks": []}
        assert owner.refused("turn.start", prompt="recall", **asked).kind == (
            "SessionError"
        )


def test_a_harness_that_forks_only_in_place(owner: Owner, work: Path) -> None:
    """REQ-HRNDRV-017."""
    del owner
    package = work.parent / "package"
    shutil.copytree(SCRIPTED, package)
    manifest = package / "hmz.toml"
    said = manifest.read_text(encoding="utf-8")
    manifest.write_text(said.replace('"fork"', '"fork-in-place"'), encoding="utf-8")
    other = work.parent / "other"
    other.mkdir()
    with Owner(package) as one:
        Talk(one, work).turn(prompt="alpha")
        why = one.refused("session.open", **opening(other, "s2", fork_of="s1"))
        assert why.kind == "UnsupportedOperation"
        fork = Talk(one, work, "s3", fork_of="s1")
        assert fork.turn(prompt="recall")["text"] == "alpha"


def test_giving_up_on_a_session_being_opened_leaves_nothing_of_it(
    owner: Owner, work: Path
) -> None:
    """REQ-HRNDRV-014."""
    reached = work.parent / "reached"
    ssh = work.parent / "bin" / "ssh"
    ssh.write_text(f"#!/bin/sh\ntouch {reached}\nexec sleep 20\n")
    ssh.chmod(0o755)
    anchor = {"target": "ssh://elsewhere", "workspace": "/w"}
    there = placement(work, driver="ssh", provider="elsewhere", anchor=anchor)
    going = owner.start("session.open", **opening(work, placement=there))
    owner.waits(reached.exists)
    going.cancel()
    assert going.refused(timeout=10).kind == "Cancelled"
    # What reaches the machine is the controller's of this machine, which other sessions share.
    host = psutil.Process(owner.process.pid)
    owner.waits(lambda: not host.children())
    assert owner.refused("session.natives", session_id="s1").kind == "NotFound"
    assert Talk(owner, work).turn(prompt="hi")["text"] == "did: hi"


def test_a_session_moves_with_what_was_said(owner: Owner, work: Path) -> None:
    """REQ-HRNDRV-025."""
    talk = Talk(owner, work)
    talk.turn(["name", "conv"])
    other = work.parent / "other"
    other.mkdir()
    stays = owner.call("session.move", session_id="s1", placement=placement(work))
    assert stays == {"renamed": False}
    moved = owner.call("session.move", session_id="s1", placement=placement(other))
    assert moved == {"renamed": True}
    assert "conv" in talk.turn(prompt="recall")["text"]
    assert json.loads(talk.turn(prompt="where")["text"])["cwd"] == str(other)
    assert len({one["conversation"] for one in owner.of("session.record")}) == 2
    anchor = {"target": "ssh://elsewhere", "workspace": "/w"}
    there = placement(work, driver="ssh", provider="elsewhere", anchor=anchor)
    why = owner.refused("session.move", session_id="s1", placement=there)
    assert why.kind == "UnsupportedOperation"
    assert json.loads(talk.turn(prompt="where")["text"])["cwd"] == str(other)


def test_what_was_said_is_kept_through_moves_no_turn_was_taken_between(
    owner: Owner, work: Path
) -> None:
    """REQ-HRNDRV-017, REQ-HRNDRV-025."""
    one, two = (work.parent / name for name in ("one", "two"))
    one.mkdir()
    two.mkdir()

    def move(id_: str, where: Path) -> dict[str, Any]:
        return owner.call("session.move", session_id=id_, placement=placement(where))

    talk = Talk(owner, work)
    talk.turn(prompt="alpha")
    assert move("s1", one) == move("s1", two) == {"renamed": True}
    # A fork of it is of what it is still to carry on, and moves as it does.
    fork = Talk(owner, one, "s2", fork_of="s1")
    move("s2", two)
    for each in (talk, fork):
        assert each.turn(prompt="recall")["text"] == "alpha"
        assert json.loads(each.turn(prompt="where")["text"])["cwd"] == str(two)


def test_the_variables_of_the_harness_s_environment(
    owner: Owner, work: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """REQ-HRNDRV-008."""
    del owner, monkeypatch
    said: dict[str, Any] = {"SCRIPTED_A": "1", "SCRIPTED_B": None}
    where = placement(work, harness={"kind": "auto", "env_vars": said})
    with Owner(SCRIPTED, env={"SCRIPTED_B": "b", "SCRIPTED_C": "c"}) as one:
        talk = Talk(one, work, placement=where)
        env = json.loads(talk.turn(prompt="where")["text"])["env"]
    assert env == {"SCRIPTED_A": "1", "SCRIPTED_C": "c"}


# --------------------------------------------------------------------------------- the end


def test_closing_a_session_answers_its_turn_first(owner: Owner, work: Path) -> None:
    """REQ-HRNDRV-014."""
    talk = Talk(owner, work)
    going = talk.start(["say", "here"], ["wait"])
    owner.waits(lambda: owner.events("s1-t1"))
    closing = owner.start("session.close", session_id="s1")
    assert closing.result() == {}
    assert going.done
    assert going.refused().kind == "Cancelled"
    assert owner.refused("session.natives", session_id="s1").kind == "NotFound"


def test_closing_a_session_says_that_its_turn_is_cut_off(work: Path) -> None:
    """REQ-HRNDRV-013, REQ-HRNDRV-014: however late what cuts it off gets to it."""
    slow = (
        "import time; from hmz.drivers.harnessdriving.turn import Turn; cuts = Turn._cuts; "
        "Turn._cuts = lambda self: (time.sleep(0.5), cuts(self))"
    )
    with Owner(SCRIPTED, before=slow) as owner:
        going = Talk(owner, work).start(["say", "here"], ["wait"])
        owner.waits(lambda: ("text", "here") in owner.events("s1-t1"))
        assert owner.call("session.close", session_id="s1") == {}
        assert going.refused().kind == "Cancelled"
        assert owner.events("s1-t1")[-2:] == [
            ("notice", "cutting the turn off: interrupted"),
            ("notice", "turn cut off: interrupted"),
        ]


def test_a_session_is_closed_however_long_its_turn_takes_to_cut_off(work: Path) -> None:
    """REQ-HRNDRV-014, INV-HRNDRV-004."""
    stuck = (
        "import time; from hmz.drivers.harnessdriving import turn; turn.CUT_SECONDS = 0.3; "
        "turn.Turn._cuts = lambda self: time.sleep(60)"
    )
    with Owner(SCRIPTED, before=stuck) as owner:
        going = Talk(owner, work).start(["say", "here"], ["wait"])
        owner.waits(lambda: ("text", "here") in owner.events("s1-t1"))
        assert owner.start("session.close", session_id="s1").result(10) == {}
        assert going.refused().kind == "Cancelled"


def test_the_end_of_its_input_ends_it(work: Path) -> None:
    """REQ-HRNDRV-022."""
    owner = Owner(SCRIPTED)
    talk = Talk(owner, work)
    talk.start(["say", "here"], ["wait"])
    owner.waits(lambda: owner.events("s1-t1"))
    assert owner.ends() == 0
    assert not owner.wrong


def test_a_process_whose_owner_is_killed_prints_nothing(
    work: Path, tmp_path: Path
) -> None:
    """REQ-HRNDRV-022: what it prints is kept in the log of the run it was of."""
    log = tmp_path / "host.log"
    with log.open("wb") as printed:
        process = subprocess.Popen(
            [sys.executable, "-EPm", "hmz.drivers"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=printed,
        )
    assert process.stdin is not None
    assert process.stdout is not None
    owner = {"pid": os.getpid(), "started": "2026-12-25T00:00:00Z"}
    of = {"id": "scripted", "root": str(SCRIPTED), "format": "0"}
    plugin = {**of, "object": "scripted:Scripted"}
    # No cut ends it, so that it speaks, and is answered for, with nobody there.
    speaks = json.dumps([["say", "here"], ["deaf", 0.5], ["say", "on"]])
    turn: dict[str, Any] = {"session_id": "s1", "turn_id": "t1", "prompt": speaks}
    turn["hooks"] = []
    for n, (method, asked) in enumerate(
        (
            ("driver.hello", {"protocol": "1", "owner": owner, "plugin": plugin}),
            ("session.open", opening(work)),
            ("turn.start", turn),
        )
    ):
        line = {"jsonrpc": "2.0", "id": n, "method": method, "params": asked}
        process.stdin.write(json.dumps(line).encode() + b"\n")
        process.stdin.flush()
        until = f'"id":{n},' if n < 2 else "turn.event"
        for told in process.stdout:
            if until in told.decode().replace(" ", ""):
                break
    # Both at once, as they go with a process.
    process.stdout.close()
    process.stdin.close()
    assert process.wait(45) == 0
    assert log.read_text(encoding="utf-8") == ""


def test_the_end_of_its_input_kills_a_cli_that_does_not_end(work: Path) -> None:
    """REQ-HRNDRV-022."""
    short = (
        "from hmz.drivers.harnessdriving import serving; serving.ENDING_SECONDS = 0.5"
    )
    owner = Owner(SCRIPTED, before=short)
    deaf = "trap '' TERM INT HUP; echo up; while :; do sleep 1; done"
    talk = Talk(owner, work)
    talk.start(["spawn", ["/bin/sh", "-c", deaf]])
    owner.waits(lambda: owner.events("s1-t1"))
    program = psutil.Process(int(owner.events("s1-t1")[0][1]))
    assert owner.ends(timeout=10) == 0

    def gone() -> bool:
        try:
            return program.status() == psutil.STATUS_ZOMBIE
        except psutil.NoSuchProcess:
            return True

    owner.waits(gone, timeout=5)


def test_a_value_longer_than_a_line_goes_as_a_blob(owner: Owner, work: Path) -> None:
    """REQ-HRNDRV-023."""
    long = "x" * 17_000_000
    Talk(owner, work)
    said: dict[str, Any] = {
        "session_id": "s1",
        "turn_id": "t",
        "prompt": owner.blob(long),
        "hooks": [],
    }
    landed = owner.raw("turn.start", said).result()
    assert owner.whole(landed["text"]) == "did: " + long
