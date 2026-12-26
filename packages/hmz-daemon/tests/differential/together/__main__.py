"""Several frontends at the terminals and the git panel of one environment, at random.

    python3 packages/hmz-daemon/tests/differential/together --from 1 --sequences 2000
    python3 packages/hmz-daemon/tests/differential/together --only panel --from 17 --sequences 1
    python3 packages/hmz-daemon/tests/differential/together --side python --sequences 100

Each sequence is of a seed, and is a terminal's (`screens.py`) where that is odd and the panel's
(`panels.py`) where it is even. Each of `--jobs` workers has a daemon of its own, in a home of its
own as the cases beside this have (`sides.py`), and one chat whose environment its sequences are
in, one after another. Of one that fails, its seed, what was done and what did not hold are printed.

Exit status: 0 where everything held, 1 where it did not.
"""

from __future__ import annotations

import argparse
import multiprocessing
import os
import queue
import random
import signal
import sys
import time
import traceback
from pathlib import Path
from typing import TYPE_CHECKING, Any

sys.path.insert(0, str(Path(__file__).parents[1]))
sys.path.insert(0, str(Path(__file__).parent))

import panels
import screens
import sides
from cases import chat
from frontend import Frontend
from sides import SIDES, UMASK, Side

if TYPE_CHECKING:
    from multiprocessing.queues import Queue

#: How long no sequence takes.
HANGS = 300
KINDS = {"screens": 1, "panel": 0}

#: What a home's login shell does, but where a daemon asks it for the variables of its user.
SHELL = """#!/bin/sh
case "$1" in -ilc) shift; exec /bin/sh -c "$@" ;; esac
exec {python} -S {program} {logs}
"""


class Bench:
    """A worker's daemon, and the environment its sequences are in."""

    def __init__(self, on: Side, number: int) -> None:
        self.on = on
        self.logs, self.plain = on.root / "terms", on.root / "plain"
        for one in (self.logs, self.plain, on.project / "sub", self.plain / "sub"):
            one.mkdir()
        at = on.bin / "terminal"
        text = SHELL.format(
            python=sys.executable,
            program=Path(__file__).with_name("program.py"),
            logs=self.logs,
        )
        at.write_text(text)
        at.chmod(0o755)
        on.env["SHELL"] = str(at)
        on.program("claude", chat.standin())
        on.start().close()
        self.sock = on.runtime / "hmz/daemon.sock"
        self.stays = Frontend(self.sock, "stays")
        # Half of them work beneath the root of the repository.
        where = str(on.project / "sub" if number % 2 else on.project)
        said = self.stays.does(
            "chat.start", workspace=where, agent=chat.AGENT, task="one"
        )
        self.host = {"workspace": where, "slot": said["slot"]}
        self.sub = self.stays.does("epic.attach", **self.host)["sub"]
        until = time.monotonic() + sides.PATIENCE
        self.env = ""
        while not self.env or not any(chat.listens(one) for one in self._told()):
            for one in self._told():
                if one["type"] == "envs" and one["envs"]:
                    self.env = one["envs"][-1]["id"]
            assert time.monotonic() < until, "the chat does not listen"
            self.stays.rests(0.1)

    def _told(self) -> list[dict[str, Any]]:
        return [said for sub, said in list(self.stays.log) if sub == self.sub]

    def runs(self, seed: int) -> None:
        """Does the sequence of a seed; says what was done where something did not hold."""
        chance = random.Random(seed)  # noqa: S311 -- the same for a seed
        if seed % 2:
            room = screens.Room(self.sock, self.host, self.env, self.logs, chance)
            did = room.did
            does = lambda: screens.steps(room)  # noqa: E731
        else:
            other = Frontend(self.sock, "other")
            sub = other.does("epic.attach", **self.host, replay=False)["sub"]
            asks = ((self.stays, self.sub), (other, sub))
            both = [
                panels.Repository(one, self.on.env)
                for one in (self.on.project, self.plain)
            ]
            two = panels.Panel(asks, self.env, both[0], both[1], chance)
            did = two.did
            does = lambda: panels.steps(two, self.on.root / "beside")  # noqa: E731
        try:
            does()
        except Exception as why:
            frames = traceback.extract_tb(why.__traceback__)[-4:]
            at = " < ".join(f"{one.name}:{one.lineno}" for one in reversed(frames))
            said = "\n".join(["did:", *did, f"{type(why).__name__} at {at}:", str(why)])
            raise AssertionError(said) from why
        finally:
            room.goes() if seed % 2 else other.close()

    def over(self) -> None:
        """Ends the chat over a terminal that somebody looks at, whose program would not end."""
        chance = random.Random(0)  # noqa: S311 -- the same every time
        room = screens.Room(self.sock, self.host, self.env, self.logs, chance)
        room.comes()
        room.opens(seat := room.seats[0])
        term = room.terms[0]
        room.deafens(seat, term)
        room.forks(seat, term)
        # Hung up on, or killed with all the environment runs.
        term.ends, term.closing = {129, 137}, True
        self.stays.does("chat.say", **self.host, text="")
        until = time.monotonic() + screens.GOING
        while not seat.views[term.id].exits or any(
            screens.runs(one) for one in (term.pid, *term.children)
        ):
            assert time.monotonic() < until, "a terminal outlives its environment"
            seat.frontend.rests(0.05)
            seat.reads()


def works(side: str, number: int, seeds: Queue[int | None], said: Queue[Any]) -> None:
    """Does sequences until there are none, each in what the one before it left."""
    os.umask(UMASK)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    try:
        while True:
            with Side(side) as on:
                bench = Bench(on, number)
                while (seed := seeds.get()) is not None:
                    since = time.monotonic()
                    try:
                        bench.runs(seed)
                    except AssertionError as why:
                        said.put((seed, time.monotonic() - since, str(why)))
                        # Another daemon, that nothing is left of it in what follows.
                        break
                    said.put((seed, time.monotonic() - since, None))
                else:
                    bench.over()
                    break
    except Exception:  # noqa: BLE001 -- told, and counted as one that failed
        said.put((None, 0.0, traceback.format_exc()))
    said.put(None)


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="together", description=(__doc__ or "").splitlines()[0]
    )
    parser.add_argument("--side", choices=SIDES, default="rust")
    parser.add_argument(
        "--from", type=int, default=1, dest="first", help="the first seed"
    )
    parser.add_argument("--sequences", type=int, default=120)
    parser.add_argument("--only", choices=KINDS)
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--most", type=int, default=5, help="failures it goes on after")
    asked = parser.parse_args()
    wanted = list(range(asked.first, asked.first + asked.sequences))
    if asked.only:
        # So that as many are done, each of the seed it has in any run.
        wanted = [one for one in range(asked.first, asked.first + 2 * asked.sequences)
                  if one % 2 == KINDS[asked.only]][: asked.sequences]  # fmt: skip
    began = time.monotonic()
    # Forked before there is a thread to leave behind, which a queue that is put in starts.
    forks = multiprocessing.get_context("fork")
    seeds, said = forks.Queue(), forks.Queue()
    workers = [
        forks.Process(target=works, args=(asked.side, n, seeds, said))
        for n in range(asked.jobs)
    ]
    for one in workers:
        one.start()
    for one in [*wanted, *[None] * asked.jobs]:
        seeds.put(one)
    left, failed, took = asked.jobs, [], []
    while left:
        try:
            one = said.get(timeout=HANGS)
        except queue.Empty:
            failed.append(None)
            print(f"nothing was heard for {HANGS} s", flush=True)
            break
        if one is None:
            left -= 1
            continue
        seed, seconds, why = one
        took.append((seconds, seed))
        if why is not None:
            failed.append(seed)
            print(f"\nseed {seed} failed after {seconds:.1f} s:\n{why}", flush=True)
            if len(failed) >= asked.most:
                break
    for one in workers:
        if left:
            one.terminate()
        one.join()
    slowest = ", ".join(
        f"{seed} ({seconds:.1f} s)" for seconds, seed in sorted(took)[-3:]
    )
    print(
        f"{asked.side}: seeds {wanted[0]} to {wanted[-1]}, {len(took)} sequences in "
        f"{time.monotonic() - began:.0f} s, slowest {slowest}; failed: {failed or 'none'}"
    )
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
