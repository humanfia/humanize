"""The pictures of `docs/builder/flow.md`: one flow of the project's own, named and run.

The flow is the page's own, as the page prints it: a flow `tidy` whose module holds two
functions, declared as its entry points `main` and `once`. It is put among the project's own
flows, run with `hmz run`, picked in the app's New epic and set up in the terminal. Run it by
naming it: `uv run pytest e2e/docs/test_docs_builder_flow.py`.
"""

from __future__ import annotations

import shutil
from typing import TYPE_CHECKING

from playwright.sync_api import expect

from tests.e2e.docs import shots
from tests.e2e.docs.conftest import AGENT, MODEL, write_flow
from tests.e2e.web.doubles_browser import go
from tests.support.doubles_tui import on, shows

if TYPE_CHECKING:
    from tests.e2e.docs.conftest import World

#: What every picture of the page is named after.
_PAGE = "builder-flow"

_TASK = "Add a discount code to checkout"

#: The flow as the page prints it.
_TIDY = '''
from hmz.flows import (
    Agent,
    AgentCollection,
    EnvCollection,
    FlowContext,
    FlowParams,
    LocalEnv,
    flow,
)

AGAIN = "Read your change again. Fix anything wrong or missing."


class Agents(AgentCollection):
    coder: Agent


class Envs(EnvCollection):
    workspace: LocalEnv


class Params(FlowParams):
    rounds: int = 1


@flow(agents=Agents, envs=Envs, params=Params)
async def tidy(
    task: str, *, agents: Agents, envs: Envs, params: Params, ctx: FlowContext
) -> str:
    """Do the task, then read it over and fix it."""
    coder = agents["coder"]
    session = await coder.spawn()
    said = await coder.run(task, session=session)
    for _ in range(params.rounds):
        said = await coder.run(AGAIN, session=session)
    return said


@flow(agents=Agents, envs=Envs, params=FlowParams, name="once")
async def tidy_once(
    task: str, *, agents: Agents, envs: Envs, params: FlowParams, ctx: FlowContext
) -> str:
    """Do the task in one turn."""
    coder = agents["coder"]
    return await coder.run(task, session=await coder.spawn())
'''

#: The same flow without a positional task parameter.
_WRONG = _TIDY.replace("task: str, *,", "*,", 1)

#: What the agent says when told the task, and when told to read it again.
_SAYS = {
    "discount": {
        "text": (
            "Added a discount code to checkout: charge() takes a code, and WELCOME10"
            " takes 10% off."
        ),
        "tools": [
            {
                "name": "Edit",
                "input": {"file_path": "shop/checkout.py"},
                "result": "edited",
                "takes": 0.4,
            },
        ],
    },
    "Read your change again": {
        "text": "An unknown code raised KeyError. It is ignored now. 3 tests pass.",
        "tools": [
            {
                "name": "Bash",
                "input": {"command": "pytest -q"},
                "result": "3 passed in 0.12s",
                "takes": 0.5,
            }
        ],
    },
}


def _written(world: World, source: str = _TIDY) -> None:
    """Writes the flow where the page says to: `.hmz/flows/tidy/`, the project's only.

    Its `hmz.toml` declares the two entry points the page does, `main` and `once`.
    """
    flows = world.workspace / ".hmz" / "flows"
    shutil.rmtree(flows)
    (flows / "tidy").mkdir(parents=True)
    write_flow(
        flows / "tidy",
        source.lstrip(),
        name="Tidy",
        description="Do the task, then read it over and fix it.",
        about={"once": "Do the task in one turn."},
        main="tidy",
        once="tidy_once",
    )


def _exec(flow: str) -> list[str]:
    return [
        "hmz",
        "run",
        "-f",
        flow,
        "-a",
        f"coder={AGENT}",
        "-p",
        "budget.duration=10m",
        _TASK,
    ]


def test_the_flow_runs_by_its_name(world: World) -> None:
    _written(world)
    world.says(_SAYS)
    shots.cli(_exec("@local/tidy:main"), f"{_PAGE}-exec")


def test_a_flow_written_wrong_is_refused_saying_why(world: World) -> None:
    _written(world, _WRONG)
    shots.cli(_exec("@local/tidy:main"), f"{_PAGE}-wrong")


def test_the_app_offers_both_flows_and_asks_what_one_declares(world: World) -> None:
    _written(world)
    reel = shots.Reel(f"{_PAGE}-app", window="desktop")
    with world.page(desktop=True) as page:
        go(page, "/new")
        view = page.locator("[data-hmz=new-epic]")
        picker = view.locator("[data-hmz=start] [data-hmz=flow]")
        expect(picker.locator("b")).not_to_have_text("…")
        expect(view.get_by_text("Asking…")).to_have_count(0)
        reel.web(page, hold=1.1, pointer=picker, click=True)
        picker.click()
        flow = page.get_by_text("@local/tidy:main", exact=True)
        expect(flow).to_be_visible()
        expect(page.get_by_text("@local/tidy:once", exact=True)).to_be_visible()
        reel.web(page, hold=2.6, pointer=flow, click=True)
        flow.click()
        expect(picker.locator("b")).to_have_text("@local/tidy:main")
        expect(view.get_by_role("spinbutton", name="rounds")).to_have_value("1")
        expect(view.get_by_text("Asking…")).to_have_count(0)
        reel.web(page, hold=4, poster=True)
        reel.save()


async def test_the_terminal_sets_the_flow_up_by_its_name(world: World) -> None:
    from hmz.tui.flows.menu import Flows

    _written(world)
    async with world.tui() as (app, pilot):
        await shows(pilot, MODEL)
        await pilot.press(*"/flow @local/tidy:main", "enter")
        await on(pilot, Flows)
        await shows(pilot, "coder")
        await pilot.pause(0.5)
        shots.tui(app, f"{_PAGE}-tui")
