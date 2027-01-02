"""A job of a Slurm cluster held for an environment, from its `sbatch` to its `scancel`.

Against the fake `sbatch`, `squeue`, `scancel` and `srun` in `doubles_anchor`, whose one node
is this machine: the job really runs here.
"""

from __future__ import annotations

import sys
import time
from typing import TYPE_CHECKING

import pytest

from slurm_driver.job import JobConfig, jobs
from tests.support.doubles_anchor import Fakes, slurm

if TYPE_CHECKING:
    from pathlib import Path


pytestmark = pytest.mark.skipif(
    sys.platform != "linux", reason="a job's node is linux, which this machine is not"
)


@pytest.fixture
def cluster(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Fakes:
    return slurm(tmp_path, monkeypatch)


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    held = tmp_path / "project"
    held.mkdir()
    (held / "a.txt").write_text("a")
    return held


def _gone(within: float = 10.0) -> bool:
    began = time.monotonic()
    while time.monotonic() - began < within:
        if not jobs():
            return True
        time.sleep(0.1)
    return False


def _config(workspace: Path) -> JobConfig:
    return JobConfig(
        workspace=str(workspace),
        partition="cpu",
        cpus=2,
        memory=1 << 30,
        labels={"humanize.provider": "hpc"},
    )


def test_a_job_is_submitted_held_and_cancelled(cluster: Fakes, workspace: Path) -> None:
    machine = _config(workspace).create()

    job = machine.submit()
    try:
        until = time.monotonic() + 30
        while (seen := machine.poll()) is None or seen[0] != "RUNNING":
            assert time.monotonic() < until, seen
            time.sleep(0.05)
        (held,) = jobs({"humanize.provider": "hpc"})
        assert (held.name, held.cpus, held.memory) == (job, 2.0, 1 << 30)
        (submitted,) = cluster.calls("sbatch")
        assert submitted[submitted.index("--partition") + 1] == "cpu"
        assert submitted[submitted.index("--wrap") + 1] == "exec sleep 2147483647"
        assert submitted[submitted.index("--chdir") + 1] == str(workspace)
        assert cluster.calls("srun") == []
    finally:
        machine.stop()

    assert _gone()
    assert cluster.calls("scancel") == [[job]]
