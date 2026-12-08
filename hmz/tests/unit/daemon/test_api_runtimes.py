"""`hmz.daemon.api.runtimes`: runtimes written, checked and brought in, and what is refused."""

from __future__ import annotations

from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any

import pytest

from hmz.daemon.api import runtimes
from hmz.rpc import RpcError


@dataclass(frozen=True)
class _Runtime:
    backend: str
    name: str
    config: dict[str, Any] = field(default_factory=dict[str, Any])
    workdir: str = ""
    fallback: tuple[str, ...] = ()

    def held(self) -> dict[str, Any]:
        return {
            "backend": self.backend,
            "name": self.name,
            "config": self.config,
            "workdir": self.workdir,
            "fallback": list(self.fallback),
        }


@dataclass(frozen=True)
class _Host:
    alias: str
    host: str


@dataclass(frozen=True)
class _Described:
    id: str
    env_mixins: tuple[str, ...] = ("cpu",)
    schema: dict[str, Any] | None = None


@dataclass(frozen=True)
class _Found:
    name: str
    config: dict[str, Any]
    saved: bool


class _Runtimes:
    """Runtimes whose backends take only `port`, a number, in a config."""

    def __init__(self, *, readable: bool = True) -> None:
        self.held: dict[tuple[str, str], _Runtime] = {}
        self.readable = readable
        self.config: str | None = None

    def new(
        self,
        backend: str,
        name: str,
        config: dict[str, Any],
        *,
        workdir: str = "",
        fallback: list[str] | tuple[str, ...] = (),
    ) -> _Runtime:
        if unknown := sorted(set(config) - {"port"}):
            raise ValueError(f"{backend} has no field {', '.join(unknown)}")
        return _Runtime(backend, name, dict(config), workdir, tuple(fallback))

    def add(self, one: _Runtime) -> None:
        if (one.backend, one.name) in self.held:
            raise ValueError(f"There is a {one.backend} runtime called {one.name}.")
        self.held[one.backend, one.name] = one

    def write(self, one: _Runtime) -> None:
        self.held[one.backend, one.name] = one

    def find(self, backend: str, name: str) -> _Runtime | None:
        return self.held.get((backend, name))

    def remove(self, backend: str, name: str) -> None:
        del self.held[backend, name]

    def all(self, backend: str = "") -> list[_Runtime]:
        return [one for one in self.held.values() if backend in {"", one.backend}]

    def backends(self) -> list[_Described]:
        return [_Described("docker", ("cpu", "gpu"), {"type": "object"})]

    def check(self, one: _Runtime) -> _Host:
        return _Host(one.name, "reached")

    def discover(self, backend: str, source: str | None = None) -> list[_Found]:
        if not self.readable:
            raise OSError("no such file")
        self.config = source
        return [_Found("gpu", {"alias": "gpu"}, saved=("ssh", "gpu") in self.held)]


def _hmz(**kw: Any) -> Any:
    return SimpleNamespace(runtimes=_Runtimes(**kw))


def _refused(code: int, call: Any, *args: Any, **kw: Any) -> str:
    with pytest.raises(RpcError) as refused:
        call(*args, **kw)
    assert refused.value.code == code, refused.value.message
    return refused.value.message


def test_a_runtime_is_written_checked_and_removed() -> None:
    hmz = _hmz()

    said = runtimes.write(
        hmz, "ssh", "gpu", {"port": 22}, workdir="/srv", fallback=["docker:box"]
    )
    assert said["runtimes"] == [
        {
            "backend": "ssh",
            "name": "gpu",
            "config": {"port": 22},
            "workdir": "/srv",
            "fallback": ["docker:box"],
        }
    ]
    assert "blanks" not in said
    _refused(409, runtimes.write, hmz, "ssh", "gpu", {})
    assert runtimes.write(hmz, "ssh", "gpu", None, replace=True)["runtimes"]
    assert hmz.runtimes.held["ssh", "gpu"].config == {}
    assert runtimes.check(hmz, "ssh", "gpu") == {"alias": "gpu", "host": "reached"}
    assert runtimes.remove(hmz, "ssh", "gpu")["runtimes"] == []
    _refused(404, runtimes.check, hmz, "ssh", "gpu")
    _refused(404, runtimes.remove, hmz, "ssh", "gpu")


def test_a_runtime_given_whole_is_checked_and_written_nowhere() -> None:
    hmz = _hmz()

    assert runtimes.check(hmz, "ssh", "new", {}) == {"alias": "new", "host": "reached"}
    assert runtimes.check(hmz, "ssh", "new", {"port": 1}, workdir="/x") == {
        "alias": "new",
        "host": "reached",
    }
    assert hmz.runtimes.held == {}
    _refused(400, runtimes.check, hmz, "ssh", "new", {"nope": 1})


def test_the_daemons_own_machine_is_always_listed_and_never_a_runtime() -> None:
    hmz = _hmz()

    said = runtimes.listed(hmz)
    assert set(said) == {"local", "runtimes"}
    assert said["runtimes"] == []
    assert set(said["local"]) == {"host", "system", "machine", "cpus", "memory"}
    assert said["local"]["host"]
    assert said["local"]["cpus"] > 0
    assert said["local"]["memory"] > 0
    assert runtimes.write(hmz, "ssh", "gpu", {})["local"] == said["local"]
    _refused(404, runtimes.remove, hmz, "local", said["local"]["host"])


@pytest.mark.parametrize(
    ("config", "workdir", "fallback", "says"),
    [
        ([], "", [], "Say config as an object."),
        ({}, 1, [], "Say workdir as text."),
        ({}, "", "docker:box", "Say fallback as a list of <backend>:<name>."),
        ({}, "", [1], "Say fallback as a list of <backend>:<name>."),
        ({"nope": 1}, "", [], "ssh has no field nope"),
    ],
)
def test_what_writing_a_runtime_is_refused(
    config: Any, workdir: Any, fallback: Any, says: str
) -> None:
    assert (
        _refused(
            400,
            runtimes.write,
            _hmz(),
            "ssh",
            "gpu",
            config,
            workdir=workdir,
            fallback=fallback,
        )
        == says
    )


def test_every_backend_is_described_with_its_schema() -> None:
    said = runtimes.backends(_hmz())

    assert said == {
        "backends": [
            {"id": "docker", "env_mixins": ["cpu", "gpu"], "schema": {"type": "object"}}
        ]
    }


def test_what_a_backend_finds_is_said_and_whether_it_is_saved() -> None:
    hmz = _hmz()

    assert runtimes.discover(hmz, "ssh", "/etc/ssh/other") == {
        "found": [{"name": "gpu", "config": {"alias": "gpu"}, "saved": False}]
    }
    assert hmz.runtimes.config == "/etc/ssh/other"
    runtimes.write(hmz, "ssh", "gpu", {})
    assert runtimes.discover(hmz, "ssh")["found"][0]["saved"] is True
    assert "could not look" in _refused(
        503, runtimes.discover, _hmz(readable=False), "ssh"
    )


def test_every_method_is_served() -> None:
    assert set(runtimes.METHODS) == {
        "runtimes.list",
        "runtimes.backends",
        "runtimes.set",
        "runtimes.remove",
        "runtimes.check",
        "runtimes.discover",
    }
