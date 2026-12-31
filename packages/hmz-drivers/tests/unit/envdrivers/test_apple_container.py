"""Apple's `container` as an env driver, with `container` and coganchor's machine stood in for."""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import socket
import subprocess
from pathlib import Path
from typing import Any

import pydantic
import pytest

from hmz.coganchor import machines
from hmz.coganchor.machines import apple_container as coganchor_apple
from hmz.envdrivers import (
    CanSweep,
    Check,
    EnvConnectionError,
    EnvDriver,
    EnvUnavailable,
    OpenRequest,
    Resources,
    ResourceUnmet,
    sharing,
)
from hmz.envdrivers.builtin.apple_container.apple_container_driver import (
    IMAGE,
    TRACING,
    AppleContainerDriver,
    ContainerConfig,
)
from hmz.envdrivers.sharing import (
    Allocation,
)

WORK = "/Users/me/repo"

#: How coganchor lists containers, which :class:`Mac` stands in for.
ALLOCATIONS = coganchor_apple.allocations


def _asked(**said: Any) -> OpenRequest:
    return OpenRequest.model_validate(
        {"name": "hmz-mac-builder-1", "runtime": "mac", "workdir": WORK, **said}
    )


def _nowhere(*_: object, **__: object) -> None:
    """`shutil.which` on a machine without the program."""


def _mac(said: object) -> tuple[float, int]:
    """What `capacity` reads off a Mac of 10 CPUs and 32 GiB."""
    del said
    return 10.0, 32 << 30


# ------------------------------------------------------------------------ the runtime


def test_a_runtime_reads_as_it_always_was_written() -> None:
    read = ContainerConfig.model_validate(
        {
            "name": "mac",
            "image": "alpine:3",
            "run_args": ["--dns", "1.1.1.1"],
            "cpus": 4,
            "memory": 8.0 * (1 << 30),
            "max_containers": 2,
            "made": "typed",
        }
    )

    assert (read.cpus, read.memory, read.max_containers) == (4.0, 8 << 30, 2)
    assert read.run_args == ("--dns", "1.1.1.1")
    assert ContainerConfig() == ContainerConfig(name="", image="", cpus=0, memory=0)


@pytest.mark.parametrize(
    "said",
    [
        {"image": "two words"},
        {"run_args": ["one\nline"]},
        {"run_args": "--dns"},
        {"cpus": -1},
        {"cpus": "4"},
        {"memory": True},
        {"memory": 1.5},
        {"max_containers": -1},
        {"made": "imported"},
        {"endpoint": "local"},
    ],
    ids=str,
)
def test_a_runtime_that_was_never_one_is_refused(said: dict[str, Any]) -> None:
    with pytest.raises(pydantic.ValidationError):
        ContainerConfig.model_validate(said)


def test_it_is_a_driver_that_sweeps() -> None:
    driver = AppleContainerDriver()

    assert isinstance(driver, EnvDriver)
    assert isinstance(driver, CanSweep)
    assert driver.config is ContainerConfig


# ------------------------------------------------------------------------ bringing it up


class _Made:
    made: list[dict[str, Any]]
    stopped: int
    fails: BaseException | None = None

    def __init__(self, **said: Any) -> None:
        type(self).made.append(said)

    def create(self) -> _Made:
        return self

    def start(self) -> None:
        if self.fails is not None:
            raise self.fails

    def stop(self) -> None:
        type(self).stopped += 1


class Mac:
    """A Mac with 10 CPUs and 32 GiB for its containers, and what was asked of it."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        class Made(_Made):
            made: list[dict[str, Any]] = []  # noqa: RUF012 -- one list per test
            stopped = 0

        self.Made = Made
        self.running: list[Allocation] = [Allocation("other", cpus=2, memory=4 << 30)]
        self.deleted: list[str] = []
        self.status: Any = {"status": "running", "server": {"version": "0.5.0"}}

        def which(name: str, *_: Any, **__: Any) -> str | None:
            return (
                f"/usr/local/bin/{name}" if name == coganchor_apple.CONTAINER else None
            )

        def status(seconds: float | None = None) -> Any:
            del seconds
            if isinstance(self.status, BaseException):
                raise self.status
            return self.status

        def allocations(
            labels: dict[str, str] | None = None, **_: Any
        ) -> list[Allocation]:
            return [
                one
                for one in self.running
                if all(
                    one.labels.get(key) == value
                    for key, value in (labels or {}).items()
                )
            ]

        def run(argv: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
            assert argv[:3] == [coganchor_apple.CONTAINER, "delete", "--force"]
            self.deleted.append(argv[3])
            return subprocess.CompletedProcess(argv, 0, "", "")

        monkeypatch.setattr(shutil, "which", which)
        monkeypatch.setattr(coganchor_apple, "status", status)
        monkeypatch.setattr(coganchor_apple, "capacity", _mac)
        monkeypatch.setattr(coganchor_apple, "allocations", allocations)
        monkeypatch.setattr(machines, "AppleContainerConfig", Made)
        monkeypatch.setattr(subprocess, "run", run)


@pytest.fixture
def mac(monkeypatch: pytest.MonkeyPatch) -> Mac:
    return Mac(monkeypatch)


async def test_a_container_is_brought_up_with_its_share_as_its_size(mac: Mac) -> None:
    driver = AppleContainerDriver()
    config = ContainerConfig(name="mac", run_args=("--dns", "1.1.1.1"))

    box = await driver.open(
        config,
        _asked(
            role="builder",
            cpu_count=3,
            memory=4 << 30,
            image="debian:13",
            needs=frozenset({"ptrace"}),
            labels={"humanize.provider": "elsewhere", "team": "a"},
        ),
    )

    (made,) = mac.Made.made
    assert (made["image"], made["workspace"]) == ("debian:13", WORK)
    assert made["name"].startswith("humanize-mac-builder-")
    assert (made["cpus"], made["memory"]) == (3, 4 << 30)
    assert made["run_args"] == (*TRACING, "--dns", "1.1.1.1")
    labels = made["labels"]
    assert (labels[sharing.PROVIDER], labels[sharing.ROLE]) == ("mac", "builder")
    assert (labels[sharing.HOST], labels[sharing.PID]) == (
        socket.gethostname(),
        str(os.getpid()),
    )
    assert labels["team"] == "a"
    assert box.handle == made["name"]
    assert box.target == f"apple-container://{made['name']}"
    assert box.workdir == WORK
    assert box.resources == Resources(cpu_count=3, memory=4 << 30)

    assert await driver.open(config, _asked(role="builder")) is box
    assert len(mac.Made.made) == 1

    await driver.close(box)
    await driver.close(box)
    assert mac.Made.stopped == 1


async def test_one_name_is_one_container_and_its_name_says_whose_it_is(
    mac: Mac,
) -> None:
    one = await AppleContainerDriver().open(ContainerConfig(), _asked())
    again = await AppleContainerDriver().open(ContainerConfig(), _asked())
    other = await AppleContainerDriver().open(ContainerConfig(), _asked(name="else"))

    assert one.handle == again.handle != other.handle
    assert one.handle.startswith("humanize-local-")
    assert [made["image"] for made in mac.Made.made] == [IMAGE] * 3
    assert all(made["run_args"] == () for made in mac.Made.made)


async def test_a_workdir_under_home_is_this_macs_home(mac: Mac) -> None:
    box = await AppleContainerDriver().open(ContainerConfig(), _asked(workdir="~/x"))

    assert box.workdir == str(Path.home() / "x")
    assert mac.Made.made[0]["workspace"] == box.workdir


async def test_a_container_of_no_size_is_said_to_have_its_virtual_machines(
    mac: Mac, monkeypatch: pytest.MonkeyPatch
) -> None:
    def sized(*_: Any, **__: Any) -> list[Allocation]:
        name = mac.Made.made[-1]["name"]
        return [Allocation(name, cpus=4, memory=1 << 30)]

    box = await AppleContainerDriver().open(ContainerConfig(), _asked())
    assert "resources" not in box.model_fields_set

    monkeypatch.setattr(coganchor_apple, "allocations", sized)
    box = await AppleContainerDriver().open(ContainerConfig(), _asked(name="sized"))
    assert box.resources == Resources(cpu_count=4, memory=1 << 30)


async def test_a_role_asking_for_a_gpu_is_refused_there_being_none(mac: Mac) -> None:
    with pytest.raises(ResourceUnmet, match="no GPU to hand out"):
        await AppleContainerDriver().open(ContainerConfig(), _asked(gpu_count=1))
    assert mac.Made.made == []


async def test_a_role_asking_more_than_is_left_is_refused_saying_who_holds_it(
    mac: Mac,
) -> None:
    mac.running = [
        Allocation("other", cpus=2, memory=4 << 30, labels={sharing.PROVIDER: "mac"})
    ]
    small = ContainerConfig(name="mac", cpus=4, max_containers=1)

    with pytest.raises(ResourceUnmet) as raised:
        await AppleContainerDriver().open(small, _asked(cpu_count=3))

    said = str(raised.value)
    assert "apple-container@mac runs 1 of the 1 machines it may" in said
    assert "2 of 4 CPUs free" in said
    assert "held by other" in said
    assert mac.Made.made == []


def _left(name: str, pid: str, provider: str = "local") -> Allocation:
    return Allocation(
        name,
        cpus=1,
        labels={
            sharing.OWNER: str(os.getuid()),
            sharing.PROVIDER: provider,
            sharing.HOST: socket.gethostname(),
            sharing.PID: pid,
        },
    )


@pytest.fixture
def dead() -> str:
    """The id of a process that is gone: one past the most any system hands out."""
    return str((1 << 22) + 1)


@pytest.fixture
def left(mac: Mac, dead: str) -> None:
    mac.running = [
        _left("humanize-local-gone-1", dead),
        _left("humanize-local-alive-1", str(os.getpid())),
        _left("humanize-mac-gone-1", dead, provider="mac"),
    ]


@pytest.mark.usefixtures("left")
async def test_bringing_one_up_counts_what_a_dead_run_left_and_takes_none_down(
    mac: Mac,
) -> None:
    with pytest.raises(ResourceUnmet, match="runs 2 of the 2 machines"):
        await AppleContainerDriver().open(ContainerConfig(max_containers=2), _asked())

    assert mac.deleted == []


@pytest.mark.usefixtures("left")
async def test_sweeping_takes_down_only_what_a_dead_run_left_on_the_runtime(
    mac: Mac,
) -> None:
    await AppleContainerDriver().sweep(ContainerConfig(name="mac"))

    assert mac.deleted == ["humanize-mac-gone-1"]


async def test_sweeping_takes_down_one_that_runs_no_more(
    mac: Mac, monkeypatch: pytest.MonkeyPatch, dead: str
) -> None:
    """REQ-ENVDRV-015: as after the Mac was started again, which `list` alone passes over."""
    del mac
    ran = {"gone": "stopped", "runs": "running", "alive": "stopped"}

    def run(argv: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        tool, does, *rest = argv
        assert tool == coganchor_apple.CONTAINER
        if does == "delete":
            force, name = rest
            assert force == "--force"
            del ran[name]
            return subprocess.CompletedProcess(argv, 0, "", "")
        assert does == "list"
        there = [
            {
                "status": status,
                "configuration": {
                    "id": name,
                    "labels": dict(
                        _left(
                            name, str(os.getpid()) if name == "alive" else dead
                        ).labels
                    ),
                },
            }
            for name, status in ran.items()
            if status == "running" or "--all" in rest
        ]
        return subprocess.CompletedProcess(argv, 0, json.dumps(there), "")

    monkeypatch.setattr(coganchor_apple, "allocations", ALLOCATIONS)
    monkeypatch.setattr(subprocess, "run", run)

    await AppleContainerDriver().sweep(ContainerConfig())

    assert ran == {"alive": "stopped"}


async def test_a_container_another_process_brought_up_is_closed_by_its_name(
    mac: Mac,
) -> None:
    box = await AppleContainerDriver().open(ContainerConfig(), _asked())

    await AppleContainerDriver().close(box)
    await AppleContainerDriver().close(box.model_copy(update={"handle": "theirs"}))

    assert mac.deleted == [box.handle]


async def test_no_container_command_here_is_said_before_anything_is_asked(
    mac: Mac, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(shutil, "which", _nowhere)

    with pytest.raises(EnvUnavailable, match="Apple's container was not found"):
        await AppleContainerDriver().open(ContainerConfig(), _asked())
    await AppleContainerDriver().sweep(ContainerConfig())
    assert mac.deleted == []


async def test_a_container_system_that_cannot_be_asked_is_a_connection_error(
    mac: Mac,
) -> None:
    mac.status = OSError("XPC connection error")

    with pytest.raises(EnvConnectionError, match="XPC"):
        await AppleContainerDriver().open(ContainerConfig(), _asked())


async def test_a_workdir_that_is_neither_absolute_nor_under_home_is_unavailable(
    mac: Mac,
) -> None:
    with pytest.raises(EnvUnavailable, match="neither absolute"):
        await AppleContainerDriver().open(ContainerConfig(), _asked(workdir="x"))
    assert mac.Made.made == []


@pytest.mark.parametrize(
    ("fails", "kind"),
    [
        (FileNotFoundError(2, "No such file", "container"), EnvUnavailable),
        (ValueError("bad image"), EnvUnavailable),
        (RuntimeError("no shell"), EnvUnavailable),
        (OSError("apiserver gone"), EnvConnectionError),
    ],
    ids=["no-program", "refused", "would-not-start", "gone"],
)
async def test_a_container_that_would_not_start_says_why(
    mac: Mac, fails: BaseException, kind: type[Exception]
) -> None:
    mac.Made.fails = fails

    with pytest.raises(kind):
        await AppleContainerDriver().open(ContainerConfig(), _asked())


async def test_a_container_given_up_on_while_it_starts_is_taken_down(
    mac: Mac, monkeypatch: pytest.MonkeyPatch
) -> None:
    import threading

    going = threading.Event()
    let = threading.Event()

    def start(self: _Made) -> None:
        del self
        going.set()
        let.wait(5)

    monkeypatch.setattr(_Made, "start", start)
    opening = asyncio.ensure_future(
        AppleContainerDriver().open(ContainerConfig(), _asked())
    )
    await asyncio.to_thread(going.wait, 5)
    opening.cancel()
    let.set()

    with pytest.raises(asyncio.CancelledError):
        await opening
    assert mac.Made.stopped == 1


# ------------------------------------------------------------------------ checking it


async def test_a_check_says_the_version_and_what_the_mac_has(mac: Mac) -> None:
    said = await AppleContainerDriver().check(ContainerConfig(cpus=4, memory=8))

    assert said == Check(
        ok=True,
        message="0.5.0",
        resources=Resources(cpu_count=10, memory=32 << 30),
        details={"version": "0.5.0", "short": []},
    )


async def test_a_check_says_what_the_runtime_is_short_of(mac: Mac) -> None:
    said = await AppleContainerDriver().check(ContainerConfig(cpus=12, memory=64 << 30))

    assert not said.ok
    assert said.resources is not None
    assert "hand out 12 CPUs and has 10" in said.message
    assert f"hand out {64 << 30} bytes" in said.message
    assert said.details["short"] == said.message.split("; ")


async def test_a_check_of_a_system_not_running_says_why(
    mac: Mac, monkeypatch: pytest.MonkeyPatch
) -> None:
    mac.status = OSError("it is stopped")

    assert await AppleContainerDriver().check(ContainerConfig()) == Check(
        ok=False, message="it is stopped"
    )
    monkeypatch.setattr(shutil, "which", _nowhere)
    assert not (await AppleContainerDriver().check(ContainerConfig())).ok
