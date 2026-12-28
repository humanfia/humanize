r"""Says how long a short flow takes on two daemons, side by side.

    python3 packages/hmz-daemon/tests/differential/short.py                # Python against Rust
    python3 packages/hmz-daemon/tests/differential/short.py rust rust      # what is noise here
    python3 packages/hmz-daemon/tests/differential/short.py --minutes 3 \
        ../old/target/release/hmz-daemon target/release/hmz-daemon         # before and after

Run by hand, and by no check. A daemon is `python` or `rust`, as `__main__.py` says, or the path
of a built `hmz-daemon`. One that lies in the `target/` of a checkout with a `.venv` runs flows and
drivers on that one's interpreter, so that what is compared is the whole of two checkouts; any
other on what `rust` does. A release build is to be held to a release build; for `python` that is a
`coganchor` built with `--release` in `target/oracle`, which it takes before one that is not.

Each daemon has a home of its own, with a stand-in of the coding agent, which answers at once. In
each round both do the same, one after the other and each first in turn: whatever else the machine
does meanwhile falls on both. A round is a flow that returns its input, and one that has one turn of
its agent; of each is told, in milliseconds by the client's own clock:

- `check`: until `flows.check` is answered;
- `start`: until `epic.start` is answered;
- `ended`: from that same call until the epic is told to have ended well.

With `--fresh` each epic is on a host of its own, as `hmz run start --slot exec:` has it, and
`attach` is how long that takes to be there; else all are on the one host of the workspace.

What the first rounds took is left out. The last columns are what the right one took more than the
left one in the same round: the middle one of all rounds, and between what the middle half of them
lies. Where that range has 0 in it, one round says one thing and the next another: `rust rust` shows
how far apart the same daemon is from itself here, and more minutes narrow it down.

Exit status: 0 where every epic ended well, 1 where one did not.
"""

from __future__ import annotations

import argparse
import json
import os
import signal
import statistics
import sys
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))

import sides
from cases import chat
from load import p95, slot
from sides import SIDES, UMASK, Session, Side

#: How long both are left alone before each step, in seconds: a host looks at what it holds twice
#: a second, and what a daemon does ahead of the next epic is not to fall on the other's time.
RESTS = 0.3
#: How few rounds are told of: fewer have no quartiles.
FEWEST = 2

WORKS = '''
from hmz.flows import Agent, AgentCollection, flow


class Agents(AgentCollection):
    worker: Agent


@flow
async def returns(task, *, agents, envs, params, ctx):
    """Returns its input."""
    return task


@flow(agents=Agents)
async def turn(task, *, agents, envs, params, ctx):
    """Has one turn of its agent."""
    session = await agents.worker.spawn()
    return await agents.worker.run(task, session=session)
'''
MANIFEST = """\
format = "0"
type = "flow"
id = "short"
name = "short"

[entries.returns]
function = "__init__:returns"
description = "Returns its input."

[entries.turn]
function = "__init__:turn"
description = "Has one turn of its agent."
"""
#: What each flow is checked and started with.
FLOWS: dict[str, dict[str, Any]] = {
    "returns": {"flow": "./short:returns", "agents": {}},
    "turn": {"flow": "./short:turn", "agents": {"worker": chat.AGENT}},
}


class Daemon(Side):
    """One of the two: a side of the cases, or a built `hmz-daemon` of any checkout."""

    def __init__(self, named: str) -> None:
        self.built, self.python = sides.RUST, sides.PYTHON
        self.checkout = sides.REPO
        if named not in SIDES:
            self.built = Path(named).resolve()
            # <checkout>/target/<profile>/hmz-daemon
            self.checkout = self.built.parent.parent.parent
            own = self.checkout / ".venv/bin/python3"
            self.python = own if own.exists() else self.python
        #: How many epics it had on a host of their own.
        self.hosts = 0
        super().__init__("python" if named == "python" else "rust")

    def runs(self) -> tuple[list[str], dict[str, str]]:
        if self.side == "python":
            return super().runs()
        env = {**self.env, "HMZ_PYTHON_FOUND": str(self.python)}
        return [str(self.built), "run"], env

    def speaks(self) -> str:
        # An older one refuses whoever speaks a later minor than its own.
        at = self.checkout / "protocol/daemon/openrpc.json"
        if not at.exists():
            return super().speaks()
        return str(json.loads(at.read_text())["info"]["version"])

    def describes(self) -> str:
        """What is run, and what runs its flows."""
        command, env = self.runs()
        on = env.get("HMZ_PYTHON_FOUND")
        return " ".join(command) + (f" (flows on {on})" if on else "")

    def begins(self) -> None:
        """Lays its flows and its agent there, and starts it."""
        self.program("claude", chat.standin())
        at = self.project / "short"
        at.mkdir()
        (at / "__init__.py").write_text(WORKS)
        (at / "hmz.toml").write_text(MANIFEST)
        self.client: Session = self.start()
        for one in self.kept:
            if "error" in one:
                raise AssertionError(f"{one['method']} was refused: {one['error']}")

    def asks(self, method: str, **params: Any) -> Any:
        """Calls a method, and gives its result; what is refused fails."""
        said = self.client.call(method, **params)
        if "error" in said:
            raise AssertionError(
                f"{self.describes()}: {method} was refused: {said['error']}"
            )
        return said

    def attaches(self, slot: str = "") -> str:
        """Follows a host, which is started where there is none: its subscription."""
        said = self.asks("epic.attach", workspace=str(self.project), slot=slot)
        self.client.until(lambda one: one["type"] == "live", said["sub"])
        return said["sub"]

    def takes(self, flow: dict[str, Any], sub: str) -> dict[str, float]:
        """How long each step of one short epic takes, on the host of `sub` or on one of its own."""
        given = {**flow, "budget": {"duration": 600}}
        took: dict[str, float] = {}
        time.sleep(RESTS)
        since = time.perf_counter()
        self.asks("flows.check", workspace=str(self.project), **given)
        took["check"] = time.perf_counter() - since
        time.sleep(RESTS)
        on = sub
        if not sub:
            self.hosts += 1
            since = time.perf_counter()
            on = self.attaches(slot(self.hosts))
            took["attach"] = time.perf_counter() - since
        since = time.perf_counter()
        self.asks("epic.start", sub=on, task="hi", **given)
        took["start"] = time.perf_counter() - since
        ended = self.client.until(chat.ended, on)
        took["ended"] = time.perf_counter() - since
        if ended["how"] != "done":
            raise AssertionError(
                f"{self.describes()}: an epic ended otherwise: {ended}"
            )
        if not sub:
            self.asks("epic.detach", sub=on)
        # Nothing is compared here, and what is kept would only grow.
        self.kept.clear()
        return took


#: How long each step of each flow took, a round after another.
Took = dict[tuple[str, str], list[float]]


def rounds(pair: tuple[Daemon, Daemon], asked: argparse.Namespace) -> tuple[Took, Took]:
    """Has both do the same until there are enough rounds or no time is left."""
    subs = ["" if asked.fresh else one.attaches() for one in pair]
    took: tuple[Took, Took] = ({}, {})
    over = float("inf")
    for n in range(-asked.warm, asked.rounds or sys.maxsize):
        if n == 0 and not asked.rounds:
            over = time.monotonic() + 60 * asked.minutes
        if n >= FEWEST and time.monotonic() > over:
            break
        for name in asked.only or FLOWS:
            for at in (0, 1) if n % 2 else (1, 0):
                for step, seconds in pair[at].takes(FLOWS[name], subs[at]).items():
                    if n >= 0:
                        took[at].setdefault((name, step), []).append(1000 * seconds)
    return took


def table(left: Took, right: Took) -> list[str]:
    """Both, a line a step: the median and P95 of each, and how much more the right one took."""
    heads = ("left", "P95", "right", "P95", "more", "from", "to")
    lines = [f"{'ms':16}" + "".join(f"{one:>9}" for one in heads)]
    for (flow, step), ours in left.items():
        theirs = right[flow, step]
        more = [there - here for here, there in zip(ours, theirs, strict=True)]
        low, middle, high = statistics.quantiles(more, n=4, method="inclusive")
        said = (
            statistics.median(ours), p95(ours), statistics.median(theirs), p95(theirs),
            middle, low, high,
        )  # fmt: skip
        shown = "".join(f"{one:>9.1f}" for one in said)
        lines.append(f"{f'{flow} {step}':16}{shown}")
    return lines


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="short", description=(__doc__ or "").splitlines()[0]
    )
    parser.add_argument("left", nargs="?", default="python", help="one daemon")
    parser.add_argument("right", nargs="?", default="rust", help="the other")
    parser.add_argument(
        "--minutes", type=float, default=1.0, help="how long, once both are warm"
    )
    parser.add_argument("--rounds", type=int, default=0, help="so many rounds instead")
    parser.add_argument(
        "--warm", type=int, default=3, help="rounds before those that are told of"
    )
    parser.add_argument("--only", nargs="*", choices=FLOWS, help="these flows alone")
    parser.add_argument(
        "--fresh", action="store_true", help="each epic on a host of its own"
    )
    asked = parser.parse_args()
    if asked.rounds and asked.rounds < FEWEST:
        parser.error(f"--rounds is at least {FEWEST}")
    os.umask(UMASK)
    # Ended from outside, it still ends what it started.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    with Daemon(asked.left) as left, Daemon(asked.right) as right:
        for name, one in (("left", left), ("right", right)):
            print(f"{name}: {one.describes()}")
            one.begins()
        load = os.getloadavg()[0]
        ours, theirs = rounds((left, right), asked)
        many = len(next(iter(ours.values())))
        print(
            f"{many} rounds after {asked.warm} to warm up; {os.cpu_count()} processors, "
            f"load {load:.1f} before and {os.getloadavg()[0]:.1f} after"
        )
        print("\n".join(table(ours, theirs)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
