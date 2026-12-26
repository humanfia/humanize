"""Epics and chats a home already has: what the Python daemon wrote, whole and damaged.

The files other goldens hold are laid out in a home of their own, so that what is read here is
what the Python daemon wrote as it ran, on a machine that has no Python daemon too. They are
settled, and are given names, times and numbers again. Recording the case a golden is of records
what reads it here too.
"""

from __future__ import annotations

import concurrent.futures
import fcntl
import json
import os
import re
import shutil
import socket
from pathlib import Path
from typing import TYPE_CHECKING, Any

from records import Record, began, journal
from sides import Side

from . import case
from .chat import AGENT, listens, standin
from .epic import attached, flows, going, rests
from .runs import BUNDLED, DONE, KEPT, ONE, SPENT, THREE, TWO, fetched, held, made_by

if TYPE_CHECKING:
    from collections.abc import Callable

    from sides import Session

GOLDEN = Path(__file__).parent.parent / "golden"

#: The cases whose records are read again, each of them written by a run and not by hand.
RAN = (
    "backups-as-it-runs", "btw-beside-a-chat", "chat-adopted", "chat-two-turns", "env-of-a-chat",
    "epic-ends", "epic-picked-up", "epic-remembered", "epic-stopped-once-named",
    "runners-taken-over", "worked-derives", "worked-gives-up",
)  # fmt: skip
#: Those of them that keep chats alone.
CHATS = (
    "btw-beside-a-chat", "chat-adopted", "chat-two-turns", "env-of-a-chat", "runners-taken-over",
)  # fmt: skip

#: A bundle says who made it, which is no Python, wherever it is told.
TOLD = made_by(r"/calls/\d+/result/manifest")
MADE = BUNDLED | KEPT | TOLD

_SETTLED = re.compile(r"<([a-z]+)(?: (\d+))?>")


class _Lays:
    """Gives what is settled a name, a time or a number again, the same one each time."""

    def __init__(self, on: Side) -> None:
        self._root = str(on.root)
        self._times = 0

    def text(self, said: str) -> str:
        # A workspace's name on disk, and the workspace.
        flat = re.sub(r"[^a-zA-Z0-9]", "-", self._root)
        said = said.replace("<root>-", f"{flat}-").replace("<root>", self._root)
        # A process that went, whose number is no other's.
        said = said.replace('"pid": <int>', '"pid": 999999999')
        return _SETTLED.sub(self._one, said)

    def _one(self, said: re.Match[str]) -> str:
        n = int(said[2] or 0)
        match said[1]:
            case "stamp":
                return f"20260101T0000{n:02}.000Z-aaaaaa"
            case "time":
                self._times += 1
                minutes, seconds = divmod(self._times, 60)
                return f"2026-01-02T00:{minutes:02}:{seconds:02}.000Z"
            case "uuid":
                return f"00000000-0000-4000-8000-{n:012}"
            case "agent":
                return f"Otter{n}"
            case "attempt":
                return f"attempt-{n:04}"
            case "hex" | "top":
                return f"{n:064x}"
            case "host":
                return socket.gethostname()
            case "int":
                return "1"
            case "float":
                return "1.5"
        raise AssertionError(f"nothing is known to be given for {said[0]}")


def lays(on: Side, golden: str) -> list[Path]:
    """Lays out the epics and chats a golden holds: the directory of each."""
    files = json.loads((GOLDEN / f"{golden}.json").read_text())["files"]
    given = _Lays(on)
    found: dict[Path, None] = {}
    records = []
    for name in sorted(files):
        said = files[name]
        if not re.match(r"data/hmz/(epics|chats)/", name) or "text" not in said:
            continue
        at = on.root / given.text(name)
        at.parent.mkdir(parents=True, exist_ok=True)
        at.write_text(given.text(said["text"]))
        at.chmod(int(said["mode"], 8))
        if at.name in ("epic.jsonl", "chat.jsonl"):
            found[at.parent] = None
            records.append(at)
    for at in records:
        locks(at)
    return list(found)


def locks(at: Path) -> None:
    """Has a record say which file its lock is, by its inode alone: no handle is said."""
    lock = at.with_name(".held")
    if not lock.exists():
        return
    first, _, rest = at.read_text().partition("\n")
    said = json.loads(first)
    if "held" in said:
        said["held"] = {"ino": lock.stat().st_ino}
        at.write_text(json.dumps(said) + "\n" + rest)


def reads(on: Side, client: Session, names: list[str]) -> None:
    """Epics, each way they are read."""
    client.call("runs.list")
    client.call("runs.list", workspace=str(on.project))
    client.call("runs.list", status="done")
    for name in names:
        client.call("runs.get", name=name)
        client.call("runs.artifacts", name=name)


def carries(on: Side, client: Session, name: str) -> None:
    """Carries an epic away, and brings it in again where it is no more."""
    said = client.call("runs.bundle", name=name, artifacts=True)
    if "error" in said:
        return
    archive = fetched(client, said["handle"])
    # How long an archive is, is a matter of what made it.
    said["size"] = "int"
    on.says(f"the bundle of {name}", held(archive))
    at = on.root / f"{name}.hmzepic"
    at.write_bytes(archive)
    client.call("runs.import", path=str(at))
    shutil.rmtree(next((on.data / "hmz/epics").glob(f"*/{name}")))
    client.call("runs.import", path=str(at))
    client.call("runs.get", name=name)


def changes(on: Side, client: Session, name: str) -> None:
    """A chat, each way it is read and changed, and deleted at last."""
    where = str(on.project)
    client.call("chat.get", chat=name)
    client.call("chat.fork", chat=name)
    client.call("chat.rename", chat=name, title="Another title")
    client.call("chat.archive", chat=name)
    client.call("chat.list", workspace=where, archived=True)
    client.call("chat.unarchive", chat=name)
    client.call("chat.agent", chat=name, agent="claude/claude-opus-4-5:high")
    client.call("chat.get", chat=name)
    client.call("chat.backup", chat=name)
    client.call("chat.list", workspace=where)


def tells(on: Side, name: str) -> None:
    """Keeps what the record of a chat says now."""
    for at in (on.data / "hmz/chats").glob(f"*/{name}/chat.jsonl"):
        on.says(f"the record of {name}", at.read_bytes().decode(errors="replace"))


def deletes(on: Side, client: Session, name: str) -> None:
    client.call("chat.delete", chat=name)
    client.call("chat.get", chat=name)
    client.call("chat.list", workspace=str(on.project))
    left = [one.name for one in (on.data / "hmz/chats").glob(f"*/{name}")]
    on.says(f"what is left of {name}", left)


def ran(golden: str) -> Callable[[Side], None]:
    """What another case's runs wrote, read, carried away, changed and deleted."""

    def does(on: Side) -> None:
        on.program("claude", standin())
        found = lays(on, golden)
        assert found, f"{golden} holds no record"
        client = on.start()
        epics = [one.name for one in found if one.parent.parent.name == "epics"]
        reads(on, client, epics)
        for name in epics:
            carries(on, client, name)
        client.call("chat.list", workspace=str(on.project))
        for one in found:
            if one.parent.parent.name == "chats":
                changes(on, client, one.name)
                tells(on, one.name)
                deletes(on, client, one.name)

    does.__module__, does.__name__ = __name__, golden.replace("-", "_")
    return does


for _golden in RAN:
    # Nothing is made of a chat that says what made it.
    case(differs={} if _golden in CHATS else MADE, reads=_golden)(ran(_golden))


# Chats that are damaged, that say what this one knows nothing of, and older ones.

CHAT = {
    "event": "began", "at": "2026-01-02T00:00:00.000Z", "task": "Fix the build", "pid": 999999999,
    "agents": [{
        "agent": "assistant", "backend": "claude", "model": "claude-haiku-4-5", "effort": "auto",
        "provider": "", "name": "Otter",
    }],
}  # fmt: skip
UNKNOWN = {"event": "dreamt", "at": "2026-01-02T00:00:05.000Z", "of": {"sheep": [1]}}
CUT = '{"event": "set", "at": "2026-01-02T00:00:06.000Z", "tit'


def chats(on: Side) -> dict[str, list[Any]]:
    """The lines of a chat in each state one can be found in."""
    first = {**CHAT, "workspace": str(on.project)}
    ended = {**DONE, "how": "stopped"}
    return {
        "whole": [first, SPENT, ended],
        "cut": [first, SPENT, CUT],
        "cut once ended": [first, SPENT, ended, CUT],
        "cut within a letter": [first, ended, '{"event": "set", "title": "\udcc3'],
        "never ended": [first, SPENT],
        "cut at its first line": [json.dumps(first)[:60]],
        "empty": [],
        "empty lines": [first, "\n", ended, "\n\n"],
        "a line that is none": [first, "no line\n", ended],
        "a line of another kind": [first, "[1]\n", ended],
        "kinds unknown": [first, UNKNOWN, ended, UNKNOWN],
        "fields unknown": [
            {**first, "mood": "blue", "agents": [{**first["agents"][0], "hat": 1}]},
            {**SPENT, "smiles": 3},
            {**ended, "encore": True},
        ],
        "fields of another type": [
            {**first, "task": 3, "agents": "claude"},
            {**SPENT, "cost": "much", "seconds": None},
            {**ended, "how": 7},
        ],
        "began twice": [first, ended, first],
        "not begun": [SPENT, ended],
        "reopened": [first, ended, {"event": "reopened", "at": DONE["at"]}, SPENT],
        "migrated": [first, {"event": "migrated", "at": DONE["at"]}, ended],
        "without an agent": [{**first, "agents": []}, ended],
        "of an earlier release": [
            {key: first[key] for key in ("event", "at", "task", "workspace", "agents")},
            {"event": "btw", "at": DONE["at"], "question": "why", "answer": "so"},
            {"event": "ended", "at": DONE["at"], "how": "done"},
        ],
    }


def lines(at: Path, *said: Any) -> None:
    """Writes a record, where a text may hold bytes of no letter."""
    text = "".join(
        one if isinstance(one, str) else json.dumps(one) + "\n" for one in said
    )
    at.write_bytes(text.encode(errors="surrogateescape"))


@case()
def damaged_chats(on: Side) -> None:
    named: dict[str, str] = {}
    all_of_them = chats(on)
    # Half a line is cut off by whoever adds one, but only under the lock every chat has: without
    # it the half is set apart, and leaves the record not whole.
    all_of_them["cut and without a lock"] = all_of_them["cut"]
    for n, (what, said) in enumerate(all_of_them.items()):
        named[what] = f"20260102T0000{n:02}.000Z"
        chat = Record(on, named[what], chat=True)
        if "without a lock" not in what:
            chat.holds(".held", "").chmod(0o600)
        lines(chat.at / "chat.jsonl", *said)
    client = on.start()
    client.call("chat.list", workspace=str(on.project))
    client.call("chat.list")
    client.call("chat.list", q="BUILD")
    for what, name in named.items():
        on.says("next", what)
        changes(on, client, name)
        tells(on, name)
    for name in named.values():
        deletes(on, client, name)


@case(differs=MADE)
def damaged_epics(on: Side) -> None:
    """Carried away, brought in, and backed up nowhere; how each is read `runs-random` has."""
    first, named = began(on, resumable=True), {}
    for n, (what, said) in enumerate(
        {
            "cut": [first, SPENT, CUT],
            "cut once ended": [first, SPENT, DONE, CUT],
            "cut within a letter": [first, DONE, '{"event": "set", "a": "\udcc3'],
            "a line that is none": [first, "no line\n", DONE],
            "kinds unknown": [first, UNKNOWN, DONE],
            "fields unknown": [{**first, "mood": "blue"}, {**DONE, "encore": 1}],
            "of an earlier release": [
                {key: first[key] for key in ("event", "at", "flow", "task", "workspace")},
                DONE,
            ],
        }.items()
    ):  # fmt: skip
        named[what] = f"20260102T0000{n:02}.000Z-aaaaaa"
        epic = Record(on, named[what])
        lines(epic.at / "epic.jsonl", *said)
        epic.holds("resume.jsonl", journal(None, 1))
    client = on.start()
    reads(on, client, list(named.values()))
    for what, name in named.items():
        on.says("next", what)
        client.call("runs.backup", name=name)
        carries(on, client, name)


# What a file that may not be read, or another process, keeps from being done.


@case(differs=TOLD)
def unreadable(on: Side) -> None:
    """A record, a journal and a directory nobody may read, and all three again once one may."""
    first = {**CHAT, "workspace": str(on.project)}
    ended = {**DONE, "how": "stopped"}
    for name in (ONE, TWO, THREE):
        epic = Record(on, name, began(on, resumable=True), DONE)
        epic.holds("resume.jsonl", journal(None, 1))
        Record(on, f"{name[:-7]}", first, ended, chat=True)
    names = {"epics": (ONE, TWO, THREE), "chats": (ONE[:-7], TWO[:-7], THREE[:-7])}
    closed = []
    for kind, (record, kept, whole) in names.items():
        at = next((on.data / "hmz" / kind).glob("*"))
        own = "epic.jsonl" if kind == "epics" else "chat.jsonl"
        closed += [(at / record / own, 0o644), (at / whole, 0o755)]
        if kind == "epics":
            closed.append((at / kept / "resume.jsonl", 0o644))
    client = on.start()

    def asks() -> None:
        reads(on, client, list(names["epics"]))
        for name in names["epics"]:
            said = client.call("runs.bundle", name=name)
            said.update({"size": "int"} if "size" in said else {})
            client.call("runs.backup", name=name)
        client.call("chat.list", workspace=str(on.project))
        for name in names["chats"]:
            changes(on, client, name)

    try:
        for at, _ in closed:
            at.chmod(0)
        asks()
        client.call("chat.delete", chat=names["chats"][0])
        client.call("chat.delete", chat=names["chats"][2])
    finally:
        for at, mode in closed:
            if at.exists():
                at.chmod(mode)
    asks()


@case(drives=True)
def unreadable_to_all(on: Side) -> None:
    """What else is asked of an epic and a chat whose records nobody may read, or all of them."""
    on.program("claude", standin())
    where, flow = str(on.project), flows(on)
    epic = Record(on, ONE, began(on, resumable=True, ref=flow, flow=flow), DONE)
    digest = epic.registers("out.txt", b"made")
    first = {**CHAT, "workspace": where}
    chat = Record(on, "20260102T000000.000Z", first, DONE, chat=True)
    client = on.start()
    sub = attached(client, where)
    given = {
        "flow": "./works:carries", "agents": {"worker": AGENT}, "budget": {"cost": 1},
    }  # fmt: skip

    def asks() -> None:
        for method in ("trace", "traced", "timeline", "artifacts"):
            client.call(f"runs.{method}", name=ONE)
        client.call("runs.span", name=ONE, id=0, layout="0" * 16)
        client.call("runs.artifact", name=ONE, digest=digest)
        client.call("runs.list", workspace=where)
        client.call("runs.list")
        client.call("runs.usage", workspace=str(on.home))
        client.call("runs.attempt", workspace=where, attempt="attempt-one")
        client.call("flows.check", workspace=where, **given, resume=ONE)
        client.call("flows.check", workspace=where, **given, resume=True)
        client.call("epic.start", sub=sub, task="it", **given, resume=ONE)
        named = {"workspace": where, "question": "what?", "aside": "a", "to": "A/1"}
        client.call("btw.ask", **named, epic=ONE)
        client.call("btw.ask", **named, chat=chat.at.name)
        client.call("chat.get", chat=chat.at.name, trace=True)
        client.call("chat.list", workspace=where)
        client.call(
            "chat.start", workspace=where, agent=AGENT, task="", resume=chat.at.name
        )

    for closed in (
        (epic.at / "epic.jsonl", chat.at / "chat.jsonl"),
        (epic.at, chat.at),
        (epic.at.parent, chat.at.parent),
    ):
        modes = [at.stat().st_mode & 0o777 for at in closed]
        try:
            for at in closed:
                at.chmod(0)
            asks()
        finally:
            for at, mode in zip(closed, modes, strict=True):
                at.chmod(mode)


@case(differs=TOLD)
def held_elsewhere(on: Side) -> None:
    """An epic and a chat another process holds, and both again once it has let go."""
    first = {**CHAT, "workspace": str(on.project)}
    epic = Record(on, ONE)
    chat = Record(on, "20260102T000000.000Z", chat=True)
    taken = []
    for one, line in ((epic, began(on, resumable=True)), (chat, first)):
        lock = one.holds(".held", "")
        lock.chmod(0o600)
        one.says({**line, "held": {"ino": lock.stat().st_ino}}, SPENT)
        taken.append(os.open(lock, os.O_RDWR))
        fcntl.flock(taken[-1], fcntl.LOCK_EX)
    epic.holds("resume.jsonl", journal(None, 1))
    client = on.start()
    for held_still in (True, False):
        reads(on, client, [ONE])
        client.call("runs.backup", name=ONE)
        said = client.call("runs.bundle", name=ONE)
        said.update({"size": "int"} if "size" in said else {})
        changes(on, client, chat.at.name)
        tells(on, chat.at.name)
        if held_still:
            client.call(
                "chat.start", workspace=str(on.project), agent=AGENT, task="",
                resume=chat.at.name,
            )  # fmt: skip
        client.call("chat.delete", chat=chat.at.name)
        if held_still:
            for one in taken:
                os.close(one)


# What is gone on with.


@case(drives=True)
def picked_up(on: Side) -> None:
    """An epic is picked up by its name from each journal one can be found with."""
    on.program("claude", standin())
    flows(on)
    [first, *others] = lays(on, "epic-picked-up")
    for one in others:
        shutil.rmtree(one)
    (first / ".taken").unlink()
    record = (first / "epic.jsonl").read_text()
    kept = (first / "resume.jsonl").read_text()
    shutil.rmtree(first)
    header, _, rest = kept.partition("\n")
    journals = {
        "whole": kept,
        "cut": kept + '{"t":"set","id":1,"key":"done","val',
        "cut within its last line": kept[:-9],
        "of another version": '{"t":"journal","v":2}\n' + rest,
        "with a kind unknown": kept + '{"t":"dream","id":1}\n',
        "with a field unknown": kept.replace('"t":"end"', '"t":"end","mood":"blue"'),
        "with no call": header + "\n",
        "with a line that is none": header + "\nno line\n" + rest,
        "with no header": rest,
        "empty": "",
    }
    named = {}
    for n, (what, said) in enumerate(journals.items()):
        epic = Record(on, f"20260102T0000{n:02}.000Z-aaaaaa", record)
        (epic.at / "resume.jsonl").write_text(said)
        if what != "with a field unknown":
            epic.holds(".held", "").chmod(0o600)
            locks(epic.at / "epic.jsonl")
        named[what] = epic.at.name
    client = on.start()
    sub = attached(client, str(on.project))
    for what, name in named.items():
        on.says("next", what)
        said = client.call(
            "epic.start", sub=sub, task="two", resume=name, flow="./works:carries",
            agents={"worker": AGENT}, budget={"cost": 5},
        )  # fmt: skip
        if "error" not in said:
            going(on, client, sub, said["run"])
            (on.project / "go").touch()
            client.until(lambda one: one["type"] == "ended")
            rests(client, sub)
            (on.project / "go").unlink()
    client.call("runs.list", workspace=str(on.project))


@case(drives=True)
def carried_on(on: Side) -> None:
    """A chat goes on with its conversation: one that ended, and one cut as it was written."""
    on.program("claude", standin())
    [chat] = lays(on, "chat-two-turns")
    other = chat.with_name("20260103T000000.000Z")
    shutil.copytree(chat, other)
    record = other / "chat.jsonl"
    record.write_text(record.read_text() + CUT)
    # A copy is of another inode, as one put back from a backup is.
    old = Record(
        on, ONE, began(on, kind="chat", flow="", agents=CHAT["agents"]), SPENT, DONE
    )
    client = on.start()
    where = str(on.project)
    client.call("chat.start", workspace=where, agent="", task="", resume=old.at.name)
    for one in (chat, other):
        started = client.call(
            "chat.start", workspace=where, agent="", task="three", resume=one.name
        )
        sub = client.call("epic.attach", workspace=where, slot=started["slot"])["sub"]
        client.until(listens)
        # Nothing said to a chat that waits for its next words ends it.
        client.call("chat.say", workspace=where, slot=started["slot"], text="")
        client.until(lambda told: told["type"] == "ended")
        rests(client, sub)
        tells(on, one.name)
        client.call("chat.get", chat=one.name)
    # What a client is told as a chat goes is compared by the cases of `chat`.
    on.kept[:] = [one for one in on.kept if "told" not in one]


@case(unrecorded="needs both daemons")
def raced(on: Side) -> None:
    """Of this daemon and the other, in one home, one alone goes on from an epic or a chat."""
    on.program("claude", standin())
    flows(on)
    [epic, *others] = lays(on, "epic-picked-up")
    for one in others:
        shutil.rmtree(one)
    (epic / ".taken").unlink()
    [chat] = lays(on, "chat-two-turns")
    where = str(on.project)
    with Side("rust" if on.side == "python" else "python") as other:
        # A daemon of its own, over the same records.
        ours = ("CONFIG", "DATA", "STATE", "CACHE")
        other.env |= {f"XDG_{one}_HOME": on.env[f"XDG_{one}_HOME"] for one in ours}
        other.env |= {one: on.env[one] for one in ("HOME", "PATH", "CLAUDE_CONFIG_DIR")}
        clients = [on.start(), other.start()]
        subs = [attached(one, where) for one in clients]

        def picks(n: int) -> bool:
            said = clients[n].call(
                "epic.start", sub=subs[n], task="two", resume=epic.name,
                flow="./works:carries", agents={"worker": AGENT}, budget={"cost": 5},
            )  # fmt: skip
            return "error" not in said

        def carries_on(n: int) -> bool:
            said = clients[n].call(
                "chat.start", workspace=where, agent="", task="three", resume=chat.name
            )
            return "error" not in said

        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            went = list(pool.map(picks, (0, 1)))
            both = list(pool.map(carries_on, (0, 1)))
        (on.project / "go").touch()
        # One that lost is refused as it is asked for, or ends refused, by when it is told.
        for n, started in enumerate(went):
            if started:
                ended = clients[n].until(lambda one: one["type"] == "ended")
                went[n] = ended["how"] != "refused"
        made = [one for one in epic.parent.iterdir() if one.is_dir()]
        said = {
            "epics": sorted(went), "chats": sorted(both), "there are": len(made),
            "taken": (epic / ".taken").read_text().strip() in {one.name for one in made},
        }  # fmt: skip
    # Two that both went on, or neither, would be the same on both sides too.
    assert said == {
        "epics": [False, True], "chats": [False, True], "there are": 2, "taken": True,
    }, said  # fmt: skip
    on.kept.clear()
    on.says("who went on", said)
    # Which of them it was is chance, and so is what it wrote.
    on.stop()
    shutil.rmtree(on.data / "hmz")
    for one in ("standin.log", "heard.log"):
        (on.root / "claude" / one).unlink(missing_ok=True)
