"""`hmz.sdk.frontend`: what Humanize's own clients take from the SDK beside `hmz.sdk`."""

from __future__ import annotations

import contextlib
import fcntl
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import tomllib
from pathlib import Path
from typing import TYPE_CHECKING, Any
from unittest import mock

import pytest

import hmz.sdk._internal.reach as _hmz_reach
import hmz.sdk._internal.reach.local as _hmz_reach_local
from hmz.sdk import Remotes, Route, frontend
from hmz.sdk._internal import settings, where
from hmz.sdk._internal.reach import connector as _connector
from hmz.sdk._internal.reach import daemon as _daemon
from hmz.sdk._internal.reach.link import Link

if TYPE_CHECKING:
    from collections.abc import Callable, Generator

_SECRET = "abcd-efgh-ijkl-mnop-qrst-uvwx-yz23-4567"


@pytest.fixture(autouse=True)
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A user of nothing yet, whose every directory is under one."""
    monkeypatch.setenv("HOME", str(tmp_path))
    for name in ("CONFIG", "DATA", "STATE", "CACHE"):
        monkeypatch.setenv(f"XDG_{name}_HOME", str(tmp_path / name.lower()))
    (tmp_path / "run").mkdir(mode=0o700)
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path / "run"))
    return tmp_path


def test_every_name_it_offers_is_there_and_no_other() -> None:
    """REQ-SDK-001: each name of its `__all__`, and an error for any other."""
    for name in frontend.__all__:
        assert getattr(frontend, name) is not None
    for name in ("Controller", "Directories", "Pipe", "Refused", "nothing"):
        with pytest.raises(AttributeError, match=f"no attribute {name!r}"):
            getattr(frontend, name)


def test_importing_it_costs_no_layer_under_it() -> None:
    script = """
import sys
import hmz.sdk.frontend
print([one for one in sys.modules if one.startswith("hmz.sdk.") and "frontend" not in one])
"""
    ran = subprocess.run(
        [sys.executable, "-c", script], capture_output=True, text=True, check=True
    )
    assert ran.stdout.strip() == "[]"


def test_a_name_that_says_more_here_is_what_its_layer_calls_otherwise() -> None:
    assert frontend.effort_written("") == frontend.AUTO
    assert frontend.effort_written("high") == "high"
    assert frontend.variables("# mine\n\nA=1\nB=two words") == {
        "A": "1",
        "B": "two words",
    }
    runs = frontend.runs_read("claude@work/opus:high")
    assert runs == frontend.Runs("claude/opus:high", "work")
    assert runs is not None
    assert frontend.runs_written(runs) == "claude@work/opus:high"
    assert frontend.nous_spec("claude", "opus", "work", "high") == (
        "claude@work/opus:high"
    )
    assert frontend.flow_split(frontend.flow_called("mine", "x")) == ("mine", "x")
    asks = frontend.Asked(env="KEY", about="A key", secret=True, fixed="")
    way = frontend.Way(name="env", about="", terminal=False, asks=(asks,))
    assert frontend.unanswered(way, {}) == ["KEY"]
    assert frontend.unanswered(way, {"KEY": "1"}) == []


def test_the_directories_are_said_and_none_is_made(home: Path) -> None:
    assert frontend.directories() == (
        home / "config/hmz",
        home / "data/hmz",
        home / "state/hmz",
        home / "cache/hmz",
        home / "run/hmz",
    )
    assert frontend.directories().machine == home / "run/hmz"
    assert sorted(one.name for one in home.iterdir()) == ["run"]
    assert not (home / "run/hmz").exists()

    assert frontend.machine() == home / "run/hmz"
    assert frontend.private_directory(home / "run/hmz")
    (home / "run/hmz").chmod(0o777)
    assert not frontend.private_directory(home / "run/hmz")
    with pytest.raises(PermissionError):
        frontend.machine()


def test_a_daemon_that_never_ran_is_looked_at_and_not_started(home: Path) -> None:
    said = frontend.controller()

    assert (said.running, said.pid, said.started, said.protocol) == (False, 0, "", "")
    assert said.socket == home / "run/hmz" / where.SOCKET
    assert not (home / "run/hmz").exists()

    # Asked why it cannot be connected to, it says so.
    with pytest.raises(FileNotFoundError):
        frontend.knock()


@contextlib.contextmanager
def _listening(at: Path) -> Generator[socket.socket]:
    """A daemon that has written itself down in `at` and listens there."""
    (at / where.RECORD).write_text(
        json.dumps({"pid": os.getpid(), "started": "2026-01-01", "protocol": "7"})
    )
    with socket.socket(socket.AF_UNIX) as one:
        with where.reached(at) as reaching:
            one.bind(reaching)
        one.listen()
        yield one


def test_a_daemon_that_runs_is_said_as_it_wrote_itself_down() -> None:
    at = frontend.machine()
    with _listening(at):
        said = frontend.controller()
        assert said.running
        assert (said.pid, said.started, said.protocol) == (
            os.getpid(),
            "2026-01-01",
            "7",
        )
        frontend.knock()
        # What another user could have put there says nothing of this one's daemon.
        at.chmod(0o777)
        for dial in (True, False):
            said = frontend.controller(dial=dial)
            assert (said.running, said.pid) == (False, 0)
        with pytest.raises(PermissionError):
            frontend.knock()
        at.chmod(0o700)
    # Written down and not listening: it is on its way up, or down.
    said = frontend.controller()
    assert (said.running, said.pid) == (False, os.getpid())
    with pytest.raises(ConnectionRefusedError):
        frontend.knock()
    # Its process is there all the same, which is what it is asked of undialled.
    said = frontend.controller(dial=False)
    assert (said.running, said.pid, said.started) == (True, os.getpid(), "2026-01-01")
    (at / where.RECORD).unlink()
    assert not frontend.controller(dial=False).running


def test_looking_at_a_daemon_undialled_connects_to_nothing() -> None:
    at = frontend.machine()
    with _listening(at) as listening:
        assert frontend.controller(dial=False).running
        listening.setblocking(False)
        with pytest.raises(BlockingIOError):
            listening.accept()
        assert frontend.controller().running
        listening.accept()[0].close()


def test_the_programs_of_this_release(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(_daemon, "version", lambda: "1.2.3-beta.1")
    assert frontend.release() == "1.2.3-beta.1"
    assert frontend.programs() == home / "data/hmz/programs/1.2.3-beta.1"
    monkeypatch.setattr(_daemon, "version", lambda: "0.0.0")
    assert frontend.release() == ""

    monkeypatch.setattr(_daemon, "found", lambda: home / "hmz-daemon")
    monkeypatch.setattr(_connector, "found", lambda: None)
    assert frontend.daemon() == home / "hmz-daemon"
    assert frontend.connector() is None
    # What is said where there is none of either.
    assert "hmz-daemon" in frontend.daemon_hint()
    assert "hmz-connector" in frontend.CONNECTOR_HINT


def test_where_the_login_service_is_written_down(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    unit = "systemd/user/hmz-daemon.service"
    monkeypatch.setattr(sys, "platform", "linux")
    assert frontend.service_unit() == home / "config" / unit
    monkeypatch.setenv("XDG_CONFIG_HOME", "relative")
    assert frontend.service_unit() == home / ".config" / unit
    monkeypatch.delenv("XDG_CONFIG_HOME")
    assert frontend.service_unit() == home / ".config" / unit
    # As its manager has it, where whoever asks knows that.
    assert frontend.service_unit(home / "its") == home / "its" / unit
    monkeypatch.setattr(sys, "platform", "darwin")
    assert frontend.service_unit() == frontend.service_unit(home / "its")
    assert frontend.service_unit() == (
        home / "Library/LaunchAgents/ai.humanfia.hmz.daemon.plist"
    )
    monkeypatch.setattr(sys, "platform", "win32")
    assert frontend.service_unit() is None


def test_one_change_of_the_settings_keeps_the_rest(home: Path) -> None:
    assert frontend.read_settings() == {}
    at = frontend.settings_file()
    assert at == home / "config/hmz/settings.toml"
    at.parent.mkdir(parents=True)
    at.write_text('# mine\ntheme = "dark"\nold = 1\n')

    def change(held: dict[str, Any]) -> None:
        held["old"] = None
        held["new"] = [1, 2]

    held = frontend.change_settings(change)

    assert "old" not in held
    assert (held["theme"], held["new"]) == ("dark", [1, 2])
    assert frontend.read_settings() == held
    assert "# mine" in at.read_text()

    at.write_text("theme = ")
    assert frontend.read_settings() is None
    with pytest.raises(OSError, match="cannot be read"):
        frontend.change_settings(change)


def test_the_settings_are_not_changed_beside_another_writer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """What is not to be done alone goes ahead once it has waited; this says it could not."""
    at = frontend.settings_file()
    at.parent.mkdir(parents=True)
    monkeypatch.setattr(settings, "_PATIENCE", 0.05)
    with at.with_name(f".{at.name}.lock").open("w") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        with pytest.raises(OSError, match="could not be locked"):
            frontend.change_settings(lambda said: said.update(theme="dark"))
        assert not at.exists()
        said = frontend.change_settings(
            lambda said: said.update(theme="dark"), alone=False
        )
    assert said == frontend.read_settings()
    assert said["theme"] == "dark"


def test_the_lock_of_a_settings_file_says_whether_it_is_had(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Had, held by another, or none to be had: only the second is somebody else's write."""
    monkeypatch.setattr(settings, "_PATIENCE", 0.05)
    at = tmp_path / "settings.toml"
    with frontend.settings_locked(at) as first:
        assert first is True
        with frontend.settings_locked(at) as second:
            assert second is False
    # Not to be opened as a file is, whoever asks: a link that leads to itself.
    lock = at.with_name(f".{at.name}.lock")
    lock.unlink(missing_ok=True)
    lock.symlink_to(lock)
    with frontend.settings_locked(at) as none:
        assert none is None


def test_a_settings_file_of_an_earlier_release_is_read_as_this_one_writes_it() -> None:
    said = tomllib.loads(frontend.settings_from_yaml("theme: dark\nlisten: [p2p]\n"))
    assert (said["theme"], said["listen"]) == ("dark", ["p2p"])


def test_a_file_is_written_whole_with_the_mode_asked_for(tmp_path: Path) -> None:
    at = tmp_path / "one"
    frontend.write_whole(at, "said")
    assert at.read_text() == "said"
    frontend.write_whole(at, "more", mode=0o644)
    assert (at.read_text(), at.stat().st_mode & 0o777) == ("more", 0o644)
    assert [one.name for one in tmp_path.iterdir() if one.name.startswith(".")] == []


def test_what_a_daemon_can_listen_on_is_told_from_what_it_cannot() -> None:
    frontend.listener("p2p")
    with pytest.raises(ValueError, match="nonsense"):
        frontend.listener("nonsense")


def test_the_settings_are_not_changed_where_no_lock_is_to_be_had() -> None:
    """A lock nobody can open is one not had, as one another program holds is."""
    at = frontend.settings_file()
    at.parent.mkdir(parents=True)
    # Not to be opened as a file is, whoever asks: a link that leads to itself.
    lock = at.with_name(f".{at.name}.lock")
    lock.symlink_to(lock)
    with pytest.raises(OSError, match="could not be locked"):
        frontend.change_settings(lambda said: said.update(theme="dark"))
    assert not at.exists()
    frontend.change_settings(lambda said: said.update(theme="dark"), alone=False)
    assert (frontend.read_settings() or {})["theme"] == "dark"


def test_a_scratch_directory_is_its_maker_s_alone(tmp_path: Path) -> None:
    at = tmp_path / "not" / "there"
    one, other = frontend.scratch(at), frontend.scratch(at)
    assert one != other
    assert (one.parent, one.name[:4]) == (at, "hmz.")
    assert [path.stat().st_mode & 0o777 for path in (at, one)] == [0o700, 0o700]
    assert list(one.iterdir()) == []

    temporary = frontend.scratch()
    assert temporary.parent == Path(tempfile.gettempdir())
    temporary.rmdir()

    (tmp_path / "file").touch()
    with pytest.raises(OSError, match="file"):
        frontend.scratch(tmp_path / "file")


def test_a_daemon_is_not_waited_for_once_hmz_is_being_installed_there(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Not only where it is as it is asked for: also where that begins while it is reached."""
    remotes = Remotes()
    reaching = remotes._reached  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]
    held = mock.Mock(state="connecting", detail="", status=0)

    def installs() -> None:
        with reaching._changed:  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]
            held.state, held.detail = "installing", "Installing hmz there."
            reaching._changed.notify_all()  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]

    monkeypatch.setattr(reaching, "_starts", mock.Mock(return_value=held))
    later = threading.Timer(0.1, installs)
    later.start()
    began = time.monotonic()
    try:
        with pytest.raises(RuntimeError, match="Installing hmz there"):
            frontend.reached(remotes, "box")
        assert time.monotonic() - began < 15
    finally:
        later.join()
        remotes.close()


def test_the_hosts_of_the_ssh_config(home: Path) -> None:
    assert frontend.ssh_hosts() == []
    (home / ".ssh").mkdir()
    (home / ".ssh/config").write_text("Host box *.lab\n  User me\nHost far\n")
    assert frontend.ssh_hosts() == ["box", "far"]
    (home / ".ssh/config").unlink()
    (home / ".ssh/config").mkdir()
    with pytest.raises(OSError, match="config"):
        frontend.ssh_hosts()


def test_a_chat_has_a_slot_of_its_own() -> None:
    one, other = frontend.chat_slot(), frontend.chat_slot()
    assert one != other
    assert one.startswith("chat:")


@pytest.mark.parametrize("last", ["gone", "close"])
def test_a_link_gives_its_messages_until_it_is_let_go(last: str) -> None:
    link = Link(lambda _said, _seconds: {}, lambda: None)
    for kind in ("a", last, "after"):
        link.told({"type": kind})
    assert [one["type"] for one in link] == ["a", last]


class _Opened:
    """A carrier `dial` opened."""

    closed = False

    def close(self) -> None:
        self.closed = True


def test_a_carrier_starts_this_machine_s_daemon_and_tells_its_states(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pipe = _Opened()
    dialed: list[str] = []

    def start(_seconds: float = 0) -> None:
        dialed.append("started")

    def dial(route: object, *, start: Callable[[], None], **_: object) -> _Opened:
        dialed.append(str(route))
        start()
        return pipe

    monkeypatch.setattr(_hmz_reach, "dial", dial)
    monkeypatch.setattr(_hmz_reach_local, "start", start)
    told: list[tuple[str, str]] = []
    one = frontend.carrier(
        "unix:", told=lambda state, detail: told.append((state, detail))
    )
    # Made and not opened.
    assert (dialed, told) == ([], [])

    assert one.opens() == (pipe, "")
    assert dialed == ["unix:", "started"]
    assert told == [("connecting", "")]
    # Nothing is asking.
    one.answer(install=True)
    one.close()
    assert pipe.closed


def test_a_carrier_that_does_not_open_says_why(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with pytest.raises(ValueError, match=r"^gopher://x is not a route\.$"):
        frontend.carrier("gopher://x")

    told: list[tuple[str, str]] = []
    one = frontend.carrier(
        Route.parse("tcp://lab:41817"),
        told=lambda state, detail: told.append((state, detail)),
    )
    needs = "tcp://lab:41817 needs the secret of the daemon it reaches."
    with pytest.raises(ValueError, match=needs):
        one.opens()
    assert told == [("connecting", ""), ("failed", needs)]

    # And whatever else goes wrong is an `OSError`, with nobody told where nobody asked.
    def breaks(*_: object, **__: object) -> None:
        raise RuntimeError("broken")

    monkeypatch.setattr(_hmz_reach, "dial", breaks)
    with pytest.raises(OSError, match="broken"):
        frontend.carrier("tcp://lab:41817", _SECRET).opens()
