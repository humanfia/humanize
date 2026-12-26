"""The pictures of `docs/tutorials/publish-a-flow.md`: a flow published to a flowverse.

One flow, `review`, as the page publishes it: a repository of its own with two tagged
versions, and a flowverse of the person's own pointing at it with a ref to a flow. The version is
run by its URL from a command line; the flowverse is added in the app, the flow installed out
of it, updated once a newer tag is fetched, and switched back; and the same is walked in the
terminal interface. Run it by naming it:
`uv run pytest e2e/docs/test_docs_tutorials_publish_a_flow.py`.

Nothing is fetched from anywhere: the suite tells git that `https://github.com/` is a
directory of this machine's, so the repositories made there -- `alex/review-flow`,
`alex/flowverse`, and the official flowverse with its flows -- are cloned, listed and installed
by the interfaces as the real ones would be, under the names a reader would give theirs.
"""

from __future__ import annotations

import re
import subprocess
from typing import TYPE_CHECKING

from playwright.sync_api import expect

from hmz.tui.flows.menu import Flows
from tests.e2e.docs import shots
from tests.e2e.docs.conftest import AGENT, MODEL, official
from tests.e2e.web.doubles_browser import go
from tests.support.doubles_tui import on, onto, shows

if TYPE_CHECKING:
    from pathlib import Path

    from textual.pilot import Pilot

    from tests.e2e.docs.conftest import World

#: What every picture of the page is named after.
_PAGE = "tutorials-publish-a-flow"

#: What the person's flowverse is called once added, and where it and the flow live.
_VERSE = "team"
_INDEX = "git+https://github.com/alex/flowverse"
_REPO = "alex/review-flow"

#: What the flow says of itself.
_ABOUT = "Review the current diff and write the findings to REVIEW.md."


#: The flow, as the page writes it: `review/__init__.py`.
_REVIEW = '''from hmz.flows import (
    Agent,
    AgentCollection,
    EnvCollection,
    FlowContext,
    FlowParams,
    LocalEnv,
    flow,
)


class Agents(AgentCollection):
    reviewer: Agent


class Envs(EnvCollection):
    workspace: LocalEnv


@flow(agents=Agents, envs=Envs, params=FlowParams)
async def review(
    task: str, *, agents: Agents, envs: Envs, params: FlowParams, ctx: FlowContext
) -> None:
    """Review the current diff and write the findings to REVIEW.md."""
    reviewer = agents["reviewer"]
    session = await reviewer.spawn()
    await reviewer.run(
        f"Write what is wrong with the diff to REVIEW.md.\\n\\n{task}",
        session=session,
    )
'''

#: What the reviewer answers, and the file it writes.
_FOUND = {
    "REVIEW.md": {
        "text": (
            "Wrote REVIEW.md: an unknown discount code is not refused, and nothing"
            " tests it."
        ),
        "tools": [
            {
                "name": "Bash",
                "input": {"command": "git diff"},
                "result": "1 file changed, 6 insertions(+), 1 deletion(-)",
                "takes": 0.8,
            }
        ],
        "writes": {
            "REVIEW.md": "# Review\n\n- An unknown discount code is not refused.\n"
        },
        "after": 0.8,
    }
}


def _git(at: Path, *argv: str) -> str:
    said = subprocess.run(
        ["git", "-c", "user.name=Alex Kim", "-c", "user.email=alex@example.com", *argv],
        cwd=at,
        check=True,
        capture_output=True,
        text=True,
    )
    return said.stdout.strip()


#: The flow's `review/hmz.toml`, as the page writes it.
_MANIFEST = f"""format = "0"
type = "flow"
id = "review"
name = "Review"
description = "{_ABOUT}"

[entries.main]
function = "review:review"
"""

#: The flowverse's `hmz.toml` and its ref, `flows/review/hmz.toml`, as the page writes them.
_FLOWVERSE = (
    'format = "0"\ntype = "flowverse"\nname = "Alex\'s flows"\nflows = "flows"\n'
)
_REF = f'format = "0"\ntype = "ref"\n[ref]\nof = "flow"\nurl = "git+https://github.com/{_REPO}#review"\n'


def _released(tmp_path: Path, version: str) -> None:
    """Tags a version of the flow in its repository, and points the person's flowverse at it."""
    github = tmp_path / "no-github" / "alex"
    repo = github / "review-flow"
    if not repo.exists():
        (repo / "review").mkdir(parents=True)
        (repo / "review" / "review.py").write_text(_REVIEW)
        (repo / "review" / "hmz.toml").write_text(_MANIFEST)
        (repo / "README.md").write_text(f"# review\n\n{_ABOUT}\n")
        _git(repo, "init", "-q", "-b", "main")
    else:
        (repo / "review" / "review.py").write_text(
            _REVIEW.replace("Write what is wrong", "Write, file by file, what is wrong")
        )
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", f"review {version}")
    _git(repo, "tag", f"v{version}")
    listing = github / "flowverse"
    if not listing.exists():
        (listing / "flows" / "review").mkdir(parents=True)
        (listing / "hmz.toml").write_text(_FLOWVERSE)
        (listing / "flows" / "review" / "hmz.toml").write_text(_REF)
        _git(listing, "init", "-q", "-b", "main")
        _git(listing, "add", "-A")
        _git(listing, "commit", "-q", "-m", "review")


async def _settled(pilot: Pilot[None], seconds: float = 0.4) -> None:
    await pilot.pause(seconds)
    await pilot.pause()


def test_a_release_is_run_by_its_url(world: World, tmp_path: Path) -> None:
    _released(tmp_path, "0.1.0")
    world.says(_FOUND)
    reel = shots.Reel(f"{_PAGE}-exec")
    reel.cli(
        [
            "hmz",
            "run",
            "-f",
            f"git+https://github.com/{_REPO}@v0.1.0#review",
            "-a",
            f"reviewer={AGENT}",
            "-p",
            "budget.output_tokens=20000",
            "the checkout module",
        ],
        rows=10,
        frames=8,
    )
    reel.save()
    # And installed, it runs by the name the page gives it.
    world.call("flowverses.add", url=_INDEX, name=_VERSE)
    world.call("flowverses.install", flow=f"@{_VERSE}/review", version="v0.1.0")
    subprocess.run(
        [
            "hmz",
            "run",
            "-f",
            f"@{_VERSE}/review",
            "-a",
            f"reviewer={AGENT}",
            "-p",
            "budget.output_tokens=20000",
            "the checkout module",
        ],
        check=True,
        capture_output=True,
    )


def test_a_flowverse_is_added_and_its_flow_installed_updated_and_switched(
    world: World, tmp_path: Path
) -> None:
    official(world, tmp_path)
    _released(tmp_path, "0.1.0")
    with world.page(desktop=True) as page:
        go(page, "/flows")
        expect(
            page.get_by_role("button", name=re.compile("ralph_loop"))
        ).to_be_visible()

        # -- the index is added, and the flow installed out of it -----------------------
        reel = shots.Reel(f"{_PAGE}-add", window="desktop")
        tab = page.get_by_role("tab", name="Flowverses")
        reel.web(page, hold=1.3, pointer=tab, click=True)
        tab.click()
        expect(page.get_by_text("stateful_ralph", exact=True)).to_be_visible()
        add = page.get_by_role("button", name="Add flowverse")
        reel.web(page, hold=1.2, pointer=add, click=True)
        add.click()
        url = page.get_by_role("textbox", name="URL")
        expect(url).to_be_visible()
        reel.web(page, hold=0.8, pointer=url, click=True)
        reel.type(page, url, _INDEX, per=5)
        reel.type(page, page.get_by_role("textbox", name="Name"), _VERSE, per=4)
        submit = page.get_by_role("button", name="Add", exact=True)
        reel.web(page, hold=0.9, pointer=submit, click=True)
        submit.click()
        install = page.get_by_role("button", name="Install", exact=True)
        expect(install).to_be_visible()
        reel.web(page, hold=1.6, pointer=install, click=True)
        install.click()
        expect(page.get_by_text("v0.1.0 installed")).to_be_visible()
        expect(page.get_by_role("button", name="Switch")).to_be_visible()
        reel.web(page, hold=3.5, poster=True)
        reel.save()

        # -- what is installed, opened ----------------------------------------------------
        page.get_by_role("tab", name="Installed").click()
        card = page.locator(f'[data-flow="@{_VERSE}/review"]')
        card.click()
        expect(page.get_by_role("link", name="New epic")).to_be_visible()
        expect(page.get_by_text("reviewer", exact=True)).to_be_visible()
        shots.web(page, f"{_PAGE}-installed", window="desktop")

        # -- a newer release is listed, fetched, and updated to ---------------------------
        _released(tmp_path, "0.2.0")
        page.get_by_role("tab", name="Flowverses").click()
        page.get_by_role("tab", name=_VERSE).click()
        fetch = page.get_by_role("button", name="Fetch")
        expect(fetch).to_be_visible()
        fetch.click()
        expect(page.get_by_text("1 update", exact=True)).to_be_visible()
        page.get_by_role("tab", name="Installed").click()
        expect(card).to_contain_text("v0.2.0 out")
        card.click()
        update = page.get_by_role("button", name="Update to v0.2.0")
        expect(update).to_be_visible()
        shots.web(page, f"{_PAGE}-update", window="desktop", pointer=update)
        update.click()
        expect(page.get_by_text("1 update", exact=True)).to_have_count(0)
        expect(card).to_contain_text("v0.2.0")

        # -- and an older one switched back to ------------------------------------------
        page.get_by_role("tab", name="Flowverses").click()
        page.get_by_role("tab", name=_VERSE).click()
        expect(page.get_by_text("v0.2.0 installed")).to_be_visible()
        pick = page.get_by_role("combobox", name="Version of review")
        pick.select_option("v0.1.0")
        switch = page.get_by_role("button", name="Switch")
        shots.web(
            page,
            f"{_PAGE}-switch",
            clip=page.locator(".flow-detail"),
            pad=52,
            pointer=switch,
        )


async def test_the_same_is_done_in_the_terminal(world: World, tmp_path: Path) -> None:
    official(world, tmp_path, installed=())
    _released(tmp_path, "0.1.0")
    world.call("flowverses.add", url=_INDEX, name=_VERSE)
    world.call("flowverses.install", flow=f"@{_VERSE}/review", version="v0.1.0")
    _released(tmp_path, "0.2.0")
    world.call("flowverses.fetch", name=_VERSE)
    async with world.tui(size=(100, 28)) as (app, pilot):
        await shows(pilot, MODEL)
        await _settled(pilot)
        reel = shots.Reel(f"{_PAGE}-terminal")
        await pilot.press(*"/flow")
        await pilot.pause()
        reel.tui(app, hold=1.0, keys="/flow")
        await pilot.press("enter")
        await on(pilot, Flows)
        await shows(pilot, f"@{_VERSE}/review")
        await _settled(pilot)
        reel.tui(app, hold=1.8, keys="enter", caption="what is installed")
        await pilot.press("tab")
        await _settled(pilot)
        await pilot.press("enter")
        await shows(pilot, _INDEX)
        await _settled(pilot)
        reel.tui(app, hold=1.6, keys="tab enter", caption="Browse Flowverses")
        await onto(pilot, _VERSE)
        await pilot.press("enter")
        await shows(pilot, "v0.2.0")
        await _settled(pilot)
        reel.tui(app, hold=1.6, keys="down enter", caption="into team")
        await pilot.press("enter")
        await shows(pilot, "Versions of review")
        await _settled(pilot)
        reel.tui(app, hold=1.8, keys="enter", caption="its releases")
        await onto(pilot, "v0.2.0")
        await _settled(pilot)
        reel.tui(app, hold=1.0, keys="up", caption="to v0.2.0")
        await pilot.press("enter")
        await shows(pilot, "v0.2.0 is installed")
        await _settled(pilot)
        reel.tui(app, hold=3.5, keys="enter", caption="on v0.2.0", poster=True)
        reel.save()


async def test_a_flowverse_is_added_in_the_terminal(
    world: World, tmp_path: Path
) -> None:
    official(world, tmp_path, installed=())
    _released(tmp_path, "0.1.0")
    async with world.tui(size=(100, 24)) as (app, pilot):
        await shows(pilot, MODEL)
        await pilot.press(*"/flow", "enter")
        await on(pilot, Flows)
        await _settled(pilot)
        await pilot.press("tab", "enter")
        await shows(pilot, "humanfia/flowverse")
        await _settled(pilot)
        await pilot.press("tab", "enter")
        await shows(pilot, "Add flowverse")
        await pilot.press(*_INDEX)
        await pilot.pause(0.3)
        await pilot.press("enter")
        await pilot.pause(0.3)
        await pilot.press(*_VERSE)
        await _settled(pilot)
        shots.tui(app, f"{_PAGE}-terminal-add")
        # And the form does what the page says of it: an enter keeps the name, another answers it.
        for key in ("enter", "enter"):
            await pilot.press(key)
            await pilot.pause(0.3)
        await shows(pilot, f"{_INDEX} · 1 flow")
