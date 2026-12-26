"""Which process of this machine a held launch runs in, as its holding says it."""

from __future__ import annotations

import subprocess
import sys
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, cast

import pytest

from hmz.coganchor.fence import Holder
from hmz.coganchor.holding import Holding, Reporter

if TYPE_CHECKING:
    from pathlib import Path

    from hmz.coganchor.controller import Turn


def turn(pid: int | None, returncode: int | None = None) -> Turn:
    said = SimpleNamespace(pid=pid, returncode=returncode, backend="", fenced=())
    return cast("Turn", said)


def held() -> Holding:
    return Holding(Holder.SUPERVISED, online=True)


def test_a_launch_nothing_else_started_says_no_process() -> None:
    """REQ-HRNDRV-032."""
    assert held().process is None


@pytest.mark.parametrize(
    ("pid", "returncode", "said"),
    [(77, None, 77), (77, 0, None), (None, None, None)],
    ids=["running here", "ended", "on another machine"],
)
def test_a_turn_of_the_controller_says_its_own(
    pid: int | None, returncode: int | None, said: int | None
) -> None:
    """REQ-HRNDRV-032."""
    holding = held()
    holding.started(turn(pid, returncode))
    assert holding.process == said


def carried(pid: int | None) -> Holding:
    """What holds a launch whose turn runs in `pid`, told through another program."""
    holding = held()
    report: dict[str, Any] = holding.reporting()
    assert holding.process is None
    reporter = Reporter.into(report, turn(pid))
    assert reporter is not None
    assert holding.process == pid
    assert holding.record() is not None
    reporter.close()
    return holding


def test_a_carried_turn_says_its_own_while_that_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """REQ-HRNDRV-032: a CLI started through a process of another program's."""
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    tmp_path.chmod(0o700)
    asleep = "import time; time.sleep(60)"
    with subprocess.Popen([sys.executable, "-c", asleep]) as running:
        try:
            carried(None)
            here = carried(running.pid)
        finally:
            running.kill()
    assert here.process is None
