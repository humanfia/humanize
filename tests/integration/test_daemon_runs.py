"""Runs started, read, answered and stopped through a host, by frontends of their own.

The host is started for real by `hmz.reach.local.host()`; the frontends are
`hmz.reach.link.Link`s here and programs written against `hmz.sdk` in processes of their own.
The flows drive no agent: whoever is outside the run is a frontend, and the rest is the
workspace's own files.
"""

from __future__ import annotations

import contextlib
import json
import os
import signal
import threading
from typing import TYPE_CHECKING

import pytest

from hmz.sdk import Hmz, Refused
from hmz.sdk._internal import where
from hmz.sdk._internal.errors import CostExceeded
from hmz.sdk._internal.model import Refused as DaemonRefused
from hmz.sdk._internal.reach import local
from tests.support.doubles_daemon import (
    ASKS,
    PATIENCE,
    SAYS,
    WAITS,
    Heard,
    answering,
    hosting,
    project,
    replayed,
    until,
    written,
)
from tests.support.records import JOURNAL, Epic, under

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from pathlib import Path

pytestmark = [
    pytest.mark.timeout(90),
]

#: Counts the times it ran, in its state, and says what it may spend.
COUNTS = """
from hmz.flows import AgentCollection, EnvCollection, FlowParams, flow


@flow(
    agents=AgentCollection,
    envs=EnvCollection,
    params=FlowParams,
    name="counts",
    resumable=True,
)
async def counts(task, *, agents, envs, params, ctx):
    ctx.state["runs"] = ctx.state.get("runs", 0) + 1
    return {"runs": ctx.state["runs"], "cost": ctx.budget.cost}
"""

#: Spends its turn's own cost, as a turn cut short does.
COSTS = """
from hmz.flows import AgentCollection, CostExceeded, EnvCollection, FlowParams, flow


@flow(agents=AgentCollection, envs=EnvCollection, params=FlowParams, name="costs")
async def costs(task, *, agents, envs, params, ctx):
    spent = CostExceeded(f"{task}: its turn's own cost is spent")
    spent.own = True
    raise spent
"""


#: Read by whatever process is to run it only once the file `held` beside it is gone, so that its
#: start is under way and no epic is made meanwhile; writes what its start is called.
LATE = """
import time
from pathlib import Path

from hmz.flows import AgentCollection, EnvCollection, FlowParams, flow

while (Path(__file__).parent.parent / "held").exists():
    time.sleep(0.02)


@flow(agents=AgentCollection, envs=EnvCollection, params=FlowParams, name="late")
async def late(task, *, agents, envs, params, ctx):
    (Path(__file__).parent.parent / "attempt").write_text(ctx.attempt)
"""


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    at = project(tmp_path, monkeypatch)
    for name, source in (("asks", ASKS), ("says", SAYS), ("waits", WAITS)):
        written(at, name, source)
    with hosting():
        yield at


@pytest.fixture
def held(workspace: Path) -> Iterator[local.Daemon]:
    one = local.host()
    try:
        yield one
    finally:
        (workspace / "go").write_text("")


def test_frontends_of_their_own_each_answer_for_the_role_they_claimed(
    held: local.Daemon, workspace: Path
) -> None:
    heard = Heard()
    with answering("planner", "reviewer") as frontends:
        with held.link(name="starter") as link:
            link.heard(heard)
            assert link.start("./asks", "the parser", budget={"cost": 1})["run"] == 1
            assert until(lambda: heard.of("ended"))
        assert heard.of("ended")[0]["how"] == "done", heard.of("ended")[0]["why"]
        for one in frontends:
            assert one.wait(PATIENCE) == 0

    assert json.loads((workspace / "result.json").read_text()) == {
        "plan": "planner says yes",
        "review": "reviewer says yes",
    }
    assert [(one["role"], one["by"]) for one in heard.of("answered")] == [
        ("planner", "planner"),
        ("reviewer", "reviewer"),
    ]
    (started,) = heard.of("started")
    assert (started["by"], started["outworlders"]) == (
        "starter",
        ["planner", "reviewer"],
    )


def test_every_frontend_is_told_the_same_run_in_the_same_order(
    held: local.Daemon, workspace: Path
) -> None:
    heard = [Heard(), Heard()]
    links = [held.link(name="one"), held.link(name="two")]
    try:
        for link, seen in zip(links, heard, strict=True):
            link.heard(seen)
        links[0].start("./says", "a run", budget={"cost": 1})
        (workspace / "go").write_text("")
        assert until(lambda: all(seen.of("ended") for seen in heard))
    finally:
        for link in links:
            link.close()

    def run(seen: Heard) -> list[str]:
        kinds = ("started", "printed", "ended")
        return [one["type"] for one in seen.messages if one["type"] in kinds]

    assert run(heard[0]) == run(heard[1]) == ["started", "printed", "ended"]
    assert heard[1].of("printed")[0]["text"] == "a run printed"


def test_a_frontend_arriving_late_is_told_the_run_so_far_unless_it_asks_not_to(
    held: local.Daemon, workspace: Path
) -> None:
    with held.link(name="starter") as link:
        link.start("./says", "early", budget={"cost": 1})
        with held.link(name="late") as late:
            told = replayed(late)
        with held.link(name="fresh", replay=False) as fresh:
            fresh_told = replayed(fresh)
        (workspace / "go").write_text("")

    assert told[0] == fresh_told[0] == "welcome"
    assert "started" in told
    assert "started" not in fresh_told


def test_a_run_that_ended_with_nobody_there_waits_for_somebody_to_read_it(
    held: local.Daemon, workspace: Path
) -> None:
    with held.link(name="starter") as link:
        link.start("./says", "unread", budget={"cost": 1})
    (workspace / "go").write_text("")
    assert until(lambda: held.status()["state"] != "running")

    assert held.alive
    with held.link(name="late") as late:
        assert "ended" in replayed(late)
    # That was who it was held for: nobody is left to hold it for.
    assert until(lambda: not held.alive)


def test_stopping_a_run_unwinds_it_and_the_host_stays(held: local.Daemon) -> None:
    heard = Heard()
    with held.link(name="starter") as link:
        link.heard(heard)
        link.start("./waits", "forever", budget={"cost": 1})
        assert held.status()["state"] == "running"
        assert held.status()["flow"] == "./waits"

        assert link.stop()["ok"]

        assert until(lambda: heard.of("ended"))
        assert heard.of("stopping")[0]["by"] == "starter"
        with pytest.raises(DaemonRefused, match="nothing to stop"):
            link.stop()
        assert held.alive


def test_a_second_run_while_one_is_running_is_refused(held: local.Daemon) -> None:
    with held.link(name="starter") as link:
        link.start("./waits", "forever", budget={"cost": 1})
        with pytest.raises(DaemonRefused, match="already running"):
            link.start("./says", "too", budget={"cost": 1})
        link.stop()


def test_a_refusal_says_what_was_refused(held: local.Daemon) -> None:
    said: list[str] = []
    with held.link(name="there") as there:
        for request in ({"do": "start", "flow": "./missing"}, {"do": "claim"}):
            with pytest.raises(DaemonRefused) as refused:
                there.asked(request)
            said.append(str(refused.value))
    assert said == [
        "there is no directory ./missing on this machine",
        "a role to claim is named",
    ]


def test_an_end_crosses_from_a_runner_of_its_own_as_the_flow_api_class_it_raised(
    workspace: Path,
) -> None:
    written(workspace, "costs", COSTS)
    hmz = Hmz(workspace)
    run = hmz.run("./costs", "spending", budget={"cost": 1})

    with pytest.raises(CostExceeded, match="spending: its turn's own cost is spent"):
        run.run()
    assert isinstance(run.raised, CostExceeded)
    assert run.raised.own is True
    assert run.epic is not None
    ran = hmz.epics.read(run.epic)
    assert ran is not None
    assert (ran.how, ran.error) == ("stopped", "CostExceeded")


def test_an_epic_is_picked_up_once_by_a_runner_of_its_own_going_on_from_its_state(
    workspace: Path,
) -> None:
    written(workspace, "counts", COUNTS)
    hmz = Hmz(workspace)
    first = hmz.run("./counts", "count", budget={"cost": 1})
    assert first.run() == {"runs": 1, "cost": 1.0}
    assert first.epic is not None

    second = hmz.run("./counts", "count", budget={"cost": 1}, resume=True)
    # Its state carried on, and its cost cap less what its line spent, nothing here.
    assert second.run() == {"runs": 2, "cost": 1.0}
    assert second.epic is not None
    ran = hmz.epics.read(second.epic)
    assert ran is not None
    assert (ran.picked_up, ran.spent_before) == (first.epic, 0.0)
    assert hmz.epics.standing(first.epic).line == (first.epic, second.epic)

    with pytest.raises(Refused, match="picked up already") as barred:
        hmz.run("./counts", "count", budget={"cost": 1}, resume=first.epic)
    assert "unsaved" not in barred.value.data

    # One that saved no progress is told apart from one barred, in one reading and on
    # its start alike: a start afresh is not stood in the way of by it.
    with Epic(ran.flow, "count", workspace, ref=ran.ref, resumable=True) as unsaved:
        pass
    standing = hmz.epics.standing(unsaved.path.name)
    assert (standing.picks_up, standing.barred) == (False, "")
    with pytest.raises(Refused, match="no saved progress") as refused:
        hmz.run("./counts", "count", budget={"cost": 1}, resume=unsaved.path.name)
    assert refused.value.data == {"unsaved": True}
    # The same of a start asked of the daemon directly, which checks it before its host.
    from hmz.sdk.client import Client

    with Client.local(kind="sdk") as client:
        sub = client.call(
            "epic.attach", {"workspace": where.workspace(workspace), "slot": "exec:"}
        )["sub"]
        with pytest.raises(Refused, match="no saved progress") as direct:
            client.call(
                "epic.start",
                {
                    "sub": sub,
                    "flow": "./counts",
                    "task": "count",
                    "budget": {"cost": 1},
                    "resume": str(unsaved.path),
                },
            )
    assert (direct.value.code, direct.value.data) == (409, {"unsaved": True})


def test_a_start_is_found_by_its_attempt_as_it_starts_its_daemon_gone_and_once_made(
    workspace: Path,
) -> None:
    written(workspace, "late", LATE)
    hmz = Hmz(workspace)
    run = hmz.run("./late", "late", budget={"cost": 1})
    attempt = run.attempt
    from hmz.sdk.client import Client

    with Client.local(kind="sdk") as client:
        # Named for the daemon that checked it, which alone takes it.
        assert where.named_for(attempt) == client.daemon == where.daemon_id()
        other = ("f" if client.daemon[0] != "f" else "e") * where.DAEMON_DIGITS
        with pytest.raises(Refused, match="names another daemon") as elsewhere:
            client.call(
                "epic.attach",
                {
                    "workspace": where.workspace(workspace),
                    "slot": "exec:",
                    "attempt": f"{other}_{attempt[-16:]}",
                },
            )
        assert elsewhere.value.code == 409
        # Refused before any host was opened for it.
        assert not [
            one
            for one in client.call("hosts.list", {})["held"]
            if one["workspace"] == where.workspace(workspace)
        ]
    assert hmz.epics.attempt(attempt) == ("absent", "")
    # Its flow was read to check it, and is not read again to start it until this has gone.
    (workspace / "held").write_text("")
    threading.Thread(target=lambda: _quietly(run.start), daemon=True).start()
    assert until(lambda: hmz.epics.attempt(attempt) == ("pending", ""))

    # The daemon goes once the host is starting it: the host says it to the next daemon.
    assert until(lambda: attempt in _starting(workspace))
    pid = where.held(where.at())["pid"]
    os.kill(pid, signal.SIGKILL)
    assert until(lambda: not where.alive(pid))
    pending = until(lambda: hmz.epics.attempt(attempt) == ("pending", ""))
    assert pending, _where(workspace, attempt)

    (workspace / "held").unlink()
    assert until(lambda: hmz.epics.attempt(attempt)[0] == "present")
    epic = hmz.epics.attempt(attempt)[1]
    began = json.loads((under(workspace) / epic / JOURNAL).read_text().splitlines()[0])
    assert began["attempt"] == attempt
    # The file is there a moment before what the flow writes in it.
    said = workspace / "attempt"
    assert until(lambda: said.is_file() and said.read_text())
    assert said.read_text() == attempt

    # What cannot be read among the epics of the workspace may be the one: not known.
    torn = under(workspace) / "20260101T000000.000Z-ffffff"
    torn.mkdir()
    (torn / JOURNAL).write_text('{"event": "x"}\n')
    assert hmz.epics.attempt("never-started-anywhere")[0] == "unknown"


def _quietly(starts: Callable[[], None]) -> None:
    """Starts a run whose daemon may go before it answers."""
    with contextlib.suppress(Exception):
        starts()


def _where(workspace: Path, attempt: str) -> object:
    """Where a start is, and what runs in its workspace, as the daemon says it."""
    from hmz.sdk.client import Client

    asked = {"workspace": where.workspace(workspace), "attempt": attempt}
    kept = [one.read_text() for one in (where.at() / "hosts").glob("*.json")]
    with Client.local(kind="sdk") as client:
        return (
            client.call("runs.attempt", asked),
            client.call("hosts.list", {}),
            [(said, where.alive(json.loads(said)["pid"])) for said in kept],
        )


def _starting(workspace: Path) -> list[str]:
    """What each start a host of the workspace took and has not settled is called, as it says."""
    from hmz.sdk.client import Client

    said: list[str] = []
    with Client.local(kind="sdk") as client:
        for held in client.call("hosts.list", {})["held"]:
            if held["workspace"] == where.workspace(workspace):
                status = client.call(
                    "hosts.status",
                    {"workspace": held["workspace"], "slot": held["slot"]},
                )
                said += status.get("starting") or []
    return said
