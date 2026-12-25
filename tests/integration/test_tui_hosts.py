"""A folder's host seen and stopped from the navigator, and a flow's face opened from the epic view.

The epic is the daemon's own, held in this process: a flow of the workspace's own that asks its
one question behind a face and waits. The navigator then shows the host it waits in and stops
it; the epic view lists the face and opens it in a browser, which is stood in for.
"""

from __future__ import annotations

import shutil
import webbrowser
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit
from urllib.request import url2pathname

import pytest
from textual.widgets import OptionList

from hmz.tui import Humanize
from hmz.tui._internal.places import cache
from hmz.tui.pick.sheet import Acts
from hmz.tui.views import _rows
from hmz.tui.views.epicside import Side
from hmz.tui.views.navigator import HostStatus, Navigator, StopsHost
from tests.support.doubles_tui import (
    OWN,
    on,
    opens,
    own_flow,
    set_up_own_flow,
    shows,
    stand_in,
    typed,
    until,
)

if TYPE_CHECKING:
    from textual.pilot import Pilot

pytestmark = [pytest.mark.usefixtures("daemon", "loops"), pytest.mark.timeout(180)]

#: A terminal wide enough for the navigator to be open as the interface opens.
WIDE = (140, 44)

#: What the row of a face on Details is put up under, before its hash.
FACE = "\x1fface:"

#: Asks its one question behind a face, and waits on it.
FACED = """
from hmz.flows import AgentCollection, EnvCollection, Face, FlowParams, LocalEnv, Outworlder
from hmz.flows import flow


class Agents(AgentCollection):
    picker: Outworlder


class Envs(EnvCollection):
    workspace: LocalEnv


@flow(agents=Agents, envs=Envs, params=FlowParams)
async def writes(task, *, agents, envs, params, ctx):
    picking = await agents["picker"].spawn(face=Face.html("<p>pick one</p>", title="Pick"))
    await agents["picker"].run("which?", session=picking)
"""


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, asking: None) -> Path:
    """The stand-in `claude` on `PATH`, and the flow that asks behind a face as its own."""
    del asking
    workspace = stand_in(tmp_path, monkeypatch)
    own_flow(workspace, FACED)
    return workspace


async def _asking(pilot: Pilot[None]) -> None:
    """Starts the flow, and waits until it asks behind its face."""
    await set_up_own_flow(pilot)
    await typed(pilot, f"${OWN} pick")
    await shows(pilot, "which?")


def _held() -> list[str]:
    held: list[dict[str, Any]] = _rows.local("hosts.list").get("held") or []
    return [str(one.get("workspace")) for one in held]


async def test_a_folders_host_is_shown_and_stopped_from_the_navigator(
    workspace: Path,
) -> None:
    app = Humanize()
    async with app.run_test(size=WIDE) as pilot:
        await _asking(pilot)
        # The folder as the daemon names it, which is what the navigator heads it by.
        (at,) = [one for one in _held() if _rows.same(one, str(workspace))]
        navigator = app.query_one(Navigator)
        listing = navigator.query_one(OptionList)

        def listed() -> bool:
            navigator.reads()
            return f"g:{at}" in [str(one.id) for one in listing.options]

        await until(pilot, listed, "the folder")

        async def takes(action: str) -> None:
            if not listing.has_focus:
                await pilot.press("ctrl+b")
            await until(pilot, lambda: listing.has_focus, "the keys")
            await pilot.press("home")
            for _ in range(len(listing.options)):
                if navigator.under() == f"g:{at}":
                    break
                await pilot.press("down")
            await pilot.press("full_stop")
            await on(pilot, Acts)
            await opens(pilot, action)

        await takes("status")
        box = await on(pilot, HostStatus)
        assert "PID " in box.about
        assert "Running" in box.about
        await pilot.press("escape")
        await until(pilot, lambda: len(app.screen_stack) == 1, "the box to close")

        await takes("stop-host")
        await on(pilot, StopsHost)
        await pilot.click("#act-yes")
        await until(pilot, lambda: at not in _held(), "the host to close")


async def test_a_face_is_listed_on_details_and_opened_in_the_browser(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The temporary directory is left as it is: the daemon's socket is found under it, and a
    # client that looked elsewhere would start a daemon of its own that outlives the test.
    del workspace
    opened: list[str] = []

    def opens_url(url: str) -> bool:
        opened.append(url)
        return True

    monkeypatch.setattr(webbrowser, "open", opens_url)
    app = Humanize()
    async with app.run_test(size=WIDE) as pilot:
        await _asking(pilot)
        await pilot.press("ctrl+o")
        side = await until_side(pilot, app)
        listing = side.query_one(OptionList)

        def face() -> str:
            at = listing.highlighted
            return (
                str(listing.get_option_at_index(at).id or "") if at is not None else ""
            )

        await until(
            pilot,
            lambda: any("Pick" in str(one.prompt) for one in listing.options),
            "the face",
        )
        side.focus()
        for _ in range(len(listing.options)):
            if face().startswith(FACE):
                break
            await pilot.press("down")
        assert face().startswith(FACE)
        await pilot.press("enter")
        await until(pilot, lambda: bool(opened), "the browser")

    (url,) = opened
    assert _read_and_removed(url) == "<p>pick one</p>"


def _read_and_removed(url: str) -> str:
    """What the face at a `file:` URL holds, after checking where it lies and removing it.

    It lies in a directory of this process's own in `faces/` of the cache directory, which
    goes.
    """
    written = Path(url2pathname(urlsplit(url).path))
    try:
        assert written.parent.name.startswith("hmz.")
        assert written.parent.parent.resolve() == (cache() / "faces").resolve()
        return written.read_text(encoding="utf-8")
    finally:
        shutil.rmtree(written.parent, ignore_errors=True)


async def until_side(pilot: Pilot[None], app: Humanize) -> Side:
    """Waits until the epic view is open, and answers it."""
    await until(pilot, lambda: bool(app.query(Side)), "the epic view")
    return app.query_one(Side)
