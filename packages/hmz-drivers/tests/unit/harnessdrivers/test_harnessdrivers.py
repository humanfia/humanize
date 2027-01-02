"""The harness driver interface: what a driver is, the capabilities, the profile and the engine.

A driver is told apart by `isinstance` alone, against the protocols `hmz.harnessdrivers`
hands out: the three attributes every one has, and one method per optional capability.
"""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any

import pytest

from hmz import harnessdrivers
from hmz.harnessdrivers import (
    UNSAID,
    Accounting,
    Adoption,
    CanAccount,
    CanAdopt,
    CanHarnessFlows,
    CanInstall,
    CanListModels,
    CanMirror,
    CanReadTraces,
    CanTally,
    Flowing,
    HarnessDriver,
    Installing,
    Listing,
    Mirroring,
    Profile,
    Tallying,
    alike,
    engine,
    profile,
)

#: What every one of the capabilities is asked by, and the protocol it is told apart by.
CAPABILITIES: tuple[tuple[type, str], ...] = (
    (CanListModels, "listing"),
    (CanReadTraces, "collect"),
    (CanAdopt, "adoption"),
    (CanTally, "tallying"),
    (CanMirror, "mirroring"),
    (CanHarnessFlows, "flowing"),
    (CanInstall, "installing"),
    (CanAccount, "accounting"),
)

PROFILE = Profile(
    name="toy",
    aliases=("toy", "t"),
    home_var="TOY_HOME",
    home_dir=".toy",
    logs=("sessions/{ident}.jsonl",),
    efforts=("high", "low"),
)


class Bare:
    """A driver with nothing but what every one has."""

    profile = PROFILE
    agent = engine.AgentBase
    config = engine.AgentConfig


def test_a_driver_is_its_profile_agent_and_config() -> None:
    assert isinstance(Bare(), HarnessDriver)

    class Half:
        profile = PROFILE
        agent = engine.AgentBase

    assert not isinstance(Half(), HarnessDriver)


@pytest.mark.parametrize(("capability", "method"), CAPABILITIES)
def test_a_capability_is_one_method(capability: type, method: str) -> None:
    assert not isinstance(Bare(), capability)

    def answer(*_: Any) -> None:
        return None

    able = type("Able", (Bare,), {method: answer})()
    assert isinstance(able, capability)
    assert isinstance(able, HarnessDriver)


def test_every_record_is_frozen_and_says_nothing_by_default() -> None:
    def read(*_: Any) -> list[Any]:
        return []

    records: list[Any] = [
        Listing(read=read),
        Adoption(),
        Tallying(kinds=(), spent=lambda _: (None, 0, {}, None), written=lambda _: None),
        Mirroring(),
        Flowing(),
        Installing(),
        Accounting(),
    ]
    for one in records:
        with pytest.raises(dataclasses.FrozenInstanceError):
            one.__setattr__(dataclasses.fields(one)[0].name, None)
    assert Adoption().carried is False
    assert Installing().ready is None
    assert Accounting() == Accounting(ways="any")


def test_a_profile_says_what_a_cli_is() -> None:
    assert PROFILE.takes("high")
    assert not PROFILE.takes("xhigh")
    assert PROFILE.logged("abc") == ("sessions/abc.jsonl",)
    assert PROFILE.directory({"TOY_HOME": "/elsewhere", "HOME": "/me"}) == Path(
        "/elsewhere"
    )
    unsaid = dataclasses.replace(PROFILE, efforts=(UNSAID,))
    assert unsaid.takes("anything")
    assert alike("ANTHROPIC_OAUTH_TOKEN") == (
        "CLAUDE_CODE_OAUTH_TOKEN",
        "ANTHROPIC_OAUTH_TOKEN",
    )


def test_the_interface_and_the_engine_hand_out_what_they_name() -> None:
    for module in (harnessdrivers, engine, profile):
        missing = [one for one in module.__all__ if not hasattr(module, one)]
        assert not missing, missing
    assert issubclass(engine.CommandSessionBase, engine.SessionBase)
    assert issubclass(engine.StreamSessionBase, engine.SessionBase)


@pytest.mark.parametrize(
    "name",
    [
        "AnchorConfig",
        "AnchoredConfig",
        "Fence",
        "Home",
        "Virtual",
        "anchored",
        "copied",
        "elsewhere",
        "fetched",
        "inside",
        "merged",
        "merger",
        "natives",
        "open_everywhere",
        "providers",
        "runs_elsewhere",
        "spawnable",
        "supervises",
        "unlinked",
    ],
)
def test_the_engine_has_nothing_to_start_a_cli_or_fence_it_with(name: str) -> None:
    """Whoever still takes one is told which, by Python itself."""
    from hmz.harnessdrivers import engine

    assert name not in engine.__all__
    with pytest.raises(ImportError, match=f"cannot import name '{name}'"):
        exec(f"from hmz.harnessdrivers.engine import {name}", {})  # noqa: S102
