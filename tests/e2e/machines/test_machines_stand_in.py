"""The coding task done by a stand-in `claude` on a real container, swarm task and ssh host.

The stand-in runs here and what it runs lands on the machine, as a signed-in CLI's commands do
in `tests/e2e/test_machines_*.py`: it writes the functions the sample project wants, and the
name of the machine it wrote them on. Each skips, saying why, where the machine is not here:
no docker daemon holding `python:3.12-slim`, no swarm this machine manages, or no `localhost`
that ssh reaches without a password.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest

from tests.e2e.doubles_machines import (
    contained,
    done,
    held,
    hmz,
    holds_image,
    localhost,
    managed,
    run,
)
from tests.support.doubles_core import AGENT, install, priced

if TYPE_CHECKING:
    from pathlib import Path

    from tests.e2e.doubles_machines import Seen

pytestmark = pytest.mark.timeout(600)

#: What the stand-in runs, as one script: the task, and where it was.
_DOES = """
sed -i '/^def median/,$d' stats.py
cat >> stats.py <<'PY'
def median(values: list[float]) -> float:
    if not values:
        raise ValueError("median of nothing")
    kept, half = sorted(values), len(values) // 2
    return kept[half] if len(values) % 2 else (kept[half - 1] + kept[half]) / 2


def mode(values: list[float]) -> float:
    if not values:
        raise ValueError("mode of nothing")
    return min(set(values), key=lambda one: (-values.count(one), one))
PY
echo "$(hostname) ssh=${SSH_CONNECTION:+yes}" > where.txt
"""


@pytest.fixture
def codes(tmp_path: Path, workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The stand-in, the only agent on `PATH`."""
    install(tmp_path, monkeypatch)
    priced()


def _coded(tmp_path: Path, workspace: Path, env: str) -> Seen:
    """Has the stand-in do the task in `env`, and fails unless it did it there."""
    task = f"run: {json.dumps([['sh', '-c', _DOES]])}"
    seen = run(tmp_path, workspace, env, agent=AGENT, task=task)
    done(workspace)
    ssh = "yes" if seen.ssh else ""
    assert (workspace / "where.txt").read_text() == f"{seen.hostname} ssh={ssh}\n"
    return seen


def test_what_an_agent_runs_lands_in_a_docker_container(
    codes: None, workspace: Path, tmp_path: Path
) -> None:
    holds_image()
    before = held("ps", "--all")
    runtimes = hmz(tmp_path / "here").runtimes
    runtimes.add(runtimes.new("docker", "box"))

    contained(_coded(tmp_path, workspace, f"docker@box{workspace}"))

    assert held("ps", "--all") == before, "the container was left behind"


def test_what_an_agent_runs_lands_in_a_swarm_task(
    codes: None, workspace: Path, tmp_path: Path
) -> None:
    holds_image()
    node = managed()
    before = held("service", "ls")
    runtimes = hmz(tmp_path / "here").runtimes
    runtimes.add(runtimes.new("swarm", "hive", {"constraints": [f"node.id=={node}"]}))

    contained(_coded(tmp_path, workspace, f"swarm@hive{workspace}"))

    assert held("service", "ls") == before, "the service was left behind"


def test_what_an_agent_runs_lands_on_a_host_over_ssh(
    codes: None, workspace: Path, tmp_path: Path
) -> None:
    seen = _coded(tmp_path, workspace, f"{localhost()}{workspace}")

    assert seen.ssh, "the machine was not reached over ssh"
