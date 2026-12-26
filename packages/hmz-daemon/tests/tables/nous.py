"""Writes `nous.json`: what the Python daemon's own nous come to, over books made at random.

Run on a checkout of the Python daemon, with a home of its own, by the Python that has it
installed: `python nous.py [cases] > nous.json`. `src/nous/tests.rs` holds the Rust one to it, and
to what `python nous.py day > nous_day.json` writes of a day of turns.

Books, walks, routes, efforts and waits are the Python daemon's own functions. Only the
loop of a turn's tries at one concrete nous, which there is part of an open session, is written
out here again (:func:`turn`).
"""

import bisect
import json
import random
import re
import sys
from collections.abc import Iterator, Sequence
from types import SimpleNamespace
from typing import Any

from hmz.coganchor import backends, nous
from hmz.coganchor._internal.model import nous as model

SEED = 20260909
HARNESSES = ("claude", "codex", "pi", "kimi", "agy")
POLICIES = [one.name for one in model.POLICIES]
STRATEGIES = [one.name for one in nous.strategies()]
FAULTS = [*backends.FAULTS, ""]


#: A graph in every shape one is written in, and in some it is not.
SHAPES: list[object] = [
    None, "", [], "claude/m", ["claude/m"], ["a", "b", "c"], [1, "b"], 5, True, {},
    {"nodes": 3}, {"nodes": [3, "x"]}, {"nodes": {}}, {"nodes": {"a": 1}},
    {"start": "", "nodes": {"b": {"use": "x"}, "a": {"use": "y", "next": ""}}},
    {"start": "a", "nodes": {"a": {"use": "x", "next": "b"}, "b": {"use": "y"}}},
    {"start": "b", "nodes": {"a": {"use": "x", "next": "b"}, "b": {"use": "y"}}},
    {"start": "a", "nodes": {"a": {"use": "x", "on": {"*": "b", "spent": "c"}, "next": "c"}}},
    {"start": "a", "nodes": {"a": {"use": "x", "on": {"spent": "b"}}, "b": {"use": "y"}}},
    {"start": "a", "nodes": {"a": {"use": "x", "on": "b"}}},
    {"nodes": [{"id": "a", "use": "x"}, {"id": 2, "use": "y"}, {"id": "a", "use": "z"}, 4]},
    {"nodes": {"a": {"balance": "cost", "among": {"x": 2, "y": 0, "z": "3", "w": "many"}}}},
    {"nodes": {"a": {"balance": "cost", "among": ["x", {"nous": "y", "weight": 4}, {}, "x"]}}},
    {"nodes": {"a": {"balance": "cost", "among": "x", "spread": "2"}}},
    {"nodes": {"a": {"use": "x", "balance": "cost", "among": ["y"], "spread": -3}}},
    {"nodes": {"a": {"balance": "cost", "among": {"x": 1.9}, "spread": 2.7}}},
]  # fmt: skip


class Draws:
    """Stands in for `random` in the Python daemon: numbers anybody can draw again."""

    def __init__(self, seed: int) -> None:
        self.held = seed

    def random(self) -> float:
        self.held = (self.held * 6364136223846793005 + 1442695040888963407) % 2**64
        return (self.held >> 11) / 2**53

    def uniform(self, low: float, high: float) -> float:
        return low + (high - low) * self.random()

    def choices(self, among: Sequence[Any], weights: Sequence[int]) -> list[Any]:
        upto = [sum(weights[: at + 1]) for at in range(len(weights))]
        drawn = self.random() * (upto[-1] + 0.0)
        return [among[bisect.bisect(upto, drawn, 0, len(among) - 1)]]


class Clock:
    """Stands in for `time` in the Python daemon."""

    now = 1000.0

    def monotonic(self) -> float:
        return self.now


class Prices:
    """Stands in for a price list: `m` is dearer than `n`, and nothing else has a price."""

    def price(self, named: str) -> Any:
        dollars = {"m": 3.0, "n": 1.0}.get(named)
        if dollars is None:
            return None
        return SimpleNamespace(per_million={"input": dollars, "output": 4 * dollars})


class Made:
    """Draws books, turns and the names in them."""

    def __init__(self, seed: int) -> None:
        self.any = random.Random(seed)  # noqa: S311 -- a table, not a key

    def concrete(self) -> str:
        cli = self.any.choice(HARNESSES[:3] if self.any.random() < 0.8 else HARNESSES)
        account = self.any.choice(["", "", "", "@work"])
        effort = self.any.choice(["", "", ":high", ":low", ":max", ":auto", ":off"])
        return f"{cli}{account}/{self.any.choice(['m', 'n', 'x:y'])}{effort}"

    def name(self, below: int) -> str:
        if below and self.any.random() < 0.45:
            return f"v{self.any.randrange(below)}"
        return self.concrete()

    def odd(self, below: int) -> str:
        """A name now and then no nous has."""
        if self.any.random() < 0.02:
            return self.any.choice(
                ["v9", "nobody/m", "claude", "a b", "x=claude/m", ""]
            )
        return self.name(below)

    def node(self, at: int, ids: list[str], below: int) -> dict[str, Any]:
        node: dict[str, Any] = {}
        if self.any.random() < 0.55:
            node["use"] = self.odd(below)
        else:
            many = self.any.randint(1, 4)
            node["balance"] = self.any.choice(STRATEGIES)
            node["among"] = {
                self.odd(below): self.any.randint(1, 4) for _ in range(many)
            }
            if self.any.random() < 0.4:
                node["spread"] = self.any.randint(0, 3)
        onward = ids[at + 1 :]
        if self.any.random() < 0.02:
            onward = ids
        edges = {}
        if onward:
            if self.any.random() < 0.85:
                edges["*"] = onward[0]
            for _ in range(self.any.randint(0, 2)):
                edges[self.any.choice(FAULTS[:-1])] = self.any.choice(onward)
        if edges:
            node["on"] = edges
        return node

    def graph(self, below: int) -> object:
        if self.any.random() < 0.35:
            return [self.odd(below) for _ in range(self.any.randint(1, 3))]
        ids = [f"n{at}" for at in range(self.any.randint(1, 4))]
        nodes = {id_: self.node(at, ids, below) for at, id_ in enumerate(ids)}
        return {"start": ids[0], "nodes": nodes}

    def row(self, below: int, *, virtual: bool) -> dict[str, Any]:
        row: dict[str, Any] = {
            "tries": self.any.choice([0, 0, 1, 2, 3]),
            "policy": self.any.choice(POLICIES),
            "timeout": self.any.choice([0, 0, 0, 5, 20, 90, 300]),
        }
        if virtual:
            row["graph"] = self.graph(below)
        if self.any.random() < (0.3 if virtual else 0.4):
            row["then"] = self.graph(below)
        return row

    def book(self) -> dict[str, Any]:
        rows: dict[str, Any] = {}
        for at in range(self.any.randint(1, 5)):
            rows[f"v{at}"] = self.row(at, virtual=True)
        for _ in range(self.any.randint(0, 4)):
            # A `then` of a concrete nous may name a virtual one that comes back to it.
            rows[self.concrete()] = self.row(
                self.any.choice([0, 0, 0, 5]), virtual=False
            )
        return rows


def refused(does: Any) -> Any:
    try:
        return does()
    except (TypeError, ValueError) as why:
        return {"refused": str(why)}


def shown(one: model.Nous) -> dict[str, Any]:
    return {
        "name": one.name,
        "virtual": one.virtual,
        "tries": one.tries,
        "policy": one.policy,
        "timeout": one.timeout,
        "graph": model.shown(one.graph),
        "then": model.shown(one.then),
    }


def shape(said: object) -> Any:
    graph = model.graph_of(said)
    return graph and {"shown": model.shown(graph), "written": model.written(graph)}


class Settings:
    """Stands in for the settings file: what is written is read back."""

    def __init__(self, held: dict[str, Any]) -> None:
        self.held = held

    def read(self) -> dict[str, Any]:
        return self.held

    def changes(self, change: Any) -> None:
        held = json.loads(json.dumps(self.held))
        change(held)
        self.held = held


def books(made: Made) -> Iterator[dict[str, Any]]:
    """What a book is read as, and what a change to it comes to."""
    rows = made.book()
    settings = Settings({"nous": rows})
    nous.settings = settings
    names = [*rows, "v9", made.concrete()]
    name = made.any.choice(names)
    said = made.row(5, virtual=("/" not in name) != (made.any.random() < 0.05))
    what = made.any.choice(["set", "set", "set", "clear", "rename"])
    to = made.any.choice(["w", "w", "v1", "claude", "a b"])
    read = [shown(one) for one in nous.every()]

    def changes() -> Any:
        if what == "set":
            nous.put(
                model.Nous(
                    name,
                    said["tries"],
                    said["policy"],
                    said["timeout"],
                    model.graph_of(said.get("graph")),
                    model.graph_of(said.get("then")),
                )
            )
        elif what == "clear":
            if not nous.clear(name):
                return None
        else:
            nous.renamed(name, to)
        return settings.held["nous"]

    yield {
        "rows": rows,
        "read": read,
        "what": what,
        "name": name,
        "said": said,
        "to": to,
        "made": refused(changes),
    }


def turn(
    made: Made, clock: Clock, root: str, memo: dict[str, str], ruled: Any
) -> dict[str, Any]:
    """One turn: what came of each go, and what the turn did next."""
    working = made.any.choice([0.0, 0.1, 0.3])
    walk = nous.Walk(
        root, memo=memo, rules=ruled, prices=Prices(), clock=clock.monotonic
    )
    gone: list[list[Any]] = []
    steps: list[list[Any]] = []
    answer = nous.answers("")
    step = walk.next()
    while step is not None:
        if isinstance(step, nous.Wait):
            again = re.fullmatch(r"(\S+) failed; .* \((\d+) of (\d+)\)", step.about)
            assert again is not None
            name, taken, goes = again.groups()
            steps.append(["wait", step.seconds, [name, int(taken), int(goes)]])
            clock.now += step.seconds
            step = walk.next(answer.fault)
            continue
        steps.append(["take", step.nous])
        if made.any.random() < 0.1:
            gone.append(["skipped", 0, 0])
            step = walk.next(answer.fault or "missing", skipped=True)
            continue
        names = (*walk.picks(), step.nous)
        nous.started(names)
        since, tokens, attempt, fault = clock.now, 0, 1, None
        while True:
            lasting = made.any.choice([0, 0.25, 1, 4, 30])
            spent = made.any.choice([0, 0, 100, 5000])
            clock.now += lasting
            tokens += spent
            if made.any.random() < working:
                gone.append([None, lasting, spent])
                fault = None
                break
            fault = made.any.choice(FAULTS)
            gone.append([fault, lasting, spent])
            answer = nous.answers(fault)
            goes = 0 if answer.held else max(step.rule.tries, answer.tries)
            if attempt > goes:
                break
            attempt += 1
            waiting = max(
                nous.waits(step.rule.policy, attempt),
                nous.waits(answer.policy, attempt) if answer.policy else 0.0,
                answer.least,
            )
            if (
                step.rule.timeout and clock.now - since + waiting > step.rule.timeout
            ) or (step.deadline is not None and clock.now + waiting > step.deadline):
                break
            steps.append(["wait", waiting, [attempt - 1, goes]])
            clock.now += waiting
            steps.append(["take", step.nous])
        nous.finished(names, clock.now - since, tokens, fault)
        if fault is None:
            walk.landed()
            steps.append(["landed"])
            break
        step = walk.next(fault)
    else:
        steps.append(["spent"])
    return {"gone": gone, "steps": steps}


def walks(made: Made, seed: int) -> dict[str, Any]:
    """The turns of three conversations of one root, one process having seen all of them."""
    rows = made.book()
    nous.settings = Settings({"nous": rows})
    ruled = nous.book()
    nous._SEEN = type(nous._SEEN)()  # noqa: SLF001
    clock, nous.random = Clock(), Draws(seed)
    nous.time = clock
    roots = [*(one for one in ruled if "/" not in one), made.concrete()]
    root = nous.reads(
        roots[0] if made.any.random() < 0.1 else made.any.choice(roots[-3:])
    )
    own = refused(lambda: nous.entry(root, ruled))
    found = {
        "rows": rows,
        "seed": seed,
        "root": root,
        "entry": own,
        "reachable": refused(lambda: list(nous.reachable(root, ruled))),
        "turns": [],
    }
    if isinstance(own, str):
        memos: list[dict[str, str]] = [{}, {}]
        for _ in range(4):
            whose = made.any.randrange(len(memos))
            said = turn(made, clock, root, memos[whose], ruled)
            found["turns"].append({"conversation": whose, **said})
    return found


def busy(made: Made, seed: int) -> dict[str, Any]:
    """Turns under way at once, one of which begins or ends at a time."""
    rows = made.book()
    among = {
        name: made.any.randint(1, 2) for name in ("claude/m", "codex/m", "pi/n", "v0")
    }
    rows["busy"] = {
        "graph": {"nodes": {"a": {"balance": "least-busy", "among": among}}}
    }
    nous.settings = Settings({"nous": rows})
    ruled = nous.book()
    nous._SEEN = type(nous._SEEN)()  # noqa: SLF001
    clock, nous.random = Clock(), Draws(seed)
    nous.time = clock
    begun: list[Any] = []
    events: list[list[Any]] = []

    def goes(at: int, step: Any) -> str:
        if step is None:
            begun[at] = None
            return ""
        names = (*begun[at][0].picks(), step.nous)
        nous.started(names)
        begun[at] = (begun[at][0], names)
        return step.nous

    for _ in range(12):
        going = [at for at, one in enumerate(begun) if one]
        if not going or made.any.random() < 0.6:
            walk = nous.Walk(
                "busy", rules=ruled, prices=Prices(), clock=clock.monotonic
            )
            begun.append((walk, ()))
            events.append(["begins", goes(len(begun) - 1, walk.next())])
            continue
        at, how = made.any.choice(going), made.any.choice(["landed", "cut", "refused"])
        walk, names = begun[at]
        nous.finished(names, 0.0, 0, "refused" if how == "refused" else None)
        if how != "refused":
            begun[at] = None
            events.append([how, at])
            continue
        step = walk.next("refused")
        while isinstance(step, nous.Wait):
            step = walk.next("refused")
        events.append([how, at, goes(at, step)])
    return {"rows": rows, "seed": seed, "events": events}


def efforts(made: Made) -> dict[str, Any]:
    """What the effort of an agent on one harness is on another."""
    was, now = made.any.choice([*HARNESSES, None]), made.any.choice(HARNESSES)
    ladder = {rung for one in HARNESSES for rung in backends.named(one).efforts}
    words = ["", "auto", "swarmhigh", "nope", "off", "none", *sorted(ladder)]
    pin, role = made.any.choice(["", "", "auto", "high"]), made.any.choice(words)
    before = backends.named(was) if was else None
    level = nous.routed(before, backends.named(now), pin, role)
    return {"was": was, "now": now, "pin": pin, "role": role, "level": level}


#: The hours in which each account of a day answers that it is out of its limit.
LIMITED = {
    "claude@a/m": [[2, 7], [12.5, 17.5]],
    "claude@b/m": [[5, 10], [23, 25]],
    "claude@c/n": [[6, 6.5]],
}


def day(how: str, seed: int) -> dict[str, Any]:
    """A day and an hour of turns that `how` picks an account for, each limited for hours of it."""
    made = random.Random(seed)  # noqa: S311
    among = dict(zip(LIMITED, (3, 2, 1), strict=True))
    rows = {"day": {"graph": {"nodes": {"a": {"balance": how, "among": among}}}}}
    nous.settings = Settings({"nous": rows})
    ruled = nous.book()
    nous._SEEN = type(nous._SEEN)()  # noqa: SLF001
    clock, nous.random = Clock(), Draws(seed)
    nous.time, clock.now = clock, 0.0
    memos: list[dict[str, str]] = [{}, {}, {}]
    turns: list[list[Any]] = []
    while clock.now < 25 * 3600:
        idle = made.choice([0, 0, 5, 29, 61, 400, 1800])
        clock.now += idle
        whose, anew = made.randrange(len(memos)), made.random() < 0.3
        # A new conversation, which has landed nowhere.
        if anew:
            memos[whose].clear()
        walk = nous.Walk(
            "day",
            memo=memos[whose],
            rules=ruled,
            prices=Prices(),
            clock=clock.monotonic,
        )
        goes: list[list[Any]] = []
        step = walk.next()
        while step is not None:
            names = (*walk.picks(), step.nous)
            nous.started(names)
            since, spent = clock.now, 0
            for attempt in (1, 2):
                if attempt > 1:
                    # Drawn, as a turn draws it, though the wait is the answer's own.
                    waits = nous.waits(step.rule.policy, attempt)
                    clock.now += max(waits, nous.answers("throttled").least)
                hour = clock.now / 3600
                limited = any(a <= hour < b for a, b in LIMITED[step.nous])
                lasting, tokens = (
                    (1, 0) if limited else (made.choice([2, 20, 90]), 1000)
                )
                clock.now += lasting
                spent += tokens
                goes.append([step.nous, lasting, tokens, not limited])
                if not limited:
                    break
            fault = "throttled" if limited else None
            nous.finished(names, clock.now - since, spent, fault)
            if fault is None:
                walk.landed()
                break
            step = walk.next(fault)
        turns.append([idle, whose, anew, goes])
    return {"how": how, "seed": seed, "rows": rows, "turns": turns}


def main() -> None:
    if sys.argv[1:] == ["day"]:
        days = [day(how, seed) for seed, how in enumerate(STRATEGIES)]
        json.dump(days, sys.stdout, separators=(",", ":"))
        sys.stdout.write("\n")
        return
    cases = int(sys.argv[1]) if len(sys.argv) > 1 else 40
    made = Made(SEED)
    # Of several names nobody wrote down, the Python daemon says whichever its set holds first.
    named = model.names_of
    model.names_of = lambda one: sorted(named(one))
    owed = ("fault", "tries", "held", "policy", "least")
    answers = [
        {name: getattr(nous.answers(fault), name) for name in owed} for fault in FAULTS
    ]
    waits = []
    for policy in POLICIES:
        for attempt in [*range(9), 40, 66, 5000]:
            nous.random = Draws(attempt)
            waits.append([policy, attempt, nous.waits(policy, attempt)])
    spelled = [
        "claude/m",
        " claude/m:auto ",
        "claude/x:y",
        "claude/x:y:auto",
        "claude/x: y",
    ]
    spelled += [
        "claude/a=b",
        "r=claude/m",
        "claude@w/m:high",
        "claude@/m",
        "claude/m:7",
        "v1",
    ]
    spelled += [
        "claude/g[context=1m,fast=false]",
        "claude/m,codex/m",
        "claude",
        "kimi-code/m",
    ]
    spelled += [
        "no way",
        "1a",
        "nobody/m",
        "",
        "/m",
        "claude/",
        "r[1]=claude/m",
        "a.b-c_d",
        "é",
    ]
    spelled += [
        "claude:high",
        "claude /m",
        "claude @ w / m",
        "9=claude/m",
        "x y=claude/m",
    ]
    profiles = {}
    for name in HARNESSES:
        one = backends.named(name)
        profiles[name] = {
            "aliases": list(one.aliases),
            "efforts": list(one.efforts),
            "beyond": list(one.beyond),
            "swarms": one.swarms,
        }
    table = {
        "profiles": profiles,
        "answers": answers,
        "waits": waits,
        "reads": [[said, nous.reads(said)] for said in spelled],
        "graphs": [[said, refused(lambda said=said: shape(said))] for said in SHAPES],
        "books": [one for _ in range(cases) for one in books(made)],
        "walks": [walks(made, seed) for seed in range(cases)],
        "efforts": [efforts(made) for _ in range(cases)],
        "busy": [busy(made, seed) for seed in range(cases // 2)],
    }
    json.dump(table, sys.stdout, separators=(",", ":"), ensure_ascii=False)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
