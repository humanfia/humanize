"""A form answered once somebody else has said it is, with whatever is drawn over it by then."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any, cast

import pytest
from textual import work
from textual.app import App
from textual.geometry import Offset
from textual.screen import Screen

from hmz.tui import humanfia
from hmz.tui.dropdown import Dropdown, Value
from hmz.tui.pick.form import Confirms, Form, Question
from hmz.tui.pick.questions import Installs

if TYPE_CHECKING:
    from collections.abc import Sequence

    from textual.signal import Signal

ANSWER, REFUSAL = "the answer", "It is refused."

#: What is pressed on the question whether to save: to stay, to save and to discard.
STAY, SAVE, DISCARD = ("escape",), ("enter",), ("down", "enter")


class _Stands(App[None]):
    """An interface with nothing on it."""

    def get_css_variables(self) -> dict[str, str]:
        return {**humanfia.FALLBACK, **super().get_css_variables()}


class _Asked(Form[str]):
    """A form that a daemon has to take, which says so once it is let."""

    def __init__(self, *, taken: bool = True) -> None:
        super().__init__()
        self._typed_in = {"name": "one"}
        self.let = asyncio.Event()
        self.taken = taken
        self.sent = 0
        #: What a walk reads before it opens anything, which is there unless a test says not.
        self.read = asyncio.Event()
        self.read.set()

    def asked(self) -> list[Question]:
        return [Question("name", "Name", "what it is called")]

    def _ask(self) -> None:
        self._fill()

    def action_done(self) -> None:
        self.sent += 1
        self._wrong = ""
        self._checks()

    @work(exclusive=True)
    async def _checks(self) -> None:
        await self.let.wait()
        if self.taken:
            self.dismiss(ANSWER)
            return
        self._wrong = REFUSAL
        self._fill()

    def opens(self, held: str) -> None:
        del held
        self.walks()

    @work
    async def drops_down(self) -> None:
        """Drops a list from this form, which is a screen and no sheet."""
        if self.opening():
            return
        try:
            await self.app.push_screen_wait(  # pyright: ignore[reportUnknownMemberType]
                Dropdown("Name", [Value("one", "one")], "one", at=Offset(0, 0))
            )
        finally:
            self.opened()

    @work
    async def walks(self) -> None:
        """Opens a form from this one, once what it is drawn from is read."""
        if self.opening():
            return
        try:
            await self.read.wait()
            await self.app.push_screen_wait(_Asked())  # pyright: ignore[reportUnknownMemberType]
        finally:
            self.opened()


async def _until(pilot: Any, ready: Any) -> None:
    for _ in range(200):
        await pilot.pause()
        if ready():
            return
        await asyncio.sleep(0.01)
    raise AssertionError(f"never came: {pilot.app.screen_stack}")


async def _sent(pilot: Any, form: _Asked) -> tuple[_Asked, list[str | None]]:
    """A form with something changed in it, over another form, answered and not yet taken."""
    under = _Asked()
    answers: list[str | None] = []
    await pilot.app.push_screen(under)
    await pilot.app.push_screen(form, answers.append)
    await pilot.pause()
    form.changed()
    form.action_done()
    await pilot.pause()
    return under, answers


async def _asks_to_save(pilot: Any) -> None:
    await pilot.press("escape")
    await _until(pilot, lambda: isinstance(pilot.app.screen, Confirms))


async def _can_be_left(pilot: Any, under: _Asked) -> None:
    """Esc closes the form under the one that went, which only one press does."""
    await _until(pilot, lambda: pilot.app.screen is under)
    await pilot.press("escape")
    await _until(pilot, lambda: len(pilot.app.screen_stack) == 1)


async def test_a_form_taken_under_the_question_closes_with_its_answer() -> None:
    async with _Stands().run_test() as pilot:
        form = _Asked()
        under, answers = await _sent(pilot, form)
        await _asks_to_save(pilot)

        form.let.set()

        await _can_be_left(pilot, under)
        assert answers == [ANSWER]


@pytest.mark.parametrize(
    ("pressed", "sent"), [(STAY, 1), (SAVE, 2)], ids=["stay", "save"]
)
async def test_a_form_taken_once_the_question_is_answered_closes_once(
    pressed: Sequence[str], sent: int
) -> None:
    async with _Stands().run_test() as pilot:
        form = _Asked()
        under, answers = await _sent(pilot, form)
        await _asks_to_save(pilot)
        await pilot.press(*pressed)
        await _until(pilot, lambda: pilot.app.screen is form and form.sent == sent)

        form.let.set()

        await _can_be_left(pilot, under)
        assert answers == [ANSWER]


async def test_a_form_left_before_it_is_taken_is_answered_with_nothing() -> None:
    async with _Stands().run_test() as pilot:
        form = _Asked()
        under, answers = await _sent(pilot, form)
        await _asks_to_save(pilot)
        await pilot.press(*DISCARD)
        await _until(pilot, lambda: pilot.app.screen is under)

        form.let.set()

        await _can_be_left(pilot, under)
        assert answers == [None]


async def test_a_form_taken_as_the_question_is_answered_is_not_sent_again() -> None:
    async with _Stands().run_test() as pilot:
        form = _Asked()
        under, answers = await _sent(pilot, form)
        await _asks_to_save(pilot)

        # Both in one breath: the answer to the question is on its way as the form closes.
        pilot.app.screen.dismiss("keep")
        form.dismiss(ANSWER)

        await _can_be_left(pilot, under)
        assert answers == [ANSWER]
        assert form.sent == 1


async def test_no_question_is_put_of_a_form_that_is_taken() -> None:
    async with _Stands().run_test() as pilot:
        form = _Asked()
        under, answers = await _sent(pilot, form)

        form.closes()
        form.dismiss(ANSWER)
        form.closes()
        form.walks()

        await _can_be_left(pilot, under)
        assert answers == [ANSWER]


@pytest.mark.parametrize(
    ("pressed", "stays"),
    [(STAY, True), (DISCARD, False)],
    ids=["stay", "discard"],
)
async def test_a_form_refused_under_the_question_does_what_the_question_is_answered(
    pressed: Sequence[str], *, stays: bool
) -> None:
    async with _Stands().run_test() as pilot:
        form = _Asked(taken=False)
        under, answers = await _sent(pilot, form)
        await _asks_to_save(pilot)

        form.let.set()
        await _until(pilot, lambda: REFUSAL in _noted(form))
        assert isinstance(pilot.app.screen, Confirms)
        await pilot.press(*pressed)

        if stays:
            await _until(pilot, lambda: pilot.app.screen is form)
            assert REFUSAL in _noted(form)
            await _asks_to_save(pilot)
            await pilot.press(*DISCARD)
        await _can_be_left(pilot, under)
        assert answers == [None]


def _noted(form: _Asked) -> str:
    return str(form.query_one("#tuning").render())


async def test_what_was_opened_from_a_form_goes_with_it() -> None:
    async with _Stands().run_test() as pilot:
        form = _Asked()
        under, answers = await _sent(pilot, form)
        form.walks()
        await _until(pilot, lambda: pilot.app.screen not in (form, under))
        opened = pilot.app.screen
        assert isinstance(opened, _Asked)
        opened.changed()
        await _asks_to_save(pilot)

        form.let.set()

        await _can_be_left(pilot, under)
        assert answers == [ANSWER]


@pytest.mark.parametrize("asking", [False, True], ids=["form", "question"])
@pytest.mark.parametrize("over", [Installs, Screen])
async def test_a_question_that_is_not_the_forms_is_left_to_be_answered(
    over: type[Screen[Any]], *, asking: bool
) -> None:
    """One the interface puts itself is about something else, and is nobody's to drop."""
    async with _Stands().run_test() as pilot:
        form = _Asked()
        under, answers = await _sent(pilot, form)
        if asking:
            await _asks_to_save(pilot)
        said: list[str | None] = []
        other = Installs("box") if over is Installs else Screen[Any]()
        await pilot.app.push_screen(other, said.append)

        form.let.set()
        await pilot.pause()
        await pilot.pause()
        assert pilot.app.screen is other
        assert not said
        other.dismiss("yes")

        await _can_be_left(pilot, under)
        assert said == ["yes"]
        assert answers == [ANSWER]


@pytest.mark.parametrize("opens", [False, True], ids=["reading", "read"])
async def test_a_question_put_while_a_row_is_read_for_is_not_the_forms(
    *, opens: bool
) -> None:
    """A row being opened has opened nothing until what it is drawn from is read."""
    async with _Stands().run_test() as pilot:
        form = _Asked()
        under, answers = await _sent(pilot, form)
        form.read.clear()
        form.walks()
        await pilot.pause()
        said: list[str | None] = []
        other = Installs("box")
        await pilot.app.push_screen(other, said.append)
        if opens:
            form.read.set()
            await _until(pilot, lambda: pilot.app.screen is not other)

        form.let.set()
        await pilot.pause()
        await pilot.pause()
        # What the row opened over the question goes, as the form it was opened from has.
        await _until(pilot, lambda: pilot.app.screen is other)
        await pilot.pause()
        assert pilot.app.screen is other
        assert not said
        other.dismiss("yes")

        await _can_be_left(pilot, under)
        assert said == ["yes"]
        assert answers == [ANSWER]


async def test_a_form_that_goes_as_its_list_is_put_up_takes_the_list_with_it() -> None:
    async with _Stands().run_test() as pilot:
        form = _Asked()
        under, answers = await _sent(pilot, form)
        app: App[None] = pilot.app

        def goes(screen: Screen[Any]) -> None:
            if isinstance(screen, Dropdown) and not screen.is_mounted:
                form.dismiss(None)

        # Heard as the list is put up, which is before it is mounted.
        changes = cast(
            "Signal[Screen[Any]]",
            app.screen_change_signal,  # pyright: ignore[reportUnknownMemberType]
        )
        changes.subscribe(under, goes, immediate=True)
        form.drops_down()

        await _can_be_left(pilot, under)
        assert answers == [None]


async def test_a_form_goes_with_its_list_once_the_question_over_both_is_answered() -> (
    None
):
    async with _Stands().run_test() as pilot:
        form = _Asked()
        under, answers = await _sent(pilot, form)
        form.drops_down()
        await _until(pilot, lambda: isinstance(pilot.app.screen, Dropdown))
        said: list[str | None] = []
        other = Installs("box")
        await pilot.app.push_screen(other, said.append)
        form.dismiss(None)
        await pilot.pause()
        assert pilot.app.screen is other

        other.dismiss("yes")

        await _can_be_left(pilot, under)
        assert said == ["yes"]
        assert answers == [None]


async def test_what_a_row_was_read_for_is_not_opened_of_a_form_that_is_answered() -> (
    None
):
    async with _Stands().run_test() as pilot:
        form = _Asked()
        under, answers = await _sent(pilot, form)
        form.read.clear()
        form.walks()
        await pilot.pause()
        said: list[str | None] = []
        other = Installs("box")
        await pilot.app.push_screen(other, said.append)
        form.dismiss(ANSWER)

        form.read.set()

        await _until(
            pilot,
            lambda: all(
                one.is_finished
                for one in form.workers
                if one.node is form and one.name == "walks"
            ),
        )
        assert pilot.app.screen is other
        assert not said
        other.dismiss("yes")
        await _can_be_left(pilot, under)
        assert said == ["yes"]
        assert answers == [ANSWER]
