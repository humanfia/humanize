"""The `local` env driver Humanize ships: this machine, opened as itself."""

from __future__ import annotations

import tomllib
from pathlib import Path

import pydantic
import pytest

import hmz.envdrivers
from hmz.envdrivers import (
    CanDiscover,
    CanExec,
    CanSweep,
    Config,
    EnvDriver,
    OpenRequest,
    Sandbox,
)
from hmz.envdrivers.builtin.local.local_driver import LocalConfig, LocalDriver

#: Where the package is, as Humanize ships it.
PACKAGE = Path(hmz.envdrivers.__file__).parent / "builtin" / "local"


def test_its_manifest_says_what_local_always_could_do() -> None:
    said = tomllib.loads((PACKAGE / "hmz.toml").read_text())

    assert (said["type"], said["id"]) == ("env-driver", "local")
    assert said["driver"] == {
        "object": "hmz.envdrivers.builtin.local.local_driver:LocalDriver",
        "env-mixins": ["cpu", "memory", "gpu", "image"],
        "pool": "none",
        "here-default": True,
    }


def test_it_is_an_env_driver_that_neither_sweeps_discovers_nor_runs_commands() -> None:
    driver = LocalDriver()

    assert isinstance(driver, EnvDriver)
    assert not isinstance(driver, CanSweep | CanDiscover | CanExec)
    assert driver.config is LocalConfig


def test_a_runtime_of_it_has_no_settings() -> None:
    assert set(LocalConfig.model_fields) == set(Config.model_fields)
    assert LocalConfig.model_validate({"name": ""}) == LocalConfig()
    with pytest.raises(pydantic.ValidationError):
        LocalConfig.model_validate({"host": "box"})


async def test_it_opens_this_machine_in_the_directory_asked_leaving_resources_unsaid() -> (
    None
):
    asked = OpenRequest(name="hmz-env-1", machine="", workdir="~/repo", cpu_count=64)

    box = await LocalDriver().open(LocalConfig(), asked)

    assert box == Sandbox(
        handle="hmz-env-1", target="local", workdir="~/repo", managed=False
    )
    # What this machine has is found where it is asked, as it always was: not said here.
    assert "resources" not in box.model_fields_set


async def test_closing_and_checking_it_ask_nothing_of_anyone() -> None:
    driver = LocalDriver()
    box = await driver.open(LocalConfig(), OpenRequest(name="n", machine=""))

    await driver.close(box)
    await driver.close(box)
    checked = await driver.check(LocalConfig())

    assert checked.ok
    assert checked.resources is None
