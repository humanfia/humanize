"""`epic.*`: epics started, refused, stopped and picked up, of flows of the user's own."""

from __future__ import annotations

import json
import shutil
import time
from typing import TYPE_CHECKING, Any

from sides import PATIENCE

from . import case, puts, why_ended
from .chat import AGENT, holds, standin, waits
from .flows import NO_VALUES

if TYPE_CHECKING:
    from sides import Session, Side

#: A flow of each way an epic ends, and one that is picked up.
WORKS = '''
import asyncio
from pathlib import Path

from hmz.flows import (
    Agent,
    AgentCollection,
    EnvCollection,
    FlowNotFound,
    FlowParams,
    LocalEnv,
    flow,
)


class Agents(AgentCollection):
    worker: Agent


class Envs(EnvCollection):
    workspace: LocalEnv


class Params(FlowParams):
    how: str = "returns"


@flow(agents=Agents, envs=Envs, params=Params)
async def works(task, *, agents, envs, params, ctx):
    """Ends as it is told to."""
    Path("going").touch()
    while params.how == "waits":
        await asyncio.sleep(0.05)
    if params.how == "catches":
        try:
            await asyncio.sleep(600)
        except asyncio.CancelledError:
            return {"caught": task}
    if params.how == "raises":
        raise ValueError("no such thing")
    if params.how == "fails":
        raise FlowNotFound("it could not")
    return {"task": task}


@flow(agents=Agents, envs=Envs, params=Params, resumable=True)
async def carries(task, *, agents, envs, params, ctx):
    """Keeps what it did, and goes on from it."""
    ctx.state["done"] = [*ctx.state.get("done", []), task]
    while not Path("go").exists():
        await asyncio.sleep(0.05)
    return list(ctx.state["done"])
'''

MANIFEST = """\
format = "0"
type = "flow"
id = "works"
name = "works"

[entries.works]
function = "__init__:works"
description = "Ends as it is told to."

[entries.carries]
function = "__init__:carries"
description = "Keeps what it did, and goes on from it."
"""


def flows(on: Side) -> str:
    """Puts the flows in the project, and answers with what names the first."""
    at = on.project / "works"
    at.mkdir()
    (at / "__init__.py").write_text(WORKS)
    (at / "hmz.toml").write_text(MANIFEST)
    return "./works:works"


def attached(client: Session, where: str, slot: str = "", **more: Any) -> str:
    said = client.call("epic.attach", workspace=where, slot=slot, **more)
    client.until(lambda one: one["type"] == "live")
    return said["sub"]


def goes(on: Side, client: Session, run: int) -> None:
    """Waits until a run has its epic, and its flow is called.

    One stopped before leaves no epic at all, and what is told of the run before names that
    one's epic until this one has its own.
    """
    client.until(
        lambda told: told["type"] == "run" and told["run"] == run and told["epic"]
    )
    going = on.project / "going"
    until = time.monotonic() + PATIENCE
    while not going.exists():
        if time.monotonic() > until:
            raise AssertionError(f"the flow of run {run} was never called")
        time.sleep(0.02)


def saves(on: Side) -> None:
    """Waits until the flow of an epic has something saved in the epic's journal.

    One stopped before leaves nothing to pick up. Read from the journal itself, since the flow
    and what writes its journal may be processes of their own.
    """
    until = time.monotonic() + PATIENCE
    while not any(
        '"t":"set"' in journal.read_text("utf-8")
        for journal in on.data.glob("hmz/epics/*/*/resume.jsonl")
    ):
        if time.monotonic() > until:
            raise AssertionError("no flow saved anything")
        time.sleep(0.02)


def going(
    on: Side, client: Session, sub: str, run: int, *more: str
) -> dict[str, dict[str, Any]]:
    """Keeps what is told of a run while its flow goes on, once all of it has been told.

    A host looks at that twice a second. Of a run over before it did, nothing is ever told.
    `more` names what else is to be told of it, each by its message, which says something then.
    """
    stands: dict[str, dict[str, Any]] = {}

    def told(one: dict[str, Any]) -> bool:
        if one["type"] in ("run", "calls", "envs", *more):
            stands[one["type"]] = one
        return (
            len(stands) == 3 + len(more)
            and stands["run"]["run"] == run
            and bool(stands["run"]["epic"])
            and all(stands[name][name] for name in ("calls", *more))
            # With what its flow was handed of it.
            and any(
                one["run"] == run and one["declared"] for one in stands["envs"]["envs"]
            )
        )

    client.until(told)
    on.says(f"while run {run} goes", stands)
    client.call("epic.status", sub=sub)
    return stands


def rests(client: Session, sub: str) -> None:
    """Waits until what a host looks at twice a second has been looked at, and is told of it.

    What stands before that is what the host happened to have looked at as the run ended.
    """
    time.sleep(1.2)
    client.call("epic.status", sub=sub)
    client.catches_up()


@case()
def nothing_to_start(on: Side) -> None:
    client = on.start()
    where = str(on.project)
    client.call("epic.start", sub="x", flow="one")
    sub = attached(client, where)
    client.call("epic.start", sub=sub)
    client.call("epic.start", sub=sub, flow="", task="it")
    client.call("epic.start", sub=sub, agents={"a": 3})
    client.call("epic.start", sub=sub, flow_env=3)
    client.call("epic.start", sub=sub, flow_env="://invalid")
    client.call("epic.start", sub=sub, flow_env="nope/x")
    client.call("epic.start", sub=sub, flow_env="ssh@ghost/x")
    client.call("epic.start", sub=sub, flow_env="local/tmp")
    client.call("epic.stop", sub=sub)
    client.call("epic.force", sub=sub)
    client.call("epic.status", sub=sub)


@case()
def of_a_chat(on: Side) -> None:
    client = on.start()
    sub = attached(client, str(on.project), slot="chat:abc")
    client.call("epic.start", sub=sub, flow="one", task="it")
    client.call("epic.start", sub=sub, flow_env="://invalid")


@case(
    differs={
        r"/calls/8/error/message": (
            (
                "REQ-FLOW-027: params refused are told by path and message, without the values, "
                "which may be secrets"
            ),
            NO_VALUES,
        ),
        r"/calls/7/error/message": (
            "REQ-DAEMON-013: a `LocalEnv` role may be given an environment, and is listed",
            puts(("are none$", "are 'workspace'")),
        ),
    }
)
def refused(on: Side) -> None:
    client = on.start()
    where, one = str(on.project), flows(on)
    sub = attached(client, where)
    good: dict[str, Any] = {"agents": {"worker": AGENT}, "budget": {"cost": 1}}
    for more in (
        {"flow": "ghost"},
        {"agents": {}},
        {"agents": {"worker": "nope/x"}},
        {"agents": {"worker": f"claude@ghost/{AGENT}"}},
        {"agents": {"zed": AGENT}},
        {"envs": {"zed": "local/x"}},
        {"params": {"how": 3}},
        {"budget": None},
        {"budget": {"cost": -1}},
        {"budget": {"zed": 1}},
        {"resume": True},
        {"flow": "./works:carries", "resume": True},
        {"flow": "./works:carries", "resume": "ghost"},
        {"backup": ["ghost"]},
        {"remember": True, "flow": "./works:ghost"},
    ):
        client.call(
            "epic.start", sub=sub, **{"flow": one, "task": "it", **good, **more}
        )


#: A flow whose author suggests an agent for some of its roles.
MEANS = '''
from hmz.flows import Agent, AgentCollection, LocalEnv, flow


class Coder(Agent):
    default_agent = "claude/opus:high"


class Judge(Agent):
    default_agent = "codex/m;n"


class Agents(AgentCollection):
    coder: Coder
    critic: Agent
    judge: Judge
    spare: Coder | None = None


@flow(agents=Agents)
async def means(task, *, agents, envs, params, ctx):
    """Is never called."""
'''


@case(
    differs={
        r"/calls/2/error/message": (
            "REQ-DAEMON-012: the refusal names the agent the flow's author suggests",
            puts(
                (
                    "$",
                    "; its author suggests -a coder=claude/opus:high -a 'judge=codex/m;n'",
                )
            ),
        )
    }
)
def unfilled(on: Side) -> None:
    client = on.start()
    at = on.project / "means"
    at.mkdir()
    (at / "__init__.py").write_text(MEANS)
    (at / "hmz.toml").write_text(
        'format = "0"\ntype = "flow"\nid = "means"\nname = "means"\n\n'
        '[entries.means]\nfunction = "__init__:means"\n'
    )
    sub = attached(client, str(on.project))
    given = {"flow": "./means:means", "task": "it", "budget": {"cost": 1}}
    client.call("epic.start", sub=sub, **given, agents={})
    client.call("epic.start", sub=sub, **given, agents={"critic": AGENT, "zed": AGENT})
    client.call("epic.status", sub=sub)


@case(
    differs={
        **why_ended(1, "budget: works:works: its budget's duration is spent"),
        **why_ended(
            3,
            "crashed: Traceback (most recent call last):\n  <frames>\n"
            '  File "<root>/project/works/__init__.py", line 40, in works\n'
            '    raise ValueError("no such thing")\nValueError: no such thing',
        ),
        **why_ended(4, "failed: FlowNotFound: it could not"),
    }
)
def ends(on: Side) -> None:
    on.program("claude", standin())
    client = on.start()
    where, one = str(on.project), flows(on)
    sub = attached(client, where)
    good = {"flow": one, "agents": {"worker": AGENT}, "budget": {"duration": 600}}

    def ended(told: dict[str, Any]) -> bool:
        return told["type"] == "ended"

    for how in ("returns", "raises", "fails"):
        client.call("epic.start", sub=sub, task="hi", params={"how": how}, **good)
        client.until(ended)
    for how, does in (("waits", "stop"), ("catches", "stop"), ("waits", "force")):
        (on.project / "going").unlink()
        started = client.call(
            "epic.start", sub=sub, task="hi", params={"how": how}, **good
        )
        goes(on, client, started["run"])
        client.call("epic.start", sub=sub, task="another", **good)
        client.call(f"epic.{does}", sub=sub)
        client.until(ended)
        client.call("epic.stop", sub=sub)
    waits = {**good, "budget": {"duration": 1.5}}
    client.call("epic.start", sub=sub, task="hi", params={"how": "waits"}, **waits)
    client.until(ended)
    rests(client, sub)


@case()
def remembered(on: Side) -> None:
    on.program("claude", standin())
    client = on.start()
    where = str(on.project)
    own = on.project / ".hmz/flows/works"
    flows(on)
    own.parent.mkdir(parents=True, exist_ok=True)
    (on.project / "works").rename(own)
    client.call("flows.list", workspace=where)
    sub = attached(client, where)
    good: dict[str, Any] = {
        "flow": "@local/works:works", "agents": {"worker": AGENT}, "budget": {"duration": 600},
        "params": {"how": "waits"}, "remember": True,
    }  # fmt: skip
    client.call("epic.start", sub=sub, task="hi", **{**good, "budget": {}})
    started = client.call("epic.start", sub=sub, task="hi", **good)
    going(on, client, sub, started["run"])
    client.call("epic.stop", sub=sub)
    client.until(lambda one: one["type"] == "ended")
    rests(client, sub)


@case()
def picked_up(on: Side) -> None:
    on.program("claude", standin())
    client = on.start()
    where = str(on.project)
    flows(on)
    sub = attached(client, where)
    good: dict[str, Any] = {
        "flow": "./works:carries", "agents": {"worker": AGENT}, "budget": {"cost": 5},
    }  # fmt: skip
    client.call("epic.start", sub=sub, task="one", **good)
    client.until(lambda one: one["type"] == "run" and one["epic"])
    saves(on)
    client.call("epic.start", sub=sub, task="two", resume=True, **good)
    client.call("epic.stop", sub=sub)
    client.until(lambda one: one["type"] == "ended")
    started = client.call("epic.start", sub=sub, task="two", resume=True, **good)
    going(on, client, sub, started["run"])
    (on.project / "go").touch()
    first = client.until(lambda one: one["type"] == "ended")
    rests(client, sub)
    client.call("runs.list", workspace=where)
    client.call("epic.start", sub=sub, task="three", resume="ghost", **good)
    on.says("how it ended", first["how"])


@case()
def unimportable(on: Side) -> None:
    client = on.start()
    where, one = str(on.project), flows(on)
    (on.project / "works/__init__.py").write_text(
        'raise ImportError("no such module here")\n'
    )
    sub = attached(client, where)
    good: dict[str, Any] = {"agents": {"worker": AGENT}, "budget": {"cost": 1}}
    client.call("epic.start", sub=sub, flow=one, task="it", **good)
    rests(client, sub)
    client.call("runs.list", workspace=where)


@case()
def stopped_once_named(on: Side) -> None:
    on.program("claude", standin())
    client = on.start()
    where, one = str(on.project), flows(on)
    sub = attached(client, where)
    client.call(
        "epic.start", sub=sub, flow=one, task="it", agents={"worker": AGENT},
        params={"how": "waits"}, budget={"cost": 1},
    )  # fmt: skip
    # Its epic is there from here on, whatever of the flow has started by now.
    client.until(lambda told: told["type"] == "run" and told["epic"])
    client.call("epic.stop", sub=sub)
    client.until(lambda told: told["type"] == "ended")
    rests(client, sub)
    client.call("runs.list", workspace=where)


@case()
def told_everything(on: Side) -> None:
    """A start given all a start takes, whose set-up is remembered."""
    on.program("claude", standin())
    client = on.start()
    where, one = str(on.project), flows(on)
    sub = attached(client, where, attempt="attempt-one")
    good: dict[str, Any] = {
        "flow": one, "task": "hi", "agents": {"worker": AGENT}, "envs": {}, "backup": [],
        "params": {"how": "returns"}, "budget": {"duration": 600, "output_tokens": 1000},
    }  # fmt: skip
    client.call("epic.start", sub=sub, **good, idem="start-1")
    client.call("epic.start", sub=sub, **good, idem="start-1")
    client.until(lambda told: told["type"] == "ended")
    rests(client, sub)
    client.call("epic.start", sub=sub, **good, remember=True)
    shutil.copytree(on.project / "works", on.project / ".hmz/flows/works")
    offered = {**good, "flow": "@local/works:works"}
    for more in (
        {**good, "profile_flow": True},
        {**good, "profile_environment": True},
        {**offered, "profile_flow": True, "profile_environment": True, "remember": True},
    ):  # fmt: skip
        client.call("epic.start", sub=sub, **{**more, "params": {"how": "waits"}})
        holds(client)
        # Long enough to be looked at more than once.
        time.sleep(1)
        client.call("epic.stop", sub=sub)
        client.until(lambda told: told["type"] == "ended")
    rests(client, sub)
    client.call("runs.attempt", workspace=where, attempt="attempt-one")
    client.call("runs.attempt", workspace=where, attempt="attempt-two")
    client.call("flows.get", workspace=where, name="@local/works:works")
    client.call("runs.list", workspace=where)
    client.call("settings.get")
    # What was going on as it was looked at is chance, and so is how often it was.
    profiled = {}
    for at in sorted(on.data.glob("hmz/epics/*/*/*profile.jsonl")):
        lines = [json.loads(one) for one in at.read_text().splitlines()]
        profiled[at.name] = [
            *profiled.get(at.name, []),
            sorted({key for one in lines for key in one}),
        ]
        at.write_text("")
    on.says("profiled", profiled)


def of_both(said: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """What a run holds whose role took `beside`, told of one whose role took the workspace."""
    (one,) = said
    there = {key: f"{one[key]}/beside" for key in ("id", "workdir")}
    return [{**one, **there}, {**one, "declared": []}]


@case(
    differs={
        r"/calls/5/found/0": (
            "REQ-DAEMON-010: a flow runs where its `flow_env` is, and in Python where the epic is",
            "beside",
        ),
        r"/told/0/stands/envs/envs": (
            "REQ-DAEMON-010: such a role is where its flow is, the workspace held beside it",
            of_both,
        ),
    }
)
def elsewhere(on: Side) -> None:
    """A flow whose own environment is another directory of this machine."""
    on.program("claude", standin())
    client = on.start()
    where, one = str(on.project), flows(on)
    (on.project / "beside").mkdir()
    sub = attached(client, where)
    client.call(
        "epic.start", sub=sub, flow=one, task="hi", agents={"worker": AGENT},
        budget={"duration": 600}, params={"how": "waits"}, flow_env=f"local{on.project}/beside",
    )  # fmt: skip
    holds(client)
    waits(on, lambda: [*on.project.rglob("going")])
    client.call("epic.stop", sub=sub)
    client.until(lambda told: told["type"] == "ended")
    rests(client, sub)
    found = on.project.rglob("going")
    on.says("ran in", sorted(str(at.parent.relative_to(on.project)) for at in found))


@case()
def of_its_workspace(on: Side) -> None:
    """A flow that prints as it is imported, and whose own environment is the workspace."""
    client = on.start()
    where, one = str(on.project), flows(on)
    at = on.project / "works/__init__.py"
    at.write_text('print("imported")\n' + at.read_text())
    sub = attached(client, where)
    client.call(
        "epic.start", sub=sub, flow=one, task="hi", agents={"worker": AGENT},
        budget={"duration": 600}, params={"how": "waits"}, flow_env=f"local{where}",
    )  # fmt: skip
    holds(client)
    waits(on, lambda: [*on.project.rglob("going")])
    client.call("epic.stop", sub=sub)
    client.until(lambda told: told["type"] == "ended")
    rests(client, sub)
    on.stop()
    # Rust loads it once more where it is to run, and logs what it prints then: beside the record of
    # the run where there is one by the time that it is read, and in the daemon's log before.
    for log in on.data.glob("hmz/epics/*/*/host.log"):
        if log.read_text() == "hmz-daemon: imported\n":
            log.unlink()


#: What a run comes to whose flow cannot be run where it is to be, and in Python never was.
UNOPENED = (
    "REQ-DAEMON-010: a flow runs where its `flow_env` is, which Python never opened"
)


@case(
    differs={
        r"/(calls/3/result(/ended)?|told/0/stands/run)/epic": (UNOPENED, ""),
        r"/files/data/hmz/epics/.*": (UNOPENED, "<absent>"),
        r"/told/0/records/3/result": (UNOPENED, "null"),
        r"/(calls/3/result/ended|told/0/records/3)/how": (UNOPENED, "refused"),
        r"/(calls/3/result/ended|told/0/records/3)/error": (
            UNOPENED,
            "EnvConnectionError",
        ),
        r"/(calls/3/result/ended|told/0/records/3)/why": (
            UNOPENED,
            r"could not reach lab over the ssh driver: .* \(ssh: no route to it\)",
        ),
    }
)
def of_no_environment(on: Side) -> None:
    """A flow that prints as it is imported, and whose own environment cannot be opened."""
    on.settings('[machines.ssh.lab]\nhost = "lab.example"\n')
    on.program("ssh", 'import sys\n\nsys.exit("ssh: no route to it")\n')
    client = on.start()
    where, one = str(on.project), flows(on)
    at = on.project / "works/__init__.py"
    at.write_text('print("imported")\n' + at.read_text())
    sub = attached(client, where)
    client.call(
        "epic.start", sub=sub, flow=one, task="hi", agents={"worker": AGENT},
        budget={"duration": 600}, flow_env="ssh@lab/x",
    )  # fmt: skip
    client.until(lambda told: told["type"] == "ended")
    rests(client, sub)


@case()
def of_no_folder(on: Side) -> None:
    """A workspace made for a frontend that names none."""
    client = on.start()
    said = client.call("epic.attach", scratch=True)
    client.until(lambda one: one["type"] == "live")
    client.call("epic.status", sub=said["sub"])
    client.call("epic.attach", scratch=True, workspace=str(on.project))
    client.call("epic.attach", scratch=False)
    client.call("hosts.list")
    client.call("workspaces.list")
    client.call("epic.quit", sub=said["sub"])
    client.until(lambda one: one["type"] == "gone")


@case()
def printing(on: Side) -> None:
    """A flow that prints as it is imported and as it runs, to both of what it may print to."""
    client = on.start()
    where, one = str(on.project), flows(on)
    at = on.project / "works/__init__.py"
    says = 'import sys\nprint("imported")\nprint("aside", file=sys.stderr)\n'
    body = at.read_text().replace(
        '    Path("going").touch()\n',
        '    Path("going").touch()\n    print("é\\nran")\n    print("no end", end="")\n',
    )
    at.write_text(says + body)
    sub = attached(client, where)
    client.call("flows.get", workspace=where, name=one)
    client.call(
        "epic.start", sub=sub, flow=one, task="it", agents={"worker": AGENT},
        budget={"duration": 600}, params={"how": "waits"},
    )  # fmt: skip
    holds(client, lambda told: told["type"] == "printed" and told["text"] == "ran")
    client.call("epic.stop", sub=sub)
    client.until(lambda told: told["type"] == "ended")
    rests(client, sub)
