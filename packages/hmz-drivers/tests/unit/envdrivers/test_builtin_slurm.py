"""The `slurm` env driver shipped with hmz, with the cluster and its job stood in for."""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import socket
import subprocess
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import pydantic
import pytest

import hmz.drivers._internal.places as _hmz_places
import slurm_driver
from hmz.envdrivers import (
    EnvConnectionError,
    EnvDriver,
    EnvUnavailable,
    OpenRequest,
    ResourceUnmet,
    Sandbox,
)
from hmz.envdrivers.sharing import CPUS, HOST, OWNER, PID, PROVIDER, ROLE
from slurm_driver import NAME, ClusterConfig, SlurmDriver

if TYPE_CHECKING:
    from pathlib import Path


@dataclass
class _Job:
    """A job `squeue` lists: its id and the labels in its comment."""

    name: str
    labels: dict[str, str] = field(default_factory=dict[str, str])


class _Slurm:
    """The job the driver submits, polls and cancels, standing in for its `Job`."""

    made: list[dict[str, Any]]
    states: list[tuple[str, str, str] | None]
    stopped: list[str]
    listed: list[_Job]
    refused: BaseException | None = None
    fails: BaseException | None = None

    def __init__(self, **said: Any) -> None:
        type(self).made.append(said)
        self.said = said
        self.job = ""

    def create(self) -> _Slurm:
        return self

    def submit(self) -> str:
        if self.refused is not None:
            raise self.refused
        self.job = "77"
        return self.job

    def poll(self) -> tuple[str, str, str] | None:
        if self.fails is not None:
            raise self.fails
        states = type(self).states
        return states.pop(0) if len(states) > 1 else states[0]

    def stop(self) -> None:
        if self.job:
            type(self).stopped.append(self.job)
        self.job = ""


@pytest.fixture
def cluster(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> type[_Slurm]:
    """A cluster this machine submits to, running one job of 2 CPUs of runtime `c`'s."""

    class Slurm(_Slurm):
        made: list[dict[str, Any]] = []  # noqa: RUF012 -- one list per test
        states: list[tuple[str, str, str] | None] = [("RUNNING", "None", "n1")]  # noqa: RUF012
        stopped: list[str] = []  # noqa: RUF012

    listed: list[_Job] = [_Job("5", {CPUS: "2", PROVIDER: "c"})]

    def jobs(labels: Any = None, *, seconds: float | None = None) -> list[_Job]:
        del labels, seconds
        return listed

    def which(name: str, *_: Any, **__: Any) -> str | None:
        return f"/usr/bin/{name}" if name in ("sbatch", "squeue") else None

    monkeypatch.setattr(shutil, "which", which)
    monkeypatch.setattr(slurm_driver, "jobs", jobs)
    monkeypatch.setattr(slurm_driver, "POLL", 0.0)
    monkeypatch.setattr(slurm_driver, "JobConfig", Slurm)
    monkeypatch.setattr(_hmz_places, "machine", lambda: tmp_path)
    monkeypatch.setattr(_hmz_places, "state", lambda: tmp_path / "state")
    Slurm.listed = listed
    return Slurm


def _req(**said: Any) -> OpenRequest:
    return OpenRequest(name="hmz-c-worker-1", machine="c", workdir="/srv/x", **said)


# ---------------------------------------------------------------------------- the runtime


def test_it_is_an_env_driver_whose_config_reads_a_runtime_as_it_was_written() -> None:
    config = ClusterConfig.model_validate(
        {
            "name": "c",
            "partition": "gpu",
            "time": "1-00:00",
            "run_args": ["--exclusive"],
            "cpus": 8,
            "memory": float(16 << 30),
            "max_jobs": 2,
            "max_wait": 600,
            "made": "typed",
        }
    )

    assert isinstance(SlurmDriver(), EnvDriver)
    assert (config.cpus, config.memory, config.run_args) == (
        8.0,
        16 << 30,
        ("--exclusive",),
    )
    assert config.model_json_schema()["properties"]["partition"]["label"] == "Partition"


@pytest.mark.parametrize(
    "said",
    [
        {"partition": "a b"},
        {"time": "soon"},
        {"constraint": "-x"},
        {"run_args": ["a\nb"]},
        {"cpus": -1},
        {"max_jobs": True},
        {"memory": "1G"},
        {"made": "imported"},
        {"host": "x"},
        {"pyton": "/opt/py"},
    ],
)
def test_a_runtime_sbatch_would_refuse_is_refused(said: dict[str, Any]) -> None:
    with pytest.raises(pydantic.ValidationError):
        ClusterConfig.model_validate({"name": "c", **said})


@pytest.mark.parametrize(
    "said",
    [
        {"python": "/usr/bin/python3", "via": "tcp"},
        {"python": "", "via": "srun"},
        {"python": "py3"},
        {"via": 7},
        {"via": None, "python": ["a\nb"]},
    ],
)
def test_a_runtime_saved_with_the_python_or_the_way_it_once_named_is_read_without_them(
    said: dict[str, Any],
) -> None:
    saved: dict[str, Any] = {"name": "c", "partition": "gpu", "cpus": 8.0}

    read = ClusterConfig.model_validate({**saved, **said})

    assert read == ClusterConfig.model_validate(saved)
    assert not {"python", "via"} & read.model_dump().keys()
    assert (
        not {"python", "via"} & ClusterConfig.model_json_schema()["properties"].keys()
    )
    assert ClusterConfig.model_validate_json(json.dumps({**saved, **said})) == read


def test_a_runtime_saying_what_none_ever_had_is_refused_naming_it_alone() -> None:
    with pytest.raises(pydantic.ValidationError) as raised:
        ClusterConfig.model_validate({"name": "c", "python": "/p", "pyton": "/p"})
    assert [one["loc"] for one in raised.value.errors()] == [("pyton",)]


# ------------------------------------------------------------------------ bringing one up


async def test_a_job_is_submitted_with_its_share_labelled_and_reached_where_it_runs(
    cluster: type[_Slurm], tmp_path: Path
) -> None:
    config = ClusterConfig(
        name="c",
        cpus=8,
        partition="cpu",
        account="team",
        qos="high",
        time="4:00:00",
        constraint="a100",
        max_wait=600,
        run_args=("--exclusive",),
    )
    told: list[str] = []
    req = _req(
        role="worker", cpu_count=4, memory=8 << 30, gpu_count=1, progress=told.append
    )

    box = await SlurmDriver().open(config, req)

    (made,) = cluster.made
    assert (made["cpus"], made["memory"], made["gpus"]) == (4, 8 << 30, 1)
    assert (made["partition"], made["account"], made["qos"], made["time"]) == (
        "cpu",
        "team",
        "high",
        "4:00:00",
    )
    assert (made["constraint"], made["sbatch_args"]) == ("a100", ("--exclusive",))
    labels = made["labels"]
    assert (labels[PROVIDER], labels[ROLE], labels[OWNER]) == (
        "c",
        "worker",
        str(os.getuid()),
    )
    # The process machines are opened for: the one the driver is imported into, this test's.
    assert (labels[HOST], labels[PID]) == (socket.gethostname(), str(os.getpid()))
    assert made["name"].startswith("humanize-c-worker-")
    assert labels[NAME] == "hmz-c-worker-1"
    assert (box.target, box.workdir) == ("slurm://77", "/srv/x")
    assert box.handle == f"77:{made['name']}"
    assert box.resources.model_fields_set == {"cpu_count", "memory", "gpu_count"}
    assert (box.resources.cpu_count, box.resources.memory, box.resources.gpu_count) == (
        4,
        8 << 30,
        1,
    )
    assert told[0] == "job 77 submitted to slurm@c, waiting for a node"
    assert told[-1] == "job 77 is running on n1"


async def test_asked_again_under_its_name_it_answers_the_same_job(
    cluster: type[_Slurm],
) -> None:
    driver = SlurmDriver()

    first = await driver.open(ClusterConfig(name="c"), _req())
    again = await driver.open(ClusterConfig(name="c"), _req())

    assert first == again
    assert len(cluster.made) == 1


async def test_the_clusters_defaults_ask_for_nothing_but_the_role(
    cluster: type[_Slurm], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    box = await SlurmDriver().open(
        ClusterConfig(), OpenRequest(name="n", machine="", workdir="~/x")
    )

    (made,) = cluster.made
    assert made["partition"] == ""
    assert (made["cpus"], made["memory"], made["gpus"]) == (None, None, 0)
    assert made["name"].startswith("humanize-local-")
    assert made["labels"][PROVIDER] == "local"
    assert made["workspace"] == str(tmp_path / "x")
    assert box.resources.model_fields_set == {"gpu_count", "gpu_memory"}


async def test_what_a_runtime_has_not_got_left_is_unmet_naming_who_holds_it(
    cluster: type[_Slurm],
) -> None:
    config = ClusterConfig(name="c", cpus=4, max_jobs=1)

    with pytest.raises(ResourceUnmet) as raised:
        await SlurmDriver().open(config, _req(role="worker", cpu_count=3))

    said = str(raised.value)
    assert "slurm@c has 1 of the 1 jobs it may (one held by 5)" in said
    assert "slurm@c has 2 of 4 CPUs free, and 'worker' asks for 3" in said
    assert cluster.made == []


async def test_a_job_waiting_is_told_and_cancelled_once_the_wait_is_over(
    cluster: type[_Slurm],
) -> None:
    cluster.states = [("PENDING", "Resources", ""), ("PENDING", "Priority", "")]
    told: list[str] = []

    with pytest.raises(
        ResourceUnmet, match="not given a node within 1s: it is pending"
    ):
        await SlurmDriver().open(
            ClusterConfig(name="c", max_wait=1), _req(progress=told.append)
        )

    assert "job 77 is pending (Resources)" in told
    assert cluster.stopped == ["77"]


async def test_a_job_is_asked_after_less_and_less_often_while_it_waits(
    cluster: type[_Slurm], monkeypatch: pytest.MonkeyPatch
) -> None:
    waiting = ("PENDING", "Priority", "")
    # A controller that did not answer once among them, which is asked again.
    cluster.states = [waiting, None, *[waiting] * 5, ("RUNNING", "None", "n1")]
    slept: list[float] = []

    async def sleep(seconds: float) -> None:
        slept.append(seconds)

    monkeypatch.setattr(slurm_driver, "POLL", 1.0)
    monkeypatch.setattr(slurm_driver.asyncio, "sleep", sleep)

    await SlurmDriver().open(ClusterConfig(name="c"), _req())

    assert [one for one in slept if one >= 1] == [1, 2, 4, 8, 10, 10, 10]


async def test_an_open_given_up_on_while_its_job_waits_cancels_the_job(
    cluster: type[_Slurm],
) -> None:
    cluster.states = [("PENDING", "Resources", "")]
    told: list[str] = []
    opening = asyncio.ensure_future(
        SlurmDriver().open(ClusterConfig(name="c"), _req(progress=told.append))
    )
    while not any("pending" in line for line in told):  # noqa: ASYNC110 -- told on a thread
        await asyncio.sleep(0.01)

    opening.cancel()
    with pytest.raises(asyncio.CancelledError):
        await opening

    assert cluster.stopped == ["77"]


@pytest.mark.parametrize(
    ("refused", "fails", "kind"),
    [
        (RuntimeError("Invalid account"), None, EnvUnavailable),
        (OSError("sbatch did not answer"), None, EnvConnectionError),
        (None, RuntimeError("job 77 is failed before it ran"), EnvUnavailable),
    ],
    ids=["refused", "silent", "failed"],
)
async def test_a_job_that_would_not_run_says_why(
    cluster: type[_Slurm],
    refused: BaseException | None,
    fails: BaseException | None,
    kind: type[Exception],
) -> None:
    cluster.refused, cluster.fails = refused, fails

    with pytest.raises(kind):
        await SlurmDriver().open(ClusterConfig(), _req())


async def test_no_sbatch_here_is_unavailable(
    cluster: type[_Slurm], monkeypatch: pytest.MonkeyPatch
) -> None:
    def which(*_: object, **__: object) -> None:
        return None

    monkeypatch.setattr(shutil, "which", which)

    with pytest.raises(EnvUnavailable, match="sbatch was not found"):
        await SlurmDriver().open(ClusterConfig(), _req())
    assert cluster.made == []


async def test_a_cluster_that_cannot_be_asked_is_a_connection_error(
    cluster: type[_Slurm], monkeypatch: pytest.MonkeyPatch
) -> None:
    def refused(*_: Any, **__: Any) -> Any:
        raise OSError("slurm_load_jobs error")

    monkeypatch.setattr(slurm_driver, "jobs", refused)

    with pytest.raises(EnvConnectionError, match="slurm_load_jobs"):
        await SlurmDriver().open(ClusterConfig(), _req())
    assert cluster.made == []


# -------------------------------------------------------------------- taking them down


def _scancels(monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    ran: list[list[str]] = []

    def run(argv: list[str], **_: Any) -> Any:
        ran.append(argv)
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(subprocess, "run", run)
    return ran


async def test_closing_cancels_the_job(monkeypatch: pytest.MonkeyPatch) -> None:
    ran = _scancels(monkeypatch)

    await SlurmDriver().close(
        Sandbox(handle="77:humanize-c-1", target="slurm://77", workdir="/x")
    )

    assert ran == [["scancel", "77"]]


async def test_a_job_left_by_a_run_that_is_gone_is_swept(
    cluster: type[_Slurm], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    ours = {OWNER: str(os.getuid()), HOST: socket.gethostname()}
    cluster.listed[:] = [
        _Job("13", {**ours, PID: "999999999", NAME: "humanize-c-gone"}),
        _Job("14", {**ours, PID: str(os.getpid())}),
        _Job("15", {PID: "999999999", HOST: "elsewhere"}),
    ]
    mirrors = tmp_path / "state" / "envs" / "mirrors" / "humanize-c-gone"
    mirrors.mkdir(parents=True)
    ran = _scancels(monkeypatch)

    await SlurmDriver().sweep(ClusterConfig(name="c"))

    assert ran == [["scancel", "13"]]
    assert not mirrors.exists()


# ------------------------------------------------------------------------------ checking


def _sinfo(monkeypatch: pytest.MonkeyPatch, nodes: str) -> None:
    def run(argv: list[str], **_: Any) -> Any:
        out = "slurm 23.11.4\n" if "--version" in argv else nodes
        return subprocess.CompletedProcess(argv, 0, out, "")

    monkeypatch.setattr(subprocess, "run", run)


async def test_a_check_counts_the_nodes_that_may_take_a_job(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _sinfo(monkeypatch, "n1|8|16000|idle\nn2|8|16000|mix\nn3|8|16000|down*\n")

    said = await SlurmDriver().check(ClusterConfig(name="c", partition="cpu"))

    assert said.ok
    assert said.message == "Slurm 23.11.4; 2 nodes may take a job: n1, n2"
    assert said.details == {"version": "23.11.4", "nodes": ["n1", "n2"], "short": []}
    assert said.resources is not None
    assert (said.resources.cpu_count, said.resources.memory) == (16, 32000 << 20)


async def test_a_check_says_what_a_runtime_is_short_of(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _sinfo(monkeypatch, "n1|8|16000|drain\n")

    said = await SlurmDriver().check(ClusterConfig(name="c", partition="gpu", cpus=4))

    assert not said.ok
    assert said.message == (
        "no node of partition gpu may take a job; it is to hand out 4 CPUs and has 0"
    )
    assert said.details["short"] == [
        "no node of partition gpu may take a job",
        "it is to hand out 4 CPUs and has 0",
    ]
    assert said.resources is not None
