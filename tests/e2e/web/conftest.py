"""The page drawn in a real browser: slow, so never in CI, but on stand-ins as integration's are.

Run it by naming it, e.g. `uv run pytest e2e/web/test_web_page.py`. Unlike the rest
of `e2e`, no real agent runs here: every agent is hidden as `hmz/tests/homes.py` hides
it, and nothing is fetched.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from tests.support.homes import hide_agents

if TYPE_CHECKING:
    from pathlib import Path


@pytest.fixture(autouse=True)
def _no_real_agents(_temporary: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Overrides `e2e`'s: the agents here are stand-ins, as in `hmz/tests/integration`."""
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
    integration tests have it (`hmz/tests/integration/conftest.py`).
    """
    import shutil

    from hmz.daemon._internal.model.verses import OFFICIAL
    from hmz.runtime.flowing.index import kept
    from tests.support.integration import FLOWS

    shutil.copytree(
        FLOWS,
        kept(OFFICIAL),
        ignore=shutil.ignore_patterns("__pycache__"),
        dirs_exist_ok=True,
    )
