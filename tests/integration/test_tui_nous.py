"""`/settings nous`: every nous listed, written on its form and its graph's, and saved."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any

import pytest
from textual import events
from textual.widgets import OptionList

from hmz.sdk import Hmz
from hmz.tui import Humanize
from hmz.tui.pick.form import Confirms
from hmz.tui.pick.nous import GraphForm, NodeForm, NousForm
from hmz.tui.settings import Adjusts
from tests.support.doubles_tui import (
    PATIENCE,
    SIZE,
    busy_as_it_opens,
    leaves,
    on,
    onto,
    opened,
    opens,
    picks,
    rows,
    shows,
    stand_in,
    typed,
    until,
    worked,
)

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from textual.pilot import Pilot

    from hmz.sdk._internal.model.nous import Nous

#: Every epic here is held by a daemon of the test's own.
pytestmark = pytest.mark.usefixtures("daemon")


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, asking: None) -> Path:
    """The stand-in `claude` on `PATH`, as `/settings` is opened on it."""
    del asking
    return stand_in(tmp_path, monkeypatch)


async def into_nous(pilot: Pilot[None]) -> Adjusts:
    """Opens `/settings nous`."""
    await opened(pilot)
    await typed(pilot, "/settings nous")
    adjusts = await on(pilot, Adjusts)
    await worked(pilot, "nous")
    return adjusts


def listing(pilot: Pilot[None]) -> None:
    """Gives the rows of the form on top the focus, which keeping a row may move to `done`."""
    pilot.app.screen.query_one("#choices", OptionList).focus()


async def writes(pilot: Pilot[None], row: str, said: str) -> None:
    """Types into one written row of the form on top, and keeps it."""
    listing(pilot)
    await onto(pilot, row)
    await pilot.press(*said, "enter")
    await pilot.pause()
    listing(pilot)


async def done(pilot: Pilot[None], under: type[object]) -> None:
    """Answers the form on top from its `done` button, landing on the sheet under it."""
    await pilot.click("#act-done")
    await on(pilot, under)
    listing(pilot)


def written(name: str) -> Nous:
    """One nous as the settings hold it."""
    found = {one.name: one for one in Hmz().nous.all()}
    assert name in found, f"{name} is not written down: {sorted(found)}"
    return found[name]


def virtual_and_one_naming_it() -> None:
    """`smart`, a virtual nous, and `claude/sonnet`, whose then is `smart`."""
    book = Hmz().nous
    book.write("smart", graph=["claude/opus"])
    book.write("claude/sonnet", tries=1, then=["smart"])


async def test_every_nous_is_listed_with_its_envelope_and_its_graphs(
    workspace: Path,
) -> None:
    virtual_and_one_naming_it()
    async with Humanize().run_test(size=SIZE) as pilot:
        await opened(pilot)
        await typed(pilot, "/settings")
        await on(pilot, Adjusts)
        await shows(pilot, "Nous", "2 nous")

        await opens(pilot, "nous")
        await shows(
            pilot,
            "smart",
            "Virtual · once",
            "claude/opus · then none",
            "claude/sonnet",
            "Concrete · 1 more go",
            "then smart",
        )


async def test_enter_opens_a_nous_read_before_the_interface_took_up_the_focus(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """And not the form of a new one, off the button an empty list has the focus on."""
    virtual_and_one_naming_it()
    busy_as_it_opens(monkeypatch, Adjusts, "nous")
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await into_nous(pilot)

        await opens(pilot, "smart")

        await on(pilot, NousForm)
        assert "choose" not in rows(app)
        await opens(pilot, "graph")
        await on(pilot, GraphForm)
        assert rows(app) == ["start", "node:n1", "add"]


async def test_enter_right_after_up_opens_the_row_it_went_back_to(
    workspace: Path,
) -> None:
    """And does not press the button up left, where both keys come before either is done."""
    virtual_and_one_naming_it()
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await into_nous(pilot)
        await onto(pilot, "smart")
        app.screen.set_focus(app.screen.query_one("#act-add"))
        await pilot.pause()

        for key in ("up", "enter"):
            app.post_message(events.Key(key, None))

        await on(pilot, NousForm)
        assert "choose" not in rows(app)


async def test_a_concrete_nous_is_added_with_tries_and_a_then_chain(
    workspace: Path,
) -> None:
    async with Humanize().run_test(size=SIZE) as pilot:
        await into_nous(pilot)
        await shows(pilot, "No nous yet.")
        await pilot.click("#act-add")
        await on(pilot, NousForm)

        await writes(pilot, "name", "claude/opus")
        await picks(pilot, "tries", "2")
        await opens(pilot, "then")
        await on(pilot, GraphForm)
        for nous in ("codex/gpt-5", "claude/sonnet"):
            await opens(pilot, "add")
            await on(pilot, NodeForm)
            await writes(pilot, "use", nous)
            await done(pilot, GraphForm)
        # The first goes on to the second, on any fault.
        await opens(pilot, "node:n1")
        await on(pilot, NodeForm)
        await picks(pilot, "on:*", "n2")
        await done(pilot, GraphForm)
        await done(pilot, NousForm)
        await shows(pilot, "codex/gpt-5 → claude/sonnet")
        await done(pilot, Adjusts)

        await shows(pilot, "claude/opus", "2 more goes", "● Unsaved")
        await leaves(pilot)

    one = written("claude/opus")
    assert one.tries == 2
    assert one.then is not None
    assert one.then.chained() == ("codex/gpt-5", "claude/sonnet")


async def test_a_virtual_nous_is_made_of_a_balance_node_and_a_fault_edge(
    workspace: Path,
) -> None:
    strategy = Hmz().nous.strategies()[-1].name
    async with Humanize().run_test(size=SIZE) as pilot:
        await into_nous(pilot)
        await pilot.click("#act-add")
        await on(pilot, NousForm)
        await writes(pilot, "name", "smart")

        await opens(pilot, "graph")
        await on(pilot, GraphForm)
        await opens(pilot, "add")
        await on(pilot, NodeForm)
        await picks(pilot, "kind", "balance")
        await picks(pilot, "balance", strategy)
        await writes(pilot, "among", "claude/opus 2, codex/gpt-5 1")
        await done(pilot, GraphForm)
        await opens(pilot, "add")
        await on(pilot, NodeForm)
        await writes(pilot, "use", "claude/sonnet")
        await done(pilot, GraphForm)
        await opens(pilot, "node:n1")
        await on(pilot, NodeForm)
        await picks(pilot, "on:throttled", "n2")
        await done(pilot, GraphForm)
        await shows(pilot, "throttled → n2")
        await done(pilot, NousForm)
        await done(pilot, Adjusts)

        await shows(
            pilot,
            "smart",
            f"{strategy}: claude/opus×2,",
        )
        await leaves(pilot)

    graph = written("smart").graph
    assert graph is not None
    first = graph.node(graph.start)
    assert first is not None
    assert first.balance == strategy
    assert first.among == (("claude/opus", 2), ("codex/gpt-5", 1))
    assert first.on == (("throttled", "n2"),)
    assert graph.node("n2") is not None


async def test_a_graph_whose_edges_come_round_is_refused(workspace: Path) -> None:
    async with Humanize().run_test(size=SIZE) as pilot:
        await into_nous(pilot)
        await pilot.click("#act-add")
        await on(pilot, NousForm)
        await writes(pilot, "name", "loops")
        await opens(pilot, "graph")
        await on(pilot, GraphForm)
        for nous in ("claude/opus", "claude/sonnet"):
            await opens(pilot, "add")
            await on(pilot, NodeForm)
            await writes(pilot, "use", nous)
            await done(pilot, GraphForm)
        for node, to in (("n1", "n2"), ("n2", "n1")):
            await opens(pilot, f"node:{node}")
            await on(pilot, NodeForm)
            await picks(pilot, "on:*", to)
            await done(pilot, GraphForm)

        await pilot.click("#act-done")

        await shows(pilot, "loops: the edges come round at node n1")
        await on(pilot, GraphForm)


async def test_a_nous_that_is_none_is_refused(workspace: Path) -> None:
    async with Humanize().run_test(size=SIZE) as pilot:
        await into_nous(pilot)
        await pilot.click("#act-add")
        await on(pilot, NousForm)
        await writes(pilot, "name", "claude/opus")

        await pilot.click("#act-done")

        await shows(pilot, "claude/opus says nothing; give it more tries or a then.")
        await on(pilot, NousForm)


async def test_a_virtual_nous_is_renamed_and_what_names_it_follows(
    workspace: Path,
) -> None:
    virtual_and_one_naming_it()
    async with Humanize().run_test(size=SIZE) as pilot:
        await into_nous(pilot)
        await opens(pilot, "smart")
        await on(pilot, NousForm)
        await onto(pilot, "name")
        await pilot.press(*["backspace"] * len("smart"), *"clever", "enter")
        await done(pilot, Adjusts)

        await shows(pilot, "clever", "then clever")
        await leaves(pilot)

    assert {one.name for one in Hmz().nous.all()} == {"clever", "claude/sonnet"}
    then = written("claude/sonnet").then
    assert then is not None
    assert then.chained() == ("clever",)


async def test_removing_a_virtual_nous_another_names_is_refused(
    workspace: Path,
) -> None:
    virtual_and_one_naming_it()
    async with Humanize().run_test(size=SIZE) as pilot:
        await into_nous(pilot)
        await opens(pilot, "smart")
        await on(pilot, NousForm)

        await pilot.click("#act-remove")
        await on(pilot, Adjusts)

        await shows(pilot, "claude/sonnet still names smart")
        await leaves(pilot)

    assert written("smart").virtual


async def test_a_nous_naming_a_virtual_one_not_saved_yet_is_held_and_saved_after_it(
    workspace: Path,
) -> None:
    async with Humanize().run_test(size=SIZE) as pilot:
        await into_nous(pilot)
        for name, use in (("fast", "claude/opus"), ("smart", "fast")):
            await pilot.click("#act-add")
            await on(pilot, NousForm)
            await writes(pilot, "name", name)
            await opens(pilot, "graph")
            await on(pilot, GraphForm)
            await opens(pilot, "add")
            await on(pilot, NodeForm)
            await writes(pilot, "use", use)
            await done(pilot, GraphForm)
            await done(pilot, NousForm)
            await done(pilot, Adjusts)
        await shows(pilot, "fast", "smart", "● Unsaved")
        await leaves(pilot)

    graph = written("smart").graph
    assert graph is not None
    assert graph.chained() == ("fast",)


async def test_a_concrete_nous_the_daemon_cannot_read_is_refused_in_its_words(
    workspace: Path,
) -> None:
    async with Humanize().run_test(size=SIZE) as pilot:
        await into_nous(pilot)
        await pilot.click("#act-add")
        await on(pilot, NousForm)
        await writes(pilot, "name", "nobody/model")
        await picks(pilot, "tries", "2")

        await pilot.click("#act-done")

        await shows(pilot, "nobody/model is not a nous")
        await on(pilot, NousForm)


async def into_form(
    pilot: Pilot[None], asks: type[NousForm | GraphForm | NodeForm]
) -> tuple[Any, Any]:
    """Opens the forms of `smart` down to one of a kind: it, and the sheet right under it."""
    virtual_and_one_naming_it()
    graph = written("smart").graph
    assert graph is not None
    under: Any = await into_nous(pilot)
    await opens(pilot, "smart")
    form: Any = await on(pilot, NousForm)
    for row, opening in (("graph", GraphForm), (f"node:{graph.start}", NodeForm)):
        if isinstance(form, asks):
            break
        under = form
        await opens(pilot, row)
        form = await on(pilot, opening)
    return form, under


@pytest.mark.parametrize("closed", [False, True], ids=["interface", "form"])
@pytest.mark.parametrize("taken", [False, True], ids=["refused", "taken"])
@pytest.mark.parametrize("asks", [NousForm, GraphForm, NodeForm])
async def test_a_check_answered_as_its_form_goes_changes_nothing(
    workspace: Path,
    monkeypatch: pytest.MonkeyPatch,
    asks: type[NousForm | GraphForm | NodeForm],
    *,
    taken: bool,
    closed: bool,
) -> None:
    """The daemon is asked as a form is answered, which can be left before it has said."""
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        form, under = await into_form(pilot, asks)
        read, held, answered = asyncio.to_thread, asyncio.Event(), asyncio.Event()

        async def late(asked: Callable[..., Any], *said: Any) -> Any:
            # A graph and a node are checked by a partial, which has the name one within.
            called: Any = getattr(asked, "func", asked)
            if called.__name__ not in ("check", "graph"):
                return await read(asked, *said)
            checked = await read(asked, *said) if taken else (None, "It is refused.")
            assert (checked[0] is not None) is taken
            held.set()
            # The form is run until all it draws on is gone, and what waits for it is too.
            while form.query("#choices"):  # noqa: ASYNC110 -- nothing says it
                await asyncio.sleep(0)
            answered.set()
            return checked

        monkeypatch.setattr("asyncio.to_thread", late)
        form.action_done()
        await asyncio.wait_for(held.wait(), PATIENCE)
        if closed:
            await pilot.press("escape")
            await asyncio.wait_for(answered.wait(), PATIENCE)
            await pilot.pause()
            assert app.screen is under
            await leaves(pilot)
    assert answered.is_set()


#: What the question whether to save is answered with, by the keys that do.
STAY, SAVE, DISCARD = ("escape",), ("enter",), ("down", "enter")


@pytest.mark.parametrize(
    ("taken", "before", "after"),
    [
        pytest.param(True, (), (), id="taken-under-it"),
        pytest.param(True, STAY, (), id="stays-then-taken"),
        pytest.param(True, SAVE, (), id="saves-then-taken"),
        pytest.param(True, DISCARD, (), id="discards-then-taken"),
        pytest.param(False, (), DISCARD, id="refused-then-discards"),
        pytest.param(False, (), STAY, id="refused-then-stays"),
        pytest.param(False, STAY, (), id="stays-then-refused"),
    ],
)
@pytest.mark.parametrize("asks", [NousForm, GraphForm, NodeForm])
async def test_a_form_checked_under_the_question_whether_to_save_is_left_once(
    workspace: Path,
    monkeypatch: pytest.MonkeyPatch,
    asks: type[NousForm | GraphForm | NodeForm],
    before: tuple[str, ...],
    after: tuple[str, ...],
    *,
    taken: bool,
) -> None:
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        form, under = await into_form(pilot, asks)
        answers = asyncio.Event()
        read = asyncio.to_thread

        async def late(asked: Callable[..., Any], *said: Any) -> Any:
            called: Any = getattr(asked, "func", asked)
            if called.__name__ not in ("check", "graph"):
                return await read(asked, *said)
            checked = await read(asked, *said) if taken else (None, "It is refused.")
            await answers.wait()
            return checked

        monkeypatch.setattr("asyncio.to_thread", late)
        form.changed()
        form.action_done()
        await pilot.press("escape")
        await on(pilot, Confirms)
        if before:
            await pilot.press(*before)
            left = under if before == DISCARD else form
            await until(pilot, lambda: app.screen is left, "the question to go")

        answers.set()

        if not taken:
            if after:
                await until(pilot, lambda: "It is refused." in noted(form), "it")
                assert isinstance(app.screen, Confirms)
                await pilot.press(*after)
            if after != DISCARD:
                await on(pilot, asks)
                await shows(pilot, "It is refused.")
                await pilot.press("escape")
                await on(pilot, Confirms)
                await pilot.press(*DISCARD)
        await until(pilot, lambda: app.screen is under, "the form to close")
        assert form not in app.screen_stack
        # One press leaves the sheet under it, which nothing answered meanwhile.
        await until(
            pilot,
            lambda: all(one.is_finished for one in app.workers if one.node is form),
            "nothing to be left waiting",
        )
        assert app.screen is under
        await leaves(pilot, saving=False)


def noted(form: NousForm | GraphForm | NodeForm) -> str:
    """What a form says under its rows."""
    return str(form.query_one("#tuning").render())


@pytest.mark.parametrize("taken", [False, True], ids=["refused", "taken"])
@pytest.mark.parametrize("asks", [NousForm, GraphForm, NodeForm])
async def test_the_interface_is_left_with_a_check_under_the_question_whether_to_save(
    workspace: Path,
    monkeypatch: pytest.MonkeyPatch,
    asks: type[NousForm | GraphForm | NodeForm],
    *,
    taken: bool,
) -> None:
    app = Humanize()
    answered = asyncio.Event()
    async with app.run_test(size=SIZE) as pilot:
        form, _ = await into_form(pilot, asks)
        read, held = asyncio.to_thread, asyncio.Event()

        async def late(asked: Callable[..., Any], *said: Any) -> Any:
            called: Any = getattr(asked, "func", asked)
            if called.__name__ not in ("check", "graph"):
                return await read(asked, *said)
            checked = await read(asked, *said) if taken else (None, "It is refused.")
            held.set()
            while form.query("#choices"):  # noqa: ASYNC110 -- nothing says it
                await asyncio.sleep(0)
            answered.set()
            return checked

        monkeypatch.setattr("asyncio.to_thread", late)
        form.changed()
        form.action_done()
        await asyncio.wait_for(held.wait(), PATIENCE)
        await pilot.press("escape")
        await on(pilot, Confirms)
    assert answered.is_set()
