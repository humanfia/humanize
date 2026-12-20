"""A flow's Permission reaching MiniMax Code: what it is told, and the fence that holds it.

MiniMax Code cannot be started without its writing tools, so a READ grant on the workdir runs
it at `--permission full`, every request granted, and it is the fence alone that keeps the
workdir from being written. The fence itself is not put up here, only what MiniMax Code is
told inside it.
"""

from __future__ import annotations

import dataclasses
import os
from typing import TYPE_CHECKING

from hmz.flows import Permission
from hmz.harnessdrivers.builtin.mcode.mcode_agent import (
    MiniMaxCodeAgent,
    MiniMaxCodeAgentConfig,
)
from hmz.runtime.flowing.harnessing import fenced
from tests.support.daemon.agents_helpers import MCODE
from tests.support.daemon.agents_helpers import MCODE_CONFIG as CONFIG
from tests.support.doubles_agents import standins

if TYPE_CHECKING:
    from pathlib import Path

    import pytest

    from hmz.coganchor.fence import Fence


def _within(path: str, roots: tuple[str, ...]) -> bool:
    return any(
        path == root or path.startswith(root.rstrip(os.sep) + os.sep) for root in roots
    )


def test_a_read_grant_runs_mcode_at_full_inside_a_fence_that_keeps_the_workdir_read_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def enforceable(*, net: bool) -> bool:
        del net
        return True

    def inside(argv: list[str], fence: Fence, *, sandbox: str = "") -> list[str]:
        del fence, sandbox
        return argv

    monkeypatch.setattr("hmz.coganchor.fence.enforceable", enforceable)
    monkeypatch.setattr("hmz.coganchor.fence.inside", inside)
    mcode = standins(tmp_path, monkeypatch)
    mcode.install("mcode", MCODE)
    work = (tmp_path / "work").resolve()
    work.mkdir()
    permission = Permission(preset="read-only")

    fence = fenced(
        permission,
        workdir=str(work),
        home=str(tmp_path / "home"),
        profile=None,
        environ={},
    )
    config: MiniMaxCodeAgentConfig = dataclasses.replace(CONFIG, fence=fence)
    agent = MiniMaxCodeAgent(config)
    try:
        assert agent.new(str(work))("hello") == "hello"
        held = agent.fenced()
    finally:
        agent.stop()

    assert not fence.writes
    (call,) = mcode.calls("mcode")
    assert call.flag("--permission") == "full"
    assert held is not None
    assert _within(str(work), held.read)
    assert not _within(str(work), held.write)
