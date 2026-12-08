"""The built-in `swarm` env backend: a task of its own on a docker swarm, coganchor stood in for."""

from __future__ import annotations

import asyncio
import errno
import fcntl
import json
import os
import re
import shutil
import socket
import subprocess
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pydantic
import pytest

import hmz
from hmz.coganchor import machines
from hmz.coganchor.machines import Allocation, store
from hmz.coganchor.machines import swarm as coganchor_swarm
from hmz.coganchor.transport import Endpoint
from hmz.envbackends import (
    Check,
    EnvConnectionError,
    EnvUnavailable,
    OpenRequest,
    Resources,
    ResourceUnmet,
    Sandbox,
)
from hmz.envbackends.builtin.swarm.swarm_backend import (
    IMAGE,
    Share,
    SwarmBackend,
    SwarmConfig,
    shared,
)
from hmz.envbackends.sharing import HOST, OWNER, PID, PROVIDER, ROLE

GIB = 1 << 30


def Held(  # noqa: N802 -- stands in for the class it makes
    name: str,
    cpus: float | None = None,
    memory: int | None = None,
    labels: dict[str, str] | None = None,
) -> Allocation:
    """A service another run holds, as `services` reads one: pid 42 on `gpubox`'s."""
    return Allocation(
        name,
        cpus,
        memory,
        (),
        {PID: "42", HOST: "gpubox"} if labels is None else labels,
    )


# ------------------------------------------------------------------------- what is shared


def test_the_swarm_here_hands_out_whatever_its_nodes_have_room_for() -> None:
    share = shared(
        None, (64, 1 << 40, 0), [Held("x", cpus=99)], where="swarm", role="r"
    )

    assert share == Share(64.0, 1 << 40, 0)
    assert shared(None, (0, 0, 0), [], where="swarm", role="r") == Share(None, None, 0)


def test_a_runtime_hands_out_what_is_left_of_what_it_says() -> None:
    config = SwarmConfig(
        name="c", cpus=8, memory=16 * GIB, max_tasks=3, gpu_resource="NVIDIA-GPU"
    )

    share = shared(
        config,
        (4, 8 * GIB, 2),
        [Held("x", cpus=4)],
        where="swarm@c",
        role="r",
    )

    assert share == Share(4.0, 8 * GIB, 2)


def test_what_is_short_is_named_with_who_holds_it() -> None:
    config = SwarmConfig(name="c", cpus=8, memory=16 * GIB, max_tasks=1)

    with pytest.raises(ResourceUnmet) as raised:
        shared(
            config,
            (6, 12 * GIB, 1),
            [Held("hog", cpus=4, memory=8 * GIB)],
            where="swarm@c",
            role="worker",
        )

    said = str(raised.value)
    assert (
        "swarm@c runs 1 of the 1 tasks it may (one held by hog, pid 42 on gpubox)"
        in said
    )
    assert "4 of 8 CPUs free, and 'worker' asks for 6" in said
    assert "8 GiB of 16 GiB of memory free" in said
    assert "hands out no GPUs, and 'worker' asks for 1" in said


def test_the_swarm_here_hands_out_no_gpus() -> None:
    with pytest.raises(ResourceUnmet, match="gpu_resource"):
        shared(None, (0, 0, 1), [], where="swarm", role="r")


# --------------------------------------------------------------------------- the config


def test_a_runtime_is_read_as_it_was_always_written() -> None:
    config = SwarmConfig.model_validate(
        {
            "name": "c",
            "endpoint": "tcp://manager:2376",
            "image": "debian:13",
            "run_args": ["--init"],
            "cpus": 8,
            "memory": 16 * GIB,
            "gpu_resource": "NVIDIA-GPU",
            "constraints": ["node.labels.gpu==1"],
            "max_tasks": 2,
            "nodes": {"n1": "me@n1"},
            "made": "typed",
        }
    )

    assert (config.cpus, config.run_args, config.nodes) == (
        8.0,
        ("--init",),
        {"n1": "me@n1"},
    )
    assert SwarmConfig().endpoint == "local"


@pytest.mark.parametrize(
    ("said", "why"),
    [
        ({"endpoint": "broken"}, "is not a docker endpoint"),
        ({"tls_dir": "/certs"}, "require a tcp:// endpoint"),
        ({"image": "a b"}, "invalid image"),
        ({"run_args": ["\0"]}, "cannot contain newlines"),
        ({"cpus": -1}, "cannot be negative"),
        ({"max_tasks": -1}, "cannot be negative"),
        ({"gpu_resource": "has space"}, "invalid generic resource"),
        ({"constraints": ["nonsense"]}, "invalid constraint"),
        ({"constraints": ["node.role==x\ny"]}, "invalid constraint"),
        ({"nodes": {"-n": "gpu"}}, "invalid node host name"),
        ({"nodes": {"n1": "-oProxyCommand=x"}}, "is neither a saved ssh host"),
        ({"name_prefix": "_team"}, "invalid name prefix"),
        ({"name_prefix": "team/a"}, "invalid name prefix"),
        ({"name_prefix": "t" * 55}, "longer than 54 characters"),
        ({"made": "imported"}, "made must be typed"),
        ({"misspelt": 1}, "Extra inputs are not permitted"),
    ],
)
def test_a_runtime_written_wrong_is_refused(said: dict[str, Any], why: str) -> None:
    with pytest.raises(pydantic.ValidationError, match=re.escape(why)):
        SwarmConfig.model_validate({"name": "c", **said})


@pytest.mark.parametrize("prefix", ["t", "team-a", "Team_2", "t" * 54])
def test_a_name_prefix_is_kept_as_it_was_written(prefix: str) -> None:
    assert SwarmConfig(name="c", name_prefix=prefix).name_prefix == prefix


def test_a_swarm_takes_constraints_and_nodes_it_can_reach() -> None:
    config = SwarmConfig(
        name="sw",
        constraints=("node.labels.gpu == true", "node.role!=manager"),
        nodes={"n1": "gpu", "n2": "me@10.0.0.2:22"},
        gpu_resource="NVIDIA-GPU",
    )

    assert config.nodes == {"n1": "gpu", "n2": "me@10.0.0.2:22"}


# ------------------------------------------------------------------------ bringing it up


@dataclass(frozen=True)
class _Node:
    id: str = "node-2"
    hostname: str = "node-2"


@dataclass(frozen=True)
class _Placed:
    container: str
    daemon: str
    node: _Node = _Node()


def _free(provider: str) -> bool:
    """Whether the runtime is free for another run to ask it now: its lock is not held."""
    with (hmz.machine() / f".swarm.{provider}.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
        fcntl.flock(lock, fcntl.LOCK_UN)
        return True


class _Making:
    made: list[dict[str, Any]]
    stopped: int
    fails: BaseException | None = None
    refuses: BaseException | None = None
    #: What was done, and whether the runtime was free for another run as it was.
    done: list[tuple[str, bool]]

    def __init__(self, **said: Any) -> None:
        type(self).made.append(said)
        self.placed: _Placed | None = None
        self.provider = said["labels"][PROVIDER]

    def create(self) -> _Making:
        return self

    def submit(self) -> str:
        type(self).done.append(("submit", _free(self.provider)))
        if self.refuses is not None:
            raise self.refuses
        return "svc"

    def start(self) -> None:
        type(self).done.append(("start", _free(self.provider)))
        if self.fails is not None:
            raise self.fails
        self.placed = _Placed("task.1.abc", "ssh://node-2")

    def stop(self) -> None:
        type(self).stopped += 1


def _returning(value: Any) -> Any:
    def answer(*_: Any, **__: Any) -> Any:
        return value

    return answer


@pytest.fixture
def manager(monkeypatch: pytest.MonkeyPatch) -> type[_Making]:
    """A swarm manager here, running one service of 2 CPUs."""

    class Making(_Making):
        made: list[dict[str, Any]] = []  # noqa: RUF012 -- one list per test
        stopped = 0
        done: list[tuple[str, bool]] = []  # noqa: RUF012 -- one list per test

    def which(name: str, *_: Any, **__: Any) -> str | None:
        return f"/usr/bin/{name}" if name == "docker" else None

    def daemon_of(endpoint: str, tls_dir: str = "") -> Endpoint:
        del tls_dir
        return Endpoint.parse(
            endpoint
            if "://" in endpoint or endpoint == "local"
            else f"tcp://{endpoint}:2376"
        )

    monkeypatch.setattr(shutil, "which", which)
    monkeypatch.setattr(machines, "info", _returning({"Swarm": {}}))
    monkeypatch.setattr(coganchor_swarm, "swarm_of", _returning("node-1"))
    monkeypatch.setattr(
        coganchor_swarm, "services", _returning([Held("other", cpus=2)])
    )
    monkeypatch.setattr(machines, "SwarmConfig", Making)
    monkeypatch.setattr(store, "node_of", _same)
    monkeypatch.setattr(store, "daemon_of", daemon_of)
    return Making


def _same(via: str) -> str:
    return via


def _asked(**more: Any) -> OpenRequest:
    return OpenRequest(name="box-1", runtime="c", workdir="/srv/x", **more)


async def test_a_task_is_created_with_its_share_and_reached_where_it_landed(
    manager: type[_Making],
) -> None:
    config = SwarmConfig(
        name="c",
        cpus=8,
        gpu_resource="NVIDIA-GPU",
        constraints=("node.labels.gpu==1",),
        nodes={"node-2": "node-2.lan"},
        run_args=("--init",),
    )
    backend = SwarmBackend()
    lines: list[str] = []

    box = await backend.open(
        config,
        _asked(
            role="worker",
            cpu_count=4,
            memory=8 * GIB,
            gpu_count=1,
            needs=frozenset({"ptrace"}),
            labels={"team": "a", PID: "1"},
            progress=lines.append,
        ),
    )

    (made,) = manager.made
    assert (made["cpus"], made["memory"], made["generic"]) == (
        4.0,
        8 * GIB,
        (("NVIDIA-GPU", 1),),
    )
    assert made["image"] == IMAGE
    assert made["workspace"] == "/srv/x"
    assert made["constraints"] == ("node.labels.gpu==1",)
    assert made["nodes"] == {"node-2": "tcp://node-2.lan:2376"}
    assert (made["traced"], made["run_args"]) == (True, ("--init",))
    assert re.fullmatch(r"humanize-c-worker-[0-9a-f]{8}", made["name"])
    labels = made["labels"]
    assert (labels[PROVIDER], labels[ROLE], labels["team"]) == ("c", "worker", "a")
    assert (labels[HOST], labels[PID]) == (socket.gethostname(), str(os.getpid()))
    assert box.target.startswith("docker://task.1.abc@")
    assert box.workdir == "/srv/x"
    assert box.resources == Resources(cpu_count=4, memory=8 * GIB, gpu_count=1)
    assert box.resources.model_fields_set == {"cpu_count", "memory", "gpu_count"}
    assert len(lines) == 3
    assert await backend.open(config, _asked(role="worker")) is box

    await backend.close(box)
    await backend.close(box)
    assert manager.stopped == 1


async def test_a_task_asking_nothing_reserves_nothing_and_says_so(
    manager: type[_Making],
) -> None:
    box = await SwarmBackend().open(SwarmConfig(), _asked(image="debian:13"))

    (made,) = manager.made
    assert (made["cpus"], made["memory"], made["generic"]) == (None, None, ())
    assert made["image"] == "debian:13"
    assert made["labels"][PROVIDER] == "local"
    assert re.fullmatch(r"humanize-local-[0-9a-f]{8}", made["name"])
    assert box.resources.model_fields_set == {"gpu_count", "gpu_memory"}


async def test_a_service_is_created_under_the_name_its_runtime_prefixes(
    manager: type[_Making],
) -> None:
    config = SwarmConfig(name="c", name_prefix="team-a")

    await SwarmBackend().open(config, _asked(role="w"))

    (made,) = manager.made
    assert re.fullmatch(r"team-a-w-[0-9a-f]{8}", made["name"])


async def test_a_task_is_waited_for_with_its_runtime_let_go_of(
    manager: type[_Making],
) -> None:
    await SwarmBackend().open(SwarmConfig(), _asked())

    assert manager.done == [("submit", False), ("start", True)]


async def test_a_service_that_would_not_be_created_is_never_waited_for(
    manager: type[_Making],
) -> None:
    manager.refuses = RuntimeError("could not create a service of img")

    with pytest.raises(EnvUnavailable, match="swarm: could not create a service"):
        await SwarmBackend().open(SwarmConfig(), _asked())
    assert manager.done == [("submit", False)]


@pytest.mark.parametrize(
    ("host", "removed"),
    [("", True), ("elsewhere", False)],
    ids=["ours", "another-host"],
)
async def test_a_manager_that_does_not_create_in_time_is_given_up_on_and_its_make_undone(
    manager: type[_Making],
    monkeypatch: pytest.MonkeyPatch,
    host: str,
    removed: bool,
) -> None:
    manager.refuses = TimeoutError(errno.ETIMEDOUT, "docker did not answer within 600s")
    labels = {
        OWNER: str(os.getuid()),
        HOST: host or socket.gethostname(),
        PID: str(os.getpid()),
    }
    calls: list[list[str]] = []

    def run(argv: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        calls.append([str(one) for one in argv])
        name = manager.made[0]["name"]
        found = [{"ID": "svc-1", "Spec": {"Name": name, "Labels": labels}}]
        out = json.dumps(found) if "inspect" in argv else ""
        return subprocess.CompletedProcess(argv, 0, out, "")

    monkeypatch.setattr(subprocess, "run", run)

    with pytest.raises(
        EnvConnectionError, match=r"could not connect to swarm: .*within 600s"
    ):
        await SwarmBackend().open(SwarmConfig(), _asked())

    assert calls[0][-3:] == ["service", "inspect", manager.made[0]["name"]]
    assert [one[-3:] for one in calls[1:]] == (
        [["service", "rm", "svc-1"]] if removed else []
    )


async def test_a_task_no_node_took_is_a_resource_unmet(manager: type[_Making]) -> None:
    manager.fails = coganchor_swarm.Unplaced(
        "no suitable node (insufficient resources)"
    )

    with pytest.raises(ResourceUnmet, match="swarm@c: no suitable node"):
        await SwarmBackend().open(SwarmConfig(name="c"), _asked())


@pytest.mark.parametrize(
    ("fails", "kind"),
    [
        (FileNotFoundError(2, "No such file", "docker"), EnvUnavailable),
        (RuntimeError("image not found"), EnvUnavailable),
        (OSError("node unreachable"), EnvConnectionError),
    ],
    ids=["no-program", "refused", "gone"],
)
async def test_a_task_that_would_not_run_says_why(
    manager: type[_Making], fails: BaseException, kind: type[Exception]
) -> None:
    manager.fails = fails

    with pytest.raises(kind):
        await SwarmBackend().open(SwarmConfig(), _asked())


async def test_a_manager_that_manages_no_swarm_is_unavailable(
    manager: type[_Making], monkeypatch: pytest.MonkeyPatch
) -> None:
    def refused(told: Any, where: str) -> str:
        raise OSError(f"{where} manages no swarm")

    monkeypatch.setattr(coganchor_swarm, "swarm_of", refused)

    with pytest.raises(EnvUnavailable, match="manages no swarm"):
        await SwarmBackend().open(SwarmConfig(), _asked())
    assert manager.made == []


async def test_a_runtime_short_of_what_is_asked_creates_nothing(
    manager: type[_Making],
) -> None:
    with pytest.raises(ResourceUnmet, match="1 of the 1 tasks it may"):
        await SwarmBackend().open(SwarmConfig(name="c", max_tasks=1), _asked())
    assert manager.made == []


async def test_a_node_the_runtime_cannot_say_how_to_reach_is_unavailable(
    manager: type[_Making], monkeypatch: pytest.MonkeyPatch
) -> None:
    def nowhere(via: str) -> str:
        raise ValueError("names nothing")

    monkeypatch.setattr(store, "node_of", nowhere)

    with pytest.raises(EnvUnavailable, match="node n: names nothing"):
        await SwarmBackend().open(SwarmConfig(name="c", nodes={"n": "x"}), _asked())


async def test_a_workdir_under_home_is_this_machines_where_the_manager_is_here(
    manager: type[_Making],
) -> None:
    box = await SwarmBackend().open(
        SwarmConfig(), _asked().model_copy(update={"workdir": "~/x"})
    )

    assert box.workdir == str(Path.home() / "x")
    assert manager.made[0]["workspace"] == box.workdir


async def test_a_workdir_under_home_on_a_remote_swarm_is_refused(
    manager: type[_Making],
) -> None:
    config = SwarmConfig(name="c", endpoint="tcp://manager:2376")

    with pytest.raises(EnvUnavailable, match="must be an absolute path"):
        await SwarmBackend().open(
            config, _asked().model_copy(update={"workdir": "~/x"})
        )
    assert manager.made == []


async def test_a_task_opened_elsewhere_is_removed_by_its_handle(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[list[str]] = []

    def run(argv: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        calls.append([str(one) for one in argv])
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(subprocess, "run", run)
    handle = json.dumps({"service": "humanize-c-1", "endpoint": "local"})

    await SwarmBackend().close(Sandbox(handle=handle, target="x", workdir="/x"))
    await SwarmBackend().close(Sandbox(handle="not ours", target="x", workdir="/x"))

    assert [one[-3:] for one in calls] == [["service", "rm", "humanize-c-1"]]


async def test_a_sweep_removes_only_what_a_dead_run_here_left(
    manager: type[_Making], monkeypatch: pytest.MonkeyPatch
) -> None:
    ours = {OWNER: str(os.getuid()), HOST: socket.gethostname()}
    dead = Held("dead", labels={**ours, PID: str(2**22 + 12345)})
    live = Held("live", labels={**ours, PID: str(os.getpid())})
    theirs = Held("theirs", labels={OWNER: "0", HOST: "elsewhere", PID: "1"})
    monkeypatch.setattr(coganchor_swarm, "services", _returning([dead, live, theirs]))
    calls: list[list[str]] = []

    def run(argv: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        calls.append([str(one) for one in argv])
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setattr(os, "kill", _killing(str(2**22 + 12345)))

    await SwarmBackend().sweep(SwarmConfig(name="c"))

    assert [one[-3:] for one in calls] == [["service", "rm", "dead"]]


def _killing(gone: str) -> Any:
    def kill(pid: int, signal: int) -> None:
        del signal
        if str(pid) == gone:
            raise ProcessLookupError

    return kill


async def test_a_task_being_opened_twice_at_once_is_created_once(
    manager: type[_Making],
) -> None:
    backend = SwarmBackend()

    one, two = await asyncio.gather(
        backend.open(SwarmConfig(), _asked()), backend.open(SwarmConfig(), _asked())
    )

    assert one is two
    assert len(manager.made) == 1


async def test_a_task_given_up_while_it_waits_for_a_node_is_removed(
    manager: type[_Making], monkeypatch: pytest.MonkeyPatch
) -> None:
    landing = threading.Event()
    waiting = threading.Event()

    def start(self: _Making) -> None:
        waiting.set()
        landing.wait(10)
        self.placed = _Placed("task.1.abc", "ssh://node-2")

    monkeypatch.setattr(manager, "start", start)
    backend = SwarmBackend()
    opening = asyncio.ensure_future(backend.open(SwarmConfig(), _asked()))
    assert await asyncio.to_thread(waiting.wait, 10)

    opening.cancel()
    with pytest.raises(asyncio.CancelledError):
        await opening
    landing.set()
    for _ in range(500):
        if manager.stopped:
            break
        await asyncio.sleep(0.01)

    assert manager.stopped == 1
    # Asked again under that name, it is opened anew, not answered with the one removed.
    await backend.open(SwarmConfig(), _asked())
    assert len(manager.made) == 2


# ------------------------------------------------------------------------------ checking


@dataclass
class _Daemon:
    def docker(self, *args: str) -> list[str]:
        return ["docker", *args]

    def __str__(self) -> str:
        return "local"


@dataclass
class _Ready:
    hostname: str
    ready: bool = True
    cpus: float = 4.0
    memory: int = 100
    resources: tuple[str, ...] = ()


@pytest.fixture
def nodes(monkeypatch: pytest.MonkeyPatch) -> list[_Ready]:
    held: list[_Ready] = []

    def swarm_of(info: dict[str, Any], daemon: str) -> None:
        if info.get("Swarm") != "active":
            raise OSError("it manages no swarm")

    def listed(daemon: str, seconds: float) -> list[_Ready]:
        return held

    monkeypatch.setattr(coganchor_swarm, "swarm_of", swarm_of)
    monkeypatch.setattr(coganchor_swarm, "nodes", listed)
    monkeypatch.setattr(store, "daemon_of", _returning(_Daemon()))
    return held


def _answering(
    monkeypatch: pytest.MonkeyPatch, status: int, out: str, err: str = ""
) -> None:
    def run(argv: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(argv, status, out, err)

    monkeypatch.setattr(subprocess, "run", run)


def _info(**more: Any) -> str:
    return json.dumps({"ServerVersion": "27.0", **more})


async def test_a_swarm_is_held_up_against_the_nodes_that_take_a_task(
    monkeypatch: pytest.MonkeyPatch, nodes: list[_Ready]
) -> None:
    _answering(monkeypatch, 0, _info(Swarm="active"))
    nodes += [_Ready("a", resources=("gpu",)), _Ready("b"), _Ready("c", ready=False)]

    said = await SwarmBackend().check(
        SwarmConfig(name="c", cpus=4, memory=100, gpu_resource="gpu")
    )

    assert said == Check(
        ok=True,
        message="docker 27.0: a, b may take a task",
        resources=Resources(cpu_count=8, memory=200),
        details={"version": "27.0", "nodes": ["a", "b"], "short": []},
    )


async def test_a_swarm_short_of_everything_says_all_of_it(
    monkeypatch: pytest.MonkeyPatch, nodes: list[_Ready]
) -> None:
    _answering(monkeypatch, 0, _info(Swarm="active"))

    said = await SwarmBackend().check(
        SwarmConfig(name="c", cpus=1, memory=1, gpu_resource="gpu")
    )

    assert not said.ok
    assert said.resources == Resources(cpu_count=0, memory=0)
    assert said.message.split("; ") == [
        "none of its nodes may take a task",
        "it is to hand out 1 CPUs and has 0",
        "it is to hand out 1 bytes and has 0",
        "no node advertises gpu",
    ]


@pytest.mark.parametrize(
    ("status", "out", "err", "message"),
    [
        (0, _info(), "", "it manages no swarm"),
        (1, "", "refused", "refused"),
    ],
    ids=["no-swarm", "refused"],
)
async def test_a_swarm_that_is_none_or_does_not_answer_says_why(
    monkeypatch: pytest.MonkeyPatch,
    nodes: list[_Ready],
    status: int,
    out: str,
    err: str,
    message: str,
) -> None:
    _answering(monkeypatch, status, out, err)

    assert await SwarmBackend().check(SwarmConfig()) == Check(ok=False, message=message)
