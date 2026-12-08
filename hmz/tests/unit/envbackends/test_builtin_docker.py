"""Humanize's docker backend package, with docker and coganchor stood in for."""

from __future__ import annotations

import asyncio
import errno
import json
import os
import re
import shutil
import socket
import subprocess
from pathlib import Path
from typing import Any

import pydantic
import pytest

import hmz
from hmz.coganchor import machines
from hmz.coganchor.machines import Allocation, docker, store
from hmz.coganchor.transport import Endpoint
from hmz.envbackends import (
    CanSweep,
    EnvBackend,
    EnvConnectionError,
    EnvUnavailable,
    OpenRequest,
    ResourceUnmet,
    Sandbox,
    sharing,
)
from hmz.envbackends.builtin.docker.docker_backend import (
    IMAGE,
    TRACING,
    DockerBackend,
    DockerConfig,
    has_of,
)

GIB = 1 << 30


def _listing(devices: Any, kind: str = "") -> tuple[str, ...]:
    del kind
    return tuple(str(one) for one in devices)


@pytest.fixture(autouse=True)
def _here(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Lock files and mirrors under the test's own directory; endpoints read as written."""
    monkeypatch.setattr(hmz, "machine", lambda: tmp_path / "machine")
    monkeypatch.setattr(hmz, "state", lambda: tmp_path / "state")
    (tmp_path / "machine").mkdir()

    def daemon_of(endpoint: str, tls_dir: str = "") -> Endpoint:
        del tls_dir
        if endpoint == "ssh:nowhere":
            raise ValueError("ssh:nowhere: ssh host 'nowhere' not found")
        return Endpoint.parse(endpoint)

    monkeypatch.setattr(store, "daemon_of", daemon_of)
    monkeypatch.setattr(docker, "gpus_listed", _listing)
    monkeypatch.setattr(machines, "gpus_listed", _listing)


# ------------------------------------------------------------------------------ a runtime


def test_it_is_an_env_backend_that_sweeps() -> None:
    backend = DockerBackend()

    assert isinstance(backend, EnvBackend)
    assert isinstance(backend, CanSweep)
    assert backend.config is DockerConfig


def test_a_runtime_reads_as_the_store_has_always_kept_it() -> None:
    config = DockerConfig.model_validate(
        {
            "name": "gpubox",
            "endpoint": "tcp://gpubox:2376",
            "tls_dir": "~/certs",
            "image": "debian:13",
            "runtime": "nvidia",
            "run_args": ["--shm-size", "1g"],
            "name_prefix": "team-a",
            "cpus": 8,
            "memory": 32 * GIB,
            "gpus": [0, 1],
            "gpu_memory": 40 * GIB,
            "max_containers": 2,
            "made": "typed",
        }
    )

    assert config.gpus == ("0", "1")
    assert config.cpus == 8.0
    assert config.exec_options() == ()
    assert DockerConfig().endpoint == "local"


@pytest.mark.parametrize(
    ("said", "why"),
    [
        ({"endpoint": "ftp://x"}, "endpoint"),
        ({"tls_dir": "/c"}, "TLS certificates require a tcp://"),
        (
            {"container": "box", "image": "debian"},
            "starts none, so it cannot say an image",
        ),
        ({"container": "box", "cpus": 2}, "what it may hand out"),
        ({"exec_user": "me"}, "is not UID"),
        ({"exec_env": ["NOPE"]}, "is not NAME=VALUE"),
        ({"exec_wrapper": [""]}, "empty or two lines"),
        ({"runtime": "-x"}, "invalid OCI runtime"),
        ({"name_prefix": "-bad"}, "invalid name prefix"),
        ({"gpus": ["0", "0"]}, "duplicate GPU"),
        ({"cpus": -1}, "CPUs cannot be negative"),
        ({"made": "imported"}, "made"),
        ({"hosts": ["x"]}, "hosts"),
        ({"name": "no good"}, "invalid runtime name"),
    ],
)
def test_a_runtime_the_store_would_refuse_is_refused(
    said: dict[str, Any], why: str
) -> None:
    with pytest.raises(pydantic.ValidationError, match=why):
        DockerConfig.model_validate({"name": "box", **said})


def test_a_running_container_is_reached_as_its_runtime_says_to_run_in_it() -> None:
    config = DockerConfig(
        name="kept",
        container="build-box",
        exec_user="1000:1000",
        exec_env=("TMPDIR=/scratch/u 1",),
        exec_wrapper=("/usr/local/bin/limit", "64"),
    )

    assert config.exec_options() == (
        ("user", "1000:1000"),
        ("env", "TMPDIR=/scratch/u 1"),
        ("exec", "/usr/local/bin/limit"),
        ("exec", "64"),
    )


# ---------------------------------------------------------------------------- what is had


def test_docker_here_may_hand_out_all_its_daemon_has() -> None:
    has = has_of(
        DockerConfig(), {"NCPU": 8, "MemTotal": GIB, "DiscoveredDevices": ["0", "1"]}
    )

    assert has == sharing.Has(8.0, GIB, ("0", "1"))


def test_a_runtime_hands_out_what_it_says_and_its_daemons_for_what_is_zero() -> None:
    config = DockerConfig(cpus=4, gpus=("1",), gpu_memory=1 << 34, max_containers=3)

    has = has_of(config, {"NCPU": 16, "MemTotal": 64 * GIB, "DiscoveredDevices": []})

    assert has == sharing.Has(4.0, 64 * GIB, ("1",), 1 << 34, 3)


def test_only_a_gpu_that_answers_is_handed_out_by_the_name_it_answered_under() -> None:
    info = {"NCPU": 8, "MemTotal": GIB, "DiscoveredDevices": ["0", "1", "2"]}

    has = has_of(DockerConfig(), info, (("0", "GPU-a"), ("2", "GPU-c")))

    assert has.gpus == ("0", "2")
    assert has.bound == 3
    assert has.known["GPU-c"] == "2"


def test_a_daemon_listing_no_gpu_hands_out_those_that_answer_by_uuid() -> None:
    info: dict[str, Any] = {"NCPU": 8, "MemTotal": GIB, "DiscoveredDevices": []}

    has = has_of(DockerConfig(), info, (("0", "GPU-a"), ("1", "GPU-b")))

    assert has.gpus == ("GPU-a", "GPU-b")
    assert has.known["0"] == "GPU-a"


# ------------------------------------------------------------------------ bringing it up


class _Made:
    """docker's container, as coganchor would be told to bring one up."""

    made: list[dict[str, Any]]
    started: int
    stopped: int
    fails: BaseException | None = None

    def __init__(self, **said: Any) -> None:
        type(self).made.append(said)

    def create(self) -> _Made:
        return self

    def start(self) -> None:
        if self.fails is not None:
            raise self.fails
        type(self).started += 1

    def stop(self) -> None:
        type(self).stopped += 1


@pytest.fixture
def daemon(monkeypatch: pytest.MonkeyPatch) -> type[_Made]:
    """A docker daemon with 16 CPUs, 64 GiB and four GPUs, running one container of 4 CPUs."""

    class Made(_Made):
        made: list[dict[str, Any]] = []  # noqa: RUF012 -- one list per test
        started = 0
        stopped = 0

    def which(name: str, *_: Any, **__: Any) -> str | None:
        return f"/usr/bin/{name}" if name == "docker" else None

    def info(endpoint: str, seconds: float) -> dict[str, Any]:
        return {
            "NCPU": 16,
            "MemTotal": 64 * GIB,
            "DiscoveredDevices": ["0", "1", "2", "3"],
        }

    def allocations(endpoint: str, labels: Any, *, seconds: float) -> list[Allocation]:
        return [
            Allocation(
                "other", 4.0, None, (), {"humanize.pid": "42", "humanize.host": "h"}
            )
        ]

    def usable(endpoint: str, image: str, devices: Any, *, seconds: float) -> Any:
        return tuple((one, f"GPU-{one}") for one in devices)

    monkeypatch.setattr(shutil, "which", which)
    monkeypatch.setattr(machines, "info", info)
    monkeypatch.setattr(machines, "allocations", allocations)
    monkeypatch.setattr(machines, "gpus_usable", usable)
    monkeypatch.setattr(machines, "DockerConfig", Made)
    return Made


def _asked(**said: Any) -> OpenRequest:
    return OpenRequest.model_validate(
        {
            "name": "hmz-gpubox-trainer-0badc0de",
            "runtime": "gpubox",
            "role": "trainer",
            "workdir": "/srv/x",
            **said,
        }
    )


TRAINER: dict[str, Any] = {
    "cpu_count": 8,
    "memory": 32 * GIB,
    "gpu_count": 2,
    "gpu_memory": 40 * GIB,
    "image": "nvcr.io/nvidia/pytorch:25.01-py3",
    "needs": frozenset({"ptrace"}),
}


async def test_a_container_is_brought_up_with_its_share_and_labelled_with_it(
    daemon: type[_Made], tmp_path: Path
) -> None:
    config = DockerConfig(
        name="gpubox",
        endpoint="ssh://me@gpubox:2222",
        runtime="nvidia",
        run_args=("--shm-size", "1g"),
    )
    backend = DockerBackend()

    box = await backend.open(config, _asked(**TRAINER))
    again = await backend.open(config, _asked(**TRAINER))

    assert again == box
    (made,) = daemon.made
    assert made["image"] == TRAINER["image"]
    assert (made["cpus"], made["memory"], made["gpus"]) == (8.0, 32 * GIB, ("0", "1"))
    assert (made["workspace"], made["runtime"]) == ("/srv/x", "nvidia")
    assert re.fullmatch(r"humanize-gpubox-trainer-[0-9a-f]{8}", made["name"])
    assert made["run_args"] == (*TRACING, "--shm-size", "1g")
    labels = made["labels"]
    assert labels[sharing.PROVIDER] == "gpubox"
    assert labels[sharing.ROLE] == "trainer"
    assert labels[sharing.OWNER] == str(os.getuid())
    assert labels[sharing.PID] == str(os.getppid())
    assert labels[sharing.HOST] == socket.gethostname()
    assert daemon.started == 1
    assert box.target == f"docker://{made['name']}@ssh://me@gpubox:2222"
    assert box.workdir == "/srv/x"
    assert box.managed
    assert box.resources.model_dump() == {
        "cpu_count": 8,
        "memory": 32 * GIB,
        "gpu_count": 2,
        "gpu_memory": 0,
    }
    # Each GPU's memory is what the container sees: the runtime says nothing of it.
    assert box.resources.model_fields_set == {"cpu_count", "memory", "gpu_count"}
    assert box.mirrors == str(tmp_path / "state" / "envs" / "mirrors" / made["name"])


async def test_a_container_given_no_limit_has_what_it_sees(
    daemon: type[_Made],
) -> None:
    box = await DockerBackend().open(
        DockerConfig(), _asked(runtime="", role="box", needs=frozenset())
    )

    (made,) = daemon.made
    assert made["cpus"] is None
    assert made["image"] == IMAGE
    assert made["run_args"] == ()
    assert made["labels"][sharing.PROVIDER] == "local"
    assert re.fullmatch(r"humanize-local-box-[0-9a-f]{8}", made["name"])
    assert box.resources.model_fields_set == {"gpu_count", "gpu_memory"}
    serialized = Sandbox.model_validate(box.model_dump(mode="json", exclude_unset=True))
    assert serialized.resources.model_fields_set == {"gpu_count", "gpu_memory"}


async def test_a_runtime_naming_a_prefix_names_its_containers_after_it(
    daemon: type[_Made],
) -> None:
    config = DockerConfig(name="gpubox", name_prefix="team-a", exec_user="7")

    box = await DockerBackend().open(config, _asked())
    unnamed = await DockerBackend().open(config, _asked(name="other", role=""))

    first, second = daemon.made
    assert re.fullmatch(r"team-a-trainer-[0-9a-f]{8}", first["name"])
    assert re.fullmatch(r"team-a-[0-9a-f]{8}", second["name"])
    assert box.target == f"docker://{first['name']}?user=7"
    assert unnamed.target != box.target


async def test_a_role_asking_more_than_is_left_is_refused_and_starts_nothing(
    daemon: type[_Made],
) -> None:
    with pytest.raises(ResourceUnmet, match="6 of 10 CPUs free"):
        await DockerBackend().open(DockerConfig(name="box", cpus=10), _asked(**TRAINER))
    assert daemon.made == []


async def test_no_docker_here_is_said_before_anything_is_asked(
    daemon: type[_Made], monkeypatch: pytest.MonkeyPatch
) -> None:
    def which(*_: Any, **__: Any) -> None:
        return None

    monkeypatch.setattr(shutil, "which", which)

    with pytest.raises(EnvUnavailable, match="docker was not found"):
        await DockerBackend().open(DockerConfig(), _asked())


async def test_a_daemon_unreachable_as_written_is_unavailable(
    daemon: type[_Made],
) -> None:
    with pytest.raises(EnvUnavailable, match="docker@box: ssh:nowhere"):
        await DockerBackend().open(
            DockerConfig(name="box", endpoint="ssh:nowhere"), _asked()
        )


async def test_a_workdir_under_a_home_is_this_users_here_and_refused_elsewhere(
    daemon: type[_Made],
) -> None:
    box = await DockerBackend().open(DockerConfig(), _asked(workdir="~/repo"))

    assert box.workdir == str(await asyncio.to_thread(Path("~/repo").expanduser))
    with pytest.raises(EnvUnavailable, match="remote docker host"):
        await DockerBackend().open(
            DockerConfig(name="far", endpoint="tcp://far:2376"), _asked(workdir="~/x")
        )


@pytest.mark.parametrize(
    ("fails", "kind"),
    [
        (FileNotFoundError(2, "No such file", "docker"), EnvUnavailable),
        (RuntimeError("no such image"), EnvUnavailable),
        (OSError("daemon gone"), EnvConnectionError),
    ],
    ids=["no-program", "refused", "gone"],
)
async def test_a_container_that_would_not_start_says_why(
    daemon: type[_Made], fails: BaseException, kind: type[Exception]
) -> None:
    daemon.fails = fails

    with pytest.raises(kind):
        await DockerBackend().open(DockerConfig(), _asked())


async def test_a_daemon_that_cannot_be_asked_is_a_connection_error(
    daemon: type[_Made], monkeypatch: pytest.MonkeyPatch
) -> None:
    def refused(*_: Any, **__: Any) -> Any:
        raise OSError("connection refused")

    monkeypatch.setattr(machines, "info", refused)

    with pytest.raises(EnvConnectionError, match="could not connect to docker"):
        await DockerBackend().open(DockerConfig(), _asked())


def _inspected(found: list[dict[str, Any]], calls: list[list[str]]) -> Any:
    """Stands in for `subprocess.run`: `inspect` says `found`, and the rest say nothing."""

    def run(argv: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        said = [str(one) for one in argv]
        calls.append(said)
        out = json.dumps(found) if "inspect" in said else ""
        return subprocess.CompletedProcess(said, 0, out, "")

    return run


def _ours(**said: str) -> dict[str, str]:
    """The labels a container of this process's carries, with `said` over them."""
    return {
        sharing.OWNER: str(os.getuid()),
        sharing.PROVIDER: "local",
        sharing.HOST: socket.gethostname(),
        sharing.PID: str(os.getppid()),
        **said,
    }


@pytest.mark.parametrize(
    ("labels", "removed"),
    [
        (_ours(), True),
        (_ours(**{sharing.PID: str(os.getppid() + 1)}), False),
        (_ours(**{sharing.HOST: "elsewhere"}), False),
        (_ours(**{sharing.OWNER: str(os.getuid() + 1)}), False),
    ],
    ids=["ours", "another-process", "another-host", "another-user"],
)
async def test_a_daemon_that_does_not_answer_in_time_is_given_up_on_and_its_make_undone(
    daemon: type[_Made],
    monkeypatch: pytest.MonkeyPatch,
    labels: dict[str, str],
    removed: bool,
) -> None:
    daemon.fails = TimeoutError(errno.ETIMEDOUT, "docker did not answer within 600s")
    calls: list[list[str]] = []
    found: dict[str, Any] = {"Id": "cid-1", "Config": {"Labels": labels}}

    def run(argv: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        found["Name"] = "/" + daemon.made[0]["name"]
        return _inspected([found], calls)(argv, **kwargs)

    monkeypatch.setattr(subprocess, "run", run)

    with pytest.raises(
        EnvConnectionError, match=r"could not connect to docker: .*within 600s"
    ):
        await DockerBackend().open(DockerConfig(), _asked())

    assert calls[0][-4:] == ["inspect", "--type", "container", daemon.made[0]["name"]]
    assert [one[-3:] for one in calls[1:]] == (
        [["rm", "--force", "cid-1"]] if removed else []
    )


async def test_closing_takes_the_container_down_once(daemon: type[_Made]) -> None:
    backend = DockerBackend()
    box = await backend.open(DockerConfig(), _asked())

    await backend.close(box)
    await backend.close(box)

    assert daemon.stopped == 1


async def test_closing_one_another_process_brought_up_removes_it_by_name(
    daemon: type[_Made], monkeypatch: pytest.MonkeyPatch
) -> None:
    box = await DockerBackend().open(DockerConfig(), _asked())
    calls: list[list[str]] = []
    name = daemon.made[0]["name"]
    found = {"Id": "cid-9", "Name": f"/{name}", "Config": {"Labels": _ours()}}
    monkeypatch.setattr(subprocess, "run", _inspected([found], calls))

    await DockerBackend().close(box)

    assert calls[-1][-3:] == ["rm", "--force", "cid-9"]
    assert daemon.stopped == 0


async def test_a_cancelled_open_takes_down_what_came_up_regardless(
    daemon: type[_Made], monkeypatch: pytest.MonkeyPatch
) -> None:
    import threading

    let_go = threading.Event()
    starting = threading.Event()

    def start(self: _Made) -> None:
        starting.set()
        let_go.wait(5)
        type(self).started += 1

    monkeypatch.setattr(daemon, "start", start)
    opening = asyncio.ensure_future(DockerBackend().open(DockerConfig(), _asked()))
    await asyncio.to_thread(starting.wait, 5)

    opening.cancel()
    let_go.set()
    with pytest.raises(asyncio.CancelledError):
        await opening

    assert (daemon.started, daemon.stopped) == (1, 1)


# ------------------------------------------------------------- a running container it names


class _Running:
    """What `docker inspect` answers about the container, and what it was asked."""

    def __init__(self, status: int, out: str, err: str = "") -> None:
        self.status, self.out, self.err = status, out, err
        self.asked: list[list[str]] = []

    def __call__(
        self, argv: list[str], **kwargs: Any
    ) -> subprocess.CompletedProcess[str]:
        self.asked.append(argv)
        return subprocess.CompletedProcess(argv, self.status, self.out, self.err)


@pytest.fixture
def running(daemon: type[_Made], monkeypatch: pytest.MonkeyPatch) -> _Running:
    """A daemon whose container `build-box` is running, and nothing else may be asked."""
    inspected = _Running(0, "true\n")

    def allocations(*_: Any, **__: Any) -> list[Allocation]:
        raise AssertionError("a running container's runtime holds nothing to count")

    monkeypatch.setattr(subprocess, "run", inspected)
    monkeypatch.setattr(machines, "allocations", allocations)
    return inspected


KEPT = DockerConfig(
    name="kept",
    container="build-box",
    exec_user="1000:1000",
    exec_env=("TMPDIR=/scratch/u 1",),
    exec_wrapper=("/usr/local/bin/limit", "64"),
)


async def test_a_running_container_is_found_running_and_left_so(
    daemon: type[_Made], running: _Running
) -> None:
    backend = DockerBackend()

    one = await backend.open(KEPT, _asked(**TRAINER))
    two = await backend.open(KEPT, _asked(name="another"))
    await backend.close(one)

    assert daemon.made == []
    assert running.asked[0] == [
        "docker",
        "inspect",
        "--type",
        "container",
        "--format",
        "{{.State.Running}}",
        "build-box",
    ]
    assert (
        one.target
        == two.target
        == (
            "docker://build-box?user=1000:1000&env=TMPDIR=/scratch/u%201"
            "&exec=/usr/local/bin/limit&exec=64"
        )
    )
    assert not one.managed
    # What the container says it has, and nothing the role asked for of the runtime.
    assert "resources" not in one.model_fields_set
    # Two environments in one container, each in a mirror of its own.
    assert one.mirrors != two.mirrors
    assert Path(one.mirrors).name.startswith("build-box-")
    assert daemon.stopped == 0
    assert len(running.asked) == 2


@pytest.mark.parametrize(
    ("answer", "why"),
    [
        (
            (0, "false\n", ""),
            "cannot work in the container build-box: it is not running",
        ),
        (
            (1, "", "Error: No such container: build-box\n"),
            "cannot work in the container build-box: Error: No such container",
        ),
    ],
    ids=["stopped", "missing"],
)
async def test_a_running_container_that_is_not_is_unavailable(
    daemon: type[_Made],
    running: _Running,
    answer: tuple[int, str, str],
    why: str,
) -> None:
    running.status, running.out, running.err = answer

    with pytest.raises(EnvUnavailable, match=why):
        await DockerBackend().open(KEPT, _asked())
    assert daemon.made == []


# ------------------------------------------------------------------------------ sweeping


async def test_sweeping_takes_down_what_a_gone_process_left_and_its_mirrors(
    daemon: type[_Made], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    gone = Allocation("left", None, None, (), _ours(**{sharing.PID: "999999999"}))
    live = Allocation("live", None, None, (), _ours())
    theirs = Allocation(
        "theirs", None, None, (), _ours(**{sharing.HOST: "elsewhere", sharing.PID: "1"})
    )
    asked: list[Any] = []

    def allocations(endpoint: str, labels: Any, *, seconds: float) -> list[Allocation]:
        asked.append(labels)
        return [gone, live, theirs]

    def kill(pid: int, signal: int) -> None:
        if pid == 999999999:
            raise ProcessLookupError(pid)

    calls: list[list[str]] = []
    monkeypatch.setattr(machines, "allocations", allocations)
    monkeypatch.setattr(os, "kill", kill)
    monkeypatch.setattr(subprocess, "run", _inspected([], calls))
    mirrors = tmp_path / "state" / "envs" / "mirrors"
    (mirrors / "left" / "m").mkdir(parents=True)
    (mirrors / "live" / "m").mkdir(parents=True)

    await DockerBackend().sweep(DockerConfig(name="box"))

    assert asked == [{sharing.PROVIDER: "box"}]
    assert [one[-3:] for one in calls] == [["rm", "--force", "left"]]
    assert sorted(one.name for one in mirrors.iterdir()) == ["live"]


async def test_what_a_dead_run_left_holds_nothing_when_a_container_is_brought_up(
    daemon: type[_Made], monkeypatch: pytest.MonkeyPatch
) -> None:
    gone = Allocation("left", 8.0, None, (), _ours(**{sharing.PID: "999999999"}))

    def allocations(endpoint: str, labels: Any, *, seconds: float) -> list[Allocation]:
        return [gone]

    def kill(pid: int, signal: int) -> None:
        if pid == 999999999:
            raise ProcessLookupError(pid)

    calls: list[list[str]] = []
    monkeypatch.setattr(machines, "allocations", allocations)
    monkeypatch.setattr(os, "kill", kill)
    monkeypatch.setattr(subprocess, "run", _inspected([], calls))

    await DockerBackend().open(DockerConfig(name="box", cpus=10), _asked(**TRAINER))

    assert [one[-3:] for one in calls] == [["rm", "--force", "left"]]
    assert daemon.made[0]["cpus"] == 8.0


async def test_a_runtime_naming_a_running_container_sweeps_nothing(
    running: _Running,
) -> None:
    await DockerBackend().sweep(KEPT)

    assert running.asked == []


# ------------------------------------------------------------------------------ checking


def _answering(
    info: dict[str, Any], *more: tuple[int, str, str]
) -> tuple[list[list[str]], Any]:
    """`subprocess.run` answering `docker info` with `info`, then each of `more` in turn."""
    asked: list[list[str]] = []
    answers = [(0, json.dumps(info), ""), *more]

    def run(argv: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        asked.append(argv)
        status, out, err = answers.pop(0)
        return subprocess.CompletedProcess(argv, status, out, err)

    return asked, run


async def test_a_check_says_what_the_daemon_has_and_what_the_runtime_is_short_of(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    info: dict[str, Any] = {
        "ServerVersion": "29.1.0",
        "NCPU": 8,
        "MemTotal": 16 * GIB,
        "Runtimes": {"runc": {}, "nvidia": {}},
        "DefaultRuntime": "nvidia",
        "DiscoveredDevices": ["0", "1"],
    }
    _, run = _answering(info)
    monkeypatch.setattr(subprocess, "run", run)

    def usable(*_: Any, **__: Any) -> Any:
        return (("0", "GPU-a"),)

    monkeypatch.setattr(machines, "gpus_usable", usable)

    said = await DockerBackend().check(
        DockerConfig(name="box", cpus=12, gpus=("1",), runtime="kata")
    )

    assert said.ok
    assert said.resources is not None
    assert (said.resources.cpu_count, said.resources.memory) == (8, 16 * GIB)
    assert said.details["version"] == "29.1.0"
    assert said.details["runtimes"] == ["nvidia", "runc"]
    assert said.details["gpus"] == ["0", "1"]
    assert said.details["usable"] == ["0"]
    assert said.details["short"] == [
        "it is to hand out 12 CPUs and has 8",
        "GPU 1 does not answer",
        "it has no OCI runtime kata",
    ]


async def test_a_check_of_a_daemon_that_does_not_answer_says_why(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def run(argv: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(argv, 1, "", "Cannot connect\n")

    monkeypatch.setattr(subprocess, "run", run)

    said = await DockerBackend().check(DockerConfig())

    assert (said.ok, said.message) == (False, "Cannot connect")


async def test_a_check_of_a_running_container_asks_whether_it_runs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    info = {"ServerVersion": "29.1.0", "NCPU": 4, "MemTotal": GIB}
    asked, run = _answering(info, (0, "false\n", ""))
    monkeypatch.setattr(subprocess, "run", run)

    said = await DockerBackend().check(KEPT)

    assert (said.ok, said.message) == (False, "the container build-box is not running")
    assert asked[1][-1] == "build-box"


async def test_a_check_of_a_runtime_unreachable_as_written_says_why() -> None:
    said = await DockerBackend().check(DockerConfig(name="x", endpoint="ssh:nowhere"))

    assert not said.ok
    assert "nowhere" in said.message
