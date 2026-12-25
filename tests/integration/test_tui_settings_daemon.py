"""`/settings` pages of the daemon: accounts, nous and runtimes read and written over its methods.

Each page drawn from what the test's own daemon answers, and what is done on it read back from
that daemon with the matching `*.list`; a step that needs this machine said, not done, while the
menu manages another machine's daemon.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

from hmz.daemon._internal.model import machines
from hmz.tui import Humanize
from hmz.tui.pick.nous import NousForm
from hmz.tui.settings import Adjusts
from tests.support.doubles_tui import (
    SIZE,
    leaves,
    on,
    opened,
    opens,
    shows,
    stand_in,
    typed,
    worked,
)

if TYPE_CHECKING:
    from pathlib import Path

    from textual.pilot import Pilot

#: Every page here reads and writes a daemon of the test's own, in this process.
pytestmark = pytest.mark.usefixtures("daemon")


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, asking: None) -> Path:
    """The stand-in `claude` on `PATH`, really asked what it runs as the interface opens."""
    del asking
    return stand_in(tmp_path, monkeypatch)


def listed(method: str) -> dict[str, Any]:
    """What this machine's daemon answers to one `*.list`, asked as any client asks it."""
    from hmz.tui._internal import where
    from hmz.tui._internal.reach.link import dialed

    peer, _ = dialed(where.at(), kind="tui")
    try:
        return peer.call(method, {}, timeout=30)
    finally:
        peer.close()


async def into(pilot: Pilot[None], page: str) -> Adjusts:
    """Opens `/settings` on one page."""
    await opened(pilot)
    await typed(pilot, f"/settings {page}")
    adjusts = await on(pilot, Adjusts)
    await worked(pilot, "nous")
    return adjusts


async def test_an_account_the_daemon_has_is_listed_and_removed_through_it(
    workspace: Path,
) -> None:
    from hmz.coganchor import providers

    providers.add("claude", "work", env={"ANTHROPIC_API_KEY": "key"})
    async with Humanize().run_test(size=SIZE) as pilot:
        await into(pilot, "accounts")
        # Its variables by name, as the daemon hands them over, and never a value.
        drawn = await shows(pilot, "work", "ANTHROPIC_API_KEY")
        assert "key ·" not in drawn

        await opens(pilot, "claude/work")
        await pilot.click("#act-remove")
        await shows(pilot, "is removed when saved")
        await leaves(pilot)

        await shows(pilot, "claude/work and its credentials were removed")

    assert [
        (one["cli"], one["name"]) for one in listed("accounts.list")["accounts"]
    ] == []


async def test_a_nous_removed_on_its_page_is_cleared_on_the_daemon(
    workspace: Path,
) -> None:
    from hmz.runtime import Hmz

    Hmz().nous.write("claude/opus", tries=2)
    async with Humanize().run_test(size=SIZE) as pilot:
        await into(pilot, "nous")
        await shows(pilot, "claude/opus", "2 more goes")

        await opens(pilot, "claude/opus")
        await on(pilot, NousForm)
        await pilot.click("#act-remove")
        await on(pilot, Adjusts)
        await shows(pilot, "claude/opus is removed when saved")
        await leaves(pilot)

    assert listed("nous.list")["nous"] == []


async def test_a_runtime_removed_on_its_page_is_gone_from_the_daemon(
    workspace: Path,
) -> None:
    from hmz.coganchor.machines import store

    store.add(machines.new("ssh", "box", host="box.example"))
    async with Humanize().run_test(size=SIZE) as pilot:
        await into(pilot, "runtimes")
        await shows(pilot, "box", "box.example")

        await opens(pilot, "ssh/box")
        await pilot.click("#act-remove")
        await on(pilot, Adjusts)

        await shows(pilot, "ssh/box removed")

    assert listed("runtimes.list")["runtimes"] == []


async def test_a_step_that_needs_this_machine_is_said_for_another_daemon(
    workspace: Path,
) -> None:
    async with Humanize().run_test(size=SIZE) as pilot:
        adjusts = await into(pilot, "accounts")
        # As the menu would be once another machine's daemon is chosen to manage.
        setattr(adjusts, "_target", "elsewhere")  # noqa: B010 -- the menu's own aim

        await pilot.click("#act-speaks")

        await shows(pilot, "Add CLI runs on this machine, so it is done on Local only")
        # No form was opened over the page to ask for one.
        assert pilot.app.screen is adjusts
