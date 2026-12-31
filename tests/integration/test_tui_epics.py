"""A directory's runs: `/epics` lists, exports and imports them; `/resume` picks one up."""

from __future__ import annotations

import asyncio
import json
import re
import shutil
import tarfile
import time
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from textual import events
from textual.widgets import OptionList

from hmz.sdk.client import Client
from hmz.tui import Humanize
from hmz.tui.epic import Graph, SessionRead
from hmz.tui.exomyth.screen import Exomyth
from hmz.tui.monitoring.screen import Monitoring
from hmz.tui.pick.epics import Does, Epics
from hmz.tui.pick.runs import Exporting, ImportingEpic
from tests.support.doubles_core import hmz_run, priced, write_flow
from tests.support.doubles_tui import (
    MODEL,
    OWN,
    SIZE,
    WRITES,
    busy_as_it_opens,
    claude_logged,
    on,
    opened,
    opens,
    own_flow,
    picks,
    rows,
    screen,
    set_up_own_flow,
    shows,
    stand_in,
    trail,
    typed,
    until,
    wrapped,
)
from tests.support.records import Epic, chats, epics, sessions

if TYPE_CHECKING:
    from textual.pilot import Pilot

#: A flow some epics here are recorded as being of, which nothing has to find.
OTHER = "@local/other"

#: Every epic here is held by a daemon of the test's own.
pytestmark = pytest.mark.usefixtures("daemon", "folds_fast")


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, asking: None) -> Path:
    """The stand-in `claude` on `PATH`, and a resumable flow of the workspace's own."""
    del asking
    workspace = stand_in(tmp_path, monkeypatch)
    own_flow(workspace)
    return workspace


async def ran(pilot: Pilot[None]) -> None:
    """Runs the workspace's own flow on `hello`, to its end."""
    await set_up_own_flow(pilot)
    await typed(pilot, f"${OWN} hello")
    await shows(pilot, "Flow done")


def kept_as_an_epic(workspace: Path, task: str) -> Path:
    """An epic an earlier hmz kept a chat as: of kind `chat`, and of no flow."""
    with Epic(OWN, task, workspace) as epic:
        pass
    journal = epic.path / "epic.jsonl"
    began, *rest = journal.read_text(encoding="utf-8").splitlines()
    said = json.loads(began) | {"kind": "chat", "flow": "", "resumable": False}
    journal.write_text("\n".join([json.dumps(said), *rest, ""]), encoding="utf-8")
    return epic.path


def listed(app: Humanize) -> list[str]:
    """The epics `/epics` lists on the page shown, by name, without the rows above them."""
    listing = app.screen.query_one("#choices", OptionList)
    return [
        str(one.id).removeprefix("=")
        for one in listing.options
        if str(one.id).startswith("=")
    ]


async def test_with_no_runs_epics_and_resume_say_there_is_nothing(
    workspace: Path,
) -> None:
    async with Humanize().run_test(size=SIZE) as pilot:
        await opened(pilot)
        await typed(pilot, "/resume")
        await shows(pilot, "nothing to resume")

        await typed(pilot, "/epics")
        await on(pilot, Epics)
        await shows(pilot, "No epic here yet.")


async def test_a_run_ended_is_listed_with_its_task_and_what_it_came_to(
    workspace: Path,
) -> None:
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await ran(pilot)

        await typed(pilot, "/epics")
        await on(pilot, Epics)

        # Who it was run by, what it spent and how long it took, as the web lists it: no
        # money, at a model nobody prices, which is never $0.00.
        await shows(pilot, f"· {OWN}", "hello · ", " · 200 out · took ")
        assert "$0.00" not in screen(app)
        # Apart: an agent's name long enough wraps the row between the two, or within this.
        await wrapped(pilot, "1 session")
        assert listed(app) == [one.name for one in epics(workspace)]


async def test_enter_opens_an_epic_read_before_the_interface_took_up_the_focus(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """And does not press the button an empty list has the focus on."""
    with Epic(OWN, "elsewhere", workspace) as epic:
        name = epic.path.name
    busy_as_it_opens(monkeypatch, Epics, "epics")
    async with Humanize().run_test(size=SIZE) as pilot:
        await opened(pilot)
        await typed(pilot, "/epics")
        await on(pilot, Epics)

        await opens(pilot, name)

        await on(pilot, Does)


async def test_a_run_another_process_holds_is_listed_as_still_going(
    workspace: Path,
) -> None:
    # Held as `hmz run` holds the run it goes with, which no host here speaks for.
    with Epic(OWN, "elsewhere", workspace):
        async with Humanize().run_test(size=SIZE) as pilot:
            await opened(pilot)
            await typed(pilot, "/epics")
            await on(pilot, Epics)

            # What it has spent so far, as it said as it began: nothing.
            await shows(pilot, "elsewhere · $0.00 · 0 sessions · still going")


async def test_a_run_exported_from_epics_is_an_archive_where_it_was_asked_for(
    workspace: Path,
) -> None:
    async with Humanize().run_test(size=SIZE) as pilot:
        await ran(pilot)
        await typed(pilot, "/epics")
        await on(pilot, Epics)
        await wrapped(pilot, "1 session")
        await pilot.press("enter")
        await shows(pilot, "Resume epic", "Export")

        await opens(pilot, "export")
        await on(pilot, Exporting)
        await pilot.press(*"out.hmzepic", "enter", "enter")

        await on(pilot, Epics)
        await until(pilot, (workspace / "out.hmzepic").exists, "the archive")
        await shows(pilot, " kB ")

    with tarfile.open(workspace / "out.hmzepic") as archive:
        named = archive.getnames()
    (epic,) = epics(workspace)
    assert any(one.endswith("epic.jsonl") for one in named)
    assert any(epic.name in one for one in named)


async def test_resume_picks_the_last_run_of_a_resumable_flow_back_up(
    workspace: Path,
) -> None:
    # What the line spent known, for the epic picking it up to hold to the flow's dollar.
    priced(MODEL)
    async with Humanize().run_test(size=SIZE) as pilot:
        await set_up_own_flow(pilot)
        await typed(pilot, f"${OWN} make it so")
        await shows(pilot, "Flow done")

        await typed(pilot, "/resume")

        await until(
            pilot,
            lambda: "resumed" in (workspace / "said.txt").read_text(),
            "the run to be picked up",
        )
    assert (workspace / "said.txt").read_text().splitlines() == [
        "started: heard make it so",
        "resumed: heard make it so",
    ]


async def test_a_run_of_a_flow_given_by_its_path_is_picked_up_from_epics(
    workspace: Path, tmp_path: Path
) -> None:
    # On offer nowhere: a directory of its own, named by its path when it ran, which the
    # daemon loads by that path as the run is picked up.
    flow = write_flow(tmp_path / "elsewhere", "writes", WRITES)
    # Asked for as the model the stand-in says it ran, and priced, so the line is counted.
    priced(MODEL)
    ran = hmz_run(
        "-f", flow, "-a", f"coder=claude/{MODEL}", "-p", "budget.cost=1", "make it so"
    )
    assert ran.returncode == 0, ran.stderr
    async with Humanize().run_test(size=SIZE) as pilot:
        await opened(pilot)
        await typed(pilot, "/epics")
        await on(pilot, Epics)
        await wrapped(pilot, "1 session")
        await pilot.press("enter")
        await shows(pilot, "Resume epic")

        await pilot.press("enter")

        await until(
            pilot,
            lambda: "resumed" in (workspace / "said.txt").read_text(),
            "the run to be picked up",
        )
    assert (workspace / "said.txt").read_text().splitlines() == [
        "started: heard make it so",
        "resumed: heard make it so",
    ]


async def test_epics_turn_to_this_machine_and_remember_it(workspace: Path) -> None:
    # Under home, so that it is said short enough not to be wrapped: `~/elsewhere`.
    elsewhere = Path.home() / "elsewhere"
    elsewhere.mkdir(parents=True)
    with Epic(OWN, "here", workspace) as here:
        pass
    with Epic(OWN, "there", elsewhere, resumable=True) as there:
        pass
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await opened(pilot)
        await typed(pilot, "/epics")
        await on(pilot, Epics)
        await shows(pilot, "Every epic in this folder", "ctrl+t This machine")
        await until(pilot, lambda: listed(app) == [here.path.name], "this folder's")

        await pilot.press("ctrl+t")
        await shows(pilot, "Every epic on this machine", "ctrl+t This folder")
        await until(pilot, lambda: len(listed(app)) == 2, "both epics")
        assert listed(app) == [there.path.name, here.path.name]
        await shows(pilot, "~/elsewhere · there")

        # Another directory's epic is read and exported from here, but not carried on.
        await pilot.press("up", "enter")
        await shows(pilot, "Resume epic")
        await pilot.press("enter")
        await on(pilot, Epics)
        await shows(
            pilot, "this epic ran in the folder ~/elsewhere; resume it from hmz there"
        )

        await pilot.press("escape")
        await typed(pilot, "/epics")
        await on(pilot, Epics)
        await until(pilot, lambda: len(listed(app)) == 2, "the scope remembered")


async def test_an_epic_opened_from_epics_is_its_graph_its_sessions_and_what_each_said(
    workspace: Path, tmp_path: Path
) -> None:
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await set_up_own_flow(pilot)
        began = time.time()
        await typed(pilot, f"${OWN} make it so")
        await shows(pilot, "Flow done")
        (epic,) = epics(workspace)
        (session,) = sessions(epic)
        claude_logged(tmp_path / "claude-home", workspace, session.ident, began)

        await typed(pilot, "/epics")
        await on(pilot, Epics)
        await shows(pilot, f"· {OWN}", "make it so · ", " · took ", "resumable")

        await pilot.press("enter")
        await on(pilot, Does)
        await shows(pilot, "Graph", "Exomyth")
        await opens(pilot, "graph")
        await on(pilot, Graph)
        # Its agent as the monitor draws one, its turn read back, its one session under it.
        await shows(pilot, "1 turn · 1 session", f"{session.agent}/1", "6 actions")
        await shows(pilot, trail("hmz", "/epics"), "Exomyth")

        await opens(pilot, f"claude:{session.ident}")
        await on(pilot, SessionRead)
        await shows(
            pilot, f"{session.agent}/1", "turn", "fix the bug", "pytest", "fixed"
        )
        await pilot.press("slash", *"pytest")
        await until(pilot, lambda: len(rows(app)) == 1, "the one tool found")
        await pilot.press("escape", "escape")
        await on(pilot, Graph)

        # The button under it, as the graph of the run going has it across its top.
        await pilot.press("tab", "enter")
        await on(pilot, Exomyth)
        await wrapped(pilot, "1 session")
        await pilot.press("escape")
        await on(pilot, Graph)


async def test_a_chat_is_not_among_the_epics(workspace: Path) -> None:
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await opened(pilot)
        await typed(pilot, "hello")
        await shows(pilot, "heard hello", "◉ Done")
        assert len(chats(workspace)) == 1

        await typed(pilot, "/epics")
        await on(pilot, Epics)
        await shows(pilot, "No epic here yet.")
        assert listed(app) == []


async def test_what_an_earlier_hmz_kept_of_a_chat_is_never_listed_or_carried_on(
    workspace: Path,
) -> None:
    kept_as_an_epic(workspace, "hello")
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await opened(pilot)
        # No chat to carry on, though it reads as one had here.
        await typed(pilot, "/resume")
        await shows(pilot, "No chat has been had here")

        # Nor an epic: the daemon answers none it has not yet moved among the chats.
        await typed(pilot, "/epics")
        await on(pilot, Epics)
        await shows(pilot, "No epic here yet.")
        assert listed(app) == []


async def test_the_epic_going_opens_in_exomyth_from_the_monitor(
    workspace: Path,
) -> None:
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await set_up_own_flow(pilot)
        await typed(pilot, f"${OWN} wait for it")
        await shows(pilot, "still on it")

        await pilot.press("left")
        await on(pilot, Monitoring)
        await shows(pilot, "Exomyth", "ctrl+e Exomyth")
        await pilot.press("ctrl+e")
        await on(pilot, Exomyth)
        await shows(pilot, trail("hmz", "monitor"), OWN)
        await pilot.press("escape")
        await on(pilot, Monitoring)


async def test_an_epic_read_finishing_as_exomyth_is_left_draws_nothing(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import threading

    from hmz.tui.exomyth import screen

    reading, release, read = (threading.Event() for _ in range(3))
    laid_out = screen._laid_out  # noqa: SLF001  # pyright: ignore[reportPrivateUsage] -- the read a slow machine finishes late

    def held(daemon: str, name: str) -> object:
        reading.set()
        release.wait()
        try:
            return laid_out(daemon, name)
        finally:
            read.set()

    async def leaving(_: Exomyth) -> None:
        """Holds the unmount, which comes after the screen's widgets are gone."""
        release.set()
        await asyncio.to_thread(read.wait, 60)
        await asyncio.sleep(0.2)

    monkeypatch.setattr(screen, "_laid_out", held)
    monkeypatch.setattr(Exomyth, "on_unmount", leaving, raising=False)
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await set_up_own_flow(pilot)
        await typed(pilot, f"${OWN} wait for it")
        await shows(pilot, "still on it")
        await pilot.press("left")
        await on(pilot, Monitoring)
        await pilot.press("ctrl+e")
        await on(pilot, Exomyth)
        await until(pilot, reading.is_set, "the read to start")

        await pilot.press("escape")
        await on(pilot, Monitoring)


def _exported(epic: Path, name: str) -> None:
    """Exports one epic under home, short enough not to be wrapped, and takes it away."""
    with Client.local() as hmz:
        hmz.runs.export(epic.name, Path.home() / name)
    shutil.rmtree(epic)


def _cursor(app: Humanize) -> str:
    """The row the cursor of the sheet on top is on, by id."""
    at = app.screen.query_one("#choices", OptionList).highlighted
    return rows(app)[at] if at is not None else ""


async def _imports(pilot: Pilot[None], name: str) -> None:
    """Imports one file under home from `/epics`, with the key that does."""
    await pilot.press("i")
    await on(pilot, ImportingEpic)
    await pilot.press(*f"~/{name}", "enter", "enter")
    await on(pilot, Epics)


async def test_an_epic_imported_from_epics_is_listed_with_the_cursor_on_it(
    workspace: Path,
) -> None:
    elsewhere = Path.home() / "elsewhere"
    elsewhere.mkdir(parents=True)
    with Epic(OWN, "here", workspace) as here:
        pass
    with Epic(OWN, "there", elsewhere) as there:
        pass
    _exported(here.path, "a.hmzepic")
    _exported(there.path, "b.hmzepic")
    (Path.home() / "c.txt").write_text("not an epic")
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await opened(pilot)
        await typed(pilot, "/epics")
        await on(pilot, Epics)
        await shows(pilot, "No epic here yet.", "Import…")

        await _imports(pilot, "a.hmzepic")
        await until(pilot, lambda: listed(app) == [here.path.name], "the epic imported")
        await shows(pilot, "imported")
        assert _cursor(app) == here.path.name

        await pilot.press("enter")
        await shows(pilot, "Graph", "Export")
        await pilot.press("escape")
        await on(pilot, Epics)

        # Another directory's turns the list to this machine's, where it is a row.
        await _imports(pilot, "b.hmzepic")
        await shows(pilot, "Every epic on this machine", "~/elsewhere")
        await until(pilot, lambda: len(listed(app)) == 2, "both epics")
        assert _cursor(app) == there.path.name

        await pilot.press("down")
        await _imports(pilot, "b.hmzepic")
        await shows(pilot, "is already here")
        await until(pilot, lambda: _cursor(app) == there.path.name, "the one here")

        await _imports(pilot, "c.txt")
        await shows(pilot, "c.txt is not a .hmzepic file")


def _held() -> list[str]:
    """The epics this machine's daemon holds, by name, as another client of it reads them."""
    from hmz.sdk._internal import where
    from hmz.sdk._internal.reach.link import dialed

    peer, _ = dialed(where.at(), kind="sdk")
    try:
        said = peer.call("runs.list", {}, timeout=30)
    finally:
        peer.close()
    return [str(one["name"]) for one in said["runs"]]


async def test_an_epic_goes_out_and_back_in_through_this_machines_daemon(
    workspace: Path,
) -> None:
    with Epic(OWN, "here", workspace) as here:
        pass
    archive = Path.home() / "out.hmzepic"
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await opened(pilot)
        await typed(pilot, "/epics")
        await on(pilot, Epics)
        await until(pilot, lambda: listed(app) == [here.path.name], "the epic")

        # Packed by the daemon, and brought here a chunk at a time.
        await pilot.press("enter")
        await on(pilot, Does)
        await opens(pilot, "export")
        await on(pilot, Exporting)
        await pilot.press(*"~/out.hmzepic", "enter", "enter")
        await on(pilot, Epics)
        await until(pilot, archive.exists, "the archive")
        await shows(pilot, "0 sessions")

        shutil.rmtree(here.path)
        assert await asyncio.to_thread(_held) == []

        # Sent back to the daemon, which reads it in, and the cursor on it.
        await _imports(pilot, "out.hmzepic")
        await until(pilot, lambda: listed(app) == [here.path.name], "the epic imported")
        await shows(pilot, "imported into")
        assert await asyncio.to_thread(_held) == [here.path.name]
        assert here.path.is_dir()

        # And laid out by the daemon for Exomyth.
        await pilot.press("enter")
        await on(pilot, Does)
        await opens(pilot, "exomyth")
        await on(pilot, Exomyth)
        await pilot.press("escape")
        await on(pilot, Does)


async def test_an_export_lands_in_downloads_and_a_file_dropped_on_import_is_read(
    workspace: Path,
) -> None:
    downloads = Path.home() / "Downloads"
    downloads.mkdir(parents=True)
    with Epic(OWN, "here", workspace) as here:
        pass
    archive = downloads / f"{here.path.name}.hmzepic"
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await opened(pilot)
        await typed(pilot, "/epics")
        await on(pilot, Epics)
        # Listed, which is what enter opens: before it, enter only leaves the filter.
        await wrapped(pilot, "0 sessions")
        await pilot.press("enter")
        await shows(pilot, "Export")
        await opens(pilot, "export")
        await on(pilot, Exporting)
        await shows(pilot, "~/Downloads/")
        await pilot.click("#act-done")
        await on(pilot, Epics)
        await until(pilot, archive.exists, "the archive in downloads")

        # Dropped onto the terminal, which pastes its path quoted.
        dropped = Path.home() / "my epics" / archive.name
        dropped.parent.mkdir()
        archive.rename(dropped)
        shutil.rmtree(here.path)
        await pilot.press("i")
        await on(pilot, ImportingEpic)
        app.screen.post_message(events.Paste(f"'{dropped}'"))
        # Taken in, whichever line of the row the path wraps onto.
        await until(
            pilot,
            lambda: "myepics" in re.sub(r"[\s│┃]", "", screen(app)),
            "the path pasted",
        )
        await pilot.click("#act-done")
        await on(pilot, Epics)
        await until(pilot, here.path.is_dir, "the epic imported")
        await shows(pilot, "imported")


async def test_epics_are_found_by_status_flow_workspace_and_task_a_page_at_a_time(
    workspace: Path,
) -> None:
    elsewhere = Path.home() / "elsewhere"
    elsewhere.mkdir(parents=True)
    many: list[str] = []
    for at in range(50):
        with Epic(OWN, f"task {at}", workspace) as one:
            many.append(one.path.name)
    with Epic(OTHER, "own", workspace) as stopped:
        stopped.stopped()
    with Epic(OTHER, "there", elsewhere) as there:
        pass
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await opened(pilot)
        await typed(pilot, "/epics")
        await on(pilot, Epics)
        # A page of fifty, newest first, under the rows it is found by.
        await shows(pilot, "State", "All ▾", "1\N{EN DASH}50 of 51", "Older")
        assert rows(app)[:2] == ["status", "flow"]
        assert listed(app) == [stopped.path.name, *many[:0:-1]]

        await pilot.click("#act-older")
        await shows(pilot, "51\N{EN DASH}51 of 51")
        assert listed(app) == [many[0]]
        await pilot.click("#act-newer")
        await shows(pilot, "1\N{EN DASH}50 of 51")

        await picks(pilot, "status", "stopped")
        await until(pilot, lambda: listed(app) == [stopped.path.name], "the stopped")
        await shows(pilot, "stopped ▾")
        await picks(pilot, "status", "failed")
        await shows(pilot, "Nothing is like that.")
        await picks(pilot, "status", "")
        await picks(pilot, "flow", OWN)
        await until(pilot, lambda: len(listed(app)) == 50, "those of one flow")

        await pilot.press("slash", *"task 7")
        await until(pilot, lambda: len(listed(app)) == 5, "the tasks of a 7")
        await pilot.press("escape")
        await until(pilot, lambda: len(listed(app)) == 50, "the search put away")

        # Of this machine, found by its directory as well.
        await pilot.press("ctrl+t")
        await until(pilot, lambda: rows(app)[:3] == ["status", "flow", "workspace"], "")
        await picks(pilot, "flow", "")
        await picks(pilot, "workspace", "~/elsewhere")
        await until(pilot, lambda: listed(app) == [there.path.name], "the one there")
