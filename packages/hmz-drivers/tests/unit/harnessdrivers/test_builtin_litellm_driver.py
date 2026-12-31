"""Humanize's own litellm harness driver: what its `hmz.toml` and its object say of it.

A model called from this process: a driver with every capability but adopting and flowing,
whose turns work in no environment and take the flow's tools as functions alone.
"""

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
from hmz.harnessdrivers.builtin.litellm import litellm_driver
from hmz.harnessdrivers.builtin.litellm.litellm_driver import PROFILE, LiteLLMDriver
from hmz.harnessdrivers.builtin.litellm.litellm_driver.litellm_agent import (
    LITELLM_SDK,
    LiteLLMAgent,
    LiteLLMAgentConfig,
)

HERE = Path(litellm_driver.__file__).parents[1]
PYPROJECT = Path(__file__).parents[5] / "packages" / "hmz-drivers" / "pyproject.toml"


def _manifest() -> dict[str, object]:
    return tomllib.loads((HERE / "hmz.toml").read_text(encoding="utf-8"))


def test_it_is_a_driver_of_the_id_its_manifest_names() -> None:
    said = _manifest()
    driver = LiteLLMDriver()

    assert isinstance(driver, HarnessDriver)
    assert said["id"] == PROFILE.name == "litellm"
    assert PROFILE.aliases == ("litellm",)
    assert driver.agent is LiteLLMAgent
    assert driver.config is LiteLLMAgentConfig
    assert said["driver"] == {
        "object": "hmz.harnessdrivers.builtin.litellm.litellm_driver:LiteLLMDriver",
        "agent-mixins": ["fork"],
        "reflective": ["mcp"],
        "environment": False,
        "order": 140,
    }


@pytest.mark.parametrize(
    "capability",
    [CanListModels, CanReadTraces, CanTally, CanMirror, CanInstall, CanAccount],
)
def test_it_has_every_capability_a_model_called_here_has(capability: type) -> None:
    assert isinstance(LiteLLMDriver(), capability)


@pytest.mark.parametrize("capability", [CanAdopt, CanHarnessFlows])
def test_it_has_none_of_the_rest(capability: type) -> None:
    assert not isinstance(LiteLLMDriver(), capability)


def test_it_is_installed_by_its_extra_and_starts_no_program(tmp_path: Path) -> None:
    said = LiteLLMDriver().installing()

    assert said.modules == ("litellm",)
    assert said.programless
    assert said.requirement == f"'{LITELLM_SDK}'"
    assert said.ready is not None
    assert not said.ready(tmp_path)
    assert PROFILE.installs == f"pip install '{LITELLM_SDK}'"


def test_its_pin_is_the_one_its_extra_installs() -> None:
    extras = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))["project"][
        "optional-dependencies"
    ]
    assert LITELLM_SDK in extras["litellm"]
    assert _manifest()["dependencies"] == extras["litellm"]


def test_its_accounts_are_made_by_its_own_ways_alone() -> None:
    assert LiteLLMDriver().accounting().ways == "own"


def test_its_state_is_the_conversations_humanize_keeps_for_it() -> None:
    assert LiteLLMDriver().mirroring().state_paths == ("~/.local/state/hmz/litellm",)


def test_an_answer_is_what_its_request_spent_and_anything_else_nothing() -> None:
    tallying = LiteLLMDriver().tallying()
    answer = {
        "message": {
            "role": "assistant",
            "provider": "openai",
            "model": "gpt-x",
            "usage": {"input": 10, "output": 5, "cache_read": 3, "cache_write": 0},
            "timestamp": "2026-01-01T00:00:00Z",
        }
    }

    assert tallying.spent(answer) == (
        "openai/gpt-x",
        18,
        {"input": 10.0, "output": 5.0, "cache_read": 3.0},
        None,
    )
    assert tallying.spent({"message": {"role": "user"}}) == (None, 0, {}, None)
    assert tallying.written(answer) == 1_767_225_600.0
    assert tallying.written({"message": {}, "timestamp": 1_767_225_600_000}) == (
        1_767_225_600.0
    )
    assert tallying.written({"message": {}}) is None
    assert not tallying.everywhere
    assert tallying.hour is None
