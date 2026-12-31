"""The commands of earlier releases: those that moved, and the two that are passed on."""

from __future__ import annotations

import json
import os
import sys
from typing import TYPE_CHECKING, Any
from unittest import mock

import pytest

from hmz.cli import main

if TYPE_CHECKING:
    from pathlib import Path


def _ends(argv: list[str]) -> int:
    try:
        return main(argv)
    except SystemExit as ended:
        return int(ended.code or 0)


@pytest.fixture(autouse=True)
def execs(monkeypatch: pytest.MonkeyPatch) -> mock.Mock:
    """What this process becomes: the program, its arguments and its environment."""
    execs = mock.Mock()
    monkeypatch.setattr(os, "execve", execs)
    started = mock.Mock(side_effect=AssertionError)
    monkeypatch.setattr("subprocess.Popen", started)
    monkeypatch.setattr("hmz.sdk.client.Client.local", started)
    monkeypatch.setattr("hmz.sdk._internal.reach.local.start", started)
    return execs


def _path(monkeypatch: pytest.MonkeyPatch, at: Path, *programs: str) -> None:
    """A `PATH` that has these programs and no other."""
    at.mkdir()
    for one in programs:
        (at / one).write_text("#!/bin/sh\nexit 9\n")
        (at / one).chmod(0o755)
    monkeypatch.setenv("PATH", str(at))


@pytest.fixture
def named(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _path(monkeypatch, tmp_path / "bin", "hmz-web", "hmz-daemon", "hmz-connector")


@pytest.fixture
def there(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The programs of this release, none of them on `PATH`."""
    _path(monkeypatch, tmp_path / "bin")
    at = tmp_path / "programs"
    monkeypatch.setattr(
        "hmz.sdk._internal.reach.daemon.found", lambda: at / "hmz-daemon"
    )
    monkeypatch.setattr(
        "hmz.sdk._internal.reach.connector.found", lambda: at / "hmz-connector"
    )
    return at


@pytest.mark.usefixtures("named")
@pytest.mark.parametrize(
    ("line", "now"),
    [
        ("web", "hmz-web"),
        ("web --port 8080", "hmz-web --port 8080"),
        ("-w /a web --help", "hmz-web -w /a --help"),
        ("ctl run", "hmz-daemon run"),
        ("ctl run -q --no-color", "hmz-daemon run"),
        ("ctl status --json", "hmz-daemon status --json"),
        ("--json ctl stop -v", "hmz-daemon stop --json"),
        ("ctl runners", "hmz remote runners"),
        ("ctl runners -t box", "hmz remote runners -t box"),
        (
            "-t box ctl runners --running --json",
            "hmz remote runners -t box --running --json",
        ),
        ("ctl", "hmz-daemon --help"),
        ("ctl --help", "hmz-daemon --help"),
        ("ctl nosuch", "hmz-daemon --help"),
        ("service install", "hmz-daemon service install"),
        ("service status --json -q", "hmz-daemon service status --json"),
        ("service", "hmz-daemon service --help"),
        ("connector tcp 127.0.0.1:1", "hmz-connector tcp 127.0.0.1:1"),
        ("connector -q p2p", "hmz-connector p2p"),
        ("connector list", "hmz doctor"),
        ("connector list --json", "hmz doctor --json"),
        ("connector", "hmz-connector --help"),
        ("connector --help", "hmz-connector --help"),
        ("connector nosuch", "hmz-connector --help"),
    ],
)
def test_a_command_that_moved_says_the_line_that_does_it_now(
    line: str, now: str, execs: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    """REQ-CLI-023, INV-CLI-003: on `stderr`, or in the document of `--json`."""
    assert _ends(line.split()) == 2
    said = capsys.readouterr()
    if "--json" in line:
        assert said.err == ""
        error = json.loads(said.out)["error"]
        assert error["code"] == 400
        told = error["message"]
    else:
        assert said.out == ""
        told = said.err
    assert told.rstrip().endswith(f": {now}")
    execs.assert_not_called()


def test_the_web_interface_is_said_to_be_installed_by_itself(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """REQ-CLI-023 (The web interface)."""
    _path(monkeypatch, tmp_path / "bin")
    assert _ends(["web", "--port", "8080"]) == 2
    said = capsys.readouterr()
    assert said.out == ""
    assert "hmz-web --port 8080" in said.err
    assert "uv tool install hmz-web" in said.err


def test_a_program_that_is_not_on_path_is_said_whole(
    there: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """REQ-CLI-023 (A program that is not on PATH)."""
    for line, program, words in (
        (["ctl", "stop"], "hmz-daemon", "stop"),
        (["service", "status"], "hmz-daemon", "service status"),
        (["connector", "p2p"], "hmz-connector", "p2p"),
    ):
        assert _ends(line) == 2
        assert f"{there / program} {words}\n" in capsys.readouterr().err


@pytest.mark.parametrize("release", ["0.0.0", "0.6.0-beta.1"])
def test_a_program_that_is_nowhere_is_said_with_how_to_get_it(
    release: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _path(monkeypatch, tmp_path / "bin")
    monkeypatch.setattr("hmz.sdk._internal.reach.daemon.found", lambda: None)
    monkeypatch.setattr("hmz.sdk._internal.reach.daemon.version", lambda: release)
    assert _ends(["ctl", "stop"]) == 2
    said = capsys.readouterr().err
    assert "hmz-daemon stop" in said
    get = "cargo build" if release == "0.0.0" else "hmz update --programs"
    assert get in said


@pytest.mark.parametrize("name", ["web", "ctl", "service", "connector", "serve"])
def test_no_help_lists_them(name: str, capsys: pytest.CaptureFixture[str]) -> None:
    """REQ-CLI-014 (A command in no synopsis), hmz(1): "No help lists the two"."""
    assert main(["help", "--json"]) == 0
    said = json.loads(capsys.readouterr().out)
    assert f"hmz {name}" not in [one["command"] for one in said["commands"]]
    assert all(name not in group["commands"] for group in said["groups"])
    assert _ends(["help", name]) == 2


#: Each forward: its line, the program it becomes, and with what.
FORWARDS = [
    (["connector", "stdio"], "hmz-connector", ["stdio"]),
    (["connector", "stdio", "--help"], "hmz-connector", ["stdio", "--help"]),
    (["connector", "stdio", "-qh"], "hmz-connector", ["stdio", "-h"]),
    (
        ["connector", "stdio", "--no-color", "-q", "--route", "unix:"],
        "hmz-connector",
        ["stdio", "--route", "unix:"],
    ),
    (
        ["-v", "connector", "stdio", "--quiet", "--verbose"],
        "hmz-connector",
        ["stdio"],
    ),
    (
        ["connector", "stdio", "-q", "--route", "-v", "-v"],
        "hmz-connector",
        ["stdio", "--route", "-v"],
    ),
    (["connector", "stdio", "--", "-q"], "hmz-connector", ["stdio", "--", "-q"]),
    (["serve"], "hmz-daemon", ["serve"]),
    (
        ["-q", "serve", "--listen", "p2p", "--no-color"],
        "hmz-daemon",
        ["serve", "-q", "--listen", "p2p", "--no-color"],
    ),
]


@pytest.mark.parametrize(("line", "program", "words"), FORWARDS, ids=str)
def test_a_forward_becomes_the_program_and_says_so_first(
    line: list[str],
    program: str,
    words: list[str],
    there: Path,
    execs: mock.Mock,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """REQ-CLI-021, REQ-CLI-022."""
    assert main(line) == 0
    at = str(there / program)
    execs.assert_called_once()
    assert execs.call_args.args[:2] == (at, [at, *words])
    said = capsys.readouterr()
    assert said.out == ""
    (only,) = said.err.splitlines()
    assert f"{program} {words[0]}" in only
    assert "next minor release" in only


@pytest.mark.parametrize("named", ["", "/opt/python3"])
@pytest.mark.usefixtures("there")
def test_what_a_forward_becomes_is_told_of_this_python(
    named: str, execs: mock.Mock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """REQ-CLI-011: found, where nobody has named one."""
    monkeypatch.setenv("HMZ_PYTHON", named)
    monkeypatch.delenv("HMZ_PYTHON_FOUND", raising=False)
    for line in (["serve"], ["connector", "stdio"]):
        assert main(line) == 0
        env: dict[str, Any] = execs.call_args.args[2]
        assert env["HMZ_PYTHON"] == named
        assert env.get("HMZ_PYTHON_FOUND") == (None if named else sys.executable)


@pytest.mark.usefixtures("there")
def test_a_forward_whose_reader_has_gone_goes_on(
    execs: mock.Mock, monkeypatch: pytest.MonkeyPatch
) -> None:
    gone = mock.Mock()
    gone.write.side_effect = BrokenPipeError
    monkeypatch.setattr(sys, "stderr", gone)
    assert main(["connector", "stdio"]) == 0
    monkeypatch.setattr(sys, "stderr", None)
    assert main(["serve"]) == 0
    assert execs.call_count == 2


@pytest.mark.usefixtures("there")
def test_a_forward_whose_program_cannot_be_run_says_so(
    execs: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    execs.side_effect = OSError("not for this machine")
    for line in (["serve"], ["connector", "stdio"]):
        assert main(line) == 1
        assert "not for this machine" in capsys.readouterr().err


def test_a_checkout_with_no_such_program_has_none_to_become(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """hmz(1), EXIT STATUS, 4."""
    monkeypatch.setattr("hmz.sdk._internal.reach.daemon.found", lambda: None)
    monkeypatch.setattr("hmz.sdk._internal.reach.connector.found", lambda: None)
    for line, program in (
        (["serve"], "hmz-daemon"),
        (["connector", "stdio"], "hmz-connector"),
    ):
        assert main(line) == 4
        said = capsys.readouterr()
        assert said.out == ""
        assert f"{program} is not installed" in said.err
        assert main([*line, "--json"]) == 4
        assert json.loads(capsys.readouterr().out)["error"]["code"] == 0
