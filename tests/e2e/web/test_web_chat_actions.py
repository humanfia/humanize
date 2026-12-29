"""What is done to a chat besides talking in it, on the page, in a real browser.

A chat is renamed where its title stands -- on its bar and in its row of the sidebar -- forked,
archived and put back, and deleted once a dialog has asked; what the daemon refuses is said in
its own words. The archived chats of a workspace are listed in its settings. A new chat is
started in a git worktree where its folder is in a repository, and a chat begun is moved to
another environment between its turns, from the chip under its box. The chats are real ones, of the
stand-in `claude`, on a real daemon. A session a harness had of its own is offered `Continue in
chat` only where its harness carries a copy of one on.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import subprocess
import time
import urllib.parse
import uuid
from typing import TYPE_CHECKING, Any

import pytest
from playwright.sync_api import expect

from tests.e2e.web.doubles_browser import ENGINES, Wire, go, opened, settled, stop
from tests.support import daemons
from tests.support.doubles_core import AGENT, install, started
from tests.support.doubles_web import Browser, served

if TYPE_CHECKING:
    from pathlib import Path

    from playwright.sync_api import Locator, Page

    from hmz.web.site import Site

pytestmark = [
    pytest.mark.parametrize("engine", ENGINES),
    pytest.mark.usefixtures("daemon"),
]

#: A window as wide as a desk's, and one as narrow as a phone's.
_WIDTHS = [1280, 390]


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, asking: None) -> Path:
    """The stand-in `claude` alone on PATH, asked what it runs, and a project to serve."""
    project = install(tmp_path, monkeypatch)
    (tmp_path / "home").mkdir(exist_ok=True)
    # Where the stand-in keeps what it was started with, before any page has asked it.
    (tmp_path / "claude").mkdir(exist_ok=True)
    return project


def _call(page: Page, method: str, params: dict[str, Any] | None = None) -> Any:
    """Calls one method of the daemon shown, as the page's own script does."""
    return page.evaluate(
        """async ([method, params]) => (await import('/api.js')).call(method, params)""",
        [method, params or {}],
    )


def _chatted(site: Site, task: str, *, stopped: bool = True) -> str:
    """A chat that said one thing and, unless asked otherwise, rests; its id.

    Started as a page starts one (`chat.start`), and
    waited for until its first turn is over.
    """
    browser = Browser(site)
    browser.signs_in()
    with browser.session() as page:
        started = page.call(
            "chat.start",
            workspace=str(site.here),
            slot="chat:",
            agent=AGENT,
            task=task,
            # With nothing to fence it in, so that its turns are taken wherever this runs.
            permission="danger-full-access",
            idem=uuid.uuid4().hex,
        )
        chat = str(started["chat"])
        until = time.monotonic() + 60
        while (state := page.call("chat.get", chat=chat)["state"]) != "going":
            assert state != "failed", "the chat's first turn failed"
            assert time.monotonic() < until, state
            time.sleep(0.1)
        if stopped:
            # A chat is never ended: its host goes, and the chat rests.
            page.call(
                "hosts.stop",
                workspace=str(site.here),
                slot=started["slot"],
                idem=uuid.uuid4().hex,
            )
            while page.call("chat.get", chat=chat)["slot"]:
                time.sleep(0.1)
        return chat


def _rows(page: Page) -> Locator:
    """The chats the sidebar lists."""
    return page.locator("[data-hmz=sidebar] [data-hmz=epic]")


def _sidebar(page: Page, width: int) -> None:
    """Brings the sidebar up where it is a drawer."""
    if width < 860 and not page.locator(".app.side-open").count():
        page.locator("[data-hmz=bar] .bar-side").click()
    expect(_rows(page).first).to_be_visible()


def _bar_menu(page: Page) -> Locator:
    """Opens the menu of the chat's bar."""
    page.locator("[data-hmz=bar] [data-hmz=chat-menu]").click()
    menu = page.get_by_role("menu", name="Chat menu")
    expect(menu).to_be_visible()
    return menu


def _title(page: Page) -> Locator:
    return page.locator("[data-hmz=bar] [data-hmz=chat-title]")


@pytest.mark.parametrize("width", _WIDTHS)
def test_a_chat_is_renamed_where_its_title_stands(
    project: Path, engine: str, width: int
) -> None:
    with served() as site:
        name = _chatted(site, "first thing")
        with opened(site, engine=engine, width=width, height=800) as page:
            go(page, f"/chats/{name}")
            title = _title(page)
            expect(title).to_have_text("first thing")
            expect(title).to_have_attribute("aria-label", "first thing, rename")

            # Pressed, the title is a field holding it; Escape leaves it as it was.
            more = page.locator("[data-hmz=bar] [data-hmz=chat-menu]")
            more_at = more.bounding_box()
            title.click()
            field = page.locator("[data-hmz=bar] [data-hmz=title-edit]")
            expect(field).to_be_focused()
            expect(field).to_have_value("first thing")
            # The field lies over the title, which keeps its room: the menu's button after
            # it is not thrown aside, to be pressed where it no longer is.
            assert more_at is not None
            assert more.bounding_box() == more_at
            field.fill("never kept")
            field.press("Escape")
            expect(field).to_have_count(0)
            expect(title).to_have_text("first thing")
            expect(title).to_be_focused()

            # One menu at a time. A right-click in the bar's menu is that menu's own:
            # the title's menu does not open over it.
            menu = _bar_menu(page)
            menu.get_by_role("menuitem", name="Copy link").click(button="right")
            expect(page.locator(".popover.context")).to_have_count(0)
            expect(menu).to_be_visible()
            expect(page.get_by_role("menu")).to_have_count(1)
            # The focus gone to another button, the menu closes; that button's menu,
            # opened by a key, is the only one, and Escape gives its button the focus.
            view = page.locator("[data-hmz=bar] [data-hmz=chat-view]")
            view.focus()
            expect(menu).to_have_count(0)
            page.keyboard.press("Enter")
            expect(page.get_by_role("menu", name="View options")).to_be_visible()
            expect(page.get_by_role("menu")).to_have_count(1)
            page.keyboard.press("Escape")
            expect(page.get_by_role("menu")).to_have_count(0)
            expect(view).to_be_focused()
            if width >= 860:
                # A tip never stands over the menu its own button opened.
                more.hover()
                tip = page.locator(".tip")
                expect(tip).to_have_text("More options")
                more.click()
                page.mouse.move(more_at["x"] + 9, more_at["y"] + 9)
                page.wait_for_timeout(400)
                expect(tip).to_have_count(0)
                expect(page.get_by_role("menu", name="Chat menu")).to_be_visible()
                page.keyboard.press("Escape")

            # Enter saves it, and its row in the sidebar follows.
            title.click()
            field.fill("  Renamed   on the bar ")
            field.press("Enter")
            expect(title).to_have_text("Renamed on the bar")
            assert _call(page, "chat.get", {"chat": name})["title"] == (
                "Renamed on the bar"
            )
            _sidebar(page, width)
            row = _rows(page)
            expect(row.locator(".side-label")).to_have_text("Renamed on the bar")

            # Its row's menu holds what a chat app's does, in its order, and renames it
            # in the row.
            row.click(button="right")
            menu = page.locator(".popover.context")
            labels = menu.get_by_role("menuitem").all_inner_texts()
            for kept in (
                "Open",
                "Pin",
                "Mark as unread",
                "New chat like it",
                "Copy link",
                "Copy first message",
                "Copy ID",
                "Upload",
            ):
                assert kept in labels, labels
            acts = [
                labels.index(one) for one in ("Rename", "Fork", "Archive", "Delete")
            ]
            assert acts == sorted(acts)
            assert labels[-2:] == ["Archive", "Delete"]
            menu.get_by_role("menuitem", name="Rename").click()
            inline = page.locator("[data-hmz=sidebar] [data-hmz=title-edit]")
            expect(inline).to_be_focused()
            inline.fill("Renamed in its row")
            # The list read again meanwhile leaves the field as it is.
            page.wait_for_timeout(4500)
            expect(inline).to_have_value("Renamed in its row")
            inline.press("Enter")
            expect(inline).to_have_count(0)
            expect(_rows(page).locator(".side-label")).to_have_text(
                "Renamed in its row"
            )
            expect(title).to_have_text("Renamed in its row")


_HOLD_TOUCH = """([x, y]) => {
    const under = document.elementFromPoint(x, y)
    under.dispatchEvent(new PointerEvent('pointerdown', {
        pointerId: 3, pointerType: 'touch', isPrimary: true, bubbles: true,
        cancelable: true, button: 0, buttons: 1, clientX: x, clientY: y}))
    return Boolean(under.closest('.side-item a'))
}"""

_LIFT_TOUCH = """([x, y]) => document.dispatchEvent(new PointerEvent('pointerup', {
    pointerId: 3, pointerType: 'touch', isPrimary: true, bubbles: true,
    cancelable: true, button: 0, buttons: 0, clientX: x, clientY: y}))"""


def _hold(row: Locator) -> tuple[float, float]:
    """Puts a finger down on a row, and leaves it there.

    Down on what stands at the point as it lands, as a finger is: the list may be drawn anew
    since the row was found, and one held by its handle would be a row that is gone. And not
    before the row is on the screen: the drawer it is in may not have begun to move.

    Returns:
      Where the finger is.
    """
    expect(row).to_be_in_viewport(ratio=1)
    box = settled(row)
    at = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    assert row.page.evaluate(_HOLD_TOUCH, at), f"no row stands at {at}"
    return at


def test_a_hold_after_a_redraw_renames_the_row_that_is_there(
    project: Path, engine: str
) -> None:
    """A list update comes under the finger; the hold opens the menu of the row there."""
    with served() as site:
        name = _chatted(site, "first thing")
        with opened(site, engine=engine, width=390, height=844, touch=True) as page:
            go(page, f"/chats/{name}")
            _sidebar(page, 390)
            row = _rows(page)
            expect(row).to_have_count(1)
            x, y = _hold(row)
            # The list is read anew while the finger rests.
            page.evaluate("() => window.dispatchEvent(new Event('hmz:list'))")
            menu = page.locator(".popover.context")
            expect(menu).to_be_visible()
            # The lift's click is eaten, and the next tap chooses Rename in the menu.
            page.evaluate(_LIFT_TOUCH, [x, y])
            page.wait_for_timeout(250)
            menu.get_by_role("menuitem", name="Rename").click()
            inline = page.locator("[data-hmz=sidebar] [data-hmz=title-edit]")
            expect(inline).to_be_focused()
            expect(inline).to_have_value("first thing")


def test_a_scroll_of_the_list_closes_a_menu_opened_after_a_redraw(
    project: Path, engine: str
) -> None:
    """The menu stands over the row there now, so a scroll of the list closes it."""
    with served() as site:
        name = _chatted(site, "first thing")
        with opened(site, engine=engine, width=390, height=844, touch=True) as page:
            go(page, f"/chats/{name}")
            _sidebar(page, 390)
            row = _rows(page)
            expect(row).to_have_count(1)
            _hold(row)
            page.evaluate("() => window.dispatchEvent(new Event('hmz:list'))")
            menu = page.locator(".popover.context")
            expect(menu).to_be_visible()
            # A scroll told of in the frame the menu opened in was before it, and closes nothing.
            page.evaluate("() => new Promise((yes) => requestAnimationFrame(yes))")
            page.locator("[data-hmz=sidebar] .side-scroll").evaluate(
                "(el) => el.dispatchEvent(new Event('scroll'))"
            )
            expect(menu).to_have_count(0)


def test_a_menu_key_contextmenu_gives_the_hold_up_to_its_own_thing(
    project: Path, engine: str
) -> None:
    """The menu key's contextmenu is the focused thing's, not the held thing's."""
    if engine == "webkit":
        pytest.skip("WebKit raises no contextmenu for the menu key")
    with served() as site:
        name = _chatted(site, "first thing")
        with opened(site, engine=engine, width=1280, height=800, touch=True) as page:
            go(page, f"/chats/{name}")
            _sidebar(page, 1280)
            folder = page.locator("[data-hmz=sidebar] .side-folder .side-toggle").first
            folder.focus()
            row = _rows(page)
            expect(row).to_have_count(1)
            x, y = _hold(row)
            page.wait_for_timeout(100)
            # The menu key, before the hold's timer: its contextmenu is the folder's.
            page.keyboard.press("ContextMenu")
            menu = page.locator(".popover.context")
            expect(menu).to_be_visible()
            expect(menu.get_by_role("menuitem", name="Copy path")).to_be_visible()
            expect(menu.get_by_role("menuitem", name="Rename")).to_have_count(0)
            # The hold gave up: no chat menu replaces it once its timer would have fired.
            page.wait_for_timeout(600)
            expect(menu.get_by_role("menuitem", name="Copy path")).to_be_visible()
            expect(menu.get_by_role("menuitem", name="Rename")).to_have_count(0)
            page.keyboard.press("Escape")
            expect(menu).to_have_count(0)
            page.evaluate(_LIFT_TOUCH, [x, y])

            # The focus on the held row itself: the menu key's contextmenu is that row's,
            # opened under it with its first item focused, as on main.
            row.focus()
            _hold(row)
            page.wait_for_timeout(100)
            page.keyboard.press("ContextMenu")
            expect(menu).to_be_visible()
            first = menu.get_by_role("menuitem").first
            expect(first).to_be_focused()
            assert first.evaluate("(el) => el.matches(':focus-visible')")
            box = menu.bounding_box()
            at = row.bounding_box()
            assert box is not None
            assert at is not None
            assert (
                box["y"] >= at["y"] + at["height"]
                or box["y"] + box["height"] <= at["y"]
            )
            page.wait_for_timeout(600)
            expect(menu).to_be_visible()
            assert page.locator(".popover.context").count() == 1


def test_a_menu_key_or_right_click_while_a_hold_rests_opens_its_own_thing(
    project: Path, engine: str
) -> None:
    """While the held finger rests, another pointer's contextmenu is its own target's."""
    if engine == "webkit":
        pytest.skip("WebKit raises no contextmenu for the menu key")
    with served() as site:
        name = _chatted(site, "first thing")
        with opened(site, engine=engine, width=1280, height=800, touch=True) as page:
            go(page, f"/chats/{name}")
            _sidebar(page, 1280)
            row = _rows(page)
            expect(row).to_have_count(1)
            row.focus()
            _hold(row)
            menu = page.locator(".popover.context")
            expect(menu).to_be_visible()
            page.keyboard.press("Escape")
            expect(menu).to_have_count(0)
            # The finger still rests: the menu key is another pointer's, and opens the
            # focused row's menu.
            page.keyboard.press("ContextMenu")
            expect(menu).to_be_visible()
            expect(menu.get_by_role("menuitem").first).to_be_focused()
            page.keyboard.press("Escape")
            expect(menu).to_have_count(0)
            # A mouse right-click on the folder heading is its own too, while the finger rests.
            page.locator("[data-hmz=sidebar] .side-folder").click(button="right")
            expect(menu).to_be_visible()
            expect(menu.get_by_role("menuitem", name="Copy path")).to_be_visible()


@pytest.mark.parametrize("width", _WIDTHS)
def test_a_chat_is_forked_archived_put_back_and_deleted(
    project: Path, engine: str, width: int
) -> None:
    with served() as site:
        name = _chatted(site, "first thing")
        with opened(site, engine=engine, width=width, height=800) as page:
            go(page, f"/chats/{name}")
            expect(_title(page)).to_have_text("first thing")

            # Forked from its bar's menu, the fork is opened: a chat of its own.
            _bar_menu(page).get_by_role("menuitem", name="Fork").click()
            page.wait_for_url(
                lambda url: "#/chats/" in url and not url.endswith(f"#/chats/{name}")
            )
            fork = urllib.parse.unquote(page.url.split("#/chats/")[1])
            assert _call(page, "chat.get", {"chat": fork})["forked"] == name
            expect(_title(page)).to_have_text("first thing")
            _sidebar(page, width)
            expect(_rows(page)).to_have_count(2)
            if width < 860:
                page.keyboard.press("Escape")

            # Archived, it leaves the sidebar; still open, its bar offers to put it back.
            _bar_menu(page).get_by_role("menuitem", name="Archive", exact=True).click()
            unarchive = page.locator("[data-hmz=bar] [data-hmz=chat-unarchive]")
            # A narrow page leaves it to the menu, where the title needs the room.
            expect(unarchive).to_be_visible(visible=width >= 860)
            expect(_rows(page)).to_have_count(1)
            expect(_rows(page)).to_have_attribute("href", f"#/chats/{name}")
            # Its menu says the same.
            menu = _bar_menu(page)
            expect(menu.get_by_role("menuitem", name="Unarchive")).to_be_visible()
            expect(
                menu.get_by_role("menuitem", name="Archive", exact=True)
            ).to_have_count(0)
            page.keyboard.press("Escape")

            # The workspace's settings list it among the archived, and put it back: the
            # address it had in Settings opens them, on the folder offered first.
            go(page, "/settings/archived")
            expect(page.locator("[data-hmz=workspace-name]")).to_have_text(project.name)
            assert "#/workspace/archived" in page.url
            archived = page.locator("[data-hmz=archived-chats]")
            expect(page.locator(".settings-head h3")).to_have_text("Archived chats")
            listed = archived.locator("[data-hmz=archived-chat]")
            expect(listed).to_have_count(1)
            expect(listed).to_have_attribute("data-chat", fork)
            expect(listed.locator(".archived-title")).to_have_text("first thing")
            listed.get_by_role("button", name="Unarchive").click()
            expect(listed).to_have_count(0)
            expect(archived).to_contain_text("No archived chats.")
            assert not _call(page, "chat.get", {"chat": fork})["archived"]
            page.keyboard.press("Escape")
            expect(page.locator("[data-hmz=dialog-workspace]")).to_have_count(0)
            expect(unarchive).to_have_count(0)
            expect(_rows(page)).to_have_count(2)

            # Deleting asks first, in a dialog that says what goes and what stays.
            _bar_menu(page).get_by_role("menuitem", name="Delete").click()
            dialog = page.locator("[data-hmz=dialog-delete]")
            expect(dialog).to_be_visible()
            expect(dialog.locator("[data-hmz=delete-title]")).to_have_text(
                "first thing"
            )
            expect(dialog).to_contain_text(
                re.compile("permanently removes.*cannot be undone.*left on disk")
            )
            cancel = dialog.locator("[data-hmz=delete-cancel]")
            expect(cancel).to_be_focused()
            cancel.click()
            expect(dialog).to_have_count(0)
            assert page.url.endswith(f"#/chats/{fork}")
            assert _call(page, "chat.get", {"chat": fork})["id"] == fork

            # Confirmed, the chat is gone and a new chat stands in its place.
            _bar_menu(page).get_by_role("menuitem", name="Delete").click()
            dialog.locator("[data-hmz=delete-confirm]").click()
            page.wait_for_url(re.compile(r".*#/new/chat"))
            expect(dialog).to_have_count(0)
            expect(page.locator("div[data-hmz=new-chat]")).to_be_visible()
            assert [one["id"] for one in _call(page, "chat.list")["chats"]] == [name]
            _sidebar(page, width)
            expect(_rows(page)).to_have_count(1)

            # An archived chat is deleted from the settings, asked the same way, and
            # the settings stand again once it is.
            _call(page, "chat.archive", {"chat": name})
            if width < 860:
                page.keyboard.press("Escape")
            go(page, f"/workspace/archived?workspace={project}")
            expect(listed).to_have_count(1)
            listed.locator("[data-hmz=archived-delete]").click()
            expect(dialog.locator("[data-hmz=delete-title]")).to_have_text(
                "first thing"
            )
            # Escape closes it alone: the settings it was opened over stand again.
            page.keyboard.press("Escape")
            expect(dialog).to_have_count(0)
            expect(page.locator("[data-hmz=dialog-workspace]")).to_be_visible()
            expect(listed).to_have_count(1)
            listed.locator("[data-hmz=archived-delete]").click()
            dialog.locator("[data-hmz=delete-confirm]").click()
            expect(dialog).to_have_count(0)
            expect(page.locator("[data-hmz=dialog-workspace]")).to_be_visible()
            expect(archived).to_contain_text("No archived chats.")
            assert _call(page, "chat.list", {"archived": True})["chats"] == []


def test_a_chat_is_deleted_between_turns_and_refused_only_while_its_turn_is_open(
    project: Path, engine: str
) -> None:
    with served() as site:
        name = _chatted(site, "still here", stopped=False)
        with opened(site, engine=engine, width=1280, height=800) as page:
            go(page, f"/chats/{name}")
            expect(_title(page)).to_have_text("still here")
            # A turn open: what the daemon refuses is said in its words.
            button = page.locator("[data-hmz=say] .send")
            say = page.locator("[data-hmz=say] textarea")
            say.fill('run: [["sleep", "60"]]')
            say.press("Enter")
            expect(button).to_have_attribute("aria-label", "Stop")
            _bar_menu(page).get_by_role("menuitem", name="Delete").click()
            dialog = page.locator("[data-hmz=dialog-delete]")
            dialog.locator("[data-hmz=delete-confirm]").click()
            expect(dialog.locator(".delete-said")).to_have_text(
                f"Chat {name} has a turn open; delete it once it is done."
            )
            # The chat stays, and so does the dialog, to be cancelled.
            dialog.locator("[data-hmz=delete-cancel]").click()
            expect(dialog).to_have_count(0)
            assert _call(page, "chat.get", {"chat": name})["id"] == name

            # Between turns, a host holding it is no reason to keep it: it is deleted.
            button.click()
            expect(button).to_have_attribute("aria-label", "Send")
            assert _call(page, "chat.get", {"chat": name})["slot"]
            _bar_menu(page).get_by_role("menuitem", name="Delete").click()
            dialog.locator("[data-hmz=delete-confirm]").click()
            expect(page.locator("div[data-hmz=new-chat]")).to_be_visible()
            assert _call(page, "chat.list")["chats"] == []


def _git(at: Path, *argv: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", *argv],
        cwd=at,
        check=True,
        capture_output=True,
        env={**os.environ, "GIT_CONFIG_GLOBAL": os.devnull},
    )


@pytest.mark.parametrize("width", _WIDTHS)
def test_a_new_chat_is_started_in_a_worktree_of_a_repository(
    project: Path, engine: str, width: int
) -> None:
    with served() as site, opened(site, engine=engine, width=width, height=800) as page:
        # A folder in no repository offers no worktree, and says why.
        go(page, "/new/chat")
        where = page.locator("[data-hmz=start] [data-hmz=environment]")
        box = page.locator("[data-hmz=new-worktree]")
        # Not under the box: one of the places Environment's menu offers, after this
        # computer, picked as any of them is.
        expect(box).to_have_count(0)
        expect(page.locator("[data-hmz=start] .desk-check")).to_have_count(0)
        expect(where).to_have_text("This computer")
        where.click()
        menu = page.get_by_role("menu", name="Environment")
        expect(box.locator(".choice-label")).to_have_text("New worktree")
        expect(box).to_have_attribute("role", "menuitemradio")
        assert (
            menu.get_by_role("menuitemradio")
            .nth(1)
            .evaluate("(el) => el.dataset.hmz === 'new-worktree'")
        )
        expect(box).to_have_attribute("aria-disabled", "true")
        expect(box).to_have_attribute("aria-checked", "false")
        expect(box).to_have_attribute("data-tip", "This folder is not a git repository")
        # Pressed all the same, it picks nothing.
        box.click(force=True)
        expect(box).to_have_attribute("aria-checked", "false")
        page.keyboard.press("Escape")
        expect(where).to_have_text("This computer")

        # Nor does no folder.
        go(page, "/new/chat?scratch=1")
        where.click()
        expect(box).to_have_attribute("aria-disabled", "true")
        expect(box).to_have_attribute("data-tip", "A worktree needs a folder")
        page.keyboard.press("Escape")

        # In a repository it is on offer; picked, the chat works in a worktree of it.
        _git(project, "init", "-q")
        (project / "kept.txt").write_text("kept\n")
        _git(project, "add", ".")
        _git(project, "commit", "-q", "-m", "first")
        go(page, f"/new/chat?workspace={urllib.parse.quote(str(project))}")
        where.click()
        expect(box).not_to_have_attribute("aria-disabled", "true")
        expect(box).to_have_attribute("aria-checked", "false")
        box.click()
        # Picked, the menu closes and the chip says so; opened again, the row is marked.
        expect(menu).to_have_count(0)
        expect(where).to_have_text("New worktree")
        expect(where).to_have_attribute("data-env", "worktree")
        where.click()
        expect(box).to_have_attribute("aria-checked", "true")
        page.keyboard.press("Escape")
        expect(menu).to_have_count(0)
        expect(
            page.locator("[data-role=assistant] [data-hmz=pick-model]")
        ).to_have_attribute("data-value", "claude-haiku-4-5")
        # With nothing to fence it in, so that its turn is taken wherever this runs.
        page.locator("[data-hmz=start] [data-hmz=permission]").click()
        page.get_by_role("menu", name="Permissions").locator(
            "[data-permission=danger-full-access]"
        ).click()
        page.locator("[data-hmz=composer-text]").fill("in a worktree")
        page.locator("[data-hmz=composer-text]").press("Enter")
        page.wait_for_url(re.compile(r".*#/chats/[^/?]+$"))
        name = urllib.parse.unquote(page.url.split("#/chats/")[1])
        chat = _call(page, "chat.get", {"chat": name})
        assert chat["workspace"] == str(project)
        assert chat["workdir"] != chat["workspace"]

        # Its Details say where it works, beside its folder.
        page.locator("[data-hmz=bar] [data-hmz=pane-details]").click()
        works = page.locator("[data-hmz=inspector] [data-hmz=chat-workdir]")
        expect(works.locator(".path")).to_have_attribute("data-path", chat["workdir"])
        expect(page.locator("[data-hmz=inspector] dt")).to_contain_text(["Works in"])
        stop(page)


def test_a_press_that_lasts_while_the_page_is_drawn_again_is_a_press(
    project: Path, engine: str
) -> None:
    """A chat going is drawn again each second, its chip pressed on or not."""
    assert project.is_dir()
    with served() as site:
        name = _chatted(site, "still here", stopped=False)
        with opened(site, engine=engine, width=1280, height=800) as page:
            go(page, f"/chats/{name}")
            where = page.locator("[data-hmz=say] [data-hmz=environment]")
            expect(where).to_have_text("This computer")
            where.hover()
            page.mouse.down()
            page.wait_for_timeout(2500)
            page.mouse.up()
            expect(page.get_by_role("menu", name="Environment")).to_be_visible()
            stop(page)


@pytest.mark.parametrize("width", _WIDTHS)
def test_a_chat_is_moved_to_another_environment_between_its_turns(
    project: Path, engine: str, width: int
) -> None:
    other = project.parent / "elsewhere"
    other.mkdir()
    with served() as site:
        name = _chatted(site, "still here", stopped=False)
        with opened(site, engine=engine, width=width, height=800) as page:
            go(page, f"/chats/{name}")
            where = page.locator("[data-hmz=say] [data-hmz=environment]")
            menu = page.get_by_role("menu", name="Environment")
            form = page.locator("[data-hmz=say] [data-hmz=env-dir-form]")
            # Where the chat works, and never which daemon serves it.
            expect(where).to_have_text("This computer")
            expect(where).to_have_attribute("data-env", "local")
            expect(
                page.locator("[data-hmz=say] [data-hmz=composer-under] [data-daemon]")
            ).to_have_count(0)

            # While its turn is open nothing is picked, and the menu says why.
            button = page.locator("[data-hmz=say] .send")
            say = page.locator("[data-hmz=say] textarea")
            say.fill('run: [["sleep", "60"]]')
            say.press("Enter")
            expect(button).to_have_attribute("aria-label", "Stop")
            where.click()
            expect(menu.locator("[data-hmz=environment-about]")).to_have_text(
                "A turn is open. Move the chat once it is done."
            )
            expect(menu.locator("[data-env=local]")).to_have_attribute(
                "aria-disabled", "true"
            )
            expect(menu.locator("[data-hmz=new-worktree]")).to_have_count(0)
            page.keyboard.press("Escape")
            button.click()
            expect(button).to_have_attribute("aria-label", "Send")

            # Between turns: the directory is chosen as a folder is, written or browsed for.
            where.click()
            expect(menu.locator("[data-hmz=environment-about]")).to_have_text(
                "Where this chat\u2019s commands run and its files live."
            )
            menu.locator("[data-hmz=env-dir-choose]").click()
            expect(menu).to_have_count(0)
            expect(form.locator(".label")).to_have_text("Directory on this computer")
            field = form.locator("[data-hmz=env-dir]")
            expect(field).to_have_value(str(project))
            # One that cannot take the chat is said there, in the daemon's words, and the
            # chat stays where it was.
            field.fill(str(other / "missing"))
            form.locator("[data-hmz=env-dir-pick]").click()
            expect(form.locator(".hint")).to_contain_text(
                "The chat stays where it was: "
            )
            assert _call(page, "chat.get", {"chat": name})["workdir"] == str(project)
            # Browsed for, as a folder is.
            field.fill(str(project.parent))
            form.locator("[data-hmz=path-browse]").click()
            panel = form.locator("[data-hmz=path-panel]")
            panel.locator("[data-name=elsewhere]").click()
            panel.locator("[data-hmz=path-choose]").click()
            expect(field).to_have_value(re.compile(r"elsewhere$"))
            form.locator("[data-hmz=env-dir-pick]").click()
            expect(form).to_be_hidden()
            expect(where).to_have_text("This computer · elsewhere")
            chat = _call(page, "chat.get", {"chat": name})
            assert (chat["workspace"], chat["workdir"]) == (str(project), str(other))
            assert chat["env"] == f"local{other}"

            # Its next turn is taken there, in the same chat.
            say.fill("and here?")
            say.press("Enter")
            landed = other / "landed.txt"
            until = time.monotonic() + 60
            while not landed.is_file():
                assert time.monotonic() < until
                time.sleep(0.1)
            assert landed.read_text() == "and here?\n"

            # Back to the folder itself, from the menu, once the page has seen that turn end:
            # the button says Send before it has seen it begin, too.
            expect(page.get_by_text("did: and here?")).to_be_visible()
            expect(button).to_have_attribute("aria-label", "Send")
            where.click()
            expect(menu.locator("[data-env=local]")).to_have_attribute(
                "aria-checked", "false"
            )
            menu.locator("[data-env=local]").click()
            expect(where).to_have_text("This computer")
            assert _call(page, "chat.get", {"chat": name})["env"] == f"local{project}"
            stop(page)


def test_a_resting_chat_moved_while_its_host_stands_by_stays_where_it_was_put(
    project: Path, engine: str
) -> None:
    """Moved with nothing said yet, the chip keeps the new place and the turn runs there."""
    other = project.parent / "elsewhere"
    other.mkdir()
    with served() as site:
        name = _chatted(site, "still here")
        with opened(site, engine=engine, width=1280, height=800) as page:
            go(page, f"/chats/{name}")
            where = page.locator("[data-hmz=say] [data-hmz=environment]")
            form = page.locator("[data-hmz=say] [data-hmz=env-dir-form]")
            expect(where).to_have_text("This computer")
            # Its environment opened, a host is brought up for it with nothing said.
            page.locator("[data-hmz=bar] [data-hmz=pane-files]").click()
            until = time.monotonic() + 60
            while not _call(page, "chat.get", {"chat": name})["slot"]:
                assert time.monotonic() < until
                time.sleep(0.1)
            # The page reads the chat again and follows that host, whose box takes the
            # place of the one it had: what is opened next is opened in the box that stays.
            page.wait_for_timeout(4500)

            # Moved on that host: the row says where it now works, though its record says
            # nothing until something is said, and the chip does not go back.
            where.click()
            page.get_by_role("menu", name="Environment").locator(
                "[data-hmz=env-dir-choose]"
            ).click()
            form.locator("[data-hmz=env-dir]").fill(str(other))
            form.locator("[data-hmz=env-dir-pick]").click()
            expect(form).to_be_hidden()
            expect(where).to_have_text("This computer · elsewhere")
            chat = _call(page, "chat.get", {"chat": name})
            assert (chat["env"], chat["workdir"]) == (f"local{other}", str(other))
            # Read again a few times over, it is still there.
            page.wait_for_timeout(4500)
            expect(where).to_have_text("This computer · elsewhere")

            # What is said next is said there.
            say = page.locator("[data-hmz=say] textarea")
            say.fill("and here?")
            say.press("Enter")
            landed = other / "landed.txt"
            until = time.monotonic() + 60
            while not landed.is_file():
                assert time.monotonic() < until
                time.sleep(0.1)
            assert landed.read_text() == "and here?\n"
            assert "and here?" not in (project / "landed.txt").read_text()
            expect(page.locator("[data-hmz=say] .send")).to_have_attribute(
                "aria-label", "Send"
            )
            stop(page)


def test_an_old_chat_no_host_holds_is_carried_on_with_the_model_and_effort_picked(
    project: Path, engine: str, tmp_path: Path
) -> None:
    """Picked from its chip with nothing brought up, and what is said next runs at them."""

    def flag(start: dict[str, Any], name: str) -> str:
        argv = start["argv"]
        return str(argv[argv.index(name) + 1]) if name in argv else ""

    with served() as site:
        name = _chatted(site, "the word is papaya")
        (first,) = started(tmp_path)
        with opened(site, engine=engine, width=1280, height=800) as page:
            go(page, f"/chats/{name}")
            address = page.url
            chip = page.locator("[data-hmz=say] [data-hmz=chat-model]")
            expect(chip).to_have_text("Claude Code Haiku 4.5 Default")
            assert _call(page, "chat.get", {"chat": name})["slot"] == ""

            # Its harness and its account are said; its model and its effort are picked, of
            # those its own harness runs as that account.
            chip.click()
            menu = page.get_by_role("menu", name="Nous")
            expect(menu.locator(".model-fact")).to_have_text(
                ["HarnessClaude Code", "AccountLocal"]
            )
            menu.locator("[data-hmz=step-model]").click()
            expect(menu.locator(".nous-list > [role=menuitem]")).to_have_text(
                ["Haiku 4.5", "Opus 4.1"]
            )
            menu.locator("[data-value=claude-opus-4-1]").click()
            expect(menu).to_have_count(0)
            expect(chip).to_have_text("Claude Code Opus 4.1 Default")
            chip.click()
            menu.locator("[data-hmz=step-effort]").click()
            menu.locator("[data-value=high]").click()
            expect(chip).to_have_text("Claude Code Opus 4.1 High")

            # Its record says so, with no host brought up, no page loaded and nothing said.
            until = time.monotonic() + 30
            while (chat := _call(page, "chat.get", {"chat": name}))["agent"] != (
                "claude/claude-opus-4-1:high"
            ):
                assert time.monotonic() < until, chat["agent"]
                time.sleep(0.1)
            assert (chat["slot"], chat["state"]) == ("", "resting")
            assert page.url == address
            assert len(started(tmp_path)) == 1
            expect(page.locator(".toast")).to_have_count(0)
            # Read again a few times over, the chip says so still.
            page.wait_for_timeout(4500)
            expect(chip).to_have_text("Claude Code Opus 4.1 High")

            # What is said next carries the conversation on at them.
            say = page.locator("[data-hmz=say] textarea")
            say.fill("what was the word?")
            say.press("Enter")
            expect(page.locator("[data-hmz=thread]")).to_contain_text(
                "did: what was the word?"
            )
            then = started(tmp_path)[-1]
            assert flag(then, "--resume") == first["session"]
            assert (flag(then, "--model"), flag(then, "--effort")) == (
                "claude-opus-4-1",
                "high",
            )
            expect(page.locator("[data-hmz=say] [data-hmz=chat-model]")).to_have_text(
                "Claude Code Opus 4.1 High"
            )
            stop(page)


def test_an_archived_chat_of_no_folder_is_listed_put_back_and_deleted_in_settings(
    project: Path, engine: str
) -> None:
    """No folder picked names its directory: it is listed under `No folder` all the same."""
    with served() as site, opened(site, engine=engine, width=1280, height=800) as page:
        go(page, "/new/chat?scratch=1")
        expect(
            page.locator("[data-role=assistant] [data-hmz=pick-model]")
        ).to_have_attribute("data-value", "claude-haiku-4-5")
        page.locator("[data-hmz=start] [data-hmz=permission]").click()
        page.get_by_role("menu", name="Permissions").locator(
            "[data-permission=danger-full-access]"
        ).click()
        page.locator("[data-hmz=composer-text]").fill("of no folder")
        page.locator("[data-hmz=composer-text]").press("Enter")
        page.wait_for_url(re.compile(r".*#/chats/[^/?]+$"))
        name = urllib.parse.unquote(page.url.split("#/chats/")[1])
        expect(page.locator("[data-hmz=say] .send")).to_have_attribute(
            "aria-label", "Send"
        )
        assert _call(page, "chat.get", {"chat": name})["folderless"] is True
        stop(page)
        _bar_menu(page).get_by_role("menuitem", name="Archive", exact=True).click()
        expect(_rows(page)).to_have_count(0)

        # Whichever folder the settings are of, it stands under `No folder`, the folder's
        # own list saying nothing of an empty one beside it.
        go(page, f"/workspace/archived?workspace={project}")
        archived = page.locator("[data-hmz=archived-chats]")
        nowhere = archived.locator("[data-hmz=archived-nowhere]")
        expect(nowhere.locator("h4")).to_have_text("No folder")
        listed = nowhere.locator("[data-hmz=archived-chat]")
        expect(listed).to_have_count(1)
        expect(listed).to_have_attribute("data-chat", name)
        expect(archived).not_to_contain_text("No archived chats.")
        listed.get_by_role("button", name="Unarchive").click()
        expect(nowhere).to_have_count(0)
        expect(archived).to_contain_text("No archived chats.")
        assert not _call(page, "chat.get", {"chat": name})["archived"]

        # Archived again, it is deleted from there, its directory with it.
        _call(page, "chat.archive", {"chat": name})
        # The settings of `No folder` itself, opened from its heading, hold it alone, under
        # no heading: the dialog says whose it is.
        go(page, "/settings/general")
        go(page, "/workspace/archived?scratch=1")
        expect(page.locator("[data-hmz=workspace-name]")).to_have_text("No folder")
        expect(page.locator(".settings-nav a")).to_have_text(["Archived chats"])
        expect(nowhere.locator("h4")).to_have_count(0)
        expect(listed).to_have_count(1)
        listed.locator("[data-hmz=archived-delete]").click()
        dialog = page.locator("[data-hmz=dialog-delete]")
        dialog.locator("[data-hmz=delete-confirm]").click()
        # Which closes only once the daemon has deleted it. The settings were over the view of
        # that very chat: a new one stands in its place.
        expect(dialog).to_have_count(0)
        expect(page.locator("div[data-hmz=new-chat]")).to_be_visible()
        expect(listed).to_have_count(0)
        assert _call(page, "chat.list", {"archived": True})["chats"] == []


def test_a_chat_a_backup_target_holds_is_opened_and_downloaded_as_a_chat(
    project: Path, engine: str
) -> None:
    import tomlkit

    from hmz.web._internal.places import config

    target: dict[str, Any] = {
        "name": "t",
        "url": str(project / "nowhere.git"),
        "policies": [],
    }
    config().mkdir(parents=True, exist_ok=True)
    (config() / "settings.toml").write_text(
        tomlkit.dumps({"backup": {"targets": [target], "defaults": []}})
    )

    def stored(name: str, *, here: bool) -> dict[str, Any]:
        return {
            "key": f"m/w/{name}",
            "machine": "m",
            "workspace": str(project),
            "epic": name,
            "flow": "",
            "task": name,
            "began": "2026-01-01T00:00:00Z",
            "how": "stopped",
            "chat": True,
            "here": here,
        }

    wire = Wire(
        faked={
            "backups.epics": lambda _: {
                "result": {
                    "epics": [stored("kept", here=True), stored("away", here=False)]
                }
            },
            "backups.pull": lambda _: {"result": {"name": "away"}},
        }
    )
    with served() as site, opened(site, engine=engine, routed=wire.routes) as page:
        go(page, "/download")
        kept = page.locator("[data-hmz=stored-epic][data-epic=kept]")
        # Said as a chat, and opened among the chats.
        expect(kept).to_contain_text("chat")
        expect(kept.get_by_role("link", name="Open")).to_have_attribute(
            "href", "#/chats/kept"
        )
        away = page.locator("[data-hmz=stored-epic][data-epic=away]")
        away.get_by_role("button", name="Download").click()
        page.wait_for_url(re.compile(r".*#/chats/away$"))


def test_a_harness_session_is_offered_a_chat_only_where_its_harness_carries_one_on(
    project: Path, engine: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tests.support.kept import Settings

    here = str(project.resolve())
    # One the stand-in `claude` had of its own, as it logs one: carried on from a copy.
    plain = "".join(one if one.isalnum() else "-" for one in here)
    log = (
        tmp_path
        / "claude"
        / "projects"
        / plain
        / "c0c0c0c0-1111-4222-8333-444444444444"
    )
    log.parent.mkdir(parents=True)
    log.with_suffix(".jsonl").write_text(
        json.dumps(
            {
                "type": "user",
                "cwd": here,
                "timestamp": "2026-01-01T00:00:00+00:00",
                "message": {"role": "user", "content": "the word is guava"},
            }
        )
        + "\n"
    )
    # And one of an `opencode` that is only a name on PATH, in the database it keeps every
    # session in: listed and read, and carried on by nothing.
    stub = tmp_path / "bin" / "opencode"
    stub.write_text("#!/bin/sh\n")
    stub.chmod(0o755)
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "share"))
    daemons.begins(tmp_path / "share")
    store = tmp_path / "share" / "opencode" / "opencode.db"
    store.parent.mkdir(parents=True)
    with sqlite3.connect(store) as rows:
        rows.execute(
            "create table session (id, parent_id, directory, title, time_created, "
            "time_updated)"
        )
        rows.execute(
            "create table message (id, session_id, time_created, time_updated, data)"
        )
        rows.execute(
            "create table part (id, message_id, session_id, time_created, data)"
        )
        rows.execute(
            "insert into session values ('ses_1', null, ?, 'The word is plum', 1000, 2000)",
            (here,),
        )
        rows.execute(
            "insert into message values ('m1', 'ses_1', 1000, 1000, ?)",
            (json.dumps({"role": "user"}),),
        )
        rows.execute(
            "insert into part values ('p1', 'm1', 'ses_1', 1000, ?)",
            (json.dumps({"type": "text", "text": "the word is plum"}),),
        )
    rows.close()
    before = store.read_bytes()
    Settings().harness_sessions = True
    workspace = urllib.parse.quote(here, safe="")

    with served() as site, opened(site, engine=engine, width=1280, height=800) as page:
        listed = page.locator("[data-hmz=sidebar] [data-hmz=harness-session]")
        expect(listed).to_have_count(2)
        note = page.locator("[data-hmz=harness-note]")
        adopt = page.locator("[data-hmz=harness-adopt]")

        go(page, f"/harness/opencode/ses_1?workspace={workspace}")
        expect(page.locator("[data-hmz=thread]")).to_contain_text("the word is plum")
        expect(note).to_have_text(
            "Read-only. A session of OpenCode cannot be continued in a chat."
        )
        expect(adopt).to_have_count(0)
        refused = page.evaluate(
            """async (named) => (await import('/api.js')).call('chat.harness.adopt', named)
                .then(() => '', (error) => error.message)""",
            {"workspace": here, "harness": "opencode", "session": "ses_1"},
        )
        assert refused == "A session of opencode cannot be continued in a chat."

        go(page, f"/harness/claude/{log.name}?workspace={workspace}")
        expect(note).to_contain_text("Continuing copies it into a chat here")
        expect(adopt).to_be_visible()
    assert store.read_bytes() == before
