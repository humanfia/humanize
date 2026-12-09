"""What every unit test starts from, beyond what every test does (`hmz/tests/homes.py`)."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from tests import standing

if TYPE_CHECKING:
    from pathlib import Path


@pytest.fixture(scope="session")
def _coganchor_stand_in(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """An empty file standing in for a build of `coganchor`, made once for the session."""
    return standing.coganchor_stand_in(tmp_path_factory)


@pytest.fixture(autouse=True)
def _offline(_coganchor_stand_in: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A unit test reaches nothing outside its own process: :func:`tests.standing.offline`.

    No build of `coganchor` it depends on, no asking it whether this machine can fence -- a
    test about a machine that cannot says so itself -- no controller reached, its turns
    spawned through whatever is where `subprocess.Popen` was by then, and no env driver host
    started, every machine opened as this one.
    """
    standing.offline(_coganchor_stand_in, monkeypatch)
