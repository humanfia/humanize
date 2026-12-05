"""The pictures of `docs/user/security.md`: what holds an agent, and who reaches the daemon.

A chat's permission picked from its chip in the app, and the switch for error reports, in
the page and in the terminal.

Run it by naming it: `uv run pytest tests/system/docs/test_docs_user_security.py`.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from playwright.sync_api import expect

from tests.integration.doubles_tui import onto, shows, typed
from tests.system.docs import shots
from tests.system.docs.conftest import MODEL
from tests.system.web.doubles_browser import go

if TYPE_CHECKING:
    from tests.system.docs.conftest import World

_PAGE = "user-security"


def test_a_chat_is_held_to_a_permission(world: World) -> None:
    with world.page(desktop=True) as page:
        go(page, "/new/chat")
        expect(page.get_by_role("textbox", name="First message")).to_be_visible()
        expect(
            page.get_by_role("button", name=re.compile("Nous: .*Haiku"))
        ).to_be_visible()
        chip = page.locator("[data-hmz=permission]").first
        expect(chip).to_contain_text("Edit this folder")
        reel = shots.Reel(f"{_PAGE}-permission", window="desktop")
        reel.web(page, hold=1.6, pointer=chip, click=True)
        chip.click()
        menu = page.get_by_role("menu", name="Permissions")
        expect(menu).to_be_visible()
        read = menu.locator("[data-permission=read-only]")
        page.wait_for_timeout(300)
        reel.web(page, hold=3.2, pointer=read, click=True, poster=True)
        read.click()
        expect(chip).to_contain_text("Read only")
        page.wait_for_timeout(300)
        reel.web(page, hold=2.4)
        reel.save()


def test_error_reports_are_switched_in_settings(world: World) -> None:
    with world.page(desktop=True) as page:
        go(page, "/settings/general")
        reports = page.get_by_label(re.compile("Report Humanize.s own failures"))
        expect(reports).to_be_visible()
        page.wait_for_timeout(300)
        shots.web(page, f"{_PAGE}-reports", window="desktop")


async def test_the_terminal_says_what_a_report_holds(world: World) -> None:
    async with world.tui((100, 36)) as (app, pilot):
        await shows(pilot, MODEL)
        await typed(pilot, "/settings general")
        await shows(pilot, "Error reports", "What is sent")
        await onto(pilot, "sent")
        await pilot.press("enter")
        await shows(pilot, "Never sent")
        await pilot.pause(0.3)
        shots.tui(app, f"{_PAGE}-terminal")
