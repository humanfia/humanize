"""What a client reads of this machine's daemon: its record, its process, its socket."""

from __future__ import annotations

import errno
import os
import socket
import struct
from pathlib import Path
from typing import cast

import pytest

from hmz.sdk._internal import where


@pytest.mark.parametrize(
    "written",
    [
        None,
        b"\xff\xfe",
        b"not json",
        b"[1, 2]",
        b'{"started": "x"}',
        b'{"pid": "1"}',
        b'{"pid": 0}',
        b'{"pid": -1}',
    ],
)
def test_a_record_that_names_no_process_is_of_no_daemon(
    tmp_path: Path, written: bytes | None
) -> None:
    if written is not None:
        (tmp_path / where.RECORD).write_bytes(written)
    assert where.held(tmp_path) == {}


def test_a_record_of_a_process_there_is_is_read(tmp_path: Path) -> None:
    (tmp_path / where.RECORD).write_text(f'{{"pid": {os.getpid()}, "started": "x"}}')
    assert where.held(tmp_path) == {"pid": os.getpid(), "started": "x"}


@pytest.mark.parametrize(
    ("refusal", "there"), [(errno.EPERM, True), (errno.ESRCH, False)]
)
def test_a_process_of_another_user_counts_as_running(
    monkeypatch: pytest.MonkeyPatch, refusal: int, there: bool
) -> None:
    def refuses(pid: int, signal: int) -> None:
        raise OSError(refusal, os.strerror(refusal))

    monkeypatch.setattr(os, "kill", refuses)
    assert where.alive(12345) is there


@pytest.mark.parametrize("pid", [0, -1])
def test_a_process_group_is_no_process(pid: int) -> None:
    assert not where.alive(pid)


def _deep(tmp_path: Path) -> Path:
    deep = tmp_path / ("d" * 60) / ("e" * 60)
    deep.mkdir(parents=True)
    return deep


def test_a_socket_of_a_long_path_is_reached_from_its_directory_and_that_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    deep = _deep(tmp_path)
    with where.reached(deep) as reaching:
        assert reaching == where.SOCKET
        assert Path.cwd() == deep.resolve()
    assert Path.cwd() == tmp_path.resolve()
    with pytest.raises(RuntimeError), where.reached(deep):
        raise RuntimeError
    assert Path.cwd() == tmp_path.resolve()


def test_a_directory_that_cannot_be_gone_back_to_is_written_down(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    gone = tmp_path / "gone"
    gone.mkdir()
    monkeypatch.chdir(gone)
    deep = _deep(tmp_path)
    with where.reached(deep):
        gone.rmdir()
    said = (deep / where.LOG).read_text()
    assert f"could not go back to {gone}" in said


class _Answers:
    """A connected socket's stand-in, answering `getsockopt` with what the system would."""

    def __init__(self, said: bytes) -> None:
        self.said = said
        self.closed = False

    def getsockopt(self, level: int, name: int, size: int) -> bytes:
        return self.said

    def close(self) -> None:
        self.closed = True


@pytest.mark.parametrize(
    ("system", "said", "uid"),
    [
        ("linux", struct.pack("=iII", 4321, 3_000_000_000, 5), 3_000_000_000),
        ("linux", struct.pack("=i", 4321), None),
        ("mac", struct.pack("=II", 0, 3_000_000_000) + bytes(68), 3_000_000_000),
        ("mac", struct.pack("=II", 1, 501) + bytes(68), None),
        ("mac", struct.pack("=II", 0, 501), None),
    ],
    ids=["linux", "linux-cut-short", "mac", "mac-another-version", "mac-cut-short"],
)
def test_who_listens_is_read_whole_and_one_not_known_is_not_ours(
    monkeypatch: pytest.MonkeyPatch, system: str, said: bytes, uid: int | None
) -> None:
    if system == "linux":
        known = getattr(socket, "SO_PEERCRED", 17)
        monkeypatch.setattr(socket, "SO_PEERCRED", known, raising=False)
    else:
        monkeypatch.delattr(socket, "SO_PEERCRED", raising=False)
    answers = _Answers(said)
    one = cast("socket.socket", answers)
    assert where.peer(one) == uid
    monkeypatch.setattr(os, "getuid", lambda: 3_000_000_000)
    if uid is not None:
        assert where.mine(one, "it") is one
        assert not answers.closed
        monkeypatch.setattr(os, "getuid", lambda: 501)
    with pytest.raises(where.NotOurs, match="it is another user's"):
        where.mine(one, "it")
    assert answers.closed


def test_each_new_host_has_a_slot_of_its_own() -> None:
    for kind in ("chat", "exec"):
        made = {where.chat(kind) for _ in range(50)}
        assert len(made) == 50
        assert all(where.slot(one) == one for one in made)
        assert all(one.startswith(f"{kind}:") for one in made)
