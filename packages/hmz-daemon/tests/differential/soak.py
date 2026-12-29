"""Puts one daemon through many rounds of what its users do, and says what grows with them.

    python3 packages/hmz-daemon/tests/differential/soak.py --minutes 30
    python3 packages/hmz-daemon/tests/differential/soak.py --side python --rounds 40
    python3 packages/hmz-daemon/tests/differential/soak.py --only chats --rounds 30

Run by hand, and by no check: a round takes some twenty seconds, and growth shows over many. It
starts the daemon as the cases beside it do (`sides.py`), in a home of its own, with stand-ins of
the coding agents. A round is every step of :data:`STEPS`; what one leaves for its user to keep,
its chats and its epics, is deleted in the next, so that whatever still grows is what the daemon
does not let go of. After each round, once its runners have gone, one line of JSON says what the
daemon holds and what lies in its directories.

What grew is told per hundred rounds, once the first :data:`WARM` part of them has passed: the rest
is cut into blocks, each of which has a slope of its own, and the middle one of those is told with
the least and the greatest. One that a block has nothing of, or less, is no steady growth.

Its tasks are not counted: the daemon tells nobody of them.

Exit status: 0 where every step went through, 1 where one did not, whatever grew.
"""

from __future__ import annotations

import argparse
import base64
import collections
import concurrent.futures
import contextlib
import json
import os
import re
import shutil
import signal
import socket
import statistics
import sys
import threading
import time
import traceback
from pathlib import Path
from typing import TYPE_CHECKING, Any

sys.path.insert(0, str(Path(__file__).parent))

import sides
from cases import backups, chat, epic, flowverses
from sides import SIDES, UMASK, Session, Side

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

#: What part of the rounds is let pass before growth is told.
WARM = 0.25
#: In how many blocks the rest is cut.
BLOCKS = 6
#: How long the runners of a round are given to go, but for one that an open side question holds
#: for a minute, and the daemon to come to rest after.
GOING, RESTING = 4.0, 1.0

#: Where what a daemon writes lies, by the name it is told by.
PLACES = {
    "machine": "run",
    "state": "state",
    "cache": "cache",
    "tmp": "tmp",
    "data": "data",
    "config": "config",
}

#: The file in the project once there is which a stand-in told to `crash` does.
DIES = "dies"

#: A flow that asks its agent something, and is backed up as it goes.
BACKED = {"flow": "./asked:works", "agents": {"worker": chat.AGENT}}


# -- the steps of a round


def begun(client: Session, on: Side, task: str) -> dict[str, Any]:
    """A chat begun: what names its host."""
    where = str(on.project)
    said = client.call("chat.start", workspace=where, agent=chat.AGENT, task=task)
    return {"workspace": where, "slot": said["slot"]}


def ends_chat(client: Session, at: dict[str, Any]) -> None:
    client.call("chat.say", **at, text="")
    client.until(chat.ended)


def listed(client: Session, at: dict[str, Any]) -> dict[str, Any]:
    """What is listed of the chat a slot holds."""
    there = client.call("chat.list", workspace=at["workspace"], limit=200)["chats"]
    return next(one for one in there if one["slot"] == at["slot"])


def until(said: Callable[[], object], what: str, seconds: float = 60.0) -> None:
    over = time.monotonic() + seconds
    while not said():
        if time.monotonic() > over:
            raise AssertionError(f"it never came to be: {what}")
        time.sleep(0.05)


def chats(on: Side, client: Session, n: int) -> None:
    """One answered, titled, renamed, ended, gone on with and copied; one whose CLI dies."""
    at = chat.had(on, client, f"one {n}")
    client.call("chat.say", **at, text="two")
    client.until(chat.listens)
    until(lambda: listed(client, at)["title"] == "A title", "a title")
    name = listed(client, at)["id"]
    ends_chat(client, at)
    client.call("chat.rename", chat=name, title=f"Round {n}")
    client.call("chat.archive", chat=name)
    client.call("chat.unarchive", chat=name)
    ends_chat(client, chat.had(on, client, "three", resume=name))
    copied = client.call("chat.fork", chat=name)["chat"]
    ends_chat(client, chat.had(on, client, "four", resume=copied))
    client.call("chat.get", chat=copied)
    dies = on.project / DIES
    dies.unlink(missing_ok=True)
    crashes = begun(client, on, "crash")
    client.call("epic.attach", **crashes)
    dies.touch()
    client.until(chat.ended)
    # And one that is let go of in the middle of a turn.
    at = begun(client, on, "hold")
    client.call("epic.attach", **at)
    client.until(chat.works)
    client.call("chat.stop", **at)
    client.until(chat.listens)
    client.call("hosts.stop", **at)
    client.until(lambda one: one["type"] == "gone")


def record(on: Side, client: Session, sub: str, run: int) -> Path:
    """The directory of a run's epic: until it has one, it is told of with the one before."""
    name = client.until(
        lambda one: one["type"] == "run" and one["run"] == run and one["epic"], sub
    )["epic"]
    return next((on.data / "hmz/epics").glob(f"*/{name}"))


def epics(on: Side, client: Session, n: int) -> None:
    """Some that end by themselves, one stopped, one forced, one picked up: all of one runner."""
    del n
    where = str(on.project)
    good: dict[str, Any] = {
        "flow": "./works:works", "agents": {"worker": chat.AGENT}, "budget": {"cost": 5},
    }  # fmt: skip
    sub = epic.attached(client, where)
    for how, does in (
        ("returns", ""),
        ("raises", ""),
        ("waits", "stop"),
        ("waits", "force"),
    ):
        for one in ("going", "go"):
            (on.project / one).unlink(missing_ok=True)
        run = client.call("epic.start", sub=sub, task="hi", params={"how": how}, **good)
        if does:
            epic.goes(on, client, run["run"])
            client.call(f"epic.{does}", sub=sub)
        client.until(chat.ended)
    good = {**good, "flow": "./works:carries"}
    run = client.call("epic.start", sub=sub, task="one", **good)["run"]
    kept = record(on, client, sub, run) / "resume.jsonl"
    until(lambda: kept.exists() and '"t":"set"' in kept.read_text(), "what it saves")
    client.call("epic.stop", sub=sub)
    client.until(chat.ended)
    again = {**good, "resume": kept.parent.name}
    run = client.call("epic.start", sub=sub, task="two", **again)["run"]
    record(on, client, sub, run)
    (on.project / "go").touch()
    client.until(chat.ended)
    client.call("runs.list", workspace=where)
    client.call("epic.detach", sub=sub)


def killed(on: Side, client: Session, n: int) -> None:
    """One whose runner is killed under it, and one whose CLI is, in the middle of a turn."""
    where, slot = str(on.project), f"exec:{n:04x}b"
    (on.project / "going").unlink(missing_ok=True)
    sub = epic.attached(client, where, slot=slot)
    run = client.call(
        "epic.start", sub=sub, task="hi", params={"how": "waits"}, flow="./works:works",
        agents={"worker": chat.AGENT}, budget={"cost": 5},
    )  # fmt: skip
    epic.goes(on, client, run["run"])
    held = client.call("hosts.list")["held"]
    (runner,) = [one["pid"] for one in held if one["slot"] == slot]
    os.kill(runner, signal.SIGKILL)
    client.until(lambda one: one["type"] in ("ended", "gone"), sub)
    client.call("hosts.stop", workspace=where, slot=slot)


def backed(on: Side, client: Session, n: int) -> None:
    """One whose agent takes a turn, backed up as it goes, again by hand, and brought back."""
    where = str(on.project)
    sub = epic.attached(client, where, slot=f"exec:{n:04x}c")
    run = client.call(
        "epic.start",
        sub=sub,
        task="hi",
        backup=["own"],
        budget={"duration": 60},
        **BACKED,
    )["run"]
    at = record(on, client, sub, run)
    client.until(chat.ended)
    backups.went(at, 1)
    client.call("epic.quit", sub=sub)
    client.until(lambda one: one["type"] == "gone")
    client.call("runs.backup", name=at.name)
    backups.went(at, 2)
    for asks in ("get", "timeline", "usage"):
        client.call(f"runs.{asks}", name=at.name)
    bundle = client.call("runs.bundle", name=at.name)
    client.call("files.read", handle=bundle["handle"], offset=0, length=1000)
    client.call("files.close", handle=bundle["handle"])
    there = client.call("backups.epics", target="own")["epics"]
    (key,) = [one["key"] for one in there if one["epic"] == at.name]
    shutil.rmtree(at)
    client.call("backups.pull", target="own", key=key)
    client.call("runs.get", name=at.name)


def terminals(on: Side, client: Session, n: int) -> None:
    """Three in a chat's environment: one that exits, one closed, one its reader is cut off of."""
    del n
    at = begun(client, on, "one")
    sub = client.call("epic.attach", **at)["sub"]
    envs = client.until(lambda one: one["type"] == "envs" and one["envs"])["envs"]
    named = {"sub": sub, "env": envs[-1]["id"], "cols": 80, "rows": 24}

    def types(to: Session, of: str, term: str, text: str) -> None:
        data = base64.b64encode(text.encode()).decode()
        to.call("env.term.input", sub=of, term=term, data=data)

    first = client.call("env.term.open", **named)["term"]
    types(client, sub, first, "head -c 300000 /dev/zero | tr '\\0' x; exit 7\n")

    def over(one: dict[str, Any]) -> bool:
        if one["type"] == "term" and one["term"] == first:
            size = len(base64.b64decode(one["data"]))
            client.call("env.term.ack", sub=sub, term=first, bytes=size)
        return one["type"] == "term_exit"

    client.until(over)
    second = client.call("env.term.open", **named)["term"]
    client.call("env.term.close", sub=sub, term=second)
    client.until(lambda one: one["type"] == "term_exit")
    other = on.session("cut off")
    theirs = other.call("epic.attach", **at)["sub"]
    third = other.call("env.term.open", **{**named, "sub": theirs})["term"]
    types(other, theirs, third, "yes\n")
    time.sleep(0.3)
    cut(other)
    client.call("env.list", sub=sub, env=named["env"], path=".")
    client.call("chat.stop", **at)
    ends_chat(client, at)


def asides(on: Side, client: Session, n: int) -> None:
    """Questions beside a chat: of a page, and of a frontend that is attached."""
    del n
    where = str(on.project)
    started = client.call("chat.start", workspace=where, agent=chat.AGENT, task="one")
    at = {"workspace": where, "slot": started["slot"]}
    sub = client.call("epic.attach", **at)["sub"]
    key = client.until(lambda one: one["type"] == "opened")["key"]
    client.until(chat.listens)
    asked = {"workspace": where, "chat": started["chat"], "to": key}
    client.call("btw.ask", **asked, aside="a", question="what now?")
    client.call("btw.ask", **asked, aside="a", question="and then?")
    # Left open: it closes by itself, a minute on.
    client.call("btw.ask", **asked, aside="b", question="what now?")
    client.call("btw.leave", workspace=where, aside="a")
    side = client.call("epic.aside", sub=sub, key=key, fork=True)["side"]
    client.call("epic.aside", sub=sub, side=side, prompt="hello")
    client.call("epic.unaside", sub=sub, side=side)
    client.call("epic.aside", sub=sub, key=key, fork=True)
    ends_chat(client, at)


def verses(on: Side, client: Session, n: int) -> None:
    """A flowverse added, fetched as it moves on, installed from, updated and removed."""
    theirs = on.root / "srv/theirs"
    flowverses.put(theirs / "flows/inner/version", str(n))
    flowverses.commit(theirs)
    client.call("flowverses.add", url=f"git+file://{theirs}")
    client.call("flowverses.install", flow="@theirs/inner")
    flowverses.put(theirs / "flows/inner/version", f"{n}, later")
    flowverses.commit(theirs)
    client.call("flowverses.fetch", name="theirs")
    client.call("flowverses.install", flow="@theirs/inner")
    client.call("flows.list", workspace=str(on.project))
    client.call("flows.get", workspace=str(on.project), name="./works:works")
    client.call("flowverses.uninstall", flow="@theirs/inner")
    client.call("flowverses.remove", name="theirs")


def looks(on: Side, client: Session, n: int) -> None:
    """What a page asks as it is opened, and what a settings page writes."""
    where = str(on.project)
    for method in (
        "hosts.running", "workspaces.list", "flowverses.list", "envdrivers.list",
        "harnessdrivers.list", "accounts.list", "nous.list", "machines.list", "runtimes.list",
        "notices.list", "secrets.list", "aichan.list", "settings.get", "rpc.discover",
    ):  # fmt: skip
        client.call(method)
    client.call("settings.set", workspace=where, chat=(chat.AGENT, "claude/x")[n % 2])
    client.call("nous.set", name="smart", graph=[f"{chat.AGENT}:high"])
    client.call("nous.clear", name="smart")
    beside = on.root / "beside"
    beside.mkdir(exist_ok=True)
    client.call("workspaces.add", workspace=str(beside))
    client.call("workspaces.forget", workspace=str(beside))
    made = client.call("files.create", name="x", size=4)["handle"]
    client.call("files.write", handle=made, offset=0, data="YWJjZA==")
    client.call("files.close", handle=made)
    # A piece of one, which goes with its session.
    made = client.call("files.create", name="y", size=9)["handle"]
    client.call("files.write", handle=made, offset=0, data="YWJjZA==")


def leaves(session: Session) -> None:
    """Closes a session now, and not once nothing reads it any longer."""
    session._lines.close()  # noqa: SLF001 -- what holds its socket open
    session.close()


def cut(session: Session) -> None:
    """Cuts a session off as one that is killed is, with what it was told unread."""
    session.says(
        {"jsonrpc": "2.0", "id": "last", "method": "rpc.discover", "params": {}}
    )
    time.sleep(0.01)
    leaves(session)


def clients(on: Side, client: Session, n: int) -> None:
    """Many that come and go: in good order, in the middle of a call or a line, or saying none."""
    del client
    where = str(on.project)
    for _ in range(6):
        one = on.session("comes and goes")
        # Refused where its host went between two of them, as one with nobody and nothing to do is.
        if "sub" in one.call("epic.attach", workspace=where, slot=f"exec:{n:04x}d"):
            one.until(lambda told: told["type"] == "live")
        one.call("notices.subscribe")
        leaves(one)
    for _ in range(6):
        one = on.session("asks and is gone")
        for number, method in enumerate(("chat.list", "flows.list", "runs.list")):
            params = {"workspace": where}
            one.says(
                {
                    "jsonrpc": "2.0",
                    "id": f"x{number}",
                    "method": method,
                    "params": params,
                }
            )
        cut(one)
        one = on.session("half a line")
        one._socket.sendall(b'{"jsonrpc": "2.0", "id": 1, "met')  # noqa: SLF001
        leaves(one)
        leaves(on.session("no hello", hello=False))
        made = Session(on.runtime / "hmz/ingress.sock", "untrusted", [])
        made.says("no preamble")
        leaves(made)


#: Each row by somebody of its own, all at once, as the pages and terminals of one user are.
AT_ONCE = (
    (chats,),
    (epics, killed, verses),
    (backed, terminals, looks),
    (asides, clients),
)
STEPS: dict[str, Callable[[Side, Session, int], None]] = {
    one.__name__: one for row in AT_ONCE for one in row
}


# -- what is measured


#: What is told of a process, by the file of its own that says it and by its name there. RSS counts
#: a page in full for each process that has it. PSS shares it out among them, so that alone may be
#: summed over processes that run one program.
STATUS = {
    "status": {"VmRSS": "rss_kb", "RssAnon": "anon_kb", "Threads": "threads"},
    "smaps_rollup": {"Pss": "pss_kb"},
}


def status(pid: int) -> dict[str, int]:
    """What a process holds: each is 0 where the system does not say it."""
    found = {name: 0 for of in STATUS.values() for name in of.values()}
    for file, names in STATUS.items():
        try:
            said = Path(f"/proc/{pid}/{file}").read_text()
        except OSError:
            continue
        for line in said.splitlines():
            key, _, value = line.partition(":")
            if key in names:
                found[names[key]] = int(value.split()[0])
    return found


def plain(text: str) -> str:
    """A path or a name without what is made up anew each time."""
    text = re.sub(r"\d{8}T\d+(\.\d+)?Z", "<stamp>", text)
    text = re.sub(r"(?<![a-zA-Z])[0-9a-f]{6,}(?![a-zA-Z])", "<hex>", text)
    text = re.sub(r"(?<=[-._/])(?=[\w-]*[\dA-Z_])[\w-]{6,12}(?=/|$)", "<made>", text)
    return re.sub(r"\d+", "<n>", text)


def descriptors(pid: int, root: Path) -> collections.Counter[str]:
    """What a process has open, by what it is."""
    found: collections.Counter[str] = collections.Counter()
    for one in Path(f"/proc/{pid}/fd").iterdir():
        with contextlib.suppress(OSError):
            said = str(one.readlink())
            kind = (
                said.partition(":[")[0]
                if ":[" in said
                else plain(said.replace(str(root), ""))
            )
            found[kind] += 1
    return found


def named(words: list[str]) -> str:
    """What a process is, by its command line."""
    of = [Path(words[0]).name]
    for at, word in enumerate(words[1:3], 1):
        if word == "-m" and len(words) > at + 1:
            return f"{of[0]} -m {words[at + 1]}"
        if not word.startswith("-") and len(word) < 60:
            of.append(Path(word).name)
    return plain(" ".join(of[:2]))


def processes(on: Side, daemon: int) -> dict[int, str]:
    """What every other process of this home is, by its pid."""
    mine = f"XDG_RUNTIME_DIR={on.runtime}".encode()
    ours = {pid for pid, said in sides.environments() if mine in said}
    there = {pid: one for pid, one in sides.programs().items() if pid in ours}
    return {
        pid: "heir" if inherits(pid, above, there) else named(words)
        for pid, (above, words) in there.items()
        # One that has ended and is not reaped yet has no command line.
        if pid != daemon and words != [""]
    }


def inherits(pid: int, above: int, there: dict[int, tuple[int, list[str]]]) -> bool:
    """Whether a process is what goes on with the log of a runner once that is gone.

    It is a fork of the runner and so has its command line, but a session of its own.
    """
    words = there[pid][1]
    if words[1:2] != ["runner"] or above not in there or there[above][1] != words:
        return False
    with contextlib.suppress(OSError):
        return os.getsid(pid) == pid
    return False


def by_kind(there: dict[int, str]) -> dict[str, dict[str, int]]:
    """How many processes there are of each kind, and what those hold together."""
    kinds: dict[str, collections.Counter[str]] = {}
    for pid, kind in there.items():
        of = kinds.setdefault(kind, collections.Counter())
        of.update({"many": 1, **status(pid)})
    return {kind: dict(of) for kind, of in sorted(kinds.items())}


def lying(at: Path) -> Iterator[tuple[str, bool]]:
    """Every file and directory under a place."""
    for base, directories, files in os.walk(at):
        for name in directories:
            yield str((Path(base) / name).relative_to(at)), True
        for name in files:
            yield str((Path(base) / name).relative_to(at)), False


def logs(on: Side) -> list[Path]:
    """What the daemon writes its log to: a file of its own, or what whoever ran it gave it."""
    return [
        one
        for one in (on.root / "state/hmz/daemon.log", on.root / "daemon.out")
        if one.exists()
    ]


def measured(on: Side, pid: int, runners: dict[str, int]) -> dict[str, Any]:
    """What the daemon and the runners that stay hold, and what lies about, now."""
    fds = descriptors(pid, on.root)
    kinds = by_kind(processes(on, pid))
    others = collections.Counter({kind: of["many"] for kind, of in kinds.items()})
    said: dict[str, Any] = {
        **status(pid),
        "fds": sum(fds.values()),
        "processes": sum(others.values()),
        "processes_kb": sum(of["rss_kb"] for of in kinds.values()),
        "processes_pss_kb": sum(of["pss_kb"] for of in kinds.values()),
        "log_bytes": sum(one.stat().st_size for one in logs(on)),
    }
    for name, runner in runners.items():
        held_by = {
            **status(runner),
            "fds": len(list(Path(f"/proc/{runner}/fd").iterdir())),
        }
        said |= {
            f"{name}_{key}": many for key, many in held_by.items() if key != "anon_kb"
        }
    lies: collections.Counter[str] = collections.Counter()
    for name, place in PLACES.items():
        there = list(lying(on.root / place))
        said[f"{name}_files"] = sum(not directory for _, directory in there)
        said[f"{name}_dirs"] = sum(directory for _, directory in there)
        for path, directory in there:
            lies[f"{name}/{plain(path)}{'/' * directory}"] += 1
    pss = {kind: of["pss_kb"] for kind, of in kinds.items()}
    of = {"fds": fds, "processes": others, "lies": lies}
    return {"said": said, "of": of, "pss_kb": pss}


def staying(client: Session, keeps: dict[str, str]) -> dict[str, int]:
    """The runners that go on from round to round, by what they are told by."""
    held = client.call("hosts.list")["held"]
    return {keeps[one["slot"]]: one["pid"] for one in held if one["slot"] in keeps}


def rests(on: Side, client: Session, keeps: dict[str, str]) -> list[str]:
    """Waits until the runners of a round have gone; which are still there after all."""
    until = time.monotonic() + GOING
    while True:
        held = [one["slot"] for one in client.call("hosts.list")["held"]]
        left = [one for one in held if one not in keeps]
        if not left or time.monotonic() > until:
            time.sleep(RESTING)
            return left
        time.sleep(0.2)


# -- what grew


def slope(points: list[tuple[int, float]]) -> float:
    """What a line through them rises by, of the least squares."""
    middle = statistics.fmean(at for at, _ in points)
    mean = statistics.fmean(said for _, said in points)
    wide = sum((at - middle) ** 2 for at, _ in points)
    return (
        sum((at - middle) * (said - mean) for at, said in points) / wide
        if wide
        else 0.0
    )


def grew(rows: list[dict[str, Any]]) -> list[str]:
    """What each measure rose by per hundred rounds, of the rounds that count."""
    counts = rows[int(len(rows) * WARM) :]
    size = max(len(counts) // BLOCKS, 2)
    blocks = [counts[at : at + size] for at in range(0, len(counts) - size + 1, size)]
    names = ("first", "last", "all", "median", "least", "most")
    lines = [
        f"per 100 rounds, in {len(blocks)} blocks of {size} after round {counts[0]['round']}:",
        " " * 16 + "".join(f"{one:>12}" for one in names),
    ]
    for key in counts[0]["said"]:

        def of(some: list[dict[str, Any]], key: str = key) -> float:
            return 100 * slope([(one["round"], one["said"][key]) for one in some])

        each = [of(one) for one in blocks]
        steady = "  GROWS" if min(each) > 0 else ""
        ends = [float(one["said"][key]) for one in (counts[0], counts[-1])]
        numbers = [*ends, of(counts), statistics.median(each), min(each), max(each)]
        shown = "".join(f"{one:>12.1f}" for one in numbers)
        lines.append(f"{key:16}{shown}{steady}")
    return lines


def more(first: dict[str, Any], last: dict[str, Any]) -> list[str]:
    """What there is more of at the end than there was once it was warm, by its kind."""
    lines = []
    for of, there in last["of"].items():
        rose = {
            kind: many - first["of"][of].get(kind, 0) for kind, many in there.items()
        }
        for kind, many in sorted(rose.items(), key=lambda one: -one[1])[:40]:
            if many > 0:
                lines.append(f"  {of}: {many:+} {kind} ({there[kind]} now)")
    return lines


# -- the run


class Page:
    """A page that is left open: it follows the workspace, and takes in all it is told."""

    def __init__(self, on: Side) -> None:
        self.session = on.session("page", kind="web")
        epic.attached(self.session, str(on.project))
        self.session.call("notices.subscribe")
        self._over = False
        self._reads = threading.Thread(target=self._takes, daemon=True)
        self._reads.start()

    def _takes(self) -> None:
        while not self._over:
            with contextlib.suppress(TimeoutError, OSError, ValueError):
                if self.session._socket.recv(1 << 16) == b"":  # noqa: SLF001
                    return

    def close(self) -> None:
        self._over = True
        with contextlib.suppress(OSError):
            self.session._socket.shutdown(socket.SHUT_RDWR)  # noqa: SLF001
        self._reads.join()
        leaves(self.session)


def lays(on: Side) -> None:
    """Puts there what the steps use."""
    own = backups.repository(on, "own.git")
    on.settings(backups.target("own", own, 'policies = ["end"]\n'))
    at = on.config / "hmz/settings.toml"
    at.write_text(at.read_text().replace("titles = false", "titles = true"))
    said = "def answer(said):\n"
    title = (
        '    if said.startswith("Title this conversation"):\n        return "A title"\n'
    )
    talks = chat.talker()
    assert said in talks
    talks = talks.replace(said, said + title, 1)
    # It dies at a file of its own, and holds a turn for good: `go` is for the epics beside it.
    for word, file in (("crash", DIES), ("hold", "never")):
        waits = f'if said == "{word}":\n        goes()\n'
        assert waits in talks, f"the stand-in told to {word} waits some other way"
        own = waits.replace("goes()", f'goes("{file}")')
        talks = talks.replace(waits, own, 1)
    named = "def goes():\n", 'while not pathlib.Path("go").exists():'
    assert all(one in talks for one in named), "the stand-in waits some other way"
    talks = talks.replace(named[0], 'def goes(file="go"):\n', 1)
    talks = talks.replace(named[1], "while not pathlib.Path(file).exists():", 1)
    on.program("claude", talks)
    epic.flows(on)
    asked = on.project / "asked"
    asked.mkdir()
    (asked / "__init__.py").write_text(backups.WORKS)
    (asked / "hmz.toml").write_text(backups.MANIFEST)
    flowverses.flow(
        flowverses.verse(on.root / "srv/theirs") / "inner", "inner", "one", "two"
    )


def clears(on: Side, client: Session, slot: str) -> None:
    """Deletes what the round before made that is its user's to keep, but the chat of `slot`."""
    there = client.call("chat.list", workspace=str(on.project), limit=200)["chats"]
    for one in there:
        # One that a side question holds is refused, and deleted a few rounds on.
        if one["slot"] != slot:
            client.call("chat.delete", chat=one["id"])
    for one in (on.data / "hmz/epics").glob("*/*"):
        shutil.rmtree(one, ignore_errors=True)
    (on.project / "landed.txt").unlink(missing_ok=True)


def taken_over(on: Side, lives: int) -> tuple[Session, str]:
    """A chat that goes on over so many daemons, each in place of the last: its session and slot."""
    client = on.start()
    slot = chat.had(on, client, "one")["slot"]
    at = {"workspace": str(on.project), "slot": slot}
    for life in range(lives):
        on.stop()
        client = on.start()
        client.call("epic.attach", **at)
        client.until(lambda one: one["type"] == "live")
        client.call("chat.say", **at, text=f"life {life}")
        client.until(chat.listens)
        (runner,) = [
            one["pid"]
            for one in client.call("hosts.list")["held"]
            if one["slot"] == slot
        ]
        fds = descriptors(runner, on.root)
        there = sum(1 for place in PLACES.values() for _ in lying(on.root / place))
        said = {**status(runner), "fds": sum(fds.values()), "all_files": there}
        print("life", json.dumps({"life": life, "runner": said}), flush=True)
    return client, slot


def soak(on: Side, asked: argparse.Namespace) -> int:
    lays(on)
    client, slot = taken_over(on, asked.lives)
    page = Page(on)
    daemon = sides.listener(on.runtime / "hmz/daemon.sock")
    assert daemon is not None
    pool = concurrent.futures.ThreadPoolExecutor(len(AT_ONCE))
    failed: collections.Counter[str] = collections.Counter()
    rows: list[dict[str, Any]] = []
    # The page's own, and the chat that was taken over, which goes on all the while.
    keeps = {"": "runs", slot: "chat"}
    began = time.monotonic()
    n = 0
    while n < asked.rounds and time.monotonic() - began < 60 * asked.minutes:
        clears(on, client, slot)
        took: dict[str, float] = {}

        def goes(
            row: tuple[Callable[..., None], ...], n: int = n, took: Any = took
        ) -> None:
            for does in row:
                name = does.__name__
                if asked.only and name not in asked.only:
                    continue
                since = time.monotonic()
                one = on.session(name)
                try:
                    does(on, one, n)
                except Exception:  # noqa: BLE001 -- said, and the round goes on without it
                    failed[name] += 1
                    why = traceback.format_exc()[-1500:]
                    print(f"round {n}: {name} failed:\n{why}", flush=True)
                leaves(one)
                took[name] = round(time.monotonic() - since, 1)

        for _ in pool.map(goes, AT_ONCE):
            pass
        on.kept.clear()
        # What a case keeps is let go of, so that this grows with nothing, and what a step that
        # failed left open is closed.
        for one in on._sessions:  # noqa: SLF001
            if one is not client and one is not page.session and not one.closed:
                leaves(one)
        on._sessions[:] = [one for one in on._sessions if not one.closed]  # noqa: SLF001
        client.call("chat.say", workspace=str(on.project), slot=slot, text=f"round {n}")
        client.until(chat.listens)
        left = rests(on, client, keeps)
        row = {
            "round": n,
            "at": round(time.monotonic() - began),
            **measured(on, daemon, staying(client, keeps)),
        }
        rows.append(row)
        print("round", json.dumps({
            "round": n, "at": row["at"], **row["said"], "kinds": row["of"]["processes"],
            "kinds_pss_kb": row["pss_kb"], "took": took, "left": left,
        }), flush=True)  # fmt: skip
        n += 1
    page.close()
    print(
        f"\n{on.side}: {n} rounds in {time.monotonic() - began:.0f} s; failed: {dict(failed)}"
    )
    if len(rows) >= 2 * BLOCKS:
        print("\n".join(grew(rows)))
        print("what there is more of than once it was warm:")
        print("\n".join(more(rows[int(len(rows) * WARM)], rows[-1])))
    if asked.rest:
        time.sleep(asked.rest)
        after = measured(on, daemon, staying(client, keeps))
        print(
            f"after {asked.rest} s with nobody but one chat: {json.dumps(after['said'])}"
        )
        print(
            "\n".join(f"  {kind}: {dict(many)}" for kind, many in after["of"].items())
        )
    # Which lines the log is made of, by what is the same in them.
    lines = collections.Counter(
        plain(re.sub(r"^\S+ ", "", line))[:160]
        for one in logs(on)
        for line in one.read_text().splitlines()
    )
    print("the log, by its lines:")
    print("\n".join(f"  {many} {line}" for line, many in lines.most_common(25)))
    return 1 if failed else 0


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="soak", description=(__doc__ or "").splitlines()[0]
    )
    parser.add_argument("--side", choices=SIDES, default="rust")
    parser.add_argument("--minutes", type=float, default=float("inf"))
    parser.add_argument(
        "--rounds", type=int, default=0, help="the most, if there is a most"
    )
    parser.add_argument("--only", nargs="*", choices=STEPS, help="these steps alone")
    parser.add_argument(
        "--lives", type=int, default=10, help="daemons before the one measured"
    )
    parser.add_argument(
        "--rest", type=float, default=0, help="seconds to look at it after"
    )
    asked = parser.parse_args()
    if not asked.rounds and asked.minutes == float("inf"):
        parser.error("give --minutes or --rounds")
    asked.rounds = asked.rounds or sys.maxsize
    os.umask(UMASK)
    # Ended from outside, it still ends what it started.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    # A machine that does nothing else but this may still be a slow one.
    sides.PATIENCE = 60.0
    with Side(asked.side) as on:
        return soak(on, asked)


if __name__ == "__main__":
    raise SystemExit(main())
