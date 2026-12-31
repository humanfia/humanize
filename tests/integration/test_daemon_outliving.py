"""Runners outliving the daemon that started them, and a runner dying under its runs.

Each host is a flow runner of its own, apart from the daemon: a daemon killed outright leaves
every run going, and the runner dials the next daemon, which takes it on; a runner killed
outright is settled by the daemon, which writes down that its epic failed -- the daemon of the
moment, or the next one where none was there.
"""

from __future__ import annotations

import os
import signal
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from hmz.sdk._internal import where
from hmz.sdk._internal.reach import local
from tests.support import records
from tests.support.doubles_daemon import (
    SAYS,
    Heard,
    hosting,
    project,
    until,
    written,
)

if TYPE_CHECKING:
    from collections.abc import Iterator


pytestmark = [
    pytest.mark.timeout(120),
]


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    at = project(tmp_path, monkeypatch)
    written(at, "says", SAYS)
    with hosting():
        yield at


def _record(workspace: Path) -> Path:
    return where.hosted(where.at(), where.workspace(workspace), "")


def _going(held: local.Daemon) -> Heard:
    """Starts `says`, which waits for a file `go`, and comes back once it is going."""
    heard = Heard()
    link = held.link(name="starter")
    link.heard(heard)
    assert link.start("./says", "the parser", budget={"cost": 1})["run"] == 1
    assert until(lambda: heard.of("started"))
    assert until(lambda: records.epics(Path.cwd()))
    return heard


def test_a_daemon_killed_outright_leaves_the_run_going_for_the_next_one(
    workspace: Path,
) -> None:
    held = local.host()
    _going(held)
    first = where.held(where.at())["pid"]

    os.kill(first, signal.SIGKILL)
    assert until(lambda: not where.alive(first))

    assert held.alive, "the host went with its daemon"
    (going,) = records.epics(workspace)
    assert records.going(going)
    again = local.host()
    assert where.held(where.at())["pid"] != first
    assert again.pid == held.pid, "the next daemon started another host"

    heard = Heard()
    with again.link(name="back") as link:
        link.heard(heard)
        (workspace / "go").write_text("")
        assert until(lambda: heard.of("ended"))
        # And it is given the next start as any host of this release is.
        assert link.start("./says", "the second", budget={"cost": 1})["run"] == 2
        assert until(lambda: len(heard.of("ended")) == 2)
    assert [one["how"] for one in heard.of("ended")] == ["done", "done"]
    assert "the parser printed" in [one.get("text") for one in heard.of("printed")]


def _settled(workspace: Path, record: Path) -> None:
    """Checks that the runner's record is gone and its epic written down as failed."""
    assert until(lambda: not record.exists())
    (failed,) = records.epics(workspace)
    assert until(lambda: not records.going(failed))
    # The slot is freed first: the end is written after that, and why it ended after the end.
    assert until(lambda: (ran := records.read(failed)) is not None and ran.how)
    ran = records.read(failed)
    assert ran is not None
    assert ran.how == "failed"
    log = failed / "host.log"
    said = "the runner running this died"
    assert until(lambda: log.exists() and said in log.read_text())


def test_a_runner_killed_outright_is_settled_and_its_epic_failed(
    workspace: Path,
) -> None:
    held = local.host()
    _going(held)
    record = _record(workspace)
    assert where.recorded(record)["pid"] == held.pid

    os.kill(held.pid, signal.SIGKILL)

    _settled(workspace, record)
    assert until(lambda: not held.alive)


def test_a_runner_that_died_with_no_daemon_is_settled_by_the_next_one(
    workspace: Path,
) -> None:
    held = local.host()
    _going(held)
    record = _record(workspace)
    first = where.held(where.at())["pid"]
    os.kill(first, signal.SIGKILL)
    assert until(lambda: not where.alive(first))

    os.kill(held.pid, signal.SIGKILL)
    assert until(lambda: not where.running(record))
    assert record.exists()
    local.start()
    assert local.daemons() == []

    _settled(workspace, record)
