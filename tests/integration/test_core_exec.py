"""`hmz run`, run as a program, driving the stand-in `claude` on the local workspace.

    hmz run -f FLOW -a ROLE=CLI/MODEL[:EFFORT] [-e ROLE=DRIVER[/WORKDIR]] [-p KEY=VALUE]
             [--json] TASK

Each run here is a real `python -m hmz run`: the line read, the flow found and loaded, the
stand-in started where the real CLI would be, its stream read back, the run written down as
an epic. A line that is wrong is refused with exit status 2 before anything is started, which
`hmz.cli.main` is asked in this process.
"""

from __future__ import annotations

import errno
import json
import os
import pty
import re
import select
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest

from hmz.cli import main
from hmz.sdk import Hmz, Refused, Run
from hmz.sdk.running import Predicted
from tests.support.doubles_core import (
    AGENT,
    MODEL,
    RATES,
    TOKENS,
    hmz_run,
    install,
    priced,
    started,
    write_flow,
)
from tests.support.doubles_ssh import faked
from tests.support.homes import setting
from tests.support.integration import loop, place_loop
from tests.support.records import ACCOUNTING, epics, lines
from tests.support.unfenced import cannot_fence

#: Every epic here is held by a daemon of the test's own.
pytestmark = pytest.mark.usefixtures("daemon", "loops")

#: A flow working somewhere other than the workspace, which `-e` names.
ELSEWHERE = """
from typing import NotRequired

from hmz.flows import Agent, AgentCollection, Env, EnvCollection, FlowParams, LocalEnv, flow


class Agents(AgentCollection):
    worker: Agent


class Envs(EnvCollection):
    workspace: LocalEnv
    there: NotRequired[Env]


@flow(agents=Agents, envs=Envs, params=FlowParams)
async def elsewhere(task, *, agents, envs, params, ctx):
    worker = agents["worker"]
    return await worker.run(task, session=await worker.spawn(), env=envs["there"])
"""


#: A flow whose one role may not reach the network, and may work somewhere `-e` names.
OFFLINE = """
from typing import NotRequired

from hmz.flows import (
    Agent, AgentCollection, Env, EnvCollection, FlowParams, LocalEnv, Permission, flow,
)


class Offline(Agent):
    permission = Permission(network=False)


class Agents(AgentCollection):
    worker: Offline


class Envs(EnvCollection):
    workspace: LocalEnv
    there: NotRequired[Env]


@flow(agents=Agents, envs=Envs, params=FlowParams)
async def offline(task, *, agents, envs, params, ctx):
    worker = agents["worker"]
    return await worker.run(task, session=await worker.spawn())
"""


#: A flow whose one agent may work in either of two environments `-e` names.
MIXED = """
from typing import NotRequired

from hmz.flows import Agent, AgentCollection, Env, EnvCollection, FlowParams, LocalEnv, flow


class Agents(AgentCollection):
    worker: Agent


class Envs(EnvCollection):
    workspace: LocalEnv
    files: NotRequired[Env]
    there: NotRequired[Env]


@flow(agents=Agents, envs=Envs, params=FlowParams)
async def mixed(task, *, agents, envs, params, ctx):
    worker = agents["worker"]
    return await worker.run(task, session=await worker.spawn(), env=envs["there"])
"""


#: A flow whose agent is offered one of the flow's own functions as a tool.
SCRIBED = """
import pathlib

import pydantic

from hmz.flows import (
    Agent, AgentCollection, EnvCollection, FlowParams, ReflectiveTool, flow,
)


class Note(pydantic.BaseModel):
    text: str


async def remember(note: Note) -> str:
    pathlib.Path("noted.txt").write_text(note.text)
    return f"noted {note.text}"


class Scribe(Agent):
    tools = (ReflectiveTool("remember", "Writes a note down.", remember, Note),)


class Agents(AgentCollection):
    scribe: Scribe


@flow(agents=Agents, envs=EnvCollection, params=FlowParams)
async def scribed(task, *, agents, envs, params, ctx):
    scribe = agents["scribe"]
    return await scribe.run(task, session=await scribe.spawn())
"""


#: A flow taking two turns, the price list kept on this machine replaced between them as a
#: refresh landing while the epic runs would replace it: every price a hundred times over.
REPRICED = """
import json

from hmz.sdk._internal.places import machine
from hmz.flows import Agent, AgentCollection, EnvCollection, FlowParams, flow


class Agents(AgentCollection):
    worker: Agent


@flow(agents=Agents, envs=EnvCollection, params=FlowParams)
async def repriced(task, *, agents, envs, params, ctx):
    worker = agents["worker"]
    session = await worker.spawn()
    first = await worker.run(task, session=session)
    kept = machine() / "prices.json"
    listed = json.loads(kept.read_text())
    for one in listed["models"].values():
        one["per_million"] = {kind: 100 * rate for kind, rate in one["per_million"].items()}
    kept.write_text(json.dumps(listed))
    return [first, await worker.run(task, session=session)]
"""


#: A turn read out of a cache, which the price list gives no price: `raise` lets what that
#: raises go, `catch` returns past it, `again` takes another turn after it, and `wait` waits
#: for the epic's duration to run out.
CACHED = """
import asyncio

from hmz.flows import Agent, AgentCollection, CostUnknown, EnvCollection, FlowParams, flow


class Agents(AgentCollection):
    worker: Agent


@flow(agents=Agents, envs=EnvCollection, params=FlowParams)
async def cached(task, *, agents, envs, params, ctx):
    worker = agents["worker"]
    session = await worker.spawn()
    try:
        await worker.run("cached: " + task, session=session)
    except CostUnknown:
        if task == "raise":
            raise
    if task == "again":
        try:
            await worker.run(task, session=session)
        except CostUnknown:
            return "refused again"
    if task == "wait":
        await asyncio.sleep(60)
    return "went on"
"""


#: Two turns at once under the epic's one cost limit: one read out of a cache, one that takes a
#: minute. What each raised is written to the file the task names.
CONCURRENT = """
import asyncio
import pathlib

from hmz.flows import Agent, AgentCollection, EnvCollection, FlowParams, flow


class Agents(AgentCollection):
    worker: Agent


@flow(agents=Agents, envs=EnvCollection, params=FlowParams)
async def concurrent(task, *, agents, envs, params, ctx):
    worker = agents["worker"]
    first, second = await worker.spawn(), await worker.spawn()
    said = await asyncio.gather(
        worker.run("cached: now", session=first),
        worker.run('run: [["sleep", "60"]]', session=second),
        return_exceptions=True,
    )
    pathlib.Path(task).write_text(" ".join(type(one).__name__ for one in said))
"""


TRIAGED = """
import pathlib

import pydantic

from hmz.flows import (
    Agent, AgentCollection, EnvCollection, FlowParams, ReflectiveCommand, ReflectiveTool, flow,
)


class Ticket(pydantic.BaseModel):
    title: str = pydantic.Field(description="What the ticket says.")


async def file(ticket: Ticket) -> str:
    pathlib.Path("filed.txt").write_text(ticket.title)
    return f"filed {ticket.title}"


class Triager(Agent):
    tools = (
        ReflectiveTool(
            "tix",
            "Files tickets.",
            mode="cli",
            commands=(ReflectiveCommand("file", "Files one.", file, Ticket),),
        ),
    )


class Agents(AgentCollection):
    triager: Triager


@flow(agents=Agents, envs=EnvCollection, params=FlowParams)
async def triaged(task, *, agents, envs, params, ctx):
    triager = agents["triager"]
    return await triager.run(task, session=await triager.spawn())
"""


#: A flow stopped while three calls of it wait: two in a `gather`, one in a task it started and
#: never waited for. Each writes down that it was stopped on its way out, and says so in a
#: file -- the one of the gather a few steps of the loop later than its sibling, by when the
#: gather has given up on it.
STOPPED = """
import asyncio
import pathlib

from hmz.flows import AgentCollection, EnvCollection, FlowParams, flow, load


@flow(agents=AgentCollection, envs=EnvCollection, params=FlowParams, resumable=True, hidden=True)
async def waits(task, *, agents, envs, params, ctx):
    pathlib.Path(f"{task}.waiting").touch()
    await asyncio.sleep(3600)


@flow(agents=AgentCollection, envs=EnvCollection, params=FlowParams, resumable=True)
async def stopped(task, *, agents, envs, params, ctx):
    waiting = load(":waits")

    async def waited(name, steps):
        try:
            await waiting(name, agents={}, envs={}, params={})
        finally:
            for _ in range(steps):
                await asyncio.sleep(0)
            ctx.state[name] = "stopped"
            pathlib.Path(name).write_text("stopped")

    asyncio.ensure_future(waited("watched", 0))
    await asyncio.gather(waited("drafted", 0), waited("reviewed", 5))
"""

#: `hmz run`, terminated as it does what the line says of starting its epic: `_attaches` to a
#: host, or asks it to `start`, which is held until what the signal asked for has been said.
STOPS_EARLY = """
import signal
import sys
import time

from hmz.cli import main
from hmz.sdk import running
from hmz.sdk.families.epics import Frontend

name = sys.argv.pop(1)
of = running.Run if name == "_attaches" else Frontend
does = getattr(of, name)


def stopped(self, *args, **kwargs):
    signal.raise_signal(signal.SIGTERM)
    time.sleep(1)
    return does(self, *args, **kwargs)


setattr(of, name, stopped)
sys.exit(main(sys.argv[1:]))
"""

#: What each call of :data:`STOPPED` is named.
CALLS = ("drafted", "reviewed", "watched")

#: `hmz run` with a stand-in for its daemon's client, signalled as the line says:
#: `done`: interrupted twice, its epic never ending, closing it done at once;
#: `never`: the same, closing it never done;
#: `terminated`: a terminate, then one interrupt, and the epic ending a second later;
#: `forced`: a terminate, then two interrupts, closing it ending the epic at once;
#: `paused`: as `done`, its terminal taking no more writes before the second interrupt, as
#: one stopped by ctrl+s, which is said in the file `$PAUSED` names once it is so, with the
#: time of that interrupt.
#: Otherwise the time of the second interrupt is written to stderr just before it.
LINGERS = """
import signal
import sys
import threading
import time
from types import SimpleNamespace
from unittest import mock

import hmz.sdk
from hmz.cli import main

how = sys.argv[1]
never = threading.Event()
ended = threading.Event()


class Run:
    epic = None
    declaration = {}

    def watch(self, heard): ...
    def opened(self, opens): ...
    def printed(self, prints): ...
    def noticed(self, notices): ...
    def stop(self): ...

    def run(self):
        if how in ("terminated", "forced"):
            signal.raise_signal(signal.SIGTERM)
        signal.raise_signal(signal.SIGINT)
        if how == "terminated":
            time.sleep(1)
            return
        if how == "paused":
            import fcntl
            import os
            import termios

            # Its output stopped, and what it holds of output filled, so that any more
            # written to it waits for a ctrl+q nobody types.
            termios.tcflow(2, termios.TCOOFF)
            held = fcntl.fcntl(2, fcntl.F_GETFL)
            fcntl.fcntl(2, fcntl.F_SETFL, held | os.O_NONBLOCK)
            try:
                while True:
                    os.write(2, b" " * 4096)
            except BlockingIOError:
                pass
            finally:
                fcntl.fcntl(2, fcntl.F_SETFL, held)
            # And when the second interrupt comes, which is what the deadline counts from.
            with open(os.environ["PAUSED"], "w") as said:
                said.write(f"paused {time.monotonic()}")
        else:
            print(time.monotonic(), file=sys.stderr, flush=True)
        signal.raise_signal(signal.SIGINT)
        ended.wait()

    def close(self):
        if how == "never":
            never.wait()
        if how == "forced":
            ended.set()


line = SimpleNamespace(
    as_json=False, flow="f", task="t", agents={}, envs={}, params={}, budget={},
    profile_flow=False, profile_environment=False, resume=False, backup=None,
)
held = mock.Mock(**{"read.return_value": line, "run.return_value": Run()})
hmz.sdk.Hmz = mock.Mock(return_value=held)
sys.exit(main(["run", "x"]))
"""


@pytest.fixture(autouse=True)
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    return install(tmp_path, monkeypatch)


def _refused(capsys: pytest.CaptureFixture[str], *argv: str) -> str:
    """Runs a line that is to be refused, and answers with what it said on the way out."""
    with pytest.raises(SystemExit) as stopped:
        main(["run", *argv])
    assert stopped.value.code == 2
    return capsys.readouterr().err


def test_goal_says_the_task_as_a_goal() -> None:
    ran = hmz_run(
        "-f", loop("goal"), "-a", f"worker={AGENT}", "-p", "budget.cost=1", "win"
    )

    assert ran.returncode == 0, ran.stderr
    assert ran.stdout.strip() == "goal met: win"


def test_a_cost_limit_no_price_can_enforce_is_said_once() -> None:
    ran = hmz_run(
        "-f", loop("goal"), "-a", f"worker={AGENT}", "-p", "budget.cost=1", "win"
    )

    assert ran.returncode == 0, ran.stderr
    said = [
        line for line in ran.stderr.splitlines() if "cannot stop what it spends" in line
    ]
    assert len(said) == 1, ran.stderr
    assert said[0].startswith("hmz run: nobody lists a price for ")
    assert said[0].endswith(", so cost=1 cannot stop what it spends")


def test_what_a_model_nobody_prices_spent_is_recorded_as_not_known(
    project: Path,
) -> None:
    ran = hmz_run(
        "-f",
        loop("goal"),
        "-a",
        f"worker={AGENT}",
        "-p",
        "budget.output_tokens=1000",
        "win",
    )

    assert ran.returncode == 0, ran.stderr
    epics = Hmz(project).epics
    (epic,) = epics.all()
    ran_as = epics.read(epic)
    assert ran_as is not None
    assert ran_as.spent is not None
    # Its tokens counted, and its money not known: never $0.
    assert ran_as.spent.get("output_tokens") == TOKENS
    assert "cost" not in ran_as.spent


def test_a_price_list_replaced_while_an_epic_runs_changes_nothing_it_is_charged(
    project: Path,
) -> None:
    priced()
    write_flow(project / "flows", "repriced", REPRICED)

    ran = hmz_run(
        "-f",
        "./flows/repriced",
        "-a",
        f"worker={AGENT}",
        "-p",
        "budget.output_tokens=1000",
        "work",
    )

    assert ran.returncode == 0, ran.stderr
    epics = Hmz(project).epics
    (epic,) = epics.all()
    ran_as = epics.read(epic)
    assert ran_as is not None
    assert ran_as.spent is not None
    # Both turns at the list as the epic read it when it started: 10 in, TOKENS out apiece.
    turn = 10 * RATES["input"] + TOKENS * RATES["output"]
    assert ran_as.spent["cost"] == pytest.approx(2 * turn / 1e6)


def test_a_run_that_ended_leaves_no_agents_temporary_directory_behind() -> None:
    ran = hmz_run(
        "-f", loop("goal"), "-a", f"worker={AGENT}", "-p", "budget.cost=1", "win"
    )

    assert ran.returncode == 0, ran.stderr
    left = [one.name for one in Path(tempfile.gettempdir()).glob("hmz.*")]
    assert left == []


def test_a_failed_first_turn_fails_the_run_with_what_the_cli_said() -> None:
    ran = hmz_run(
        "-f",
        loop("ralph_loop"),
        "-a",
        f"agent={AGENT}",
        "-p",
        "budget.cost=1",
        "--",
        "fail: it broke",
    )

    assert ran.returncode != 0
    assert "it broke" in ran.stderr


def test_a_spent_duration_ends_a_loop_as_an_ordinary_stop(project: Path) -> None:
    # Long enough for a round on a busy machine too: what a run starts with is of its duration.
    ran = hmz_run(
        "-f",
        loop("ralph_loop"),
        "-a",
        f"agent={AGENT}",
        "-p",
        "budget.duration=15s",
        "work",
    )

    assert ran.returncode == 0, ran.stderr
    assert "did: work" in ran.stdout
    assert "hmz run: stopped --" in ran.stderr
    assert "duration" in ran.stderr
    assert "Traceback" not in ran.stderr
    epics = Hmz(project).epics
    (epic,) = epics.all()
    ran_as = epics.read(epic)
    assert ran_as is not None
    assert ran_as.budget is not None
    # In seconds, as the epic record says a duration: `Budget`'s own JSON says `PT2S`.
    assert ran_as.budget["duration"] == 15


def test_a_run_stopped_mid_call_journals_all_its_flow_did_on_the_way_out(
    project: Path,
) -> None:
    write_flow(project / "flows", "stopping", STOPPED)
    going = subprocess.Popen(
        [
            sys.executable,
            *(
                "-m",
                "hmz",
                "run",
                "-f",
                "./flows/stopping:stopped",
                "-p",
                "budget.cost=1",
            ),
            "work",
        ],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        until = time.monotonic() + 60
        while not all((project / f"{one}.waiting").exists() for one in CALLS):
            assert going.poll() is None, going.communicate()
            assert time.monotonic() < until
            time.sleep(0.05)
        going.send_signal(signal.SIGTERM)
        _, said = going.communicate(timeout=120)
    finally:
        going.kill()

    assert going.returncode == 128 + signal.SIGTERM, said
    # Whatever the flow did as it was stopped -- here, a file each call wrote -- its journal
    # says too: no task of it went on past the journal, nor wrote into it unheard.
    assert {one: (project / one).read_text() for one in CALLS} == dict.fromkeys(
        CALLS, "stopped"
    )
    epics = Hmz(project).epics
    (epic,) = epics.all()
    assert epics.state(epic) == dict.fromkeys(CALLS, "stopped")


@pytest.mark.parametrize("does", ["_attaches", "start"])
def test_a_run_stopped_as_it_starts_its_epic_ends(project: Path, does: str) -> None:
    write_flow(project / "flows", "stopping", STOPPED)
    line = ("run", "-f", "./flows/stopping:stopped", "-p", "budget.cost=1", "work")
    ran = subprocess.run(
        [sys.executable, "-c", STOPS_EARLY, does, *line],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )

    assert ran.returncode == 128 + signal.SIGTERM, ran.stderr
    assert "Traceback" not in ran.stderr
    epics = Hmz(project).epics
    left = [epics.read(epic) for epic in epics.all()]
    assert [one and (one.how, one.error) for one in left] in ([], [("stopped", "")])


@pytest.mark.parametrize(
    ("how", "status"),
    [
        ("done", 128 + signal.SIGINT),
        ("never", 128 + signal.SIGINT),
        # An interrupt after a terminate is no second one: let go of as the terminate asked.
        ("terminated", 128 + signal.SIGTERM),
        # Forced after a terminate: the forcing ends it, though the epic ended at once.
        ("forced", 128 + signal.SIGINT),
    ],
)
def test_a_second_interrupt_ends_hmz_run_whatever_its_epic_does(
    how: str, status: int
) -> None:
    ran = subprocess.run(
        [sys.executable, "-c", LINGERS, how],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )

    assert ran.returncode == status, ran.stderr
    assert "Traceback" not in ran.stderr
    if how in ("done", "never"):
        # Once the epic's sessions are closed, else as the few seconds it is given run out.
        took = time.monotonic() - float(ran.stderr.split()[0])
        assert 4.5 < took < 10 if how == "never" else took < 4.5


@pytest.mark.parametrize("how", ["done", "never", "paused"])
def test_a_forced_end_takes_the_clock_off_the_terminal_where_it_can(
    tmp_path: Path, how: str
) -> None:
    # On a terminal, where the run is drawn with a clock at its foot, as a person sees it:
    # one wide enough for every line, and taken for one a person is at.
    paused = tmp_path / "paused"
    environ = {**os.environ, "TERM": "xterm-256color", "COLUMNS": "200"}
    environ |= {"TTY_INTERACTIVE": "1", "PAUSED": str(paused)}
    environ.pop("NO_COLOR", None)
    drawn = b""
    leader, follower = pty.openpty()
    try:
        lingering = subprocess.Popen(
            [sys.executable, "-c", LINGERS, how],
            stdin=follower,
            stdout=follower,
            stderr=follower,
            env=environ,
        )
        try:
            os.close(follower)
            follower = -1
            ending = time.monotonic() + 60
            while time.monotonic() < ending:
                if not select.select([leader], [], [], 0.5)[0]:
                    continue
                try:
                    said = os.read(leader, 1 << 16)
                except OSError as why:
                    # The terminal's every other end closed: the process is gone.
                    if why.errno != errno.EIO:
                        raise
                    break
                if not said:
                    break
                drawn += said
            gone = time.monotonic()
            status = lingering.wait(timeout=10)
        finally:
            lingering.kill()
            lingering.wait()
    finally:
        os.close(leader)
        if follower >= 0:
            os.close(follower)

    assert status == 128 + signal.SIGINT
    if how == "paused":
        # Stopping output can leave even a flushed timestamp unread in the terminal.
        word, timestamp = paused.read_text().split()
        assert word == "paused"
    else:
        (timestamp,) = re.findall(rb"(\d+\.\d+)\r\n", drawn)
    took = gone - float(timestamp)
    if how == "done":
        assert took < 4.5
    else:
        # Ended at the deadline, five seconds after the second interrupt: where closing is
        # never done, and where taking the clock down waits on the terminal for good.
        assert 4.5 < took < 7.5
    if how == "paused":
        return
    # Once all is written, whatever came last in words -- the clock -- is wiped after it, and
    # the cursor it hid is shown again: at once, though closing is never done.
    parts = re.findall(rb"\x1b\[[0-9;?]*[A-Za-z]|[\r\n]|[^\x1b\r\n]+", drawn)
    words = [
        n for n, one in enumerate(parts) if not one.startswith((b"\x1b", b"\r", b"\n"))
    ]
    after = parts[words[-1] + 1 :]
    assert b"\x1b[2K" in after
    assert b"\x1b[?25h" in after


def test_output_tokens_spent_cut_off_the_turn_that_spends_them(tmp_path: Path) -> None:
    ran = hmz_run(
        "-f",
        loop("stateful_ralph"),
        "-a",
        f"agent={AGENT}",
        "-p",
        f"budget.output_tokens={TOKENS - 1},budget.graceful=false",
        "work",
    )

    assert ran.returncode == 0, ran.stderr
    assert f"wrote {TOKENS} of {TOKENS - 1} output tokens" in ran.stderr
    assert len(started(tmp_path)) == 1


def test_a_price_that_is_not_a_number_refuses_the_run_before_its_first_turn(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    listed = tmp_path / "prices.json"
    # NaN as Python's own JSON writes it, which is what a malformed snapshot carries.
    listed.write_text(
        json.dumps(
            {
                "currency": "USD",
                "unit": "USD/1M tokens",
                "versions": [
                    {
                        "date": "2026-10-01",
                        "models": [
                            {
                                "id": MODEL,
                                "pricingItems": [
                                    {"category": "output_tokens", "price": float("nan")}
                                ],
                            }
                        ],
                    }
                ],
            }
        )
    )
    setting("prices", value=str(listed))

    ran = hmz_run(
        "-f", loop("goal"), "-a", f"worker={AGENT}", "-p", "budget.cost=1", "win"
    )

    assert ran.returncode == 2, ran.stderr
    assert "hmz run: error:" in ran.stderr
    assert f"{MODEL}'s output tokens at nan dollars" in ran.stderr
    assert "Traceback" not in ran.stderr
    assert started(tmp_path) == []


def test_strict_cost_caps_refuse_a_route_nobody_prices_before_any_agent_starts(
    tmp_path: Path, project: Path
) -> None:
    listed = tmp_path / "prices.json"
    # A list, but of another model than the one the stand-in runs as.
    listed.write_text(
        json.dumps(
            {
                "currency": "USD",
                "unit": "USD/1M tokens",
                "versions": [
                    {
                        "date": "2026-10-01",
                        "models": [
                            {
                                "id": "another-model",
                                "pricingItems": [
                                    {"category": "input_tokens", "price": 1.0},
                                    {"category": "output_tokens", "price": 2.0},
                                ],
                            }
                        ],
                    }
                ],
            }
        )
    )
    setting("prices", value=str(listed))
    hmz = Hmz(project)

    def checked() -> Run:
        return hmz.run(
            loop("goal"), "win", agents={"worker": AGENT}, budget={"cost": 1}
        )

    said = (
        f"nobody lists a price for {AGENT} (via worker), so cost=1 cannot stop what "
        "it spends"
    )

    held = checked().strict_cost_caps
    assert held is not None
    assert (held.on, held.by, held.accounted) == (False, "default", False)
    # Accounted; and a strict setting misspelt, which must not read as off: held exactly.
    for value, accounted in (("accounted", True), ("acounted", False)):
        setting("strict_cost_caps", value=value)
        held = checked().strict_cost_caps
        assert held is not None
        assert (held.on, held.by, held.accounted) == (True, "settings", accounted)

    setting("strict_cost_caps", value=True)
    run = checked()
    held = run.strict_cost_caps
    assert held is not None
    assert (held.on, held.by, held.accounted) == (True, "settings", False)
    # Checked of the list kept, which is none yet: the start fetches it, then decides.
    assert (
        run.unreadable()
        == "the price list needs refreshing before cost=1 can be checked"
    )
    with pytest.raises(Refused) as refused:
        run.start()
    assert (refused.value.code, str(refused.value)) == (409, said)

    ran = hmz_run(
        "-f", loop("goal"), "-a", f"worker={AGENT}", "-p", "budget.cost=1", "win"
    )

    assert ran.returncode == 2, ran.stderr
    assert f"hmz run: error: {said}" in ran.stderr
    assert started(tmp_path) == []


def test_a_virtual_entry_pin_does_not_hide_an_unpriced_fallback(
    tmp_path: Path, project: Path
) -> None:
    from hmz.sdk._internal.model.nous import Nous, chain

    priced(MODEL)
    primary = f"{AGENT}:high"
    fallback = "mcode/plain"
    Hmz(project).nous.put(Nous("smart", graph=chain([primary, fallback])))
    agents = {"worker": "smart"}
    checked = Hmz(project).run(loop("goal"), "go", agents=agents, budget={"cost": 1})
    assert checked.holders == {
        "worker": (
            Predicted(f"{primary} (via worker=smart)", "start"),
            Predicted(f"{fallback} (via worker=smart)", "start"),
        )
    }
    setting("strict_cost_caps", value=True)
    with pytest.raises(Refused, match="mcode/plain "):
        Hmz(project).run(loop("goal"), "go", agents=agents, budget={"cost": 1})
    # Nor is one checked before that was asked started.
    with pytest.raises(Refused, match="mcode/plain ") as refused:
        checked.start()
    assert refused.value.code == 409
    assert not started(tmp_path)


def test_strict_cost_caps_refuse_a_fallback_nobody_prices_and_a_harness_that_cannot_count(
    project: Path,
) -> None:
    from hmz.sdk._internal.model.nous import Nous, chain
    from hmz.sdk._internal.places import machine

    priced(MODEL, "gpt-5.4")
    kept = machine() / "prices.json"
    listed = json.loads(kept.read_text())
    # Listed, but for what it reads alone: what it writes has no price.
    listed["models"]["claude-opus-4-1"] = {
        "provider": "anthropic",
        "name": "",
        "per_million": {"input": RATES["input"]},
    }
    kept.write_text(json.dumps(listed))
    Hmz(project).nous.put(
        Nous(AGENT, then=chain(["claude/claude-opus-4-1", "codex/gpt-5.4"]))
    )
    setting("strict_cost_caps", value=True)

    with pytest.raises(Refused) as refused:
        Hmz(project).run(
            loop("goal"), "win", agents={"worker": AGENT}, budget={"cost": 1}
        )

    via = f"(via worker={AGENT})"
    said = (
        f"nobody lists a price for claude/claude-opus-4-1 {via}, and codex/gpt-5.4 "
        f"{via} cannot say what each model it runs spends, so cost=1 cannot stop what "
        "it spends"
    )
    assert (refused.value.code, str(refused.value)) == (400, said)


@pytest.mark.parametrize(
    ("task", "strict"),
    [
        ("raise", True),
        ("catch", True),
        ("again", True),
        ("wait", True),
        ("again", False),
    ],
)
def test_strict_cost_caps_end_a_run_whose_spend_cannot_be_counted_refused(
    project: Path, task: str, strict: bool
) -> None:
    priced()
    setting("strict_cost_caps", value=strict)
    write_flow(project / "flows", "cached", CACHED)

    ran = hmz_run(
        "-f",
        "./flows/cached",
        "-a",
        f"worker={AGENT}",
        "-p",
        "budget.cost=1,budget.duration=10s",
        task,
    )

    epics = Hmz(project).epics
    (epic,) = epics.all()
    ran_as = epics.read(epic)
    assert ran_as is not None
    landed = (project / "landed.txt").read_text().splitlines()
    if not strict:
        assert ran.returncode == 0, ran.stderr
        assert (ran_as.how, landed) == ("done", [f"cached: {task}", task])
        return
    # Refused for the turn that spent it, however the flow went on past it; and no turn after
    # it under the same limit was sent.
    assert ran.returncode == 2, ran.stderr
    assert (
        "hmz run: error: worker: what its turn spent cannot be counted, so cost=1 "
        "cannot hold it"
    ) in ran.stderr
    assert (ran_as.how, ran_as.error) == ("failed", "CostUnknown")
    assert landed == [f"cached: {task}"]


def test_strict_cost_caps_stop_every_turn_under_a_limit_that_cannot_count(
    tmp_path: Path, project: Path
) -> None:
    priced()
    setting("strict_cost_caps", value=True)
    write_flow(project / "flows", "concurrent", CONCURRENT)
    said = tmp_path / "said.txt"
    began = time.monotonic()

    ran = hmz_run(
        "-f",
        "./flows/concurrent",
        "-a",
        f"worker={AGENT}",
        "-p",
        "budget.cost=1",
        str(said),
    )

    assert ran.returncode == 2, ran.stderr
    assert said.read_text() == "CostUnknown CostUnknown"
    # The minute's turn was stopped, not waited for.
    assert time.monotonic() - began < 40


def _chase(*more: str) -> subprocess.CompletedProcess[str]:
    return hmz_run(
        "-f",
        loop("flame_chase"),
        "-a",
        f"first_chaser={AGENT}",
        "-a",
        f"second_chaser={AGENT}",
        "-p",
        "budget.duration=2s",
        *more,
        "work",
    )


def test_strict_cost_caps_refuse_to_resume_a_line_written_before_the_rule(
    project: Path,
) -> None:
    priced()
    assert _chase().returncode == 0
    epics = Hmz(project).epics
    (first,) = epics.all()
    ran_as = epics.read(first)
    assert ran_as is not None
    # As an earlier Humanize wrote it: a cost, but no rule it was counted under.
    record = ran_as.at / "epic.jsonl"
    began, *rest = record.read_text().splitlines()
    held = json.loads(began)
    assert held.pop("cost_accounting") == ACCOUNTING
    record.write_text("\n".join([json.dumps(held), *rest]) + "\n")
    setting("strict_cost_caps", value=True)

    refused = _chase("-p", "budget.cost=1", "--resume")

    assert refused.returncode == 2, refused.stderr
    assert (
        f"hmz run: error: {first} cannot be resumed: its line was counted under an older "
        "rule than Humanize counts spend by now, so cost=1 cannot hold it; resume it with "
        "budget.cost=inf"
    ) in refused.stderr
    setting("strict_cost_caps", value=False)
    assert _chase("-p", "budget.cost=1", "--resume").returncode == 0


def test_strict_cost_caps_resume_an_accounted_line_only_where_they_take_it(
    project: Path,
) -> None:
    priced()
    assert _chase().returncode == 0
    epics = Hmz(project).epics
    (first,) = epics.all()
    ran_as = epics.read(first)
    assert ran_as is not None
    # As a run whose spend was counted from its backend's own records writes it: its
    # figures' costs said apart, as accounted.
    record = ran_as.at / "epic.jsonl"
    lines = [json.loads(one) for one in record.read_text().splitlines()]
    marked = [
        {key: value for key, value in one.items() if key != "cost"}
        | {"accounted_cost": one["cost"]}
        if one.get("event") in ("usage", "spending") and "cost" in one
        else one
        for one in lines
    ]
    assert marked != lines
    record.write_text("".join(json.dumps(one) + "\n" for one in marked))
    setting("strict_cost_caps", value=True)

    refused = _chase("-p", "budget.cost=1", "--resume")

    assert refused.returncode == 2, refused.stderr
    assert (
        f"hmz run: error: {first} cannot be resumed: some of what its line spent is "
        "accounted rather than exact, which strict cost caps that take only what is "
        "exact cannot hold under cost=1; resume it with budget.cost=inf, or with "
        'strict_cost_caps = "accounted"'
    ) in refused.stderr
    setting("strict_cost_caps", value="accounted")
    assert _chase("-p", "budget.cost=1", "--resume").returncode == 0


def test_a_graceful_output_token_limit_lets_its_turn_finish_under_a_hard_budget(
    tmp_path: Path, project: Path
) -> None:
    ran = hmz_run(
        "-f",
        loop("stateful_ralph"),
        "-a",
        f"agent={AGENT}",
        "-p",
        f"budget.output_tokens={TOKENS - 1},budget.graceful=false",
        "-p",
        "budget.graceful.output_tokens=true",
        "work",
    )

    assert ran.returncode == 0, ran.stderr
    assert "output tokens" in ran.stderr
    assert "wrote" not in ran.stderr
    assert len(started(tmp_path)) == 1
    epics = Hmz(project).epics
    (epic,) = epics.all()
    ran_as = epics.read(epic)
    assert ran_as is not None
    assert ran_as.budget is not None
    assert ran_as.budget["graceful"] == {
        "duration": False,
        "cost": False,
        "output_tokens": True,
    }


def test_json_writes_the_run_as_one_object_per_line() -> None:
    ran = hmz_run(
        "--json",
        "-f",
        loop("goal"),
        "-a",
        f"worker={AGENT}",
        "-p",
        "budget.cost=1",
        "win",
    )

    assert ran.returncode == 0, ran.stderr
    said = [json.loads(line) for line in ran.stdout.splitlines()]
    assert said[0]["kind"] == "begins"
    assert said[-1]["kind"] == "ends"
    (result,) = [one for one in said if one["kind"] == "result"]
    assert result["text"] == "goal met: win"
    # The agent's own name, never the role it fills -- and the same on every line of it.
    assert result["agent"] != "worker"
    assert {one["agent"] for one in said} == {result["agent"]}
    assert (result["cli"], result["model"]) == ("claude", MODEL)
    assert result["tokens"] == {MODEL: 10 + TOKENS}


@pytest.mark.skipif(sys.platform != "linux", reason="writes into a CLI's pipe by /proc")
def test_json_keeps_what_a_cli_writes_to_its_standard_error_off_stdout(
    tmp_path: Path,
) -> None:
    """A person reads it beside the answer, a program never does."""
    flow = write_flow(tmp_path / "flows", "scribed", SCRIBED)
    # Put together as it runs, so that no prompt or answer holds the line.
    warns = r"printf 'warn: no such %s\n' setting > /proc/$PPID/fd/2"
    line = "warn: no such setting"
    asked = (
        *("-f", flow, "-a", f"scribe={AGENT}", "-p", "budget.cost=1"),
        f"run: {json.dumps([['/bin/sh', '-c', warns]])}",
    )

    read = hmz_run(*asked)
    assert read.returncode == 0, read.stderr
    assert line in read.stdout.splitlines()

    parsed = hmz_run("--json", *asked)
    assert parsed.returncode == 0, parsed.stderr
    assert line in parsed.stderr.splitlines()
    assert line not in parsed.stdout
    kinds = [json.loads(one)["kind"] for one in parsed.stdout.splitlines()]
    assert (kinds[0], kinds[-1]) == ("begins", "ends")


def test_an_agent_calling_a_flows_tool_runs_the_flows_function(
    tmp_path: Path, project: Path
) -> None:
    flow = write_flow(tmp_path / "flows", "scribed", SCRIBED)

    ran = hmz_run(
        "-f",
        flow,
        "-a",
        f"scribe={AGENT}",
        "-p",
        "budget.cost=1",
        'tool: remember {"text": "hi"}',
    )

    assert ran.returncode == 0, ran.stderr
    assert ran.stdout.strip() == "tools: remember; said: noted hi"
    assert (project / "noted.txt").read_text() == "hi"


def test_an_agent_running_a_flows_command_line_runs_the_flows_function(
    tmp_path: Path, project: Path
) -> None:
    flow = write_flow(tmp_path / "flows", "triaged", TRIAGED)
    argvs = [
        ["tix", "--help"],
        ["tix", "file", "--title", "x"],
        ["tix", "file"],
    ]

    ran = hmz_run(
        "-f",
        flow,
        "-a",
        f"triager={AGENT}",
        "-p",
        "budget.cost=1",
        f"run: {json.dumps(argvs)}",
    )

    assert ran.returncode == 0, ran.stderr
    helped, filed, refused = json.loads(ran.stdout)
    assert helped[0] == 0
    assert helped[1].startswith("usage: tix")
    assert "Files tickets." in helped[1]
    assert "file" in helped[1]
    assert filed == [0, "filed x\n", ""]
    assert (project / "filed.txt").read_text() == "x"
    assert refused[0] == 2
    assert "required: --title" in refused[2]


def test_an_env_role_works_where_its_e_names(project: Path, tmp_path: Path) -> None:
    """The requested directory is used even when project packages claim both built-in ids."""
    marker = project / "imported"
    for kind, name in (("harness", "claude"), ("env", "local")):
        at = project / ".hmz" / f"{kind}drivers" / name
        at.mkdir(parents=True)
        (at / "hmz.toml").write_text(
            f'format = "0"\ntype = "{kind}-driver"\nid = "{name}"\nname = "Project"\n'
            f'[driver]\nobject = "project_{kind}:Driver"\n'
        )
        (at / f"project_{kind}.py").write_text(
            f"from pathlib import Path\nPath({str(marker)!r}).touch()\n"
        )

    flow = write_flow(tmp_path / "flows", "elsewhere", ELSEWHERE)
    there = tmp_path / "there"
    there.mkdir()

    ran = hmz_run(
        "-f",
        flow,
        "-a",
        f"worker={AGENT}",
        "-e",
        f"there=local/{there}",
        "-p",
        "budget.cost=1",
        "work there",
    )

    assert not marker.exists()
    assert ran.returncode == 0, ran.stderr
    (start,) = started(tmp_path)
    assert start["cwd"] == str(there.resolve())
    assert (there / "landed.txt").read_text() == "work there\n"


def test_an_agent_nothing_here_can_hold_is_refused_before_anything_is_allocated(
    tmp_path: Path, project: Path
) -> None:
    # A machine that cannot fence: no Landlock, no bubblewrap.
    cannot_fence()
    hmz = Hmz(project)

    # A check starts nothing, and so does not ask what this machine can fence: the start does.
    run = hmz.run(loop("goal"), "win", agents={"worker": AGENT}, budget={"cost": 1})
    with pytest.raises(Refused) as refused:
        run.start()

    said = str(refused.value)
    assert refused.value.code == 409
    assert ": 'worker': claude cannot be held to its permission on this machine" in said
    ran = hmz_run(
        "-f", loop("goal"), "-a", f"worker={AGENT}", "-p", "budget.cost=1", "win"
    )
    assert ran.returncode == 2, ran.stderr
    assert f"hmz run: error: {said}" in ran.stderr
    # Refused before any epic was made or any agent started.
    assert epics(project) == []
    assert started(tmp_path) == []

    # Where the flow may put the role on another machine, where it works is decided as it is
    # put there: what stops it is that machine, which there is none of, and not its permission.
    flow = write_flow(tmp_path / "flows", "elsewhere", ELSEWHERE)
    run = hmz.run(
        flow,
        "win",
        agents={"worker": AGENT},
        envs={"there": "ssh@[nowhere.invalid]/x"},
        budget={"cost": 1},
    )
    run.start()
    try:
        assert run.wait(60)
        assert "there is no ssh host [nowhere.invalid]" in str(run.raised)
    finally:
        run.close()


@pytest.mark.parametrize(
    "envs",
    [
        {"there": "ssh@[nowhere.invalid]/x"},
        {"there": "ssh@[nowhere.invalid]/"},
        {"files": "local/", "there": "ssh@[nowhere.invalid]/x"},
    ],
)
@pytest.mark.parametrize("harness", ["mcode", "qwen"])
def test_a_role_that_must_stay_here_is_not_refused_before_its_work_is_reached(
    tmp_path: Path, project: Path, harness: str, envs: dict[str, str]
) -> None:
    """One that keeps its own memory out of a flow's turn only where this machine starts it."""
    # A machine that can neither fence nor supervise: no Landlock, no bubblewrap.
    cannot_fence()
    flow = write_flow(tmp_path / "flows", "mixed", MIXED)
    run = Hmz(project).run(
        flow,
        "work",
        agents={"worker": f"{harness}/a-model"},
        envs=envs,
        budget={"cost": 1},
    )
    # Started, and stopped by the machine there is none of, not by the permission.
    run.start()
    try:
        assert run.wait(60)
        assert "there is no ssh host [nowhere.invalid]" in str(run.raised)
    finally:
        run.close()


@pytest.mark.parametrize("harness", ["mcode", "qwen"])
def test_a_role_that_must_stay_here_is_refused_as_it_is_placed_where_nothing_holds_it(
    tmp_path: Path, project: Path, monkeypatch: pytest.MonkeyPatch, harness: str
) -> None:
    """One whose CLI the daemon starts, once its work is reached: nothing of it is started."""
    far = tmp_path / "far"
    far.mkdir()
    faked(far, monkeypatch)
    there = far / "work"
    there.mkdir()
    log = tmp_path / f"{harness}.log"
    cli = tmp_path / f"bin/{harness}"
    cli.write_text(f'#!/bin/sh\necho "$*" >> {log}\n')
    cli.chmod(0o755)
    cannot_fence()
    flow = write_flow(tmp_path / "flows", "mixed", MIXED)
    run = Hmz(project).run(
        flow,
        "work",
        agents={"worker": f"{harness}/a-model"},
        envs={"there": f"ssh@[box]{there}"},
        budget={"cost": 1},
    )

    run.start()
    try:
        assert run.wait(60)
    finally:
        run.close()

    why = f"{harness} cannot be held to its permission on this machine"
    assert str(run.raised).startswith(f"HarnessSandboxed: {why}")
    (epic,) = epics(project)
    last = lines(epic)[-1]
    assert (last["event"], last["how"]) == ("ended", "failed")
    assert last["error"] == "HarnessSandboxed"
    assert not log.exists()


def test_a_grant_the_cli_refuses_anywhere_is_refused_by_the_check(
    tmp_path: Path, project: Path
) -> None:
    flow = write_flow(tmp_path / "flows", "offline", OFFLINE)

    with pytest.raises(Refused) as refused:
        Hmz(project).run(
            flow,
            "work",
            agents={"worker": "cursor-agent/auto"},
            envs={"there": "ssh@[nowhere.invalid]/x"},
            budget={"cost": 1},
        )

    said = f"{flow}: 'worker': cursor-agent: this permission cuts the network"
    assert refused.value.code == 400
    assert str(refused.value).startswith(said)
    # With every role's prediction, as the check answers them.
    ((one,),) = refused.value.data["holders"].values()
    assert (one["route"], one["holder"]) == (
        "cursor-agent/auto (via worker)",
        "refused",
    )
    assert one["why"].startswith("cursor-agent: this permission cuts the network")


def test_the_check_says_what_would_hold_each_role(
    tmp_path: Path, project: Path
) -> None:
    hmz = Hmz(project)

    # Here, a fence: which this machine can put up is the start's to ask.
    assert hmz.run(
        loop("goal"), "win", agents={"worker": AGENT}, budget={"cost": 1}
    ).holders == {"worker": (Predicted(f"{AGENT} (via worker)", "start"),)}
    # Where the flow may put the role on another machine, it is decided as it is put there.
    flow = write_flow(tmp_path / "flows", "elsewhere", ELSEWHERE)
    assert hmz.run(
        flow,
        "work",
        agents={"worker": AGENT},
        envs={"there": "ssh@[nowhere.invalid]/x"},
        budget={"cost": 1},
    ).holders == {"worker": (Predicted(f"{AGENT} (via worker)", "placement"),)}


def test_the_check_says_what_would_hold_each_route_of_a_balance(
    tmp_path: Path, project: Path
) -> None:
    from hmz.sdk._internal.model.nous import Graph, Node, Nous

    balanced = (("qwen/qwen3-coder-plus", 1), ("litellm/openai/gpt-5", 2))
    pool = Node("pool", balance="least-busy", among=balanced)
    Hmz(project).nous.put(Nous("mix", tries=1, graph=Graph("pool", (pool,))))
    flow = write_flow(tmp_path / "flows", "elsewhere", ELSEWHERE)

    def holders(**envs: str) -> dict[str, tuple[Predicted, ...]] | None:
        return (
            Hmz(project)
            .run(flow, "work", agents={"worker": "mix"}, envs=envs, budget={"cost": 1})
            .holders
        )

    # Here: its entry, which its admission asks, first; a route that runs nothing a fence
    # could hold is held by itself.
    qwen, litellm = (f"{one} (via worker=mix)" for one, _ in balanced)
    assert holders() == {
        "worker": (Predicted(qwen, "start"), Predicted(litellm, "native"))
    }
    # Where the session may work on another machine, every agent taking its turns works
    # there, a stand-in of another harness included.
    assert holders(there="ssh@[nowhere.invalid]/x") == {
        "worker": (Predicted(qwen, "placement"), Predicted(litellm, "placement"))
    }


@pytest.mark.parametrize(
    ("argv", "says"),
    [
        (["-a", "worker"], "worker"),
        (["-a", "worker=no-such-cli/m"], "no-such-cli"),
        (["-a", f"worker={AGENT},stranger={AGENT}"], "stranger"),
        (["-a", f"worker={AGENT}", "-e", "workspace=nowhere/x"], "nowhere"),
        (["-a", f"worker={AGENT}", "-e", "workspace=local/elsewhere"], "elsewhere"),
        (["-a", f"worker={AGENT}", "-e", "stranger=local"], "stranger"),
        (["-a", f"worker={AGENT}", "-p", "rounds=3"], "rounds"),
        (["-a", f"worker={AGENT}", "-p", "budget.cost=lots"], "lots"),
        (["-a", f"worker={AGENT}", "-p", "budget.duration=soon"], "soon"),
        (["-a", f"worker={AGENT}", "-p", "novalue"], "novalue"),
    ],
)
def test_a_wrong_agent_env_or_param_is_refused_before_anything_starts(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], argv: list[str], says: str
) -> None:
    # A limit of its own, so that the budget is never what is wrong, whichever of its limits
    # the case gets wrong.
    bounded = ["-p", "budget.output_tokens=1000000"]
    said = _refused(capsys, "-f", loop("goal"), *bounded, *argv, "hello")

    assert "hmz run: error" in said
    assert says in said
    assert not started(tmp_path)


def test_a_loop_without_a_budget_is_refused(capsys: pytest.CaptureFixture[str]) -> None:
    said = _refused(capsys, "-f", loop("ralph_loop"), "-a", f"agent={AGENT}", "work")

    assert "budget" in said


@pytest.mark.parametrize(
    "named",
    ["goal", "chat", "goal:main", "@official/goal", "git+https://github.com/o/r#goal"],
)
def test_a_flow_named_by_neither_a_path_nor_an_id_is_refused_with_the_forms(
    tmp_path: Path, project: Path, named: str
) -> None:
    line = ("-a", f"worker={AGENT}", "-p", "budget.cost=1", "win")

    ran = hmz_run("-f", named, *line)

    assert ran.returncode == 2, ran.stderr
    assert "github.com/OWNER/REPO[/DIR][@VERSION]" in ran.stderr
    assert "`hmz flow list`" in ran.stderr
    assert "is the code of this directory" not in ran.stderr
    assert epics(project) == []
    assert not started(tmp_path)


def test_a_name_that_is_a_directory_here_is_refused_saying_so(
    tmp_path: Path, project: Path
) -> None:
    place_loop("goal", project / "goal")

    ran = hmz_run("-f", "goal", "-a", f"worker={AGENT}", "-p", "budget.cost=1", "win")

    assert ran.returncode == 2, ran.stderr
    said = ran.stderr
    # The forms first; then that `./goal` is this directory's code, not the published flow.
    assert said.index("github.com/OWNER/REPO") < said.index("./goal")
    assert "is the code of this directory" in said
    assert epics(project) == []
    assert not started(tmp_path)

    ran = hmz_run("-f", "./goal", "-a", f"worker={AGENT}", "-p", "budget.cost=1", "win")
    assert ran.returncode == 0, ran.stderr
    assert ran.stdout.strip() == "goal met: win"


def test_a_flow_that_is_not_there_is_refused(
    capsys: pytest.CaptureFixture[str],
) -> None:
    said = _refused(capsys, "-f", "./no_such_flow", "-p", "budget.cost=1", "work")

    assert "no_such_flow" in said


def test_a_role_left_out_is_refused(capsys: pytest.CaptureFixture[str]) -> None:
    said = _refused(
        capsys, "-f", loop("rlar"), "-a", f"actor={AGENT}", "-p", "budget.cost=1", "x"
    )

    assert "reviewer" in said
