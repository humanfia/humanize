"""`backups.*` and `runs.backup`: epics backed up to a git repository, and brought back."""

from __future__ import annotations

import json
import shutil
import subprocess
import time
from typing import TYPE_CHECKING

from records import Record, began, journal
from sides import PATIENCE, Side

from . import case, why_ended
from .chat import AGENT, standin
from .epic import attached, rests
from .runs import DONE, KEPT, ONE, SPENT, TWO, by_the_other, made_by

if TYPE_CHECKING:
    from pathlib import Path


GIT = KEPT | made_by(
    r"/calls/\d+/found/<host>/<root>-project/<stamp \d+>/manifest\.json"
)
#: Where it stands of all that :func:`holds` finds in a repository.
HELD = r"/calls/\d+/found/files/<host>/[^/]+/<stamp \d+>/manifest\.json/said"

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


def went(epic: Path, many: int) -> None:
    """Waits for so many backups of an epic, or a chat, to have gone some way."""
    until = time.monotonic() + PATIENCE
    own = epic / ("chat.jsonl" if "chats" in epic.parts else "epic.jsonl")
    while own.read_text().count('"backed"') < many:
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
    went(epic.at, 1)
    # Nothing has changed but how it was backed up: no commit is made of that.
    client.call("runs.backup", name=ONE, to=["own", "own"])
    went(epic.at, 2)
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


@case(
    drives=True,
    differs=why_ended(
        2,
        "crashed: Traceback (most recent call last):\n  <frames>\n"
        '  File "<root>/project/works/__init__.py", line 27, in works\n'
        '    raise ValueError("no such thing")\nValueError: no such thing',
    ),
)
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
            agents={"worker": AGENT}, budget={"duration": 600}, params={"fails": fails},
        )  # fmt: skip
        client.until(lambda one: one["type"] == "ended")
        # Named by when it began: the last is the one that ended.
        record = max((on.data / "hmz/epics").glob("*/*/epic.jsonl"))
        until = time.monotonic() + PATIENCE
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


@case(drives=True)
def unreachable(on: Side) -> None:
    """Targets that are not there, and that are no repository."""
    on.settings(target("gone", on.root / "gone.git") + target("empty", on.project))
    epic = Record(on, ONE, began(on), DONE)
    client = on.start()
    for many, name in enumerate(("gone", "empty")):
        client.call("runs.backup", name=ONE, to=[name])
        went(epic.at, many + 1)
        client.call("backups.epics", target=name)
        client.call("backups.pull", target=name, key="a/b/c")
    client.call("runs.backup", name=ONE, to=["nobody"])
    client.call("backups.epics", target="nobody")
    client.call("backups.pull", target="nobody", key="a/b/c")
    client.call("runs.backup", name=ONE)
    client.call("runs.get", name=ONE)


@case()
def none_set(on: Side) -> None:
    epic = Record(on, ONE, began(on), DONE)
    client = on.start()
    client.call("runs.backup", name=ONE)
    client.call("backups.epics", target="own")
    client.call("backups.pull", target="own", key="a/b/c")
    assert epic.at.is_dir()


def holds(at: Path) -> dict[str, object]:
    """All a repository holds: what was committed, and each file with its mode."""
    found = {}
    for one in git(at, "ls-tree", "-r", "-z", "main").split("\0")[:-1]:
        mode, _, name = one.partition(" ")
        name = name.partition("\t")[2]
        text = git(at, "show", f"main:{name}")
        manifest = name.endswith("manifest.json")
        found[name] = {"mode": mode, "said": json.loads(text) if manifest else text}
    log = git(at, "log", "--format=%s|%an|%ae|%cn", "main").splitlines()
    return {"commits": log, "files": found}


def modes(epic: Path) -> dict[str, str]:
    """An epic's directory and all under it, each with its mode."""
    return {
        str(at.relative_to(epic)): oct(at.stat().st_mode & 0o777)
        for at in (epic, *sorted(epic.rglob("*")))
    }


def whole(on: Side) -> list[Record]:
    """An epic with a file of each kind an epic keeps, and a chat."""
    session = {
        "event": "opened", "at": "2026-01-02T00:00:01.000Z", "agent": "builder",
        "backend": "claude", "provider": "work", "session": "s1", "name": "builder-claude@work-s1",
        "where": "sessions/claude@work",
    }  # fmt: skip
    called = "epic.inner.1.jsonl"
    epic = Record(on, ONE, began(on, resumable=True, backup=["own"]), session)
    log = epic.holds(
        "sessions/claude@work/projects/p/s1.jsonl", b'{"a": 1}\r\n\xff\n{"b"'
    )
    log.chmod(0o755)
    epic.holds("sessions/claude@work/projects/p/s1/subagents/a \u00e9.jsonl", "{}\n")
    epic.holds("sessions/claude@work/projects/p/other.jsonl", "of no session\n")
    epic.holds("sessions/claude@work/.credentials.json", "never carried")
    epic.holds("resume.jsonl", journal(None, 1, {"a": "\u4e2d"}))
    epic.holds("profile.jsonl", json.dumps({"argv": ["x"]}) + "\n")
    epic.holds("flow-profile.jsonl", "")
    epic.holds("traces/t.trace.json", json.dumps({"traceEvents": []}))
    epic.holds("host.log", "never carried")
    epic.registers("out.txt", b"made")
    epic.says(
        {"event": "called", "at": "2026-01-02T00:00:02.000Z", "flow": "inner", "task": "t",
         "epic": called},
        {"event": "returned", "at": "2026-01-02T00:00:03.000Z", "epic": called, "how": "done"},
        SPENT, DONE,
    )  # fmt: skip
    epic.says(began(on, flow="inner"), DONE, record=called)
    opened = session | {"where": "sessions/claude", "provider": ""}
    chat = Record(on, TWO, began(on, kind="chat", flow=""), opened, chat=True)
    chat.holds("sessions/claude/projects/p/s1.jsonl", "{}\n")
    chat.says(DONE)
    return [epic, chat]


@case(
    drives=True,
    unrecorded="needs both daemons",
    differs={
        **KEPT,
        f"{HELD}/(python|machine)": (
            "each side begins with a daemon of its own, and both take turns",
            by_the_other,
        ),
    },
)
def shared(on: Side) -> None:
    """Each daemon goes on with the repository, the clone and the home the other left, and back."""
    own = repository(on, "own.git")
    on.settings(target("own", own))
    kept = whole(on)
    client = on.start()

    def backs_up(what: str) -> int:
        """Backs both up, and says what that left: how many commits it made."""
        had = made()
        for one in kept:
            many = (one.at / one.own).read_text().count('"backed"')
            if one.own == "chat.jsonl":
                client.call("chat.backup", chat=one.at.name, to=["own"])
            else:
                client.call("runs.backup", name=one.at.name, to=["own"])
            went(one.at, many + 1)
        on.says(what, holds(own))
        return made() - had

    def made() -> int:
        return int(git(own, "rev-list", "--count", "--all"))

    backs_up("first")
    for turn in ("other", "back"):
        client = on.swaps()
        client.call("backups.epics", target="own")
        # What has not changed is no commit, whichever daemon made the last.
        assert backs_up(f"{turn}: unchanged") == 0
        for one in kept:
            one.says(SPENT)
        assert backs_up(f"{turn}: changed") == len(kept)
        stored = client.call("backups.epics", target="own")["epics"]
        keys = {there["epic"]: there["key"] for there in stored}
        for one in kept:
            key = keys[one.at.name]
            client.call("backups.pull", target="own", key=key)
            shutil.rmtree(one.at)
            said = client.call("backups.pull", target="own", key=key)
            assert "error" not in said, said
            client.call("runs.get", name=one.at.name)
            client.call("chat.get", chat=one.at.name)
            on.says("modes", modes(one.at))
        backs_up(f"{turn}: brought in")


@case(drives=True, unrecorded="needs both daemons")
def together(on: Side) -> None:
    """Two daemons, one of each, back up to one repository, and nothing of either is lost.

    One of each at a time: a push that came second is made again, and only once.
    """
    own = repository(on, "own.git")
    names = [f"2026010{n}T000000.000Z-aaaaaa" for n in range(1, 7)]
    with Side("rust" if on.side == "python" else "python") as other:
        both = []
        for side in (on, other):
            side.settings(target("own", own))
            both.append((side, side.start()))
        for name in names:
            made = [Record(side, name, began(side), SPENT, DONE) for side, _ in both]
            for _, client in both:
                client.call("runs.backup", name=name, to=["own"])
            for one in made:
                went(one.at, 1)
                last = json.loads((one.at / one.own).read_text().splitlines()[-1])
                assert last["ok"], last
    kept = git(own, "ls-tree", "-r", "--name-only", "main").split()
    assert sum(one.endswith("/epic.jsonl") for one in kept) == 2 * len(names)
    assert int(git(own, "rev-list", "--count", "main")) == 2 * len(names)
    git(own, "fsck", "--strict")
