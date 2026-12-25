"""Which `hmz-daemon` a client starts: the one installed with it, before any other.

REQ-DAEMON-015, REQ-DAEMON-018: the daemon a client starts is the one in the environment the
client is installed in, beside whose `python3` it finds the flows and drivers it runs. Each
client keeps a copy of its own of how it is found, and all of them say the same.
"""

from __future__ import annotations

import importlib
import sys
import sysconfig
from pathlib import Path
from typing import Any

import pytest

#: Every client that starts this machine's daemon where none runs.
CLIENTS = ("cli", "sdk", "tui", "web")


def _daemon(directory: Path) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "hmz-daemon"
    path.write_text("#!/bin/sh\n")
    path.chmod(0o755)
    return path


@pytest.fixture(params=CLIENTS)
def finding(request: pytest.FixtureRequest) -> Any:
    return importlib.import_module(f"hmz.{request.param}._internal.reach.daemon")


@pytest.fixture
def installed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The programs of an environment the client is installed in, reached by no `PATH`."""
    scripts = tmp_path / "env" / "bin"
    scripts.mkdir(parents=True)
    monkeypatch.setattr(sys, "executable", str(scripts / "python3"))

    def nowhere(*_: object, **__: object) -> str:
        return str(tmp_path / "nowhere")

    monkeypatch.setattr(sysconfig, "get_path", nowhere)
    monkeypatch.setenv("PATH", str(tmp_path / "elsewhere"))
    return scripts


def test_the_daemon_installed_with_the_client_is_started_before_one_on_path(
    finding: Any, installed: Path, tmp_path: Path
) -> None:
    # REQ-DAEMON-018: as `uv tool install hmz` leaves it, no `hmz-daemon` on `PATH`.
    beside = _daemon(installed)
    assert finding.found() == beside
    _daemon(tmp_path / "elsewhere")
    assert finding.found() == beside
    assert finding.here() == beside


def test_one_on_path_is_started_where_none_is_installed_with_the_client(
    finding: Any, installed: Path, tmp_path: Path
) -> None:
    assert not (installed / "hmz-daemon").exists()
    on_path = _daemon(tmp_path / "elsewhere")
    assert finding.found() == on_path


def test_one_installed_for_the_user_alone_is_found(
    finding: Any, installed: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert not (installed / "hmz-daemon").exists()

    def paths(name: str, scheme: str = "", **_: Any) -> str:
        assert name == "scripts"
        return str(tmp_path / ("user" if "user" in scheme else "nowhere"))

    monkeypatch.setattr(sysconfig, "get_path", paths)
    monkeypatch.setattr(sys, "prefix", sys.base_prefix)
    theirs = _daemon(tmp_path / "user")
    assert finding.found() == theirs
    monkeypatch.setattr(sys, "prefix", str(tmp_path / "env"))
    monkeypatch.setattr(finding, "_target", lambda: None)
    assert finding.found() is None, "a virtual environment sees none of this user's"


def test_one_that_cannot_be_run_is_passed_over(
    finding: Any, installed: Path, tmp_path: Path
) -> None:
    _daemon(installed).chmod(0o644)
    on_path = _daemon(tmp_path / "elsewhere")
    assert finding.found() == on_path


def test_none_at_all_is_said_with_what_installs_it(
    finding: Any, installed: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    del installed
    monkeypatch.setattr(finding, "_target", lambda: None)
    assert finding.found() is None
    with pytest.raises(FileNotFoundError, match="with the extras it had"):
        finding.here()


def test_every_client_finds_it_the_same_way() -> None:
    said = set[str]()
    for client in CLIENTS:
        at = importlib.import_module(f"hmz.{client}._internal.reach.daemon").__file__
        assert at is not None
        said.add(Path(at).read_text())
    assert len(said) == 1
