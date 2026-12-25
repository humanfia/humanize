"""`hmz.model.agents`: what an agent is, written down."""

from __future__ import annotations

import pytest

from hmz.daemon._internal.model.agents import (
    NativeCommand,
    Runs,
    parted,
    read_back,
    written,
)


@pytest.mark.parametrize(
    ("said", "model", "effort"),
    [
        ("claude-opus-5", "claude-opus-5", ""),
        ("claude-opus-5:high", "claude-opus-5", "high"),
        ("gpt-5:xhigh", "gpt-5", "xhigh"),
        ("model:extra-high", "model", "extra-high"),
        ("model:as configured", "model", "as configured"),
        ("model:x_high", "model", "x_high"),
        ("model:High", "model", "High"),
        ("model:swarmmax", "model", "swarmmax"),
        ("model:", "model", ""),
        ("model: ", "model", " "),
        ("", "", ""),
        # What follows the last colon is the model's own unless it is spelled as an effort.
        ("custom_provider:gateway/m", "custom_provider:gateway/m", ""),
        ("llama3:8b", "llama3:8b", ""),
        ("qwen3:latest:auto", "qwen3:latest", "auto"),
        ("qwen3:latest", "qwen3", "latest"),
        ("provider/model:7", "provider/model:7", ""),
        ("a:b-", "a:b-", ""),
    ],
)
def test_parted_splits_model_from_effort(said: str, model: str, effort: str) -> None:
    assert parted(said) == (model, effort)


@pytest.mark.parametrize(
    ("runs", "word"),
    [
        (Runs("claude/opus:high"), "claude/opus:high"),
        (Runs("claude/opus:high", "work"), "claude@work/opus:high"),
        (Runs("smart"), "smart"),
    ],
)
def test_an_agent_is_read_back_as_it_was_written(runs: Runs, word: str) -> None:
    assert written(runs) == word
    assert read_back(word) == runs


@pytest.mark.parametrize(
    ("said", "runs"),
    [
        ("claude/opus", Runs("claude/opus:auto")),
        ("claude@team/opus:max", Runs("claude/opus:max", "team")),
        ("mcode/gw:route/m", Runs("mcode/gw:route/m:auto")),
    ],
)
def test_no_effort_reads_back_as_auto(said: str, runs: Runs) -> None:
    assert read_back(said) == runs


@pytest.mark.parametrize(
    "said",
    [
        None,
        3,
        "",
        "/opus:high",
        "claude/",
        "2fast",
        "smart@work",
        " smart",
        "bad cli/opus",
        "claude@bad name/opus",
        "claude@/opus",
        "claude/mo\ndel",
    ],
)
def test_what_is_not_an_agent_reads_back_as_none(said: object) -> None:
    assert read_back(said) is None


def test_a_word_a_harness_is_named_is_no_virtual_nous() -> None:
    assert read_back("codex") == Runs("codex")
    assert read_back("codex", harness={"codex"}.__contains__) is None
    assert read_back("smart", harness={"codex"}.__contains__) == Runs("smart")


def test_a_native_command_is_a_plain_value() -> None:
    one = NativeCommand("/", "compact", "Compact the conversation", "call")
    assert one == NativeCommand("/", "compact", "Compact the conversation", "call")
    assert {one: 1}[one] == 1
