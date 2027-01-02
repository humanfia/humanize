"""Asks a daemon of every method of its contract by chance, and finds what it does that it may not.

    .venv/bin/python packages/hmz-daemon/tests/differential/chance               # as the tests do
    .venv/bin/python packages/hmz-daemon/tests/differential/chance --seed 7 --many 2000
    .venv/bin/python packages/hmz-daemon/tests/differential/chance --again found.json

Every sequence is asked of a daemon in a home of its own, and is all of it drawn from the seed that
is said first and its number. Of `target/debug/hmz-daemon`, or what `HMZ_DAEMON` names:

- It neither ends nor panics, answers every call or cancels it, and answers others afterwards; and
  nothing it started is left once it has ended.
- Each answer and notification is as `openrpc.json` states, a request that is not is refused as
  bad params, and one that is, is not.
- Nothing of the home that is not Humanize's own, nor named to be written, is changed.

What went wrong is said as the fewest requests that still do it.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import random
import secrets
import sys
import time
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

sys.path.insert(0, str(Path(__file__).parents[1]))
sys.path.insert(0, str(Path(__file__).parent))

import shut
from asks import Went, plays
from contract import METHODS
from drawn import OF_A_PERSON, Asked, is_slow, of_a_person, request, sequence
from scene import PROLOGUES
from sides import UMASK

if TYPE_CHECKING:
    from collections.abc import Callable

#: The prologues, as often as each is drawn: one with an agent or a flow takes the longest to begin.
OFTEN = ["nothing"] * 3 + ["host"] * 4 + ["chat"] * 2 + ["flow"] * 2 + ["asks"] * 3


@dataclass
class Drawn:
    """One sequence, and what it is asked after."""

    name: str
    prologue: str
    asked: list[Asked]
    together: bool = False
    #: Whether nothing of it may be refused.
    taken: bool = False

    def but(self, asked: list[Asked]) -> Drawn:
        return Drawn(self.name, self.prologue, asked, self.together)

    def told(self) -> dict[str, Any]:
        how = {"name": self.name, "prologue": self.prologue, "together": self.together}
        return {**how, "asked": [one.told() for one in self.asked]}


def drawn(seed: str, many: int, most: int) -> list[Drawn]:
    """Every method by itself, what is never refused, and so many sequences."""
    found = [Drawn(f"{seed}/taken", "asks", of_a_person(), taken=True)]
    chance = random.Random(f"{seed}/alone")  # noqa: S311 -- requests to a test's own daemon
    alone = [request(chance, one, n % 2) for n, one in enumerate([*METHODS] * 2)]
    chance.shuffle(alone)
    # The slow ones of as few daemons as can be.
    alone.sort(key=lambda one: is_slow(one.method))
    for n in range(0, len(alone), 30):
        kind = [*PROLOGUES][n // 30 % len(PROLOGUES)]
        found.append(Drawn(f"{seed}/alone/{n // 30}", kind, alone[n : n + 30]))
    for n in range(many):
        chance = random.Random(f"{seed}/{n}")  # noqa: S311
        kind = chance.choice(OFTEN)
        asked = sequence(chance, most, kind)
        together = n % 3 == 0
        found.append(Drawn(f"{seed}/{n}", kind, asked, together))
    return [one for one in found if one.asked]


def fewest(one: Drawn, still: Callable[[Drawn], bool], tries: int = 60) -> Drawn:
    """The fewest requests of a sequence of which something still holds."""
    size = max(1, len(one.asked) // 2)
    while tries > 0:
        at, shorter = 0, False
        while at < len(one.asked) and tries > 0 and len(one.asked) > 1:
            less = one.but(one.asked[:at] + one.asked[at + size :])
            tries -= 1
            if less.asked and still(less):
                one, shorter = less, True
            else:
                at += size
        if size == 1 and not shorter:
            break
        size = max(1, size // 2)
    return one


def _broken(went: Went) -> set[str]:
    """What was wrong, by what does not depend on when, where or at which step."""
    return {why.partition(": ")[2][:60] or why[:60] for why in went.wrong}


def checked(one: Drawn, *, shrinks: bool) -> tuple[Drawn, list[str], Went]:
    """What a sequence shows to be wrong, and the fewest requests that do."""
    went = plays(one.prologue, one.asked, together=one.together)
    if one.taken:
        went.wrong += [
            f"step {at}: {step.method}: refused with {code}: {why}"
            for at, (step, code, why) in enumerate(
                zip(one.asked, went.answers, went.said, strict=True)
            )
            if code != "ok"
        ]
    if not went.wrong or not shrinks or one.taken:
        return one, went.wrong, went
    wants = next(iter(sorted(_broken(went))))

    def still(less: Drawn) -> bool:
        gone = plays(less.prologue, less.asked, together=less.together)
        return wants in _broken(gone)

    return fewest(one, still), went.wrong, went


def main() -> int:
    parser = argparse.ArgumentParser(prog="chance")
    parser.add_argument("--seed", default="")
    parser.add_argument("--many", type=int, default=90)
    parser.add_argument("--most", type=int, default=12, help="requests of a sequence")
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--again", type=Path, help="a file of sequences that were said")
    parser.add_argument("--whole", action="store_true", help="make no sequence shorter")
    parser.add_argument("--found", type=Path, help="where what is found is kept too")
    asked = parser.parse_args()
    if not shut.can():
        print("skipped: nothing here holds a daemon to its home")
        return 0
    os.umask(UMASK)
    seed = asked.seed or secrets.token_hex(4)
    print(f"seed {seed}", flush=True)
    if asked.again:
        kept = [json.loads(line) for line in asked.again.read_text().splitlines()]
        chosen = [
            Drawn(one["name"], one["prologue"], [Asked(**step) for step in one["asked"]],
                one["together"])
            for one in kept
        ]  # fmt: skip
    else:
        chosen = drawn(seed, asked.many, asked.most)
    began, wrong = time.monotonic(), 0
    codes: Counter[str] = Counter()
    took_in: Counter[str] = Counter()
    slow: Counter[str] = Counter()
    with concurrent.futures.ThreadPoolExecutor(asked.jobs) as pool:
        waiting = [pool.submit(checked, one, shrinks=not asked.whole) for one in chosen]
        for one in concurrent.futures.as_completed(waiting):
            least, whys, went = one.result()
            if went is not None:
                codes.update(went.answers)
                took_in.update(
                    step.method
                    for step, code in zip(least.asked, went.answers, strict=False)
                    if code == "ok" and step.method in OF_A_PERSON
                )
                for step, took in zip(least.asked, went.took, strict=False):
                    slow[step.method] = max(slow[step.method], round(took * 1000))
            if not whys:
                continue
            wrong += 1
            print(f"WRONG {least.name} after {least.prologue}:")
            for why in whys[:8]:
                print(f"  {why}")
            print(f"  asked: {json.dumps(least.told())[:6000]}", flush=True)
            if asked.found:
                with asked.found.open("a") as kept_at:
                    kept_at.write(json.dumps({**least.told(), "wrong": whys}) + "\n")
    print(f"{len(chosen)} sequences, {wrong} wrong, in {time.monotonic() - began:.0f}s; "
        f"answers: {dict(codes.most_common())}; of a person: {dict(took_in)}; "
        f"slowest: {slow.most_common(5)} ms")  # fmt: skip
    return 1 if wrong else 0


if __name__ == "__main__":
    raise SystemExit(main())
