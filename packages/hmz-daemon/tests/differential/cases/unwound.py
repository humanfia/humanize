"""How a flow unwinds whose host closes, or that is forced: what it does yet, and what not."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from . import case, puts
from .chat import AGENT, ended, standin, waits
from .epic import attached, rests

if TYPE_CHECKING:
    from sides import Session, Side

    from . import Meant

#: A flow that is ended between two turns, and writes down what it could do after that. Python
#: cancels a flow that is forced twice, the second time perhaps as it unwinds: this one goes on.
UNWINDS = '''
import asyncio
import contextlib
from pathlib import Path

from hmz.flows import (
    Agent,
    AgentCollection,
    EnvCollection,
    FilesEnvMixin,
    FlowParams,
    LocalEnv,
    flow,
)


class Agents(AgentCollection):
    worker: Agent


class Workspace(LocalEnv, FilesEnvMixin):
    pass


class Envs(EnvCollection):
    workspace: Workspace


class Params(FlowParams):
    another: bool = False


@flow(agents=Agents, envs=Envs, params=Params, resumable=True)
async def unwinds(task, *, agents, envs, params, ctx):
    """Goes on until it is ended."""
    session = await agents.worker.spawn()
    ctx.state["said"] = await agents.worker.run("first", session=session)
    left = []
    try:
        Path("going").touch()
        await asyncio.sleep(600)
    except BaseException as why:
        left.append(type(why).__name__)
        raise
    finally:
        Path("unwinding").touch()
        while not Path("go").exists():
            with contextlib.suppress(asyncio.CancelledError):
                await asyncio.sleep(0.05)
        try:
            again = await agents.worker.spawn() if params.another else session
            left.append(await agents.worker.run("more", session=again))
        except BaseException as why:
            left.append(f"{type(why).__name__}: {why}")
        ctx.state["session"] = session
        left.append((await envs.workspace.exec(["echo", "ran"])).stdout)
        ctx.state["left"] = left
        await envs.workspace.write("left", "\\n".join(left).encode())
'''

MANIFEST = """\
format = "0"
type = "flow"
id = "unwinds"
name = "unwinds"

[entries.unwinds]
function = "__init__:unwinds"
description = "Goes on until it is ended."
"""


#: Why Rust says of a flow that was forced what Python says of one that was stopped alone.
STOPPING = "REQ-DAEMON-028: an epic is stopping until it has ended, forced or not"
#: Why there is no turn of the conversation that Python lets a forced flow open.
NO_MORE = "REQ-DAEMON-028: whoever forces an epic wants no more spent, by any conversation of it"
_EPIC = r"/files/data/hmz/epics/<root>-project/<stamp 1>"
_TALK = r"projects/<root>-project/<uuid 1>\.jsonl/text"


def _is_another(said: dict[str, Any]) -> bool:
    return said.get("key") == "<agent 1>/2" or said.get("session") == "<uuid 2>"


def _without(said: Any) -> object:
    """What was heard or told of the first conversation alone, and of the epic after it."""
    left = [one for one in said if not _is_another(one)]
    before = max(
        (one.get("seq", 0) for one in left if one.get("type") != "ended"), default=0
    )
    return [
        one | {"seq": before + 1} if one.get("type") == "ended" else one for one in left
    ]


def _refused() -> dict[str, Meant]:
    """What there is of the turn of another conversation in Python, and is not in Rust."""
    why = "SessionError: <agent 1> was stopped"
    # Its session is the second told of, and the ids of the first one's turn come after.
    named = puts(*((f"<uuid {one + 1}>", f"<uuid {one}>") for one in (2, 3, 4)))
    opened = r'\{"(?:t":"session|event": "opened)"[^\n]*<uuid 2>[^\n]*\n'
    spent = puts((opened, ""), ('"output_tokens": 14', '"output_tokens": 7'))
    return {
        r"/calls/4/found/1": (NO_MORE, why),
        rf"{_EPIC}/epic\.jsonl/text": (NO_MORE, spent),
        rf"{_EPIC}/resume\.jsonl/text": (
            NO_MORE,
            puts((opened, ""), ("did: more", why)),
        ),
        rf"{_EPIC}/sessions/claude/(\.kept/<hex 4>/)?{_TALK}": (NO_MORE, named),
        rf"{_EPIC}/sessions/claude/projects/<root>-project/<uuid 2>\.jsonl": (
            NO_MORE,
            "<absent>",
        ),
        r"/heard/(heard|standin)\.log": (NO_MORE, _without),
        r"/told/0/records": (NO_MORE, _without),
        r"/told/0/stands/usage/usage/output_tokens": (NO_MORE, "7"),
    }


def going(on: Side, *, another: bool = False) -> tuple[Session, str]:
    """An epic whose flow waits, and has a last turn of the conversation it has or of `another`."""
    on.program("claude", standin())
    at = on.project / "unwinds"
    at.mkdir()
    (at / "__init__.py").write_text(UNWINDS)
    (at / "hmz.toml").write_text(MANIFEST)
    client = on.start()
    sub = attached(client, str(on.project))
    client.call(
        "epic.start", sub=sub, flow="./unwinds:unwinds", task="it", agents={"worker": AGENT},
        params={"another": another}, budget={"duration": 600},
    )  # fmt: skip
    waits(on, (on.project / "going").exists)
    # What it spent is told a while after.
    client.until(
        lambda one: one["type"] == "usage" and (one["usage"] or {}).get("output_tokens")
    )
    return client, sub


def unwinds(on: Side) -> None:
    """Lets the flow go on, once it is told to end and its agents are."""
    waits(on, (on.project / "unwinding").exists)
    (on.project / "go").touch()


def left(on: Side) -> None:
    on.says("left", (on.project / "left").read_text().splitlines())


@case(drives=True)
def as_its_host_closes(on: Side) -> None:
    client, _ = going(on)
    client.call("hosts.stop", workspace=str(on.project))
    client.until(lambda one: one["type"] == "gone")
    unwinds(on)
    waits(on, lambda: not client.call("hosts.list")["held"])
    left(on)


@case(drives=True, differs={r"/calls/4/result/state": (STOPPING, "stopping")})
def as_it_is_forced(on: Side) -> None:
    client, sub = going(on)
    client.call("epic.force", sub=sub)
    waits(on, (on.project / "unwinding").exists)
    client.call("epic.status", sub=sub)
    unwinds(on)
    client.until(ended)
    left(on)
    rests(client, sub)


@case(drives=True, differs=_refused())
def with_another_conversation(on: Side) -> None:
    """Python lets one that is opened after the force have a turn."""
    client, sub = going(on, another=True)
    client.call("epic.force", sub=sub)
    unwinds(on)
    client.until(ended)
    left(on)
    rests(client, sub)
