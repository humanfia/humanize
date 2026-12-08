"""The `local` env backend Humanize ships: this machine, opened as itself."""

from __future__ import annotations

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
    Sandbox,
)
from hmz.envbackends.builtin.local.local_backend import LocalBackend, LocalConfig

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


async def test_it_opens_this_machine_in_the_directory_asked_leaving_resources_unsaid() -> (
    None
):
    asked = OpenRequest(name="hmz-env-1", runtime="", workdir="~/repo", cpu_count=64)

    box = await LocalBackend().open(LocalConfig(), asked)

    assert box == Sandbox(
        handle="hmz-env-1", target="local", workdir="~/repo", managed=False
    )
    # What this machine has is found where it is asked, as it always was: not said here.
    assert "resources" not in box.model_fields_set


async def test_closing_and_checking_it_ask_nothing_of_anyone() -> None:
    backend = LocalBackend()
    box = await backend.open(LocalConfig(), OpenRequest(name="n", runtime=""))

    await backend.close(box)
    await backend.close(box)
    checked = await backend.check(LocalConfig())

    assert checked.ok
    assert checked.resources is None
