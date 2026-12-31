"""opencode's and mimocode's model listing, and where mimocode's launcher keeps its binary."""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from hmz.harnessdrivers.builtin.mimo import mimo_driver
from hmz.harnessdrivers.builtin.mimo.mimo_driver.mimo_profile import PROFILE as MIMO
from hmz.harnessdrivers.builtin.opencode.opencode_driver import read_models
from hmz.harnessdrivers.builtin.opencode.opencode_driver.opencode_profile import (
    PROFILE,
    VARIANTS,
)

if TYPE_CHECKING:
    from collections.abc import Callable


def _entry(model: str, **said: object) -> str:
    """One model as `models --verbose` prints it: its line, then its entry, indented."""
    provider, _, name = model.partition("/")
    entry = {"id": name, "providerID": provider, **said}
    return f"{model}\n{json.dumps(entry, indent=2)}\n"


def _asked(said: str) -> tuple[list[list[str]], Callable[..., str]]:
    asked: list[list[str]] = []

    def run(argv: list[str], **kwargs: object) -> str:
        del kwargs
        asked.append(argv)
        return said

    return asked, run


def test_a_model_is_at_the_variants_its_entry_lists_in_the_ladder_s_order() -> None:
    said = (
        "Performing one time database migration, may take a few minutes...\n"
        + _entry("opencode/beam", variants={"low": {}, "high": {}, "max": {}})
        + _entry("opencode/pickle", variants={})
        + _entry("openai/gpt", variants={"none": {}, "minimal": {}, "xhigh": {}})
    )
    asked, run = _asked(said)

    found = read_models(PROFILE, run)

    assert asked == [["models", "--verbose"]]
    assert [(one.name, one.efforts) for one in found] == [
        ("opencode/beam", ("max", "high", "low")),
        ("opencode/pickle", ()),
        ("openai/gpt", ("xhigh", "minimal", "none")),
    ]


def test_mimocode_s_size_after_a_model_is_not_its_name() -> None:
    said = _entry("xiaomi/mimo-v2.6-pro — window 1.05M, compacts at 944K", variants={})
    _, run = _asked(said)

    [found] = read_models(MIMO, run)

    assert (found.name, found.efforts) == ("xiaomi/mimo-v2.6-pro", ())


def test_a_listing_with_no_entries_is_at_the_whole_ladder() -> None:
    _, run = _asked("anthropic/sonnet\nopenai/gpt — window 400K\n\n")

    found = read_models(PROFILE, run)

    assert [(one.name, one.efforts) for one in found] == [
        ("anthropic/sonnet", VARIANTS),
        ("openai/gpt", VARIANTS),
    ]


def test_an_entry_saying_nothing_of_variants_is_at_the_whole_ladder() -> None:
    _, run = _asked(_entry("anthropic/sonnet", cost={"input": 1}))

    [found] = read_models(PROFILE, run)

    assert found.efforts == VARIANTS


def test_a_model_listed_twice_is_one_model() -> None:
    _, run = _asked(
        "xiaomi/flash\n"
        + _entry("xiaomi/flash", variants={"high": {}})
        + _entry("xiaomi/pro", variants={})
    )

    found = read_models(MIMO, run)

    assert [(one.name, one.efforts) for one in found] == [
        ("xiaomi/flash", ("high",)),
        ("xiaomi/pro", ()),
    ]


def test_current_opencode_lists_models_without_a_shared_service() -> None:
    """REQ-HRNDRV-005 REQ-HRNDRV-006: use v2's private server for its catalogue."""
    asked: list[list[str]] = []

    def run(argv: list[str]) -> str:
        asked.append(argv)
        if "--verbose" in argv:
            raise ValueError("Unrecognized flag: --verbose in command opencode models")
        if argv == ["--version"]:
            return "opencode v2.6.7"
        return "openai/gpt\n"

    [found] = read_models(PROFILE, run)
    assert found.name == "openai/gpt"
    assert asked[-1] == ["models", "--standalone"]


def test_a_cli_refusing_verbose_is_asked_plainly() -> None:
    asked: list[list[str]] = []

    def run(argv: list[str], **kwargs: object) -> str:
        del kwargs
        asked.append(argv)
        if "--verbose" in argv:
            raise ValueError("mimo exited 1: Unknown argument: verbose")
        return "xiaomi/pro — window 1.05M\n"

    [found] = read_models(MIMO, run)

    assert asked == [["models", "--verbose"], ["models"]]
    assert (found.name, found.efforts) == ("xiaomi/pro", VARIANTS)


def test_an_entry_belongs_to_the_model_on_the_line_before_it_alone() -> None:
    _, run = _asked(
        _entry("opencode/beam", variants={"high": {}}) + '{"variants": {}}\n'
    )

    [found] = read_models(PROFILE, run)

    assert found.efforts == ("high",)


@pytest.mark.parametrize("name", ["mimo", "mimo.exe"])
def test_mimocode_s_launcher_runs_the_binary_its_install_vendored(name: str) -> None:
    package = Path("/lib/node_modules/@mimo-ai/cli")
    programs = mimo_driver.vendored(str(package / "mimo.js"), ("/usr/bin/env", "node"))
    assert str(package / "vendor" / name) in programs


def test_mimocode_keeps_its_vendored_binary_here() -> None:
    assert mimo_driver.MimoDriver().mirroring().programs is mimo_driver.vendored
