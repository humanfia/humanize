"""A machine an env backend package opens, with the host it is called through stood in for."""

from __future__ import annotations

import types
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any, cast

import hmz
from hmz.coganchor.machines import AnchoredConfig
from hmz.envbackends import OpenRequest, Resources, Sandbox
from hmz.runtime.backending import hosting
from hmz.runtime.flowing.environing_backend import BackendMachine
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


async def test_an_unmanaged_machine_said_mirrored_is_mirrored_here_and_that_goes(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(hmz, "state", lambda: tmp_path)
    mirrored = Sandbox(
        handle="h",
        target="docker://box",
        workdir="/srv/x",
        managed=False,
        mirrored=True,
    )
    machine, host = _machine(monkeypatch, mirrored)
    # Opened, by asking what needs it opened and not its anchor.
    assert await machine.absolute(PurePosixPath("/srv/x")) == PurePosixPath("/srv/x")

    placed = machine.placement(PurePosixPath("/srv/x")).machine
    other = machine.placement(PurePosixPath("/srv/y")).machine

    assert isinstance(placed, AnchoredConfig)
    assert isinstance(other, AnchoredConfig)
    assert placed.anchor.target == "docker://box"
    assert placed.anchor.workspace == "/srv/x"
    assert placed.anchor.shadow is not None
    shadow = Path(placed.anchor.shadow)
    assert shadow.is_relative_to(tmp_path / "envs" / "mirrors")
    assert other.anchor.shadow != placed.anchor.shadow
    (shadow / "m").mkdir(parents=True)

    await machine.close()

    assert not shadow.exists()  # noqa: ASYNC240 -- read once it is over
    # Not the backend's to take down: it did not bring it up.
    assert host.closed == []


async def test_an_unmanaged_machine_not_said_mirrored_is_mirrored_at_its_own_paths(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    box = Sandbox(handle="h", target="docker://box", workdir="/srv/x", managed=False)
    machine, _ = _machine(monkeypatch, box)
    await machine.absolute(PurePosixPath("/srv/x"))

    placed = machine.placement(PurePosixPath("/srv/x")).machine

    assert isinstance(placed, AnchoredConfig)
    assert placed.anchor.shadow is None
