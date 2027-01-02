"""The model picker of `/flow`: what checking again for models finds is what is picked from."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from hmz.tui import Humanize
from hmz.tui.flows.menu import Flows
from hmz.tui.pick.agents import Agent, Catalogue, Clis
from tests.support.doubles_tui import (
    MODEL,
    RUNS,
    SIZE,
    TALKS,
    gives_a_budget,
    leaves,
    on,
    opens,
    picks,
    screen,
    shows,
    stand_in,
    typed,
    until,
    worked,
    wrapped,
)
from tests.support.kept import Settings

if TYPE_CHECKING:
    from pathlib import Path


#: Every epic here is held by a daemon of the test's own.
pytestmark = pytest.mark.usefixtures("daemon", "loops")


@pytest.fixture
def binaries(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Where the stand-in `claude` is on `PATH`, and the files that hold its answer back are."""
    stand_in(tmp_path, monkeypatch)
    return tmp_path / "bin"


async def test_a_model_found_by_checking_again_takes_the_efforts_it_was_found_with(
    binaries: Path,
) -> None:
    refused = binaries / "models-refused"
    refused.touch()
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await shows(pilot, "◉ No agent")  # set up on no model: the stand-in said none
        await typed(pilot, f"/flow {TALKS}")
        await on(pilot, Flows)
        await wrapped(pilot, "outside the sandbox")
        await pilot.press("enter")  # Load
        await gives_a_budget(pilot)
        await opens(pilot, "0")
        await on(pilot, Agent)
        await opens(pilot, "cli")  # nothing it runs said, so nothing it was set up on
        await on(pilot, Clis)
        await opens(pilot, "claude")
        await on(pilot, Agent)
        await opens(pilot, "model")
        await on(pilot, Catalogue)
        await shows(pilot, "has listed no models yet")
        refused.unlink()
        await pilot.click("#act-again")
        await shows(pilot, MODEL)
        await pilot.press("shift+tab")  # off the button, back on to the list
        await opens(pilot, MODEL)
        await on(pilot, Agent)
        await picks(pilot, "effort", "low")
        await leaves(pilot)
        await shows(pilot, f"Flow set up; `/flow {TALKS} <task>` starts it.")
        # Said as soon as it is held here; written down on the daemon a moment after.
        await worked(pilot, "sets-up")
    assistant = Settings().agents(TALKS)["assistant"]
    assert assistant is not None
    assert assistant.spec == f"claude/{MODEL}:low"


async def test_checking_again_is_said_over_the_models_already_listed(
    binaries: Path,
) -> None:
    held = binaries / "models-held"
    try:
        async with Humanize().run_test(size=SIZE) as pilot:
            await shows(pilot, f"◉ {RUNS}")
            await typed(pilot, f"/flow {TALKS}")
            await on(pilot, Flows)
            await wrapped(pilot, "outside the sandbox")
            await pilot.press("enter")  # Load
            await opens(pilot, "0")
            await on(pilot, Agent)
            await opens(pilot, "cli")
            await on(pilot, Clis)
            await opens(pilot, "claude")
            await on(pilot, Agent)
            await opens(pilot, "model")
            catalogue = await on(pilot, Catalogue)
            await pilot.click("#act-again")
            await shows(pilot, MODEL)
            # The models may be listed before this first check is done: it ends first.
            await until(
                pilot,
                lambda: "Asking claude" not in screen(pilot.app),
                "the first check to end",
            )

            held.touch()
            catalogue.asked_again()
            await shows(pilot, MODEL, "Asking claude for models…")
            held.unlink()
            await until(
                pilot,
                lambda: "Asking claude" not in screen(pilot.app),
                "the check to end",
            )
    finally:
        held.unlink(missing_ok=True)
