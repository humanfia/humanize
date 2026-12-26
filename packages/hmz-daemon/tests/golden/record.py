"""Records what the Python daemon made of the inputs here, for the tests of `src/` that read it.

    TZ=America/New_York target/oracle/.venv/bin/python packages/hmz-daemon/tests/golden/record.py

`target/oracle` is the worktree `tests/differential/__main__.py` says how to make.
"""

from __future__ import annotations

import datetime
import json
import os
import random
import sys
import tempfile
import time
import warnings
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import dateparser

from hmz.coganchor import backends, prices
from hmz.daemon import hosts
from hmz.runtime import epic as epics
from hmz.runtime.doing.epics import Epics, transcribed
from hmz.runtime.tracing import chrome, timeline
from hmz.runtime.tracing.profile import Process, Sample, Thread
from hmz.runtime.tracing.session import Action, Session
from hmz.runtime.watching import tally
from hmz.runtime.watching.following import Following
from hmz.runtime.watching.tally import Tally

warnings.filterwarnings("ignore")

HERE = Path(__file__).parent
NOW = datetime.datetime(2026, 3, 9, 10, 20, 30, 123456)  # noqa: DTZ001 -- local
T0 = 1_767_225_600.0

READ = """\
2026-01-01T00:00:50+00:00|2026-01-01T00:10:00Z|2026-01-01|2026-01-01 14:30|2026-01-01T14:30
2026-01-01 14:30:05|2026-01-01 14:30:05.123456|2026-01-01T14:30:05.123456789Z
2026-01-01T14:30:05+0200|2026-01-01T14:30:05 +02:00|2026-01-01 14:30 UTC|2026-01-01 14:30 GMT
2026-01-01 2pm|2026-01-01 2:30 PM|2026-01-01 2:30pm|2026/01/01|2026/01/01 14:30|2026.01.01
2026-1-1|2026-1-1 4:05|2026-02-30|2026-01-01T25:00|2026-00-01|0000-01-01|2026-08-01T14:30
2026-03-08T02:30|2026-11-01T01:30|on 2026-01-01|2026-01-01 at 14:30|2026-01-01, 14:30
2026-01-01T14:30:00-05:00|2026-01-01T14:30:00.5+05:30|2026-01-01 14:30:00 +0530
2026-01-01  14:30|2026-01-01 T14:30|2026-01-01t14:30z|2026-01-01T14|2026-01-01 14
2026-01-01T14:30:05,5|2026-01-01 noon|2026-01-01 at midnight|20260101|20260101T000000Z
01:30|14:30|14:30:05|14:30:05.5|2:30 pm|2:30pm|2pm|2 pm|12am|12pm|0:05|25:00|24:00|14:60|0pm
13pm|2:30 a.m.|2:30 p.m.|12:30am|12:30 pm|2:30:05 pm|2:5|noon|midnight|at 14:30
now|Now| now |just now|today|yesterday|tomorrow|day before yesterday|the day before yesterday
day after tomorrow|yesterday 14:30|yesterday at 14:30|yesterday at 2pm|Yesterday, 14:30
yesterday at noon|today at 9am|today 09:00|tomorrow at 9:00|14:30 yesterday
day before yesterday 9:00|the day before yesterday at 9:00|last week at 10:00
2 hours ago|an hour ago|a hour ago|one hour ago|1 hour ago|1h ago|2h ago|30m ago|30 min ago
30 mins ago|30 minutes ago|90 seconds ago|90 secs ago|90s ago|1h30m ago|1h 30m ago
1 hour 30 minutes ago|1 hour and 30 minutes ago|1 hour, 30 minutes and 5 seconds ago
1.5 hours ago|1.5h ago|0.5 minutes ago|1.5 days ago|1.5 weeks ago|1.5 months ago|1.5 years ago
2 days ago|2d ago|2 days ago at 14:30|2 days ago 14:30|2 days, 14:30|a day ago|a week ago
2 weeks ago|2w ago|two weeks ago|2 weeks 3 days ago|1 day, 2 hours ago|1 day 2 hours ago
last week|last month|last year|this week|this month|this year|next week|next month|next year
a month ago|1 month ago|2 mo ago|1mo|13 months ago|31 months ago|a year ago|2 years ago|1y ago
1 yr ago|1 decade ago|in 2 hours|in an hour|in 5 minutes|in 1 week|in 3 days at 10:00
in 1h30m|in 90s|2 hours|2 hours, 5 minutes|30 minutes|5m|1h|2d|1 week|1w|5 min|5 mins
2 hours from now|2 days from now at 9:00|two hours ago|eleven days ago|twelve hours ago
0 days ago|2 hr ago|2 hrs ago|2hours ago|9999999 days ago|1 HOUR AGO
1767225600|1767225600123|1767225600123456|176722560|99999999999|-1767225600
sometime|not a time at all|gibberish xyz|half an hour ago|twenty minutes ago|a few minutes ago
1 fortnight ago|1 ms ago|moments ago|right now|last monday||at|ago ago|10 parsecs ago
"""


def when() -> None:
    settings: Any = {"RETURN_AS_TIMEZONE_AWARE": True, "RELATIVE_BASE": NOW}
    lines = []
    for said in READ.replace("\n", "|").split("|")[:-1]:
        at = dateparser.parse(said, settings=settings)
        lines.append(f"{said}\t{at.timestamp() if at else '-'}\n")
    (HERE / "when.tsv").write_text("".join(lines))


WORDS = (
    "make",
    "é · ü",
    "a\nb  c",
    "日本語",
    '"q"',
    "x" * 130,
    "",
    "main",
    "tab\there",
)
MODELS = ("opus", "gpt-x", None, 7)


def times(rng: random.Random, long: int) -> tuple[float, float]:
    step = rng.choice((1.0, 0.25, 1e-6, 1 / 3))
    start = T0 + rng.randrange(long) * step
    return start, start + rng.choice((0, rng.randrange(long))) * step


def args(rng: random.Random) -> dict[str, Any]:
    said: dict[str, Any] = {}
    if rng.random() < 0.5:
        said["prompt"] = rng.choice(WORDS)
    if rng.random() < 0.4:
        said["usage"] = rng.choice(
            (
                {"input_tokens": 5, "output_tokens": 2.9, "input": 1},
                {"input": True, "prompt_tokens": 3, "output": "4"},
                {"inputOther": 11, "candidatesTokenCount": 13},
                "none",
            )
        )
    if rng.random() < 0.4:
        said["model"] = rng.choice(MODELS)
    if rng.random() < 0.2:
        said |= {
            "at": "over",
            "session": "written",
            "n": 1e-07,
            "m": [1.0, None, {"a": 2**40}],
        }
    return said


def sessions(rng: random.Random) -> list[Session]:
    held = []
    for at in range(rng.randrange(7)):
        parent = f"cli:s{rng.randrange(8)}" if rng.random() < 0.5 else None
        kinds = ("turn", "llm", "tool", "message", "event")
        actions = [
            Action(
                rng.choice(WORDS),
                rng.choice(kinds),
                *times(rng, 40),
                args(rng),
                f"cli:s{rng.randrange(8)}" if rng.random() < 0.2 else None,
            )
            for _ in range(rng.randrange(8))
        ]
        model = rng.choice(MODELS)
        held.append(
            Session(
                key=f"cli:s{at}",
                backend=rng.choice(("cli", "other")),
                ident=f"s{at}",
                label=rng.choice(
                    ("main", "", "explore · one", "explore · two", "plan")
                ),
                title=rng.choice(WORDS),
                parent=parent,
                agent=rng.choice(("ada · opus", "bob", "cli · gpt-x · high")),
                args={"cwd": "/w"} | ({} if model is None else {"model": model}),
                actions=actions,
            )
        )
    return held


def programs(rng: random.Random) -> list[Process]:
    held = []
    for _ in range(rng.randrange(5)):
        began, ended = times(rng, 60)
        pid = rng.randrange(100, 106)
        threads = tuple(
            Thread(tid, *times(rng, 60), rng.randrange(4000) / 1600)
            for tid in range(pid, pid + rng.randrange(3))
        )
        argv = ("make", "-j 2", "é")[: rng.randrange(4)]
        ppid = rng.randrange(98, 106)
        held.append(Process(pid, ppid, rng.choice(WORDS), argv, began, ended, threads))
    return held


def samples(rng: random.Random) -> list[Sample]:
    held, at = [], T0 + rng.random()
    for _ in range(rng.choice((0, 0, 9))):
        dt = rng.choice((0.001, 0.5, 1 / 3))
        stack = tuple(rng.choice("ab") + " f.py:1" for _ in range(rng.randrange(1, 5)))
        held.append(Sample(at, dt, stack))
        at += dt + rng.choice((0, 0, 0, 1e-7, 0.25))
    return held


def iso(rng: random.Random) -> str:
    at = datetime.datetime.fromtimestamp(times(rng, 60)[0], datetime.UTC)
    return rng.choice(
        (at.isoformat(), at.isoformat(), at.isoformat().replace("+00:00", "Z"), "")
    )


def calls(rng: random.Random, deep: int = 2) -> list[SimpleNamespace]:
    return [
        SimpleNamespace(
            flow=rng.choice(("review", "loop")),
            task=rng.choice(WORDS),
            record=f"epic.f_{rng.randrange(10**6)}.jsonl",
            began=iso(rng),
            ended=iso(rng),
            how=rng.choice(("done", "failed", "")),
            calls=calls(rng, deep - 1),
        )
        for _ in range(rng.randrange(3) if deep else 0)
    ]


def epic(rng: random.Random, called: list[SimpleNamespace]) -> SimpleNamespace:
    records = ["epic.jsonl", *(one.record for one in called)]
    return SimpleNamespace(
        name="20260101T000000.000000Z-abcdef",
        flow=rng.choice(("ship", "")),
        task=rng.choice(WORDS),
        began=iso(rng),
        ended=iso(rng),
        how=rng.choice(("done", "failed", "")),
        sessions=[
            SimpleNamespace(
                ident=f"s{rng.randrange(8)}",
                agent=rng.choice(("ada", "bob", "coder")),
                record=rng.choice(records),
            )
            for _ in range(rng.randrange(6))
        ],
        agents=[
            SimpleNamespace(agent="coder", name=rng.choice(("ada", ""))),
            SimpleNamespace(agent="tester", name=rng.choice(("bob", "ada"))),
        ],
    )


def plain(one: Any) -> Any:
    """An input as the test reads it: members by name."""
    if isinstance(one, (Session, Action, SimpleNamespace)):
        return {key: plain(value) for key, value in vars(one).items()}
    if hasattr(one, "_asdict"):
        return {key: plain(value) for key, value in one._asdict().items()}
    if isinstance(one, (list, tuple)):
        return [plain(each) for each in one]
    return one


def traces(many: int) -> None:
    lines = []
    for seed in range(many):
        rng = random.Random(seed)  # noqa: S311 -- the same every time
        held, ran, python = sessions(rng), programs(rng), samples(rng)
        called = calls(rng)
        of = epic(rng, called)
        names = tuple(f"s{at}" for at in range(rng.randrange(7)))
        drawn = chrome.build(held, None, names, ran, python)
        laid = timeline.build(held, ran=of, calls=called, profiled=ran, sampled=python)
        some = range(0, len(laid.details), 3)
        case = {
            "sessions": plain(held),
            "programs": plain(ran),
            "samples": plain(python),
            "epic": plain(of),
            "calls": plain(called),
            "names": names,
            "chrome": json.dumps(drawn, ensure_ascii=False),
            "transcribed": json.dumps(transcribed(drawn), ensure_ascii=False),
            "timeline": json.dumps(laid.document, ensure_ascii=False),
            "spans": [json.dumps(laid.span(at), ensure_ascii=False) for at in some],
        }
        lines.append(json.dumps(case, ensure_ascii=False, separators=(",", ":")) + "\n")
    (HERE / "traces.jsonl").write_text("".join(lines))


PLACES = (
    "sessions/cli",
    "",
    "/data/hmz/epics/w/other/sessions/cli",
    "/home/me/.cli",
    "../up",
)
PLACES += (
    "epic.f_1.jsonl/x",
    "./sessions/cli",
    "sessions/cli/",
    ".",
    "/data/hmz/x/elsewhere",
)


def event(rng: random.Random, at: int) -> dict[str, Any] | str:
    """A line of an epic's record, now and then one that is not as it should be."""
    said: dict[str, Any] = {"at": f"2026-01-01T00:00:{at:02}+00:00"}
    record = f"epic.f_{rng.randrange(4)}.jsonl"
    odd = rng.random() < 0.15
    match rng.randrange(8):
        case 0 | 1 | 2:
            said |= {
                "event": "opened",
                "agent": rng.choice(("ada", "bob")),
                "backend": rng.choice(("cli", "other", "a/b" if odd else "cli")),
                "provider": "local",
                "session": rng.choice(("s1", "s2", "a/b", "" if odd else "s3")),
                "name": rng.choice(
                    ("ada-cli-s1", 5 if odd else "n", "n*" if odd else "n")
                ),
                "where": rng.choice(PLACES),
            }
            if odd and rng.random() < 0.3:
                del said["at"]
        case 3 | 4:
            said |= {"event": "called", "flow": "f", "task": "t", "epic": record}
        case 5:
            said |= {"event": "returned", "flow": "f", "epic": record}
        case 6:
            return (
                rng.choice(("", "[1]", "{torn")) if odd else {"event": "saved", **said}
            )
        case _:
            said |= {"event": "set", "agents": [{"agent": "coder", "name": "eve"}, 3]}
    return said


def ending(rng: random.Random, at: int) -> dict[str, Any]:
    name = rng.choice(("ended", "ended", "reopened", "imported"))
    said = {"event": name, "at": f"2026-01-01T00:01:{at:02}+00:00"}
    return said | ({"how": rng.choice(("done", "failed"))} if name == "ended" else {})


def records(many: int) -> None:
    lines = []
    with tempfile.TemporaryDirectory() as made:
        os.environ["XDG_DATA_HOME"] = f"{made}/data"
        for seed in range(many):
            rng = random.Random(seed)  # noqa: S311 -- the same every time
            files = {}
            for name in ("epic.jsonl", *(f"epic.f_{n}.jsonl" for n in range(3))):
                if name != "epic.jsonl" and rng.random() < 0.3:
                    continue
                began: dict[str, Any] = {
                    "event": "began",
                    "at": "2026-01-01T00:00:00+00:00",
                }
                began |= {"flow": "ship", "task": "do", "workspace": "/w"}
                began |= rng.choice(
                    ({"kind": "flow"}, {}, {"agents": [{"agent": "coder"}]})
                )
                if name == "epic.jsonl" and rng.random() < 0.05:
                    began["kind"] = "chat"
                said: list[Any] = [
                    began,
                    *(event(rng, at) for at in range(rng.randrange(9))),
                ]
                said += [ending(rng, at) for at in range(rng.randrange(4))]
                if rng.random() < 0.03:
                    said.append(began)
                text = "".join(
                    f"{one if isinstance(one, str) else json.dumps(one)}\n"
                    for one in said
                )
                files[name] = text + rng.choice(("", "", '{"event": "en'))
            if rng.random() < 0.15:
                files["manifest.json"] = "{}"
            at = Path(made, "data/hmz/epics/w", f"e{seed}")
            at.mkdir(parents=True)
            for name, text in files.items():
                (at / name).write_text(text.replace('"/data/', f'"{made}/data/'))
            lines.append(
                json.dumps(kept(at, files, made), separators=(",", ":")) + "\n"
            )
    (HERE / "records.jsonl").write_text("".join(lines))


def kept(at: Path, files: dict[str, str], made: str) -> dict[str, Any]:
    """An epic's files, and what each reading of them says."""
    case: dict[str, Any] = {"files": files}
    try:
        ran = epics.read(at, strict=True)
    except OSError as why:
        return case | {"unread": why.strerror}
    if ran is None or ran.chat:
        return case | {"none": True}
    names = ("flow", "task", "began", "ended", "how")
    said: dict[str, Any] = {name: getattr(ran, name) for name in names}
    said["agents"] = [[one.agent, one.name] for one in ran.agents]
    said["sessions"] = [
        [one.agent, one.backend, one.ident, one.record] for one in ran.sessions
    ]
    said["opened"] = list(epics.opened(at).items())
    said["tree"] = plain(epics.tree(at))
    places = [str(one).replace(str(at), "") for one in Epics()._kept(at)]  # noqa: SLF001
    said["kept"] = sorted(one.replace(made, "") for one in places)
    return case | said


BIG = 1000


def tiered(
    request: dict[str, float], model: str, *, hour: float = 0.0, tier: str = ""
) -> dict[str, float]:
    """Prices a test reads again: a tier by its name, and one long-context line of one model."""
    prompt = request.get("input", 0.0) + request.get("cache_read", 0.0)
    mark = tier or (str(BIG) if model == "big" and prompt > BIG else "")
    if not mark:
        return {}
    said = {f"{kind}>{mark}": tokens for kind, tokens in request.items()}
    return said | ({f"cache_write_1h>{mark}": hour} if hour else {})


def cost(
    usage: dict[str, float], model: str, *, hour: float = 0.0, tiered: dict[str, float]
) -> float | None:
    if model == "free":
        return None
    if model == "odd":
        raise prices.PriceError
    rates = {"input": 1.0, "output": 5.0, "cache_read": 0.1, "cache_write": 1.25}
    whole = sum(rates.get(kind, 0.0) * tokens for kind, tokens in usage.items())
    return (whole + hour * 0.5 + sum(tiered.values()) * 0.25) / 1e4


def counts(rng: random.Random, most: int) -> dict[str, float]:
    kinds = rng.sample(
        ("input", "output", "cache_read", "cache_write", "reasoning", "audio"),
        rng.randrange(5),
    )
    return {kind: float(rng.randrange(most)) for kind in kinds}


def row(rng: random.Random) -> dict[str, Any]:
    """One row of a log, as its driver reads it."""
    kinds = counts(rng, 1500)
    writes = int(kinds.get("cache_write", 0))
    return {
        "model": rng.choice((None, "", "big", "small", "free")),
        "tokens": int(sum(kinds.values())) + rng.choice((0, 0, 40)),
        "kinds": kinds,
        "request": rng.choice((None, "r1", "r2", "r3")),
        "written": rng.choice((None, 50.0, 150.0)),
        "hour": rng.choice((0, writes // 2)),
        "tier": rng.choice(("", "", "", "fast")),
    }


def message(rng: random.Random, run: int, at: float) -> dict[str, Any]:
    agent = rng.choice(("ada", "bob"))
    session = rng.choice((f"{agent}/1", f"{agent}/2", ""))
    said: dict[str, Any] = {
        "type": "event",
        "run": run,
        "agent": agent,
        "session": session,
    }
    said |= {
        "model": "big",
        "mono": at,
        "whose": rng.choice(("t1", "t2")),
        "tokens": {},
    }
    said |= {"spent": {}, "ident": rng.choice(("", "s1", "s2"))}
    kind = rng.choice(
        ("begins", "begins", "ends", "text", "result", "result", "subagent")
    )
    if rng.random() < 0.1:
        kind = "subagent-ends"
    if kind == "result":
        models = rng.sample(("big", "small", "free", "odd"), rng.choice((1, 1, 2)))
        said["tokens"] = {model: rng.randrange(3000) for model in models}
        said["spent"] = counts(rng, 1500) if rng.random() < 0.8 else {}
    return said | {"kind": kind, "text": rng.choice(("Task", "Task look around", ""))}


def opening(rng: random.Random, run: int) -> dict[str, Any]:
    agent = rng.choice(("ada", "bob"))
    return {
        "type": "opened",
        "run": run,
        "key": f"{agent}/{rng.randrange(1, 3)}",
        "agent": agent,
        "cli": rng.choice(("all", "one")),
        "model": rng.choice(("big", "small")),
        "counts": rng.choice((["input", "output"], ["output", "reasoning"])),
        "person": rng.random() < 0.1,
        "kept": "KEPT",
        "wall": 100.0,
    }


def figures(many: int) -> None:
    """Runs followed: what their host said, what their logs held, and the figures of them."""
    clock = [0.0]
    vars(time)["monotonic"] = lambda: clock[0]
    vars(prices).update(tiered=tiered, cost=cost)
    Tally.watch = lambda _: None  # read here, at the moments a case says
    logged = ("input", "output", "cache_read", "cache_write")

    def read(row: dict[str, Any]) -> tuple[Any, ...]:
        return row["model"], row["tokens"], row["kinds"], row["request"]

    def tallying(backend: str) -> Any:
        return SimpleNamespace(
            everywhere=backend == "all",
            kinds=[(kind, kind) for kind in logged],
            spent=read,
            hour=lambda row: row["hour"],
            tier=lambda row: row["tier"],
            written=lambda row: row["written"],
        )

    def named(backend: str) -> Any:
        return SimpleNamespace(name=backend, logged=lambda ident: (f"{ident}*.jsonl",))

    vars(tally)["_tallying"], vars(backends)["named"] = tallying, named
    lines = []
    for seed in range(many):
        rng = random.Random(seed)  # noqa: S311 -- the same every time
        with tempfile.TemporaryDirectory() as kept:
            lines.append(json.dumps(followed(rng, Path(kept), clock)) + "\n")
    (HERE / "figures.jsonl").write_text("".join(lines))


def followed(
    rng: random.Random, kept: Path, clock: list[float]
) -> list[dict[str, Any]]:
    following, steps, run, tallies = Following(), [], 0, {}
    clock[0] = 100.0
    for _ in range(60):
        clock[0] += rng.choice((0.0, 0.2, 1.0, 7.3, 200.0))
        now, dice = clock[0], rng.random()
        if run == 0 or dice < 0.04:
            run += 1
            said = {
                "type": "started",
                "run": run,
                "began": now - rng.choice((0.0, 3.0)),
            }
            following.started(said)
            tallies[run] = following.tally
        elif dice < 0.15 and run in tallies:
            said = opening(rng, run)
            following.opened(said)
        elif dice < 0.65 and tallies:
            # Of the run in front, or of one still unwinding behind it.
            said = message(rng, rng.choice(list(tallies)), now)
            following.heard(said)
        elif dice < 0.8:
            name, rows = (
                rng.choice(("s1", "s2", "s2-sub")),
                [row(rng) for _ in range(3)],
            )
            with (kept / f"{name}.jsonl").open("a") as to:
                to.write("".join(json.dumps(one) + "\n" for one in rows))
            steps.append({"log": name, "rows": rows})
            continue
        elif dice < 0.97 or not tallies:
            for number, one in tallies.items():
                one.read()
                steps.append({"read": number, "now": now})
            drawn = hosts._figures(following)  # noqa: SLF001
            # Members in one order, which the hashes of a process otherwise decide.
            drawn = json.loads(json.dumps(drawn, sort_keys=True))
            steps.append({"now": now, "figures": drawn})
            continue
        else:
            over = rng.choice(list(tallies))
            following.ended({"run": over})
            del tallies[over]
            steps.append({"over": over, "now": now})
            continue
        steps.append({"say": said})
        if said.get("kept"):
            said["kept"] = str(kept)
            for one in following.tally._sessions:  # noqa: SLF001
                one.kept = one.kept and str(kept)
    said = json.dumps(steps).replace(json.dumps(str(kept)), '"KEPT"')
    # What JSON has no number for is written as null.
    return json.loads(said.replace("Infinity", "null"))


if __name__ == "__main__":
    # How many to make of each: those kept are few, to keep them small.
    asked = int(sys.argv[1]) if len(sys.argv) > 1 else 24
    when()
    traces(asked)
    records(asked * 2)
    figures(asked // 2)
