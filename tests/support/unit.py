"""What every unit test starts from, beyond what every test does (`tests/support/homes.py`)."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from tests.support import standing

if TYPE_CHECKING:
    from pathlib import Path


def _is_unit_test(path: Path) -> bool:
    """Whether `path` lives inside a `tests/unit/` tree."""
    parts = path.parts
    return any(
        parts[i] == "tests" and parts[i + 1] == "unit" for i in range(len(parts) - 2)
    )


@pytest.fixture(scope="session")
def _coganchor_stand_in(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """An empty file standing in for a build of `coganchor`, made once for the session."""
    return standing.coganchor_stand_in(tmp_path_factory)


@pytest.fixture(autouse=True)
def _offline(
    request: pytest.FixtureRequest,
    _coganchor_stand_in: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A unit test reaches nothing outside its own process: :func:`tests.support.standing.offline`.

    No build of `coganchor` it depends on, no asking it whether this machine can fence -- a
    test about a machine that cannot says so itself -- no controller reached, its turns
    spawned through whatever is where `subprocess.Popen` was by then, and no env driver
    loaded, every machine opened as this one.
    """
    if not _is_unit_test(request.path):
        return
    standing.offline(_coganchor_stand_in, monkeypatch)
