"""The Flows page and the transfer pages of the real interface, against real git on this machine.

A flowverse here is a real one, as `hmz web`'s own test makes one: a repository holding a flow,
tagged twice, and a flowverse -- another repository -- pointing at it. The page adds the index,
installs out of it, updates and uninstalls, as somebody would with the keys; an epic is
exported to a file and read back in, and one is downloaded out of a backup target.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
import tomlkit
from textual.widgets import OptionList

from hmz.sdk import Hmz
from hmz.tui import Humanize
from hmz.tui._internal.places import config
from hmz.tui.flows.menu import Flows
from hmz.tui.flows.questions import Fetches, Uninstalls
from hmz.tui.pick.runs import Exporting, ImportingEpic
from hmz.tui.views.flowspage import FlowsPage
from hmz.tui.views.transfers import Download, Export, Import, moving
from tests.support.doubles_core import declare
from tests.support.doubles_tui import (
    OWN,
    SIZE,
    contains_wrapped,
    on,
    onto,
    opened,
    opens,
    screen,
    shows,
    stand_in,
    typed,
    until,
    wrapped,
)
from tests.support.homes import QUIET
from tests.support.records import Epic, backs_up, epics

#: Every epic here is held by a daemon of the test's own.
pytestmark = [
    pytest.mark.usefixtures("daemon", "folds_fast", "loops"),
    pytest.mark.timeout(180),
]

#: What stands wherever a package is installed from.
_RUNS = (
    "A package may run a command of its own as it is installed or updated, with all your "
    "rights and outside the sandbox. Install only what you trust."
)

#: The flow the flowverse points at: one agent, one turn.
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
async def solo(
    task: str, *, agents: Agents, envs: Envs, params: FlowParams, ctx: FlowContext
) -> str:
    """One agent, one turn."""
    one = agents["solo"]
    return await one.run(task, session=await one.spawn(), env=envs["workspace"])
'''


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, asking: None) -> Path:
    """The stand-in `claude` on `PATH`, and a chat left that folds away at once."""
    del asking
    return stand_in(tmp_path, monkeypatch)


def _git(at: Path, *argv: str) -> str:
    said = subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", *argv],
        cwd=at,
        capture_output=True,
        text=True,
        check=True,
    )
    return said.stdout.strip()


@pytest.fixture
def index(tmp_path: Path) -> Path:
    """A flowverse on this machine pointing at `solo`, a repository tagged v1.0.0 and v1.1.0."""
    flow = tmp_path / "solo"
    flow.mkdir()
    (flow / "__init__.py").write_text(_FLOW)
    declare(flow, _FLOW)
    _git(flow, "init", "-q")
    _git(flow, "add", ".")
    _git(flow, "commit", "-qm", "solo")
    _git(flow, "tag", "v1.0.0")
    (flow / "__init__.py").write_text(_FLOW + "\n# again\n")
    _git(flow, "commit", "-qam", "again")
    _git(flow, "tag", "v1.1.0")
    listing = tmp_path / "theirs"
    (listing / "flows" / "solo").mkdir(parents=True)
    (listing / "hmz.toml").write_text(
        'format = "0"\ntype = "flowverse"\nname = "Theirs"\nflows = "flows"\n'
    )
    (listing / "flows" / "solo" / "hmz.toml").write_text(
        f'format = "0"\ntype = "ref"\n[ref]\nof = "flow"\nurl = "git+{flow.as_uri()}"\n'
    )
    _git(listing, "init", "-q")
    _git(listing, "add", ".")
    _git(listing, "commit", "-qm", "index")
    return listing


#: A flow of two entry points, held in the flowverse itself.
_PAIR = '''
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
async def plan(
    task: str, *, agents: Agents, envs: Envs, params: FlowParams, ctx: FlowContext
) -> str:
    """Plans the task."""
    one = agents["solo"]
    return await one.run(task, session=await one.spawn(), env=envs["workspace"])


@flow(agents=Agents, envs=Envs, params=FlowParams)
async def build(
    task: str, *, agents: Agents, envs: Envs, params: FlowParams, ctx: FlowContext
) -> str:
    """Builds what was planned."""
    one = agents["solo"]
    return await one.run(task, session=await one.spawn(), env=envs["workspace"])
'''


@pytest.fixture
def mixed(tmp_path: Path) -> Path:
    """A directory flowverse: a flow of two entry points it holds, a ref, and a broken one.

    The ref to a flow points at `solo`, a repository tagged v1.0.0, v1.1.0 and `other`.
    """
    flow = tmp_path / "solo"
    flow.mkdir()
    (flow / "__init__.py").write_text(_FLOW)
    declare(flow, _FLOW)
    _git(flow, "init", "-q")
    _git(flow, "add", ".")
    _git(flow, "commit", "-qm", "solo")
    _git(flow, "tag", "v1.0.0")
    (flow / "__init__.py").write_text(_FLOW + "\n# again\n")
    _git(flow, "commit", "-qam", "again")
    _git(flow, "tag", "v1.1.0")
    _git(flow, "tag", "other")
    verse = tmp_path / "mixed"
    (verse / "flows" / "pair").mkdir(parents=True)
    (verse / "hmz.toml").write_text(
        'format = "0"\ntype = "flowverse"\nname = "Mixed"\nflows = "flows"\n'
    )
    (verse / "flows" / "pair" / "__init__.py").write_text(_PAIR)
    declare(verse / "flows" / "pair", _PAIR)
    (verse / "flows" / "solo").mkdir()
    (verse / "flows" / "solo" / "hmz.toml").write_text(
        f'format = "0"\ntype = "ref"\n[ref]\nof = "flow"\nurl = "git+{flow.as_uri()}"\n'
    )
    (verse / "flows" / "broken").mkdir()
    (verse / "flows" / "broken" / "hmz.toml").write_text(
        'format = "0"\ntype = "nonsense"\n'
    )
    return verse


def _rows(app: Humanize) -> list[str]:
    """The ids of the rows the page on top lists that can be picked."""
    listing = app.screen.query_one("#rows", OptionList)
    return [str(one.id) for one in listing.options if one.id]


async def _onto(pilot: Any, app: Humanize, row: str) -> None:
    """Walks the cursor of the page on top on to one row."""
    listing = app.screen.query_one("#rows", OptionList)
    await until(pilot, lambda: row in _rows(app), f"the row {row}")
    at = [str(one.id) for one in listing.options].index(row)
    for _ in range(len(listing.options) + 1):
        if listing.highlighted == at:
            return
        await pilot.press("down" if (listing.highlighted or 0) < at else "up")
    assert listing.highlighted == at


async def test_a_flow_is_installed_updated_and_uninstalled_from_the_flows_page(
    workspace: Path, index: Path
) -> None:
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await opened(pilot)
        await shows(pilot, "^L Flows")

        await pilot.press("ctrl+l")
        page = await on(pilot, FlowsPage)
        await shows(pilot, "FLOWS", "▸ INSTALLED", "FLOWVERSES", "goal")
        assert "@theirs/solo" not in _rows(app)

        # A flowverse is added, by where it is and what to call it.
        await pilot.press("tab")
        await shows(pilot, "▸ FLOWVERSES", "A Add flowverse")
        await pilot.press("a")
        await on(pilot, Fetches)
        await pilot.press(*str(index), "enter", *"theirs", "enter")
        await pilot.click("#act-done")
        await on(pilot, FlowsPage)
        await shows(pilot, "Fetched theirs.", "1 flow")

        # The older of its two versions is installed out of it.
        await _onto(pilot, app, "theirs")
        await pilot.press("enter")
        await shows(pilot, "solo", "v1.1.0", "I Install")
        await wrapped(pilot, _RUNS)
        await pilot.press("enter")
        await shows(pilot, "Versions of solo", "A ref to git")
        await wrapped(pilot, _RUNS)
        await _onto(pilot, app, "v1.0.0")
        await pilot.press("enter")
        await shows(pilot, "@theirs/solo v1.0.0 is installed.")

        # Under Installed it is first, marked as having a newer version, and counted.
        await pilot.press("escape", "escape", "tab")
        await shows(pilot, "▸ INSTALLED", "1 flow has a newer version", "↑ v1.1.0")
        await wrapped(pilot, _RUNS)
        assert _rows(app)[0] == "@theirs/solo"

        # Opened: what it says of itself, and what it declares.
        await _onto(pilot, app, "@theirs/solo")
        await pilot.press("enter")
        await shows(pilot, "One agent, one turn.", "AGENTS", "solo", "U Update")
        await wrapped(pilot, _RUNS)

        # Updated, there is nothing left here to install, and nothing is said of it.
        await pilot.press("u")
        await shows(pilot, "@theirs/solo v1.1.0 is installed.")
        assert not contains_wrapped(screen(app), _RUNS)
        assert "newer version" not in screen(app)

        # Uninstalling asks first, by name; walking out of the question keeps it.
        await pilot.press("x")
        await on(pilot, Uninstalls)
        await shows(pilot, "Uninstall @theirs/solo?")
        await pilot.press("escape")
        await on(pilot, FlowsPage)
        assert Hmz().flows.verses.installed()[-1].called == "@theirs/solo"

        await pilot.press("x")
        await on(pilot, Uninstalls)
        await pilot.press("enter")
        await on(pilot, FlowsPage)
        await shows(pilot, "@theirs/solo is uninstalled.", "▸ INSTALLED")
        assert "@theirs/solo" not in _rows(app)

        # The key that opened the page closes it, and what was done is in the transcript.
        await pilot.press("ctrl+l")
        await until(pilot, lambda: app.screen is not page, "the page to close")
        await shows(pilot, "@theirs/solo is uninstalled.")
    assert "@theirs/solo" not in [one.called for one in Hmz().flows.verses.installed()]


async def test_flow_says_what_a_package_may_run_wherever_it_installs_one(
    workspace: Path, index: Path
) -> None:
    Hmz().flows.verses.add(str(index), "theirs")
    Hmz().flows.verses.install("@theirs/solo", "v1.0.0")
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await opened(pilot)
        await typed(pilot, "/flow")
        await on(pilot, Flows)
        # Where Update stands: the flows installed, one of them behind, and that one's own page.
        await shows(pilot, "Flows ready to run here", "@theirs/solo")
        await wrapped(pilot, _RUNS)
        await opens(pilot, "@theirs/solo")
        await shows(pilot, "Set up each role")
        await wrapped(pilot, _RUNS)

        # And where Install stands: the flows of a flowverse, and the versions of one.
        await pilot.press("escape")
        await shows(pilot, "Flows ready to run here")
        await pilot.press("escape")
        await opens(pilot, "verses")
        await opens(pilot, "theirs")
        await shows(pilot, "The flows theirs lists")
        await wrapped(pilot, _RUNS)
        await opens(pilot, "solo")
        await shows(pilot, "Versions of solo")
        await wrapped(pilot, _RUNS)


async def test_nothing_is_installed_from_the_flows_page_while_an_epic_is_going(
    workspace: Path, index: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    Hmz().flows.verses.add(str(index), "theirs")
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await opened(pilot)
        monkeypatch.setattr(app, "flow_running", lambda: True)
        await pilot.press("ctrl+l")
        await on(pilot, FlowsPage)
        await shows(pilot, "An epic is going; flows are installed")

        await pilot.press("tab")
        await _onto(pilot, app, "theirs")
        await pilot.press("enter")
        await shows(pilot, "solo")
        await pilot.press("i")
        await pilot.pause()

    assert Hmz().flows.verses.installed() == []


async def test_a_version_tagged_since_the_last_fetch_is_said_as_it_opens(
    workspace: Path, index: Path
) -> None:
    Hmz().flows.verses.add(str(index), "theirs")
    Hmz().flows.verses.install("@theirs/solo", "v1.0.0")
    # The flow is tagged once more after the flowverse was fetched, which opening fetches.
    _git(index.parent / "solo", "tag", "v1.2.0")

    async with Humanize().run_test(size=SIZE) as pilot:
        await shows(
            pilot,
            "Flow updates available: @theirs/solo v1.0.0 ↑ v1.2.0; install them from `/flow`.",
        )


async def test_an_epic_is_exported_from_the_export_page_and_imported_back(
    workspace: Path,
) -> None:
    with Epic(OWN, "here", workspace) as here:
        pass
    archive = Path.home() / "out.hmzepic"
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await opened(pilot)

        await app.shell.opens("export")
        await on(pilot, Export)
        await shows(pilot, "EXPORT", "No transfer yet.", "enter Export")
        await _onto(pilot, app, here.path.name)
        await pilot.press("enter")
        await on(pilot, Exporting)
        await pilot.press(*"~/out.hmzepic", "enter", "enter")
        await on(pilot, Export)
        await until(pilot, archive.exists, "the archive")
        await shows(pilot, f"Exported {here.path.name} to ~/out.hmzepic")

        # Left and opened again, the page still says what came of it.
        await pilot.press("escape")
        await until(pilot, lambda: len(app.screen_stack) == 1, "the page to close")
        shutil.rmtree(here.path)

        # Nothing imported yet, so the page asks for the file as it opens.
        await app.shell.opens("import")
        await on(pilot, ImportingEpic)
        await pilot.press(*"~/out.hmzepic", "enter", "enter")
        await on(pilot, Import)
        await shows(pilot, "IMPORT", f"Exported {here.path.name}", "enter Import")
        await until(pilot, here.path.is_dir, "the epic to be read back in")
        await shows(pilot, "Imported into")

        (exporting, importing) = moving(app)
        assert (exporting.kind, exporting.done, exporting.failed) == (
            "export",
            True,
            False,
        )
        assert (importing.kind, importing.failed) == ("import", False)
    assert epics(workspace) == [here.path]


def _bare(tmp_path: Path) -> Path:
    at = tmp_path / "lab.git"
    subprocess.run(["git", "init", "-q", "--bare", str(at)], check=True)
    return at


def _targets(*targets: dict[str, Any]) -> None:
    config().mkdir(parents=True, exist_ok=True)
    (config() / "settings.toml").write_text(
        QUIET + tomlkit.dumps({"backup": {"targets": list(targets), "defaults": []}})
    )


async def test_an_epic_is_downloaded_from_the_download_page(
    workspace: Path, tmp_path: Path
) -> None:
    _targets({"name": "lab", "url": str(_bare(tmp_path))})
    with Epic("chat", "fix the build", workspace) as epic:
        pass
    backs_up(epic.path, "lab")
    shutil.rmtree(epic.path)
    (held,) = Hmz().backups.listed("lab")

    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await opened(pilot)
        await app.shell.opens("download")
        await on(pilot, Download)
        await shows(pilot, "DOWNLOAD", "Download from lab", held.machine)
        await shows(pilot, "fix the build · done", "enter Download", "F Fetch")

        await _onto(pilot, app, held.key)
        await pilot.press("enter")
        await until(pilot, epic.path.is_dir, "the epic to land")
        await shows(pilot, f"Downloaded {epic.path.name} into", "· Here")

        await pilot.press("enter")
        await shows(pilot, "is here already")
        await pilot.press("escape")
        await until(pilot, lambda: len(app.screen_stack) == 1, "the page to close")
        await shows(pilot, f"Downloaded {epic.path.name} into")
    assert epics(workspace) == [epic.path]


async def test_a_flowverse_shows_where_it_is_its_flows_versions_and_what_it_skipped(
    workspace: Path, mixed: Path, tmp_path: Path
) -> None:
    Hmz().flows.verses.add(str(mixed), "t")
    # A ref to a flowverse of the workspace's whose name is taken: passed over, with why.
    taken = workspace / ".hmz" / "flows" / "official"
    taken.mkdir(parents=True)
    (taken / "hmz.toml").write_text(
        f'format = "0"\ntype = "ref"\n[ref]\nof = "flowverse"\nurl = "{mixed}"\n'
    )
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await opened(pilot)
        await pilot.press("ctrl+l")
        await on(pilot, FlowsPage)

        # The flowverse: a directory on this machine named in your flows, the flows it
        # lists, and the ref passed over.
        await pilot.press("tab")
        await wrapped(
            pilot,
            "fetched · local",
            "named in your flows",
            "2 flows",
            "official is always a flowverse",
        )
        app.save_screenshot("flowverses-tab.svg", str(tmp_path))

        # Its flows: each by its id, name and description, a ref to a flow by where it points,
        # and the entry that did not read, with why.
        await _onto(pilot, app, "t")
        await pilot.press("enter")
        await shows(pilot, "pair  current", "solo  v1.1.0  points at git", "Skipped")
        await wrapped(pilot, "broken")
        assert _rows(app) == ["pair", "solo"]
        app.save_screenshot("flowverse-flows.svg", str(tmp_path))

        # A ref's versions: the v<semver> tags newest first, then any other tag.
        await _onto(pilot, app, "solo")
        await pilot.press("enter")
        await shows(pilot, "Versions of solo", "Default version: v1.1.0", "other tag")
        assert _rows(app) == ["v1.1.0", "v1.0.0", "other"]
        await _onto(pilot, app, "v1.0.0")
        await pilot.press("enter")
        await shows(pilot, "@t/solo v1.0.0 is installed.", "↑ update")

        # The flow it holds has one version, and the entry points its hmz.toml declares
        # before it is installed.
        await pilot.press("escape")
        await shows(pilot, "v1.0.0  ↑ v1.1.0")
        await _onto(pilot, app, "pair")
        await pilot.press("enter")
        await shows(pilot, "Versions of pair", "Entry points:", "plan", "build")
        await pilot.press("escape")
        await shows(pilot, "v1.0.0  ↑ v1.1.0")
        await _onto(pilot, app, "pair")
        await pilot.press("i")
        await shows(pilot, "@t/pair current is installed.")
        await pilot.press("enter")
        await shows(
            pilot, "Held in the flowverse at", "Entry points:", "Plans the task."
        )
        assert _rows(app) == ["current"]

        # Installed lists each entry point of the flow, and the one with a newer version.
        await pilot.press("escape", "escape", "tab")
        await shows(pilot, "1 flow has a newer version", "↑ v1.1.0")
        assert {"@t/pair:plan", "@t/pair:build", "@t/solo"} <= set(_rows(app))
        await pilot.press("escape")
        await until(pilot, lambda: not isinstance(app.screen, FlowsPage), "it to close")

        # `/flow` says the same of the flowverse.
        await typed(pilot, "/flow")
        await on(pilot, Flows)
        await pilot.press("escape")
        await shows(pilot, "where flows are installed and updated from")
        await onto(pilot, "verses")
        await pilot.press("enter")
        await wrapped(pilot, "fetched", "local", "2 installed", "↑ 1 update")
        await onto(pilot, "t")
        await pilot.press("enter")
        await shows(pilot, "v1.0.0  ↑ v1.1.0", "Skipped", "enter Versions")
        app.save_screenshot("flow-menu-verse.svg", str(tmp_path))
