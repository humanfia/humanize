"""Runs flows written for the Python daemon unchanged on both daemons, and compares what came of it.

    python3 packages/hmz-daemon/tests/differential/old_flows.py corpus [NAME...]
    python3 packages/hmz-daemon/tests/differential/old_flows.py drawn 0-99
    python3 packages/hmz-daemon/tests/differential/old_flows.py held 0-99
    python3 packages/hmz-daemon/tests/differential/old_flows.py killed 0-99
    python3 packages/hmz-daemon/tests/differential/old_flows.py show drawn-17

`corpus` is every flow there is in the oracle's commit and in the two releases before it, `drawn`
those of :mod:`olden.drawn` by their seeds, and `held` the same, each killed with its daemon at a
place drawn too, and resumed. `killed` ends each at moments of no place, which no two runs share:
what it comes to once resumed is held to what it comes to on the other side, and never to the
rest. `show` writes out the source of one.

A flow is run by `hmz run` of the side it is on, in a home of its own, with a stand-in for its
agents. What is compared: the exit status, what `hmz run` wrote, the epic's record and journal,
what each agent was told, and every file left. Where a run differs it is played again on both
sides, and is a difference only where neither side ever does what the other did. A budget that
runs out on a busy machine ends a flow at a moment of no place, which looks like one:
`--duration` gives them more seconds. Those that only wait for what never comes have 30 whatever
it says, and are compared by how their budget ends them.

Exit status: 0 where nothing differs, 1 where something does.
"""

from __future__ import annotations

import argparse
import collections
import concurrent.futures
import json
import os
import random
import sys
import time
import traceback
from pathlib import Path
from typing import TYPE_CHECKING, Any

sys.path.insert(0, str(Path(__file__).parent))

from olden import comparing, corpus, drawn, playing
from olden.written import DURATION
from sides import SIDES, UMASK

if TYPE_CHECKING:
    from olden.written import Written

#: How often a flow is played on each side before what differs is held to be no chance.
AGAIN = 3

#: What only the Python daemon refused a flow with, and why that is no refusal to keep.
BETTER = {
    "hmz run: error: 'list' object has no attribute 'name'": (
        "a role that is a list was given an agent of the line's in no way"
    ),
    "hmz run: error: @local/drawn:main has no run to resume here: none saved any progress": (
        "what a flow calls was written down a tenth of a second later, and never where the flow "
        "held its loop up"
    ),
}

#: Doubles of the Python daemon's own tests that look into how that one was made, by the end of
#: their names, which are no flows of `hmz.flows` alone.
INSIDE = {
    "test_pooling.py@test_release_lets_go_of_what_the_flow_made_and_refuses_what_it_was_handed"
    ":made": "asks an environment for the driver object behind it",
    "test_viewing.py:goals": "asks a session for the id the Python daemon's own class had",
    ":derived": "asks an environment for the driver object behind it",
    "test_daemon_runs.py@82:late": "tells the Python daemon's runner by its process's arguments",
}

#: Flows that wait for what nobody here does, and end by their budget alone, by the end of their
#: names.
WAITING = (
    "test_engine.py:waits",
    "test_engine.py:lingers",
    "test_core_exec.py@294:waits",
    "test_core_exec.py@294:stopped",
    "doubles_daemon.py@35:says",
    "doubles_daemon.py@84:waits",
    "doubles_daemon.py@102:measures",
    "test_daemon_runs.py@82:late",
    "test_core_daemon_clients.py@49:waits",
    "test_core_daemon_clients.py@269:starts",
    "test_daemon_aichan_reach.py@39:ai_chan",
    "test_daemon_cli_env.py@33:snaps",
    "test_daemon_env_methods.py@31:two",
    "test_tui_progress.py@33:unbounded",
)
#: The seconds the budget of one of those gives it.
WAITED = 30


def compared(flow: Written, sides: tuple[str, str]) -> dict[str, Any]:
    """How a flow went on both sides, and where that differs."""
    given = flow.given
    tried: tuple[list[Any], list[Any]] = ([], [])
    for _ in range(AGAIN):
        for side, held in zip(sides, tried, strict=True):
            said = playing.played(flow, side, given)
            held.append(said)
        one, other = tried[0][-1], tried[1][-1]
        common = {"name": flow.name, "outcome": playing.outcome(tried[0][0])}
        common["took"] = [round(held[0]["took"], 2) for held in tried]
        whole = [
            comparing.meant({"told": one["told"], "files": one["files"]})
            for one in (one, other)
        ]
        if whole[0] == whole[1]:
            how = "same" if len(tried[0]) == 1 else "chance"
            if common["outcome"].startswith("refused"):
                common["why"] = one["told"].get("ran", {}).get("stderr", "").strip()
            return {**common, "how": how, "tries": len(tried[0])}
        loose = [comparing.loosely(one) for one in whole]
        if loose[0] == loose[1]:
            return {**common, "how": "order", "tries": len(tried[0])}
    sets = [
        [
            comparing.loosely(
                comparing.meant({"told": one["told"], "files": one["files"]})
            )
            for one in held
        ]
        for held in tried
    ]
    if any(one in sets[1] for one in sets[0]):
        return {**common, "how": "chance", "tries": AGAIN}
    found = min(
        (comparing.differences(one, other) for one in sets[0] for other in sets[1]),
        key=len,
    )
    ran = tried[0][0]["told"]
    refused = ran.get("ran", ran.get("resumed", {})).get("stderr", "").strip()
    if refused in BETTER:
        return {**common, "how": "better", "why": BETTER[refused]}
    for name, why in INSIDE.items():
        if flow.name.endswith(name):
            return {**common, "how": "inside", "why": why}
    return {
        **common,
        "how": "DIFFERS",
        "right": playing.outcome(tried[1][0]),
        "at": [one[0] for one in found],
        "said": comparing.shown(found),
    }


def killed(flow: Written, sides: tuple[str, str]) -> dict[str, Any]:
    """How a flow ends that is killed at moments of no place, and resumed."""
    whole = [playing.played(flow, side, flow.given, after=0) for side in sides]
    ends = [{playing.outcome(one)} for one in whole]
    by = random.Random(flow.name)  # noqa: S311 -- the same again of the same name
    told = [f"  {side} whole: {end}" for side, end in zip(sides, ends, strict=True)]
    for _ in range(AGAIN):
        part = by.uniform(0.05, 1)
        for side, first, found in zip(sides, whole, ends, strict=True):
            said = playing.played(flow, side, flow.given, after=part * first["took"])
            resumed = said["told"]["resumed"]
            last = resumed["stderr"].strip().rpartition("\n")[2]
            # The words of params refused are meant to differ, those of nothing to go on with not.
            end = last if "no run to resume" in last else playing.outcome(said)
            told.append(
                f"  {side} at {part:.2f}: {playing.outcome(said)}: {last[:300]}"
            )
            if said["broken"]:
                told.append(f"  {said['broken']}")
                return {"name": flow.name, "how": "BROKE", "said": "\n".join(told)}
            # One that was over before it was to be killed is none to compare.
            if said["told"]["cut"]:
                found.add(end)
    common = {"name": flow.name, "outcome": playing.outcome(whole[0])}
    common["took"] = [round(one["took"], 2) for one in whole]
    if ends[1] <= ends[0]:
        return {**common, "how": "same"}
    return {**common, "how": "DIFFERS", "said": "\n".join(told)}


def _safely(flow: Written, sides: tuple[str, str], *, dies: bool) -> dict[str, Any]:
    try:
        return (killed if dies else compared)(flow, sides)
    except Exception:  # noqa: BLE001 -- whatever broke is said, and the other flows go on
        return {"name": flow.name, "how": "BROKE", "said": traceback.format_exc()}


def chosen_by_name(name: str) -> Written:
    kind, _, seed = name.partition("-")
    if kind in {"drawn", "held"} and seed.isdigit():
        return drawn.drawn(int(seed), holds=kind == "held")
    (found,) = [one for one in corpus.gathered() if one.name == name]
    return found


def chosen(what: str, names: list[str]) -> list[Written]:
    """The flows asked for: of the corpus by a part of their names, or of seeds, as `5` or `0-9`."""
    if what == "corpus":
        return [
            one
            for one in corpus.gathered()
            if not names or any(name in one.name for name in names)
        ]
    seeds: list[int] = []
    for one in names or ["0-99"]:
        first, _, last = one.partition("-")
        seeds += range(int(first), int(last or first) + 1)
    return [drawn.drawn(one, holds=what != "drawn") for one in seeds]


def main() -> int:
    parser = argparse.ArgumentParser(prog="old_flows")
    parser.add_argument("what", choices=["corpus", "drawn", "held", "killed", "show"])
    parser.add_argument(
        "names", nargs="*", help="what is in the names of those to be run"
    )
    parser.add_argument("--left", choices=SIDES, default="python")
    parser.add_argument("--right", choices=SIDES, default="rust")
    parser.add_argument("--shard", default="1/1", help="the which of how many")
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument(
        "--duration",
        type=int,
        default=DURATION,
        help="the seconds the budget of each flow gives it, more where the machine is busy",
    )
    parser.add_argument("--out", type=Path, help="where each result is written")
    asked = parser.parse_args()
    os.umask(UMASK)
    if asked.what == "show":
        for one in asked.names:
            found = chosen_by_name(one)
            print(f"# {found.flow} {found.task!r} {found.given}")
            for at, text in found.files.items():
                print(f"# {at}\n{text}")
        return 0
    nth, of = map(int, asked.shard.split("/"))
    flows = chosen(asked.what, asked.names)[nth - 1 :: of]
    flows = [
        one.lasting(WAITED if one.name.endswith(WAITING) else asked.duration)
        for one in flows
    ]
    # First, since each takes as long as is waited for at all: last, all the rest would be done.
    flows.sort(key=lambda one: not one.name.endswith(WAITING))
    print(f"{len(flows)} flows", flush=True)
    began = time.monotonic()
    counts: collections.Counter[str] = collections.Counter()
    outcomes: collections.Counter[str] = collections.Counter()
    sides = (asked.left, asked.right)
    with concurrent.futures.ThreadPoolExecutor(asked.jobs) as pool:
        dies = asked.what == "killed"
        todo = [pool.submit(_safely, one, sides, dies=dies) for one in flows]
        for done in concurrent.futures.as_completed(todo):
            said = done.result()
            counts[said["how"]] += 1
            outcomes[said.get("outcome", "?")] += 1
            took = "/".join(map(str, said.get("took", [])))
            print(f"{said['how']:8}{said['name']}  {said.get('outcome', '')} {took}")
            if said.get("why"):
                print(f"    {said['why'][-300:]}")
            if said.get("said"):
                print(said["said"], flush=True)
            if asked.out:
                asked.out.mkdir(parents=True, exist_ok=True)
                with (asked.out / "results.jsonl").open("a") as at:
                    at.write(json.dumps(said) + "\n")
    print(f"{dict(counts)} {dict(outcomes)} in {time.monotonic() - began:.0f} s")
    return 1 if counts["DIFFERS"] or counts["BROKE"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
