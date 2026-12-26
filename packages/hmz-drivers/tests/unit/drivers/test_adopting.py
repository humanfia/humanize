"""The sessions a person had of each harness in a workspace, read off a home made up here.

What a driver says of where its CLI keeps them is its own, and every log and database is in the
shape that CLI writes: no harness of whoever runs this is read, and none is started.
"""

from __future__ import annotations

import base64
import importlib
import json
import os
import re
import sqlite3
import time
import urllib.parse
from typing import TYPE_CHECKING, Any

import pytest

from hmz.drivers.harnessdriving import adopting
from hmz.drivers.manifest import HarnessDriver, read
from tests.support.harness_owner import BUILTIN

if TYPE_CHECKING:
    from pathlib import Path


class Homes:
    """A home a harness, each under one directory, and what is listed of it."""

    def __init__(self, at: Path, workspace: Path) -> None:
        self.at = at
        self.workspace = workspace

    def of(self, harness: str) -> Path:
        return self.at / harness

    def listed(self, harness: str) -> list[dict[str, Any]]:
        manifest = read(BUILTIN / harness)
        assert isinstance(manifest, HarnessDriver)
        module, _, made = manifest.driver.object.partition(":")
        kept = getattr(importlib.import_module(module), made)().adoption()
        return adopting.listed(harness, kept, self.of(harness), self.workspace)

    def titles(self, harness: str) -> list[tuple[str, str, str]]:
        return sorted(
            (one["ident"], one["title"], one["model"]) for one in self.listed(harness)
        )


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    at = tmp_path / "project"
    at.mkdir()
    return at.resolve()


@pytest.fixture
def homes(tmp_path: Path, workspace: Path) -> Homes:
    return Homes(tmp_path / "homes", workspace)


# ------------------------------------------------------------------- what each CLI writes


def written(path: Path, rows: list[dict[str, Any]], at: float = 0) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(one) + "\n" for one in rows))
    if at:
        os.utime(path, (at, at))
    return path


def plain(at: Path) -> str:
    return re.sub(r"[^a-zA-Z0-9]", "-", str(at))


def claude(homes: Homes, cwd: Path, ident: str, said: str, at: float = 0) -> Path:
    told = {"role": "user", "content": [{"type": "text", "text": said}]}
    return written(
        homes.of("claude") / "projects" / plain(cwd) / f"{ident}.jsonl",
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
                "message": told,
            },
            {
                "type": "assistant",
                "timestamp": "2026-01-01T00:00:02Z",
                "message": {"role": "assistant", "model": "m1", "content": []},
            },
        ],
        at,
    )


def codex(homes: Homes, cwd: Path, ident: str, said: str, **meta: str) -> Path:
    heard = {"type": "user_message", "message": "<environment_context>"}
    return written(
        homes.of("codex")
        / "sessions/2026/01/02"
        / f"rollout-2026-01-02T03-04-05-{ident}.jsonl",
        [
            {
                "timestamp": "2026-01-02T03:04:05Z",
                "type": "session_meta",
                "payload": {"id": ident, "cwd": str(cwd), **meta},
            },
            {"type": "turn_context", "payload": {"model": "g1"}},
            {"type": "event_msg", "payload": heard},
            {"type": "event_msg", "payload": {"type": "user_message", "message": said}},
        ],
    )


def database(path: Path, table: str, rows: list[dict[str, Any]]) -> Path:
    """One table of a database a harness keeps, of the columns its rows name."""
    path.parent.mkdir(parents=True, exist_ok=True)
    columns = list(dict.fromkeys(name for one in rows for name in one))
    with sqlite3.connect(path) as connection:
        connection.execute(f"create table {table} ({', '.join(columns)})")
        connection.executemany(
            f"insert into {table} values ({', '.join('?' * len(columns))})",  # noqa: S608 -- names this test wrote
            [tuple(one.get(name) for name in columns) for one in rows],
        )
    connection.close()
    return path


def row(cwd: Path, ident: str, title: str, at: int, **more: Any) -> dict[str, Any]:
    """A session as OpenCode and MiMo Code keep one."""
    return {
        "id": ident,
        "parent_id": None,
        "directory": str(cwd),
        "title": title,
        "time_created": at * 1000,
        "time_updated": (at + 60) * 1000,
        "model": json.dumps({"modelID": "o1", "providerID": "zen"}),
        **more,
    }


def agy(homes: Homes, rows: list[tuple[str, str, list[Path], str]]) -> None:
    for at, (ident, *_) in enumerate(rows, 1):
        log = homes.of("agy") / "conversations" / f"{ident}.db"
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_bytes(b"")
        os.utime(log, (at * 1000, at * 1000))
    database(
        homes.of("agy") / "conversation_summaries.db",
        "conversation_summaries",
        [
            {
                "conversation_id": ident,
                "title": title,
                "workspace_uris": json.dumps(
                    [f"file://{urllib.parse.quote(str(one))}" for one in places]
                ),
                "parent_conversation_id": parent,
                "preview": "what it was told",
            }
            for ident, title, places, parent in rows
        ],
    )


def kimi(homes: Homes, cwd: Path, ident: str, said: str) -> Path:
    folder = homes.of("kimi") / "sessions" / "proj" / ident
    written(folder / "state.json", [{"workDir": str(cwd), "agents": {"main": {}}}])
    written(folder / "agents" / "sub" / "wire.jsonl", [{"type": "turn.prompt"}])
    return written(
        folder / "agents" / "main" / "wire.jsonl",
        [
            {"type": "llm.request", "modelAlias": "k3"},
            {"type": "turn.prompt", "input": "said by an agent", "origin": "agent"},
            {"type": "turn.prompt", "input": said, "origin": "user"},
        ],
    )


def mcode(homes: Homes, ident: str, said: str) -> None:
    encoded = base64.urlsafe_b64encode(ident.encode()).decode().rstrip("=")
    inside = f"<reminder>x</reminder>{said}"
    span = {"startOffset": 22, "endOffset": len(inside)}
    told = {"role": "user", "content": inside, "canonicalTextRange": span}
    written(
        homes.of("mcode")
        / "v2/sessions/2026/01/01"
        / f"20260101T000000-session_{encoded}"
        / "messages.jsonl",
        [
            {"message": told},
            {"message": {"role": "assistant", "model": "m2", "content": []}},
        ],
    )


def placed(homes: Homes, places: dict[str, Path]) -> Path:
    """Where each MiniMax Code session worked, in the database one is resumed out of."""
    return database(
        homes.of("mcode") / "v2/sqlite/runtime-state.sqlite",
        "local_runtime_sessions",
        [
            {"session_id": one, "record_json": json.dumps({"workspaceDir": str(at)})}
            for one, at in places.items()
        ],
    )


def dsh(
    homes: Homes, cwd: Path, ident: str, said: str, version: int = 4, **header: Any
) -> Path:
    system = {"source": {"kind": "system"}, "content": "set up"}
    return written(
        homes.of("dsh") / "sessions" / "proj" / ident / f"session.v{version}.jsonl",
        [
            {"type": "session", "id": ident, "cwd": str(cwd), **header},
            {
                "type": "request/header",
                "data": {"header": {"config": {"model": "d1"}}},
            },
            {"type": "user/message", "data": system},
            {
                "type": "user/message",
                "data": {"source": {"kind": "user"}, "content": said},
            },
        ],
    )


# ------------------------------------------------------------- each harness's own, listed


def test_each_harness_that_logs_a_session_lists_those_of_the_workspace(
    homes: Homes, workspace: Path, tmp_path: Path
) -> None:
    """REQ-HRNDRV-008."""
    other = tmp_path / "other"
    claude(homes, workspace, "c-1", "\n  tidy the parser\nand the tests")
    claude(homes, other, "c-2", "elsewhere")
    codex(homes, workspace, "x-1", "sketch a changelog")
    codex(homes, other, "x-2", "elsewhere")
    for harness in ("pi", "omp"):
        for cwd, ident in ((workspace, "p-1"), (other, "p-2")):
            written(
                homes.of(harness) / "sessions/--project--" / f"2026_{ident}.jsonl",
                [
                    {"type": "session", "cwd": str(cwd)},
                    {"type": "model_change", "modelId": "p1"},
                    {"message": {"role": "user", "content": "ask pi"}},
                ],
            )
    parts = {"parts": [{"text": "ask qwen"}]}
    written(
        homes.of("qwen") / "projects" / plain(workspace) / "chats" / "q-1.jsonl",
        [{"type": "user", "cwd": str(workspace), "message": parts}],
    )
    update = {
        "sessionUpdate": "user_message_chunk",
        "_meta": {"modelId": "k1"},
        "content": {"type": "text", "text": "ask grok"},
    }
    quoted = urllib.parse.quote(str(workspace), safe="")
    written(
        homes.of("grok") / "sessions" / quoted / "g-1" / "updates.jsonl",
        [{"params": {"update": update}}],
    )
    kimi(homes, workspace, "session_k1", "ask kimi\nand more")
    kimi(homes, other, "session_k2", "elsewhere")
    mcode(homes, "m-1", "ask mcode")
    mcode(homes, "m-2", "elsewhere")
    mcode(homes, "m-3", "nowhere the database says")
    placed(homes, {"m-1": workspace, "m-2": other})
    dsh(homes, workspace, "session-d1", "an older generation", version=3)
    dsh(homes, workspace, "session-d1", "ask dsh")
    dsh(homes, other, "session-d2", "elsewhere")

    said = {
        "claude": [("c-1", "tidy the parser", "m1")],
        "codex": [("x-1", "sketch a changelog", "g1")],
        "pi": [("p-1", "ask pi", "p1")],
        "omp": [("p-1", "ask pi", "p1")],
        "qwen": [("q-1", "ask qwen", "")],
        "grok": [("g-1", "ask grok", "k1")],
        "kimi": [("session_k1", "ask kimi", "k3")],
        "mcode": [("m-1", "ask mcode", "m2")],
        "dsh": [("session-d1", "ask dsh", "d1")],
    }
    assert {one: homes.titles(one) for one in said} == said


def test_each_harness_that_keeps_a_database_lists_the_sessions_of_the_workspace(
    homes: Homes, workspace: Path, tmp_path: Path
) -> None:
    """REQ-HRNDRV-008."""
    other = tmp_path / "other"
    store = database(
        homes.of("opencode") / "opencode.db",
        "session",
        [
            row(workspace, "o-1", "Ask opencode", 600),
            row(workspace, "o-2", "its sub-agent", 700, parent_id="o-1"),
            row(other, "o-3", "elsewhere", 700),
        ],
    )
    mimo = row(workspace, "i-1", "Ask mimo", 500)
    del mimo["model"]  # the fork keeps none on a session
    database(homes.of("mimo") / "mimocode.db", "session", [mimo])
    agy(
        homes,
        [
            ("a-1", "Ask agy\nand more", [other, workspace], ""),
            ("a-2", "elsewhere", [other], ""),
            ("a-3", "nested in it", [workspace], "a-1"),
            ("a-4", "", [workspace], ""),
        ],
    )
    stores = [store, homes.of("mimo") / "mimocode.db"]
    stores.append(homes.of("agy") / "conversation_summaries.db")
    before = [(one.read_bytes(), one.stat().st_mtime_ns) for one in stores]
    beside = [sorted(one.parent.iterdir()) for one in stores]

    (one,) = homes.listed("opencode")
    assert (one["ident"], one["title"], one["model"]) == ("o-1", "Ask opencode", "o1")
    assert (one["began"], one["updated"]) == (600.0, 660.0)
    assert one["cwd"] == str(workspace)
    assert homes.titles("mimo") == [("i-1", "Ask mimo", "")]
    assert homes.titles("agy") == [
        ("a-1", "Ask agy", ""),
        # Untitled by its CLI, it is titled by what it was first told.
        ("a-4", "what it was told", ""),
    ]
    assert homes.listed("agy")[0]["updated"] in (1000.0, 4000.0)
    # Read, and never written to nor locked.
    assert [(one.read_bytes(), one.stat().st_mtime_ns) for one in stores] == before
    assert [sorted(one.parent.iterdir()) for one in stores] == beside


def test_a_harness_that_keeps_its_sessions_in_files_alone_lists_them(
    homes: Homes, workspace: Path
) -> None:
    """REQ-HRNDRV-008: Devin's are in files, in a database, or in both."""

    def kept(ident: str, title: str, updated: int) -> dict[str, Any]:
        return {
            "id": ident,
            "working_directory": str(workspace),
            "model": "swe-2-1-low",
            "created_at": 1_700_000_000,
            "last_activity_at": 1_700_000_000 + updated,
            "title": title,
            "hidden": False,
        }

    at = homes.of("devin") / "cli"
    written(at / "sessions" / "d-1" / "meta.json", [kept("d-1", "of its file", 10)])
    assert homes.titles("devin") == [("d-1", "of its file", "swe-2-1-low")]
    # Asked for, no database is made of there being none.
    assert not (at / "sessions.db").exists()

    # Renamed since, it is listed as it is called now.
    written(at / "sessions" / "d-1" / "meta.json", [kept("d-1", "renamed", 10)])
    assert homes.titles("devin") == [("d-1", "renamed", "swe-2-1-low")]
    written(at / "sessions" / "d-1" / "meta.json", [kept("d-1", "of its file", 10)])

    # A session both say is listed once, as the one of them written to last says it.
    database(
        at / "sessions.db",
        "sessions",
        [kept("d-1", "of the database", 5), kept("d-2", "of the database", 5)],
    )
    said = [("d-1", "of its file"), ("d-2", "of the database")]
    assert [one[:2] for one in homes.titles("devin")] == said
    with sqlite3.connect(at / "sessions.db") as connection:
        connection.execute("update sessions set last_activity_at = 1700000099")
    connection.close()
    said = [("d-1", "of the database"), ("d-2", "of the database")]
    assert [one[:2] for one in homes.titles("devin")] == said


# --------------------------------------------------------------- what of a log is read


def test_when_a_session_began_and_was_last_written_to(
    homes: Homes, workspace: Path
) -> None:
    """REQ-HRNDRV-008: in epoch seconds, a moment that names no zone being in UTC."""
    claude(homes, workspace, "c-1", "one", at=100)
    untimed = {"type": "user", "cwd": str(workspace), "message": {"content": "two"}}
    at = homes.of("claude") / "projects" / plain(workspace)
    written(at / "c-2.jsonl", [untimed], at=200)
    written(at / "c-3.jsonl", [{**untimed, "timestamp": "1970-01-01T00:00:07"}], at=300)
    said = {
        one["ident"]: (one["began"], one["updated"]) for one in homes.listed("claude")
    }
    assert said == {
        "c-1": (1_767_225_601.0, 100.0),
        "c-2": (200.0, 200.0),
        "c-3": (7.0, 300.0),
    }


def test_only_the_head_and_the_tail_of_a_log_are_read(
    homes: Homes, workspace: Path
) -> None:
    padding = {"type": "progress", "cwd": str(workspace), "data": "x" * 1024}
    first = {"type": "assistant", "message": {"model": "m1"}}
    said = {"type": "user", "message": {"role": "user", "content": "said too late"}}
    last = {"type": "assistant", "message": {"model": "m9"}}
    written(
        homes.of("claude") / "projects" / plain(workspace) / "c-1.jsonl",
        [first, *[padding] * 600, said, *[padding] * 600, last],
    )
    # What is said past the head is not what it is titled by; its tail says its model.
    assert homes.titles("claude") == [("c-1", "", "m9")]


def test_a_title_is_one_line_of_what_the_person_said(
    homes: Homes, workspace: Path
) -> None:
    def told(content: str, **more: Any) -> dict[str, Any]:
        message = {"role": "user", "content": content}
        return {"type": "user", "cwd": str(workspace), "message": message, **more}

    at = homes.of("claude") / "projects" / plain(workspace)
    written(
        at / "c-1.jsonl",
        [
            told("said by the CLI", isMeta=True),
            told("said to a sub-agent", isSidechain=True),
            told("<command-name>/clear</command-name>"),
            told("x" * 500),
        ],
    )
    assert homes.titles("claude") == [("c-1", "x" * 240, "")]


def test_a_thread_another_started_or_was_cut_from_is_no_session_of_its_own(
    homes: Homes, workspace: Path
) -> None:
    codex(homes, workspace, "x-1", "the thread")
    codex(homes, workspace, "x-2", "its sub-agent", parent_thread_id="x-1")
    codex(homes, workspace, "x-3", "its fork", forked_from_id="x-1")
    dsh(homes, workspace, "session-d1", "the session")
    dsh(homes, workspace, "session-d2", "its child", parentSession="session-d1")
    assert [one["ident"] for one in homes.listed("codex")] == ["x-1"]
    assert [one["ident"] for one in homes.listed("dsh")] == ["session-d1"]


def test_a_workspace_reached_through_a_link_is_the_one_a_session_was_had_in(
    homes: Homes, workspace: Path, tmp_path: Path
) -> None:
    """A CLI writes down the directory as it was named, or as it resolves."""
    link = tmp_path / "link"
    link.symlink_to(workspace)
    claude(homes, workspace, "c-1", "as it resolves")
    claude(homes, link, "c-2", "as it was named")
    homes.workspace = link
    assert [one[0] for one in homes.titles("claude")] == ["c-1", "c-2"]


def test_two_workspaces_whose_logs_are_kept_together_are_told_apart(
    homes: Homes, workspace: Path
) -> None:
    """Claude Code names one directory for both `a.b` and `a-b`."""
    twins = workspace / "a.b", workspace / "a-b"
    for ident, one in zip(("c-1", "c-2"), twins, strict=True):
        one.mkdir()
        claude(homes, one, ident, one.name)
    homes.workspace = twins[0]
    assert homes.titles("claude") == [("c-1", "a.b", "m1")]


def test_a_session_its_harness_no_longer_knows_the_place_of_is_not_listed(
    homes: Homes, workspace: Path
) -> None:
    """Whatever its log says of where it worked: nothing could resume it there."""
    mcode(homes, "m-1", "known")
    mcode(homes, "m-2", "forgotten")
    placed(homes, {"m-1": workspace})
    for log in homes.of("mcode").rglob("messages.jsonl"):
        with log.open("a", encoding="utf-8") as more:
            more.write(json.dumps({"cwd": str(workspace)}) + "\n")
    assert [one[0] for one in homes.titles("mcode")] == ["m-1"]


def test_what_a_person_told_codex_is_read_off_either_record_of_it(
    homes: Homes, workspace: Path
) -> None:
    codex(homes, workspace, "x-1", "as an event")
    (log,) = homes.of("codex").rglob("*.jsonl")
    began = log.read_text(encoding="utf-8").splitlines()[0]
    item = {"type": "UserMessage", "content": [{"type": "text", "text": "as an item"}]}
    written(log, [json.loads(began), {"type": "event_msg", "payload": {"item": item}}])
    assert [one[1] for one in homes.titles("codex")] == ["as an item"]


def test_a_moment_that_names_no_zone_is_not_in_this_machine_s(
    homes: Homes, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    said = {"type": "user", "cwd": str(workspace), "message": {"content": "one"}}
    at = homes.of("claude") / "projects" / plain(workspace) / "c-1.jsonl"
    written(at, [{**said, "timestamp": "1970-01-01T00:00:07"}], at=300)
    with monkeypatch.context() as elsewhere:
        elsewhere.setenv("TZ", "JST-9")
        time.tzset()
        try:
            (one,) = homes.listed("claude")
        finally:
            elsewhere.undo()
            time.tzset()
    assert one["began"] == 7.0


# ---------------------------------------------------------------- what cannot be read


def test_what_cannot_be_read_lists_nothing_and_fails_nothing(
    homes: Homes, workspace: Path
) -> None:
    for at in ("opencode/opencode.db", "agy/conversation_summaries.db"):
        (homes.at / at).parent.mkdir(parents=True)
        (homes.at / at).write_bytes(b"no database at all")
    # Rows that say too little of a session are passed over, and the rest are listed.
    database(
        homes.of("mimo") / "mimocode.db",
        "session",
        [
            {"id": "i-0", "directory": str(workspace), "time_created": "soon"},
            row(workspace, "i-1", "whole", 5, model="{"),
            row(workspace, "i-2", "whole", 5),
        ],
    )
    log = kimi(homes, workspace, "session_k1", "ask kimi")
    (log.parents[2] / "state.json").write_text("{")
    mcode(homes, "m-1", "ask mcode")
    placed(homes, {"m-1": workspace}).write_bytes(b"no database at all")
    dsh(homes, workspace, "session-d1", "unread").rename(
        homes.of("dsh") / "sessions/proj/session-d1/session.v4.jsonl.zstd"
    )

    assert homes.titles("mimo") == [("i-2", "whole", "o1")]
    # Nor does a home there is nothing in list any, or have anything made in it.
    for harness in ("opencode", "agy", "kimi", "mcode", "dsh", "claude", "devin"):
        assert homes.listed(harness) == [], harness
    empty = Homes(homes.at / "none", workspace)
    for harness in ("opencode", "mimo", "agy", "devin"):
        assert empty.listed(harness) == [], harness
    assert not empty.at.exists()
