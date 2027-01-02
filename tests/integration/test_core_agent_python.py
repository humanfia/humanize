"""Which Python a coding agent, a terminal and a `!` command are told of: the user's own alone.

End to end: a daemon is started by each that starts one, and what runs under it writes down the
environment it was given.
"""

from __future__ import annotations

import base64
import json
import os
import platform
import shutil
import subprocess
import sys
import sysconfig
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

import pytest

from hmz.sdk._internal import where
from hmz.sdk._internal.reach import connector as connector_bin
from hmz.sdk._internal.reach import daemon as daemon_bin
from hmz.sdk._internal.reach import local
from tests.support import cogs, daemons
from tests.support.doubles_core import AGENT, install
from tests.support.doubles_daemon import Heard, hosting, until

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

pytestmark = [
    pytest.mark.timeout(180),
    pytest.mark.skipif(daemon_bin.found() is None, reason="needs hmz-daemon built"),
]

NAMED = "HMZ_PYTHON"

#: A `uv` that makes the environment of drivers on this Python, of the packages this one has: no
#: network is asked, and what is made is an environment all the same.
_UV = """#!{python}
import pathlib, subprocess, sys

if sys.argv[1] == "venv":
    make = ["-m", "venv", "--without-pip", sys.argv[-1]]
    sys.exit(subprocess.run([{python!r}, *make]).returncode)
assert sys.argv[1:3] == ["pip", "install"], sys.argv
made = pathlib.Path(sys.argv[sys.argv.index("--python") + 1]).parent.parent
(site,) = made.glob("lib/python*/site-packages")
for one in pathlib.Path({packages!r}).iterdir():
    if one.suffix != ".pth" and not (site / one.name).exists():
        (site / one.name).symlink_to(one)
"""


def _shell(at: Path, profile: str = "") -> str:
    """A login shell with this profile, which a terminal can be opened on too."""
    asked = f'case "$1" in -ilc)\n{profile}\nexec /bin/sh -c "$2"\n;; esac'
    at.write_text(f"#!/bin/sh\n{asked}\nexec /bin/sh\n")
    at.chmod(0o700)
    return str(at)


class Installed(NamedTuple):
    """Humanize as it is installed: a Python, and the programs of its version apart from it."""

    python: Path
    project: Path
    env: dict[str, str]
    started: list[subprocess.Popen[bytes]]

    def runs(self, *argv: str | Path, **told: str) -> None:
        """Starts a program there, with no terminal, told of these besides."""
        self.started.append(
            subprocess.Popen(
                [str(one) for one in argv],
                env=self.env | told,
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                start_new_session=True,
            )
        )


@pytest.fixture
def installed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Installed]:
    project = install(tmp_path, monkeypatch)
    monkeypatch.delenv(NAMED, raising=False)
    monkeypatch.setenv("SHELL", _shell(tmp_path / "shell"))
    python = tmp_path / "installed" / "python3"
    python.parent.mkdir()
    python.symlink_to(sys.executable)
    built = daemon_bin.found()
    assert built is not None
    program = daemons.program(os.environ["XDG_DATA_HOME"])
    program.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(built, program)
    # As a release has it beside the daemon: the program that starts a CLI on this machine.
    starts, here = cogs.found(), cogs.named(platform.system(), platform.machine())
    assert starts is not None
    assert here is not None
    (program.parent / "bin" / here).mkdir(parents=True, exist_ok=True)
    shutil.copy2(starts, program.parent / "bin" / here / "coganchor")
    uv = tmp_path / "bin" / "uv"
    packages = sysconfig.get_path("purelib")
    uv.write_text(_UV.format(python=sys.executable, packages=packages))
    uv.chmod(0o755)
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(filter(None, sys.path))}
    one = Installed(python, project, env, [])
    with hosting():
        yield one
    for ran in one.started:
        ran.terminate()
        ran.communicate(timeout=20)


def _env(said: str) -> dict[str, str]:
    """The Python an environment names, by whatever variable begins so."""
    lines = (one.partition("=") for one in said.splitlines())
    return {name: value for name, _, value in lines if name.startswith(NAMED)}


def _seen(project: Path) -> dict[str, dict[str, str]]:
    """Each program started under the daemon that runs, and the Python it was told of."""
    assert until(_is_up, 60)
    writes = "env > {0}.part && mv {0}.part {0}"
    link = local.attach("sdk", workspace=project, slot=where.chat())
    heard = Heard()
    link.heard(heard)
    try:
        run = [["sh", "-c", writes.format("agent")]]
        link.chat(AGENT, f"run: {json.dumps(run)}")
        assert until((project / "agent").exists, 60)
        assert until(
            lambda: any(one.get("mode") == "listen" for one in heard.of("asked"))
        )
        link.chat_say("!" + writes.format("bang"))
        assert until((project / "bang").exists, 60)
        assert until(lambda: any(one["envs"] for one in heard.of("envs")))
        env = next(one["envs"][0]["id"] for one in heard.of("envs") if one["envs"])
        opens = {"do": "env.term.open", "env": env, "cols": 80, "rows": 24}
        shown = link.asked(opens, seconds=60)
        typed = f"{writes.format('terminal')}\r".encode()
        link.asked(
            {
                "do": "env.term.input",
                "term": shown["term"],
                "data": base64.b64encode(typed).decode(),
            },
            seconds=60,
        )
        assert until((project / "terminal").exists, 60)
    finally:
        link.close()
    said = {one: (project / one).read_text() for one in ("agent", "bang", "terminal")}
    for one in said.values():
        # Nor of the Python the drivers are hosted on.
        (path,) = [line for line in one.splitlines() if line.startswith("PATH=")]
        assert "/hmz/python/" not in path
    return {name: _env(one) for name, one in said.items()}


def _is_up() -> bool:
    try:
        where.connects(where.at()).close()
    except OSError:
        return False
    return True


def _all(**told: str) -> dict[str, dict[str, str]]:
    return dict.fromkeys(("agent", "bang", "terminal"), told)


def _runner() -> dict[str, str]:
    """What the runner of the chat was given."""
    (record,) = (where.at() / where.HOSTS).glob("*.json")
    pid = where.recorded(record)["pid"]
    said = Path(f"/proc/{pid}/environ").read_bytes()
    return _env(said.replace(b"\0", b"\n").decode(errors="replace"))


@pytest.mark.parametrize(
    "told",
    [
        pytest.param({}, id="named by nobody"),
        pytest.param({NAMED: sys.executable}, id="named by the user"),
    ],
)
def test_what_runs_under_the_daemon_is_told_of_the_users_python_alone(
    installed: Installed, told: dict[str, str]
) -> None:
    """And so is the runner, whatever its drivers run on."""
    daemon = daemon_bin.found()
    assert daemon is not None
    installed.runs(daemon, "run", **told)
    assert _seen(installed.project) == _all(**told)
    if sys.platform == "linux":
        assert _runner() == told


def test_a_python_the_login_shell_exports_is_the_users(
    installed: Installed, tmp_path: Path
) -> None:
    """Where whoever starts the daemon names none."""
    profile = f"export {NAMED}={sys.executable}"
    shell = _shell(tmp_path / "shell", profile)
    daemon = daemon_bin.found()
    assert daemon is not None
    installed.runs(daemon, "run", SHELL=shell)
    assert _seen(installed.project) == _all(**{NAMED: sys.executable})


_STARTS: dict[str, Callable[[Installed], list[str | Path]]] = {
    "a command": lambda at: [at.python, "-m", "hmz", "chat", "list"],
    "hmz-connector": lambda _: [connector_bin.found() or "", "stdio"],
    "the SDK": lambda at: [
        at.python,
        "-c",
        "from hmz.sdk._internal.reach import local; local.start()",
    ],
}


@pytest.mark.skipif(connector_bin.found() is None, reason="needs hmz-connector built")
@pytest.mark.parametrize("named", [None, "the user's"])
@pytest.mark.parametrize("route", _STARTS)
def test_an_agent_is_told_of_no_python_whoever_starts_the_daemon(
    installed: Installed, route: str, named: str | None
) -> None:
    """But of the one its user named."""
    told = {NAMED: str(installed.python)} if named else {}
    installed.runs(*_STARTS[route](installed), **told)
    assert _seen(installed.project) == _all(**told)
