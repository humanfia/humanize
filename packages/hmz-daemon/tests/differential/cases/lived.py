"""A home that somebody used for a while under an earlier hmz, and what comes of it under this one.

Each of :data:`homes.VERSIONS` has one, as it was left when all of that hmz was killed: accounts,
machines, settings with what no hmz knows, flowverses and drivers, chats and epics, and what its
processes leave.
"""

from __future__ import annotations

import contextlib
import fcntl
import hashlib
import json
import re
import shutil
import stat
import time
from typing import TYPE_CHECKING, Any

from homes import ECHO, VERSIONS, lays, things
from sides import PATIENCE

from . import case
from .backups import went
from .chat import AGENT, codex, ended, listens, talker
from .epic import attached, rests
from .written import carries

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable
    from pathlib import Path

    from sides import Session, Side

#: What a home has that is none of hmz's, and is there because a case runs in it.
_OURS = ("bin", "tmp", "daemon.out", "claude/standin.log", "claude/heard.log")


def laid(on: Side, version: str) -> None:
    lays(on, version)
    on.program("claude", talker())
    on.program("codex", codex())
    on.program("echo-cli", ECHO)


#: What git copies into each repository it makes, out of a directory of its own: which files those
#: are, and their modes, is for whoever packed the git of this machine to say.
_TEMPLATES = re.compile(r"/\.git/(description|info/exclude|hooks(/.*)?)$")
#: What git makes of a commit, which is called by what the commit says, its time too.
_OBJECT = re.compile(r"\.git/objects/[0-9a-f]{2}(/|$)")


#: What each host of a home is called here, by the digest its files are called by.
_HOSTS: dict[Path, dict[str, str]] = {}


def hosts(on: Side) -> dict[str, str]:
    """What each host there is or was of a home is called here.

    Its files are called by a digest of its workspace and its slot, whose name is drawn, so that
    they are in another order in each home. Here they are in the one they were started in.
    """
    called = _HOSTS.setdefault(on.root, {})
    records = {}
    # By the lock too: a record that is put in its place anew meanwhile may not be listed.
    for lock in on.runtime.glob("hmz/hosts/*.json*"):
        digest = lock.name.partition(".")[0]
        with contextlib.suppress(FileNotFoundError):
            at = lock.with_name(f"{digest}.json")
            records[digest] = json.loads(at.read_text())
    for digest in sorted(records, key=lambda one: records[one]["started"]):
        called.setdefault(digest, f"{len(called):02}")
    return called


def locked(lock: Path) -> bool:
    """Whether a runner has its lock, which it has until it is gone."""
    with contextlib.suppress(FileNotFoundError), lock.open() as file:
        try:
            fcntl.flock(file, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
    return False


def written(at: Path) -> int | None:
    """When it was written last, or nothing where it was put in its place since it was found."""
    try:
        return at.stat().st_mtime_ns
    except FileNotFoundError:
        return None


def rested(on: Side, waiting: Iterable[str] = ()) -> None:
    """Waits for the runners to have written down that they ended, some time after their daemon.

    Those `waiting`, which were refused their run, wait for another, and are not waited for.
    """
    was, since = None, time.monotonic()
    until = since + PATIENCE
    while time.monotonic() < until:
        now = {str(at): written(at) for at in things(on.runtime / "hmz/hosts")}
        goes = any(
            locked(at)
            for at in on.runtime.glob("hmz/hosts/*.lock")
            if at.name.partition(".")[0] not in waiting
        )
        if now != was or goes:
            was, since = now, time.monotonic()
        elif time.monotonic() > since + 1.5:
            return
        time.sleep(0.05)


def stands(on: Side, under: str = "") -> dict[str, tuple[str, str]]:
    """What everything `under` a place of the home is: its mode, and a digest of what it holds."""
    there = [*things(on.root / under)]
    # After them, so that none is of a host that was not there yet.
    called = hosts(on)
    found = {}
    for at in there:
        name = str(at.relative_to(on.root))
        ours = name.startswith(_OURS) or at.is_relative_to(on.hosted)
        if ours or "__pycache__" in name:
            continue
        if at.parent == on.runtime / "hmz/hosts":
            # That of a file which is yet to be put in its place begins with a dot.
            digest, _, kind = at.name.removeprefix(".").partition(".")
            name = str(at.with_name(f"{called[digest]}.{kind}").relative_to(on.root))
        mode = stat.filemode(at.lstat().st_mode)
        if at.is_symlink():
            held = str(at.readlink())
        elif at.is_file():
            held = hashlib.sha256(at.read_bytes()).hexdigest()
        else:
            held = ""
        found[name] = (mode, held)
    return found


def refused(on: Side, before: Iterable[str]) -> dict[str, dict[str, tuple[str, str]]]:
    """What each host has that was refused its run, by its digest, of those not there `before`.

    Its runner waits a minute for somebody to reach it, and takes its record away as it goes.
    Whether it has by the time that a case is over is for how slow the machine is to say.
    """
    stood = stands(on, "run/hmz/hosts")
    return {
        digest: {
            name: said
            for name, said in stood.items()
            if name.startswith(f"run/hmz/hosts/{called}.")
        }
        for digest, called in hosts(on).items()
        if digest not in before
    }


def changed(
    on: Side,
    before: dict[str, tuple[str, str]],
    waiting: dict[str, dict[str, tuple[str, str]]] | None = None,
) -> None:
    """Says what is not as it was, those hosts being `waiting` still that were refused a run."""
    waiting = waiting or {}
    rested(on, waiting)
    now = {name: said for one in waiting.values() for name, said in one.items()}
    now |= stands(on)
    said: dict[str, str] = {}
    indexes: dict[str, str] = {}
    for name in sorted(before.keys() | now.keys()):
        was, is_ = before.get(name), now.get(name)
        if was is None and (_TEMPLATES.search(name) or _OBJECT.search(name)):
            continue
        is_index = name.endswith("/.git/index")
        into = indexes if is_index else said
        if was is None or is_ is None:
            into[name] = "gone" if is_ is None else f"new, {is_[0]}"
        elif was != is_:
            into[name] = "written" if was[0] == is_[0] else f"{was[0]} to {is_[0]}"
        elif is_index:
            # Said too, or what else is called by a digest would be told by another number.
            into[name] = "as it was"
    on.says("not as it was", said)
    on.says("not as it was of the indexes of clones", indexes)


def settles(client: Session) -> None:
    """Waits for a daemon to have done what it does as it starts."""
    del client
    time.sleep(3)


def names(on: Side, kind: str) -> list[tuple[str, str]]:
    """Every epic or chat there is: its workspace and its name."""
    found = []
    for at in sorted(on.data.glob(f"hmz/{kind}/*/*/*.jsonl")):
        if at.name in {"epic.jsonl", "chat.jsonl"}:
            first = json.loads(at.read_text().partition("\n")[0])
            found.append((first["workspace"], at.parent.name))
    return sorted(found, key=lambda one: one[1])


def read(on: Side) -> None:
    """Everything there is to read of it."""
    before = stands(on)
    client = on.start()
    settles(client)
    where = str(on.project)
    asks: list[tuple[str, dict[str, Any]]] = [
        ("secrets.list", {}),
        ("hosts.list", {}),
        ("hosts.running", {}),
        ("hosts.status", {"workspace": where}),
        ("workspaces.list", {}),
        ("workspaces.list", {"here": where}),
        ("settings.get", {}),
        ("settings.get", {"workspace": where}),
        ("settings.get", {"workspace": where, "flow": "@local/works:carries"}),
        ("accounts.list", {}),
        ("nous.list", {}),
        ("machines.list", {}),
        ("machines.drivers", {}),
        ("notices.list", {}),
        ("harnesses.skills", {}),
        ("harnessdrivers.list", {}),
        ("harnessdrivers.get", {"id": "echo-cli"}),
        ("envdrivers.list", {}),
        ("envdrivers.get", {"id": "skybox"}),
        ("flowverses.list", {"workspace": where}),
        ("flowverses.get", {"name": "theirs"}),
        ("flowverses.get", {"name": "more"}),
        ("flows.list", {"workspace": where}),
        ("flows.get", {"workspace": where, "name": "@theirs/inner:one"}),
        ("flows.get", {"workspace": where, "name": "@more/other"}),
        ("flows.get", {"workspace": where, "name": "@user/mine"}),
        ("flows.backends", {"workspace": where}),
        ("aichan.list", {}),
        ("runs.list", {}),
        ("runs.list", {"workspace": where}),
        ("runs.list", {"status": "stopped"}),
        ("backups.epics", {"target": "own"}),
        ("chat.list", {}),
        ("chat.list", {"workspace": where}),
        ("chat.list", {"workspace": where, "archived": True}),
        ("chat.harness.list", {"workspace": where}),
    ]
    for method, params in asks:
        client.call(method, **params)
    killed = named(on, "epic", "killed midway")
    for _, name in names(on, "epics"):
        for method in ("runs.get", "runs.artifacts", "runs.trace", "runs.timeline"):
            client.call(method, name=name)
            if (method, name) == ("runs.timeline", killed):
                ages(on.kept[-1]["result"])
    for workspace, name in names(on, "chats"):
        client.call("chat.get", chat=name, trace=True)
        client.call("btw.list", workspace=workspace, chat=name)
    on.stop()
    changed(on, before)


def ages(said: Any) -> None:
    """Has the trace of an epic that was killed not say how long it took.

    That is until a daemon found it dead: another time each time it is asked here.
    """
    took = said["processes"][0]["end"]

    def settled(one: Any) -> Any:
        if isinstance(one, dict):
            return {key: settled(held) for key, held in one.items()}
        if isinstance(one, list):
            return [settled(held) for held in one]
        return "until it was found" if one == took else one

    said.update(settled(said))


def named(on: Side, kind: str, task: str) -> str:
    """The epic or chat that began with a task."""
    return recorded(on, kind, task).name


def recorded(on: Side, kind: str, task: str) -> Path:
    for at in sorted(on.data.glob(f"hmz/{kind}s/*/*/{kind}.jsonl")):
        if json.loads(at.read_text().partition("\n")[0])["task"] == task:
            return at.parent
    raise AssertionError(f"no {kind} began with {task}")


def talks(on: Side) -> None:
    """Its chats carried on, whose agents say what they were told, renamed, put away and deleted."""
    before = stands(on)
    client = on.start()
    settles(client)
    where = str(on.project)
    waiting: dict[str, dict[str, tuple[str, str]]] = {}
    for task, agent in (
        ("somebody else's", "echo-cli/echo-small"),
        ("one", AGENT),
        ("in a worktree", AGENT),
        ("in a worktree that is lost", AGENT),
        ("another agent", "codex@own/gpt-5"),
        ("still open", AGENT),
    ):
        epic = recorded(on, "chat", task)
        had = backed(epic)
        given = {"workspace": where, "agent": agent, "task": f"on with: {task}"}
        there = [*hosts(on)]
        said = client.call("chat.start", **given, resume=epic.name)
        if "error" in said:
            waiting |= refused(on, there)
            drops(on)
            continue
        at = {"workspace": where, "slot": said["slot"]}
        client.call("epic.attach", **at)
        if listens(client.until(lambda one: listens(one) or ended(one))):
            client.call("chat.say", **at, text="")
            client.until(ended)
        # It goes up to the target of the home, once more than when it was left.
        went(epic, had + 1)
    first, away = named(on, "chat", "one"), named(on, "chat", "put away")
    client.call("chat.rename", chat=first, title="Another title")
    client.call("chat.unarchive", chat=away)
    client.call("chat.fork", chat=first)
    client.call("chat.agent", chat=first, agent="codex@own/gpt-5")
    theirs = named(on, "chat", "somebody else's")
    client.call("chat.agent", chat=theirs, agent="echo-cli/echo-large")
    had = backed(recorded(on, "chat", "one"))
    client.call("chat.backup", chat=first)
    went(recorded(on, "chat", "one"), had + 1)
    client.call("chat.delete", chat=named(on, "chat", "in one"))
    client.call("chat.archive", chat=first)
    client.call("chat.list", workspace=where)
    client.call("chat.list", workspace=where, archived=True)
    for one in client.call("aichan.list")["conversations"]:
        client.call("aichan.rename", id=one["id"], title="What she said")
        client.call("aichan.forget", id=one["id"])
    client.call("aichan.list")
    on.stop()
    changed(on, before, waiting)


def backed(epic: Path) -> int:
    (record,) = [one for one in epic.glob("*.jsonl") if one.stem in {"chat", "epic"}]
    return record.read_text().count('"backed"')


def lasts(client: Session) -> None:
    """Has a run go on for long enough to be told of what is looked at each second."""
    del client
    time.sleep(2.5)


def drops(on: Side) -> None:
    """Takes away the driver that does not load, for what follows to be had with the others."""
    at = on.data / "hmz/harnessdrivers/echo-cli"
    if at.exists() and "hmz.model" in (at / "echo_cli_driver.py").read_text():
        shutil.rmtree(at)


def runs(on: Side) -> None:
    """The epic that was stopped picked up, another run, and one carried away and brought in."""
    before = stands(on)
    drops(on)
    client = on.start()
    settles(client)
    where = str(on.project)
    sub = attached(client, where)
    good: dict[str, Any] = {
        "flow": "@local/works:carries", "agents": {"worker": AGENT}, "budget": {"cost": 5},
    }  # fmt: skip
    again = {"sub": sub, "task": "on with it", "resume": True}
    if "error" in client.call("epic.start", **again, **good):
        # The first hmz wrote down no cost of what it stopped.
        client.call("epic.start", **again, **{**good, "budget": {"duration": 600}})
    lasts(client)
    (on.project / "go").touch()
    client.until(ended)
    rests(client, sub)
    (on.project / "go").unlink()
    client.call("epic.start", sub=sub, task="a new one", **good)
    lasts(client)
    (on.project / "go").touch()
    client.until(ended)
    rests(client, sub)
    for task in ("returns", "killed midway"):
        carries(on, client, named(on, "epic", task))
    had = backed(recorded(on, "epic", "raises"))
    client.call("runs.backup", name=named(on, "epic", "raises"))
    went(recorded(on, "epic", "raises"), had + 1)
    stored = client.call("backups.epics", target="own")
    here = next(one["key"] for one in stored["epics"] if one["here"])
    client.call("backups.pull", target="own", key=here)
    client.call("runs.list", workspace=where)
    on.stop()
    changed(on, before)


def of(version: str, does: Callable[[Side], None]) -> Callable[[Side], None]:
    def one(on: Side) -> None:
        laid(on, version)
        does(on)

    one.__doc__ = does.__doc__
    one.__module__ = __name__
    one.__name__ = f"{does.__name__}_{version.replace('.', '_')}"
    return one


for _version in VERSIONS:
    for _does in (read, talks, runs):
        case(drives=True)(of(_version, _does))
