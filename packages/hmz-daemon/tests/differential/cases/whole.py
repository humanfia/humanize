"""What a flow has of an agent, through the engine, the driver of its harness and a CLI."""

from __future__ import annotations

import ast
import json
import os
import signal
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

from sides import PATIENCE, REPO

from . import case
from .chat import AGENT, standin
from .epic import attached, rests

if TYPE_CHECKING:
    from sides import Session, Side

    from . import Meant

MCODE_AGENT = "mcode/custom_provider:gateway/minimax-stand-in"

TALKS = '''
import asyncio
from pathlib import Path

import pydantic

from hmz.flows import Agent, AgentCollection, EnvCollection, FlowParams, LocalEnv, flow


class Agents(AgentCollection):
    worker: Agent


class Envs(EnvCollection):
    workspace: LocalEnv


class Params(FlowParams):
    does: str = "talks"


class Reviewed(pydantic.BaseModel):
    done: bool
    notes: str


async def tried(does):
    """What it comes to, or what it is refused with."""
    try:
        said = await does
    except Exception as why:
        return [type(why).__name__, str(why)]
    return said if isinstance(said, str) else said.model_dump()


async def talks(agent, *, fails):
    said = []

    async def turn(prompt, session, **more):
        said.append([prompt, await tried(agent.run(prompt, session=session, **more))])

    first, second = await agent.spawn(), await agent.spawn()
    await turn("one", first)
    await turn("a", second)
    await turn("two", first)
    await turn("silent", first)
    await turn("reviewed", second, output_schema=Reviewed)
    if fails:
        await turn("fail: no more", first)
    await turn("three", first)
    await turn("b", second)
    said.append([[one.usage.output_tokens] for one in (first, second)])
    return said


async def until(name):
    while not Path(name).exists():
        await asyncio.sleep(0.02)


async def goes_on(agent, *, gives_up):
    """A turn that does not land, and the next of its session once the script says so."""
    session = await agent.spawn()
    said = [await tried(agent.run("one", session=session))]
    holding = asyncio.create_task(tried(agent.run(HOLDS, session=session)))
    await until("held")
    if gives_up:
        holding.cancel()
        await asyncio.wait([holding])
    said.append("given up" if gives_up and holding.cancelled() else await holding)
    Path("over").touch()
    await until("go")
    said.append(await tried(agent.run("two", session=session)))
    said.append(await tried(agent.run("three", session=session)))
    return said


@flow(agents=Agents, envs=Envs, params=Params)
async def talk(task, *, agents, envs, params, ctx):
    """Has an agent take turns."""
    if params.does == "fails for good":
        session = await agents.worker.spawn()
        return await agents.worker.run("fail: no more", session=session)
    if params.does in ("talks", "fails"):
        return await talks(agents.worker, fails=params.does == "fails")
    return await goes_on(agents.worker, gives_up=params.does == "gives up")
'''

MANIFEST = """\
format = "0"
type = "flow"
id = "talk"
name = "talk"

[entries.talk]
function = "__init__:talk"
description = "Has an agent take turns."
"""


def constant(at: str, name: str) -> str:
    """A string of a module of the tests' own, which is not imported for it."""
    for one in ast.parse((REPO / at).read_text()).body:
        if isinstance(one, ast.Assign) and ast.unparse(one.targets[0]) == name:
            return ast.literal_eval(one.value)
    raise AssertionError(f"{at} has no {name}")


def mcode(on: Side) -> str:
    """The stand-in's source, which goes on with a turn for a minute where it is told to hold."""
    prelude = constant("tests/support/doubles_agents.py", "_PRELUDE")
    prelude = prelude.format(
        log=str(on.project / "mcode.log"), name="mcode", watched=[]
    )
    reads = "prompt = sys.stdin.read()\n"
    holds = "if prompt.startswith('run: '):\n    subprocess.run(json.loads(prompt[5:])[0])\n"
    body = constant("tests/support/daemon/agents_helpers.py", "MCODE")
    assert reads in body
    return prelude + body.replace(reads, reads + holds, 1)


def ready(on: Side, agent: str = AGENT) -> dict[str, Any]:
    """Puts the flow beside the project, and says what every run of it is given."""
    on.program("claude", standin())
    on.program("mcode", mcode(on))
    at = on.root / "flows/talk"
    at.mkdir(parents=True)
    # Once: a turn that was lost is taken again. Told to end, it goes on: its CLI would answer.
    holding = f"exec -a {on.root}/holding sleep 60"
    script = f"[ -e held ] || {{ trap '' TERM INT; touch held; {holding}; }}"
    holds = "run: " + json.dumps([["bash", "-c", script]])
    (at / "__init__.py").write_text(f"HOLDS = {holds!r}\n{TALKS}")
    (at / "hmz.toml").write_text(MANIFEST)
    return {
        "flow": f"{at}:talk", "task": "it", "agents": {"worker": agent},
        "budget": {"duration": 120},
    }  # fmt: skip


def running(on: Side) -> dict[int, str]:
    """What runs of a coding agent in this home: its CLIs, and what those started."""
    found = {}
    for one in Path("/proc").glob("[0-9]*/cmdline"):
        try:
            words = one.read_bytes().decode(errors="replace").split("\0")
        except OSError:
            continue
        for name in ("bin/claude", "bin/mcode", "holding"):
            if f"{on.root}/{name}" in words[:2]:
                found[int(one.parent.name)] = name
    return found


def of(on: Side, environ: Path) -> bool:
    """Whether a process was started in this home."""
    try:
        return f"HOME={on.home}".encode() in environ.read_bytes().split(b"\0")
    except OSError:
        return False


def left(on: Side) -> list[str]:
    """What is still running of a coding agent a few seconds on."""
    until = time.monotonic() + 5
    while (found := running(on)) and time.monotonic() < until:
        time.sleep(0.05)
    return sorted(found.values())


def there(on: Side, name: str) -> None:
    """Waits until the flow, or what it runs, has made a file."""
    until = time.monotonic() + 2 * PATIENCE
    while not (on.project / name).exists():
        assert time.monotonic() < until, f"{name} was never made"
        time.sleep(0.02)


def cli(on: Side) -> int:
    """The process of the CLI a turn is had with."""
    return max(pid for pid, name in running(on).items() if name.startswith("bin/"))


def words(pid: int | str) -> list[bytes]:
    return Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")


def driver(on: Side) -> int:
    """The process the driver of that CLI runs in: where it has none of its own, the CLI."""
    if on.side == "python":
        return cli(on)
    found = []
    for one in Path("/proc").glob("[0-9]*/environ"):
        if of(on, one) and b"hmz.drivers" in words(one.parent.name):
            above = one.with_name("stat").read_text().rpartition(")")[2].split()[1]
            # The daemon has one of its own, which takes no turn.
            if b"runner" in words(above):
                found.append(int(one.parent.name))
    (host,) = found
    return host


def ended(told: dict[str, Any]) -> bool:
    return told["type"] == "ended"


def over(on: Side, client: Session, sub: str) -> None:
    """Waits until the run has ended, for as long as it goes on."""
    while not ended(
        told := client.until(lambda one: one["type"] in ("ended", "sessions"))
    ):
        pass
    on.says("came to", told["result"])
    rests(client, sub)
    # Whether how these stand is told once more as a run ends is a matter of time.
    on.kept[:] = [
        one for one in on.kept
        if one.get("told", {}).get("type") not in ("calls", "sessions", "envs")
    ]  # fmt: skip


def lost(on: Side, agent: str, does: str, kills: Any = None) -> None:
    """A turn that is given up, or whose process is killed, and those after it."""
    given = ready(on, agent)
    client = on.start()
    sub = attached(client, str(on.project))
    client.call("epic.start", sub=sub, params={"does": does}, **given)
    there(on, "held")
    if kills is not None:
        os.kill(kills(on), signal.SIGKILL)
    there(on, "over")
    on.says("still running", left(on))
    (on.project / "go").touch()
    over(on, client, sub)


def talked(on: Side, does: str) -> None:
    given = ready(on)
    client = on.start()
    sub = attached(client, str(on.project))
    client.call("epic.start", sub=sub, params={"does": does}, **given)
    over(on, client, sub)


@case(drives=True)
def turns(on: Side) -> None:
    talked(on, "talks")


@case(drives=True)
def failing(on: Side) -> None:
    talked(on, "fails")


@case(drives=True)
def failed(on: Side) -> None:
    """One the flow does not get over, which the run ends by."""
    talked(on, "fails for good")


@case(drives=True)
def given_up(on: Side) -> None:
    lost(on, AGENT, "gives up")


def ends(on: Side, does: str) -> None:
    """The whole run ended in the middle of a turn."""
    given = ready(on)
    client: Session = on.start()
    sub = attached(client, str(on.project))
    client.call("epic.start", sub=sub, params={"does": "waits"}, **given)
    there(on, "held")
    client.call(does, sub=sub)
    over(on, client, sub)
    on.says("still running", left(on))


# What an interrupted turn is told as beside its end.
CHANCE = "whether a turn is told as being cut off before it is over is a matter of time"


@case(drives=True, unrecorded=CHANCE)
def stopped(on: Side) -> None:
    ends(on, "epic.stop")


@case(drives=True, unrecorded=CHANCE)
def forced(on: Side) -> None:
    ends(on, "epic.force")


@case(drives=True)
def cli_killed(on: Side) -> None:
    lost(on, AGENT, "waits", cli)


def apart(harness: str, session: str) -> dict[str, Meant]:
    """What is told where a driver of its own is killed: in Python it is the CLI that is."""
    return {
        r"/told/0/records/\d+/text": (
            (
                "REQ-HRNDRV-027: the harness is lost with its driver, and not killed; how long is "
                "waited is drawn, up to a second"
            ),
            (
                rf"{harness} lost the connection; reopening and resuming {session}; "
                r"trying again in [01]s \(1 of 1\)"
            ),
        )
    }


@case(drives=True, differs=apart("claude", "<uuid 1>"))
def driver_killed(on: Side) -> None:
    lost(on, AGENT, "waits", driver)


@case(drives=True)
def unforked_given_up(on: Side) -> None:
    lost(on, MCODE_AGENT, "gives up")


@case(drives=True)
def unforked_cli_killed(on: Side) -> None:
    lost(on, MCODE_AGENT, "waits", cli)


@case(drives=True, differs=apart("mcode", "mvs_stand_in"))
def unforked_driver_killed(on: Side) -> None:
    lost(on, MCODE_AGENT, "waits", driver)
