"""`hmz.daemon.api.runs`: what a call to `runs.*` is refused for before any epic is read."""

from __future__ import annotations

import base64
import json
import threading
from typing import TYPE_CHECKING, Any, cast

import pytest

from hmz.daemon._internal.rpc import RpcError
from hmz.daemon.api import files, runs

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from pathlib import Path

    from hmz.daemon._internal.rpc import Call


class _Session:
    """A session as a handle reads it: whether it has closed, and waiting for it to."""

    def __init__(self) -> None:
        self._closed = threading.Event()
        self._closing: list[Callable[[], None]] = []

    @property
    def closed(self) -> bool:
        return self._closed.is_set()

    def wait(self, timeout: float | None = None) -> bool:
        return self._closed.wait(timeout)

    def closing(self, told: Callable[[], None]) -> None:
        self._closing.append(told)

    def close(self) -> None:
        self._closed.set()
        for told in self._closing:
            told()


class _Call:
    """A call as a handler reads it."""

    def __init__(self, peer: _Session, method: str, **params: Any) -> None:
        self.peer = peer
        self.method = method
        self.params = params


class _Runs:
    """The runs, as far as an import reads them: what it was handed."""

    def __init__(self) -> None:
        self.archives: list[tuple[str, bytes]] = []

    def imported(self, archive: Path) -> dict[str, Any]:
        self.archives.append((archive.name, archive.read_bytes()))
        return {"name": "e", "workspace": "/w", "resumable": True, "why": ""}


@pytest.fixture
def session() -> Iterator[_Session]:
    one = _Session()
    yield one
    one.close()


@pytest.fixture
def held(monkeypatch: pytest.MonkeyPatch) -> _Runs:
    fake = _Runs()
    monkeypatch.setattr(runs, "RUNS", fake)
    return fake


def _listing(
    every: Callable[[str], list[Any]],
) -> Callable[[str], tuple[list[Any], list[str]]]:
    """An inventory of the epics `every` lists, every one of whose records was read."""

    def inventory(workspace: str = "") -> tuple[list[Any], list[str]]:
        return every(workspace), []

    return inventory


def _call(session: _Session, method: str, **params: Any) -> Any:
    table = {**runs.METHODS, **files.METHODS}
    return table[method](cast("Call", _Call(session, method, **params)))


def _refused(session: _Session, method: str, **params: Any) -> RpcError:
    with pytest.raises(RpcError) as refused:
        _call(session, method, **params)
    return refused.value


def _sent(session: _Session, name: str, data: bytes) -> str:
    handle = _call(session, "files.create", name=name, size=len(data))["handle"]
    encoded = base64.b64encode(data).decode()
    _call(session, "files.write", handle=handle, offset=0, data=encoded)
    return handle


def test_every_method_of_the_family_is_served() -> None:
    assert set(runs.METHODS) == {
        f"runs.{one}"
        for one in (
            "list",
            "get",
            "trace",
            "traced",
            "timeline",
            "span",
            "artifacts",
            "artifact",
            "bundle",
            "backup",
            "import",
            "usage",
            "attempt",
        )
    }


@pytest.mark.parametrize(
    ("method", "params", "message"),
    [
        ("runs.list", {"limit": 0}, "runs.list takes limit as integer from 1 to 200."),
        (
            "runs.list",
            {"limit": 201},
            "runs.list takes limit as integer from 1 to 200.",
        ),
        ("runs.list", {"offset": -1}, "runs.list takes offset as integer from 0."),
        ("runs.usage", {"days": 0}, "runs.usage takes days as integer from 1 to 365."),
        (
            "runs.usage",
            {"days": 366},
            "runs.usage takes days as integer from 1 to 365.",
        ),
        (
            "runs.backup",
            {"name": "e", "to": [1]},
            "runs.backup takes to as array of strings.",
        ),
        ("runs.import", {}, "runs.import takes handle or path, one of them."),
        (
            "runs.import",
            {"handle": "h", "path": "/x"},
            "runs.import takes handle or path, one of them.",
        ),
    ],
)
def test_parameters_out_of_their_range_are_refused(
    session: _Session, method: str, params: dict[str, Any], message: str
) -> None:
    refused = _refused(session, method, **params)

    assert (refused.code, refused.message) == (-32602, message)


@pytest.mark.parametrize("method", ["runs.list", "runs.usage"])
def test_the_epics_of_a_workspace_since_removed_are_still_read(
    session: _Session, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, method: str
) -> None:
    from types import SimpleNamespace

    import hmz.runtime.epic
    from hmz.daemon import reach

    asked: list[str] = []

    def every(workspace: str = "") -> list[Any]:
        asked.append(workspace)
        return []

    def spent(ran: list[Any], days: int) -> dict[str, Any]:
        del ran, days
        none = dict.fromkeys(
            ("runs", "cost", "output_tokens", "seconds", "money", "tokens", "worked"), 0
        )
        return {"days": [], "flows": [], "ended": {}, "whole": none}

    monkeypatch.setattr(
        runs, "RUNS", SimpleNamespace(all=every, inventory=_listing(every))
    )
    monkeypatch.setattr(runs, "running", list)
    monkeypatch.setattr(reach, "conversations", lambda: SimpleNamespace(epics=set))
    monkeypatch.setattr(hmz.runtime.epic, "spending", spent)
    gone = tmp_path / "gone"

    _call(session, method, workspace=str(gone))

    # The directory is not there, and what was written down of it is what is asked for.
    assert asked == [str(gone.resolve())]


def test_epics_that_cannot_be_listed_are_refused_to_ai_chan_too(
    session: _Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    from types import SimpleNamespace

    from hmz.daemon import reach

    def inventory(workspace: str = "") -> tuple[list[Any], list[str]]:
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(runs, "RUNS", SimpleNamespace(inventory=inventory))
    monkeypatch.setattr(runs, "running", list)

    def reached(name: str, workspace: str) -> bool:
        del name, workspace
        return True

    monkeypatch.setattr(reach, "epics", lambda: reached)
    monkeypatch.setattr(reach, "conversations", lambda: SimpleNamespace(epics=set))

    with pytest.raises(RpcError) as refused:
        _call(session, "runs.list", workspace="/w")
    assert (refused.value.code, refused.value.data) == (503, {"unreadable": True})


@pytest.mark.parametrize(
    ("said", "code", "data"),
    [
        ("an epic is already here, at /h/epics/-w/an epic", 409, {"name": "an epic"}),
        ("x.hmzepic is not a bundle Humanize can read: not a gzip file", 400, None),
    ],
)
def test_an_import_refused_says_why_and_names_the_epic_already_here(
    said: str, code: int, data: dict[str, str] | None
) -> None:
    refused = runs.refused(ValueError(said))

    assert (refused.code, refused.message, refused.data) == (code, f"{said}.", data)


def test_an_archive_sent_is_imported_under_its_name_and_taken(
    session: _Session, held: _Runs
) -> None:
    handle = _sent(session, "e.hmzepic", b"bytes")

    assert _call(session, "runs.import", handle=handle)["name"] == "e"
    assert held.archives == [("e.hmzepic", b"bytes")]
    gone = _refused(session, "files.close", handle=handle)
    assert (gone.code, gone.message) == (404, f"There is no file {handle}.")


@pytest.mark.parametrize("name", ["", "..", "a/b", "a\\b", "a\0b", "x" * 256])
def test_an_archive_sent_under_no_file_name_is_refused_and_taken(
    session: _Session, held: _Runs, name: str
) -> None:
    handle = _sent(session, name, b"x")

    refused = _refused(session, "runs.import", handle=handle)

    assert (refused.code, refused.message) == (400, "That is not a file name.")
    assert not held.archives
    assert _refused(session, "files.close", handle=handle).code == 404


def test_an_archive_named_by_a_path_is_a_whole_one(
    session: _Session, held: _Runs
) -> None:
    refused = _refused(session, "runs.import", path="x.hmzepic")

    assert (refused.code, refused.message) == (
        400,
        "Say path as a whole path on this machine.",
    )
    assert not held.archives


def _ran(flow: str, **said: Any) -> Any:
    """An epic read back, as far as a row reads one."""
    from pathlib import Path
    from types import SimpleNamespace

    return SimpleNamespace(
        name="20260101-abc",
        at=Path("/epics/20260101-abc"),
        workspace="/w",
        ai=False,
        flow=flow,
        task="hello",
        began="2026-01-01T00:00:00Z",
        ended="",
        agents=(),
        sessions=(),
        resumable=False,
        spent=None,
        backup=(),
        backed={},
        error="",
        spent_before=0.0,
        unread="",
        **said,
        chat=said.get("kind") == "chat",
    )


@pytest.mark.parametrize(
    ("ran", "ending", "flow"),
    [
        # A flow named chat is a flow, said as it went.
        (_ran("chat", kind="flow"), "done", "chat"),
        (_ran("ralph"), "running", "ralph"),
        (_ran("ralph"), "unfinished", "ralph"),
    ],
)
def test_an_epic_row_is_of_a_flow_and_says_how_it_went(
    ran: Any, ending: str, flow: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    import hmz.runtime.epic

    def ends(ran: Any, *, going: bool) -> str:
        del ran, going
        return ending

    monkeypatch.setattr(hmz.runtime.epic, "ending", ends)

    said = runs.row(ran, held=True)

    assert (said["kind"], said["flow"], said["how"]) == ("flow", flow, ending)
    # Somebody's folder, as every directory hmz did not make for it is.
    assert said["folderless"] is False
    # Where a chat is in its turn is its chat row's to say (`chat.list`), never an epic's.
    assert "turn" not in said


def test_an_epic_whose_records_cannot_all_be_listed_is_read_again_each_time(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import os

    import hmz.runtime.epic

    at = tmp_path / "20260101-abc"
    at.mkdir()
    (at / "epic.jsonl").write_text("{}\n")
    reads: list[Path] = []

    def read(epic: Path, *, strict: bool = False) -> Any:
        del strict
        reads.append(epic)
        return _ran("ralph")

    def hmz_of(workspace: str) -> Any:
        raise AssertionError(workspace)

    monkeypatch.setattr(hmz.runtime.epic, "read", read)
    epics = runs.Runs(hmz_of, lambda: [at])
    at.chmod(0o300)
    try:
        if os.access(at, os.R_OK):
            pytest.skip("this user lists any directory")
        epics.read(at)
        epics.read(at)
    finally:
        at.chmod(0o700)
    # What its records are cannot be told, so nothing read of it is kept for the next time.
    assert reads == [at, at]


def test_a_chat_an_earlier_hmz_kept_as_an_epic_is_no_epic_before_it_is_moved(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from pathlib import Path

    import hmz.runtime.epic

    old, flow = _ran("", kind="chat"), _ran("ralph")
    old.at, old.name = Path("/epics/-w/old"), "old"
    read = {old.at: old, flow.at: flow}

    def reads(at: Path, *, strict: bool = False) -> Any:
        del strict
        return read.get(at)

    monkeypatch.setattr(hmz.runtime.epic, "read", reads)

    def hmz_of(workspace: str) -> Any:
        raise AssertionError(workspace)

    epics = runs.Runs(hmz_of, lambda: list(read))
    assert epics.all() == [flow]
    assert epics.named(flow.name) is flow
    with pytest.raises(RpcError, match="There is no epic old") as refused:
        epics.named("old")
    assert refused.value.code == 404
    # Nor is an epic a chat, among the chats.
    chats = runs.Runs(hmz_of, lambda: list(read), "chat")
    assert chats.all() == [old]


def test_a_host_going_with_a_chat_holds_no_epic() -> None:
    old, named = _ran("", kind="chat"), _ran("", kind="flow")
    chatting = {
        "workspace": "/w",
        "kind": "chat",
        "flow": "",
        "epic": "",
        "chat": "20260101-abc",
        "task": "hello",
        "turn": "done",
        "slot": "chat:1",
    }

    # Neither an epic of its chat's name, nor one of no flow begun with its task.
    assert runs.held_by([named, old], [chatting]) == {}

    flowing = {"workspace": "/w", "kind": "flow", "flow": "", "task": "hello"}
    held = runs.held_by([named], [chatting, flowing | {"slot": "", "asking": ["1:q"]}])
    assert held == {named.at: {"slot": "", "asking": ["1:q"]}}


def test_a_list_leaves_out_every_ai_chan_epic_one_her_host_holds_and_one_marked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from pathlib import Path
    from types import SimpleNamespace

    import hmz.runtime.epic

    def ends(ran: Any, *, going: bool) -> str:
        del ran, going
        return "running"

    monkeypatch.setattr(hmz.runtime.epic, "ending", ends)

    def named(name: str, task: str) -> Any:
        ran = _ran("ai")
        ran.name, ran.at, ran.task = name, Path("/epics") / name, task
        return ran

    plain, hers, unnamed = named("a", "mine"), named("b", "hers"), named("c", "new")
    marked = named("d", "marked")
    marked.ai = True

    def every(workspace: str) -> list[Any]:
        del workspace
        return [marked, unnamed, hers, plain]

    def goes(ran: Any) -> bool:
        del ran
        return False

    kept = SimpleNamespace(all=every, going=goes, inventory=_listing(every))
    # Her newest conversation's host has named its epic, which no file has yet.
    going = [
        {"workspace": "/w", "epic": "c", "slot": "ai:1"},
        {"workspace": "/w", "epic": "a", "slot": ""},
    ]

    said = runs.listed(cast("Any", kept), going, hers={"b"})

    assert [one["name"] for one in said["runs"]] == ["a"]
    assert (said["total"], said["counts"]) == (1, {"running": 1})
    assert said["flows"] == ["ai"]


def test_a_list_holds_every_epic_and_finds_one_by_its_flow(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from pathlib import Path
    from types import SimpleNamespace

    import hmz.runtime.epic

    def ends(ran: Any, *, going: bool) -> str:
        del ran, going
        return "done"

    monkeypatch.setattr(hmz.runtime.epic, "ending", ends)

    def named(name: str, flow: str) -> Any:
        ran = _ran(flow)
        ran.name, ran.at = name, Path("/epics") / name
        return ran

    # A flow named `chat` is a flow as any other.
    chat, epic = named("a", "chat"), named("b", "ralph")

    def every(workspace: str) -> list[Any]:
        del workspace
        return [chat, epic]

    def goes(ran: Any) -> bool:
        del ran
        return False

    kept = cast(
        "Any", SimpleNamespace(all=every, going=goes, inventory=_listing(every))
    )

    said = runs.listed(kept, [])

    # No kind is asked for any more: every epic is listed, and counted.
    assert [(one["name"], one["kind"], one["flow"]) for one in said["runs"]] == [
        ("a", "flow", "chat"),
        ("b", "flow", "ralph"),
    ]
    assert (said["total"], said["counts"], said["flows"]) == (
        2,
        {"done": 2},
        ["chat", "ralph"],
    )
    only = runs.listed(kept, [], flow="chat")
    assert [one["name"] for one in only["runs"]] == ["a"]


def test_a_chat_is_named_as_one_where_there_is_none_of_a_name() -> None:
    def none() -> list[Any]:
        return []

    def hmz(workspace: str) -> Any:
        del workspace

    for kept, what in (
        (runs.Runs(hmz, none, "chat"), "chat"),
        (runs.Runs(hmz, none), "epic"),
    ):
        for name in ("20260101-abc", "", ".", "a/b"):
            with pytest.raises(RpcError) as refused:
                kept.named(name)
            assert (refused.value.code, refused.value.message) == (
                404,
                f"There is no {what} {name}.",
            )
        assert kept.all() == []


def test_an_epics_sessions_say_where_each_harness_ran(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from types import SimpleNamespace

    import hmz.runtime.epic

    def ends(ran: Any, *, going: bool) -> str:
        del ran, going
        return "done"

    monkeypatch.setattr(hmz.runtime.epic, "ending", ends)
    sessions = tuple(
        SimpleNamespace(
            agent="a",
            backend="claude",
            provider="",
            ident=f"s{at}",
            name="",
            at="",
            flow="",
            parent="",
            record="epic.jsonl",
            where="",
            harness=harness,
        )
        for at, harness in enumerate(("", "local", "env", "self", "ssh@box", "ssh:box"))
    )
    ran = _ran(
        "ralph",
        ref="",
        envs=(),
        used=(),
        params={},
        budget=None,
        picked_up=False,
        profile_flow="",
        profile_environment="",
    )
    ran.sessions = sessions

    said = runs.detail(ran, held=True, picks_up=False)

    # `self` is what an epic of before wrote for `env`; any other old spelling is kept.
    assert [one["harness"] for one in said["sessions"]] == [
        "",
        "local",
        "env",
        "env",
        "ssh@box",
        "ssh:box",
    ]


def test_a_start_named_for_another_daemon_is_not_known_here(tmp_path: Path) -> None:
    from hmz.daemon._internal import where

    here = where.daemon_id()
    other = "f" * where.DAEMON_DIGITS if here != "f" * where.DAEMON_DIGITS else "e" * 12

    named = f"{other}_abcdefgh"
    said = runs.attempt(str(tmp_path), named)

    # On another store or directory: this daemon cannot have seen it, never absent.
    assert said["state"] == "unknown"
    assert f"names another daemon ({other})" in said["why"]


def test_a_start_named_for_another_daemon_is_present_by_the_one_epic_that_says_it(
    tmp_path: Path,
) -> None:
    from hmz.daemon._internal import where
    from hmz.runtime.epic import JOURNAL, under

    here = where.daemon_id()
    other = "f" * where.DAEMON_DIGITS if here != "f" * where.DAEMON_DIGITS else "e" * 12
    named = f"{other}_abcdefgh"

    def made(epic: str, attempt: str) -> None:
        (under(tmp_path) / epic).mkdir(parents=True)
        began = {"event": "began", "attempt": attempt, "workspace": str(tmp_path)}
        (under(tmp_path) / epic / JOURNAL).write_text(json.dumps(began) + "\n")

    # Another start's epic says nothing of this one: a start is matched by its whole name.
    made("20260101T000000.000Z-aaaaaa", f"{named}x")
    assert runs.attempt(str(tmp_path), named)["state"] == "unknown"
    # The epic it made is kept where this daemon reads too, however that daemon was renamed
    # since -- by a restart of its machine, say.
    made("20260101T000001.000Z-bbbbbb", named)
    assert runs.attempt(str(tmp_path), named) == {
        "state": "present",
        "epic": "20260101T000001.000Z-bbbbbb",
        "why": "",
    }
    # Two that say it are not the one: not known.
    made("20260101T000002.000Z-cccccc", named)
    said = runs.attempt(str(tmp_path), named)
    assert said["state"] == "unknown"
    assert f"names another daemon ({other})" in said["why"]


def test_a_named_start_is_taken_only_by_a_host_writing_where_this_daemon_reads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import json
    from types import SimpleNamespace

    import hmz.daemon._internal.places as _hmz_places

    store = tmp_path / "data"
    store.mkdir()
    (tmp_path / "spelt").symlink_to(store)
    monkeypatch.setattr(_hmz_places, "data", lambda: store)
    record = tmp_path / "host.json"

    # A host of this process writes where this daemon reads.
    assert runs.elsewhere(SimpleNamespace(record=None)) == ""
    # A runner's record naming this store, however it is spelt.
    record.write_text(json.dumps({"data": str(tmp_path / "spelt")}))
    assert runs.elsewhere(SimpleNamespace(record=record)) == ""
    # One adopted from a daemon of another store, or saying nothing, may not take it.
    record.write_text(json.dumps({"data": str(tmp_path / "other")}))
    assert "another store" in runs.elsewhere(SimpleNamespace(record=record))
    record.write_text("not a record")
    assert "another store" in runs.elsewhere(SimpleNamespace(record=record))
    # One relative to the runner's own directory says nowhere this daemon can tell.
    record.write_text(json.dumps({"data": "data"}))
    monkeypatch.chdir(tmp_path)
    assert "another store" in runs.elsewhere(SimpleNamespace(record=record))
