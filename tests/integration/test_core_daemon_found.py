"""Which `hmz-daemon` a client starts: the one installed with it, before any other.

REQ-DAEMON-015, REQ-DAEMON-018: the daemon a client starts is the one in the environment the
client is installed in, beside whose `python3` it finds the flows and drivers it runs. Each
client keeps a copy of its own of how it is found, and all of them say the same.
"""

from __future__ import annotations

import importlib
import importlib.metadata
import importlib.util
import os
import subprocess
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


@pytest.fixture
def none(finding: Any, installed: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    """The interpreter of a client that finds no daemon, in a directory with a space."""
    python = installed.parent / "a b" / "python3"
    monkeypatch.setattr(sys, "executable", str(python))
    monkeypatch.setattr(finding, "_target", lambda: None)
    assert finding.found() is None
    return f"'{python}'"


def _released(monkeypatch: pytest.MonkeyPatch, version: str, *, pip: bool) -> None:
    """Has every client be of this release, in an environment with pip or without."""

    def of(package: str) -> str:
        assert package in {"hmz-cli", "hmz-sdk", "hmz-tui", "hmz-web"}
        return version

    def spec(name: str, *_: object) -> object:
        assert name == "pip"
        return object() if pip else None

    monkeypatch.setattr(importlib.metadata, "version", of)
    monkeypatch.setattr(importlib.util, "find_spec", spec)


@pytest.mark.parametrize("version", ["0.6.0b1", "0.6.0"])
@pytest.mark.parametrize("pip", [True, False])
def test_none_at_all_is_said_with_what_installs_it(
    finding: Any, none: str, monkeypatch: pytest.MonkeyPatch, version: str, pip: bool
) -> None:
    """hmz-ctl(1): the hint is one that can be followed.

    It is into the environment the client looks in, and of the client's own release: any other
    speaks another protocol, and the newest there is may be an earlier one. The drivers with
    it, without which it runs no flow, and which it does not bring itself.
    """
    _released(monkeypatch, version, pip=pip)
    with pytest.raises(FileNotFoundError) as refused:
        finding.here()
    installs = (
        f"{none} -m pip install --force-reinstall"
        if pip
        else f"uv pip install --python {none} --reinstall"
    )
    assert str(refused.value) == (
        f"hmz-daemon is not installed; install it with: {installs} hmz-daemon=={version} "
        f"hmz-drivers=={version}"
    )


def test_none_at_all_is_said_with_what_builds_it_in_a_checkout(
    finding: Any, none: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    del none
    # What `packages/` says it is of, and no release is.
    _released(monkeypatch, "0.0.0", pip=False)
    with pytest.raises(FileNotFoundError, match=r"cargo build --locked -p hmz-daemon$"):
        finding.here()


def test_every_client_finds_it_the_same_way() -> None:
    said = set[str]()
    for client in CLIENTS:
        at = importlib.import_module(f"hmz.{client}._internal.reach.daemon").__file__
        assert at is not None
        said.add(Path(at).read_text())
    assert len(said) == 1


#: A daemon that says which Python it was handed as the user's and which as filled in, and is up.
_SAYS_WHICH = """#!{python}
import os, pathlib, sys
said = [os.environ.get(name) for name in ("HMZ_PYTHON", "HMZ_PYTHON_FOUND")]
pathlib.Path(os.environ["HOME"], "handed").write_text(repr(said))
os.write(int(sys.argv[3]), b"listening\\n")
"""


@pytest.mark.parametrize("client", CLIENTS)
@pytest.mark.parametrize(
    ("beside", "named", "runs"),
    [
        (True, None, "python3"),
        (True, "/opt/python3", "python3"),
        (False, None, "python3"),
        # A program with Python inside it, which can run nothing for the daemon.
        (True, None, "serves-apps"),
    ],
)
def test_the_daemon_installed_with_it_is_handed_the_python_it_runs_on(
    tmp_path: Path, client: str, beside: bool, named: str | None, runs: str
) -> None:
    """One installed for this user alone finds no `python3` beside itself: it is told of one.

    REQ-CLI-011, REQ-SDK-007, REQ-TUI-003 and REQ-WEB-005.
    """
    python = tmp_path / "bin" / runs
    on_path = tmp_path / "path"
    for made in (python.parent, on_path):
        made.mkdir()
    python.symlink_to(sys.executable)
    daemon = (python.parent if beside else on_path) / "hmz-daemon"
    daemon.write_text(_SAYS_WHICH.format(python=sys.executable))
    daemon.chmod(0o755)
    env = {
        "HOME": str(tmp_path),
        "PATH": f"{on_path}:/usr/bin:/bin",
        "PYTHONPATH": os.pathsep.join(sys.path),
        "XDG_RUNTIME_DIR": os.environ["XDG_RUNTIME_DIR"],
        "TMPDIR": str(tmp_path),
    }
    starts = f"from hmz.{client}._internal.reach import local; local._spawns(['daemon'], 20.0)"
    subprocess.run(
        [python, "-c", starts],
        env=env | ({"HMZ_PYTHON": named} if named else {}),
        check=True,
    )
    found = str(python) if beside and runs == "python3" and not named else None
    assert (tmp_path / "handed").read_text() == repr([named, found])
