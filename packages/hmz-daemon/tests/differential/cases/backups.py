"""`backups.*` and `runs.backup`: epics backed up to a git repository, and brought back."""

from __future__ import annotations

import json
import shutil
import subprocess
import time
from typing import TYPE_CHECKING

from records import Record, began

from . import case
from .chat import AGENT, standin
from .epic import attached, rests
from .runs import DONE, KEPT, ONE, SPENT, TWO, made_by

if TYPE_CHECKING:
    from pathlib import Path

    from sides import Side

GIT = KEPT | made_by(
    r"/calls/\d+/found/<host>/<root>-project/<stamp \d+>/manifest\.json"
)

#: A flow that takes a turn in a session, closes it, and ends as it is told to.
WORKS = """
import asyncio

from hmz.flows import Agent, AgentCollection, EnvCollection, FlowParams, LocalEnv, flow


class Agents(AgentCollection):
    worker: Agent


class Envs(EnvCollection):
    workspace: LocalEnv


class Params(FlowParams):
    fails: bool = False


@flow(agents=Agents, envs=Envs, params=Params)
async def works(task, *, agents, envs, params, ctx):
    session = await agents.worker.spawn()
    await agents.worker.run(task, session=session)
    # It closes as it is let go of, and is given the time to while the epic goes on.
    del session
    await asyncio.sleep(1)
    if params.fails:
        raise ValueError("no such thing")
"""

MANIFEST = """\
format = "0"
type = "flow"
id = "works"
name = "works"

[entries.works]
function = "__init__:works"
"""


def git(at: Path, *said: str) -> str:
    return subprocess.run(
        ["git", "-C", str(at), *said], check=True, capture_output=True, text=True
    ).stdout


def repository(on: Side, name: str) -> Path:
    at = on.root / name
    at.mkdir()
    git(at, "init", "-q", "--bare", "--initial-branch=main")
    return at


def target(name: str, url: Path | str, more: str = "") -> str:
    return f'[[backup.targets]]\nname = "{name}"\nurl = "{url}"\n{more}'


def went(epic: Record, many: int) -> None:
    """Waits for so many backups of an epic to have gone some way."""
    until = time.monotonic() + 30
    while (epic.at / epic.own).read_text().count('"backed"') < many:
        assert time.monotonic() < until
        time.sleep(0.05)


@case(drives=True, differs=GIT)
def kept(on: Side) -> None:
    own = repository(on, "own.git")
    on.settings(
        target("own", own)
        + target("gone", on.root / "gone.git")
        + target("own", "/other")
    )
    epic = Record(
        on, ONE, began(on, task="at https://me:pass@host/x", backup=["own"]), SPENT
    )
    epic.registers("out.txt", b"made")
    epic.says(DONE)
    chat = Record(on, TWO, began(on, kind="chat", flow=""), DONE, chat=True)
    client = on.start()
    client.call("runs.backup", name=ONE)
    went(epic, 1)
    # Nothing has changed but how it was backed up: no commit is made of that.
    client.call("runs.backup", name=ONE, to=["own", "own"])
    went(epic, 2)
    client.call("runs.backup", name=ONE, to=[])
    client.call("runs.backup", name=ONE, to=["no", "own", "none"])
    client.call("runs.backup", name=ONE, to=[1])
    client.call("runs.backup", name=TWO)
    client.call("runs.backup", name="none")
    on.says("commits", git(own, "log", "--format=%s %an", "main").splitlines())
    names = git(own, "ls-tree", "-r", "--name-only", "main").splitlines()
    files = {one: git(own, "show", f"main:{one}") for one in names}
    on.says(
        "files",
        {name: json.loads(said) if name.endswith("manifest.json") else said
         for name, said in files.items()},
    )  # fmt: skip
    client.call("backups.epics", target="own")
    client.call("backups.epics", target="no")
    key = names[0].rsplit("/", 1)[0]
    client.call("backups.pull", target="own", key=key)
    shutil.rmtree(epic.at)
    client.call("backups.epics", target="own")
    for bad in ("a/b", "a/b/c/d", "a//c", "a/../c", "a/.b/c", "a/b/c", f"{key}x"):
        client.call("backups.pull", target="own", key=bad)
    client.call("backups.pull", target="own", key=key)
    client.call("runs.get", name=ONE)
    assert chat.at.is_dir()


def backed(record: Path) -> list[list[object]]:
    """How each backup an epic says it had went, in no order: its targets race."""
    said = map(json.loads, record.read_text().splitlines())
    named = ("to", "why", "ok", "error")
    return sorted([one[n] for n in named] for one in said if one["event"] == "backed")


@case(drives=True)
def as_it_runs(on: Side) -> None:
    """An epic goes to each target as its policies say, whether it is done or fails."""
    on.program("claude", standin())
    named = {"each": "session", "last": "end"}
    held = {name: repository(on, f"{name}.git") for name in named}
    on.settings(
        "".join(
            target(name, held[name], f'policies = ["{why}"]\n')
            for name, why in named.items()
        )
    )
    at = on.project / "works"
    at.mkdir()
    (at / "__init__.py").write_text(WORKS)
    (at / "hmz.toml").write_text(MANIFEST)
    client = on.start()
    sub = attached(client, str(on.project))
    for fails in (False, True):
        client.call(
            "epic.start", sub=sub, flow="./works:works", task="hi", backup=[*named],
            agents={"worker": AGENT}, budget={"duration": 60}, params={"fails": fails},
        )  # fmt: skip
        client.until(lambda one: one["type"] == "ended")
        # Named by when it began: the last is the one that ended.
        record = max((on.data / "hmz/epics").glob("*/*/epic.jsonl"))
        until = time.monotonic() + 30
        while len(went := backed(record)) < len(named):
            assert time.monotonic() < until, went
            time.sleep(0.05)
        on.says("backed", went)
        rests(client, sub)
    for name, at in held.items():
        on.says(name, git(at, "log", "--format=%s %an", "main").splitlines())
    # Whether the calls are told of once more as a run ends is a matter of time.
    on.kept[:] = [one for one in on.kept if one.get("told", {}).get("type") != "calls"]
    on.stop()
    for record in (on.data / "hmz/epics").glob("*/*/epic.jsonl"):
        last(record)


def last(record: Path) -> None:
    """Puts how each backup went after all else: when one is over is a matter of time."""
    said = record.read_text().splitlines(keepends=True)
    backed = [one for one in said if json.loads(one)["event"] == "backed"]
    backed.sort(key=lambda one: json.loads(one)["to"])
    record.write_text("".join([one for one in said if one not in backed] + backed))


@case()
def none_set(on: Side) -> None:
    epic = Record(on, ONE, began(on), DONE)
    client = on.start()
    client.call("runs.backup", name=ONE)
    client.call("backups.epics", target="own")
    client.call("backups.pull", target="own", key="a/b/c")
    assert epic.at.is_dir()
