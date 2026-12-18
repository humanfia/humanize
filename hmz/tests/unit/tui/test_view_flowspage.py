"""`hmz.tui.views.flowspage`: the Flows page, over a daemon holding flows and flowverses."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, cast

import pytest
from textual.app import App
from textual.widgets import OptionList, Static

from hmz.tui import humanfia, shell
from hmz.tui.flows import menu, questions, shelf
from hmz.tui.shell import Hints
from hmz.tui.views.flowspage import VIEWS, FlowsPage

if TYPE_CHECKING:
    from collections.abc import Mapping


@dataclass
class _Daemon:
    """The daemon the page asks: a flowverse, `theirs`, with `kernel` installed behind it."""

    held: list[tuple[str, str]] = field(default_factory=lambda: [("kernel", "1.0.0")])
    did: list[tuple[str, ...]] = field(default_factory=list[tuple[str, ...]])

    def _listed(self) -> dict[str, Any]:
        return {
            "verses": [
                {
                    "name": "theirs",
                    "url": "https://x/y",
                    "fetched": True,
                    "fixed": False,
                    "edited": False,
                },
                {
                    "name": "gone",
                    "url": "/srv/gone",
                    "fetched": False,
                    "fixed": False,
                    "edited": False,
                    "error": "there is nothing at /srv/gone",
                },
            ],
            "installed": [
                {
                    "flow": f"@theirs/{listed}",
                    "verse": "theirs",
                    "id": listed,
                    "version": version,
                }
                for listed, version in self.held
            ],
            "updates": [
                {"flow": f"@theirs/{listed}", "from": version, "to": "1.1.0"}
                for listed, version in self.held
                if version != "1.1.0"
            ],
        }

    def asks(
        self,
        method: str,
        params: Mapping[str, Any] | None = None,
        *,
        writes: bool = False,
    ) -> dict[str, Any]:
        said = dict(params or {})
        if method == "flows.list":
            return {
                "flows": [
                    {"whose": "local", "name": "@local/mine", "about": "My own."},
                    *(
                        {
                            "whose": "theirs",
                            "name": f"@theirs/{one}",
                            "about": "A kernel.",
                        }
                        for one, _ in self.held
                    ),
                ],
                "skipped": [
                    {"whose": "local", "at": "/w/.hmz/flows/odd", "why": "no id"}
                ],
            }
        if method == "flowverses.get":
            versions = [
                {
                    "version": "1.1.0",
                    "semver": True,
                    "ref": "1.1.0",
                    "commit": "c" * 40,
                },
                {"version": "1.0.0", "semver": True},
                {"version": "nightly", "semver": False},
            ]
            return {
                "name": said["name"],
                "error": "",
                "flows": [
                    {
                        "id": "kernel",
                        "flow": "@theirs/kernel",
                        "kind": "ref",
                        "name": "Kernel",
                        "description": "A kernel.",
                        "url": "git+https://h/kernel",
                        "default": "1.1.0",
                        "versions": versions,
                    }
                ],
                "skipped": [{"at": "/v/flows/bad", "why": "no hmz.toml"}],
            }
        assert writes or method == "flowverses.list"
        if method == "flowverses.install":
            self.did.append(("install", said["flow"], said["version"]))
            self.held = [("kernel", said["version"])]
        elif method == "flowverses.uninstall":
            self.did.append(("uninstall", said["flow"]))
            self.held = []
        return self._listed()


#: The views this module is about.
OWN = ("flows", "download", "import", "export")


@pytest.fixture(autouse=True)
def own_views(monkeypatch: pytest.MonkeyPatch) -> None:
    """Only this module's views: what another view does beside them is its own test's."""
    found = {name: view for name, view in shell.views().items() if name in OWN}
    monkeypatch.setattr(shell, "views", lambda: found)


@pytest.fixture
def store(monkeypatch: pytest.MonkeyPatch) -> _Daemon:
    """The one daemon the page asks, in place of this machine's."""
    held = _Daemon()

    def asks(
        _shelf: shelf.Shelf,
        method: str,
        params: Mapping[str, Any] | None = None,
        *,
        writes: bool = False,
    ) -> dict[str, Any]:
        return held.asks(method, params, writes=writes)

    monkeypatch.setattr(shelf.Shelf, "asks", asks)
    return held


class _Stands(App[None]):
    """An interface that is the page and whether an epic is going, and nothing else."""

    going = False

    def __init__(self) -> None:
        super().__init__()
        self.told: list[str] = []

    def get_css_variables(self) -> dict[str, str]:
        return {**humanfia.FALLBACK, **super().get_css_variables()}

    def flow_running(self) -> bool:
        return self.going

    def on_flows_told(self, event: menu.Flows.Told) -> None:
        self.told.extend(event.lines)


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


@pytest.mark.usefixtures("store")
async def test_a_flow_with_a_newer_release_is_first_marked_and_counted() -> None:
    app = _Stands()
    async with app.run_test(size=(120, 30)) as pilot:
        await app.push_screen(FlowsPage())
        await pilot.pause()

        assert _said(app, "#title") == "FLOWS"
        assert _rows(app) == ["@theirs/kernel", "@local/mine"]
        assert "1 flow has a newer version" in _said(app, "#about")
        assert "Skipped local: /w/.hmz/flows/odd: no id" in _said(app, "#about")
        first = str(app.screen.query_one("#rows", OptionList).options[0].prompt)
        assert "1.0.0" in first
        assert "↑ 1.1.0" in first
        assert str(app.screen.query_one(Hints).render()) == (
            "enter Open   N New epic   U Update   S Switch   X Uninstall   "
            "tab Flowverses   esc Back"
        )


async def test_update_installs_the_newer_release_and_says_so(store: _Daemon) -> None:
    app = _Stands()
    async with app.run_test(size=(120, 30)) as pilot:
        await app.push_screen(FlowsPage())
        await pilot.pause()

        await pilot.press("u")
        await _settled(pilot, app)

        assert store.did == [("install", "@theirs/kernel", "1.1.0")]
        assert _said(app, "#said") == "@theirs/kernel 1.1.0 is installed."
        assert app.told == ["[dim]@theirs/kernel 1.1.0 is installed.[/dim]"]


async def test_uninstall_asks_first_by_name_and_keeps_the_flow_on_cancel(
    store: _Daemon,
) -> None:
    app = _Stands()
    async with app.run_test(size=(120, 30)) as pilot:
        page = FlowsPage()
        await app.push_screen(page)
        await pilot.pause()

        await pilot.press("x")
        await pilot.pause()
        asked = app.screen
        assert isinstance(asked, questions.Uninstalls)
        assert asked.asked == "Uninstall @theirs/kernel?"
        await pilot.press("escape")
        await _settled(pilot, app)
        assert store.did == []

        await pilot.press("x")
        await pilot.pause()
        cast("questions.Uninstalls", app.screen).dismiss("yes")
        await _settled(pilot, app)

        assert app.screen is page
        assert store.did == [("uninstall", "@theirs/kernel")]
        assert _rows(app) == ["@local/mine"]


async def test_an_update_left_behind_still_lands_and_is_said(store: _Daemon) -> None:
    app = _Stands()
    async with app.run_test(size=(120, 30)) as pilot:
        page = FlowsPage()
        await app.push_screen(page)
        await pilot.pause()

        await pilot.press("u", "escape")
        await _settled(pilot, app)

        assert app.screen is not page
        assert store.did == [("install", "@theirs/kernel", "1.1.0")]
        assert app.told == ["[dim]@theirs/kernel 1.1.0 is installed.[/dim]"]


async def test_new_epic_closes_the_page_and_sets_the_flow_up(
    store: _Daemon, monkeypatch: pytest.MonkeyPatch
) -> None:
    del store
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
        assert started == ["@theirs/kernel"]


async def test_nothing_is_installed_or_uninstalled_while_an_epic_is_going(
    store: _Daemon,
) -> None:
    app = _Stands()
    app.going = True
    async with app.run_test(size=(120, 30)) as pilot:
        page = FlowsPage()
        await app.push_screen(page)
        await pilot.pause()
        why = "An epic is going; flows are installed, updated and uninstalled once it ends."
        assert _said(app, "#held") == why

        await pilot.press("u")
        await _settled(pilot, app)
        await pilot.press("x")
        await _settled(pilot, app)

        assert app.screen is page
        assert store.did == []
        assert _said(app, "#said") == why


@pytest.mark.usefixtures("store")
async def test_tab_turns_to_the_flowverses_and_esc_goes_back_a_step_then_out() -> None:
    app = _Stands()
    async with app.run_test(size=(120, 30)) as pilot:
        page = FlowsPage()
        await app.push_screen(page)
        await pilot.pause()

        await pilot.press("tab")
        await pilot.pause()
        assert _rows(app) == ["theirs", "gone"]
        row = str(app.screen.query_one("#rows", OptionList).options[0].prompt)
        assert "archive https://x/y" in row
        assert "1 flow" in row
        assert "1 installed" in row
        assert "↑ 1 update" in row
        broken = str(app.screen.query_one("#rows", OptionList).options[1].prompt)
        assert "broken" in broken
        assert "local /srv/gone" in broken
        assert "there is nothing at /srv/gone" in broken
        assert "A Add flowverse" in str(app.screen.query_one(Hints).render())

        # A key the hint line does not say does nothing here.
        await pilot.press("u")
        await pilot.pause()
        assert _said(app, "#said") == ""

        await pilot.press("s")
        await pilot.pause()
        assert _rows(app) == ["theirs", "gone"]

        await pilot.press("escape")
        await pilot.pause()
        assert app.screen is not page


async def test_a_flowverse_lists_its_flows_and_a_flow_its_versions(
    store: _Daemon,
) -> None:
    app = _Stands()
    async with app.run_test(size=(140, 40)) as pilot:
        await app.push_screen(FlowsPage("verses"))
        await pilot.pause()

        await pilot.press("enter")
        await pilot.pause()
        assert _rows(app) == ["kernel"]
        row = str(app.screen.query_one("#rows", OptionList).options[0].prompt)
        assert "1.0.0  ↑ 1.1.0" in row
        assert "Kernel · A kernel. · points at git git+https://h/kernel" in row
        about = _said(app, "#about")
        assert "archive https://x/y" in about
        assert "Skipped /v/flows/bad: no hmz.toml" in about
        assert "enter Versions" in str(app.screen.query_one(Hints).render())

        await pilot.press("enter")
        await pilot.pause()
        assert _rows(app) == ["1.1.0", "1.0.0", "nightly"]
        prompts = [
            str(one.prompt) for one in app.screen.query_one("#rows", OptionList).options
        ]
        assert "↑ update  default" in prompts[0]
        assert "cccccccccccc" in prompts[0]
        assert "✔ Installed" in prompts[1]
        assert "other tag" in prompts[2]
        about = _said(app, "#about")
        assert "A ref to git git+https://h/kernel" in about
        assert "Default version: 1.1.0" in about

        await pilot.press("escape")
        await pilot.pause()
        await pilot.press("i")
        await _settled(pilot, app)
        assert store.did == [("install", "@theirs/kernel", "1.1.0")]
