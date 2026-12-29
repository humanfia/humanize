"""What is opened late or closes late, on the real interface: over what is there by then."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any, cast

import pytest
from textual import work
from textual.screen import Screen

from hmz.tui import Humanize
from hmz.tui._internal.reach.link import Link
from hmz.tui.monitoring.screen import Monitoring
from hmz.tui.pick.form import Form, Question
from hmz.tui.pick.questions import Installs
from tests.support.doubles_tui import SIZE, nothing_installed, on, until

if TYPE_CHECKING:
    from pathlib import Path

    from textual.app import App
    from textual.pilot import Pilot

#: The interface reaches this machine's daemon for its notices, which is the test's own.
pytestmark = pytest.mark.usefixtures("daemon")


@pytest.fixture
def interface(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Humanize:
    """An interface on which nothing runs."""
    nothing_installed(tmp_path, monkeypatch)
    link = Link(lambda _said, _seconds: {"ok": True}, lambda: None)
    link.client = "c1"
    return Humanize(link=link)


class _Walks:
    """What opens a page once what it is drawn from is read, as a row of a list does."""

    read: asyncio.Event
    app: App[Any]

    async def walk(self) -> None:
        """Reads, and then opens."""
        await self.read.wait()
        await self.app.push_screen_wait(_Opened())


class _Opened(Screen[None]):
    """What is opened."""


class _Sheet(Form[str], _Walks):
    """A sheet with such a row."""

    def __init__(self) -> None:
        super().__init__()
        self._typed_in = {"name": "one"}
        self.read = asyncio.Event()

    def asked(self) -> list[Question]:
        return [Question("name", "Name", "what it is called")]

    def _ask(self) -> None:
        self._fill()

    @work
    async def walks(self) -> None:
        if self.opening():
            return
        try:
            await self.walk()
        finally:
            self.opened()


class _Page(Screen[str], _Walks):
    """A page that is no sheet, with such a row."""

    def __init__(self) -> None:
        super().__init__()
        self.read = asyncio.Event()

    @work
    async def walks(self) -> None:
        await self.walk()


WALKS = pytest.mark.parametrize("kind", [_Sheet, _Page])


@WALKS
async def test_what_was_read_as_its_page_closed_opens_nothing_and_ends_nothing(
    interface: Humanize, kind: type[_Sheet | _Page]
) -> None:
    """The answer and esc in one breath, whichever way round."""
    async with interface.run_test(size=SIZE) as pilot:
        for read_first in (True, False):
            page = kind()
            await interface.push_screen(cast("Screen[Any]", page))
            page.walks()
            await pilot.pause()

            if read_first:
                page.read.set()
            page.dismiss(None)
            page.read.set()

            await until(pilot, lambda page=page: not page.is_attached, "it to close")
            await _going(pilot)
            assert not any(isinstance(one, _Opened) for one in interface.screen_stack)


@WALKS
async def test_what_was_read_with_its_page_up_is_opened(
    interface: Humanize, kind: type[_Sheet | _Page]
) -> None:
    async with interface.run_test(size=SIZE) as pilot:
        page = kind()
        await interface.push_screen(cast("Screen[Any]", page))
        page.walks()
        await pilot.pause()

        page.read.set()

        (await on(pilot, _Opened)).dismiss(None)
        await on(pilot, kind)
        await _going(pilot)


async def _going(pilot: Pilot[None]) -> None:
    """The interface is still there, and takes keys."""
    interface = pilot.app
    for _ in range(5):
        await pilot.pause()
    assert interface.is_running
    assert interface.return_code is None
    interface.query_one("#editor").focus()


async def test_the_monitor_closes_under_a_question_once_that_is_answered(
    interface: Humanize,
) -> None:
    async with interface.run_test(size=SIZE) as pilot:
        interface.action_monitor()
        monitor = await on(pilot, Monitoring)
        said: list[str | None] = []
        question = Installs("box")
        await interface.push_screen(question, said.append)
        await pilot.pause()

        monitor.action_back()
        monitor.action_back()
        await pilot.pause()

        assert interface.screen is question
        assert not said
        question.dismiss("no")
        await until(
            pilot, lambda: len(interface.screen_stack) == 1, "the monitor to close"
        )
        assert said == ["no"]
