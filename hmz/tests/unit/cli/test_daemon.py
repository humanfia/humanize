"""`hmz daemon`: run, reach and install this machine's daemon."""

from __future__ import annotations

import errno
import os
import subprocess
import sys
import types
from pathlib import Path
from typing import Any
from unittest import mock

import pytest

import hmz.cli.daemon
import hmz.daemon.serving
import hmz.places
import hmz.reach
import hmz.reach.local
import hmz.sdk.running
import hmz.where
from hmz.cli.daemon import daemon


@pytest.mark.parametrize(
    "argv",
    [
        [],
        ["nothing"],
        ["connect"],
        ["serve", "--listen", "unix:"],
        ["pair"],
        ["devices"],
        ["relay"],
        ["install", "--now"],
    ],
)
def test_a_line_it_does_not_take_is_a_usage_error(argv: list[str]) -> None:
    with pytest.raises(SystemExit) as ended:
        daemon(argv)
    assert ended.value.code == 2


def test_a_spec_that_is_not_a_listener_says_so(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit):
        daemon(["serve", "--listen", "unix:"])
    assert "unix: is not a listener." in capsys.readouterr().err


def test_connect_says_the_sync_line_then_splices_its_streams_to_the_socket(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`{"hmz":"stdio/1"}` before any byte of the daemon's."""
    done = mock.Mock()
    socket, here = mock.Mock(), done.here
    monkeypatch.setattr(hmz.reach.local, "start", mock.Mock())
    monkeypatch.setattr(hmz.reach, "dial", mock.Mock(return_value=socket))
    monkeypatch.setattr(hmz.reach, "stdio", mock.Mock(return_value=here))
    monkeypatch.setattr(hmz.reach, "splice", done.splice)
    assert daemon(["connect", "--stdio"]) == 0
    assert done.mock_calls == [
        mock.call.here.sendall(b'{"hmz":"stdio/1"}\n'),
        mock.call.splice(here, socket),
    ]


def test_connect_that_reaches_no_daemon_says_nothing_on_standard_output(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(hmz.reach.local, "start", mock.Mock())
    monkeypatch.setattr(
        hmz.reach, "dial", mock.Mock(side_effect=ConnectionRefusedError("refused"))
    )
    assert daemon(["connect", "--stdio"]) == 1
    said = capsys.readouterr()
    assert said.out == ""
    assert said.err == "hmz: the daemon cannot be reached: refused\n"


def test_connect_to_a_daemon_of_another_protocol_says_how_it_refuses(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    older = OSError(errno.EADDRINUSE, "the runs on this machine are held by an older")
    monkeypatch.setattr(hmz.reach.local, "start", mock.Mock())
    monkeypatch.setattr(hmz.reach, "dial", mock.Mock(side_effect=older))

    assert daemon(["connect", "--stdio"]) == 1
    assert capsys.readouterr().err == (
        "hmz: the runs on this machine are held by an older\n"
    )


def test_serve_where_the_daemon_is_not_installed_says_what_to_install(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setitem(sys.modules, "hmz.daemon.serving", None)

    assert daemon(["serve", "--listen", "p2p"]) == 1
    assert capsys.readouterr().err == (
        "hmz: hmz.daemon.serving is not installed: install the daemon of hmz, which "
        "ships it\n"
    )
    # The line's own help needs none of it.
    with pytest.raises(SystemExit) as ended:
        daemon(["serve", "--help"])
    assert ended.value.code == 0


def test_serve_hands_its_listeners_to_the_daemon(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    serve = mock.Mock(return_value=1)
    monkeypatch.setattr(hmz.daemon.serving, "serve", serve)

    assert daemon(["serve", "--listen", "tcp://127.0.0.1:0", "--listen", "p2p"]) == 1
    serve.assert_called_once_with(["tcp://127.0.0.1:0", "p2p"])


class _Systemd:
    """`subprocess.run` as systemctl and launchctl answer it.

    `failed` is what every command fails with, if anything.
    """

    def __init__(self) -> None:
        self.failed = ""
        self.calls: list[list[str]] = []

    def __call__(self, step: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        self.calls.append(step)
        return subprocess.CompletedProcess(
            step, int(bool(self.failed)), "", self.failed
        )


def _unit_path(config: Path) -> Path:
    """Where the unit goes in a systemd configuration directory, as `hmz.where` says."""
    return config / "systemd/user/hmz-daemon.service"


def _locations() -> dict[str, str | None]:
    """The caller's locations, as `hmz.places` reads them: here, none of them set."""
    return {"HUMANIZE_HOME": None}


def _absent(missing: ModuleNotFoundError, module: str) -> bool:
    """A module not found is the one asked for, as `hmz.sdk.running` tells it."""
    del missing, module
    return True


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> _Systemd:
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    # The hmz command the service runs: this one, as an installer leaves it.
    command = tmp_path / "bin/hmz"
    command.parent.mkdir()
    command.write_text("#!/bin/sh\n")
    command.chmod(0o755)
    monkeypatch.setattr(sys, "argv", [str(command)])
    # Where the user's systemd manager looks, and where the unit goes there: `hmz.where`'s.
    monkeypatch.setattr(hmz.where, "configured", lambda: tmp_path / ".config")
    monkeypatch.setattr(hmz.where, "unit_path", _unit_path)
    # The daemon the service runs, there to be found, and the caller's locations.
    monkeypatch.setitem(sys.modules, "hmz.daemon.serving", types.ModuleType("serving"))
    monkeypatch.setattr(hmz.places, "location_environment", _locations)
    ran = _Systemd()
    monkeypatch.setattr(subprocess, "run", ran)
    return ran


@pytest.mark.parametrize(
    ("platform", "at", "command"),
    [
        ("darwin", "Library/LaunchAgents/ai.humanfia.hmz.daemon.plist", "launchctl"),
        ("linux", ".config/systemd/user/hmz-daemon.service", "systemctl"),
    ],
)
def test_install_writes_the_service_and_uninstall_removes_it(
    home: _Systemd,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    platform: str,
    at: str,
    command: str,
) -> None:
    monkeypatch.setattr(sys, "platform", platform)

    assert daemon(["install"]) == 0
    written = (tmp_path / at).read_text()
    assert "daemon" in written
    assert "serve" in written
    assert home.calls[-1][0] == command
    assert capsys.readouterr().out == f"hmz daemon: installed {tmp_path / at}\n"

    assert daemon(["uninstall"]) == 0
    assert not (tmp_path / at).exists()
    assert capsys.readouterr().out == f"hmz daemon: uninstalled {tmp_path / at}\n"
    assert daemon(["uninstall"]) == 1


def test_the_unit_goes_where_the_user_s_systemd_manager_looks(
    home: _Systemd, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(hmz.where, "configured", lambda: tmp_path / "cfg")

    assert daemon(["install"]) == 0
    assert (tmp_path / "cfg/systemd/user/hmz-daemon.service").exists()
    assert not (tmp_path / ".config").exists()


@pytest.fixture
def released(home: _Systemd, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A unit a released hmz wrote under `~/.config`, enabled, with XDG_CONFIG_HOME elsewhere."""
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(hmz.where, "configured", lambda: tmp_path / "cfg")
    unit = tmp_path / ".config/systemd/user/hmz-daemon.service"
    (unit.parent / "default.target.wants").mkdir(parents=True)
    unit.write_text("[Unit]\n")
    (unit.parent / "default.target.wants/hmz-daemon.service").symlink_to(unit)
    return unit


def test_install_keeps_the_unit_a_released_hmz_left(
    home: _Systemd, tmp_path: Path, released: Path
) -> None:
    assert daemon(["install"]) == 0
    assert (tmp_path / "cfg/systemd/user/hmz-daemon.service").exists()
    assert released.exists()
    assert (released.parent / "default.target.wants/hmz-daemon.service").is_symlink()
    assert [step[2] for step in home.calls] == ["daemon-reload", "enable"]


def test_a_released_unit_is_kept_while_the_install_fails(
    home: _Systemd, released: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    home.failed = "Failed to connect\n"

    assert daemon(["install"]) == 1
    assert released.exists()
    assert capsys.readouterr().err == "hmz: Failed to connect\n"


def test_install_runs_on_macos_and_linux_alone(
    home: _Systemd, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(sys, "platform", "win32")

    assert daemon(["install"]) == 1
    assert capsys.readouterr().err == (
        "hmz: hmz daemon install runs on macOS and Linux alone\n"
    )
    assert not home.calls


def test_a_service_that_will_not_start_is_said_so(
    home: _Systemd, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(sys, "platform", "linux")
    home.failed = "Failed to connect\n"

    assert daemon(["install"]) == 1
    assert capsys.readouterr().err == "hmz: Failed to connect\n"


@pytest.mark.parametrize(
    ("platform", "at", "stop"),
    [
        (
            "darwin",
            "Library/LaunchAgents/ai.humanfia.hmz.daemon.plist",
            ["launchctl", "bootout"],
        ),
        (
            "linux",
            ".config/systemd/user/hmz-daemon.service",
            ["systemctl", "--user", "disable", "--now"],
        ),
    ],
)
def test_install_where_the_daemon_is_not_installed_writes_nothing_and_uninstall_still_works(
    home: _Systemd,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    platform: str,
    at: str,
    stop: list[str],
) -> None:
    monkeypatch.setattr(sys, "platform", platform)
    monkeypatch.setitem(sys.modules, "hmz.daemon.serving", None)
    # A missing module is the daemon's not being installed, as `hmz.sdk.running` tells.
    monkeypatch.setattr(hmz.sdk.running, "absent", _absent)

    assert daemon(["install"]) == 1
    assert capsys.readouterr().err == (
        "hmz: hmz.daemon.serving is not installed: install the daemon of hmz, which "
        "ships it\n"
    )
    assert not (tmp_path / at).parent.exists()
    assert not home.calls

    # One installed before the daemon of hmz went is still stopped and removed.
    (tmp_path / at).parent.mkdir(parents=True)
    (tmp_path / at).write_text("installed\n")
    assert daemon(["uninstall"]) == 0
    assert not (tmp_path / at).exists()
    assert home.calls[0][: len(stop)] == stop


def test_python_m_hmz_installs_the_hmz_on_path(
    home: _Systemd, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(sys, "argv", [str(tmp_path / "hmz/__main__.py")])
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))

    assert daemon(["install"]) == 0
    unit = (tmp_path / ".config/systemd/user/hmz-daemon.service").read_text()
    assert str(tmp_path / "bin/hmz") in unit


def test_python_m_hmz_with_no_hmz_on_path_installs_nothing(
    home: _Systemd,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(sys, "platform", "linux")
    main = tmp_path / "hmz/__main__.py"
    main.parent.mkdir()
    main.write_text("")
    monkeypatch.setattr(sys, "argv", [str(main)])
    monkeypatch.setenv("PATH", str(tmp_path / "nothing"))

    assert daemon(["install"]) == 1
    assert capsys.readouterr().err == (
        "hmz: no hmz command for the service to run: no hmz is on PATH\n"
    )
    assert not (tmp_path / ".config").exists()
    assert not home.calls


def test_an_hmz_run_by_a_path_that_is_not_on_path_is_what_the_service_runs(
    home: _Systemd, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.chdir(tmp_path / "bin")
    monkeypatch.setattr(sys, "argv", ["hmz"])
    monkeypatch.setenv("PATH", str(tmp_path / "nothing"))

    assert daemon(["install"]) == 0
    unit = (tmp_path / ".config/systemd/user/hmz-daemon.service").read_text()
    assert str(tmp_path / "bin/hmz") in unit


def test_an_executable_launcher_of_another_name_is_what_the_service_runs(
    home: _Systemd, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, "platform", "linux")
    alias = tmp_path / "launcher.py"
    alias.symlink_to(tmp_path / "bin/hmz")
    monkeypatch.setattr(sys, "argv", [str(alias)])
    monkeypatch.setenv("PATH", str(tmp_path / "nothing"))

    assert daemon(["install"]) == 0
    unit = (tmp_path / ".config/systemd/user/hmz-daemon.service").read_text()
    assert str(alias) in unit


def _runnable(path: object, mode: int) -> bool:
    """Whether a file may be run: here, every file."""
    del path, mode
    return True


def test_this_package_s_main_is_never_what_the_service_runs(
    home: _Systemd,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(sys, "platform", "linux")
    main = Path(hmz.cli.daemon.__file__).resolve().parents[1] / "__main__.py"
    monkeypatch.setattr(sys, "argv", [str(main)])
    monkeypatch.setenv("PATH", str(tmp_path / "nothing"))
    # Even where its mode says it may be run.
    monkeypatch.setattr(os, "access", _runnable)

    assert daemon(["install"]) == 1
    assert "no hmz is on PATH" in capsys.readouterr().err
    assert not (tmp_path / ".config").exists()


def test_an_hmz_on_path_that_is_this_package_s_main_is_never_what_the_service_runs(
    home: _Systemd,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(sys, "platform", "linux")
    main = Path(hmz.cli.daemon.__file__).resolve().parents[1] / "__main__.py"
    on_path = tmp_path / "linked"
    on_path.mkdir()
    (on_path / "hmz").symlink_to(main)
    monkeypatch.setattr(sys, "argv", [str(tmp_path / "hmz/__main__.py")])
    monkeypatch.setenv("PATH", str(on_path))
    monkeypatch.setattr(os, "access", _runnable)

    assert daemon(["install"]) == 1
    assert "no hmz is on PATH" in capsys.readouterr().err
    assert not (tmp_path / ".config").exists()
