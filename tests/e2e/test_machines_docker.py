"""The coding task, its agent working in a container on docker, or in a task on a swarm.

The daemon is docker's default here, written down as a runtime of the test's own; the swarm is
the one this machine manages, its task pinned to this node, where the workspace is. Each skips,
saying why, off Linux, or without a daemon running that holds `python:3.12-slim`, or a swarm.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from tests.e2e.doubles_machines import (
    contained,
    done,
    held,
    hmz,
    holds_image,
    managed,
    run,
)

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.timeout(1800)


@pytest.fixture
def daemon() -> None:
    """A docker daemon holding the image, an agent supervisable here, or a skip."""
    holds_image()


@pytest.fixture
def node(daemon: None) -> str:
    """This node, a manager of the active swarm it is in, or a skip."""
    return managed()


def test_an_agent_codes_in_a_docker_container(
    daemon: None, workspace: Path, tmp_path: Path
) -> None:
    before = held("ps", "--all")
    runtimes = hmz(tmp_path / "here").runtimes
    # Where the harness runs is the flow's choice now, not a runtime setting: this relies on
    # the flow putting it on this machine.
    runtimes.add(runtimes.new("docker", "box"))

    seen = run(tmp_path, workspace, f"docker@box{workspace}")

    done(workspace)
    contained(seen)
    assert held("ps", "--all") == before, "the container was left behind"


def test_an_agent_codes_in_a_swarm_task(
    node: str, workspace: Path, tmp_path: Path
) -> None:
    before = held("service", "ls")
    runtimes = hmz(tmp_path / "here").runtimes
    # Where the harness runs is the flow's choice now, not a runtime setting: this relies on
    # the flow putting it on this machine.
    runtimes.add(runtimes.new("swarm", "hive", {"constraints": [f"node.id=={node}"]}))

    seen = run(tmp_path, workspace, f"swarm@hive{workspace}")

    done(workspace)
    contained(seen)
    assert held("service", "ls") == before, "the service was left behind"
