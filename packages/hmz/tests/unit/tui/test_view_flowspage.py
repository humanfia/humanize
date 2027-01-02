"""`hmz.tui.views.flowspage`: the Flows page, over a daemon with a catalogue."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest
from textual.app import App
from textual.widgets import OptionList, Static

from hmz.tui import humanfia, shell
from hmz.tui.flows import shelf
from hmz.tui.pick import flowsetup
from hmz.tui.shell import Hints
from hmz.tui.views.flowspage import VIEWS, FlowsPage

if TYPE_CHECKING:
    from collections.abc import Mapping

GOAL = "github.com/humanfia/basic-flows/goal"

#: The views this module is about.
OWN = ("flows", "download", "import", "export")


@pytest.fixture(autouse=True)
def own_views(monkeypatch: pytest.MonkeyPatch) -> None:
    """Only this module's views: what another view does beside them is its own test's."""
    found = {name: view for name, view in shell.views().items() if name in OWN}
    monkeypatch.setattr(shell, "views", lambda: found)


@pytest.fixture
def asked(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, dict[str, Any]]]:
    """The one daemon the page asks, in place of this machine's, keeping what it was asked."""
    calls: list[tuple[str, dict[str, Any]]] = []

    def asks(
        _shelf: shelf.Shelf,
        method: str,
        params: Mapping[str, Any] | None = None,
        *,
        writes: bool = False,
    ) -> dict[str, Any]:
        del writes
        calls.append((method, dict(params or {})))
        assert method == "catalog.list"
        return {
            "catalog": "github.com/humanfia/flowverse",
            "flows": [
                {"id": GOAL, "description": "Works to a goal.", "versions": ["v1.1.0"]},
            ],
            "skipped": [{"at": "flows/odd", "why": "no id"}],
        }

    def rpc(_daemon: str, method: str, params: Any = None, **_: Any) -> Any:
        calls.append((method, dict(params or {})))
        assert method == "flows.get"
        return {
            "name": "goal",
            "ref": f"{GOAL}:main",
            "description": "Works to a goal.",
            "entries": [{"key": "main", "name": "goal", "description": ""}],
            "resumable": None,
            "resumes": None,
            "resumed": "",
            "agents": None,
            "envs": None,
            "params": None,
            "remembered": {},
        }

    flowsetup.forget_declared()
    monkeypatch.setattr(shelf.Shelf, "asks", asks)
    monkeypatch.setattr(flowsetup, "_rpc", rpc)
    monkeypatch.setattr(flowsetup, "_machine_wide", lambda _daemon: {"workspace": "/w"})
    return calls


class _Stands(App[None]):
    """An interface that is the page, and nothing else."""

    def get_css_variables(self) -> dict[str, str]:
        return {**humanfia.FALLBACK, **super().get_css_variables()}


def _said(app: App[None], held: str) -> str:
    return str(app.screen.query_one(held, Static).render())


def _rows(app: App[None]) -> list[str]:
    return [str(one.id) for one in app.screen.query_one("#rows", OptionList).options]


async def _settled(pilot: Any, app: App[None]) -> None:
    await app.workers.wait_for_complete()  # pyright: ignore[reportUnknownMemberType]
    await pilot.pause()


def test_the_page_is_the_flows_view_and_the_only_one_with_a_key() -> None:
    (view,) = VIEWS

    assert (view.name, view.zone, view.title) == ("flows", "page", "Flows")
    assert (view.key, view.hint) == ("ctrl+l", "Flows")
    assert shell.views()["flows"] is view


async def test_the_catalogue_is_listed_and_nothing_of_a_flow_is_asked(
    asked: list[tuple[str, dict[str, Any]]],
) -> None:
    """Listing the catalogue asks nothing of any flow."""
    app = _Stands()
    async with app.run_test(size=(120, 30)) as pilot:
        await app.push_screen(FlowsPage())
        await pilot.pause()

        assert _said(app, "#title") == "FLOWS"
        assert _rows(app) == [GOAL]
        assert "v1.1.0" in str(
            app.screen.query_one("#rows", OptionList).options[0].prompt
        )
        assert "Skipped flows/odd: no id" in _said(app, "#about")
        assert str(app.screen.query_one(Hints).render()) == (
            "enter Show   P Path or id   N New epic   esc Back"
        )
    assert asked == [("catalog.list", {})]


async def test_a_flow_shown_is_read_off_its_hmz_toml_with_what_loading_does_said(
    asked: list[tuple[str, dict[str, Any]]],
) -> None:
    """Shown without `load`, and what loading it does said."""
    app = _Stands()
    async with app.run_test(size=(120, 30)) as pilot:
        await app.push_screen(FlowsPage())
        await pilot.pause()

        await pilot.press("enter")
        await _settled(pilot, app)

        assert "goal" in _said(app, "#detail")
        assert f"ref {GOAL}:main" in _said(app, "#detail")
        about = _said(app, "#about")
        assert "repository humanfia/basic-flows" in about
        assert "this machine" in about
        assert "outside the sandbox" in about
    assert asked == [
        ("catalog.list", {}),
        ("flows.get", {"workspace": "/w", "flow": GOAL}),
    ]


async def test_new_epic_closes_the_page_and_opens_the_flow_there(
    asked: list[tuple[str, dict[str, Any]]], monkeypatch: pytest.MonkeyPatch
) -> None:
    started: list[str] = []
    app = _Stands()

    async def opens(_app: object, *, flow: str = "", folder: str = "") -> None:
        del folder
        started.append(flow)

    monkeypatch.setattr("hmz.tui.views.flowspage.newepic.opens", opens)
    async with app.run_test(size=(120, 30)) as pilot:
        page = FlowsPage()
        await app.push_screen(page)
        await pilot.pause()

        await pilot.press("n")
        await _settled(pilot, app)

        assert app.screen is not page
        assert started == [GOAL]
    assert [method for method, _ in asked] == ["catalog.list"]


@pytest.mark.usefixtures("asked")
async def test_esc_goes_back_from_a_flow_then_out() -> None:
    app = _Stands()
    async with app.run_test(size=(120, 30)) as pilot:
        page = FlowsPage()
        await app.push_screen(page)
        await pilot.pause()
        await pilot.press("enter")
        await _settled(pilot, app)
        assert page.has_class("reading")

        await pilot.press("escape")
        await pilot.pause()
        assert not page.has_class("reading")
        assert app.screen is page

        await pilot.press("escape")
        await _settled(pilot, app)
        assert app.screen is not page
