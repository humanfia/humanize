"""Flows written before the worker was, run by it as they are: the stand-in loops and the docs'.

Each is run through the worker process, against a daemon that says what its agents answered.
"""

from __future__ import annotations

import ast
import base64
import json
import re
import shutil
import textwrap
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

from hmz.flows._internal.flowrefs import parse
from tests.support.core.doubles_callback import (
    Ask,
    Daemon,
    Failed,
    Refused,
    Worker,
    started,
    usage,
)

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

ROOT = Path(__file__).parents[4]
LOOPS = ROOT / "tests" / "support" / "flows"


def spent(*, own: bool = False) -> Refused:
    """A budget spent: the turn's own, or that of the epic."""
    return Refused("CostExceeded", "the budget is spent", own=own)


@dataclass
class Script:
    """What a run is answered, a call at a time, and what was asked for.

    Attributes:
      turns: What each `agent.run` comes to; the epic's budget is spent once they run out, or the
        agent says what it was asked where there were none to begin with.
      people: What the person answers each time they are asked.
      commands: What each `env.exec` comes to, as its status and output; success without a word
        once they run out.
      prompts: What each turn was asked, with the role and the session it was asked of.
    """

    turns: list[Any] | None = None
    people: list[Any] = field(default_factory=list[Any])
    commands: list[tuple[int, str]] = field(default_factory=list[tuple[int, str]])
    prompts: list[tuple[str, str, str]] = field(
        default_factory=list[tuple[str, str, str]]
    )

    def serves(self, daemon: Daemon) -> None:
        """Answers a daemon's calls of these."""
        opened: dict[str, str] = {}

        def opens(ask: Ask) -> Any:
            said = daemon.model.answers(ask)
            opened[said["session"]] = daemon.model.agents[ask.params["agent"]]["role"]
            return said

        def turn(ask: Ask) -> Any:
            session = ask.params["session"]
            self.prompts.append((opened[session], session, ask.params["prompt"]))
            if self.turns is None:
                return daemon.model.answers(ask)
            return _text(self.turns.pop(0) if self.turns else spent())

        def person(ask: Ask) -> Any:
            said = self.people.pop(0)
            return {"value" if "output_schema" in ask.params else "text": said}

        def command(ask: Ask) -> Any:
            del ask
            status, out = self.commands.pop(0) if self.commands else (0, "")
            return {"returncode": status, "stdout": out, "stderr": ""}

        daemon.on |= {
            "session.open": opens,
            "agent.run": turn,
            "outworlder.run": person,
            "env.exec": command,
            "call.status": lambda _: {
                "budget": {"output_tokens": 100_000},
                "usage": usage(output_tokens=7),
            },
        }


def _text(said: Any) -> dict[str, Any]:
    if isinstance(said, Exception):
        raise said
    return {"text": said if isinstance(said, str) else json.dumps(said)}


def ran(daemon: Daemon, at: Path, entry: str, **said: Any) -> Any:
    """What one run of a flow answers, each role it declares given something."""
    spec = daemon.call("flow.describe", at=str(at), entry=entry).result()
    given = {
        "agents": {
            one["name"]: ["A1", "A2"] if one["multiple"] else "A1"
            for one in spec["agents"]
            if not one["outworlder"]
        },
        "envs": {one["name"]: "e0" for one in spec["envs"] if not one["local"]},
        "pools": {one["name"]: "P1" for one in spec["pools"]},
    }
    run = started(daemon, at, entry=entry, **{**given, **said})
    return run.result()["value"]


# ----------------------------------------------------------------------------- the loops


@pytest.mark.parametrize(
    ("name", "roles", "prompts", "sessions"),
    [
        ("ralph_loop", ["agent"] * 3, ["the task"] * 3, 3),
        ("stateful_ralph", ["agent"] * 3, ["the task"] * 3, 1),
        ("continue_loop", ["agent"] * 3, ["the task", "continue", "continue"], 1),
        (
            "flame_chase",
            ["first_chaser", "second_chaser", "first_chaser"],
            ["the task"] * 3,
            3,
        ),
    ],
)
def test_a_loop_goes_round_until_the_budget_is_spent(
    tmp_path: Path, name: str, roles: list[str], prompts: list[str], sessions: int
) -> None:
    script = Script(turns=["one", "two"])
    # As their hmz.toml has the daemon start them, for one of format 1.
    with (
        Daemon() as daemon,
        Worker(daemon, tmp_path / "home", "--package", str(LOOPS / name)),
    ):
        script.serves(daemon)
        with pytest.raises(Failed) as failed:
            ran(daemon, LOOPS / name, "main")
    assert (failed.value.kind, failed.value.message) == (
        "CostExceeded",
        "the budget is spent",
    )
    assert [role for role, _, _ in script.prompts] == roles
    assert [prompt for _, _, prompt in script.prompts] == prompts
    assert len({session for _, session, _ in script.prompts}) == sessions


def test_the_goal_is_set_once(tmp_path: Path) -> None:
    script = Script()
    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        script.serves(daemon)
        assert ran(daemon, LOOPS / "goal", "main") is None
    assert [prompt for _, _, prompt in script.prompts] == ["/goal the task"]


def test_a_chaser_over_its_own_quota_hands_over_to_the_other(tmp_path: Path) -> None:
    script = Script(turns=[spent(own=True), "two"])
    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        script.serves(daemon)
        with pytest.raises(Failed, match="the budget is spent"):
            ran(
                daemon,
                LOOPS / "flame_chase",
                "main",
                params={"first_chaser_cost": "1.5"},
            )
        budgets = [one.get("budget") for one in daemon.seen("agent.run")]
        kept = next(iter(daemon.kept.values()))
    assert [role for role, _, _ in script.prompts] == [
        "first_chaser",
        "second_chaser",
        "first_chaser",
    ]
    assert budgets[0] is not None
    assert (budgets[0]["cost"], budgets[0]["graceful"]["cost"]) == (1.5, False)
    assert budgets[1] is None
    assert kept == {"turn": "0"}


def test_an_actor_works_until_its_reviewer_is_done(tmp_path: Path) -> None:
    script = Script(
        turns=[
            "I did it",
            {"done": False, "notes": "add tests"},
            "added",
            {"done": True, "notes": "all good"},
        ]
    )
    with Daemon() as daemon, Worker(daemon, tmp_path / "home") as worker:
        script.serves(daemon)
        assert ran(daemon, LOOPS / "rlar", "main") == "all good"
        assert next(iter(daemon.kept.values())) == {}
        assert worker.log == "all good\n"
        reviewer = daemon.seen("call.begin")[0]["flow"]["agents"][1]
    assert reviewer["skills"] == ["review-notes"]
    roles = [role for role, _, _ in script.prompts]
    assert roles == ["actor", "reviewer", "actor", "reviewer"]
    assert "I did it" in script.prompts[1][2]
    assert script.prompts[2][2] == "add tests"
    # One session of the actor's, and a fresh one for each reading.
    assert len({session for _, session, _ in script.prompts}) == 3


# ------------------------------------------------------------------------------ the docs


@dataclass(frozen=True)
class Shown:
    """An example of the docs: a whole flow, as a page shows it.

    Attributes:
      page: The page, from `docs/`.
      source: The module.
      entries: The flows it defines at its top level.
    """

    page: str
    source: str
    entries: tuple[str, ...]


def shown() -> dict[str, Shown]:
    """Every module of a flow the docs show whole, by the page and the last flow it defines."""
    found: dict[str, Shown] = {}
    for page in sorted((ROOT / "docs").rglob("*.md")):
        # Another's page, and one that pnpm may be moving while this reads.
        if "node_modules" in page.parts:
            continue
        for one in re.finditer(
            r"^( *)```python[^\n]*\n(.*?)^\1```",
            page.read_text("utf-8"),
            re.DOTALL | re.MULTILINE,
        ):
            source = textwrap.dedent(one[2])
            if "@flow" not in source:
                continue
            tree = ast.parse(source)
            named = {
                alias.asname or alias.name
                for node in tree.body
                if isinstance(node, ast.ImportFrom) and node.module == "hmz.flows"
                for alias in node.names
            }
            entries = tuple(
                node.name
                for node in tree.body
                if isinstance(node, ast.AsyncFunctionDef)
                and any(
                    ast.unparse(by).partition("(")[0] == "flow"
                    for by in node.decorator_list
                )
            )
            # A piece of a module, which takes the rest of it from the text around it.
            if "flow" not in named or not entries:
                continue
            at = str(page.relative_to(ROOT / "docs").with_suffix(""))
            key = f"{at}:{entries[-1]}"
            while key in found:
                key += "'"
            found[key] = Shown(at, source, entries)
    return found


SHOWN = shown()


def loads(source: str) -> list[str]:
    """What an example loads by a path or an id."""
    return re.findall(r"""\bload\(\s*["']([^"':][^"']*)["']""", source)


def mained(flow: Path, at: Path) -> Path:
    """A copy of a flow of one entry, that entry keyed `main`, as a reference naming none takes."""
    shutil.copytree(flow, at)
    text = (at / "hmz.toml").read_text("utf-8")
    keys = re.findall(r"^\[entries\.([^\]]+)\]$", text, re.MULTILINE)
    if keys and "main" not in keys:
        text = text.replace(f"[entries.{keys[0]}]", "[entries.main]")
        (at / "hmz.toml").write_text(text, "utf-8")
    return at


def laid(under: Path, key: str) -> Path:
    """One of the docs' flows as a directory, with what its page keeps beside it."""
    said = SHOWN[key]
    at = under / said.entries[-1]
    at.mkdir()
    (at / "__init__.py").write_text(said.source, "utf-8")
    (at / "hmz.toml").write_text(
        f'format = "0"\ntype = "flow"\nid = "{at.name}"\nname = "{at.name}"\n'
        + "".join(
            f'[entries.{one}]\nfunction = "__init__:{one}"\n' for one in said.entries
        )
    )
    if "review.html" in said.source:
        (at / "review.html").write_text("<p>review</p>", "utf-8")
    return at


@dataclass(frozen=True)
class Comes:
    """What an example comes to.

    Attributes:
      value: What the flow answers.
      prompts: What each of its turns is asked, with the role asked.
      turns: What each turn answers, or None for what it was asked back.
      people: What the person answers.
      commands: What the commands it runs come to.
      log: What it prints.
    """

    value: Any
    prompts: Sequence[tuple[str, str]] = ()
    turns: Sequence[Any] | None = None
    people: Sequence[Any] = ()
    commands: Sequence[tuple[int, str]] = ()
    log: str = ""


TASK = "the task"
APPROVED = {"verdict": "approve", "notes": ""}
CHANGES = {"verdict": "request changes", "notes": "smaller"}
UNDO = "Undo the change. too big"
ROUNDS = [("coder", f"the task\n\nThis is round {n} of 4.") for n in range(1, 5)]
PARTS = [
    f"the task\n\nLook only at shop/{one}.py."
    for one in ("catalogue", "cart", "checkout")
]
SUM = "Sum up these reviews:\n\n" + "\n\n".join(f"said {one}" for one in PARTS)
WAYS = [
    f"Now do it {one}."
    for one in ("as a percentage off the total", "as a fixed amount off the total")
]

EXPECTED: Mapping[str, Comes] = {
    "builder/agents:careful": Comes(
        "said Review the change in this repository.",
        [
            ("coder", "/goal the task"),
            ("reviewer", "Review the change in this repository."),
        ],
    ),
    "builder/agents:chase": Comes(
        ["said /goal the task"] * 2,
        [("chasers[0]", "/goal the task"), ("chasers[1]", "/goal the task")],
    ),
    "builder/async:review_parts": Comes(
        f"said {SUM}", [*(("reviewer", one) for one in PARTS), ("reviewer", SUM)]
    ),
    "builder/branching:two_ways": Comes(
        [f"said {one}" for one in WAYS],
        [
            ("coder", "Read the code this needs. Change nothing yet.\n\nthe task"),
            *(("coder", one) for one in WAYS),
        ],
    ),
    "builder/budgets:capped": Comes(
        "1 turns cut off, 7 output tokens written",
        [("coder", TASK), *[("coder", "Carry on.")] * 3],
        turns=["one", spent(own=True), "three", "four"],
    ),
    "builder/calling-flows:shipped": Comes(
        "said Review the change for security: the task",
        [
            ("worker", "/goal the task"),
            ("reviewer", "Review the change for security: the task"),
        ],
    ),
    "builder/context:reported_rounds": Comes(4, ROUNDS),
    "builder/context:second_try": Comes(
        "done (7 output tokens)",
        [
            ("coder", TASK),
            ("coder", "The last try failed: it fell over. Try again. the task"),
        ],
        turns=[Refused("HarnessKilled", "it fell over"), "done"],
    ),
    "builder/context:tidy": Comes("said the task", [("coder", TASK)]),
    "builder/env-drivers:probe": Comes(
        None, commands=[(0, "Linux x86_64\n")], log="Linux x86_64 - written there\n"
    ),
    "builder/environments:tested": Comes(
        "tests fail", [("coder", TASK)], commands=[(1, "1 failed")]
    ),
    "builder/faces:gate": Comes(
        "approved",
        [("coder", TASK), ("coder", "smaller")],
        people=[CHANGES, APPROVED],
    ),
    "builder/flow:tidy_once": Comes("said the task", [("coder", TASK)]),
    "builder/goals:aim": Comes("said /goal the task", [("worker", "/goal the task")]),
    "builder/hooks:tested": Comes("said the task", [("coder", TASK)]),
    "builder/loops:until_green": Comes(
        True,
        [
            ("coder", TASK),
            ("coder", "the task\n\nThe last turn failed. Check what is already there."),
            ("coder", "the task\n\nThe tests still fail:\n1 failed"),
        ],
        turns=[Refused("HarnessThrottled", "later"), "one", "two"],
        commands=[(1, "1 failed"), (0, "")],
    ),
    "builder/machines:train": Comes("said the task", [("coder", TASK)]),
    "builder/machines:plan_then_build": Comes(
        "said Now build it here.",
        [
            ("coder", "Plan this. Change nothing yet.\n\nthe task"),
            ("coder", "Now build it here."),
        ],
    ),
    "builder/outworlder:approve": Comes(
        True,
        [("coder", TASK), ("coder", "Commit the change as: add coupons")],
        people=[{"keep": True, "notes": ""}, "add coupons"],
    ),
    "builder/outworlder:judged": Comes(
        False,
        [("coder", TASK), ("judge", "Keep this change?\n\n+ a line"), ("coder", UNDO)],
        turns=["did it", {"keep": False, "notes": "too big"}, "undone"],
        commands=[(0, "+ a line"), (0, "")],
    ),
    "builder/params:polish": Comes(
        None,
        [
            ("coder", TASK),
            *[("coder", "Review your change for correctness only. Fix what you find.")]
            * 2,
        ],
    ),
    "builder/pools:tune": Comes(["0.1 ms"] * 4, commands=[(0, "0.1 ms")] * 4),
    "builder/resumable:in_rounds": Comes(4, ROUNDS),
    "builder/shapes:checked": Comes(
        True,
        [
            ("coder", TASK),
            ("checker", "Check the change in this repository."),
            ("checker", "Check the change in this repository."),
            ("coder", "add a test"),
            ("checker", "Check the change in this repository."),
        ],
        turns=[
            "did it",
            "it is fine",
            {"passed": False, "notes": "add a test"},
            "added",
            {"passed": True, "notes": ""},
        ],
    ),
    "builder/skills:guarded": Comes(
        "said Review the change with the house-style skill.",
        [
            ("coder", TASK),
            ("reviewer", "Review the change with the house-style skill."),
        ],
    ),
    "builder/testing:fix": Comes(
        "shipped",
        [("coder", TASK), ("coder", "The tests fail: 1 failed")],
        people=[{"ship": True}],
        commands=[(1, "1 failed"), (0, "")],
    ),
    "builder/tools:triage": Comes(
        [],
        [
            (
                "triager",
                (
                    "the task\n\nCall the `owner` tool to find the team that owns a file. "
                    "File each problem with `tix file`; `tix --help` says how."
                ),
            )
        ],
    ),
    "builder/turns:finish": Comes(
        "said Say what you changed in one line. (3 tokens written)",
        [("coder", TASK), ("coder", "Say what you changed in one line.")],
    ),
    "builder/turns:review": Comes("said the task", [("coder", TASK)]),
    "builder/worktrees:guarded": Comes(
        False,
        [("coder", TASK)],
        commands=[(1, "1 failed")],
        log="check failed: rewound to refs/hmz/before-task\n",
    ),
    "reference/flows:ralph": Comes(None, [("coder", TASK)] * 3),
    "tutorials/ask-the-person:sign_off": Comes(
        "approved",
        [("coder", TASK), ("coder", "smaller")],
        people=[CHANGES, APPROVED],
    ),
    "tutorials/custom-env-driver:probe": Comes(
        None, commands=[(0, "/box\n")], log="/box - written there\n"
    ),
    "tutorials/custom-harness-driver:ask_parrot": Comes(
        None, [("coder", TASK), ("coder", "Again!")]
    ),
    "tutorials/drive-from-python:ship": Comes(
        "hold", [("coder", TASK)], people=[{"notes": "not yet"}]
    ),
    "tutorials/first-flow:polish": Comes(None, [("coder", TASK)]),
    "tutorials/publish-a-flow:review": Comes(
        None,
        [("reviewer", "Write what is wrong with the diff to REVIEW.md.\n\nthe task")],
    ),
    "tutorials/review-loop:review_loop": Comes(False, [("actor", "/goal the task")]),
    "tutorials/work-on-a-server:on_box": Comes(None, [("builder", TASK)]),
}


def test_every_flow_the_docs_show_whole_is_run_here() -> None:
    assert sorted(SHOWN) == sorted(EXPECTED)


@pytest.mark.parametrize("key", sorted(EXPECTED))
def test_a_flow_the_docs_show_runs_as_it_is(tmp_path: Path, key: str) -> None:
    comes = EXPECTED[key]
    at = laid(tmp_path, key)
    script = Script(
        turns=None if comes.turns is None else list(comes.turns),
        people=list(comes.people),
        commands=list(comes.commands),
    )
    with Daemon() as daemon, Worker(daemon, tmp_path / "home") as worker:
        script.serves(daemon)
        for named in loads(SHOWN[key].source):
            # Another flow of the docs: at the path the example names it by, or fetched by its id.
            said = parse(named)
            if key == "builder/outworlder:judged":
                shown = tmp_path / "shown"
                shown.mkdir(exist_ok=True)
                flow = laid(shown, "builder/outworlder:approve")
            else:
                flow = LOOPS / "goal"
            if said.kind == "id":
                there = tmp_path / "checkout" / flow.name
                if not there.exists():
                    mained(flow, there)
                daemon.found[str(said.id)] = str(there), str(there.parent)
            elif said.kind == "path" and said.entry is None:
                mained(flow, (at / named).resolve())
            elif said.kind == "path":
                shutil.copytree(flow, (at / named).resolve())
        daemon.model.files["kernel.cu"] = base64.b64encode(b"kernel").decode()
        for one in SHOWN[key].entries:
            assert daemon.call("flow.describe", at=str(at), entry=one).result()
        assert ran(daemon, at, SHOWN[key].entries[-1]) == comes.value
        assert worker.log == comes.log
    asked = [(role, prompt) for role, _, prompt in script.prompts]
    assert sorted(asked) == sorted(comes.prompts)
    assert (script.people, script.commands) == ([], [])
    assert not script.turns
