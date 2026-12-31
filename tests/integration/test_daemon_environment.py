"""The environment a daemon and its hosts run in, and what `epic.start` checks before a host.

`hmz daemon serve` is run for real in a session of its own, so with no terminal, as a service
manager runs it. A flow in a host it started writes down the environment it was given by a
stand-in login shell or a real bash or tcsh account.
"""

from __future__ import annotations

import json
import os
import plistlib
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from hmz.cli.service import service
from hmz.sdk._internal import where
from hmz.sdk._internal.model import Refused
from hmz.sdk._internal.reach import local
from tests.support import daemons
from tests.support.doubles_daemon import (
    hosting,
    login_shell,
    project,
    until,
    written,
)
from tests.support.homes import BASES
from tests.support.kept import Settings

if TYPE_CHECKING:
    from collections.abc import Iterator

pytestmark = pytest.mark.timeout(90)

#: Writes down the environment its host gave it.
ENVIRON = """
import json
import os
from pathlib import Path

from hmz.flows import AgentCollection, EnvCollection, FlowParams, LocalEnv, flow


class Envs(EnvCollection):
    workspace: LocalEnv


@flow(agents=AgentCollection, envs=Envs, params=FlowParams, name="environ")
async def environ(task, *, agents, envs, params, ctx):
    # Written beside it and renamed into place: a test reads it once it has stopped the
    # daemon, which this flow's host can outlive.
    Path("environ.json.part").write_text(json.dumps(dict(os.environ)))
    Path("environ.json.part").replace("environ.json")
"""

#: A login profile that talks, sets `FOO` and puts a directory on `PATH`.
LOGIN_PROFILE = """
echo "a profile that talks"
FOO=bar
PATH="/opt/login/bin:$PATH"
export FOO PATH
export HUMANIZE_HOME="$HOME/profile" XDG_RUNTIME_DIR="$HOME"
export XDG_CONFIG_HOME="$HOME/config" XDG_CACHE_HOME="$HOME/cache"
export XDG_DATA_DIRS="$HOME/share" XDG_CONFIG_DIRS="$HOME/etc"
export TMPDIR="$HOME"
unset XDG_DATA_HOME XDG_STATE_HOME
"""


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    at = project(tmp_path, monkeypatch)
    # Offered as `@local/environ`, which a start may write down as the workspace's set-up.
    (at / ".hmz" / "flows").mkdir(parents=True)
    written(at / ".hmz" / "flows", "environ", ENVIRON)
    with hosting():
        yield at


@pytest.mark.parametrize(
    ("profile", "usable_runtime"),
    [("sh", True), ("sh", False), ("tcsh", True), ("bash", True)],
    ids=["sh-runtime", "sh-temp", "tcsh", "bash"],
)
def test_a_daemon_served_with_no_terminal_hands_its_hosts_the_login_shells_environment(
    workspace: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    profile: str,
    usable_runtime: bool,
) -> None:
    if profile == "sh":
        shell = login_shell(tmp_path / "login", profile=LOGIN_PROFILE)
    else:
        shell = shutil.which(profile)
        if shell is None:
            pytest.skip(f"{profile} is not installed")
        home = tmp_path / "home"
        home.mkdir()
        monkeypatch.setenv("HOME", str(home))
        if profile == "tcsh":
            (home / ".cshrc").write_text(
                'echo "a profile that talks"\nif ( $?prompt ) setenv RC_VALUE bar\n'
            )
            # With this Python's programs: a daemon built in a checkout has no `python3` beside
            # it, as an installed one has, and finds one by the `hmz` on `PATH`.
            ours = Path(sys.executable).parent
            (home / ".login").write_text(
                f'setenv FOO "$RC_VALUE"\nset path = ( /opt/login/bin "{ours}" )\n'
                'setenv XDG_DATA_DIRS "$HOME/share"\nsetenv XDG_CONFIG_DIRS "$HOME/etc"\n'
                'setenv TMPDIR "$HOME"\n'
            )
        else:
            (home / ".bash_profile").write_text(
                LOGIN_PROFILE
                + '\nlogin_function() { printf "from the profile"; }\nexport -f login_function\n'
            )
    runtime = os.environ["TMPDIR"] if usable_runtime else str(tmp_path / "missing")
    monkeypatch.setenv("XDG_RUNTIME_DIR", runtime)
    monkeypatch.setenv("XDG_CONFIG_DIRS", "/etc/xdg")
    monkeypatch.setenv("XDG_CACHE_HOME", "")
    monkeypatch.delenv("HUMANIZE_HOME", raising=False)
    monkeypatch.delenv("XDG_DATA_DIRS", raising=False)
    bare = {
        "PATH": daemons.path("/usr/bin", "/bin"),
        "SHELL": shell,
        # No index has the package of a checkout, of which the Python of a flow would be made.
        "HMZ_PYTHON": sys.executable,
        **{
            name: value
            for name, value in os.environ.items()
            if name in ("HOME", "TMPDIR")
            or name.startswith(("HUMANIZE_", "XDG_", "GIT_CONFIG_"))
        },
    }
    served = subprocess.Popen(
        [sys.executable, "-Pm", "hmz", "ctl", "run"],
        env=bare,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        start_new_session=True,
    )
    try:
        assert until(
            lambda: (
                where.held(where.at()).get("pid") == served.pid
                and (where.at() / where.SOCKET).exists()
            )
        )
        with local.attach("sdk", workspace=workspace) as link:
            link.start("@local/environ", "", budget={"cost": 1})
            assert until((workspace / "environ.json").exists)
    finally:
        served.terminate()
        assert served.wait(30) == 0

    given = json.loads((workspace / "environ.json").read_text())
    for name in (*BASES, "XDG_RUNTIME_DIR"):
        assert given[name] == bare[name]
    assert "HUMANIZE_HOME" not in given
    assert given["XDG_CONFIG_DIRS"] == f"{bare['HOME']}/etc"
    assert given["XDG_DATA_DIRS"] == f"{bare['HOME']}/share"
    assert given["TMPDIR"] == bare["HOME" if usable_runtime else "TMPDIR"]
    assert given["FOO"] == "bar"
    path = given["PATH"].split(os.pathsep)
    assert path[0] == "/opt/login/bin"
    assert {"/usr/local/bin", "/opt/homebrew/bin"} <= set(path)
    assert "SHLVL" not in given
    assert not any("a profile that talks" in one for one in given.values())
    if profile == "bash":
        answer = subprocess.check_output(
            [shell, "--noprofile", "--norc", "-c", "login_function"], env=given
        )
        assert answer == b"from the profile"


@pytest.mark.parametrize("system", ["linux", "darwin"])
def test_installed_service_keeps_the_installers_locations(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, system: str
) -> None:
    manager_config = tmp_path / "manager"
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", '/custom/space and "$HOME" \\%n & <config>')
    monkeypatch.setenv("XDG_CACHE_HOME", "")
    monkeypatch.delenv("HUMANIZE_HOME", raising=False)
    monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)
    # And the `PATH`, on which what the service starts is found (hmz-service(1)).
    expected = {name: os.environ[name] for name in (*BASES, "TMPDIR", "PATH")}
    absent = {"HUMANIZE_HOME", "XDG_RUNTIME_DIR"}
    program = tmp_path / 'hmz=tool ${HOME} %n "quoted"'
    program.write_text("#!/bin/sh\n")
    program.chmod(0o755)

    def manager(args: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        output = (
            f"XDG_CONFIG_HOME={manager_config}\n"
            if args[-1] == "show-environment"
            else ""
        )
        return subprocess.CompletedProcess(args, 0, output, "")

    with monkeypatch.context() as patch:
        patch.setattr(sys, "platform", system)
        patch.setattr(sys, "argv", [str(program)])
        patch.setattr(subprocess, "run", manager)
        assert service(["install"]) == 0

    if system == "linux":
        unit = (
            (manager_config / "systemd/user/hmz-daemon.service")
            .read_text()
            .splitlines()
        )
        start = next(
            line.removeprefix("ExecStart=")
            for line in unit
            if line.startswith("ExecStart=")
        )
        assert shlex.split(start) == [
            "/bin/sh",
            "-c",
            'exec "$$0" "$$@"',
            str(program).replace("%", "%%").replace("$", "$$"),
            "serve",
        ]
        assignments = [
            word
            for line in unit
            if line.startswith("Environment=")
            for word in shlex.split(line.removeprefix("Environment="))
        ]
        assert set(assignments) == {
            f"{key}={value.replace('%', '%%')}" for key, value in expected.items()
        }
        assert {
            name
            for line in unit
            if line.startswith("UnsetEnvironment=")
            for name in line.removeprefix("UnsetEnvironment=").split()
        } == absent
    else:
        job = plistlib.loads(
            (
                tmp_path / "Library/LaunchAgents/ai.humanfia.hmz.daemon.plist"
            ).read_bytes()
        )
        argv = job["ProgramArguments"]
        assert argv[-2:] == [str(program), "serve"]
        # Give the prefix a manager environment in which even the absent keys are set.
        env = (
            dict.fromkeys((*expected, *absent), "manager") | job["EnvironmentVariables"]
        )
        output = subprocess.check_output(
            [
                *argv[:-2],
                sys.executable,
                "-c",
                "import json, os; print(json.dumps(dict(os.environ)))",
            ],
            env=env,
        )
        given = json.loads(output)
        assert {key: given[key] for key in expected} == expected
        assert absent.isdisjoint(given)


def test_a_start_flows_check_refuses_is_refused_before_the_host_starts_anything(
    workspace: Path,
) -> None:
    with local.attach("sdk", workspace=workspace) as link:
        with pytest.raises(Refused) as refused:
            link.start("@local/environ", "", agents={"nobody": "nothing/at-all"})
        assert link.asked({"do": "status"})["run"] == 0
    assert "nobody" in str(refused.value)
    assert not (workspace / "environ.json").exists()


def test_a_start_remembering_writes_the_set_up_down_first(workspace: Path) -> None:
    with local.attach("sdk", workspace=workspace) as link:
        link.asked(
            {
                "do": "start",
                "flow": "@local/environ",
                "task": "",
                "budget": {"cost": 2},
                "remember": True,
            }
        )
        assert until((workspace / "environ.json").exists)
    assert Settings(workspace).budget("@local/environ")["cost"] == 2


def test_a_start_refused_leaves_the_set_up_there_was(workspace: Path) -> None:
    def start(cost: int) -> dict[str, object]:
        return {
            "do": "start",
            "flow": "@local/environ",
            "task": "",
            "budget": {"cost": cost},
            "remember": True,
        }

    with local.attach("sdk", workspace=workspace, slot="exec:5e7") as link:
        link.asked(start(2))
        assert until((workspace / "environ.json").exists)
        # Whichever refusal the first epic, going or ended by now, earns it.
        with pytest.raises(
            Refused, match=r"an exec host runs one epic|a flow is already running"
        ):
            link.asked(start(3))
    assert Settings(workspace).budget("@local/environ")["cost"] == 2
