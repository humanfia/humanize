"""`hmz-web` and flows named by a path or an id: the catalogue, a flow shown, and a new epic of one.

A flow named by a path here is a real one, on this machine: a directory whose `hmz.toml` says
it is a flow of two entry points, `x` and `y`. A flow named by an id, and the catalogue that
lists it, are answered on the wire: nothing is fetched here. The page shows each from its
`hmz.toml` alone, says beside Load where it is, the machine, and that its code runs there as
the user, outside the sandbox; and fetches, runs, checks or reads the params of nothing until
Load, or the start, is pressed. What was fetched is said once it
was.
"""

from __future__ import annotations

import urllib.parse
from typing import TYPE_CHECKING, Any

import pytest
from playwright.sync_api import expect

from tests.e2e.web.doubles_browser import (
    ENGINES,
    Wire,
    catalogue,
    comes,
    go,
    loaded,
    opened,
)
from tests.support.doubles_core import install
from tests.support.doubles_web import served

if TYPE_CHECKING:
    from pathlib import Path

#: Local is a daemon of this process, which the page reaches over `/rpc` as any other.
pytestmark = pytest.mark.usefixtures("daemon")

#: A flow of two entry points, `x` and `y`: one agent, one turn, each.
_FLOW = '''
from hmz.flows import (
    Agent, AgentCollection, EnvCollection, FlowContext, FlowParams, LocalEnv, flow,
)


class Agents(AgentCollection):
    """The one."""

    solo: Agent


class Envs(EnvCollection):
    """Where it works."""

    workspace: LocalEnv


@flow(agents=Agents, envs=Envs, params=FlowParams)
async def x(
    task: str, *, agents: Agents, envs: Envs, params: FlowParams, ctx: FlowContext
) -> str:
    """One agent, one turn."""
    one = agents["solo"]
    return await one.run(task, session=await one.spawn(), env=envs["workspace"])


@flow(agents=Agents, envs=Envs, params=FlowParams)
async def y(
    task: str, *, agents: Agents, envs: Envs, params: FlowParams, ctx: FlowContext
) -> str:
    """One agent, one turn, again."""
    one = agents["solo"]
    return await one.run(task, session=await one.spawn(), env=envs["workspace"])
'''

#: A flow the catalogue lists, by its whole id: on github.com, its repository and directory.
_ID = "github.com/humanfia/basic-flows/goal"

#: The commit its repository is said to be at, once it is fetched.
_COMMIT = "c" * 40

#: What runs or fetches a flow, or reads what its code declares: asked of nothing until a press.
_RUNS = ("flows.check", "flows.params")


@pytest.fixture
def two(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A flow of two entry points on this machine, named by its path."""
    install(tmp_path, monkeypatch)
    at = tmp_path / "two"
    at.mkdir()
    (at / "two.py").write_text(_FLOW)
    (at / "hmz.toml").write_text(
        'format = "0"\ntype = "flow"\nname = "Two"\n'
        'description = "Two ways in."\n\n'
        '[entries.x]\nfunction = "two:x"\nname = "X"\ndescription = "The first way in."\n\n'
        '[entries.y]\nfunction = "two:y"\nname = "Y"\ndescription = "The second way in."\n'
    )
    return at


def _declared(params: dict[str, Any]) -> dict[str, Any]:
    """What Local would say of the flow `_ID` names: from its `hmz.toml`, or loaded as well."""
    load = bool(params.get("load"))
    said: dict[str, Any] = {
        "name": "goal",
        "ref": f"{_ID}:main",
        "description": "Works to a goal",
        "entries": [{"key": "main", "name": "goal", "description": ""}],
        "remembered": {},
        "resumable": False if load else None,
        "resumes": False if load else None,
        "resumed": "",
        "agents": [] if load else None,
        "envs": [] if load else None,
        "params": {} if load else None,
    }
    if load:
        said["fetched"] = [
            {
                "machine": "local",
                "repository": "github.com/humanfia/basic-flows",
                "version": params["flow"].partition("@")[2].partition(":")[0] or None,
                "commit": _COMMIT,
                "before": None,
                "first": True,
            }
        ]
    return {"result": said}


def _loads(wire: Wire) -> list[bool]:
    """Whether each `flows.get` the page asked so far loaded the flow."""
    return [bool((one or {}).get("load")) for one in wire.params("flows.get")]


def _asked(wire: Wire) -> list[str]:
    """Every method the page asked so far, in order."""
    return [method for method, _ in wire.calls]


@pytest.mark.parametrize("engine", ENGINES)
def test_the_catalogue_lists_a_flow_by_its_id_and_shows_it_unloaded_until_load(
    engine: str,
) -> None:
    """A flow of the catalogue, shown from its hmz.toml."""
    wire = Wire(
        faked={
            **catalogue(
                {
                    "id": _ID,
                    "description": "Works to a goal",
                    "versions": ["v1.1.0", "v1.0.0"],
                }
            ),
            "flows.get": _declared,
        }
    )
    with served() as site, opened(site, engine=engine, routed=wire.routes) as page:
        go(page, "/flows")
        head = page.locator("[data-hmz=catalog]")
        expect(head).to_contain_text("Catalogue")
        expect(head).to_contain_text("github.com/humanfia/flowverse")
        card = page.locator(f".card[data-flow='{_ID}']")
        expect(card).to_contain_text("goal")
        expect(card).to_contain_text("v1.1.0")
        expect(card).to_contain_text("Works to a goal")
        # No flowverse is added, installed, updated or forked here: nothing offers it.
        for gone in ("Add flowverse", "Install", "Update", "Uninstall", "Copy here"):
            expect(page.get_by_role("button", name=gone, exact=True)).to_have_count(0)
        card.click()
        shown = page.locator(".flow-detail")
        expect(shown.locator("h2")).to_have_text("goal")
        expect(shown.locator("[data-hmz=flow-ref]")).to_have_text(f"{_ID}:main")
        # Beside Load: the host, repository, directory and version, the machine, and what
        # loading it does.
        said = shown.locator("[data-hmz=flow-load-said]")
        expect(said.locator("[data-hmz=load-host]")).to_have_text("github.com")
        expect(said.locator("[data-hmz=load-repository]")).to_have_text(
            "humanfia/basic-flows"
        )
        expect(said.locator("[data-hmz=load-directory]")).to_have_text("goal")
        expect(said.locator("[data-hmz=load-version]")).to_have_text(
            "its default branch"
        )
        expect(said.locator("[data-hmz=load-machine]")).to_have_text("This machine")
        expect(said.locator("[data-hmz=load-runs]")).to_contain_text(
            "runs there as you, outside the sandbox"
        )
        page.wait_for_timeout(500)
        assert _loads(wire) == [False]
        assert not set(_RUNS) & set(_asked(wire))
        # A version picked is the version a new epic of it is started at.
        shown.locator("[data-hmz=flow-version]").select_option("v1.0.0")
        expect(shown.locator("[data-hmz=flow-new]")).to_have_attribute(
            "href",
            "#/new?flow=" + urllib.parse.quote(f"{_ID}@v1.0.0", safe=""),
        )
        # Pressed, it is loaded, and what was fetched for it is said.
        shown.locator("[data-hmz=flow-load]").click()
        fetched = shown.locator("[data-hmz=fetched]")
        expect(fetched).to_contain_text(
            f"github.com/humanfia/basic-flows at its default branch is commit {_COMMIT}"
            " on local."
        )
        expect(fetched).to_contain_text("The first of that repository there")
        assert _loads(wire) == [False, True]
        expect(shown.locator("[data-hmz=flow-load]")).to_have_count(0)


@pytest.mark.parametrize("engine", ENGINES)
def test_a_catalogue_that_lists_nothing_says_so_and_what_it_skipped(
    engine: str,
) -> None:
    listed = {
        "catalog": "github.com/humanfia/flowverse",
        "flows": [],
        "skipped": [{"at": "flows/broken", "why": "its hmz.toml cannot be read"}],
    }
    wire = Wire(faked={"catalog.list": lambda _: {"result": listed}})
    with served() as site, opened(site, engine=engine, routed=wire.routes) as page:
        go(page, "/flows")
        lists = page.locator("[data-hmz=flows]")
        expect(lists).to_contain_text("This catalogue lists no flow.")
        expect(lists).to_contain_text("Name a flow by its path or its id above.")
        skipped = page.locator("[data-hmz=flows-skipped]")
        expect(skipped.locator("summary")).to_have_text("1 skipped")
        skipped.locator("summary").click()
        expect(skipped.locator("[data-hmz=skipped]")).to_contain_text(
            "its hmz.toml cannot be read"
        )


@pytest.mark.parametrize("engine", ENGINES)
def test_a_flow_named_by_its_path_is_shown_and_loaded_only_by_the_press(
    two: Path, engine: str
) -> None:
    """A path typed on the Flows page."""
    wire = Wire(faked=catalogue())
    with served() as site, opened(site, engine=engine, routed=wire.routes) as page:
        go(page, "/flows")
        named = page.locator("[data-hmz=flow-named]")
        named.get_by_label("A path or an id").fill(str(two))
        named.get_by_role("button", name="Show", exact=True).click()
        shown = page.locator(".flow-detail")
        expect(shown.locator("h2")).to_have_text("Two")
        expect(shown.locator("[data-hmz=entries]")).to_contain_text(":x")
        expect(shown.locator("[data-hmz=entries]")).to_contain_text(":y")
        said = shown.locator("[data-hmz=flow-load-said]")
        expect(said.locator("[data-hmz=load-path]")).to_have_text(str(two))
        expect(said.locator("[data-hmz=load-host]")).to_have_count(0)
        expect(said.locator("[data-hmz=load-machine]")).to_have_text("This machine")
        page.wait_for_timeout(500)
        assert _loads(wire) == [False]
        # The address names it, and opens on it again.
        page.reload()
        expect(shown.locator("h2")).to_have_text("Two")
        assert _loads(wire) == [False, False]
        shown.locator("[data-hmz=flow-load]").click()
        declared = shown.locator("[data-hmz=flow-declared]")
        expect(declared).to_contain_text("solo")
        expect(declared).to_contain_text("workspace")
        assert _loads(wire) == [False, False, True]
        # A path is used where it is: nothing was fetched, and nothing is said to be.
        expect(declared.locator("[data-hmz=fetched]")).to_have_count(0)


@pytest.mark.parametrize("engine", ENGINES)
def test_a_new_epic_of_a_path_offers_its_entry_points_and_loads_only_by_the_press(
    two: Path, engine: str
) -> None:
    """Nothing of it is fetched, run, checked or asked its params before Load."""
    wire = Wire(faked=catalogue())
    with served() as site, opened(site, engine=engine, routed=wire.routes) as page:
        at = urllib.parse.quote(str(two), safe="")
        go(page, f"/new?workspace={site.here}&flow={at}")
        view = page.locator("[data-hmz=new-epic]")
        expect(view.locator("[data-hmz=composer-text]")).to_have_attribute(
            "placeholder", "What should Two do?"
        )
        expect(view.locator("[data-hmz=flow] b")).to_have_text("two")
        said = view.locator("[data-hmz=new-load]")
        expect(said.locator("[data-hmz=load-path]")).to_have_text(str(two))
        expect(said.locator("[data-hmz=load-runs]")).to_contain_text(
            "outside the sandbox"
        )
        # Its entry points, each picked by its key: the flow is named anew with it.
        entries = view.locator("[data-hmz=flow-entries]")
        expect(entries.locator("[data-entry]")).to_have_text(["x", "y"])
        entries.locator("[data-entry=y]").click()
        page.wait_for_url(lambda url: urllib.parse.quote(f"{two}:y", safe="") in url)
        expect(said.locator("[data-hmz=load-path]")).to_have_text(str(two))
        # Changed as it may be, nothing of the flow is fetched, run, checked or asked.
        view.locator("[data-hmz=composer-text]").fill("do it")
        page.wait_for_timeout(800)
        assert not any(_loads(wire))
        assert not set(_RUNS) & set(_asked(wire))
        # Loaded by the press: its roles are drawn, and it is checked from then on.
        loaded(page)
        expect(
            page.locator("[data-hmz=flow-setup] [data-hmz=role-row][data-role=solo]")
        ).to_be_visible()
        assert _loads(wire)[-1]
        asked = [one for one in wire.params("flows.get") if (one or {}).get("load")]
        assert asked[-1]["flow"] == f"{two}:y"
        comes(page, lambda: "flows.check" in _asked(wire))
