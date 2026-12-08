"""The machines environments are put on: the store, and asking one what it has."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, cast

import pytest

from hmz.coganchor import transport
from hmz.coganchor.machines import sshconfig, store
from hmz.envbackends import Check
from hmz.envbackends import Resources as Has
from hmz.flows import EnvUnavailable
from hmz.model import machines as kinds
from hmz.runtime import Runtimes
from hmz.runtime.backending import finding, hosting
from hmz.runtime.doing.runtimes import Checked

if TYPE_CHECKING:
    from tests.unit.runtime.doubles_u12 import Stands

ONE = cast("Any", object())


@pytest.mark.parametrize(
    ("method", "args", "kwargs", "module", "name", "forwarded", "forwarded_kw"),
    [
        ("all", (), {}, store, "runtimes", ("",), {}),
        ("all", ("ssh",), {}, store, "runtimes", ("ssh",), {}),
        ("find", ("ssh", "gpu"), {}, store, "find", ("ssh", "gpu"), {}),
        ("saved", ("ssh", "gpu"), {}, store, "saved", ("ssh", "gpu"), {}),
        (
            "new",
            ("docker", "d"),
            {"cpus": 2},
            kinds,
            "new",
            ("docker", "d"),
            {"cpus": 2},
        ),
        ("add", (ONE,), {}, store, "add", (ONE,), {}),
        ("write", (ONE,), {}, store, "write", (ONE,), {}),
        ("remove", ("ssh", "gpu"), {}, store, "remove", ("ssh", "gpu"), {}),
    ],
)
def test_each_question_about_the_store_is_asked_of_it(
    method: str,
    args: tuple[Any, ...],
    kwargs: dict[str, Any],
    module: object,
    name: str,
    forwarded: tuple[Any, ...],
    forwarded_kw: dict[str, Any],
    stand: Stands,
) -> None:
    asked = stand(module, name)

    said = getattr(Runtimes(), method)(*args, **kwargs)

    assert said is asked.returns
    assert asked.calls == [(forwarded, forwarded_kw)]


# ------------------------------------------------------------------ the kinds


@dataclass
class SSH:
    name: str = "gpu"
    port: int = 0
    backend: str = "ssh"

    def held(self) -> dict[str, Any]:
        return {
            "backend": "ssh",
            "name": self.name,
            "host": "gpu",
            "user": "me",
            "workdir": "/w",
            "fallback": ["docker:d"],
            "made": "typed",
        }

    def login(self) -> str:
        return "me@gpu"

    def settings(self) -> dict[str, str]:
        return {"IdentityFile": "~/.ssh/k"}


@dataclass
class Daemon:
    def docker(self, *args: str) -> list[str]:
        return ["docker", *args]

    def __str__(self) -> str:
        return "unix:///docker.sock"


@dataclass
class Docker:
    cpus: float = 0.0
    memory: int = 0
    gpus: tuple[str, ...] = ()
    runtime: str = ""
    image: str = ""
    container: str = ""

    def daemon(self) -> Daemon:
        return Daemon()


@dataclass
class Apple:
    cpus: float = 0.0
    memory: int = 0
    backend: str = "apple-container"
    name: str = "mac"

    def held(self) -> dict[str, Any]:
        return {
            "backend": self.backend,
            "name": self.name,
            "cpus": self.cpus,
            "memory": self.memory,
            "workdir": "/w",
            "fallback": [],
        }


@dataclass
class Slurm:
    partition: str = ""
    cpus: float = 0.0
    memory: int = 0


@dataclass
class Machine:
    """What `subprocess.run` answers with: one per program, by its first word or first two."""

    said: dict[str, tuple[int, str, str]] = field(
        default_factory=dict[str, tuple[int, str, str]]
    )
    raises: BaseException | None = None
    asked: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])

    def run(self, argv: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        self.asked.append({"argv": argv, **kwargs})
        if self.raises is not None:
            raise self.raises
        status, out, err = self.said.get(
            " ".join(argv[:2]), self.said.get(argv[0], (0, "", ""))
        )
        return subprocess.CompletedProcess(argv, status, out, err)


def _daemon(one: Docker) -> Daemon:
    return one.daemon()


@pytest.fixture
def machine(monkeypatch: pytest.MonkeyPatch) -> Machine:
    made = Machine()
    monkeypatch.setattr(subprocess, "run", made.run)
    monkeypatch.setattr(kinds, "SSHRuntime", SSH)
    monkeypatch.setattr(kinds, "DockerRuntime", Docker)
    monkeypatch.setattr(kinds, "AppleContainerRuntime", Apple)
    monkeypatch.setattr(kinds, "SlurmRuntime", Slurm)
    monkeypatch.setattr(store, "daemon", _daemon)
    return made


def _check(runtime: object, seconds: float | None = None) -> Checked:
    if seconds is None:
        return Runtimes().check(cast("Any", runtime))
    return Runtimes().check(cast("Any", runtime), seconds)


# ------------------------------------------------------------------ ssh


@dataclass
class SSHHost:
    """The ssh backend's host, as this process calls it."""

    checked: Check | BaseException = field(
        default_factory=lambda: Check(
            ok=True,
            message="home: /home/me",
            resources=Has(cpu_count=8, memory=1 << 34, gpu_count=2, gpu_memory=1 << 33),
        )
    )
    found: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])
    asked: list[tuple[str, Any]] = field(default_factory=list[tuple[str, Any]])

    async def check(self, config: dict[str, Any]) -> Check:
        self.asked.append(("check", config))
        if isinstance(self.checked, BaseException):
            raise self.checked
        return self.checked

    async def can(self) -> frozenset[str]:
        return frozenset({"discover"})

    async def discover(self, source: str = "") -> list[dict[str, Any]]:
        self.asked.append(("discover", source))
        return self.found


@pytest.fixture
def ssh_host(monkeypatch: pytest.MonkeyPatch) -> SSHHost:
    made = SSHHost()
    package = object()

    def named(id_: str) -> object | None:
        return package if id_ == "ssh" else None

    def hosted(found: object) -> SSHHost:
        assert found is package
        return made

    monkeypatch.setattr(finding, "named", named)
    monkeypatch.setattr(hosting, "hosted", hosted)
    monkeypatch.setattr(kinds, "SSHRuntime", SSH)
    return made


def test_an_ssh_host_is_asked_by_the_ssh_backend(ssh_host: SSHHost) -> None:
    said = _check(SSH(), 5.0)

    assert said == Checked(
        reached=True,
        home="/home/me",
        cpus=8.0,
        memory=1 << 34,
        gpus=("0", "1"),
        gpu_memory=1 << 33,
    )
    # Its settings as the backend's Config reads them: none of what is Humanize's own.
    assert ssh_host.asked == [
        ("check", {"host": "gpu", "user": "me", "made": "typed", "name": "gpu"})
    ]


def test_an_ssh_host_that_does_not_answer_says_why(ssh_host: SSHHost) -> None:
    ssh_host.checked = Check(ok=False, message="Permission denied")

    assert _check(SSH()) == Checked(reached=False, said="Permission denied")


def test_an_ssh_backend_that_cannot_be_asked_says_why(ssh_host: SSHHost) -> None:
    ssh_host.checked = EnvUnavailable("the env backend ssh ended")

    assert _check(SSH()) == Checked(reached=False, said="the env backend ssh ended")


def test_the_hosts_of_an_ssh_config_are_what_the_backend_discovers(
    ssh_host: SSHHost, stand: Stands
) -> None:
    ssh_host.found = [{"name": "a", "alias": "a"}, {"name": "", "alias": ""}]
    resolved = stand(sshconfig, "resolve")

    said = Runtimes().hosts("/cfg")

    assert said == [resolved.returns]
    assert resolved.calls == [(("a", ("-F", "/cfg")), {"alias": "a"})]
    assert ssh_host.asked == [("discover", "/cfg")]


def test_importing_writes_what_the_backend_discovers(
    ssh_host: SSHHost, stand: Stands
) -> None:
    ssh_host.found = [{"name": "a", "alias": "a"}]
    imported = stand(store, "imports")

    said = Runtimes().import_ssh(None, ["a"], update=True)

    assert said is imported.returns
    assert imported.calls == [((ssh_host.found, ["a"]), {"update": True})]
    assert ssh_host.asked == [("discover", "")]


def test_what_ssh_makes_of_a_runtime_is_asked_of_ssh_reaching_nothing(
    stand: Stands, monkeypatch: pytest.MonkeyPatch
) -> None:
    resolved = stand(sshconfig, "resolve")

    def ssh_flags(settings: dict[str, str]) -> tuple[str, ...]:
        return tuple(f"-o{key}={value}" for key, value in settings.items())

    monkeypatch.setattr(transport, "ssh_flags", ssh_flags)
    runtimes = Runtimes()

    assert runtimes.resolve(cast("Any", SSH())) is resolved.returns
    runtimes.resolve(cast("Any", SSH(port=2222)))

    assert resolved.calls == [
        (("me@gpu", ("-oIdentityFile=~/.ssh/k",)), {"alias": "gpu"}),
        (("me@gpu", ("-oIdentityFile=~/.ssh/k", "-p", "2222")), {"alias": "gpu"}),
    ]


# ------------------------------------------------------- a package (apple, docker, swarm)


@dataclass
class Host:
    """A backend's host, answering `check` with what it is told."""

    said: Check
    asked: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])

    async def check(self, config: dict[str, Any]) -> Check:
        self.asked.append(config)
        return self.said


def _unfound(id_: str) -> None:
    """No package answers the id."""
    del id_


@pytest.fixture
def host(monkeypatch: pytest.MonkeyPatch) -> Host:
    made = Host(Check(ok=True))

    def named(id_: str) -> Any:
        del id_
        return ONE

    def hosted(backend: object) -> Host:
        del backend
        return made

    monkeypatch.setattr(finding, "named", named)
    monkeypatch.setattr(hosting, "hosted", hosted)
    return made


@pytest.mark.usefixtures("machine")
def test_a_runtime_of_a_package_is_checked_by_it_with_its_own_settings(
    host: Host,
) -> None:
    host.said = Check(ok=True, message="0.5", resources=Has(cpu_count=10, memory=64))

    assert _check(Apple(cpus=4, memory=32)) == Checked(
        reached=True, cpus=10.0, memory=64, version="0.5"
    )
    assert host.asked == [{"name": "mac", "cpus": 4, "memory": 32}]


@dataclass
class Kept:
    """A docker runtime, which Humanize's own `docker` package checks."""

    backend: str = "docker"
    name: str = "gpubox"

    def held(self) -> dict[str, Any]:
        return {"backend": self.backend, "name": self.name, "workdir": "/srv"}


@pytest.mark.usefixtures("machine")
def test_what_else_a_package_found_is_what_the_check_says(host: Host) -> None:
    host.said = Check(
        ok=True,
        message="docker 29.1",
        resources=Has(cpu_count=8, memory=1000, gpu_count=2, gpu_memory=7),
        details={
            "version": "29.1",
            "runtimes": ["nvidia", "runc"],
            "gpus": ["0", "1"],
            "usable": ["0"],
            "short": ["it has no GPU 9"],
            "else": {"read": "past"},
        },
    )

    assert _check(Kept()) == Checked(
        reached=True,
        cpus=8.0,
        memory=1000,
        gpus=("0", "1"),
        usable=("0",),
        gpu_memory=7,
        runtimes=("nvidia", "runc"),
        version="29.1",
        short=("it has no GPU 9",),
    )
    assert host.asked == [{"name": "gpubox"}]


@pytest.mark.usefixtures("machine")
def test_a_runtime_of_a_package_that_is_short_says_of_what(host: Host) -> None:
    host.said = Check(
        ok=False,
        message="it is to hand out 12 CPUs and has 10",
        resources=Has(cpu_count=10, memory=64),
    )

    assert _check(Apple(cpus=12)) == Checked(
        reached=True,
        cpus=10.0,
        memory=64,
        short=("it is to hand out 12 CPUs and has 10",),
    )


@pytest.mark.usefixtures("machine")
def test_a_runtime_of_a_package_that_is_not_usable_says_why(
    host: Host, monkeypatch: pytest.MonkeyPatch
) -> None:
    host.said = Check(ok=False, message="the container system is not running")

    assert _check(Apple()) == Checked(
        reached=False, said="the container system is not running"
    )

    async def broken(config: dict[str, Any]) -> Check:
        raise EnvUnavailable("the env backend apple-container ended")

    monkeypatch.setattr(host, "check", broken)
    assert _check(Apple()) == Checked(
        reached=False, said="the env backend apple-container ended"
    )
    monkeypatch.setattr(finding, "named", _unfound)
    assert _check(Apple()) == Checked(
        reached=False, said="there is no env backend apple-container"
    )


# ------------------------------------------------------------------ slurm


def test_a_slurm_cluster_is_held_up_against_the_nodes_of_its_partition(
    machine: Machine,
) -> None:
    machine.said["sinfo --version"] = (0, "slurm 23.02.4\n", "")
    machine.said["sinfo"] = (
        0,
        (
            "n1|96|1000|idle\n"
            "n2|96|1000|mix\n"
            "n2|96|1000|mix\n"
            "n3|96|1000|alloc*\n"
            "n4|96|1000|drain\n"
            "n5|96|1000|down*\n"
            "n6|96|1000+|mix~\n"
        ),
        "",
    )

    said = _check(Slurm(partition="cpu", cpus=96, memory=1000 << 20))

    assert said == Checked(
        reached=True,
        cpus=288.0,
        memory=3000 << 20,
        version="23.02.4",
        nodes=("n1", "n2", "n6"),
    )
    asked = machine.asked[-1]["argv"]
    assert asked[asked.index("--partition") + 1] == "cpu"


def test_a_slurm_cluster_short_of_everything_says_all_of_it(machine: Machine) -> None:
    machine.said["sinfo --version"] = (0, "slurm 23.02.4\n", "")
    machine.said["sinfo"] = (0, "n1|4|10|drain\n", "")

    said = _check(Slurm(partition="gpu", cpus=1, memory=1))

    assert said.short == (
        "no node of partition gpu may take a job",
        "it is to hand out 1 CPUs and has 0",
        "it is to hand out 1 bytes and has 0",
    )
    assert _check(Slurm()).short[0] == "no node of the cluster may take a job"
    assert "--partition" not in machine.asked[-1]["argv"]


@pytest.mark.parametrize(
    ("version", "nodes", "why"),
    [
        (
            (127, "", "sinfo: command not found"),
            (0, "", ""),
            "sinfo: command not found",
        ),
        ((0, "slurm 23.02.4", ""), (1, "", "slurm_load_partitions error\n"), "error"),
    ],
)
def test_a_slurm_cluster_that_does_not_answer_says_why(
    machine: Machine,
    version: tuple[int, str, str],
    nodes: tuple[int, str, str],
    why: str,
) -> None:
    machine.said["sinfo --version"] = version
    machine.said["sinfo"] = nodes

    said = _check(Slurm())

    assert said.reached is False
    assert why in said.said


def test_a_slurm_cluster_with_no_time_left_to_list_its_nodes_did_not_answer(
    machine: Machine,
) -> None:
    machine.said["sinfo --version"] = (0, "slurm 23.02.4", "")

    assert _check(Slurm(), 0.0) == Checked(
        reached=False, said="it did not answer within 0s"
    )
