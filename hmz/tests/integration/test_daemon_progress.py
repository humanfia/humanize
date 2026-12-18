"""A flow's reported progress, read on the host's calls rows and its `calls` snapshots."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

from hmz.reach import local
from tests.integration.doubles_daemon import (
    PROGRESS,
    WAITS,
    Heard,
    hosting,
    project,
    until,
    written,
)

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

pytestmark = [
    pytest.mark.timeout(90),
]


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    at = project(tmp_path, monkeypatch)
    written(at, "measures", PROGRESS)
    written(at, "waits", WAITS)
    with hosting():
        yield at


@pytest.fixture
def held(workspace: Path) -> Iterator[local.Daemon]:
    one = local.host()
    try:
        yield one
    finally:
        (workspace / "go").write_text("")


def _shone(heard: Heard) -> list[dict[str, Any]]:
    """The rows of the newest `calls` snapshot that carries any, or nothing yet."""
    rows: list[dict[str, Any]] = []
    for one in heard.of("calls"):
        said: list[dict[str, Any]] = one.get("calls") or []
        if said:
            rows = said
    return rows


def test_a_run_s_progress_is_on_the_calls_rows_of_the_status(
    held: local.Daemon, workspace: Path
) -> None:
    heard = Heard()
    with held.link(name="starter") as link:
        link.heard(heard)
        assert link.start("./measures", "measuring", budget={"cost": 1})["run"] == 1
        assert until(lambda: any(one["done"] == 7 for one in held.status()["calls"]))

        (row,) = held.status()["calls"]
        assert set(row) == {
            "ref",
            "name",
            "depth",
            "seconds",
            "id",
            "parent",
            "done",
            "total",
        }
        assert (row["name"], row["depth"], row["parent"]) == ("measures", 1, None)
        assert (row["done"], row["total"]) == (7, 10)

        (workspace / "go").write_text("")
        assert until(lambda: heard.of("ended"))


def test_a_calls_snapshot_says_how_far_along_each_call_is(held: local.Daemon) -> None:
    heard = Heard()
    with held.link(name="watcher") as link:
        link.heard(heard)
        link.start("./measures", "measuring", budget={"cost": 1})
        assert until(lambda: any(one["done"] == 7 for one in _shone(heard)))

        (row,) = _shone(heard)
        assert set(row) == {
            "ref",
            "name",
            "depth",
            "since",
            "id",
            "parent",
            "done",
            "total",
        }
        assert (row["done"], row["total"]) == (7, 10)

        assert link.stop()["ok"]
        assert until(lambda: heard.of("ended"))


def test_a_call_that_reports_nothing_is_said_as_null_on_both_surfaces(
    held: local.Daemon,
) -> None:
    heard = Heard()
    with held.link(name="starter") as link:
        link.heard(heard)
        link.start("./waits", "waiting", budget={"cost": 1})
        assert until(lambda: held.status()["calls"])
        assert until(lambda: _shone(heard))

        assert [(one["done"], one["total"]) for one in held.status()["calls"]] == [
            (None, None)
        ]
        assert [(one["done"], one["total"]) for one in _shone(heard)] == [(None, None)]

        assert link.stop()["ok"]
        assert until(lambda: heard.of("ended"))
