"""`hmz.harnessdrivers.builtin.qwen.qwen_driver`: Qwen Code as a harness driver of hmz's own."""

from __future__ import annotations

import tomllib
from pathlib import Path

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
from hmz.harnessdrivers.builtin.qwen import qwen_driver
from hmz.harnessdrivers.builtin.qwen.qwen_agent import (
    QwenCodeAgent,
    QwenCodeAgentConfig,
)
from hmz.harnessdrivers.builtin.qwen.qwen_driver import PROFILE, QwenDriver

MANIFEST = tomllib.loads((Path(qwen_driver.__file__).parent / "hmz.toml").read_text())


def test_it_is_a_driver_answering_every_name_its_manifest_gives() -> None:
    driver = QwenDriver()
    assert isinstance(driver, HarnessDriver)
    assert (driver.profile, driver.agent, driver.config) == (
        PROFILE,
        QwenCodeAgent,
        QwenCodeAgentConfig,
    )
    assert PROFILE.name == MANIFEST["id"] == "qwen"
    assert set(PROFILE.aliases) == {MANIFEST["id"], *MANIFEST["driver"]["aliases"]}
    assert MANIFEST["driver"]["object"] == (
        "hmz.harnessdrivers.builtin.qwen.qwen_driver:QwenDriver"
    )


def test_it_has_the_capabilities_its_tables_had_and_no_others() -> None:
    driver = QwenDriver()
    for has in (CanListModels, CanReadTraces, CanAdopt, CanMirror):
        assert isinstance(driver, has), has
    for lacks in (CanTally, CanHarnessFlows, CanInstall, CanAccount):
        assert not isinstance(driver, lacks), lacks


def test_its_models_are_the_two_it_ships_pointed_at_asked_of_nothing() -> None:
    listing = QwenDriver().listing()

    def unasked(*argv: str) -> str:
        raise AssertionError(argv)

    read = listing.read(PROFILE, unasked)
    assert listing.advisory == ("qwen3-coder-plus", "qwen3-coder-flash")
    assert [one.name for one in read] == list(listing.advisory)
    assert all(one.efforts == PROFILE.efforts for one in read)
    assert not listing.unladdered


def test_a_session_of_its_own_is_found_by_its_log_and_carried_on() -> None:
    adoption = QwenDriver().adoption()
    assert adoption.logs == ("projects/{plain}/chats/*.jsonl",)
    assert adoption.ident is not None
    assert adoption.ident(Path("projects/-w/chats/abc-1.jsonl")) == "abc-1"
    assert adoption.carried
    assert adoption.stored is None


def test_its_state_is_its_home() -> None:
    assert QwenDriver().mirroring().state_paths == ("~/.qwen",)


def test_its_profile_is_well_formed() -> None:
    assert PROFILE.efforts == ("max", "xhigh", "high", "medium", "low", "none")
    assert all("{ident}" in one for one in PROFILE.logs)
    assert PROFILE.endpoint in PROFILE.accounts()
    assert PROFILE.routes in {one.name for one in PROFILE.ways}
    for rung in PROFILE.efforts:
        assert PROFILE.takes(rung)
