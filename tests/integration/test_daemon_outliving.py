"""Hosts outliving the daemon that started them, and a host's worker dying under its runs.

Each host runs under a `coganchor host` of its own: a daemon killed outright leaves every run
going, and the next daemon takes the host on; a worker killed outright is followed by its settle
run, which writes down that its epic failed.
"""

from __future__ import annotations

import os
import signal
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from hmz import daemon
from hmz.daemon import where
from hmz.runtime import epic
from tests.integration.doubles_daemon import (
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


def _going(held: daemon.Daemon) -> Heard:
    """Starts `says`, which waits for a file `go`, and comes back once it is going."""
    heard = Heard()
    link = held.link(name="starter")
    link.heard(heard)
    assert link.start("./says", "the parser", budget={"cost": 1})["run"] == 1
    assert until(lambda: heard.of("started"))
    assert until(lambda: epic.epics(Path.cwd()))
    return heard


def test_a_daemon_killed_outright_leaves_the_run_going_for_the_next_one(
    workspace: Path,
) -> None:
    held = daemon.host()
    _going(held)
    first = where.held(where.at())["pid"]

    os.kill(first, signal.SIGKILL)
    assert until(lambda: not where.alive(first))

    assert held.alive, "the host went with its daemon"
    (going,) = epic.epics(workspace)
    assert epic.going(going)
    again = daemon.host()
    assert where.held(where.at())["pid"] != first
    assert again.pid == held.pid, "the next daemon started another host"

    heard = Heard()
    with again.link(name="back") as link:
        link.heard(heard)
        (workspace / "go").write_text("")
        assert until(lambda: heard.of("ended"))
    assert heard.of("ended")[0]["how"] == "done"
    assert "the parser printed" in [one.get("text") for one in heard.of("printed")]


def test_a_worker_killed_outright_is_settled_and_its_epic_failed(
    workspace: Path,
) -> None:
    held = daemon.host()
    _going(held)
    record = _record(workspace)
    worker = where.recorded(record)["worker"]
    assert worker == held.pid

    os.kill(worker, signal.SIGKILL)

    assert until(
        lambda: where.recorded(record).get("state") == "ended" or not record.exists()
    )
    (failed,) = epic.epics(workspace)
    assert until(lambda: not epic.going(failed))
    ran = epic.read(failed)
    assert ran is not None
    assert ran.how == "failed"
    assert "the host running this died (signal 9)" in (failed / "host.log").read_text()
    assert until(lambda: not held.alive)
