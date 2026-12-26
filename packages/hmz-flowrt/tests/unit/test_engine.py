"""The engine slot: what `hmz.flows` hands its calls to, and how it finds one with none."""

from __future__ import annotations

import importlib
import sys
import tomllib
import types
from pathlib import Path
from typing import TYPE_CHECKING
from unittest.mock import Mock

import pytest

from hmz.flows import (
    HARNESS_AGENTS,
    REFLECTIVE_MODES,
    DriverEnv,
    EnvCollection,
    FlowRuntimeError,
    HarnessKind,
    Outworlder,
    current_env,
    flow,
    load,
)
from hmz.flows._internal import drivers, link
from hmz.flows._internal.capabilities import capabilities_of, mixins_named
from hmz.flows._internal.roles import env_roles
from hmz.flows.engine import DEFAULT, register, registered

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

#: What an engine answers to.
CALLS = ["current_env", "define_flow", "load_flow", "new_outworlder"]


@pytest.fixture
def none() -> Iterator[None]:
    """No engine registered while the test runs."""
    before = register(None)
    try:
        yield
    finally:
        register(before)


async def _fn(task: str) -> None: ...


#: Every call of the flow API that hands its work to the engine.
HANDED: list[Callable[[], object]] = [
    lambda: flow(_fn),
    lambda: load(":review"),
    current_env,
    Outworlder.new,
]
IDS = ["flow", "load", "current_env", "Outworlder.new"]


@pytest.mark.usefixtures("none")
@pytest.mark.parametrize("call", HANDED, ids=IDS)
def test_with_none_registered_the_default_is_imported_and_answers(
    call: Callable[[], object], monkeypatch: pytest.MonkeyPatch
) -> None:
    double = Mock(spec=CALLS)
    imported: list[str] = []

    def import_module(name: str) -> object:
        imported.append(name)
        register(double)
        return types.ModuleType(name)

    monkeypatch.setattr(importlib, "import_module", import_module)
    call()
    assert imported == [DEFAULT]
    assert registered() is double
    assert sum(len(getattr(double, one).mock_calls) for one in CALLS) == 1


@pytest.mark.usefixtures("none")
@pytest.mark.parametrize("call", HANDED, ids=IDS)
def test_a_default_that_registers_nothing_is_said(
    call: Callable[[], object], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(sys.modules, DEFAULT, types.ModuleType(DEFAULT))
    with pytest.raises(RuntimeError, match="registered none"):
        call()


@pytest.mark.usefixtures("none")
def test_a_default_not_installed_is_said(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, DEFAULT, None)
    with pytest.raises(
        RuntimeError, match="is not installed: install hmz-flowrt whole"
    ):
        registered()


@pytest.mark.usefixtures("none")
@pytest.mark.parametrize(
    ("missing", "said"),
    [
        ("hmz.flows._internal", True),
        ("hmz.flows._int", False),
        ("pydantic_core", False),
    ],
)
def test_only_the_default_or_a_package_above_it_missing_is_said_not_installed(
    missing: str, said: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    def import_module(name: str) -> None:
        del name
        raise ModuleNotFoundError(f"No module named {missing!r}", name=missing)

    monkeypatch.setattr(importlib, "import_module", import_module)
    with pytest.raises(RuntimeError if said else ModuleNotFoundError):
        registered()


def test_the_engine_registered_is_the_one_answered(engine: Mock) -> None:
    assert registered() is engine


def test_registering_answers_the_one_it_replaces(engine: Mock) -> None:
    other = Mock(spec=CALLS)
    before = register(other)
    try:
        assert before is engine
        assert registered() is other
    finally:
        register(before)


@pytest.fixture
def alone() -> Iterator[None]:
    """No daemon served, as in a script that is no flow's worker."""
    link.joined(None)
    drivers.harness.cache_clear()
    yield
    drivers.harness.cache_clear()


class Toy(DriverEnv):
    driver = "toy"


class Toys(EnvCollection):
    box: Toy


@pytest.mark.usefixtures("alone")
@pytest.mark.parametrize(
    "asks",
    [
        lambda: HARNESS_AGENTS[HarnessKind("toy")],
        lambda: REFLECTIVE_MODES[HarnessKind("toy")],
        lambda: env_roles(Toys, globals(), {}),
        lambda: load("review"),
        lambda: load("@core/review"),
        lambda: load("./review"),
    ],
    ids=[
        "HARNESS_AGENTS",
        "REFLECTIVE_MODES",
        "DriverEnv",
        "name",
        "flowverse",
        "path",
    ],
)
def test_what_only_the_daemon_knows_is_a_runtime_error_without_one(
    asks: Callable[[], object],
) -> None:
    """REQ-FLOW-013: and the flow API's own error for it, by which a flow caught it."""
    with pytest.raises(RuntimeError, match="not a flow worker") as raised:
        asks()
    assert isinstance(raised.value, FlowRuntimeError)


@pytest.mark.usefixtures("alone")
@pytest.mark.parametrize("kind", list(HarnessKind))
def test_what_a_harness_of_humanizes_own_serves_is_known_without_one(
    kind: HarnessKind,
) -> None:
    """REQ-FLOW-013: each as its driver's `hmz.toml` has it."""
    at = Path(__file__).parents[3] / "hmz-drivers/src/hmz/harnessdrivers/builtin"
    said = tomllib.loads((at / kind.replace("-", "_") / "hmz.toml").read_text("utf-8"))
    states = said["driver"]
    assert REFLECTIVE_MODES[kind] == set(states["reflective"])
    own = drivers.harness(kind)
    assert own is not None
    assert own.environment is states["environment"]
    # A harness that forks elsewhere forks in place too, which its driver leaves unsaid.
    named = mixins_named(states["agent-mixins"])
    assert own.mixins == {held for one in named for held in capabilities_of(one)}
