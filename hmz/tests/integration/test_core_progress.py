"""`hmz epic status` on a run that reports its progress, under `--json` and without."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

import pytest

from hmz import cli
from tests.integration.doubles_daemon import (
    PROGRESS,
    WAITS,
    hosting,
    project,
    until,
    written,
)

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

pytestmark = [pytest.mark.timeout(120)]

BUDGET = ("-p", "budget.cost=1")


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    at = project(tmp_path, monkeypatch)
    written(at, "measures", PROGRESS)
    written(at, "waits", WAITS)
    with hosting():
        try:
            yield at
        finally:
            (at / "go").write_text("")


def _json(capsys: pytest.CaptureFixture[str], *line: str) -> Any:
    """What a command answers under `--json`, whatever it exits with."""
    capsys.readouterr()
    cli.main([*line, "--json"])
    return json.loads(capsys.readouterr().out)


def _calls(capsys: pytest.CaptureFixture[str]) -> list[dict[str, Any]]:
    return _json(capsys, "epic", "status").get("calls") or []


def test_epic_status_carries_progress_under_json_and_says_nothing_of_it_without(
    workspace: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    started = _json(capsys, "epic", "start", "./measures", "measuring", *BUDGET)
    assert started["run"] == 1
    assert until(lambda: any(one["done"] == 7 for one in _calls(capsys)))

    (row,) = _calls(capsys)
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
    assert (row["done"], row["total"]) == (7, 10)
    said = _json(capsys, "epic", "status")

    assert cli.main(["epic", "status"]) == 0
    # The same table strings as before this was shown beside a run: state and questions,
    # and nothing of how far along it is.
    assert capsys.readouterr().out == (
        f"{said['state']}  {said['flow']}  {said['epic']}  {said['task']}\n"
    )


def test_epic_status_says_no_progress_of_a_run_that_reports_none(
    workspace: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert _json(capsys, "epic", "start", "./waits", "waiting", *BUDGET)["run"] == 1
    assert until(lambda: _calls(capsys))

    (row,) = _calls(capsys)
    assert (row["done"], row["total"]) == (None, None)

    assert cli.main(["epic", "stop"]) == 0
