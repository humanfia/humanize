"""`hmz.where`: the daemon's directory, and what is written down in it."""

from __future__ import annotations

import errno
import fcntl
import os
import re
import secrets
import shutil
import socket
import stat
import struct
import subprocess
import tempfile
import threading
from pathlib import Path
from typing import Any, cast

import pytest

import hmz.places
from hmz import where


def test_the_names_in_the_directory_are_distinct_files() -> None:
    names = {where.SOCKET, where.RECORD, where.LOG, where.LOCK, where.NAME}
    assert len(names) == 5
    assert all("/" not in one for one in names)


def test_at_is_a_private_directory_of_this_users() -> None:
    found = where.at()
    assert found.is_dir()
    assert found.stat().st_uid == os.getuid()
    assert stat.S_IMODE(found.stat().st_mode) & 0o077 == 0
    assert where.at() == found


def test_found_is_that_directory_and_makes_none() -> None:
    directory = where.at()
    assert where.found() == directory
    directory.rmdir()

    with pytest.raises(FileNotFoundError):
        where.found()

    assert not directory.exists()


def test_found_trusts_no_directory_somebody_else_could_write() -> None:
    where.at().chmod(0o777)
    with pytest.raises(PermissionError, match="only this user can write"):
        where.found()


def test_a_folderless_workspace_is_a_new_private_directory_of_the_state() -> None:
    made = [Path(where.nofolder()), Path(where.nofolder())]
    try:
        assert made[0] != made[1]
        for one in made:
            assert one.is_dir()
            assert one.parent == hmz.places.state().resolve() / "nofolder"
            assert stat.S_IMODE(one.stat().st_mode) == 0o700
            assert where.folderless(one)
    finally:
        for one in made:
            shutil.rmtree(one)


def test_only_a_directory_made_for_no_folder_is_folderless(tmp_path: Path) -> None:
    holding = hmz.places.state().resolve() / "nofolder"
    tmp = Path(tempfile.gettempdir()).resolve()

    assert where.folderless(str(holding / "tmpab12cd34"))
    # As 0.3 made one, in its machine directory, and 0.2 straight in the temporary directory.
    assert where.folderless(
        tmp / f"humanize-{os.getuid()}" / "nofolder" / "tmpab12cd34"
    )
    assert where.folderless(tmp / "hmz-ab12_d34")
    assert not where.folderless(tmp / "hmz-project")
    assert not where.folderless(tmp / "deeper" / "hmz-ab12_d34")
    assert not where.folderless(holding)
    assert not where.folderless(holding / "one" / "inside")
    assert not where.folderless(tmp_path)


def test_workspace_follows_every_link(tmp_path: Path) -> None:
    real = tmp_path / "real"
    real.mkdir()
    (tmp_path / "link").symlink_to(real)
    assert where.workspace(tmp_path / "link") == str(real.resolve())
    assert where.workspace(str(tmp_path / "real" / ".." / "real")) == str(
        real.resolve()
    )


def test_workspace_defaults_to_where_this_is_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    assert where.workspace() == str(tmp_path.resolve())
    assert where.workspace(None) == where.workspace("")


def test_reached_names_a_short_socket_by_its_whole_path() -> None:
    short = Path("short")
    with where.reached(short) as reaching:
        assert reaching == str(short / where.SOCKET)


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


def test_holds_takes_the_lock_once(tmp_path: Path) -> None:
    held = where.holds(tmp_path)
    try:
        assert (tmp_path / where.LOCK).exists()
        with pytest.raises(BlockingIOError):
            where.holds(tmp_path)
    finally:
        os.close(held)
    os.close(where.holds(tmp_path))


def test_holds_raises_where_the_file_cannot_be_made(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        where.holds(tmp_path / "missing")


def test_a_runner_coming_up_waits_out_a_look_at_its_lock_and_never_another_runner(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    record = tmp_path / "host.json"
    looking = os.open(f"{record}.lock", os.O_RDWR | os.O_CREAT, 0o600)
    fcntl.flock(looking, fcntl.LOCK_SH)
    # A look at whether a runner runs lets go in a moment: the runner coming up holds it then.
    threading.Timer(0.05, os.close, (looking,)).start()
    held = where.holding(record)
    try:
        assert held is not None
        assert where.running(record)
        # Another runner holding it is not waited out.
        monkeypatch.setattr(where, "LOOKED_AT", 0.05)
        assert where.holding(record) is None
    finally:
        if held is not None:
            os.close(held)


def test_wrote_then_held_reads_back_the_record(tmp_path: Path) -> None:
    said = {"pid": os.getpid(), "started": "2026-01-01T00:00:00Z", "protocol": 2}
    where.wrote(tmp_path, said)
    assert where.held(tmp_path) == said
    assert stat.S_IMODE((tmp_path / where.RECORD).stat().st_mode) == 0o600
    assert [one.name for one in tmp_path.iterdir()] == [where.RECORD]


def test_wrote_replaces_the_record_whole(tmp_path: Path) -> None:
    where.wrote(tmp_path, {"pid": os.getpid(), "n": 1})
    where.wrote(tmp_path, {"pid": os.getpid(), "n": 2})
    assert where.held(tmp_path)["n"] == 2


def test_wrote_leaves_nothing_behind_when_it_fails(tmp_path: Path) -> None:
    with pytest.raises(TypeError):
        where.wrote(tmp_path, {"pid": object()})
    assert list(tmp_path.iterdir()) == []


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


@pytest.mark.parametrize("said", ["", None, "chat:0a1b", f"chat:{'f' * 32}", "exec:9"])
def test_a_slot_is_the_workspaces_own_a_chats_or_an_execs(said: str | None) -> None:
    assert where.slot(said) == (said or "")


@pytest.mark.parametrize("said", ["chat:", "chat:XYZ", "flow", 3, f"chat:{'f' * 33}"])
def test_anything_else_is_no_slot(said: object) -> None:
    with pytest.raises(ValueError, match="is not a slot"):
        where.slot(said)


def test_each_new_chat_has_a_slot_of_its_own() -> None:
    made = {where.chat() for _ in range(50)}
    assert len(made) == 50
    assert all(where.slot(one) == one for one in made)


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


def test_the_unit_is_in_the_user_directory_of_a_systemd_configuration(
    tmp_path: Path,
) -> None:
    assert where.unit_path(tmp_path) == tmp_path / "systemd/user/hmz-daemon.service"
    assert where.unit_path(tmp_path).name == where.UNIT


def _manager(monkeypatch: pytest.MonkeyPatch, shows: str | None) -> list[list[str]]:
    """`systemctl --user show-environment` answering `shows`, or failing where it is None."""
    asked: list[list[str]] = []

    def run(step: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        asked.append(step)
        if shows is None:
            return subprocess.CompletedProcess(step, 1, "", "Failed to connect\n")
        return subprocess.CompletedProcess(step, 0, shows, "")

    monkeypatch.setattr(subprocess, "run", run)
    return asked


def test_configured_is_the_xdg_config_home_the_user_s_manager_has(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The shell's own is not where systemd looks.
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "shell"))
    asked = _manager(
        monkeypatch, f"HOME={tmp_path}\nXDG_CONFIG_HOME={tmp_path / 'cfg'}\n"
    )

    assert where.configured() == tmp_path / "cfg"
    assert asked == [["systemctl", "--user", "show-environment"]]


@pytest.mark.parametrize(
    "shows",
    [None, "LANG=C.UTF-8\n", "XDG_CONFIG_HOME=cfg\n"],
    ids=["unasked", "unset", "relative"],
)
def test_configured_is_dot_config_where_the_manager_has_no_absolute_xdg_config_home(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, shows: str | None
) -> None:
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "shell"))
    _manager(monkeypatch, shows)

    assert where.configured() == tmp_path / ".config"


def test_configured_is_dot_config_where_there_is_no_systemctl(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def missing(step: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        raise FileNotFoundError(step[0])

    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr(subprocess, "run", missing)

    assert where.configured() == tmp_path / ".config"


def test_a_daemon_is_named_by_its_store_and_directory_and_a_start_by_its_daemon(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    named = where.daemon_id()
    assert named == where.daemon_id()
    assert len(named) == where.DAEMON_DIGITS
    # Another store, or another directory, is another daemon.
    with monkeypatch.context() as another:
        another.setattr(hmz.places, "data", lambda: tmp_path / "other")
        assert where.daemon_id() != named
    (tmp_path / "elsewhere").mkdir()
    with monkeypatch.context() as another:
        another.setattr(where, "at", lambda: tmp_path / "elsewhere")
        assert where.daemon_id() != named
    # So is one on another machine that mounts the same home and keeps its directory at the same
    # path: that machine's directory is another one, which names itself.
    with monkeypatch.context() as another:
        another.setattr(where, "at", lambda: tmp_path)
        here = where.daemon_id()
        (tmp_path / where.NAME).write_text("another machine's\n")
        assert where.daemon_id() != here

    assert where.named_for(f"{named}_abcdefgh") == named
    assert where.named_for("abcdefgh") == ""
    assert where.named_for("0123456789AB_abcdefgh") == ""


def test_a_daemon_directory_is_named_once_and_by_whichever_process_names_it_first(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(where, "at", lambda: tmp_path)
    makes = secrets.token_hex

    def meanwhile(size: int | None = None) -> str:
        if size == 16:
            # Another process names the directory first, while this one makes its name.
            (tmp_path / where.NAME).write_text("first\n")
        return makes(size)

    with monkeypatch.context() as racing:
        racing.setattr(secrets, "token_hex", meanwhile)
        named = where.daemon_id()

    assert (tmp_path / where.NAME).read_text() == "first\n"
    assert where.daemon_id() == named
    # Nothing is left beside it.
    assert [one.name for one in tmp_path.iterdir()] == [where.NAME]


def test_a_daemon_directory_names_itself_for_this_user_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(where, "at", lambda: tmp_path)

    assert where.daemon_id() == where.daemon_id()
    assert [one.name for one in tmp_path.iterdir()] == [where.NAME]
    assert stat.S_IMODE((tmp_path / where.NAME).stat().st_mode) == 0o600
