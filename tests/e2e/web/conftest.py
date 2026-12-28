"""The page drawn in real browsers, on stand-ins as integration's are: slow, so once a night.

Run it by naming it, e.g. `uv run pytest tests/e2e/web/test_web_page.py`. Unlike the rest of
`e2e`, no real agent runs here: every agent is hidden as `tests/support/homes.py` hides it, and
nothing is fetched.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from tests.support.homes import hide_agents

if TYPE_CHECKING:
    from pathlib import Path


@pytest.fixture(autouse=True)
def _no_real_agents(_temporary: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Overrides `e2e`'s: the agents here are stand-ins, as in `tests/integration`."""
    hide_agents(_temporary, monkeypatch)


@pytest.fixture(autouse=True)
def _asks_its_cli() -> None:
    """Overrides `e2e`'s: a test that asks a backend asks for `asking` itself."""


@pytest.fixture(autouse=True)
def _priced() -> None:
    """Overrides `e2e`'s: no price list is fetched."""


@pytest.fixture(autouse=True)
def _loops_installed() -> None:
    """Overrides `e2e`'s: no flow is fetched here; the `loops` fixture stands them in."""


@pytest.fixture
def loops(_humanize_home: None) -> None:
    """The stand-in loops, where the flows installed out of `official` are kept.

    Humanize ships no flow: a test that runs `goal` or `flame_chase` has it installed as the
    integration tests have it (`tests/support/integration.py`).
    """
    from tests.support.integration import official, place_loops

    place_loops(official())
