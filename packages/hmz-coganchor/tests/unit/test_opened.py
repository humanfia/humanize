"""An anchor the controller holds open, as Python reaches it."""

from __future__ import annotations

import errno
import signal
from typing import Any

import pytest

from hmz.coganchor import AnchorConfig
from hmz.coganchor._internal.rpc.errors import Code, RpcError
from hmz.coganchor.controller import CHUNK
from hmz.coganchor.opened import Opened, TargetError
from tests.support.coganchor.doubles_controller import Far, controlled, refused


@pytest.fixture
def far(monkeypatch: pytest.MonkeyPatch) -> Far:
    held = controlled(monkeypatch)
    held.dirs |= {"/w", "/w/sub"}
    return held


@pytest.fixture
def opened(far: Far) -> Opened:
    return Opened.open("ssh://box", [("/w", "/w")], "tok")


# ---------------------------------------------------------------------------- opening


def test_an_anchor_is_opened_on_the_target_with_what_it_exports(
    far: Far, opened: Opened
) -> None:
    assert far.opened == [("ssh://box", [{"virtual": "/w", "real": "/w"}], "tok")]
    assert opened.check()["platform"] == "linux"


def test_closing_closes_the_anchor_and_the_session_once(
    far: Far, opened: Opened
) -> None:
    with opened:
        pass
    opened.close()

    assert far.closed == [opened.anchor]
    assert far.sessions == 1
    with pytest.raises(ConnectionError, match="closed"):
        opened.stat("/w")


def test_an_anchor_the_target_refused_lets_go_of_the_session(far: Far) -> None:
    far.refuses = RpcError(Code.UPSTREAM, "ssh: Could not resolve hostname box")

    with pytest.raises(ConnectionError, match="Could not resolve"):
        Opened.open("ssh://box", [("/", "/")])
    assert far.sessions == 1


def test_a_workspace_is_exported_as_the_settings_place_it(far: Far) -> None:
    opened, workspace = Opened.at(
        AnchorConfig(target="ssh://box", workspace="/w", remote_path="/real")
    )

    assert workspace == "/w"
    assert far.opened == [("ssh://box", [{"virtual": "/w", "real": "/real"}], None)]
    opened.close()


# ------------------------------------------------------------------------------ files


def test_what_the_target_refused_is_raised_with_its_errno(opened: Opened) -> None:
    with pytest.raises(TargetError) as gone:
        opened.stat("/w/missing")

    assert gone.value.errno == errno.ENOENT
    assert gone.value.filename == "/w/missing"


def test_a_target_gone_is_the_road_not_the_path(far: Far, opened: Opened) -> None:
    far.failing["fs.stat"] = RpcError(Code.UNAVAILABLE, "the target went away")

    with pytest.raises(ConnectionError, match="went away"):
        opened.stat("/w")


def test_any_other_failure_is_about_what_was_asked(far: Far, opened: Opened) -> None:
    far.failing["fs.stat"] = RpcError(Code.INTERNAL_ERROR, "it took too long")

    with pytest.raises(TargetError, match="too long") as failed:
        opened.stat("/w")

    assert failed.value.errno == errno.EIO


def test_a_directory_is_listed_entry_by_entry(far: Far, opened: Opened) -> None:
    far.files["/w/a"] = b"x"

    assert [one["name"] for one in opened.listdir("/w")] == ["a", "sub"]


def test_a_file_larger_than_one_read_is_read_whole(far: Far, opened: Opened) -> None:
    far.files["/w/big"] = bytes(range(256)) * (CHUNK // 128 + 3)

    assert opened.read("/w/big") == far.files["/w/big"]


def test_an_empty_file_is_read_as_nothing(far: Far, opened: Opened) -> None:
    far.files["/w/empty"] = b""

    assert opened.read("/w/empty") == b""


def test_a_file_is_written_a_chunk_at_a_time_and_landed_whole(
    far: Far, opened: Opened
) -> None:
    data = b"z" * (CHUNK + 5)

    opened.write("/w/new/out", data, 0o600)

    assert far.files == {"/w/new/out": data}
    assert far.modes == {"/w/new/out": 0o600}
    writes = [said for method, said in far.calls if method == "fs.write"]
    assert [(one["offset"], one["eof"]) for one in writes] == [
        (0, False),
        (CHUNK, True),
    ]


def test_a_file_written_again_keeps_the_permissions_it_had(
    far: Far, opened: Opened
) -> None:
    far.files["/w/run"] = b"old"
    far.modes["/w/run"] = 0o755

    opened.write("/w/run", b"new")

    assert far.files == {"/w/run": b"new"}
    assert far.modes == {"/w/run": 0o755}
    assert "mode" not in next(said for m, said in far.calls if m == "fs.write")


def test_a_write_the_target_refused_is_its_error(far: Far, opened: Opened) -> None:
    far.failing["fs.write"] = refused(errno.ENOSPC, "/w/out")

    with pytest.raises(TargetError) as full:
        opened.write("/w/out", b"x")

    assert (full.value.errno, full.value.filename) == (errno.ENOSPC, "/w/out")
    assert far.files == {}


def test_directories_are_made_files_moved_and_taken_away(
    far: Far, opened: Opened
) -> None:
    far.files["/w/a"] = b"1"

    opened.mkdir("/w/d", parents=False)
    opened.rename("/w/a", "/w/b")
    opened.unlink("/w/b")

    assert far.made == [("/w/d", False)]
    assert far.files == {}


# --------------------------------------------------------------------------- commands


def _heard() -> tuple[
    list[tuple[int, bytes]],
    list[tuple[dict[str, Any] | None, OSError | None]],
    Any,
    Any,
]:
    wrote: list[tuple[int, bytes]] = []
    ended: list[tuple[dict[str, Any] | None, OSError | None]] = []

    def writing(stream: int, data: bytes) -> None:
        wrote.append((stream, data))

    def ending(payload: dict[str, Any] | None, why: OSError | None) -> None:
        ended.append((payload, why))

    return wrote, ended, writing, ending


def test_a_command_is_heard_writing_and_ending(far: Far, opened: Opened) -> None:
    far.answer = lambda argv, cwd: ([(1, b"out"), (2, b"err")], {"exit_code": 3})
    wrote, ended, writing, ending = _heard()

    running = opened.start(["make"], "/w", {"A": "1"}, writing, ending)

    assert wrote == [(1, b"out"), (2, b"err")]
    assert ended == [({"exit_code": 3}, None)]
    (started,) = far.execs
    assert (started.argv, started.cwd, started.env, started.tty) == (
        ["make"],
        "/w",
        {"A": "1"},
        False,
    )
    assert running.exec == "x1"
    assert started.sandbox is None


def test_a_command_on_a_terminal_is_typed_to_sized_held_and_signalled(
    far: Far, opened: Opened
) -> None:
    far.answer = lambda argv, cwd: None
    _, ended, writing, ending = _heard()

    running = opened.start(
        ["sh"], "/w", {}, writing, ending, tty=True, winsize=(24, 80)
    )
    running.send_stdin(b"ls\r")
    running.resize(30, 100)
    running.hold(held=True)
    running.signal(signal.SIGKILL)
    running.close_stdin()

    (started,) = far.execs
    assert started.winsize == [24, 80]
    assert started.stdin == [b"ls\r"]
    assert started.sizes == [(30, 100)]
    assert started.holds == [True]
    assert started.signals == [signal.SIGKILL]
    assert started.eof
    assert ended == []


def test_a_command_that_could_not_start_is_heard_ending_so(
    far: Far, opened: Opened
) -> None:
    far.answer = lambda argv, cwd: refused(errno.ENOENT, "nope")
    _, ended, writing, ending = _heard()

    running = opened.start(["nope"], "/w", {}, writing, ending)
    running.signal(signal.SIGKILL)

    ((payload, why),) = ended
    assert payload is None
    assert isinstance(why, TargetError)
    assert why.errno == errno.ENOENT
    assert running.exec is None


def test_a_session_that_ended_first_is_a_connection_gone(
    far: Far, opened: Opened
) -> None:
    far.answer = lambda argv, cwd: None
    _, ended, writing, ending = _heard()
    opened.start(["sleep"], "/w", {}, writing, ending)
    (started,) = far.execs

    started.peer.close()

    ((payload, why),) = ended
    assert payload is None
    assert isinstance(why, ConnectionError)
