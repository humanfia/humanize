"""Machines that are real, and an agent that is not: CI runs these, and nothing is paid for.

Unlike the rest of `e2e`, every agent installed here is hidden, and nothing is fetched.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from tests.support.homes import hide_agents

if TYPE_CHECKING:
    from pathlib import Path


@pytest.fixture(autouse=True)
def _no_real_agents(_temporary: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Overrides `e2e`'s: the agent here is a stand-in."""
    hide_agents(_temporary, monkeypatch)


@pytest.fixture(autouse=True)
def _asks_its_cli() -> None:
    """Overrides `e2e`'s: the stand-in is asked for by the test itself."""


@pytest.fixture(autouse=True)
def _priced() -> None:
    """Overrides `e2e`'s: no price list is fetched."""


@pytest.fixture(autouse=True)
def _loops_installed() -> None:
    """Overrides `e2e`'s: the flow here is the test's own."""
