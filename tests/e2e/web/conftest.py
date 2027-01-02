"""The page drawn in real browsers, on stand-ins as integration's are: slow, so once a night.

Run it by naming it, e.g. `uv run pytest tests/e2e/web/test_web_page.py`. Unlike the rest of
`e2e`, no real agent runs here: every agent is hidden as `tests/support/homes.py` hides it, and
nothing is fetched.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from tests.support.homes import hide_agents


@pytest.fixture(autouse=True)
def _no_real_agents(_temporary: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Overrides `e2e`'s: the agents here are stand-ins, as in `tests/integration`."""
    hide_agents(_temporary, monkeypatch)


@pytest.fixture(autouse=True)
def _priced() -> None:
    """Overrides `e2e`'s: no price list is fetched."""


@pytest.fixture(autouse=True)
def _reaches_github() -> None:
    """Overrides `e2e`'s: no flow is fetched here; the `loops` fixture stands them in."""


@pytest.fixture
def loops(_humanize_home: None) -> Path:
    """The directory of the stand-in loops, each a flow named by its path under it.

    Humanize ships no flow: a test that runs `goal` or `flame_chase` names it by its path, as
    `loops / "goal"`, placed as the integration tests place them (`tests/support/integration.py`).
    """
    from tests.support.integration import place_loops

    at = Path(os.environ["XDG_DATA_HOME"]) / "loops"
    place_loops(at)
    return at
