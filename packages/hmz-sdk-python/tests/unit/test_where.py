"""What a client reads of a daemon's directory, and whose socket it takes there."""

from __future__ import annotations

import errno
import os
import re
import socket
import struct
from pathlib import Path
from typing import cast

import pytest

from hmz.sdk._internal import where
from hmz.sdk._internal.reach import unix


def test_reached_stands_in_a_long_directory_and_goes_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    deep = tmp_path / ("d" * 60) / ("e" * 60)
    deep.mkdir(parents=True)
    with where.reached(deep) as reaching:
        assert reaching == where.SOCKET
        assert Path.cwd() == deep.resolve()
    assert Path.cwd() == tmp_path.resolve()


def test_reached_goes_back_even_when_the_block_raises(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    deep = tmp_path / ("d" * 120)
    deep.mkdir()
    with pytest.raises(RuntimeError), where.reached(deep):
        raise RuntimeError
    assert Path.cwd() == tmp_path.resolve()


def test_reached_writes_down_a_directory_it_could_not_go_back_to(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    gone = tmp_path / "gone"
    gone.mkdir()
    monkeypatch.chdir(gone)
    deep = tmp_path / ("d" * 120)
    deep.mkdir()
    with where.reached(deep):
        gone.rmdir()
    assert "could not go back" in (deep / where.LOG).read_text()


@pytest.mark.parametrize(
    "written",
    [
        None,
        "not json",
        "[1, 2]",
        '{"started": "x"}',
        '{"pid": "1"}',
        '{"pid": 0}',
        '{"pid": -5}',
    ],
)
def test_held_is_nothing_for_a_record_naming_no_live_process(
    tmp_path: Path, written: str | None
) -> None:
    if written is not None:
        (tmp_path / where.RECORD).write_text(written)
    assert where.held(tmp_path) == {}


def test_held_is_nothing_for_a_record_that_cannot_be_decoded(tmp_path: Path) -> None:
    (tmp_path / where.RECORD).write_bytes(b"\xff\xfe")
    assert where.held(tmp_path) == {}


def test_now_is_utc_to_the_second() -> None:
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", where.now())


@pytest.mark.parametrize(("pid", "expected"), [(0, False), (-1, False)])
def test_alive_is_false_for_no_process(pid: int, expected: bool) -> None:
    assert where.alive(pid) is expected


def test_alive_is_true_for_this_process() -> None:
    assert where.alive(os.getpid()) is True


@pytest.mark.parametrize(
    ("errno_", "expected"),
    [(errno.EPERM, True), (errno.ESRCH, False)],
    ids=["EPERM", "ESRCH"],
)
def test_alive_counts_a_process_somebody_else_owns(
    monkeypatch: pytest.MonkeyPatch, errno_: int, expected: bool
) -> None:
    def refuses(pid: int, signal: int) -> None:
        raise OSError(errno_, os.strerror(errno_))

    monkeypatch.setattr(os, "kill", refuses)
    assert where.alive(12345) is expected


class _Answers:
    """A connected socket's stand-in, answering `getsockopt` with what the system would."""

    def __init__(self, said: bytes) -> None:
        self._said = said

    def getsockopt(self, level: int, name: int, size: int) -> bytes:
        return self._said


@pytest.mark.parametrize(
    ("platform", "said", "uid"),
    [
        ("linux", struct.pack("=iII", 4321, 3_000_000_000, 5), 3_000_000_000),
        ("darwin", struct.pack("=II", 0, 3_000_000_000) + bytes(68), 3_000_000_000),
        ("darwin", struct.pack("=II", 1, 501) + bytes(68), None),
        ("darwin", struct.pack("=II", 0, 501), None),
    ],
    ids=["linux", "mac", "mac-another-version", "mac-cut-short"],
)
def test_peer_is_the_user_id_the_system_says_whole_or_none(
    monkeypatch: pytest.MonkeyPatch, platform: str, said: bytes, uid: int | None
) -> None:
    # A user id of 2**31 or more is the user it says, not a negative number no user is. The
    # system is told by the credentials its sockets offer, `SO_PEERCRED` on Linux alone.
    if platform == "linux":
        known = getattr(socket, "SO_PEERCRED", 17)
        monkeypatch.setattr(socket, "SO_PEERCRED", known, raising=False)
    else:
        monkeypatch.delattr(socket, "SO_PEERCRED", raising=False)
    assert where.peer(cast("socket.socket", _Answers(said))) == uid


@pytest.mark.parametrize("who", [None, os.getuid() + 1], ids=["nobody", "another"])
def test_a_socket_of_another_user_or_of_none_known_is_closed_and_refused(
    monkeypatch: pytest.MonkeyPatch, who: int | None
) -> None:
    monkeypatch.setattr(where, "peer", lambda _: who)
    ours, theirs = socket.socketpair()
    with theirs:
        with pytest.raises(where.NotOurs, match="is another user's"):
            where.mine(ours, "/run/hmz/daemon.sock")
        assert ours.fileno() == -1
        # Closed with nothing written to it.
        assert theirs.recv(1) == b""
    ours, theirs = socket.socketpair()
    with theirs:
        assert not unix.admits(ours)
        assert ours.fileno() == -1
        assert theirs.recv(1) == b""


def test_a_socket_of_this_user_is_taken() -> None:
    ours, theirs = socket.socketpair()
    with ours, theirs:
        assert where.mine(ours, "it") is ours
        assert unix.admits(ours)
        assert ours.fileno() != -1
