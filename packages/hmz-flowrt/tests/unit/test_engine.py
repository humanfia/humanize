"""The engine slot: what `hmz.flows` hands its calls to, and how it finds one with none."""

from __future__ import annotations

import importlib
import sys
import types
from typing import TYPE_CHECKING
from unittest.mock import Mock

import pytest

from hmz.flows import Outworlder, current_env, flow, load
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
