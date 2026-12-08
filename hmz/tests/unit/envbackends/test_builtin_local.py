"""The `local` env backend Humanize ships: this machine, opened as itself."""

from __future__ import annotations

import shutil
import tomllib
from pathlib import Path

import pydantic
import pytest

import hmz
from hmz.envbackends import (
    CanDiscover,
    CanExec,
    CanSweep,
    Config,
    EnvBackend,
    OpenRequest,
)
from hmz.envbackends.builtin.local.local_backend import (
    LocalBackend,
    LocalConfig,
    gpus_of,
)


def _nowhere(name: str, *_: object, **__: object) -> None:
    """No program on PATH: no `nvidia-smi` to run."""
    del name


#: Where the package is, as Humanize ships it.
PACKAGE = Path(hmz.__file__).parent / "envbackends" / "builtin" / "local"


def test_its_manifest_says_what_local_always_could_do() -> None:
    said = tomllib.loads((PACKAGE / "hmz.toml").read_text())

    assert (said["type"], said["id"]) == ("env-backend", "local")
    assert said["backend"] == {
        "object": "local_backend:LocalBackend",
        "env-mixins": ["cpu", "memory", "gpu", "image"],
        "pool": "none",
        "here-default": True,
    }


def test_it_is_an_env_backend_that_neither_sweeps_discovers_nor_runs_commands() -> None:
    backend = LocalBackend()

    assert isinstance(backend, EnvBackend)
    assert not isinstance(backend, CanSweep | CanDiscover | CanExec)
    assert backend.config is LocalConfig


def test_a_runtime_of_it_has_no_settings() -> None:
    assert set(LocalConfig.model_fields) == set(Config.model_fields)
    assert LocalConfig.model_validate({"name": ""}) == LocalConfig()
    with pytest.raises(pydantic.ValidationError):
        LocalConfig.model_validate({"host": "box"})


async def test_it_opens_this_machine_in_the_directory_asked_given_all_of_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(shutil, "which", _nowhere)
    asked = OpenRequest(name="hmz-env-1", runtime="", workdir="~/repo", cpu_count=64)

    box = await LocalBackend().open(LocalConfig(), asked)

    assert (box.handle, box.target, box.workdir, box.managed) == (
        "hmz-env-1",
        "local",
        "~/repo",
        False,
    )
    # The whole machine, whatever the role asked; with no nvidia-smi, no GPUs.
    assert box.resources.cpu_count >= 1
    assert box.resources.memory > 0
    assert (box.resources.gpu_count, box.resources.gpu_memory) == (0, 0)


LISTED = [
    "0, GPU-aaaa, 81920",
    "1, GPU-bbbb, 40960",
    "2, GPU-cccc, 81920",
]


@pytest.mark.parametrize(
    ("visible", "seen"),
    [
        (None, (3, 40960 << 20)),
        ("0,2", (2, 81920 << 20)),
        ("GPU-bb", (1, 40960 << 20)),
        ("2,x,0", (1, 81920 << 20)),
        ("", (0, 0)),
    ],
)
def test_the_gpus_seen_are_those_cuda_visible_devices_leaves(
    visible: str | None, seen: tuple[int, int]
) -> None:
    assert gpus_of(LISTED, visible) == seen


async def test_closing_and_checking_it_ask_nothing_of_anyone(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(shutil, "which", _nowhere)
    backend = LocalBackend()
    box = await backend.open(LocalConfig(), OpenRequest(name="n", runtime=""))

    await backend.close(box)
    await backend.close(box)
    checked = await backend.check(LocalConfig())

    assert checked.ok
    assert checked.resources is None
