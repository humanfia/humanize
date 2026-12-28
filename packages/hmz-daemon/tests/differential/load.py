"""Puts one daemon under load, and says how long its users wait and what its processes hold.

    python3 packages/hmz-daemon/tests/differential/load.py
    python3 packages/hmz-daemon/tests/differential/load.py --side python
    python3 packages/hmz-daemon/tests/differential/load.py --only together --many 5

Run by hand, and by no check. It starts the daemon as the cases beside it do (`sides.py`), in a
home of its own, with a stand-in of the coding agent. What it says is one line of JSON a scene:

- `apart`: epics of five turns and epics of none, one after another on one host, then clients and
  hosts that come and go, with what the daemon and every other kind of process hold after each;
- `together`: `--many` epics of five turns, each on a host of its own, and as many chats of six
  turns, all at once and each followed by four clients, who have to be told the same.

Each scene is of a daemon of its own. Times are in seconds, by a client's own clock. `soak.py` says
what grows over many rounds, and `short.py` what two daemons take for a short flow.

Exit status: 0 where every scene went through and every client was told all, 1 where not.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import itertools
import json
import os
import signal
import statistics
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any, Self

sys.path.insert(0, str(Path(__file__).parent))

import sides
from cases import chat, epic
from sides import SIDES, UMASK, Side
from soak import by_kind, processes, status

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

#: How long a scene waits for anything one client is to be told.
PATIENCE = 120.0
#: How many clients follow each host of `together`.
FOLLOWERS = 4
#: What one line of a daemon may be at most: what a client that attaches is told is not split up.
LONGEST = 1 << 29
#: How long the processes of an epic are given to go before what is left is looked at.
GOING = 2.0

#: A flow that has some turns, beside those of `cases/epic.py`.
BUSY = '''

@flow(agents=Agents, envs=Envs, params=Params)
async def busy(task, *, agents, envs, params, ctx):
    """Has some turns, and says something between them."""
    session = await agents.worker.spawn()
    for n in range(5):
        print(f"line {n}")
        await agents.worker.run(f"turn {n}", session=session)
    return {"task": task}
'''
ENTRY = """
[entries.busy]
function = "__init__:busy"
description = "Has some turns."
"""
TURNS: dict[str, Any] = {"flow": "./works:busy"}
NONE: dict[str, Any] = {"flow": "./works:works", "params": {"how": "returns"}}

#: What every epic here is started with.
GIVEN: dict[str, Any] = {
    "agents": {"worker": chat.AGENT}, "budget": {"duration": 600}, "task": "hi",
}  # fmt: skip


def slot(n: int) -> str:
    """The name of a host for one epic."""
    return f"exec:{n:032x}"


def p95(took: list[float]) -> float:
    """What 95 of 100 took no longer than."""
    if len(took) < 2:
        return took[0]
    return statistics.quantiles(took, n=20, method="inclusive")[-1]


def spread(took: list[float]) -> dict[str, float]:
    """What is told of many times."""
    return {
        "many": len(took),
        "median": round(statistics.median(took), 3),
        "p95": round(p95(took), 3),
        "most": round(max(took), 3),
    }


# -- a client


class Client:
    """A session that notes when each message came, of which there are many at once."""

    def __init__(
        self, reads: asyncio.StreamReader, writes: asyncio.StreamWriter
    ) -> None:
        self._reads, self._writes = reads, writes
        self._numbers = itertools.count(1)
        self._waits: dict[int, asyncio.Future[dict[str, Any]]] = {}
        self._bell = asyncio.Event()
        self._gone = False
        #: Every message of a subscription, with when it came and whose it is.
        self.told: list[tuple[float, str, dict[str, Any]]] = []
        #: How long the last call took.
        self.took = 0.0
        self._task = asyncio.create_task(self._takes())

    @classmethod
    async def opens(cls, on: Side) -> Self:
        """One that has said hello."""
        at = str(on.runtime / "hmz/daemon.sock")
        one = cls(*await asyncio.open_unix_connection(at, limit=LONGEST))
        who = {"name": "load", "kind": "cli"}
        await one.call("session.hello", protocol=on.speaks(), client=who)
        return one

    async def _takes(self) -> None:
        try:
            while line := await self._reads.readline():
                at, said = time.monotonic(), json.loads(line)
                if (waits := self._waits.pop(said.get("id"), None)) is not None:
                    waits.set_result(said)
                elif "params" in said:
                    params = said["params"]
                    message = params.get("message", params)
                    self.told.append((at, params.get("sub", ""), message))
                    self._bell.set()
        except ConnectionError:
            pass
        finally:
            self._gone = True
            self._bell.set()
            for one in self._waits.values():
                if not one.done():
                    one.set_exception(ConnectionError("the daemon hung up"))

    async def call(self, method: str, /, **params: Any) -> Any:
        """Calls a method, and gives its result; what is refused fails."""
        if self._gone:
            raise ConnectionError("the daemon hung up")
        number = next(self._numbers)
        waits = asyncio.get_running_loop().create_future()
        self._waits[number] = waits
        asked = {"jsonrpc": "2.0", "id": number, "method": method, "params": params}
        since = time.monotonic()
        self._writes.write(json.dumps(asked).encode() + b"\n")
        said = await asyncio.wait_for(waits, PATIENCE)
        self.took = time.monotonic() - since
        if "result" not in said:
            raise AssertionError(f"{method} was refused: {said['error']}")
        return said["result"]

    async def until(
        self, is_it: Callable[[dict[str, Any]], object], since: int = 0
    ) -> tuple[float, dict[str, Any], int]:
        """Waits for a message from `since` on: when it came, it, and where the next one is."""
        async with asyncio.timeout(PATIENCE):
            while True:
                while since < len(self.told):
                    at, _, message = self.told[since]
                    since += 1
                    if is_it(message):
                        return at, message, since
                if self._gone:
                    raise ConnectionError("the daemon hung up")
                self._bell.clear()
                await self._bell.wait()

    async def attaches(self, on: Side, slot: str = "") -> str:
        """Follows a host, which is started where there is none: its subscription."""
        since = len(self.told)
        said = await self.call("epic.attach", workspace=str(on.project), slot=slot)
        await self.until(lambda one: one["type"] == "live", since)
        return said["sub"]

    def close(self) -> None:
        self._task.cancel()
        self._writes.close()


def done(message: dict[str, Any]) -> None:
    """Fails unless an epic ended well."""
    if message["how"] != "done":
        raise AssertionError(f"an epic ended otherwise: {message}")


# -- what is measured


def cpu(pid: int) -> float:
    """The seconds of processor time a process has taken; 0 for one that is gone."""
    try:
        said = Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()
    except OSError:
        return 0.0
    return (int(said[11]) + int(said[12])) / os.sysconf("SC_CLK_TCK")


async def looks(on: Side, idle: float = 0.0) -> dict[str, Any]:
    """What :func:`held` says, on a thread of its own.

    To look at every process takes a while, and the clients are to note meanwhile when each
    message came.
    """
    return await asyncio.to_thread(held, on, idle)


def held(on: Side, idle: float) -> dict[str, Any]:
    """What the daemon holds, and every other kind of process.

    And, where they are watched for so many seconds while nothing is asked of them, what part of
    one processor all of them take.
    """
    daemon = sides.listener(on.runtime / "hmz/daemon.sock")
    if daemon is None:
        raise AssertionError("the daemon is gone")
    said: dict[str, Any] = {}
    if idle:
        before = {pid: cpu(pid) for pid in (daemon, *processes(on, daemon))}
        since = time.monotonic()
        time.sleep(idle)
        took = sum(max(cpu(pid) - was, 0.0) for pid, was in before.items())
        said["idle_cpu_percent"] = round(100 * took / (time.monotonic() - since), 2)
    kinds = by_kind(processes(on, daemon))
    own = status(daemon)
    fds = len(list(Path(f"/proc/{daemon}/fd").iterdir()))
    return {
        **said,
        "daemon": {**own, "fds": fds},
        "others": kinds,
        "processes": 1 + sum(one["many"] for one in kinds.values()),
        "pss_kb": own["pss_kb"] + sum(one["pss_kb"] for one in kinds.values()),
    }


# -- the scenes


async def runs(client: Client, sub: str, what: dict[str, Any]) -> tuple[float, float]:
    """One epic: how long its start took to be answered, and it to end."""
    client.told.clear()
    since = time.monotonic()
    await client.call("epic.start", sub=sub, **GIVEN, **what)
    answered = client.took
    at, message, _ = await client.until(chat.ended)
    done(message)
    return answered, at - since


async def apart(on: Side, asked: argparse.Namespace) -> dict[str, Any]:
    """Epics one after another, then clients and hosts that come and go."""
    client = await Client.opens(on)
    out: dict[str, Any] = {}
    await asyncio.sleep(GOING)
    out["at first"] = await looks(on, idle=5)
    sub = await client.attaches(on)
    for name, what, many in (
        ("epics of five turns", TURNS, asked.many),
        ("epics of none", NONE, 3 * asked.many),
        ("epics of none, again", NONE, 3 * asked.many),
    ):
        took = [await runs(client, sub, what) for _ in range(many)]
        out[f"{name}: answered"] = spread([one for one, _ in took])
        out[f"{name}: ended"] = spread([one for _, one in took])
        await asyncio.sleep(GOING)
        out[f"after {name}"] = await looks(on)
    for _ in range(5 * asked.many):
        other = await Client.opens(on)
        await other.attaches(on)
        other.close()
    await asyncio.sleep(GOING)
    out["after clients"] = await looks(on)
    for n in range(asked.many):
        at = {"workspace": str(on.project), "slot": slot(n)}
        await client.call("hosts.open", **at)
        await client.call("hosts.stop", **at)
    await asyncio.sleep(GOING)
    out["after hosts"] = await looks(on, idle=5)
    client.close()
    return out


def told_alike(followers: Iterable[tuple[Client, str]]) -> list[str]:
    """What is wrong with what the clients of one host were told: all of it, once, in order."""
    wrong: list[str] = []
    heard: list[list[dict[str, Any]]] = []
    for client, of in followers:
        got = [
            message
            for _, sub, message in client.told
            if sub == of and "seq" in message and message["type"] not in ("live", "welcome")
        ]  # fmt: skip
        numbers = [one["seq"] for one in got]
        if not numbers:
            wrong.append("one was told nothing")
        elif numbers != list(range(numbers[0], numbers[0] + len(numbers))):
            wrong.append(f"one was told {numbers}")
        heard.append(got)
    if any(one != heard[0] for one in heard):
        wrong.append(f"they were told different things: {[len(one) for one in heard]}")
    return wrong


class Together:
    """Epics and chats that go on at once, and how long each step of theirs took."""

    def __init__(self, on: Side, many: int) -> None:
        self.on, self.many = on, many
        self.took: dict[str, list[float]] = {}
        self.wrong: list[str] = []
        #: The epics start at once, with the chats, when every host of theirs is there.
        self.ready = asyncio.Barrier(2 * many)

    def _notes(self, name: str, took: float) -> None:
        self.took.setdefault(name, []).append(took)

    async def epic(self, n: int) -> None:
        clients = [await Client.opens(self.on) for _ in range(FOLLOWERS)]
        since = time.monotonic()
        subs = [await one.attaches(self.on, slot(n)) for one in clients]
        self._notes("a host is followed by all", time.monotonic() - since)
        await self.ready.wait()
        since = time.monotonic()
        await clients[0].call("epic.start", sub=subs[0], **GIVEN, **TURNS)
        self._notes("epic.start answers", clients[0].took)
        for one in clients:
            at, _, _ = await one.until(lambda said: said["type"] == "event")
            self._notes("the first event of an epic", at - since)
        for one in clients:
            at, message, _ = await one.until(chat.ended)
            self._notes("an epic ended", at - since)
            done(message)
        await self._over(f"epic {n}", list(zip(clients, subs, strict=True)))

    async def chat(self, n: int) -> None:
        clients = [await Client.opens(self.on) for _ in range(FOLLOWERS)]
        await self.ready.wait()
        where = str(self.on.project)
        since = time.monotonic()
        said = await clients[0].call(
            "chat.start", workspace=where, agent=chat.AGENT, task="one"
        )
        self._notes("chat.start answers", clients[0].took)
        at = {"workspace": where, "slot": said["slot"]}
        subs = [(await one.call("epic.attach", **at))["sub"] for one in clients]
        for one in clients:
            when, _, _ = await one.until(lambda said: said["type"] == "event")
            self._notes("the first event of a chat", when - since)
        seen = [(await one.until(chat.listens))[2] for one in clients]
        for turn in range(5):
            since = time.monotonic()
            await clients[turn % FOLLOWERS].call("chat.say", **at, text=f"turn {turn}")
            for of, one in enumerate(clients):
                when, _, seen[of] = await one.until(chat.listens, seen[of])
                self._notes("a turn of a chat", when - since)
        await self._over(f"chat {n}", list(zip(clients, subs, strict=True)))

    async def _over(self, name: str, followers: list[tuple[Client, str]]) -> None:
        # What one client was told last, another may be told a moment later.
        await asyncio.sleep(1)
        self.wrong += [f"{name}: {one}" for one in told_alike(followers)]
        for client, _ in followers:
            client.close()

    async def goes(self) -> dict[str, float]:
        """Has them all at once: the most that was held meanwhile."""
        most: dict[str, float] = {}

        async def watches() -> None:
            while True:
                now = await looks(self.on)
                own = now["daemon"]
                for name, many in (
                    ("daemon_pss_kb", own["pss_kb"]),
                    ("daemon_threads", own["threads"]),
                    ("daemon_fds", own["fds"]),
                    ("processes", now["processes"]),
                    ("pss_kb", now["pss_kb"]),
                ):
                    most[name] = max(most.get(name, 0), many)
                await asyncio.sleep(1)

        watching = asyncio.create_task(watches())
        try:
            async with asyncio.TaskGroup() as group:
                for n in range(self.many):
                    group.create_task(self.epic(n))
                    group.create_task(self.chat(n))
        finally:
            watching.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await watching
        return most


async def together(on: Side, asked: argparse.Namespace) -> dict[str, Any]:
    """Epics and chats at once, each on a host of its own and followed by several."""
    scene = Together(on, asked.many)
    since = time.monotonic()
    most = await scene.goes()
    out: dict[str, Any] = {
        "whole": round(time.monotonic() - since, 1),
        **{name: spread(took) for name, took in scene.took.items()},
        "wrong": scene.wrong,
        "most": most,
    }
    await asyncio.sleep(5)
    out["after"] = await looks(on)
    return out


SCENES = {one.__name__: one for one in (apart, together)}


# -- the run


def loads(name: str, asked: argparse.Namespace) -> bool:
    """Whether a scene went as it is to, which is said."""
    with Side(asked.side) as on:
        on.program("claude", chat.standin())
        epic.flows(on)
        for file, more in (("__init__.py", BUSY), ("hmz.toml", ENTRY)):
            with (on.project / "works" / file).open("a") as at:
                at.write(more)
        on.start()
        out = asyncio.run(SCENES[name](on, asked))
    print(json.dumps({"scene": name, "side": asked.side, **out}), flush=True)
    return not out.get("wrong")


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="load", description=(__doc__ or "").splitlines()[0]
    )
    parser.add_argument("--side", choices=SIDES, default="rust")
    parser.add_argument("--only", nargs="*", choices=SCENES, help="these scenes alone")
    parser.add_argument(
        "--many", type=int, default=20, help="epics, and chats, at once (at least 1)"
    )
    asked = parser.parse_args()
    if asked.many < 1:
        parser.error("--many is at least 1")
    os.umask(UMASK)
    # Ended from outside, it still ends what it started.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    went = [loads(one, asked) for one in asked.only or SCENES]
    return 0 if all(went) else 1


if __name__ == "__main__":
    raise SystemExit(main())
