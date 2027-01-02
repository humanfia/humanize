"""The project settings of a folder, which start nothing until the user trusts them as they are.

Each run is a real `python -m hmz run` of a flow whose one agent is the stand-in `claude`, in a
repository of the test's own; each trust is a real `hmz env trust`.

protocol/daemon/behavior.md: REQ-DAEMON-168; protocol/cli/hmz-env.1.scd: *trust*, *distrust*.
"""

from __future__ import annotations

import json
import subprocess
import sys
from typing import TYPE_CHECKING

import pytest

from hmz.sdk import Refused
from hmz.sdk.client import Client
from tests.support.doubles_core import AGENT, hmz_run, install, started, write_flow

if TYPE_CHECKING:
    from pathlib import Path

#: Every run here is held by a daemon of the test's own.
pytestmark = pytest.mark.usefixtures("daemon")

#: A flow that says its task to its one agent, once.
ONCE = """
from hmz.flows import Agent, AgentCollection, EnvCollection, FlowParams, flow


class Agents(AgentCollection):
    role: Agent


@flow(agents=Agents, envs=EnvCollection, params=FlowParams)
async def once(task, *, agents, envs, params, ctx):
    role = agents["role"]
    return await role.run(task, session=await role.spawn())
"""

#: The file and setting the refusal names.
NAMED = ".claude/settings.json: hooks.*.*.hooks.*"


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A repository the runs are started in, with the flow beside it."""
    project = install(tmp_path, monkeypatch)
    (project / ".git").mkdir()
    write_flow(tmp_path / "flows", "once", ONCE)
    return project


def _hooked(project: Path, command: str = "true") -> None:
    hooks = {"Stop": [{"hooks": [{"type": "command", "command": command}]}]}
    (project / ".claude").mkdir(exist_ok=True)
    (project / ".claude" / "settings.json").write_text(json.dumps({"hooks": hooks}))


def _runs(project: Path, task: str = "hi") -> subprocess.CompletedProcess[str]:
    flow = str(project.with_name("flows") / "once")
    argv = ("-f", flow, "-a", f"role={AGENT}", "-p", "budget.duration=1m", task)
    return hmz_run(*argv)


def _trusts(*argv: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "hmz", "env", *argv],
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
        timeout=120,
        check=False,
    )


def _refused(ran: subprocess.CompletedProcess[str], project: Path) -> None:
    assert ran.returncode != 0, ran.stdout
    assert NAMED in ran.stderr, ran.stderr
    assert f"hmz env trust {project.resolve()}" in ran.stderr, ran.stderr


def test_req_daemon_168_a_hook_in_a_repository_not_trusted_starts_nothing(
    tmp_path: Path, project: Path
) -> None:
    _hooked(project)

    _refused(_runs(project), project)

    assert started(tmp_path) == []


def test_req_daemon_168_trusted_it_runs_and_changed_it_is_refused_again(
    tmp_path: Path, project: Path
) -> None:
    _hooked(project)
    _refused(_runs(project), project)

    trusted = _trusts("trust", str(project))

    assert trusted.returncode == 0, trusted.stderr
    assert trusted.stdout.splitlines() == [f"Trusted {project.resolve()}", f"  {NAMED}"]
    ran = _runs(project)
    assert ran.returncode == 0, ran.stderr
    assert ran.stdout.strip().splitlines()[-1] == "did: hi"
    count = len(started(tmp_path))
    assert count > 0

    _hooked(project, "echo changed")

    _refused(_runs(project), project)
    assert len(started(tmp_path)) == count
    # Trusted again, and then no more: refused once more.
    assert _trusts("trust", str(project)).returncode == 0
    assert _runs(project).returncode == 0
    distrusted = _trusts("distrust", str(project))
    assert distrusted.returncode == 0, distrusted.stderr
    _refused(_runs(project), project)


def test_req_daemon_168_a_repository_without_such_settings_is_let_be(
    tmp_path: Path, project: Path
) -> None:
    (project / ".claude").mkdir()
    (project / ".claude" / "settings.json").write_text(json.dumps({"model": "x"}))

    ran = _runs(project)

    assert ran.returncode == 0, ran.stderr
    assert ran.stdout.strip().splitlines()[-1] == "did: hi"
    assert started(tmp_path) != []


def test_req_daemon_168_trusting_a_folder_that_is_not_there_is_refused(
    project: Path,
) -> None:
    with Client.local() as hmz, pytest.raises(Refused) as refused:
        hmz.folders.trust(str(project / "gone"))

    assert refused.value.code == 404
