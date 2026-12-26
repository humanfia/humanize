"""`sessions.adopt.list`: the sessions a CLI had of its own, read off a home of its making.

Every home here is made up under the test's own directory, and read by what the driver built in
for the CLI says of it.
"""

from __future__ import annotations

import base64
import json
import os
import re
import sqlite3
import urllib.parse
from typing import TYPE_CHECKING, Any

import pytest

from hmz.drivers.harnessdriving import adopting
from hmz.harnessdrivers.builtin.agy.agy_driver import AgyDriver
from hmz.harnessdrivers.builtin.claude.claude_driver import ClaudeDriver
from hmz.harnessdrivers.builtin.codex.codex_driver import CodexDriver
from hmz.harnessdrivers.builtin.dsh.dsh_driver import DshDriver
from hmz.harnessdrivers.builtin.grok.grok_driver import GrokDriver
from hmz.harnessdrivers.builtin.kimi.kimi_driver import KimiDriver
from hmz.harnessdrivers.builtin.mcode.mcode_driver import McodeDriver
from hmz.harnessdrivers.builtin.mimo.mimo_driver import MimoDriver
from hmz.harnessdrivers.builtin.opencode.opencode_driver import OpencodeDriver
from hmz.harnessdrivers.builtin.pi.pi_driver import PiDriver
from hmz.harnessdrivers.builtin.qwen.qwen_driver import QwenDriver

if TYPE_CHECKING:
    from pathlib import Path

    from hmz.harnessdrivers import CanAdopt

DRIVERS: dict[str, CanAdopt] = {
    "agy": AgyDriver(),
    "claude": ClaudeDriver(),
    "codex": CodexDriver(),
    "dsh": DshDriver(),
    "grok": GrokDriver(),
    "kimi": KimiDriver(),
    "mcode": McodeDriver(),
    "mimo": MimoDriver(),
    "opencode": OpencodeDriver(),
    "pi": PiDriver(),
    "qwen": QwenDriver(),
}


@pytest.fixture
def homes(tmp_path: Path) -> Path:
    return tmp_path / "homes"


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    at = tmp_path / "project"
    at.mkdir()
    return at.resolve()


def _listed(homes: Path, workspace: Path, harness: str) -> list[dict[str, Any]]:
    """What one CLI lists of a workspace, by name."""
    kept = DRIVERS[harness].adoption()
    found = adopting.listed(harness, kept, homes / harness, workspace)
    return sorted(found, key=lambda one: one["ident"])


def _said(homes: Path, workspace: Path, harness: str) -> list[tuple[str, str, str]]:
    found = _listed(homes, workspace, harness)
    assert {one["cwd"] for one in found} <= {str(workspace)}
    return [(one["ident"], one["title"], one["model"]) for one in found]


def _written(path: Path, rows: list[dict[str, Any]], at: float = 0) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(one) + "\n" for one in rows))
    if at:
        os.utime(path, (at, at))
    return path


def _plain(at: Path) -> str:
    return re.sub(r"[^a-zA-Z0-9]", "-", str(at))


def _claude(
    homes: Path, cwd: Path, ident: str, said: str, at: float = 0, model: str = "m1"
) -> Path:
    return _written(
        homes / "claude" / "projects" / _plain(cwd) / f"{ident}.jsonl",
        [
            {
                "type": "user",
                "isMeta": True,
                "cwd": str(cwd),
                "message": {"content": "x"},
            },
            {
                "type": "user",
                "cwd": str(cwd),
                "timestamp": "2026-01-01T00:00:01Z",
                "message": {
                    "role": "user",
                    "content": [{"type": "text", "text": said}],
                },
            },
            {
                "type": "assistant",
                "cwd": str(cwd),
                "timestamp": "2026-01-01T00:00:02Z",
                "message": {"role": "assistant", "model": model, "content": []},
            },
        ],
        at,
    )


def _codex(
    homes: Path, cwd: Path, ident: str, said: str, at: float = 0, **meta: str
) -> Path:
    return _written(
        homes
        / "codex"
        / "sessions"
        / "2026"
        / "01"
        / "02"
        / f"rollout-2026-01-02T03-04-05-{ident}.jsonl",
        [
            {
                "timestamp": "2026-01-02T03:04:05Z",
                "type": "session_meta",
                "payload": {"id": ident, "cwd": str(cwd), **meta},
            },
            {"type": "turn_context", "payload": {"model": "g1"}},
            {
                "type": "event_msg",
                "payload": {"type": "user_message", "message": "<environment_context>"},
            },
            {"type": "event_msg", "payload": {"type": "user_message", "message": said}},
        ],
        at,
    )


def _database(
    path: Path, table: str, rows: list[dict[str, Any]], at: float = 0
) -> Path:
    """One table of a database a harness keeps, of the columns its first row names."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    columns = list(dict.fromkeys(name for one in rows for name in one))
    with sqlite3.connect(path) as connection:
        connection.execute(f"create table {table} ({', '.join(columns)})")
        connection.executemany(
            f"insert into {table} values ({', '.join('?' * len(columns))})",  # noqa: S608 -- names this test wrote
            [tuple(one.get(name) for name in columns) for one in rows],
        )
    connection.close()
    if at:
        os.utime(path, (at, at))
    return path


def _opencode(
    cwd: Path, ident: str, title: str, at: int, **more: Any
) -> dict[str, Any]:
    return {
        "id": ident,
        "parent_id": None,
        "directory": str(cwd),
        "title": title,
        "time_created": at * 1000,
        "time_updated": (at + 60) * 1000,
        "model": json.dumps({"modelID": "o1", "providerID": "zen"}),
    } | more


def _agy(homes: Path, rows: list[tuple[str, str, list[str], str]]) -> Path:
    for at, (ident, *_) in enumerate(rows, 1):
        log = homes / "agy" / "conversations" / f"{ident}.db"
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_bytes(b"")
        os.utime(log, (at * 1000, at * 1000))
    return _database(
        homes / "agy" / "conversation_summaries.db",
        "conversation_summaries",
        [
            {
                "conversation_id": ident,
                "title": title,
                "workspace_uris": json.dumps(
                    [f"file://{urllib.parse.quote(one)}" for one in places]
                ),
                "parent_conversation_id": parent,
            }
            for ident, title, places, parent in rows
        ],
    )


def _kimi(homes: Path, cwd: Path, ident: str, said: str, at: float = 0) -> Path:
    folder = homes / "kimi" / "sessions" / "proj" / ident
    _written(folder / "state.json", [{"workDir": str(cwd), "agents": {"main": {}}}])
    _written(folder / "agents" / "sub" / "wire.jsonl", [{"type": "turn.prompt"}])
    return _written(
        folder / "agents" / "main" / "wire.jsonl",
        [
            {"type": "llm.request", "modelAlias": "k3"},
            {"type": "turn.prompt", "input": "said by an agent", "origin": "agent"},
            {"type": "turn.prompt", "input": said, "origin": "user"},
        ],
        at,
    )


def _mcode(homes: Path, ident: str, said: str, at: float = 0) -> Path:
    encoded = base64.urlsafe_b64encode(ident.encode()).decode().rstrip("=")
    inside = f"<reminder>x</reminder>{said}"
    return _written(
        homes
        / "mcode"
        / "v2"
        / "sessions"
        / "2026"
        / "01"
        / "01"
        / f"20260101T000000-session_{encoded}"
        / "messages.jsonl",
        [
            {
                "message": {
                    "role": "user",
                    "content": inside,
                    "canonicalTextRange": {"startOffset": 22, "endOffset": len(inside)},
                }
            },
            {"message": {"role": "assistant", "model": "m2", "content": []}},
        ],
        at,
    )


def _placed(homes: Path, places: dict[str, Path]) -> Path:
    """Where each MiniMax Code session worked, in the database one is resumed out of."""
    return _database(
        homes / "mcode" / "v2" / "sqlite" / "runtime-state.sqlite",
        "local_runtime_sessions",
        [
            {
                "session_id": ident,
                "record_json": json.dumps({"workspaceDir": str(where)}),
            }
            for ident, where in places.items()
        ],
    )


def _dsh(
    homes: Path,
    cwd: Path,
    ident: str,
    said: str,
    at: float = 0,
    name: str = "session.v4.jsonl",
    **header: Any,
) -> Path:
    return _written(
        homes / "dsh" / "sessions" / "proj" / ident / name,
        [
            {"type": "session", "id": ident, "cwd": str(cwd), **header},
            {
                "type": "request/header",
                "data": {"header": {"config": {"model": "d1"}}},
            },
            {
                "type": "user/message",
                "data": {"source": {"kind": "system"}, "content": "set up"},
            },
            {
                "type": "user/message",
                "data": {"source": {"kind": "user"}, "content": said},
            },
        ],
        at,
    )


def test_a_log_says_the_first_line_and_the_model_of_a_session(
    homes: Path, workspace: Path, tmp_path: Path
) -> None:
    _claude(homes, workspace, "c-1", "tidy the parser\nand the tests", 100)
    _codex(homes, workspace, "x-1", "sketch a changelog", 300)
    _written(
        homes / "pi" / "sessions" / "--project--" / "2026_p-1.jsonl",
        [
            {
                "type": "session",
                "cwd": str(workspace),
                "timestamp": "2026-01-03T00:00:00Z",
            },
            {"type": "model_change", "modelId": "p1"},
            {"message": {"role": "user", "content": "ask pi"}},
        ],
        200,
    )
    _written(
        homes / "qwen" / "projects" / _plain(workspace) / "chats" / "q-1.jsonl",
        [
            {
                "type": "user",
                "cwd": str(workspace),
                "message": {"parts": [{"text": "ask qwen"}]},
            }
        ],
        50,
    )
    quoted = urllib.parse.quote(str(workspace), safe="")
    _written(
        homes / "grok" / "sessions" / quoted / "g-1" / "updates.jsonl",
        [
            {
                "params": {
                    "update": {
                        "sessionUpdate": "user_message_chunk",
                        "_meta": {"modelId": "k1"},
                        "content": {"type": "text", "text": "ask grok"},
                    }
                }
            }
        ],
        25,
    )
    # Another directory's, which are none of this workspace's.
    other = tmp_path / "other"
    _claude(homes, other, "c-2", "elsewhere", 400)
    _codex(homes, other, "x-2", "elsewhere", 400)

    assert _said(homes, workspace, "codex") == [("x-1", "sketch a changelog", "g1")]
    assert _said(homes, workspace, "pi") == [("p-1", "ask pi", "p1")]
    assert _said(homes, workspace, "claude") == [("c-1", "tidy the parser", "m1")]
    assert _said(homes, workspace, "qwen") == [("q-1", "ask qwen", "")]
    assert _said(homes, workspace, "grok") == [("g-1", "ask grok", "k1")]
    (one,) = _listed(homes, workspace, "claude")
    assert (one["began"], one["updated"]) == (1767225601, 100)


def test_a_thread_another_started_or_was_cut_from_is_no_session_of_its_own(
    homes: Path, workspace: Path
) -> None:
    _codex(homes, workspace, "x-1", "the thread")
    _codex(homes, workspace, "x-2", "its sub-agent", parent_thread_id="x-1")
    _codex(homes, workspace, "x-3", "its fork", forked_from_id="x-1")
    _dsh(homes, workspace, "session-d1", "the session")
    _dsh(homes, workspace, "session-d2", "its child", parentSession="session-d1")

    assert _said(homes, workspace, "codex") == [("x-1", "the thread", "g1")]
    assert _said(homes, workspace, "dsh") == [("session-d1", "the session", "d1")]


def test_only_the_head_and_the_tail_of_a_log_are_read(
    homes: Path, workspace: Path
) -> None:
    padding = {"type": "progress", "cwd": str(workspace), "data": "x" * 1024}
    said = {"type": "user", "message": {"role": "user", "content": "said too late"}}
    last: dict[str, Any] = {"type": "assistant", "message": {"model": "m9"}}
    _written(
        homes / "claude" / "projects" / _plain(workspace) / "c-1.jsonl",
        [*[padding] * 600, said, *[padding] * 600, last],
    )

    # What is said past the head is not what it is titled by; its tail says its model.
    assert _said(homes, workspace, "claude") == [("c-1", "", "m9")]


def test_a_session_is_listed_wherever_its_cli_says_where_it_worked(
    homes: Path, workspace: Path, tmp_path: Path
) -> None:
    other = tmp_path / "other"
    _database(
        homes / "opencode" / "opencode.db",
        "session",
        [
            _opencode(workspace, "o-1", "Ask opencode", 600),
            _opencode(other, "o-2", "elsewhere", 700),
        ],
    )
    # The fork keeps no model on a session.
    mimo = _opencode(workspace, "i-1", "Ask mimo", 500)
    del mimo["model"]
    _database(homes / "mimo" / "mimocode.db", "session", [mimo])
    _agy(
        homes,
        [
            ("a-1", "Ask agy\nand more", [str(other), str(workspace)], ""),
            ("a-2", "elsewhere", [str(other)], ""),
        ],
    )
    _kimi(homes, workspace, "session_k1", "ask kimi\nand more", 400)
    _kimi(homes, other, "session_k2", "elsewhere", 400)
    _mcode(homes, "m-1", "ask mcode", 300)
    _mcode(homes, "m-2", "elsewhere", 300)
    _mcode(homes, "m-3", "nowhere the database says", 300)
    _placed(homes, {"m-1": workspace, "m-2": other})
    _dsh(homes, workspace, "session-d1", "an older generation", 100, "session.v3.jsonl")
    _dsh(homes, workspace, "session-d1", "ask dsh", 200)
    _dsh(homes, other, "session-d2", "elsewhere", 200)
    # Compressed, which nothing here reads: not listed.
    _dsh(homes, workspace, "session-d3", "unread", 200, "session.v4.jsonl.zstd")

    assert _said(homes, workspace, "agy") == [("a-1", "Ask agy", "")]
    assert _said(homes, workspace, "opencode") == [("o-1", "Ask opencode", "o1")]
    assert _said(homes, workspace, "mimo") == [("i-1", "Ask mimo", "")]
    assert _said(homes, workspace, "kimi") == [("session_k1", "ask kimi", "k3")]
    assert _said(homes, workspace, "mcode") == [("m-1", "ask mcode", "m2")]
    assert _said(homes, workspace, "dsh") == [("session-d1", "ask dsh", "d1")]
    (one,) = _listed(homes, workspace, "opencode")
    assert (one["began"], one["updated"]) == (600, 660)


def test_a_session_another_started_is_no_session_of_its_own_in_a_database_either(
    homes: Path, workspace: Path
) -> None:
    _database(
        homes / "opencode" / "opencode.db",
        "session",
        [
            _opencode(workspace, "o-1", "the session", 600),
            _opencode(workspace, "o-2", "its sub-agent", 700, parent_id="o-1"),
        ],
    )
    _agy(
        homes,
        [
            ("a-1", "the conversation", [str(workspace)], ""),
            ("a-2", "nested in it", [str(workspace)], "a-1"),
        ],
    )
    # Untitled by its CLI, it is titled by what it was first told, where that is kept.
    with sqlite3.connect(homes / "agy" / "conversation_summaries.db") as held:
        held.execute("alter table conversation_summaries add column preview")
        held.execute("update conversation_summaries set title = '', preview = 'told'")
    held.close()
    assert _said(homes, workspace, "agy") == [("a-1", "told", "")]
    assert _said(homes, workspace, "opencode") == [("o-1", "the session", "o1")]


def _state(store: Path) -> tuple[bytes, int, list[str]]:
    beside = sorted(one.name for one in store.parent.iterdir())
    return store.read_bytes(), store.stat().st_mtime_ns, beside


@pytest.mark.parametrize("harness", ["opencode", "mimo", "agy", "mcode"])
def test_a_database_is_left_as_it_was(
    homes: Path, workspace: Path, harness: str
) -> None:
    store = {
        "opencode": lambda: _database(
            homes / "opencode" / "opencode.db",
            "session",
            [_opencode(workspace, "one", "first", 600)],
        ),
        "mimo": lambda: _database(
            homes / "mimo" / "mimocode.db",
            "session",
            [_opencode(workspace, "one", "first", 600)],
        ),
        "agy": lambda: _agy(homes, [("one", "first", [str(workspace)], "")]),
        "mcode": lambda: _placed(homes, {"one": workspace}),
    }[harness]()
    _mcode(homes, "one", "first")
    before = _state(store)

    (one,) = _said(homes, workspace, harness)

    assert one[:2] == ("one", "first")
    assert _state(store) == before


def test_a_database_that_cannot_be_read_lists_nothing(
    homes: Path, workspace: Path
) -> None:
    for at in ("opencode/opencode.db", "agy/conversation_summaries.db"):
        (homes / at).parent.mkdir(parents=True)
        (homes / at).write_bytes(b"no database at all")
    # Rows that say too little of a session are passed over, and the rest are listed.
    _database(
        homes / "mimo" / "mimocode.db",
        "session",
        [
            {"id": "i-0", "directory": str(workspace), "time_created": "soon"},
            _opencode(workspace, "i-1", "whole", 5) | {"model": "{"},
            _opencode(workspace, "i-2", "whole", 5),
        ],
    )
    _kimi(homes, workspace, "session_k1", "ask kimi")
    state = homes / "kimi" / "sessions" / "proj" / "session_k1" / "state.json"
    state.write_text("{")
    _mcode(homes, "m-1", "ask mcode")
    _placed(homes, {"m-1": workspace}).write_bytes(b"no database at all")

    for harness in ("opencode", "agy", "kimi", "mcode"):
        assert _said(homes, workspace, harness) == []
    assert [one[0] for one in _said(homes, workspace, "mimo")] == ["i-2"]
    _database(homes / "opencode" / "opencode.db", "other", [{"id": "o-1"}])
    assert _said(homes, workspace, "opencode") == []
