"""The machines environments are put on: the store, each backend's host, and what one has."""

from __future__ import annotations

from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, cast

import pytest

from hmz.coganchor.machines import sshconfig, store
from hmz.envbackends import Check
from hmz.envbackends import Resources as Has
from hmz.flows import EnvUnavailable
from hmz.model import machines
from hmz.runtime import Runtimes
from hmz.runtime.backending import finding, hosting
from hmz.runtime.doing.runtimes import Checked, Described, Discovered, checked

if TYPE_CHECKING:
    from tests.unit.runtime.doubles_u12 import Stands

ONE = cast("Any", object())


@pytest.mark.parametrize(
    ("method", "args", "name", "forwarded"),
    [
        ("all", (), "runtimes", ("",)),
        ("all", ("ssh",), "runtimes", ("ssh",)),
        ("find", ("ssh", "gpu"), "find", ("ssh", "gpu")),
        ("saved", ("ssh", "gpu"), "saved", ("ssh", "gpu")),
        ("add", (ONE,), "add", (ONE,)),
        ("write", (ONE,), "write", (ONE,)),
        ("remove", ("ssh", "gpu"), "remove", ("ssh", "gpu")),
    ],
)
def test_each_question_about_the_store_is_asked_of_it(
    method: str,
    args: tuple[Any, ...],
    name: str,
    forwarded: tuple[Any, ...],
    stand: Stands,
) -> None:
    asked = stand(store, name)

    said = getattr(Runtimes(), method)(*args)

    assert said is asked.returns
    assert asked.calls == [(forwarded, {})]


# ------------------------------------------------------------------ a backend's host


@dataclass
class Host:
    """A backend's host, as this process calls it."""

    said: Check | BaseException = field(default_factory=lambda: Check(ok=True))
    read: dict[str, Any] | BaseException = field(default_factory=dict[str, Any])
    found: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])
    does: frozenset[str] = frozenset({"discover"})
    schemas: dict[str, Any] = field(default_factory=lambda: {"type": "object"})
    asked: list[tuple[str, Any]] = field(default_factory=list[tuple[str, Any]])

    async def check(self, config: dict[str, Any]) -> Check:
        self.asked.append(("check", config))
        if isinstance(self.said, BaseException):
            raise self.said
        return self.said

    async def validate(self, config: dict[str, Any]) -> dict[str, Any]:
        self.asked.append(("validate", config))
        if isinstance(self.read, BaseException):
            raise self.read
        return {**config, **self.read}

    async def can(self) -> frozenset[str]:
        return self.does

    async def schema(self) -> dict[str, Any]:
        return self.schemas

    async def discover(self, source: str = "") -> list[dict[str, Any]]:
        self.asked.append(("discover", source))
        return self.found


@pytest.fixture
def host(monkeypatch: pytest.MonkeyPatch) -> Host:
    made = Host()

    def named(id_: str) -> object | None:
        return ONE if id_ != "nowhere" else None

    def hosted(found: object) -> Host:
        del found
        return made

    monkeypatch.setattr(finding, "named", named)
    monkeypatch.setattr(hosting, "hosted", hosted)
    return made


# ------------------------------------------------------------------ making one


def test_a_runtime_is_its_config_as_given_once_its_backend_reads_it(
    host: Host,
) -> None:
    # What the Config dumps -- defaults, fields spelt otherwise, secrets masked -- is not kept.
    host.read = {"endpoint": "local", "made": "typed", "workdir": "", "fallback": []}

    made = Runtimes().new(
        "docker", "box", {"cpus": 2}, workdir="/srv", fallback=["ssh:gpu"]
    )

    assert made == machines.Runtime(
        backend="docker",
        name="box",
        config={"cpus": 2},
        workdir="/srv",
        fallback=("ssh:gpu",),
    )
    assert host.asked == [("validate", {"cpus": 2, "name": "box"})]


@pytest.mark.parametrize(
    ("backend", "config", "workdir", "says"),
    [
        ("docker", {"workdir": "/x"}, "", "say workdir beside the config"),
        ("docker", {"name": "x"}, "", "say name beside the config"),
        ("docker", {}, "relative", "must be absolute"),
        ("local", {}, "", "local has no runtimes"),
        ("nowhere", {}, "", "there is no env backend nowhere"),
    ],
)
def test_what_is_no_runtime_is_refused_before_its_backend_is_asked(
    host: Host, backend: str, config: dict[str, Any], workdir: str, says: str
) -> None:
    with pytest.raises(ValueError, match=says):
        Runtimes().new(backend, "box", config, workdir=workdir)

    assert host.asked == []


def test_a_config_its_backend_does_not_take_is_refused_in_its_words(
    host: Host,
) -> None:
    host.read = EnvUnavailable("the runtime box cannot be read: cpus is not a number")

    with pytest.raises(ValueError, match="cpus is not a number"):
        Runtimes().new("docker", "box", {"cpus": "many"})


# ------------------------------------------------------------------ the backends


def _package(id_: str, *, address: str | None = None) -> Any:
    return SimpleNamespace(
        id=id_,
        origin="builtin",
        manifest=SimpleNamespace(
            name=id_.title(),
            description=f"the {id_} backend",
            backend=SimpleNamespace(
                env_mixins=("cpu", "memory"),
                pool="compute",
                here_default=False,
                address=address,
            ),
        ),
    )


def test_every_backend_but_local_is_described_with_its_schema(
    host: Host, monkeypatch: pytest.MonkeyPatch
) -> None:
    packages = [_package("ssh", address=r"\S+"), _package("local"), _package("toy")]
    monkeypatch.setattr(
        finding, "backends", lambda: SimpleNamespace(backends=tuple(packages))
    )
    host.does = frozenset()

    said = Runtimes().backends()

    assert [one.id for one in said] == ["ssh", "toy"]
    assert said[1] == Described(
        id="toy",
        name="Toy",
        description="the toy backend",
        source="builtin",
        env_mixins=("cpu", "memory"),
        pool="compute",
        here_default=False,
        schema={"type": "object"},
        discovers=False,
        addresses=False,
    )
    assert said[0].addresses


def test_a_backend_whose_host_cannot_start_is_described_saying_why(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        finding, "backends", lambda: SimpleNamespace(backends=(_package("toy"),))
    )

    def hosted(found: object) -> Host:
        raise EnvUnavailable("it would not start")

    monkeypatch.setattr(hosting, "hosted", hosted)

    (said,) = Runtimes().backends()

    assert (said.schema, said.discovers, said.error) == (
        None,
        False,
        "it would not start",
    )


# ------------------------------------------------------------------ what a backend finds


def test_what_a_backend_finds_is_said_by_name_and_whether_saved(
    host: Host, stand: Stands
) -> None:
    host.found = [
        {"name": "a", "alias": "a", "made": "imported", "workdir": "", "fallback": []}
    ]
    stand(store, "find")

    said = Runtimes().discover("ssh", "/cfg")

    assert said == [Discovered("a", {"alias": "a", "made": "imported"}, saved=True)]
    assert host.asked == [("discover", "/cfg")]


def test_a_backend_that_does_not_discover_finds_nothing(host: Host) -> None:
    host.does = frozenset()

    assert Runtimes().discover("toy") == []
    assert host.asked == []


def test_a_backend_there_is_none_of_cannot_look(host: Host) -> None:
    del host
    with pytest.raises(OSError, match="no env backend nowhere"):
        Runtimes().discover("nowhere")


def test_the_hosts_of_an_ssh_config_are_what_the_backend_discovers(
    host: Host, stand: Stands
) -> None:
    host.found = [{"name": "a", "alias": "a"}, {"name": "", "alias": ""}]
    resolved = stand(sshconfig, "resolve")

    said = Runtimes().hosts("/cfg")

    assert said == [resolved.returns]
    assert resolved.calls == [(("a", ("-F", "/cfg")), {"alias": "a"})]
    assert host.asked == [("discover", "/cfg")]


def test_importing_writes_what_the_backend_discovers(host: Host, stand: Stands) -> None:
    host.found = [{"name": "a", "alias": "a"}]
    imported = stand(store, "imports")

    said = Runtimes().imports("ssh", None, ["a"], update=True)

    assert said is imported.returns
    assert imported.calls == [(("ssh", host.found, ["a"]), {"update": True})]
    assert host.asked == [("discover", "")]


# ------------------------------------------------------------------ asking one


def test_a_runtime_is_checked_by_its_backend_with_its_config(host: Host) -> None:
    host.said = Check(ok=True, message="0.5", resources=Has(cpu_count=10, memory=64))
    runtime = machines.Runtime(
        backend="apple-container",
        name="mac",
        config={"cpus": 4},
        workdir="/w",
        fallback=("ssh:gpu",),
    )

    assert Runtimes().check(runtime) == Checked(
        reached=True, said="0.5", cpus=10.0, memory=64
    )
    # Its settings as the backend's Config reads them: none of what is Humanize's own.
    assert host.asked == [("check", {"cpus": 4, "name": "mac"})]


@pytest.mark.parametrize(
    ("raised", "says"),
    [
        (EnvUnavailable("the env backend ssh ended"), "the env backend ssh ended"),
        (TimeoutError(), "it did not answer within 5s"),
    ],
)
def test_a_backend_that_cannot_be_asked_says_why(
    host: Host, raised: BaseException, says: str
) -> None:
    host.said = raised
    runtime = machines.Runtime(backend="ssh", name="gpu")

    assert Runtimes().check(runtime, 5.0) == Checked(reached=False, said=says)


def test_a_backend_there_is_none_of_is_said_unreached(host: Host) -> None:
    del host
    runtime = machines.Runtime(backend="nowhere", name="gpu")

    assert Runtimes().check(runtime) == Checked(
        reached=False, said="there is no env backend nowhere"
    )


# ------------------------------------------------------------------ what a check says


def test_what_else_a_backend_found_is_what_its_details_say() -> None:
    said = Check(
        ok=True,
        message="docker 29.1",
        resources=Has(cpu_count=8, memory=1000, gpu_count=2, gpu_memory=7),
        details={
            "version": "29.1",
            "home": "/home/me",
            "runtimes": ["nvidia", "runc"],
            "gpus": ["0", "1"],
            "usable": ["0"],
            "short": ["it has no GPU 9"],
            "nodes": ["a", "b"],
            "else": {"read": "past"},
        },
    )

    assert checked(said) == Checked(
        reached=True,
        said="docker 29.1",
        home="/home/me",
        cpus=8.0,
        memory=1000,
        gpus=("0", "1"),
        usable=("0",),
        gpu_memory=7,
        runtimes=("nvidia", "runc"),
        version="29.1",
        short=("it has no GPU 9",),
        nodes=("a", "b"),
    )


def test_gpus_listed_by_no_id_are_numbered() -> None:
    said = Check(ok=True, resources=Has(cpu_count=8, gpu_count=2))

    assert checked(said).gpus == ("0", "1")


def test_a_runtime_short_of_something_is_reached_and_says_of_what() -> None:
    said = Check(
        ok=False,
        message="it is to hand out 12 CPUs and has 10",
        resources=Has(cpu_count=10, memory=64),
    )

    assert checked(said) == Checked(
        reached=True,
        said="it is to hand out 12 CPUs and has 10",
        cpus=10.0,
        memory=64,
        short=("it is to hand out 12 CPUs and has 10",),
    )


@pytest.mark.parametrize(
    ("message", "says"),
    [("the container system is not running", None), ("", "it is not usable")],
)
def test_a_runtime_that_is_not_usable_is_unreached_saying_why(
    message: str, says: str | None
) -> None:
    assert checked(Check(ok=False, message=message)) == Checked(
        reached=False, said=says or message
    )
