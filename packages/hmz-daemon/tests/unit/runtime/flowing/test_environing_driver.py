"""A machine an env driver package opens, with the driver it is called on stood in for."""

from __future__ import annotations

import types
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any, cast

import pytest

import hmz.places
from hmz.coganchor.machines import AnchoredConfig
from hmz.envdrivers import OpenRequest, Resources, Sandbox
from hmz.flows import EnvConnectionError
from hmz.runtime.envdriving import hosting
from hmz.runtime.flowing import same
from hmz.runtime.flowing.environing import MachineEnvDriver
from hmz.runtime.flowing.environing_driver import DriverMachine
from hmz.runtime.flowing.here import Here

if TYPE_CHECKING:
    from collections.abc import Sequence


class _Host:
    """A driver's host: every machine opened is `box`, read back from what it set alone."""

    def __init__(self, box: Sandbox) -> None:
        self.box = Sandbox.model_validate(
            box.model_dump(mode="json", exclude_unset=True)
        )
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

    def unfenced(self, config: dict[str, Any]) -> bool | None:
        del config
        return None


def _machine(
    monkeypatch: pytest.MonkeyPatch, box: Sandbox, workdir: str = "/srv/x"
) -> tuple[DriverMachine, _Host]:
    host = _Host(box)

    def hosted(driver: object) -> _Host:
        del driver
        return host

    monkeypatch.setattr(hosting, "hosted", hosted)
    package = cast("Any", types.SimpleNamespace(id="docker"))
    machine = DriverMachine(package, "", {"name": ""}, PurePosixPath(workdir))
    return machine, host


async def test_an_amount_the_driver_leaves_unset_is_what_the_machine_has(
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
    monkeypatch.setattr(hmz.places, "state", lambda: tmp_path)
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
    # Not the driver's to take down: it did not bring it up.
    assert host.closed == []


def _shadow(machine: DriverMachine, workdir: str = "/srv/x") -> str | None:
    placed = machine.placement(PurePosixPath(workdir)).machine
    assert isinstance(placed, AnchoredConfig)
    return placed.anchor.shadow


def _shadow_of(env: MachineEnvDriver) -> str | None:
    placed = env.placement().machine
    assert isinstance(placed, AnchoredConfig)
    return placed.anchor.shadow


async def _unmanaged(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, said: tuple[int, str] | None = None
) -> tuple[DriverMachine, list[list[str]]]:
    """A machine no driver says anything of, opened, whose `/srv/x` is a directory here.

    Asked for what is at a path there, it says `said`: its status and what it printed.
    """
    monkeypatch.setattr(hmz.places, "state", lambda: tmp_path / "state")

    def seen(path: str) -> same.Seen:
        return same.Seen(path, 7)

    monkeypatch.setattr(same, "looks", seen)
    box = Sandbox(handle="h", target="ssh://box", workdir="/srv/x", managed=False)
    machine, _ = _machine(monkeypatch, box)
    await machine.absolute(PurePosixPath("/srv/x"))
    asked: list[list[str]] = []

    async def run(argv: Sequence[str], cwd: PurePosixPath) -> tuple[int, str, str]:
        del cwd
        asked.append(list(argv))
        if said is None:
            raise EnvConnectionError("the connection to box was lost")
        return said[0], said[1], ""

    monkeypatch.setattr(machine, "run", run)
    return machine, asked


async def test_an_unmanaged_machine_not_looked_at_is_mirrored_apart(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A shared home, or this very machine, may be what it has there."""
    machine, _ = await _unmanaged(monkeypatch, tmp_path)

    shadow = _shadow(machine)

    assert shadow is not None
    assert Path(shadow).is_relative_to(tmp_path / "state" / "envs" / "mirrors")


@pytest.mark.parametrize(
    ("said", "is_apart"),
    [
        ((0, "8 ef53\n"), False),
        ((0, "  8  6969\n"), False),
        ((0, "8 local\n"), False),
        ((0, "7 ef53\n"), True),
        ((0, "7 6969\n"), True),
        # sshfs, cifs and 9p, and what is not known.
        ((0, "8 65735546\n"), True),
        ((0, "8 ff534d42\n"), True),
        ((0, "8 1021997\n"), True),
        ((0, "8 \n"), True),
        ((0, "what ef53\n"), True),
        ((1, ""), True),
    ],
)
async def test_a_workdir_is_mirrored_at_its_own_path_only_where_it_is_another(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    said: tuple[int, str],
    is_apart: bool,
) -> None:
    machine, asked = await _unmanaged(monkeypatch, tmp_path, said)

    await machine.settles(PurePosixPath("/srv/x"))

    assert (_shadow(machine) is not None) is is_apart
    assert [argv[-1] for argv in asked] == ["/srv/x"]
    # Looked at once: what the machine said holds while it is open.
    await machine.settles(PurePosixPath("/srv/x"))
    assert len(asked) == 1


@pytest.mark.parametrize(
    ("here", "is_apart"), [(same.Another(), False), (same.Unknown(), True)]
)
async def test_what_is_told_here_alone_asks_the_machine_nothing(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    here: same.Another | same.Unknown,
    is_apart: bool,
) -> None:
    machine, asked = await _unmanaged(monkeypatch, tmp_path, (0, "8 ef53\n"))

    def told(path: str) -> same.Another | same.Unknown:
        del path
        return here

    monkeypatch.setattr(same, "looks", told)

    await machine.settles(PurePosixPath("/srv/x"))

    assert (_shadow(machine) is not None) is is_apart
    assert asked == []


async def test_a_workdir_holding_what_humanize_keeps_is_not_mirrored_within_itself(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A mirror there would hold itself: it is at the workdir's path, where it is refused."""
    machine, _ = await _unmanaged(monkeypatch, tmp_path, (0, "7 ef53\n"))
    whole = str(tmp_path)

    assert _shadow(machine, whole) is None, "nor where it is not looked at yet"
    await machine.settles(PurePosixPath(whole))

    assert _shadow(machine, whole) is None


async def test_a_machine_that_could_not_be_asked_is_asked_again(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    machine, asked = await _unmanaged(monkeypatch, tmp_path)
    env = MachineEnvDriver(machine, PurePosixPath("/srv/x"))

    async def mkdir(
        path: PurePosixPath, *, beneath: PurePosixPath | None = None
    ) -> None:
        del path, beneath

    monkeypatch.setattr(machine, "mkdir", mkdir)

    sub = await env.derive_subdir("sub")

    assert _shadow_of(sub) is not None
    assert len(asked) == 1

    async def another(argv: Sequence[str], cwd: PurePosixPath) -> tuple[int, str, str]:
        del argv, cwd
        return 0, "8 ef53\n", ""

    monkeypatch.setattr(machine, "run", another)
    sub = await env.derive_subdir("sub")

    assert _shadow_of(sub) is None


async def test_a_sandboxes_path_is_carried_into_its_anchors_target_paths(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    box = Sandbox(
        handle="h",
        target="ssh://hpc",
        workdir="/srv/x",
        managed=False,
        path=("~/.local/bin", "/opt/tools/bin"),
    )
    machine, _ = _machine(monkeypatch, box)
    await machine.absolute(PurePosixPath("/srv/x"))

    placed = machine.placement(PurePosixPath("/srv/x")).machine

    assert isinstance(placed, AnchoredConfig)
    assert placed.anchor.target_paths == ("~/.local/bin", "/opt/tools/bin")
