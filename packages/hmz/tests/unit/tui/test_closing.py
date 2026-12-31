"""How every page of the interface that is no sheet closes: once, and never what is over it."""

from __future__ import annotations

import asyncio
import threading
import time
from typing import TYPE_CHECKING, Any

import pytest
from textual.app import App
from textual.screen import Screen

from hmz.tui import humanfia
from hmz.tui.closing import Unawaited
from hmz.tui.dropdown import Dropdown, Value
from hmz.tui.envs.editor import Editing
from hmz.tui.envs.reach import Desk, Reach
from hmz.tui.envs.sheets import Diff
from hmz.tui.exomyth.screen import Exomyth
from hmz.tui.flows import shelf
from hmz.tui.pick.calls import apart, to_the_end
from hmz.tui.pick.questions import Installs
from hmz.tui.pick.runs import ran_of
from hmz.tui.views import chips, transfers
from hmz.tui.views.flowspage import FlowsPage
from hmz.tui.views.harness import Session
from hmz.tui.views.newchat import NewChat
from hmz.tui.views.search import Search
from hmz.tui.views.transfers import Export

if TYPE_CHECKING:
    from collections.abc import Callable

HERE = "/w/project"


class _Stands(App[None]):
    """An interface with nothing on it."""

    def get_css_variables(self) -> dict[str, str]:
        return {**humanfia.FALLBACK, **super().get_css_variables()}

    def showing(self) -> str:
        """No epic is on the log."""
        return ""


def _nothing(*_: Any, **__: Any) -> dict[str, Any]:
    return {}


def _no_epic(_: str) -> list[Any]:
    return []


def _dropdown(_: App[None]) -> Screen[Any]:
    return Dropdown("Name", [Value("one", "one")], "one")


def _diff(_: App[None]) -> Screen[Any]:
    return Diff("a.py", "")


def _editing(app: App[None]) -> Screen[Any]:
    reach = Reach(lambda _: {"ok": True, "size": 0, "eof": True}, list)
    return Editing(Desk({"id": "1:a"}, reach), "/w/a.py", app)


def _session(_: App[None]) -> Screen[Any]:
    return Session(chips.Desk(asks=_nothing, workspace=HERE), HERE, "codex", "s1")


def _newchat(_: App[None]) -> Screen[Any]:
    return NewChat(chips.Desk(asks=_nothing, workspace=HERE))


def _search(_: App[None]) -> Screen[Any]:
    return Search(_nothing)


def _transfer(_: App[None]) -> Screen[Any]:
    return Export()


def _flows(_: App[None]) -> Screen[Any]:
    return FlowsPage()


def _exomyth(_: App[None]) -> Screen[Any]:
    return Exomyth(ran_of({"name": "e1"}))


@pytest.fixture(autouse=True)
def _nothing_there(monkeypatch: pytest.MonkeyPatch) -> None:
    """A daemon with no flow, no flowverse and no epic."""
    monkeypatch.setattr(shelf.Shelf, "asks", _nothing)
    monkeypatch.setattr(transfers, "runs_of", _no_epic)


PAGES = pytest.mark.parametrize(
    "made",
    [
        _dropdown,
        _diff,
        _editing,
        _session,
        _newchat,
        _search,
        _transfer,
        _flows,
        _exomyth,
    ],
)


async def _until(pilot: Any, ready: Callable[[], bool]) -> None:
    for _ in range(200):
        await pilot.pause()
        if ready():
            return
        await asyncio.sleep(0.01)
    raise AssertionError(f"never came: {pilot.app.screen_stack}")


@PAGES
async def test_a_page_closes_under_a_question_once_that_is_answered(
    made: Callable[[App[None]], Screen[Any]],
) -> None:
    async with _Stands().run_test() as pilot:
        under = Screen[None]()
        page, answers = made(pilot.app), list[Any]()
        await pilot.app.push_screen(under)
        await pilot.app.push_screen(page, answers.append)
        said: list[str | None] = []
        question = Installs("box")
        await pilot.app.push_screen(question, said.append)
        await pilot.pause()

        page.dismiss("the answer")
        await pilot.pause()

        assert pilot.app.screen is question
        assert not said
        question.dismiss("yes")
        await _until(pilot, lambda: pilot.app.screen is under)
        await _until(pilot, lambda: bool(answers))
        assert said == ["yes"]
        assert answers == ["the answer"]
        assert page not in pilot.app.screen_stack


@PAGES
async def test_a_page_answered_twice_closes_alone_with_the_first_answer(
    made: Callable[[App[None]], Screen[Any]],
) -> None:
    async with _Stands().run_test() as pilot:
        under = Screen[None]()
        page, answers = made(pilot.app), list[Any]()
        await pilot.app.push_screen(under)
        await pilot.app.push_screen(page, answers.append)
        await pilot.pause()

        page.dismiss("the answer")
        page.dismiss(None)

        await _until(pilot, lambda: bool(answers))
        assert pilot.app.screen is under
        assert answers == ["the answer"]


def test_a_loop_ends_with_what_was_begun_done_and_what_never_ends_left() -> None:
    never, written = threading.Event(), list[str]()

    def writes() -> None:
        time.sleep(0.2)
        written.append("done")

    async def asks() -> None:
        asyncio.get_running_loop().set_default_executor(Unawaited())
        assert await asyncio.to_thread(lambda: "answered") == "answered"
        with pytest.raises(LookupError, match="refused"):
            await asyncio.to_thread(_refuses)
        both = [
            asyncio.create_task(asyncio.to_thread(one)) for one in (writes, never.wait)
        ]
        await asyncio.sleep(0.05)
        for one in both:
            one.cancel()

    began = time.monotonic()
    try:
        asyncio.run(asks())
        assert time.monotonic() - began < 10
        assert written == ["done"]
    finally:
        never.set()


def _refuses() -> None:
    raise LookupError("refused")


@pytest.mark.parametrize(("asks", "left"), [(apart, True), (to_the_end, False)])
async def test_a_program_leaves_what_may_go_unanswered_and_ends_after_what_it_writes(
    asks: Callable[..., Any], left: bool
) -> None:
    assert await asks(lambda: threading.current_thread().daemon) is left
