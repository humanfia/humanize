"""A machine an env backend package opens, with the host it is called through stood in for."""

from __future__ import annotations

import types
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any, cast

import hmz
from hmz.coganchor.machines import AnchoredConfig
from hmz.envbackends import OpenRequest, Resources, Sandbox
from hmz.runtime.backending import hosting
from hmz.runtime.flowing.environing_backend import BackendMachine, config_of
from hmz.runtime.flowing.here import Here

if TYPE_CHECKING:
    import pytest


class _Host:
    """A backend's host: every machine opened is `box`, read back as the pipe would."""

    def __init__(self, box: Sandbox) -> None:
        self.box = Sandbox.model_validate(
            box.model_dump(mode="json", exclude_unset=True)
        )
        self.replaced = False
        self.opened: list[OpenRequest] = []
        self.closed: list[Sandbox] = []

    async def can(self) -> frozenset[str]:
        return frozenset()

    async def open(self, config: dict[str, Any], req: OpenRequest) -> Sandbox:
        del config
        self.opened.append(req)
        return self.box

    async def close(self, box: Sandbox) -> None:
        self.closed.append(box)


def _machine(
    monkeypatch: pytest.MonkeyPatch, box: Sandbox, workdir: str = "/srv/x"
) -> tuple[BackendMachine, _Host]:
    host = _Host(box)

    def hosted(backend: object) -> _Host:
        del backend
        return host

    monkeypatch.setattr(hosting, "hosted", hosted)
    package = cast("Any", types.SimpleNamespace(id="docker"))
    machine = BackendMachine(package, "", {"name": ""}, PurePosixPath(workdir))
    return machine, host


def test_a_runtimes_entry_is_its_config_less_what_is_humanizes() -> None:
    held: dict[str, Any] = {
        "backend": "docker",
        "name": "x",
        "workdir": "/w",
        "fallback": [],
        "cpus": 2,
    }

    assert config_of(held, "box") == {"cpus": 2, "name": "box"}


async def test_a_workdir_the_backend_answers_elsewhere_is_worked_in_there(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    there = tmp_path / "repo"
    box = Sandbox(handle="h", target="local", workdir=str(there))
    machine, host = _machine(monkeypatch, box, "~/repo")

    assert await machine.absolute(PurePosixPath("~/repo/sub")) == PurePosixPath(
        there / "sub"
    )
    assert await machine.absolute(PurePosixPath("/elsewhere")) == PurePosixPath(
        "/elsewhere"
    )
    assert host.opened[0].workdir == "~/repo"


async def test_an_amount_the_backend_leaves_unset_is_what_the_machine_has(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    box = Sandbox(
        handle="h",
        target="local",
        workdir=str(tmp_path),
        resources=Resources(cpu_count=3, gpu_count=0, gpu_memory=0),
    )
    machine, _ = _machine(monkeypatch, box, str(tmp_path))
    await machine.probe()

    given = machine.resources(gpus=False)

    assert given.cpu_count == 3
    assert given.memory == Here().resources(gpus=False).memory
    assert (given.gpu_count, given.gpu_memory) == (0, 0)


async def test_an_agent_on_a_machine_with_mirrors_is_mirrored_under_them_and_they_go(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(hmz, "state", lambda: tmp_path)
    mirrors = tmp_path / "mirrors" / "box"
    box = Sandbox(
        handle="h",
        target="docker://box",
        workdir="/srv/x",
        managed=False,
        mirrors=str(mirrors),
    )
    machine, host = _machine(monkeypatch, box)
    # Opened, by asking what needs it opened and not its anchor.
    assert await machine.absolute(PurePosixPath("/srv/x")) == PurePosixPath("/srv/x")

    placed = machine.placement(PurePosixPath("/srv/x")).machine
    other = machine.placement(PurePosixPath("/srv/y")).machine

    assert isinstance(placed, AnchoredConfig)
    assert isinstance(other, AnchoredConfig)
    assert placed.anchor.target == "docker://box"
    assert placed.anchor.workspace == "/srv/x"
    assert placed.anchor.shadow is not None
    assert Path(placed.anchor.shadow).parent == mirrors
    assert other.anchor.shadow != placed.anchor.shadow
    (mirrors / "m").mkdir(parents=True)

    await machine.close()

    assert not mirrors.exists()
    # Not the backend's to take down: it did not bring it up.
    assert host.closed == []


async def test_mirrors_outside_humanizes_state_are_never_deleted(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(hmz, "state", lambda: tmp_path / "state")
    elsewhere = tmp_path / "mine"
    (elsewhere / "kept").mkdir(parents=True)
    box = Sandbox(
        handle="h", target="docker://box", workdir="/x", mirrors=str(elsewhere)
    )
    machine, host = _machine(monkeypatch, box, "/x")
    await machine.absolute(PurePosixPath("/x"))

    await machine.close()

    assert (elsewhere / "kept").is_dir()
    assert len(host.closed) == 1
