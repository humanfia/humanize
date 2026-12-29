"""OpenCode 2.6 session history, through the driver's trace and adoption interfaces."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from hmz.harnessdrivers.builtin.opencode.opencode_driver import DATABASE, OpencodeDriver
from tests.support.daemon.logs import ALL

WORKSPACE = Path("/work/repo")
USAGE = {"input": 20, "output": 3, "reasoning": 0, "cache": {"read": 2, "write": 1}}


@pytest.fixture
def store(tmp_path: Path) -> Path:
    """A checkpointed store as written by 2.6.6, with a child and another workspace."""
    path = tmp_path / DATABASE
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""
            pragma journal_mode = wal;
            create table session_v2 (id, directory, title, parent_id, fork_session_id, model,
                                     time_created, time_updated);
            create table session_message (id, session_id, type, seq,
                                          time_created, time_updated, data);
            create table session_part (message_id, session_id, ordinal, type,
                                       time_created, time_updated, data);
            insert into session_v2 values
                ('ses_main', '/work/repo', 'Hello', null, null,
                 '{"id":"configured","providerID":"zen"}', 1000, 5000),
                ('ses_child', '/work/repo', null, 'ses_main', null, null, 2100, 4000),
                ('ses_fork', '/else', null, null, 'ses_main', null, 3000, 5000);
            insert into session_message values
                ('note', 'ses_fork', 'synthetic', 1, 3000, 3000, '{"text":"forked"}'),
                ('next', 'ses_fork', 'user', 2, 3200, 3200, '{"text":"continue"}'),
                ('user', 'ses_main', 'user', 4, 1100, 1101, '{"text":"-one\\ntwo"}'),
                ('idle', 'ses_main', 'idle', 21, 5000, 5000, '{"outcome":"succeeded"}');
            insert into session_part values
                ('first', 'ses_main', 1, 'tool', 2100, 2400,
                 '{"type":"tool","name":"shell","state":{"status":"completed",
                   "input":{"command":"echo probe"},"content":[{"type":"text","text":"probe"}]},
                   "time":{"created":2100,"ran":2200,"completed":2400}}'),
                ('first', 'ses_main', 0, 'text', 2100, 2100,
                 '{"type":"text","text":"Checking"}'),
                ('last', 'ses_main', 0, 'text', 3100, 3200, '{"type":"text","text":"OK"}');
        """)
        answer = json.dumps(
            {
                "model": {"id": "served", "providerID": "mock", "variant": "high"},
                "tokens": USAGE,
                "content": [],
            }
        )
        db.executemany(
            "insert into session_message values (?, 'ses_main', 'assistant', ?, ?, ?, ?)",
            [("last", 15, 3000, 4000, answer), ("first", 5, 2000, 2500, answer)],
        )
        db.commit()
    return path


def test_reads_recorded_turns_and_usage_once(store: Path) -> None:
    """REQ-HRNDRV-007: preserve the conversation without counting idle or session totals."""
    before = store.read_bytes()
    [session, child] = OpencodeDriver().collect(store.parent, WORKSPACE, None, ALL)
    assert session.key == "opencode:ses_main"
    assert child.parent == session.key
    assert (session.args["model"], session.args["provider"]) == ("configured", "zen")
    assert [action.category for action in session.actions] == [
        "turn",
        "llm",
        "message",
        "tool",
        "llm",
        "message",
    ]
    prompt, first, checking, tool, last, answer = session.actions
    assert prompt.args["prompt"] == "-one\ntwo"
    assert (
        first.args
        == last.args
        == {"model": "served", "provider": "mock", "usage": USAGE}
    )
    assert (checking.args["text"], answer.args["text"]) == ("Checking", "OK")
    assert (tool.name, tool.args["output"]) == ("shell: echo probe", "probe")
    assert (tool.start, tool.end) == (2.2, 2.4)
    assert (answer.start, answer.end) == (3.1, 3.2)
    assert store.read_bytes() == before
    assert list(store.parent.iterdir()) == [store]


def test_reads_only_selected_history(store: Path) -> None:
    """REQ-HRNDRV-007: select the right session and include both window boundaries."""
    driver = OpencodeDriver()
    assert driver.collect(store.parent, None, ("opencode:ses_missing",), ALL) == []
    [session] = driver.collect(store.parent, None, ("opencode:ses_main",), (3, 3))
    assert [action.category for action in session.actions] == ["llm", "message"]
    assert session.actions[-1].args["text"] == "OK"
    [fork] = driver.collect(store.parent, None, ("opencode:ses_fork",), ALL)
    assert fork.key == "opencode:ses_fork"
    assert fork.parent is None
    assert [action.args for action in fork.actions] == [{"prompt": "continue"}]


def test_lists_only_top_level_conversations(store: Path) -> None:
    """REQ-HRNDRV-007: expose the original IDs and models without touching the store."""
    before = store.read_bytes()
    stored = OpencodeDriver().adoption().stored
    assert stored is not None
    found = {one.ident: one for one in stored[1]("opencode", store)}
    assert set(found) == {"ses_main", "ses_fork"}
    main = found["ses_main"]
    assert (main.harness, main.model, main.title) == ("opencode", "configured", "Hello")
    assert (main.cwd, main.log) == (str(WORKSPACE), store)
    assert (main.began, main.updated) == (
        "1970-01-01T00:00:01+00:00",
        "1970-01-01T00:00:05+00:00",
    )
    assert store.read_bytes() == before
    assert list(store.parent.iterdir()) == [store]


def test_lists_a_linked_home_but_not_a_linked_database(store: Path) -> None:
    """REQ-HRNDRV-007: read the selected home, never a link planted inside it."""
    stored = OpencodeDriver().adoption().stored
    assert stored is not None
    home = store.parent / "home"
    home.mkdir()
    store.rename(home / DATABASE)
    alias = store.parent / "alias"
    alias.symlink_to(home, target_is_directory=True)
    assert {one.ident for one in stored[1]("opencode", alias / DATABASE)} == {
        "ses_main",
        "ses_fork",
    }
    store.symlink_to(home / DATABASE)
    assert stored[1]("opencode", store) == []
    assert OpencodeDriver().collect(store.parent, None, None, ALL) == []


def test_a_store_that_cannot_be_read_is_not_an_empty_one(store: Path) -> None:
    """REQ-HRNDRV-007: a list that says so is asked again, where an empty one is kept."""
    stored = OpencodeDriver().adoption().stored
    assert stored is not None
    store.write_bytes(b"half written" * 100)
    with pytest.raises(sqlite3.Error):
        stored[1]("opencode", store)


def test_live_session_in_the_write_ahead_log(store: Path) -> None:
    """REQ-HRNDRV-007: a committed session is visible even while the CLI is open."""
    driver = OpencodeDriver()
    stored = driver.adoption().stored
    assert stored is not None
    with closing(sqlite3.connect(store)) as db:
        db.execute(
            "insert into session_v2 values ('ses_live', '/work/repo', null, null, null, null, 1, 2)"
        )
        db.commit()
        [session] = driver.collect(store.parent, None, ("opencode:ses_live",), ALL)
        assert session.key == "opencode:ses_live"
        assert "ses_live" in {one.ident for one in stored[1]("opencode", store)}
