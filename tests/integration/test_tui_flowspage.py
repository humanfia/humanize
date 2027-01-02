"""The Flows page and the transfer pages of the real interface, against real git on this machine.

A flow typed on the Flows page by its path is shown from its hmz.toml, with what loading it
would run and where, before anything of it is loaded; an epic is exported to a file and read
back in, and one is downloaded out of a backup target.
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
from hmz.sdk._internal.places import config
from hmz.tui import Humanize
from hmz.tui.flows.questions import Names
from hmz.tui.pick.runs import Exporting, ImportingEpic
from hmz.tui.views.flowspage import FlowsPage
from hmz.tui.views.transfers import Download, Export, Import, moving
from tests.support.doubles_tui import (
    OWN,
    SIZE,
    on,
    opened,
    own_flow,
    shows,
    stand_in,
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


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The stand-in `claude` on `PATH`, and a chat left that folds away at once."""
    return stand_in(tmp_path, monkeypatch)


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


async def test_a_flow_typed_by_its_path_is_shown_from_its_hmz_toml_and_not_loaded(
    workspace: Path,
) -> None:
    """Shown without loading, and what loading it runs said."""
    own_flow(workspace)
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await opened(pilot)
        await pilot.press("ctrl+l")
        await on(pilot, FlowsPage)
        await shows(pilot, "FLOWS", "P Path or id")

        await pilot.press("p")
        await on(pilot, Names)
        await pilot.press(*OWN, "enter", "enter")
        await on(pilot, FlowsPage)
        await wrapped(
            pilot,
            f"the path {OWN}",
            "this machine",
            "outside the sandbox",
            "its code is not fetched or run yet",
        )
    # Nothing of it was loaded: no epic, and no environment of it made.
    assert epics(workspace) == []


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
