"""`hmz.harnessdrivers.builtin.grok.hosted`: the daemon route's sessions, read into a trace."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any

from hmz.harnessdrivers.builtin.grok import hosted, reader
from tests.unit.runtime.tracing.logs import ALL


T0 = 1_796_861_770
WORKSPACE = "/work/repo"
IDENT = "267d5000-1019-47ea-9e6f-626fc81176e8"
TURN = "acbee498-7167-4749-b45d-e7228c2dd270"


def varint(value: int) -> bytes:
    held = bytearray()
    while True:
        byte, value = value & 0x7F, value >> 7
        held.append(byte | (0x80 if value else 0))
        if not value:
            return bytes(held)


def pb(*fields: tuple[int, int | bytes | str]) -> bytes:
    """A protocol-buffer message of varints and length-delimited fields, as 2.0.13 writes."""
    out = bytearray()
    for number, value in fields:
        if isinstance(value, int):
            out += varint(number << 3) + varint(value)
        else:
            data = value.encode() if isinstance(value, str) else value
            out += varint(number << 3 | 2) + varint(len(data)) + data
    return bytes(out)


def ms(at: float) -> int:
    return int((T0 + at) * 1000)


class Store:
    """A `session.sqlite` being written, a blob at a time."""

    def __init__(self) -> None:
        self.blobs: dict[bytes, bytes] = {}

    def put(self, data: bytes | dict[str, Any]) -> bytes:
        raw = json.dumps(data).encode() if isinstance(data, dict) else data
        digest = hashlib.sha256(raw).digest()
        self.blobs[digest] = raw
        return digest

    def write(self, folder: Path) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(folder / "session.sqlite")) as db, db:
            db.execute("CREATE TABLE ItemTable (key TEXT UNIQUE, value BLOB)")
            db.execute("CREATE TABLE cursorDiskKV (key TEXT UNIQUE, value BLOB)")
            db.executemany(
                "INSERT INTO cursorDiskKV VALUES (?, ?)",
                [(f"agentKv:blob:{k.hex()}", v) for k, v in self.blobs.items()],
            )


def session(
    home: Path,
    ident: str = IDENT,
    cwd: str = WORKSPACE,
    *,
    usage: bool = True,
    child: str = "",
) -> Path:
    """One daemon-route session: a turn that read, failed a read, wrote, and answered.

    Or, given a child, that started that sub-agent where it would have written.
    """
    written = {"path": "hello.txt", "contents": "hi"}
    spawned = {"subagent_type": "explore", "description": "look", "prompt": "go"}
    store = Store()
    messages = [
        store.put({"role": "system", "content": "You are Grok."}),
        store.put({"role": "user", "content": "<user_info>\nOS\n</user_info>"}),
        store.put(
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "<system_reminder>x</system_reminder>"},
                    {"type": "text", "text": "<user_query>\nmake hi\n</user_query>"},
                ],
                "providerOptions": {"cursor": {"requestId": TURN}},
            }
        ),
        store.put(
            {
                "role": "assistant",
                "content": [
                    {"type": "reasoning", "text": "plan"},
                    {
                        "type": "tool-call",
                        "toolCallId": "c1",
                        "toolName": "Read",
                        "args": {"path": "README.md"},
                    },
                ],
            }
        ),
        store.put(
            {
                "role": "tool",
                "content": [
                    {"type": "tool-result", "toolCallId": "c1", "result": "missing"}
                ],
                "providerOptions": {
                    "cursor": {"highLevelToolCallResult": {"isError": True}}
                },
            }
        ),
        store.put(
            {
                "role": "assistant",
                "content": [
                    {
                        "type": "tool-call",
                        "toolCallId": "c2",
                        "toolName": "Task" if child else "Write",
                        "args": spawned if child else written,
                    }
                ],
            }
        ),
        store.put(
            {
                "role": "tool",
                "content": [
                    {"type": "tool-result", "toolCallId": "c2", "result": "created"}
                ],
            }
        ),
        store.put(
            {"role": "assistant", "content": [{"type": "text", "text": "Done."}]}
        ),
    ]
    prompt = store.put(pb((1, "make hi"), (2, "req"), (25, ms(1))))
    steps = [
        store.put(pb((2, pb((57, "c1"), (59, ms(2)), (60, ms(3)))))),
        store.put(pb((2, pb((57, "c2"), (58, child), (59, ms(4)), (60, ms(5)))))),
        store.put(pb((1, pb((1, "Done."), (2, ms(6)), (3, ms(7)))))),
    ]
    body = pb(
        (1, prompt),
        *((2, step) for step in steps),
        (3, TURN),
        (17, pb((1, TURN), (3, ms(1)), (4, ms(8)))),
    )
    turn = store.put(pb((1, body)))
    root = store.put(pb(*((1, one) for one in messages), (8, turn), (9, "file:///x")))
    folder = home / hosted.SESSIONS / ident
    store.write(folder)
    meta = {
        "sessionId": ident,
        "createdAtMs": ms(0),
        "updatedAtMs": ms(9),
        "title": "Make hi",
        "workspacePaths": [cwd],
        "latestRootBlobIdHex": root.hex(),
    }
    (folder / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
    if usage:
        spent = {
            "turnId": TURN,
            "inputTokens": 30,
            "outputTokens": 5,
            "cachedReadTokens": 10,
            "primaryModelId": "grok-5",
        }
        (folder / "usage.json").write_text(
            json.dumps({"sessionId": ident, "turns": [spent]}), encoding="utf-8"
        )
    return folder


def test_reads_a_daemon_session(tmp_path: Path) -> None:
    folder = session(tmp_path)
    [found] = hosted.collect(tmp_path, None, None, ALL)
    assert (found.key, found.label, found.parent) == (f"grok:{IDENT}", "main", None)
    assert found.title == f"{IDENT[:18]} · make hi"
    assert found.args == {
        "log": str(folder / "session.sqlite"),
        "cwd": WORKSPACE,
        "model": "grok-5",
        "summary": "Make hi",
    }
    by = {(a.category, a.name): a for a in found.actions}
    turn = by["turn", "turn: make hi"]
    assert (turn.start, turn.end) == (T0 + 1, T0 + 8)
    assert turn.args["turn_id"] == TURN
    assert turn.args["usage"]["inputTokens"] == 30
    read = by["tool", "Read: README.md"]
    assert (read.start, read.end) == (T0 + 2, T0 + 3)
    assert (read.args["output"], read.args["error"]) == ("missing", True)
    write = by["tool", "Write: hello.txt"]
    assert (write.start, write.end) == (T0 + 4, T0 + 5)
    assert (write.args["output"], write.args["error"]) == ("created", False)
    say = by["message", "say: Done."]
    assert (say.start, say.end) == (T0 + 6, T0 + 7)
    assert ("llm", "think: plan") in by
    assert [a.start for a in found.actions] == sorted(a.start for a in found.actions)


def test_the_reader_hands_back_both_routes(tmp_path: Path) -> None:
    session(tmp_path)
    [found] = reader.collect(tmp_path, None, None, ALL)
    assert found.ident == IDENT


def test_sessions_are_picked_by_id_and_workspace(tmp_path: Path) -> None:
    session(tmp_path)
    session(tmp_path, "0199aaaa-0000", "/else where", usage=False)
    assert [s.ident for s in hosted.collect(tmp_path, None, ("0199",), ALL)] == [
        "0199aaaa-0000"
    ]
    assert hosted.collect(tmp_path, tmp_path / "nowhere", None, ALL) == []
    [there] = hosted.collect(tmp_path, None, ("0199aaaa",), ALL)
    assert there.args["cwd"] == "/else where"
    assert "model" not in there.args
    turn = next(a for a in there.actions if a.category == "turn")
    assert "usage" not in turn.args


def test_a_store_that_cannot_be_read_is_a_session_with_nothing_in_it(
    tmp_path: Path,
) -> None:
    folder = tmp_path / hosted.SESSIONS / "s"
    folder.mkdir(parents=True)
    (folder / "session.sqlite").write_bytes(b"not a database")
    (folder / "meta.json").write_text(
        json.dumps({"workspacePaths": [WORKSPACE], "latestRootBlobIdHex": "00"}),
        encoding="utf-8",
    )
    [found] = hosted.collect(tmp_path, None, None, ALL)
    assert (found.ident, found.actions) == ("s", [])


def test_a_root_of_garbage_reads_as_no_turns(tmp_path: Path) -> None:
    store = Store()
    root = store.put(b"\xff\xff\xff")
    folder = tmp_path / hosted.SESSIONS / "g"
    store.write(folder)
    (folder / "meta.json").write_text(
        json.dumps({"workspacePaths": [WORKSPACE], "latestRootBlobIdHex": root.hex()}),
        encoding="utf-8",
    )
    [found] = hosted.collect(tmp_path, None, None, ALL)
    assert found.actions == []


def test_the_window_cuts_slices(tmp_path: Path) -> None:
    session(tmp_path)
    [found] = hosted.collect(tmp_path, None, None, (T0 + 3.5, T0 + 100))
    assert [a.name for a in found.actions] == ["Write: hello.txt", "say: Done."]


CHILD = "0199bbbb-cccc-7ddd-8eee-ffff00001111"


def test_a_sub_agent_is_linked_to_the_call_that_started_it(tmp_path: Path) -> None:
    session(tmp_path, child=CHILD)
    session(tmp_path, CHILD, "/somewhere else")
    session(tmp_path, "0199cccc-0000-7000-8000-000000000000")
    found = {s.key: s for s in reader.collect(tmp_path, Path(WORKSPACE), (IDENT,), ALL)}
    assert set(found) == {f"grok:{IDENT}", f"grok:{CHILD}"}
    child = found[f"grok:{CHILD}"]
    assert (child.parent, child.label) == (f"grok:{IDENT}", "explore · look")
    [task] = [a for a in found[f"grok:{IDENT}"].actions if a.spawn]
    assert (task.name, task.spawn) == ("Task: look", f"grok:{CHILD}")


def test_a_session_in_both_stores_is_read_from_the_daemon_s(tmp_path: Path) -> None:
    session(tmp_path)
    logged = tmp_path / "sessions" / "%2Fwork%2Frepo" / IDENT / "updates.jsonl"
    logged.parent.mkdir(parents=True)
    logged.write_text("", encoding="utf-8")
    [found] = reader.collect(tmp_path, None, None, ALL)
    assert found.args["log"].endswith("session.sqlite")


def test_where_a_session_worked_is_its_first_workspace() -> None:
    assert hosted.worked({"workspacePaths": ["/a", "/b"]}) == "/a"
    assert hosted.worked({"workspacePaths": []}) == ""
    assert hosted.worked({}) == ""
