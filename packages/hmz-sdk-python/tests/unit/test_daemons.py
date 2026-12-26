"""`hmz.sdk.daemons.Daemons`: the daemon's runs, asked through one object."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from unittest import mock

import pytest

import hmz.sdk._internal.reach.local as _hmz_reach_local
from hmz.sdk.daemons import Daemons


@pytest.fixture
def daemon(monkeypatch: pytest.MonkeyPatch) -> mock.Mock:
    """`hmz.sdk._internal.reach.local`'s three ways of finding runs, mocked."""
    held = mock.Mock()
    for name in ("running", "daemons", "host"):
        monkeypatch.setattr(_hmz_reach_local, name, getattr(held, name))
    return held


@pytest.mark.parametrize("workspace", [None, "/w", Path("/w")])
def test_here_asks_for_the_runs_of_one_workspace(
    daemon: mock.Mock, workspace: str | Path | None
) -> None:
    assert Daemons().here(workspace) is daemon.running.return_value
    daemon.running.assert_called_once_with(workspace)


def test_here_is_none_where_nothing_is_held(daemon: mock.Mock) -> None:
    daemon.running.return_value = None
    assert Daemons().here() is None
    daemon.running.assert_called_once_with(None)


def test_all_is_every_run_on_the_machine(daemon: mock.Mock) -> None:
    daemon.daemons.return_value = ["a", "b"]
    assert Daemons().all() == ["a", "b"]
    daemon.daemons.assert_called_once_with()


@pytest.mark.parametrize("workspace", [None, "/w"])
def test_host_starts_or_finds_the_host_of_a_workspace(
    daemon: mock.Mock, workspace: str | None
) -> None:
    assert Daemons().host(workspace) is daemon.host.return_value
    daemon.host.assert_called_once_with(workspace)


def test_host_raises_what_the_daemon_raises(daemon: mock.Mock) -> None:
    daemon.host.side_effect = OSError("older Humanize")
    with pytest.raises(OSError, match="older Humanize"):
        Daemons().host()


#: A daemon that says which Python it was handed, and is up.
_SAYS_WHICH = """#!{python}
import os, pathlib, sys
said = os.environ.get("HMZ_PYTHON")
pathlib.Path(os.environ["HOME"], "handed").write_text(repr(said))
os.write(int(sys.argv[3]), b"listening\\n")
"""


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
    tmp_path: Path, beside: bool, named: str | None, runs: str
) -> None:
    """REQ-DAEMON-018: one installed for this user alone finds no `python3` beside itself."""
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
    starts = (
        "from hmz.sdk._internal.reach import local; local._spawns(['daemon'], 20.0)"
    )
    subprocess.run(
        [python, "-c", starts],
        env=env | ({"HMZ_PYTHON": named} if named else {}),
        check=True,
    )
    handed = (named or str(python)) if beside and runs == "python3" else None
    assert (tmp_path / "handed").read_text() == repr(handed)
