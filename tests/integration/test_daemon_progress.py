"""A flow's reported progress, as `epic.status` and the `calls` snapshot read it while it runs."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

from hmz.daemon._internal.reach import local
from tests.support.doubles_daemon import (
    PROGRESS,
    Heard,
    hosting,
    project,
    until,
    written,
)

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from hmz.daemon._internal.reach.link import Link

pytestmark = [
    pytest.mark.timeout(90),
]


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    at = project(tmp_path, monkeypatch)
    written(at, "measures", PROGRESS)
    with hosting():
        yield at


@pytest.fixture
def held(workspace: Path) -> Iterator[local.Daemon]:
    one = local.host()
    try:
        yield one
    finally:
        (workspace / "go").write_text("")


def _read(link: Link, heard: Heard) -> tuple[list[Any], list[Any]]:
    """Each call's `(done, total)`: as `epic.status` answers, and as the newest snapshot says."""
    rows: list[dict[str, Any]] = link.asked({"do": "status"})["calls"]
    snapshots = heard.of("calls")
    shone: list[dict[str, Any]] = snapshots[-1].get("calls") or [] if snapshots else []
    return (
        [(one["done"], one["total"]) for one in rows],
        [(one["done"], one["total"]) for one in shone],
    )


def test_each_report_is_read_on_the_status_and_the_snapshot_while_the_call_runs(
    held: local.Daemon, workspace: Path
) -> None:
    heard = Heard()
    with held.link(name="watcher") as link:
        link.heard(heard)
        assert link.start("./measures", "measuring", budget={"cost": 1})["run"] == 1

        assert until(lambda: _read(link, heard) == ([(7, 10)], [(7, 10)]))
        # The next report replaces it on both, the snapshot on the host's next tick; with no
        # total, it keeps the one reported before.
        (workspace / "more").write_text("")
        assert until(lambda: _read(link, heard) == ([(8, 10)], [(8, 10)]))

        (workspace / "go").write_text("")
        assert until(lambda: heard.of("ended"))
