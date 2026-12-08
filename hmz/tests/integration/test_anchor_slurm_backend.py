"""The `slurm` env backend hmz ships, opened by an `-e`, called through its host, for real.

Against the fake `sbatch`, `squeue`, `scancel`, `srun` and `sinfo` in `doubles_anchor`, put
first on `PATH` before the backend's host is started, so that the host runs them: a job is
submitted, waits in the queue for as long as the fake holds it there, and is cancelled when
the run gives it up; a runtime of one job refuses a second while the first waits; and a check
asks `sinfo`. Where this machine is linux, the job's node -- this machine -- is reached over a
real anchor too, and worked in.
"""

from __future__ import annotations

import asyncio
import logging
import sys
from typing import TYPE_CHECKING, Any

import pytest

from hmz.coganchor import settings
from hmz.coganchor.machines.slurm import jobs
from hmz.flows import CPUEnvMixin, Env, EnvCollection, ResourceUnmet
from hmz.runtime.backending.finding import named
from hmz.runtime.backending.hosting import hosted
from hmz.runtime.doing.runtimes import Runtimes
from hmz.runtime.flowing.declaring import env_roles
from hmz.runtime.flowing.environments import open_env, probe
from hmz.runtime.flowing.specs import EnvSpec, parse_envs
from tests.integration.doubles_anchor import Fakes, slurm

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from hmz.runtime.flowing.declaring import EnvRole

#: How long anything here may take before it is a hang.
PATIENCE = 60.0


class Box(Env, CPUEnvMixin):
    _cpu_count = 1


class Envs(EnvCollection):
    box: Box


def _role() -> EnvRole:
    (role,) = env_roles(Envs, globals(), {})
    return role


@pytest.fixture
def cluster(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Fakes]:
    """The fake cluster, and the backend's host started afresh to run its commands."""
    found = named("slurm")
    assert found is not None
    assert found.origin == "builtin"
    hosted(found).stop()
    made = slurm(tmp_path, monkeypatch)
    yield made
    hosted(found).stop()


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    held = tmp_path / "project"
    held.mkdir()
    return held


def _saved(**runtimes: dict[str, Any]) -> None:
    def change(kept: dict[str, Any]) -> None:
        kept.setdefault("runtimes", {})["slurm"] = runtimes

    settings.changes(change)


def _spec(said: str) -> EnvSpec:
    (spec,) = parse_envs([f"box={said}"])
    return spec


async def _until(seen: Any, within: float = PATIENCE) -> None:
    async with asyncio.timeout(within):
        while not seen():  # noqa: ASYNC110 -- what is waited for is another process's
            await asyncio.sleep(0.05)


async def test_a_run_given_up_on_while_its_job_waits_cancels_the_job(
    cluster: Fakes,
    workspace: Path,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    (tmp_path / "fake-slurm" / "pending").write_text("")
    _saved(hpc={"partition": "cpu", "max_jobs": 1, "made": "typed"})
    driver = open_env(_spec(f"slurm@hpc{workspace}"), _role())
    probing = asyncio.ensure_future(probe(driver))
    await _until(lambda: "is pending (Resources)" in caplog.text)
    (submitted,) = cluster.calls("sbatch")
    assert submitted[submitted.index("--partition") + 1] == "cpu"
    (job,) = jobs({"humanize.provider": "hpc"})

    second = open_env(_spec(f"slurm@hpc{workspace}"), _role())
    with pytest.raises(ResourceUnmet, match="has 1 of the 1 jobs it may"):
        await asyncio.wait_for(probe(second), PATIENCE)
    await second.close()

    await driver.close()
    probing.cancel()
    await asyncio.gather(probing, return_exceptions=True)
    await _until(lambda: [job.name] in cluster.calls("scancel"))
    await _until(lambda: not jobs())


async def test_a_check_asks_sinfo_through_the_backend(cluster: Fakes) -> None:
    del cluster
    runtimes = Runtimes()
    saved = runtimes.new("slurm", "hpc", {"partition": "cpu", "cpus": 2.0})

    said = await asyncio.to_thread(runtimes.check, saved)

    assert said.reached
    assert (said.cpus, said.memory, said.short) == (4.0, 8000 << 20, ())


@pytest.mark.skipif(
    sys.platform != "linux", reason="a job's node is linux, which this machine is not"
)
async def test_a_job_is_worked_in_over_its_anchor_and_cancelled_on_close(
    cluster: Fakes, workspace: Path
) -> None:
    driver = open_env(_spec(f"slurm{workspace}"), _role())
    await asyncio.wait_for(probe(driver), PATIENCE)
    status, out, _ = await driver.exec(["/bin/sh", "-c", "uname -s"], timeout=PATIENCE)
    assert (status, out.strip()) == (0, "Linux")
    await driver.write("note.txt", b"there\n")
    assert (workspace / "note.txt").read_bytes() == b"there\n"
    (job,) = jobs({"humanize.provider": "local"})
    assert any(argv[:1] == [f"--jobid={job.name}"] for argv in cluster.calls("srun"))

    await driver.close()

    await _until(lambda: not jobs())
    assert [job.name] in cluster.calls("scancel")
