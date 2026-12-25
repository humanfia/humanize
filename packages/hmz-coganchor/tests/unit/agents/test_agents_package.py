"""`hmz.coganchor.agents`: which class drives which backend, and what the package says."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from hmz.coganchor import agents, backends, harnessed
from hmz.coganchor._internal.model.accounts import SWARM
from hmz.coganchor.agents import (
    AcpAgent,
    AcpAgentConfig,
    AgentBase,
    AgentConfig,
    driver,
)


@pytest.fixture(autouse=True)
def _no_drivers(monkeypatch: pytest.MonkeyPatch) -> None:
    """No harness driver answers anything, unless a test says one does."""

    def driven(name: str, *, prepare: bool = False) -> None:
        del name, prepare

    monkeypatch.setattr(harnessed, "driven", driven)


def test_a_backend_a_harness_driver_answers_is_driven_by_its_driver(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asked: list[tuple[str, bool]] = []

    def driven(name: str, *, prepare: bool = False) -> object:
        asked.append((name, prepare))
        return SimpleNamespace(agent=AgentBase, config=AgentConfig)

    monkeypatch.setattr(harnessed, "driven", driven)
    monkeypatch.setattr(backends, "speaking", lambda: {"toy": ("toy", "--acp")})

    # Asked of the driver first, which installs what it depends on: a turn is about to run.
    assert driver("toy") == (AgentBase, AgentConfig)
    assert asked == [("toy", True)]


def test_driver_of_an_added_cli_is_the_protocol(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(backends, "speaking", lambda: {"mycli": ("mycli", "--acp")})
    assert driver("mycli") == (AcpAgent, AcpAgentConfig)


def test_driver_of_nothing_anybody_drives(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(backends, "speaking", dict)
    with pytest.raises(KeyError):
        driver("nobody")


def test_driver_of_an_added_cli_written_wrong_says_why(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def broken(name: str) -> str:
        return f"clis.{name}: command must be a list"

    monkeypatch.setattr(backends, "speaking", dict)
    monkeypatch.setattr(backends, "broken", broken)
    with pytest.raises(ValueError, match=r"clis\.mycli: command must be a list"):
        driver("mycli")


def test_all_is_what_the_package_has() -> None:
    assert len(set(agents.__all__)) == len(agents.__all__)
    for name in agents.__all__:
        assert hasattr(agents, name), name
    assert "driver" not in agents.__all__
    assert agents.SWARM is SWARM
