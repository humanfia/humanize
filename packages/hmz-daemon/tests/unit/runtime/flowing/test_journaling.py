"""What a resumable run writes down, and what a resumed one reads back: `journaling`."""

from __future__ import annotations

import asyncio
import errno
import json
from typing import TYPE_CHECKING, Any

import pytest

from hmz import atomic
from hmz.flows import FlowCancelled, FlowRuntimeError, StateNotSerializable
from hmz.runtime.flowing import journaling
from hmz.runtime.flowing.journaling import (
    SESSION,
    FlowStateImpl,
    Journal,
    Past,
    digest,
)

if TYPE_CHECKING:
    from collections.abc import Iterable
    from pathlib import Path


@pytest.fixture(autouse=True)
def _writes_plainly(monkeypatch: pytest.MonkeyPatch) -> None:
    """The atomic write of coganchor's, as a plain one: what it writes is what is asserted."""

    def writes(
        at: Path, said: str | bytes | Iterable[bytes], *, mode: int | None = None
    ) -> None:
        if isinstance(said, str):
            at.write_text(said)
        elif isinstance(said, bytes):
            at.write_bytes(said)
        else:
            at.write_bytes(b"".join(said))
        if mode is not None:
            at.chmod(mode)

    monkeypatch.setattr(atomic, "writes", writes)


def lines(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_bytes().splitlines()]


# --------------------------------------------------------------------------- digest


def test_digest_is_stable_and_tells_calls_apart() -> None:
    one = digest("x:y", "task", ["a=claude"], b"{}")
    assert one == digest("x:y", "task", ["a=claude"], b"{}")
    assert len(one) == 32
    assert int(one, 16) >= 0
    others = {
        digest("x:z", "task", ["a=claude"], b"{}"),
        digest("x:y", "other", ["a=claude"], b"{}"),
        digest("x:y", "task", ["a=codex"], b"{}"),
        digest("x:y", "task", ["a=claude"], b'{"n":1}'),
        digest("x:y", "task", [], b"{}"),
    }
    assert one not in others
    assert len(others) == 5


def test_digest_takes_text_python_cannot_encode() -> None:
    assert digest("x", "\udcff", [], b"")


# -------------------------------------------------------------------------- journal


async def test_a_fresh_journal_is_a_header(tmp_path: Path) -> None:
    path = tmp_path / "deep" / "run.jsonl"
    journal, past = Journal.opened(path, asyncio.get_running_loop(), resume=False)
    journal.close()
    assert past is None
    assert lines(path) == [{"t": "journal", "v": 1}]


async def test_a_new_journal_is_its_users_alone_and_one_there_keeps_its_mode(
    tmp_path: Path,
) -> None:
    new, there = tmp_path / "new.jsonl", tmp_path / "there.jsonl"
    there.write_text(
        '{"t":"journal","v":1}\n'
        '{"t":"call","id":1,"parent":0,"digest":"d","seq":0,"ref":"m:f"}\n'
    )
    there.chmod(0o640)
    loop = asyncio.get_running_loop()

    Journal.opened(new, loop, resume=False)[0].close()
    Journal.opened(there, loop, resume=True)[0].close()

    assert [one.stat().st_mode & 0o7777 for one in (new, there)] == [0o600, 0o640]


async def test_resuming_what_is_not_there_is_refused_rather_than_started_afresh(
    tmp_path: Path,
) -> None:
    path = tmp_path / "run.jsonl"
    with pytest.raises(FileNotFoundError):
        Journal.opened(path, asyncio.get_running_loop(), resume=True)
    path.write_text('{"t": "journal", "v": 1}\n')
    with pytest.raises(ValueError, match="holds no call to go on from"):
        Journal.opened(path, asyncio.get_running_loop(), resume=True)
    # And left as it was.
    assert path.read_text() == '{"t": "journal", "v": 1}\n'


async def test_a_journal_that_cannot_be_written_keeps_no_more_and_is_put_aside(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "resume.jsonl"
    journal, _ = Journal.opened(path, asyncio.get_running_loop(), resume=False)
    journal.call(1, 0, "d", 0, b'"m:f"')
    journal.set(1, "round", b"1")

    def full(fd: int, data: bytes) -> int:
        raise OSError(errno.ENOSPC, "No space left on device")

    with monkeypatch.context() as patched:
        patched.setattr(journaling.os, "write", full)
        with pytest.raises(FlowRuntimeError, match="kept no more"):
            journal.set(1, "round", b"2")
    # Nothing more is kept, but the end of a call, which is not in the way of anything.
    with pytest.raises(FlowRuntimeError, match="kept no more"):
        journal.set(1, "round", b"3")
    journal.end(1, ok=True)
    journal.close()
    assert not path.exists()
    assert (tmp_path / "resume.lost").exists()


async def test_records_are_batched_and_state_writes_are_not(tmp_path: Path) -> None:
    path = tmp_path / "run.jsonl"
    journal, _ = Journal.opened(path, asyncio.get_running_loop(), resume=False)
    journal.call(1, 0, "d1", 0, b'"m:f"')
    journal.note({"t": "session", "id": 1, "role": "a", "session": "s"})
    assert journal.records == 2
    assert journal.writes == 0
    assert len(lines(path)) == 1
    journal.set(1, "round", b"2")
    assert journal.writes == 1
    assert [one["t"] for one in lines(path)] == ["journal", "call", "session", "set"]
    journal.delete(1, "round")
    journal.end(1, ok=False)
    journal.close()
    journal.close()
    assert lines(path)[-2:] == [
        {"t": "del", "id": 1, "key": "round"},
        {"t": "end", "id": 1, "ok": False},
    ]
    assert journal.records == 5


async def test_a_batch_is_written_when_its_time_comes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(journaling, "BATCH", 0.0)
    path = tmp_path / "run.jsonl"
    journal, _ = Journal.opened(path, asyncio.get_running_loop(), resume=False)
    journal.end(3, ok=True)
    journal.end(4, ok=True)
    assert journal.writes == 0
    for _ in range(3):
        await asyncio.sleep(0)
    assert journal.writes == 1
    assert lines(path)[-2:] == [
        {"t": "end", "id": 3, "ok": True},
        {"t": "end", "id": 4, "ok": True},
    ]
    journal.flush()
    assert journal.writes == 1
    journal.close()


def earlier(path: Path, *junk: object) -> None:
    """A journal an earlier run left: two calls, one ended, and a line cut off."""
    records: list[object] = [
        {"t": "journal", "v": 1},
        {"t": "call", "id": 1, "parent": 0, "digest": "top", "seq": 0, "ref": "m:f"},
        {"t": "set", "id": 1, "key": "round", "value": 1},
        {"t": "set", "id": 1, "key": "round", "value": 2},
        {"t": "set", "id": 1, "key": "gone", "value": True},
        {"t": "del", "id": 1, "key": "gone"},
        {"t": "call", "id": 2, "parent": 1, "digest": "sub", "seq": 0, "ref": "m:g"},
        {"t": "call", "id": 3, "parent": 1, "digest": "sub", "seq": 1, "ref": "m:g"},
        {"t": "session", "id": 2, "role": "a", "session": "s-1"},
        {"t": "end", "id": 2, "ok": True},
        *junk,
    ]
    text = "\n".join(json.dumps(one) for one in records)
    path.write_text(text + '\n{"t": "set", "id": 1, "ke')


async def test_resuming_picks_up_the_earlier_run_compacted(tmp_path: Path) -> None:
    path = tmp_path / "run.jsonl"
    earlier(path)
    journal, past = Journal.opened(path, asyncio.get_running_loop(), resume=True)
    journal.close()
    assert past is not None
    assert past.root == 1
    assert past.next_id == 4
    top = past.calls[1]
    assert (top.ref, top.state, top.ended) == ("m:f", {"round": 2}, None)
    first = past.claim(1, "sub", 0)
    second = past.claim(1, "sub", 1)
    assert first is not None
    assert second is not None
    assert (first.id, first.ended) == (2, True)
    assert second.id == 3
    assert past.claim(1, "sub", 2) is None
    assert past.claim(1, "other", 0) is None
    assert lines(path) == [
        {"t": "journal", "v": 1},
        {"t": "call", "id": 1, "parent": 0, "digest": "top", "seq": 0, "ref": "m:f"},
        {"t": "set", "id": 1, "key": "round", "value": 2},
        {"t": "call", "id": 2, "parent": 1, "digest": "sub", "seq": 0, "ref": "m:g"},
        {"t": "session", "id": 2, "role": "a", "session": "s-1"},
        {"t": "end", "id": 2, "ok": True},
        {"t": "call", "id": 3, "parent": 1, "digest": "sub", "seq": 1, "ref": "m:g"},
    ]


@pytest.mark.parametrize(
    "junk",
    [
        {"t": "set", "id": 99, "key": "orphan", "value": 0},
        {"t": "set", "id": "x", "key": "k"},
        ["not", "a", "record"],
        {"t": "call", "id": 4, "parent": 1, "digest": "sub", "seq": 1, "ref": "m:g"},
        {"t": "end", "id": 2, "ok": "false"},
    ],
)
async def test_a_journal_holding_what_no_run_writes_is_not_resumed(
    tmp_path: Path, junk: object
) -> None:
    path = tmp_path / "run.jsonl"
    earlier(path, junk)
    with pytest.raises(ValueError, match=r"no record replay takes|not a record"):
        Journal.opened(path, asyncio.get_running_loop(), resume=True)


async def test_not_resuming_writes_over_what_was_there(tmp_path: Path) -> None:
    path = tmp_path / "run.jsonl"
    earlier(path)
    journal, past = Journal.opened(path, asyncio.get_running_loop(), resume=False)
    journal.close()
    assert past is None
    assert lines(path) == [{"t": "journal", "v": 1}]


def test_an_empty_past_starts_ids_at_one() -> None:
    assert Past().next_id == 1
    assert Past().claim(0, "x", 0) is None


# ---------------------------------------------------------------------------- state


def test_state_without_a_journal_is_a_mapping_of_json() -> None:
    state = FlowStateImpl({}, None, 0)
    held = [1, 2]
    state["list"] = held
    state["tuple"] = (1, "a")
    state["dict"] = {1: "one"}
    held.append(3)
    assert state["list"] == [1, 2]
    assert state["tuple"] == [1, "a"]
    assert state["dict"] == {"1": "one"}
    assert len(state) == 3
    assert list(state) == ["list", "tuple", "dict"]
    assert "list" in state
    assert "nothing" not in state
    assert state.get("nothing", 7) == 7
    del state["list"]
    assert "list" not in state
    assert repr(state) == "FlowState({'tuple': [1, 'a'], 'dict': {'1': 'one'}})"
    with pytest.raises(KeyError):
        _ = state["list"]


def test_a_value_read_from_state_and_changed_changes_nothing_kept() -> None:
    state = FlowStateImpl({"held": {"seen": ["a"]}}, None, 0)
    state["log"] = ["turn 1"]

    state["log"].append("turn 2")
    state["held"]["seen"].append("b")
    state.get("held")["more"] = 1
    assert state["log"] == ["turn 1"]
    assert state["held"] == {"seen": ["a"]}

    # Assigned again, the change is kept.
    log = state["log"]
    log.append("turn 2")
    state["log"] = log
    assert state["log"] == ["turn 1", "turn 2"]


@pytest.mark.parametrize("value", [object(), {1, 2}, b"bytes"])
def test_state_refuses_what_json_cannot_hold(value: object) -> None:
    state = FlowStateImpl({}, None, 0)
    with pytest.raises(StateNotSerializable):
        state["x"] = value
    assert "x" not in state


def test_state_refuses_a_key_that_is_not_text() -> None:
    state = FlowStateImpl({}, None, 0)
    with pytest.raises(StateNotSerializable, match="string"):
        state[1] = "x"  # pyright: ignore[reportArgumentType]


async def test_state_writes_land_in_the_journal_and_none_once_it_is_closed(
    tmp_path: Path,
) -> None:
    path = tmp_path / "run.jsonl"
    journal, _ = Journal.opened(path, asyncio.get_running_loop(), resume=False)
    state = FlowStateImpl({}, journal, 5)
    state["round"] = 2
    state["note"] = "é"
    del state["round"]
    journal.close()

    # Refused rather than lost, changing nothing: the run that kept it is over.
    with pytest.raises(FlowCancelled):
        state["late"] = 1
    with pytest.raises(FlowCancelled):
        del state["note"]
    with pytest.raises(FlowCancelled):
        journal.note({"t": "session", "id": 5})
    assert {key: state[key] for key in state} == {"note": "é"}
    assert lines(path)[1:] == [
        {"t": "set", "id": 5, "key": "round", "value": 2},
        {"t": "set", "id": 5, "key": "note", "value": "é"},
        {"t": "del", "id": 5, "key": "round"},
    ]


class Session:
    """A session, as far as a flow's state is concerned."""

    def __init__(self, name: str) -> None:
        self.name = name


class Conversations:
    """Keeps a :class:`Session` as its name, and reads one back as a new one."""

    def __init__(self) -> None:
        self.read: list[str] = []

    def kept(self, value: object) -> dict[str, Any]:
        if not isinstance(value, Session):
            raise TypeError(f"{value!r} is no session")
        return {SESSION: {"name": value.name}}

    def carried(self, said: dict[str, Any]) -> Session:
        self.read.append(said["name"])
        return Session(said["name"])


async def test_a_session_in_state_is_written_down_and_read_back_as_a_new_one(
    tmp_path: Path,
) -> None:
    path = tmp_path / "run.jsonl"
    journal, _ = Journal.opened(path, asyncio.get_running_loop(), resume=False)
    conversations = Conversations()
    state = FlowStateImpl({}, journal, 5, conversations)
    one = Session("one")

    state["at"] = {"round": 1, "sessions": [one, "not one"]}
    state["plain"] = {"round": 2}
    first, second = state["at"]["sessions"][0], state.get("at")["sessions"][0]
    journal.close()

    assert (first.name, second.name) == ("one", "one")
    assert first is not one
    assert first is not second
    assert state["plain"] == {"round": 2}
    assert conversations.read == ["one", "one"]
    assert lines(path)[1]["value"] == {
        "round": 1,
        "sessions": [{SESSION: {"name": "one"}}, "not one"],
    }


def test_a_key_written_over_with_no_session_reads_back_as_written() -> None:
    conversations = Conversations()
    state = FlowStateImpl({}, None, 0, conversations)
    state["s"] = Session("one")
    state["s"] = {SESSION: "a flow's own", "and": "more"}

    assert state["s"] == {SESSION: "a flow's own", "and": "more"}
    del state["s"]
    state["s"] = 1
    assert state["s"] == 1
    assert conversations.read == []


def test_a_session_held_from_a_journal_is_read_back_as_one() -> None:
    conversations = Conversations()
    state = FlowStateImpl({"s": [{SESSION: {"name": "kept"}}]}, None, 0, conversations)

    assert [one.name for one in state["s"]] == ["kept"]


def test_a_value_no_conversations_keep_is_refused_as_json_refuses_it() -> None:
    state = FlowStateImpl({}, None, 0, Conversations())

    with pytest.raises(StateNotSerializable, match="no session"):
        state["s"] = object()
