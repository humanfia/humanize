"""The pictures of `docs/tutorials/review-loop.md`: an actor and a reviewer, in a loop.

The page's own flow is staged in the project as the page prints it, tested as the page tests
it, run from the command line and looked at in the app. Run it by naming it:
`uv run pytest e2e/docs/test_docs_tutorials_review_loop.py`.

The reviewer's second verdict is stood in for here, and only here: the stand-in agent answers a
schema the same way each time it is asked, so the scene changes what it is scripted to answer
once the actor's second turn has written its file.
"""

from __future__ import annotations

import contextlib
import threading
from typing import TYPE_CHECKING

from playwright.sync_api import expect

from tests.e2e.docs import shots
from tests.e2e.docs.conftest import AGENT, printed, pytested, write_flow
from tests.e2e.web.doubles_browser import go

if TYPE_CHECKING:
    from collections.abc import Generator

    from tests.e2e.docs.conftest import World

#: What every picture of the page is named after.
_PAGE = "tutorials-review-loop"

_TASK = "Add a coupon code to checkout"

#: The flow as the page leaves it, its loop written.
_FLOW = '''import pydantic

from hmz.flows import (
    Agent,
    AgentCollection,
    EnvCollection,
    FlowContext,
    FlowParams,
    GoalCommandAgentMixin,
    LocalEnv,
    Permission,
    flow,
)


class Verdict(pydantic.BaseModel):
    """What the reviewer decides."""

    approved: bool = pydantic.Field(description="True only if the goal is met.")
    notes: str = pydantic.Field(description="What to fix, said to the actor as it is.")


class Actor(Agent, GoalCommandAgentMixin):
    """Does the work."""


class Reviewer(Agent):
    """Reads the work and changes nothing."""

    permission = Permission("read-only")


class Agents(AgentCollection):
    actor: Actor
    reviewer: Reviewer


class Envs(EnvCollection):
    workspace: LocalEnv


class Params(FlowParams):
    rounds: int = 3


async def reviewed(task: str, actor: Actor, reviewer: Reviewer, rounds: int) -> bool:
    """Has the actor work until the reviewer approves, and says whether it did."""
    work = await actor.spawn()
    prompt = f"/goal {task}"
    for _ in range(rounds):
        await actor.run(prompt, session=work)
        verdict = await reviewer.run(
            f"Review the change in this repository. The goal: {task}",
            session=await reviewer.spawn(),
            output_schema=Verdict,
        )
        if verdict.approved:
            return True
        prompt = verdict.notes
    return False


@flow(agents=Agents, envs=Envs, params=Params)
async def review_loop(
    task: str, *, agents: Agents, envs: Envs, params: Params, ctx: FlowContext
) -> bool:
    """An actor works on a goal until a reviewer approves it."""
    return await reviewed(task, agents["actor"], agents["reviewer"], params.rounds)
'''

_CHECKOUT = '''"""Paying for a cart."""

from shop.cart import total

COUPONS = {"WELCOME10": 10}


def charge(items: dict[str, int], coupon: str = "") -> int:
    """What is charged for a cart, in cents, less what a coupon takes off."""
    owed = total(items)
    return owed - owed * COUPONS.get(coupon, 0) // 100
'''

_COVERED = """from shop.checkout import charge


def test_an_empty_cart_with_a_coupon_is_charged_nothing() -> None:
    assert charge({}, "WELCOME10") == 0
"""

#: The file the actor's second turn writes: what tells the scene the first review is over.
_MARK = "tests/test_checkout.py"

#: What the actor does when set the goal.
_WORK = {
    "text": "Checkout takes a coupon now: WELCOME10 is 10% off. The tests pass.",
    "tools": [
        {
            "name": "Edit",
            "input": {"file_path": "shop/checkout.py"},
            "result": "edited",
            "takes": 0.4,
        },
        {
            "name": "Bash",
            "input": {"command": "pytest -q"},
            "result": "1 passed in 0.12s",
            "takes": 0.6,
        },
    ],
    "writes": {"shop/checkout.py": _CHECKOUT},
}

#: What the reviewer's notes are, and what the actor does when handed them.
_NOTES = "No test covers an empty cart with a coupon. Add one."
_FIX = {
    "text": "Added a test for an empty cart with a coupon: it is charged nothing.",
    "tools": [
        {
            "name": "Write",
            "input": {"file_path": _MARK},
            "result": "written",
            "takes": 0.6,
        },
        {
            "name": "Bash",
            "input": {"command": "pytest -q"},
            "result": "2 passed in 0.14s",
            "takes": 0.8,
        },
    ],
    "writes": {_MARK: _COVERED},
}

_NO = {"json": {"approved": False, "notes": _NOTES}}
_YES = {"json": {"approved": True, "notes": "The empty cart is covered. Tests pass."}}

#: The page's line that runs the flow for real.
_EXEC = [
    "hmz",
    "run",
    "-f",
    "@local/review_loop",
    "-a",
    f"actor={AGENT}",
    "-a",
    f"reviewer={AGENT}",
    "-p",
    "budget.output_tokens=20000",
    _TASK,
]


def _flow(world: World) -> None:
    """Writes the page's flow in the project."""
    flow = world.workspace / ".hmz" / "flows" / "review_loop"
    flow.mkdir(parents=True, exist_ok=True)
    write_flow(flow, _FLOW)


@contextlib.contextmanager
def _reviewed_twice(world: World) -> Generator[None]:
    """Scripts a run of two rounds: the reviewer refuses the work once, then approves it."""
    world.says({"Review the change": _NO, "empty cart": _FIX, "coupon": _WORK})
    mark = world.workspace / _MARK
    over = threading.Event()

    def turn() -> None:
        while not over.wait(0.05):
            if mark.exists():
                # Said whole again, in order: the first line found in a prompt answers it.
                world.says(
                    {"Review the change": _YES, "empty cart": _FIX, "coupon": _WORK}
                )
                return

    watching = threading.Thread(target=turn, daemon=True)
    watching.start()
    try:
        yield
    finally:
        over.set()
        watching.join()


def test_the_test_fails_then_passes(world: World) -> None:
    """As the page has its reader do it: the test first, and then the loop. No picture of it."""
    page = "tutorials/review-loop"
    flow = world.workspace / ".hmz" / "flows" / "review_loop"
    tests = world.workspace / ".hmz" / "tests"
    for one in (flow, tests):
        one.mkdir(parents=True)
    stub = printed(page, ".hmz/flows/review_loop/__init__.py")
    (flow / "__init__.py").write_text(stub)
    (flow / "hmz.toml").write_text(printed(page, ".hmz/flows/review_loop/hmz.toml"))
    (tests / "test_review_loop.py").write_text(
        printed(page, "# .hmz/tests/test_review_loop.py")
    )
    line = ("-o", "pythonpath=.hmz/flows", ".hmz/tests")
    red = pytested(world, *line)
    for one in ("approved - assert False is True", "rounds - assert 0 == 2"):
        assert one in red, red
    assert "2 failed" in red, red
    # The loop takes the place of the stub's one function, which the flow follows.
    loop = printed(page, "async def reviewed(")
    begins, ends = stub.index("async def reviewed("), stub.index("@flow(")
    whole = f"{stub[:begins]}{loop}\n\n{stub[ends:]}"
    assert whole == _FLOW, "the scenes run another flow than the page's"
    (flow / "__init__.py").write_text(whole)
    green = pytested(world, *line)
    assert "2 passed" in green, green


def test_the_flow_is_run_from_the_command_line(world: World) -> None:
    _flow(world)
    with _reviewed_twice(world):
        shots.cli(_EXEC, f"{_PAGE}-exec")


def test_the_epic_is_read_in_the_app(world: World) -> None:
    _flow(world)
    with _reviewed_twice(world):
        name = world.epic("@local/review_loop", _TASK, budget={"output_tokens": 20000})
    with world.page(desktop=True) as page:
        go(page, f"/epics/{name}")
        expect(page.get_by_role("heading", name="Handovers")).to_be_visible()
        # The graph alone, as large as the window lets it be: the panel beside it shut.
        page.get_by_role("button", name="Close panel").click()
        page.get_by_role("button", name="Recenter").click()
        for _ in range(2):
            page.get_by_role("button", name="Zoom in").click()
        page.mouse.move(640, 700)
        page.wait_for_timeout(600)
        expect(page.get_by_text("Reading handovers")).to_have_count(0)
        shots.web(page, f"{_PAGE}-epic", window="desktop", most=shots.REEL)
        go(page, f"/epics/{name}/exomyth")
        page.wait_for_function("() => window.__exomyth && window.__exomyth.model()")
        shots.web(page, f"{_PAGE}-trace", window="desktop", most=shots.REEL)
