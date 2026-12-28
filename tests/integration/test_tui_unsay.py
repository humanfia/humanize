"""TUI `/unsay [n]` and pinned waiting-line numbering against a live host."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from textual.widgets import OptionList

from hmz.tui import Humanize
from hmz.tui._internal.reach import local
from hmz.tui.interface.prompt import Editor
from tests.support.doubles_daemon import WAITS, written
from tests.support.doubles_tui import SIZE, screen, shows, stand_in, typed, until

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from hmz.tui._internal.reach.local import Daemon

pytestmark = pytest.mark.usefixtures("daemon")


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    return stand_in(tmp_path, monkeypatch)


@pytest.fixture
def host(workspace: Path) -> Iterator[Daemon]:
    held = local.host(workspace)
    with held.link():
        yield held
        held.stop()


@pytest.fixture
def waiting_flow(host: Daemon, workspace: Path) -> Iterator[None]:
    written(workspace, "waits", WAITS)
    with host.link() as other:
        other.start("./waits", "forever", budget={"cost": 1})
        yield
        other.asked({"do": "stop"})


async def test_tui_unsay_numbers_pins_hides_when_empty_and_restores_into_editor(
    host: Daemon, waiting_flow: None
) -> None:
    del waiting_flow
    app = Humanize(link=host.link(kind="tui"))
    async with app.run_test(size=SIZE) as pilot:
        await shows(pilot, "waits")

        # When nothing waits, `/unsay` is hidden from completion and refused if typed.
        editor = app.query_one("#editor", Editor)
        await pilot.press("/", "u", "n")
        await pilot.pause()
        offers = app.query_one("#offers", OptionList)
        assert not offers.has_class("offering")

        editor.text = ""
        await typed(pilot, "/unsay")
        await until(
            pilot,
            lambda: "Nothing is queued to withdraw." in screen(app),
            "refusal when nothing waits",
        )

        # One queued line is pinned without a number.
        await typed(pilot, "first line")
        await until(
            pilot,
            lambda: "❯ first line" in screen(app),
            "first pinned line",
        )
        assert "❯ 1. first line" not in screen(app)

        # Two queued lines are numbered from 1 (oldest first).
        await typed(pilot, "second line")
        await until(
            pilot,
            lambda: (
                "❯ 1. first line" in screen(app) and "❯ 2. second line" in screen(app)
            ),
            "numbered pinned lines",
        )

        # Completion offers `/unsay` while lines wait.
        await pilot.press("/", "u", "n")
        await until(
            pilot,
            lambda: offers.has_class("offering"),
            "completion offering /unsay",
        )
        await pilot.press("escape")
        editor.text = ""

        # Out-of-range index is refused cleanly.
        await typed(pilot, "/unsay 9")
        await until(
            pilot,
            lambda: "Pick a queued line from 1 to 2." in screen(app),
            "out-of-range refusal",
        )

        # `/unsay 1` withdraws the first line back into the editor with a dim confirmation.
        await typed(pilot, "/unsay 1")
        await until(
            pilot,
            lambda: "Withdrew queued line" in screen(app),
            "dim confirmation",
        )
        assert editor.text == "first line"
        await until(
            pilot,
            lambda: "❯ second line" in screen(app),
            "remaining line unnumbered",
        )
        assert "❯ 1." not in screen(app)

        # `/unsay` with no argument withdraws the remaining (last) line into the editor.
        editor.text = ""
        await typed(pilot, "/unsay")
        await until(
            pilot,
            lambda: editor.text == "second line",
            "last line restored into editor",
        )
