"""Notices of epics run on exec hosts, which go as soon as their epic has ended.

Each run here is a real `python -m hmz run` against a daemon of the test's own. The host of an
`hmz run` is gone by the time anybody next looks: what it said as it went is what its notice
is made of.
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, Any

import pytest

from tests.support.doubles_core import hmz_run, write_flow
from tests.support.doubles_daemon import dialed, until

if TYPE_CHECKING:
    from pathlib import Path

#: A flow of no agents, which ends done, or failed where its task says to.
QUICK = """
from hmz.flows import AgentCollection, EnvCollection, FlowParams, flow


@flow(agents=AgentCollection, envs=EnvCollection, params=FlowParams)
async def quick(task, *, agents, envs, params, ctx):
    if task.startswith("fail"):
        raise RuntimeError("it broke")
    return "ok " + task
"""


@pytest.mark.usefixtures("daemon")
@pytest.mark.parametrize(
    ("task", "status", "kind"), [("win", 0, "done"), ("fail it", 1, "failed")]
)
def test_an_epic_of_hmz_run_is_noticed_though_its_host_went_as_it_ended(
    task: str,
    status: int,
    kind: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(tmp_path)
    flow = write_flow(tmp_path, "quick", QUICK)
    client = dialed()
    before = client.call("notices.list", {}, timeout=30)["last"]

    ran = hmz_run("-f", flow, "-p", "budget.cost=1", task)

    assert ran.returncode == status, ran.stderr
    # Its host goes once it sees itself idle, a moment after: nobody is left to ask.
    assert until(lambda: not client.call("hosts.list", {}, timeout=30)["held"], 10)

    def noticed() -> list[dict[str, Any]]:
        return client.call("notices.list", {"after": before}, timeout=30)["notices"]

    assert until(noticed, 10)
    (made,) = noticed()
    assert made["kind"] == kind
    assert made["slot"].startswith("exec:")
    assert made["task"] == task
    assert made["workspace"] == str(tmp_path.resolve())
    # And once: however often the daemon looks, it is noticed no second time.
    time.sleep(3)
    assert len(noticed()) == 1
    client.close()
