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

from . import case, puts
from .backups import went
from .chat import AGENT, codex, ended, listens, talker
from .drivers import NAMED, OWN
from .epic import attached, rests
from .flows import ADDING
from .flowverses import commit, put
from .written import MADE, carries

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable
    from pathlib import Path

    from sides import Session, Side

#: What a home has that is none of hmz's, and is there because a case runs in it.
_OURS = ("bin", "tmp", "daemon.out", "claude/standin.log", "claude/heard.log")

#: What a home with drivers of somebody else's differs in as it is read.
KINDS = {
    r"/calls/\d+/result/envs": (
        "a driver somebody installed is an env kind too: an environment can be put on it",
        r'\["local", "ssh", "docker", "swarm", "apple-container", "slurm", "skybox"\]',
    )
}
#: What is said of a driver that will not load any more.
UNLOADED = {
    r"/calls/\d+/result/((harness_drivers/\d+|touched)/)?error": (
        "why a driver does not load is said by its process, which has no exception's name first",
        puts((r"^ValueError: ", "the harness driver echo-cli cannot be loaded: ")),
    ),
}
#: And of a chat with it, begun or carried on. Whoever asks for one is refused by the same code,
#: 400, which is compared, and in other words: Python says "unknown CLI 'echo-cli'" of a driver
#: that is installed, and Rust why it does not load.
MISSING = {
    r"/calls/\d+/error/message": (
        "an agent whose driver does not load is refused with why it does not",
        r"echo-cli/echo-small: the harness driver echo-cli cannot be loaded: .* 'hmz\.model'",
    ),
    r"/calls/\d+/found/run/hmz/hosts/\d+\.json(\.lock)?": (
        "the runner of the chat finds that, and waits a minute for another, as after any refusal",
        "new, -rw-------",
    ),
}
#: What of a package is the user's alone, where a URL may be kept that says how it signs in.
PRIVATE = {
    r"/calls/\d+/found/(data/hmz/flowverses/theirs/(clones|installed)|run/hmz/pinned/<hex \d+>)"
    r"/[^/]+": (
        "a clone, a checkout and what is installed of one are their user's alone",
        r"(new, |drwxr-xr-x to )drwx------",
    )
}

#: The index of a clone, which git writes anew where it is asked what was changed there.
_INDEX = "data/hmz/flowverses/(more|theirs)/clones/<hex \\d+>/\\.git/index"
_UNWRITTEN = "nothing is written in a clone that is only asked of"
#: The log of a run that an earlier hmz left going, which says that its runner died.
_LOG = r"data/hmz/(chats|epics)/<root>-project/<stamp \d+>/host\.log"
_OWNED = "what a run says as it goes is its user's alone, whoever writes it down"
#: What is told of both by the files that a daemon left, and by what is not as it was before.
UNWRITTEN = {f"/files/{_INDEX}": (_UNWRITTEN, "<absent>")}
UNCHANGED = {rf"/calls/\d+/found/{_INDEX}": (_UNWRITTEN, "as it was")}
#: What of a daemon is written down once something came of a run.
NOTICED = {
    r"/calls/\d+/found/state/hmz/notices\.last": (
        "the number of the last notice is kept, so that no daemon gives it to another",
        "new, -rw-------",
    )
}
#: What a runner that ended before it had a run to go on with wrote of that.
LOGGED = {
    r"/calls/\d+/found/run/hmz/daemon\.log": (
        "hmz-daemon(1): what a runner wrote ahead of its run is in daemon.log",
        "written",
    )
}
#: What the controller leaves that started a worker of a flow here: the node of this machine, which
#: stays for whoever asks next.
_NODE = "coganchor(1): the node on this machine starts the workers of flows here"
_NODES = {
    r"/calls/\d+/found/run/hmz/flow\.(json|json\.lock|log)": (_NODE, "new, -rw-------"),
    r"/calls/\d+/found/run/hmz/flow\.sock": (_NODE, "new, srw-------"),
}
#: What a chat leaves beside the files of an earlier hmz, whose shared cog had another name.
_COG = "coganchor(1): the node that runs agents is `harness`; the files of an earlier one are left"
TALKED = {
    r"/calls/\d+/found/run/hmz/cog\.(json|sock)": (_COG, "<absent>"),
    r"/calls/\d+/found/run/hmz/harness\.(json|json\.lock|log)": (
        _COG,
        "new, -rw-------",
    ),
    r"/calls/\d+/found/run/hmz/harness\.sock": (_COG, "new, srw-------"),
}
#: What a runner leaves beside: what it started, which whoever finds it gone waits for.
STARTED = _NODES | {
    r"/calls/\d+/found/run/hmz/hosts/\d+\.json\.lock": (
        "REQ-DAEMON-026: what a runner started is written down beside its lock",
        "written",
    ),
}
#: What a daemon leaves that asked what a flow declares, for which it had no controller before.
_ASKED = "whoever asks what a flow declares has the controller start its worker"
ASKED = _NODES | {
    r"/calls/\d+/found/run/hmz/coganchor\.json": (_ASKED, "written"),
    r"/calls/\d+/found/run/hmz/coganchor\.sock": (
        _ASKED,
        "srwxr-xr-x to srw-------",
    ),
}
#: The same of a home that has none yet.
IDENTIFIED = {r"/calls/\d+/found/state/hmz/machine-id": (_NODE, "new, -rw-------")}
#: What an earlier hmz installed out of a flowverse, once that is fetched again as a daemon starts.
CLOSED = {
    r"/calls/\d+/found/data/hmz/flowverses/(more|theirs)/installed/[^/]+": (
        "what is installed out of a flowverse is its user's alone, whoever installed it",
        "drwxr-xr-x to drwx------",
    )
}
OWNED = {f"/files/{_LOG}/mode": (_OWNED, "0o600")}
MADE_OWNED = {rf"/calls/\d+/found/{_LOG}": (_OWNED, "new, -rw-------")}


#: What the driver of somebody else's in the home of a version imports of what is no more, and where
#: that is now. The homes of the earlier ones are as they were: what becomes of a driver that loads
#: no more is seen there.
_MENDED = {
    "3c92922b0": (
        "from hmz.coganchor.types import Model",
        "from hmz.harnessdrivers.engine import Model",
    ),
}


def laid(on: Side, version: str) -> None:
    lays(on, version)
    if version in _MENDED and on.side == "rust":
        was, now = _MENDED[version]
        # The one installed, and what it was installed from.
        for at in (on.data / "hmz/harnessdrivers", on.root / "srv"):
            driver = at / "echo-cli/echo_cli_driver.py"
            text = driver.read_text()
            assert was in text
            driver.write_text(text.replace(was, now))
            on.had[driver] = driver.read_bytes()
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
            # Said by both, or what else is called by a digest would be told by another number.
            into[name] = "as it was"
    on.says("not as it was", said)
    on.says("not as it was of the indexes of clones", indexes)


def settles(client: Session) -> None:
    """Waits for a daemon to have done what it does as it starts."""
    del client
    time.sleep(3)


def idles(on: Side) -> None:
    """The daemon starts, is asked nothing, and ends."""
    before = stands(on)
    settles(on.start())
    on.stop()
    changed(on, before)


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


def keeps(on: Side) -> None:
    """Accounts, nous, machines, settings, workspaces and secrets, each made, changed, removed."""
    before = stands(on)
    client = on.start()
    where = str(on.project)
    env = {"way": "env", "answers": {"ANTHROPIC_API_KEY": "sk-of-nobody-new"}}
    for method, params in (
        ("accounts.create", {"cli": "claude", "name": "new", **env}),
        (
            "accounts.correct",
            {"cli": "claude", "name": "work", "answers": env["answers"]},
        ),
        ("accounts.copy", {"cli": "claude", "name": "new", "into": "opencode"}),
        ("accounts.remove", {"cli": "codex", "name": "own"}),
        ("accounts.list", {}),
        ("nous.set", {"name": "smart", "tries": 3}),
        (
            "nous.set",
            {"name": "new", "graph": ["claude@new/claude-haiku-4-5"], "tries": 1},
        ),
        ("nous.rename", {"name": "cheap", "to": "cheaper"}),
        ("nous.list", {}),
        (
            "machines.set",
            {"driver": "ssh", "name": "gpu", "config": {"host": "g.example"}},
        ),
        (
            "machines.set",
            {"driver": "ssh", "name": "new", "config": {"host": "n.example"}},
        ),
        ("machines.remove", {"driver": "docker", "name": "box"}),
        ("machines.check", {"driver": "skybox", "name": "sky"}),
        ("machines.remove", {"driver": "ssh", "name": "lab"}),
        ("machines.list", {}),
        ("settings.set", {"details": False, "look": {"appearance": "light"}}),
        (
            "settings.set",
            {"notifications": {"kinds": {"done": False}}, "every_epic": True},
        ),
        ("settings.set", {"workspace": where, "chat": "claude@new/claude-haiku-4-5"}),
        ("settings.get", {"workspace": where}),
        ("settings.forget", {"workspace": str(on.root / "one")}),
        ("workspaces.add", {"workspace": str(on.root / "two")}),
        ("workspaces.forget", {"workspace": str(on.root / "gone")}),
        ("workspaces.list", {}),
        ("secrets.generate", {"name": "new"}),
        ("secrets.rotate", {"name": "phone"}),
        ("secrets.revoke", {"name": "laptop"}),
        ("secrets.list", {}),
    ):
        client.call(method, **params)
    on.stop()
    changed(on, before)


def brings(on: Side) -> None:
    """Flowverses fetched, a flow installed again and one taken away, drivers brought."""
    before = stands(on)
    client = on.start()
    settles(client)
    where = {"workspace": str(on.project)}
    theirs = on.root / "srv/theirs"
    put(theirs / "flows/inner/new.md", "new\n")
    commit(theirs, "v1.1.0")
    client.call("flowverses.fetch", name="theirs")
    client.call("flowverses.get", name="theirs")
    client.call("flowverses.install", flow="@theirs/inner")
    client.call("flowverses.install", flow="@theirs/other")
    client.call("flowverses.fetch", name="more")
    client.call("flowverses.install", flow="@more/other")
    client.call("flowverses.uninstall", flow="@more/other")
    client.call("flowverses.remove", name="more")
    client.call("flowverses.list", **where)
    client.call("flows.list", **where)
    client.call("flows.setup", **where, flow="@theirs/inner:one")
    client.call("envdrivers.install", source=str(on.root / "srv/skybox"))
    client.call("harnessdrivers.install", source=str(on.root / "srv/echo-cli"))
    client.call("envdrivers.remove", id="skybox")
    client.call("harnessdrivers.remove", id="echo-cli")
    client.call("machines.list")
    on.stop()
    changed(on, before)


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
    """Has a run go on for long enough that both sides say of it what they look at each second."""
    del client
    time.sleep(2.5)


def drops(on: Side) -> None:
    """Takes away a driver that does not load, which Python tells whoever follows a run of."""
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
    # Its guide's driver imports `hmz.model`, which is no more; that of the last is `_MENDED`.
    _unloaded, _missing = UNLOADED, MISSING
    _started, _asked = STARTED | IDENTIFIED, ASKED | IDENTIFIED
    if _version == "3c92922b0":
        _unloaded = _missing = {}
        _started, _asked = STARTED, ASKED
    # Whoever held a run of 0.4.5 wrote its log beside the record of it already.
    _files, _found = OWNED, OWNED | MADE_OWNED
    if _version == "0.4.5":
        _files = _found = {}
    _left = _found | UNWRITTEN | UNCHANGED | CLOSED
    case(drives=True, differs=_left)(of(_version, idles))
    _read = _left | OWN | NAMED | ADDING | KINDS | _asked | _unloaded
    case(drives=True, differs=_read)(of(_version, read))
    case(drives=True, differs=_left)(of(_version, keeps))
    case(drives=True, differs=_found | OWN | PRIVATE | _asked | _unloaded)(
        of(_version, brings)
    )
    _over = _files | _left | NOTICED
    case(drives=True, differs=_over | LOGGED | TALKED | _missing)(of(_version, talks))
    case(drives=True, differs=_over | MADE | _started)(of(_version, runs))
