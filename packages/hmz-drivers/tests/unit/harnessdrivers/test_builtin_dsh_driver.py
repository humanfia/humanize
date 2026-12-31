"""`hmz.harnessdrivers.builtin.dsh`: DeepSeek Harness's driver, and what it says of itself."""

from __future__ import annotations

import tomllib
from pathlib import Path

import pytest

from hmz.harnessdrivers import (
    CanAccount,
    CanAdopt,
    CanHarnessFlows,
    CanInstall,
    CanListModels,
    CanMirror,
    CanReadTraces,
    CanTally,
    HarnessDriver,
)
from hmz.harnessdrivers.builtin.dsh import dsh_driver
from hmz.harnessdrivers.builtin.dsh.dsh_driver import MODELS, DshDriver
from hmz.harnessdrivers.builtin.dsh.dsh_driver.agent import DshAgent, DshAgentConfig
from hmz.harnessdrivers.builtin.dsh.dsh_driver.profile import EFFORTS, PROFILE, SDK

#: The package's directory, and the `hmz/pyproject.toml` whose `dsh` extra its dependencies are.
HERE = Path(dsh_driver.__file__).parents[1]
PYPROJECT = (
    Path(__file__).resolve().parents[5] / "packages" / "hmz-drivers" / "pyproject.toml"
)


def test_it_is_a_driver_of_dsh_with_every_capability_but_flows() -> None:
    driver = DshDriver()

    assert isinstance(driver, HarnessDriver)
    assert driver.profile is PROFILE
    assert (driver.agent, driver.config) == (DshAgent, DshAgentConfig)
    assert PROFILE.name == "dsh"
    assert set(PROFILE.aliases) == {"dsh", "deepseek-harness"}
    assert PROFILE.efforts == EFFORTS == ("max", "high", "low", "off")
    for capability in (
        CanListModels,
        CanReadTraces,
        CanAdopt,
        CanTally,
        CanMirror,
        CanInstall,
        CanAccount,
    ):
        assert isinstance(driver, capability)
    assert not isinstance(driver, CanHarnessFlows)


def test_its_manifest_names_it_and_its_dependencies_are_the_dsh_extra() -> None:
    said = tomllib.loads((HERE / "hmz.toml").read_text())
    extra = tomllib.loads(PYPROJECT.read_text())["project"]["optional-dependencies"]

    assert said["id"] == PROFILE.name
    assert said["driver"]["object"] == (
        "hmz.harnessdrivers.builtin.dsh.dsh_driver:DshDriver"
    )
    assert said["driver"]["aliases"] == ["deepseek-harness"]
    assert said["driver"]["agent-mixins"] == ["goal-command"]
    assert said["dependencies"] == extra["dsh"]
    assert SDK in said["dependencies"]


def test_its_models_are_the_official_adapters_whatever_it_runs() -> None:
    def run(*_argv: str) -> str:
        raise AssertionError("its SDK has no request that lists its models")

    said = DshDriver().listing()

    assert said.advisory == MODELS == ("deepseek-v4-flash", "deepseek-v4-pro")
    assert [one.name for one in said.read(PROFILE, run)] == list(MODELS)


def test_its_sessions_are_listed_by_the_directory_their_log_is_in() -> None:
    said = DshDriver().adoption()

    assert said.logs == ("sessions/*/*/session.v*.jsonl",)
    assert said.ident is not None
    assert said.ident(Path("sessions/p/abc/session.v2.jsonl")) == "abc"
    assert said.package == "deepseek_harness"
    assert not said.carried


@pytest.mark.parametrize(
    ("time", "seconds"),
    [
        (1_900_000_000_000, 1_900_000_000.0),
        (1_900_000_000, 1_900_000_000.0),
        ("2026-01-01T00:00:00", 1_767_225_600.0),
        ("never", None),
        (True, None),
        (None, None),
    ],
)
def test_a_row_is_placed_by_its_time(time: object, seconds: float | None) -> None:
    assert DshDriver().tallying().written({"time": time}) == seconds


def test_only_an_assistant_message_spent_anything() -> None:
    said = DshDriver().tallying()
    answered = {
        "type": "assistant/message",
        "data": {
            "message": {"source": {"model": "deepseek-v3"}},
            "usage": {"inputTokens": 3, "outputTokens": 4, "cacheReadTokens": 0},
        },
    }

    assert said.spent(answered) == (
        "deepseek-v3",
        7,
        {"input": 3.0, "output": 4.0},
        None,
    )
    assert said.spent(
        {"type": "user/message", "data": {"usage": {"inputTokens": 9}}}
    ) == (
        None,
        0,
        {},
        None,
    )
    assert {kind for kind, _ in said.kinds} == {
        "input",
        "output",
        "cache_read",
        "cache_write",
    }


def test_its_home_and_its_runtime_stay_here() -> None:
    said = DshDriver().mirroring()

    assert said.state_paths == ("~/.dsh",)
    assert said.launched == ("dsh-jsonrpc-agent-",)


def test_it_is_its_sdk_and_no_program(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    asked: list[Path] = []

    def native_ready(where: Path) -> bool:
        asked.append(where)
        return False

    from hmz.harnessdrivers.builtin.dsh.dsh_driver import agent

    monkeypatch.setattr(agent, "native_ready", native_ready)
    said = DshDriver().installing()

    assert said.modules == ("deepseek_harness", "dotenv")
    assert said.programless
    assert said.requirement == f"'{SDK}' 'python-dotenv>=1.2.3'"
    assert said.ready is not None
    assert not said.ready(tmp_path)
    assert asked == [tmp_path]


def test_an_account_of_it_is_made_by_its_own_ways_alone() -> None:
    said = DshDriver().accounting()

    assert said.ways == "own"
