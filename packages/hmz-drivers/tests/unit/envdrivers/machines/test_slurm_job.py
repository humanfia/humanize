from __future__ import annotations

import os
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qsl

import pytest

from hmz.envdrivers.sharing import CPUS, GPUS, MEMORY
from slurm_driver.job import Job, JobConfig, jobs

if TYPE_CHECKING:
    from .doubles_machines import Runs


def after(argv: list[str], flag: str) -> list[str]:
    return [argv[at + 1] for at, one in enumerate(argv[:-1]) if one == flag]


def queued(
    job: str, state: str, *, reason: str = "None", comment: str = "", node: str = ""
) -> str:
    return f"{job}|{state}|{reason}|{comment or '(null)'}|{node}\n"


def a_cluster(runs: Runs, job: str = "42") -> None:
    """`sbatch` taking job `job`."""
    runs.on("sbatch", out=f"{job}\n")


# ------------------------------------------------------------------------------ config


@pytest.mark.parametrize(
    "said",
    [
        {"workspace": "relative"},
        {"workspace": "/w", "cpus": 0},
        {"workspace": "/w", "memory": -5},
        {"workspace": "/w", "gpus": -1},
        {"workspace": "/w", "labels": {"a=b": "1"}},
    ],
)
def test_what_sbatch_would_refuse_is_refused_where_it_is_written(
    said: dict[str, Any],
) -> None:
    with pytest.raises(ValueError):  # noqa: PT011 -- each says why in its own words
        JobConfig(**said)


def test_a_setting_builds_a_machine_holding_no_job(runs: Runs) -> None:
    machine = JobConfig(workspace="/w").create()

    assert isinstance(machine, Job)
    assert machine.job == ""
    assert runs.calls == []


# -------------------------------------------------------------------------------- jobs


def test_a_cluster_running_nothing_of_ours_holds_nothing(runs: Runs) -> None:
    runs.on("squeue", "--me", out=queued("1", "RUNNING", comment="someone else's"))

    assert jobs() == []


def test_what_each_job_holds_is_read_off_its_comment(runs: Runs) -> None:
    ours = f"humanize={os.getuid()}&humanize.provider=hpc&{CPUS}=2&{MEMORY}=1024"
    runs.on(
        "squeue",
        "--me",
        out=queued("7", "PENDING", comment=ours)
        + queued("8", "RUNNING", comment=f"{ours}&{GPUS}=gpu%3D1")
        + queued("9", "COMPLETING", comment=ours)
        + queued("10", "RUNNING", comment=f"humanize=1&{CPUS}=two")
        + queued("11", "RUNNING", comment="humanize=1&humanize.provider=other"),
    )

    held = jobs({"humanize.provider": "hpc"})

    assert [(one.name, one.cpus, one.memory, one.gpus) for one in held] == [
        ("7", 2.0, 1024, ()),
        ("8", 2.0, 1024, ("gpu=1",)),
    ]
    assert held[0].labels["humanize.provider"] == "hpc"
    assert [one.name for one in jobs()] == ["7", "8", "10", "11"]
    assert jobs()[2].cpus is None


def test_a_cluster_that_could_not_be_asked_is_an_error(runs: Runs) -> None:
    runs.on("squeue", status=1, err="slurm_load_jobs error")

    with pytest.raises(OSError, match="slurm_load_jobs error"):
        jobs()


def test_a_cluster_that_did_not_answer_in_time_is_an_error(runs: Runs) -> None:
    runs.on("squeue", timeout=True)

    with pytest.raises(OSError, match="did not answer within 5s"):
        jobs(seconds=5)


# ----------------------------------------------------------------------------- a job


def test_a_job_is_submitted_as_asked(runs: Runs) -> None:
    a_cluster(runs)
    config = JobConfig(
        workspace="/srv/w",
        name="job-name",
        partition="cpu",
        account="team",
        qos="normal",
        time="1:00:00",
        cpus=2,
        memory=(1 << 30) + 1,
        gpus=1,
        constraint="a100",
        sbatch_args=("--exclusive",),
        labels={"team": "a", CPUS: "spoofed"},
    )
    machine = config.create()

    machine.submit()

    (made,) = runs.called("sbatch")
    assert after(made, "--job-name") == ["job-name"]
    assert after(made, "--chdir") == ["/srv/w"]
    assert after(made, "--export") == ["HOME,USER"]
    assert after(made, "--output") == [os.devnull]
    assert after(made, "--partition") == ["cpu"]
    assert after(made, "--account") == ["team"]
    assert after(made, "--qos") == ["normal"]
    assert after(made, "--time") == ["1:00:00"]
    assert after(made, "--constraint") == ["a100"]
    assert after(made, "--cpus-per-task") == ["2"]
    assert after(made, "--mem") == ["1025M"]
    assert after(made, "--gpus") == ["1"]
    assert after(made, "--nodes") == after(made, "--ntasks") == ["1"]
    assert made.index("--exclusive") < made.index("--cpus-per-task")
    assert dict(parse_qsl(after(made, "--comment")[0])) == {
        "team": "a",
        "humanize": str(os.getuid()),
        CPUS: "2",
        MEMORY: str((1 << 30) + 1),
        GPUS: "gpu=1",
    }
    assert after(made, "--wrap") == ["exec sleep 2147483647"]
    assert machine.job == "42"


def test_a_job_asking_for_nothing_takes_the_partitions_defaults(runs: Runs) -> None:
    a_cluster(runs)

    JobConfig(workspace="/w").create().submit()

    (made,) = runs.called("sbatch")
    for flag in ("--partition", "--account", "--time", "--cpus-per-task", "--mem"):
        assert flag not in made


def test_a_job_that_waits_and_then_runs_says_so(runs: Runs) -> None:
    runs.on("sbatch", out="42\n")
    runs.on("--jobs", "42").answers = [
        (0, queued("42", "PENDING", reason="Resources"), ""),
        (1, "", "slurm_load_jobs error: Socket timed out on send/recv operation"),
        (0, queued("42", "RUNNING", node="n7"), ""),
    ]
    machine = JobConfig(workspace="/w").create()
    machine.submit()

    assert machine.poll() == ("PENDING", "Resources", "")
    assert machine.poll() is None  # a controller that did not answer, to be asked again
    assert machine.poll() == ("RUNNING", "None", "n7")


@pytest.mark.parametrize(
    ("status", "out", "err", "match"),
    [
        (0, queued("42", "FAILED", reason="NonZeroExitCode"), "", "is failed before"),
        (0, "", "", "is gone before it ran"),
        (1, "", "slurm_load_jobs error: Invalid job id specified", "is gone before"),
    ],
)
def test_a_job_that_ended_before_it_ran_is_an_error(
    runs: Runs, status: int, out: str, err: str, match: str
) -> None:
    runs.on("sbatch", out="42\n")
    runs.on("--jobs", "42", status=status, out=out, err=err)
    machine = JobConfig(workspace="/w").create()
    machine.submit()

    with pytest.raises(RuntimeError, match=match):
        machine.poll()


def test_a_job_that_could_not_be_submitted_says_why(runs: Runs) -> None:
    runs.on("sbatch", status=1, err="Invalid account or account/partition combination")

    with pytest.raises(RuntimeError, match="Invalid account"):
        JobConfig(workspace="/w").create().submit()
    assert runs.called("scancel") == []


def test_no_sbatch_here_submits_nothing(runs: Runs) -> None:
    runs.absent.add("sbatch")

    with pytest.raises(FileNotFoundError, match="no sbatch"):
        JobConfig(workspace="/w").create().submit()
    assert runs.calls == []


def test_a_job_is_not_waited_for_and_is_submitted_once(runs: Runs) -> None:
    a_cluster(runs)
    machine = JobConfig(workspace="/w").create()

    assert machine.submit() == "42"
    assert machine.submit() == "42"
    assert runs.called("squeue") == []

    assert len(runs.called("sbatch")) == 1


def test_stopping_cancels_the_job_once(runs: Runs) -> None:
    a_cluster(runs)
    machine = JobConfig(workspace="/w").create()
    machine.submit()

    machine.stop()
    machine.stop()

    assert runs.called("scancel") == [["scancel", "42"]]
    assert machine.job == ""


def test_a_job_that_is_not_cancelled_is_told_of_and_cancelled_again(runs: Runs) -> None:
    a_cluster(runs)
    machine = JobConfig(workspace="/w").create()
    machine.submit()
    runs.on("scancel", status=1, err="Unable to contact slurm controller")

    assert "Unable to contact" in (machine.stop() or "")
    assert machine.job == "42"

    runs.on("scancel", status=1, err="Kill job error on job id 42: Invalid job id")
    assert machine.stop() is None
    assert machine.job == ""
    assert len(runs.called("scancel", "42")) == 2
