from __future__ import annotations

import datetime
import json
from pathlib import Path
from typing import TYPE_CHECKING, Any

from hmz.harnessdrivers.builtin.codex import traces as codex
from tests.unit.runtime.tracing.logs import ALL, jsonl

if TYPE_CHECKING:
    import pytest

T0 = 1_767_225_600
WORKSPACE = "/work/repo"


def iso(offset: float) -> str:
    return datetime.datetime.fromtimestamp(T0 + offset, datetime.UTC).isoformat()


def row(at: float, kind: str, /, **payload: Any) -> dict[str, Any]:
    return {"timestamp": iso(at), "type": kind, "payload": payload}


def meta(ident: str, **extra: Any) -> dict[str, Any]:
    return row(0, "session_meta", id=ident, cwd=WORKSPACE, cli_version="0.9", **extra)


def ev(at: float, item: str, /, **payload: Any) -> dict[str, Any]:
    return row(at, "event_msg", type=item, **payload)


def ri(at: float, item: str, /, **payload: Any) -> dict[str, Any]:
    return row(at, "response_item", type=item, **payload)


def rollout(home: Path, name: str, rows: list[dict[str, Any] | str]) -> Path:
    return jsonl(home / "sessions" / "2026" / f"rollout-{name}.jsonl", rows)


def test_reads_a_rollout(tmp_path: Path) -> None:
    rollout(
        tmp_path,
        "a",
        [
            meta("thread-aaaaaaaa"),
            row(0.5, "turn_context", model="gpt-5", effort="high", extra="no"),
            ev(1, "task_started", turn_id="t1"),
            ev(1, "user_message", message="refactor it"),
            ri(2, "reasoning", summary=[{"text": "plan"}]),
            ev(2.5, "agent_reasoning", text="more"),
            ev(2.6, "token_count", info={"last_token_usage": {"input": 5}}),
            ri(
                3,
                "function_call",
                name="shell",
                call_id="c1",
                arguments=json.dumps({"command": "ls"}),
            ),
            ri(4, "function_call_output", call_id="c1", output="a b"),
            ri(5, "custom_tool_call", name="apply", call_id="c2", input="not json"),
            ri(6, "web_search_call", action={"query": "docs"}),
            ev(7, "patch_apply_end", changes={"x.py": {}}, success=True),
            ev(7.5, "sub_agent_activity", kind="started", agent_path="root/w"),
            row(7.6, "compacted"),
            ev(8, "agent_message", message="done"),
            ri(8.5, "agent_message", recipient="w", author="root", content="hi"),
            ev(9, "task_complete", last_agent_message="all done"),
            ev(10, "user_message", message="again"),
            "{torn",
        ],
    )
    [session] = codex.collect(tmp_path, None, None, ALL)
    assert (session.key, session.label, session.parent) == (
        "codex:thread-aaaaaaaa",
        "main",
        None,
    )
    assert session.title == "thread-a · refactor it"
    assert session.args["cwd"] == WORKSPACE
    assert session.args["cli_version"] == "0.9"
    assert session.args["model"] == "gpt-5"
    assert session.args["effort"] == "high"
    assert "extra" not in session.args

    by = {(a.category, a.name): a for a in session.actions}
    turn = by["turn", "turn: refactor it"]
    assert (turn.start, turn.end) == (T0 + 1, T0 + 9)
    assert turn.args["result"] == "all done"
    think = by["llm", "think: more"]
    assert think.args["reasoning"] == "plan\nmore"
    assert think.args["usage"] == {"input": 5}
    assert (think.start, think.end) == (T0, T0 + 2.5)
    shell = by["tool", "shell: ls"]
    assert (shell.start, shell.end) == (T0 + 3, T0 + 4)
    assert shell.args["output"] == "a b"
    assert shell.args["input"] == {"command": "ls"}
    apply = by["tool", "apply: not json"]
    assert apply.args["unfinished"] is True
    assert by["tool", "web_search: docs"].args["input"] == {"query": "docs"}
    assert by["tool", "apply_patch: x.py"].args["success"] is True
    assert ("event", "agent started: root/w") in by
    assert ("event", "system: context_compacted") in by
    assert by["message", "say: done"].args["text"] == "done"
    assert by["message", "send: w"].args["text"] == "hi"
    last = by["turn", "turn: again"]
    assert last.start == T0 + 10


def item(at: float, kind: str, text: str) -> dict[str, Any]:
    content = [{"type": "text" if kind == "UserMessage" else "Text", "text": text}]
    return ev(at, "item_completed", item={"type": kind, "content": content})


def test_reads_the_messages_of_a_rollout_said_as_completed_items(
    tmp_path: Path,
) -> None:
    rollout(
        tmp_path,
        "a",
        [
            meta("thread-aaaaaaaa"),
            ev(1, "task_started", turn_id="t1"),
            item(1.5, "UserMessage", "how do you do"),
            # Said both ways by a release in between: once, by its item.
            ev(1.5, "user_message", message="how do you do"),
            item(2, "AgentMessage", "well, thanks"),
            ev(2, "agent_message", message="well, thanks"),
            ev(3, "task_complete", last_agent_message="well, thanks"),
        ],
    )
    [session] = codex.collect(tmp_path, None, None, ALL)

    said = sorted(session.actions, key=lambda a: a.start)
    assert [(a.category, a.name) for a in said] == [
        ("turn", "turn: how do you do"),
        ("message", "say: well, thanks"),
    ]
    assert said[0].args["prompt"] == "how do you do"
    assert said[1].args["text"] == "well, thanks"


def test_each_request_s_usage_goes_on_its_first_model_call(tmp_path: Path) -> None:
    def usage(at: float, out: int, total: int) -> dict[str, Any]:
        return ev(
            at,
            "token_count",
            info={
                "last_token_usage": {"input_tokens": 10, "output_tokens": out},
                "total_token_usage": {"output_tokens": total},
            },
        )

    def call(at: float, ident: str) -> dict[str, Any]:
        return ri(at, "custom_tool_call", name="exec", call_id=ident, input="ls")

    def answer(at: float, ident: str) -> dict[str, Any]:
        return ri(at, "custom_tool_call_output", call_id=ident, output="a")

    # As Codex writes them: a request's usage once its tool calls are answered, and said
    # again, unmoved, where nothing new was spent.
    rollout(
        tmp_path,
        "a",
        [
            meta("thread-aaaaaaaa"),
            row(0.5, "turn_context", model="gpt-5", effort="high"),
            ev(1, "task_started", turn_id="t1"),
            ev(1, "user_message", message="build it"),
            ri(2, "reasoning", summary=[{"text": "plan"}]),
            call(3, "c1"),
            answer(4, "c1"),
            usage(4.1, 7, 7),
            call(5, "c2"),
            answer(6, "c2"),
            usage(6.1, 3, 10),
            usage(6.2, 3, 10),
            item(7, "AgentMessage", "built"),
            usage(7.1, 2, 12),
            ev(8, "task_complete", last_agent_message="built"),
            # A turn cut off before its request said what it spent: what the next turn spends
            # is that turn's own.
            ev(9, "task_started", turn_id="t2"),
            ev(9, "user_message", message="ship it"),
            ri(10, "reasoning", summary=[{"text": "cut off"}]),
            ev(11, "turn_aborted", reason="interrupted"),
            ev(12, "task_started", turn_id="t3"),
            ev(12, "user_message", message="again"),
            item(13, "AgentMessage", "shipped"),
            usage(13.1, 4, 16),
            ev(14, "task_complete", last_agent_message="shipped"),
            # What another agent sent the thread is what its request read, not what it wrote.
            ev(15, "task_started", turn_id="t4"),
            ri(
                16,
                "agent_message",
                author="/root",
                recipient="/root/child",
                content="hi",
            ),
            item(17, "AgentMessage", "reported"),
            usage(17.1, 5, 21),
            ev(18, "task_complete", last_agent_message="reported"),
            # A call cut off with its turn is never answered, and holds no later request back.
            ev(19, "task_started", turn_id="t5"),
            call(20, "c3"),
            ev(21, "turn_aborted", reason="interrupted"),
            ev(22, "task_started", turn_id="t6"),
            call(23, "c4"),
            answer(24, "c4"),
            usage(24.1, 6, 27),
        ],
    )
    [session] = codex.collect(tmp_path, None, None, ALL)

    spent = [
        (a.category, a.name, a.args["usage"]["output_tokens"], a.args["model"])
        for a in sorted(session.actions, key=lambda a: a.start)
        if "usage" in a.args
    ]
    assert spent == [
        ("llm", "think: plan", 7, "gpt-5"),
        ("llm", "generate", 3, "gpt-5"),
        ("message", "say: built", 2, "gpt-5"),
        ("message", "say: shipped", 4, "gpt-5"),
        ("message", "say: reported", 5, "gpt-5"),
        ("llm", "generate", 6, "gpt-5"),
    ]


def test_a_request_over_closes_its_reasoning(tmp_path: Path) -> None:
    def usage(at: float, out: int) -> dict[str, Any]:
        return ev(
            at,
            "token_count",
            info={
                "last_token_usage": {"output_tokens": out},
                "total_token_usage": {"output_tokens": at},
            },
        )

    rollout(
        tmp_path,
        "a",
        [
            meta("thread-aaaaaaaa"),
            ev(1, "task_started", turn_id="t1"),
            ri(2, "reasoning", summary=[{"text": "first"}]),
            usage(2.1, 7),
            ri(3, "reasoning", summary=[{"text": "second"}]),
            item(4, "AgentMessage", "done"),
            usage(4.1, 3),
        ],
    )
    [session] = codex.collect(tmp_path, None, None, ALL)

    assert [
        (a.name, a.args["usage"]["output_tokens"])
        for a in sorted(session.actions, key=lambda a: a.start)
        if "usage" in a.args
    ] == [("think: first", 7), ("think: second", 3)]


def test_subagent_threads_follow_their_parent(tmp_path: Path) -> None:
    rollout(
        tmp_path,
        "p",
        [
            meta("parent-1"),
            ri(
                1,
                "function_call",
                name="spawn",
                call_id="c",
                arguments=json.dumps({"task_name": "worker"}),
            ),
        ],
    )
    rollout(
        tmp_path,
        "c",
        [
            meta("child-1", parent_thread_id="parent-1", agent_path="root/worker"),
            ev(2, "user_message", message="work"),
        ],
    )
    rollout(tmp_path, "g", [meta("grand-1", parent_thread_id="child-1")])
    rollout(tmp_path, "o", [meta("other-1")])

    found = {s.key: s for s in codex.collect(tmp_path, None, ("parent",), ALL)}
    assert set(found) == {"codex:parent-1", "codex:child-1", "codex:grand-1"}
    child = found["codex:child-1"]
    assert (child.label, child.parent) == ("root/worker", "codex:parent-1")
    [spawn] = [a for a in found["codex:parent-1"].actions if a.category == "tool"]
    assert spawn.spawn == "codex:child-1"
    assert found["codex:grand-1"].parent == "codex:child-1"


def test_skips_logs_that_are_not_rollouts_or_are_elsewhere(tmp_path: Path) -> None:
    rollout(tmp_path, "bad", ["not json", ev(1, "user_message", message="x")])
    rollout(tmp_path, "nometa", [ev(1, "user_message", message="x")])
    rollout(tmp_path, "far", [row(0, "session_meta", id="far", cwd="/else")])
    rollout(tmp_path, "here", [meta("here")])
    assert [s.ident for s in codex.collect(tmp_path, None, None, ALL)] == [
        "far",
        "here",
    ]
    assert [s.ident for s in codex.collect(tmp_path, Path(WORKSPACE), None, ALL)] == [
        "here"
    ]


def test_aborted_turn_records_why_and_window_cuts(tmp_path: Path) -> None:
    rollout(
        tmp_path,
        "a",
        [
            meta("t"),
            ev(1, "user_message", message="go"),
            ev(2, "turn_aborted", reason="interrupted"),
            ev(50, "agent_message", message="late"),
        ],
    )
    [session] = codex.collect(tmp_path, None, None, ALL)
    [turn] = [a for a in session.actions if a.category == "turn"]
    assert turn.args["result"] == "interrupted"
    [cut] = codex.collect(tmp_path, None, None, (T0, T0 + 10))
    assert [a.name for a in cut.actions] == ["turn: go"]


def test_a_copy_kept_to_carry_a_conversation_on_is_not_read_again(
    tmp_path: Path,
) -> None:
    rows: list[dict[str, Any] | str] = [
        meta("thread-aaaaaaaa"),
        ev(1, "user_message", message="hi"),
    ]
    rollout(tmp_path, "a", rows)
    jsonl(tmp_path / ".kept" / "0f" / "sessions" / "rollout-a.jsonl", rows)

    [session] = codex.collect(tmp_path, None, None, ALL)
    assert session.args["log"] == str(
        tmp_path / "sessions" / "2026" / "rollout-a.jsonl"
    )


def test_only_rollouts_that_could_be_asked_for_are_opened(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def named(at: str, ident: str, **extra: Any) -> str:
        jsonl(
            tmp_path / "sessions" / "2026" / f"rollout-2026-01-01T{at}-{ident}.jsonl",
            [meta(ident, **extra)],
        )
        return ident

    named("09-00-00", "older-1")
    asked = named("10-00-00", "asked-1")
    child = named("11-00-00", "child-1", parent_thread_id=asked)
    named("12-00-00", "later-1")
    opened: list[str] = []
    reads: Any = codex.opened

    def counted(path: Path) -> Any:
        opened.append(path.name)
        return reads(path)

    monkeypatch.setattr(codex, "opened", counted)

    found = codex.collect(tmp_path, None, ("asked",), ALL)
    assert {s.key for s in found} == {f"codex:{asked}", f"codex:{child}"}
    assert [name for name in opened if asked in name]
    # Nothing started before the thread asked for is opened to ask whose it is.
    assert not [name for name in opened if "older-1" in name]

    opened.clear()
    # And none at all for a run that opened no thread of Codex's.
    assert codex.collect(tmp_path, None, ("7b4c918b",), ALL) == []
    assert opened == []
