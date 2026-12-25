"""Ai-chan's drawer in a real browser: her button, her list, its menu and swipe, and her chat.

Her conversations are faked on the wire where only how the
list is drawn is under test, and real -- the stand-in `claude` answering -- where a conversation
is made and talked to.
"""

from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING, Any

import pytest
from playwright.sync_api import expect

from tests.e2e.web.doubles_browser import ENGINES, Wire, go, opened
from tests.support.doubles_core import install
from tests.support.doubles_web import Browser, served

if TYPE_CHECKING:
    from pathlib import Path

    from playwright.sync_api import FloatRect, Locator, Page

    from tests.support.doubles_web import Site

pytestmark = [
    pytest.mark.parametrize("engine", ENGINES),
    pytest.mark.usefixtures("daemon"),
]

#: What a row never says: what the conversation reaches, thinks with or may do, or how it stands.
_UNSAID = re.compile(
    r"daemon|workspace|epic|folded|waiting|answering|claude|opus|read-only|network",
    re.IGNORECASE,
)


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, asking: None) -> Path:
    """The stand-in `claude` alone on PATH, and a project."""
    return install(tmp_path, monkeypatch)


@pytest.fixture
def linked(monkeypatch: pytest.MonkeyPatch) -> None:
    """Her host told its scoped link, where it is a thread of the test's own daemon.

    A host of its own is told the link in its environment as it starts; a thread of this
    process reads this process's, so the one conversation a test makes is given a slot known
    beforehand, and the link of that slot is named here.
    """
    from hmz.web._internal import where

    def slot(kind: str = "chat") -> str:
        return "ai:feedc0de0001" if kind == "ai" else fresh(kind)

    fresh = where.chat
    monkeypatch.setattr(where, "chat", slot)
    monkeypatch.setenv("HUMANIZE_AICHAN_LINK", str(where.at() / "ai-feedc0de0001.sock"))


def _conversation(ident: int, title: str, latest: str, **said: Any) -> dict[str, Any]:
    return {
        "id": ident,
        "title": title,
        "scope": "daemon",
        "workspace": "/home/ai/m",
        "epic": "",
        "nous": "claude/claude-opus-4-1",
        "preset": "read-only",
        "slot": f"ai:{ident}",
        "state": "folded",
        "created": f"2026-01-0{ident}T00:00:00Z",
        "latest": latest,
        "updated": f"2026-01-0{ident}T00:00:00Z",
    } | said


def _listed() -> list[dict[str, Any]]:
    """Four conversations, newest first as the daemon lists them."""
    return [
        _conversation(4, "Stop the refactor", "Told the actor to stop."),
        _conversation(3, "Run the tests", "x" * 120, state="running"),
        # Said in last of all, though made before the two above.
        _conversation(
            2,
            "What happened today, every bit of it, one line for each thing that was done",
            "Four things today: " + "all of them done " * 6,
            updated="2026-01-09T00:00:00Z",
        ),
        _conversation(1, "", "hi"),
    ]


def _wire(held: list[dict[str, Any]]) -> Wire:
    """A wire whose daemon lists `held`, and forgets the one it is told to."""

    def forgets(params: dict[str, Any]) -> dict[str, Any]:
        held[:] = [one for one in held if one["id"] != params["id"]]
        return {"result": {}}

    return Wire(
        faked={
            "aichan.list": lambda _: {"result": {"conversations": list(held)}},
            "aichan.forget": forgets,
        }
    )


def _drawer(page: Page) -> Locator:
    """Opens her drawer from the view's bar, and answers it."""
    page.locator("[data-hmz=bar] [data-hmz=aichan-toggle]").click()
    drawer = page.locator("[data-hmz=aichan]")
    expect(drawer).to_be_visible()
    return drawer


def _box(of: Locator) -> FloatRect:
    """Where something is drawn."""
    found = of.bounding_box()
    assert found is not None
    return found


def _titles(drawer: Locator) -> list[str]:
    return drawer.locator(
        "[data-hmz=aichan-conversation] .aichan-title"
    ).all_inner_texts()


def _swipe(page: Page, row: Locator, by: int) -> None:
    """Drags a finger along a row, from near its right edge, and lets go."""
    box = _box(row)
    row.evaluate(
        """(row, [x, y, by]) => {
            const touch = (type, at) => row.querySelector('.aichan-pick').dispatchEvent(
                new PointerEvent(type, {pointerId: 7, pointerType: 'touch', isPrimary: true,
                    bubbles: true, cancelable: true, clientX: at, clientY: y}))
            touch('pointerdown', x)
            for (let step = 1; step <= 6; step++) touch('pointermove', x + (by * step) / 6)
            touch('pointerup', x + by)
        }""",
        [box["x"] + box["width"] - 30, box["y"] + box["height"] / 2, by],
    )


def test_ai_chans_button_ends_the_bar_of_every_view(project: Path, engine: str) -> None:
    with served() as site, opened(site, engine=engine) as page:
        drawer = page.locator("[data-hmz=aichan]")
        for address in (
            "/new",
            "/new/chat",
            f"/new/chat?workspace={project.resolve()}",
            "/flows",
            "/envs",
            "/epics/import",
            "/chats/none-such",
        ):
            go(page, address)
            bar = page.locator("[data-hmz=page] [data-hmz=bar]")
            last = bar.locator(".bar-actions > *").last
            expect(last).to_have_attribute("data-hmz", "aichan-toggle")
            expect(last).to_be_visible()
            # Drawn as her avatar, loaded: a WebP of the page's own, round, not pixel art.
            avatar = last.locator("img")
            expect(avatar).to_have_attribute("src", "/ai-chan/avatar.webp")
            assert avatar.evaluate("(img) => img.complete && img.naturalWidth") == 256
            assert avatar.evaluate("(img) => getComputedStyle(img).imageRendering") in (
                "auto",
                "",
            )
            # It says whether the drawer is open, which stays as it was from view to view.
            expect(last).to_have_attribute(
                "aria-pressed", "true" if drawer.is_visible() else "false"
            )
        page.locator("[data-hmz=bar] [data-hmz=aichan-toggle]").click()
        expect(drawer).to_be_visible()
        go(page, "/new/chat")
        expect(drawer).to_be_visible()
        expect(
            page.locator("[data-hmz=bar] [data-hmz=aichan-toggle]")
        ).to_have_attribute("aria-pressed", "true")
        # No avatar over the drawer itself: her name, and New.
        expect(drawer.locator(".aichan-head img")).to_have_count(0)
        expect(drawer.locator(".aichan-head h2")).to_have_text("Ai-chan")


def _fails_to_open(site: Site, engine: str) -> None:
    """Opens a view whose module is not served, in the macOS app's narrow window."""
    app = (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15"
        " (KHTML, like Gecko) humanize-desktop/0.0.0"
    )
    with opened(
        site,
        engine=engine,
        width=700,
        user_agent=app,
        routed=lambda page: page.route(
            "**/views/flows.js*", lambda route: route.abort()
        ),
    ) as page:
        page.evaluate("() => { location.hash = '#/flows' }")
        view = page.locator("[data-hmz=page] .view")
        expect(view).to_contain_text("This view failed to open")
        bar = view.locator("[data-hmz=bar]")
        expect(bar).to_have_attribute("data-tauri-drag-region", "deep")
        assert _box(bar)["height"] == 44
        # On a narrow window the sidebar is shown from it, clear of the window's own buttons.
        assert _box(bar.locator(".bar-side"))["x"] >= 76
        expect(bar.locator(".bar-actions > *").last).to_have_attribute(
            "data-hmz", "aichan-toggle"
        )
        # Nothing said stands under the bar's row.
        assert _box(view.locator("[role=alert]").first)["y"] >= 44


def test_a_view_that_failed_to_open_is_under_a_bar_with_her_button(
    project: Path, engine: str
) -> None:
    """The one state no view draws: the window is still moved by its bar, which she ends."""
    # The page says what failed to the console too, which is all that went wrong here.
    with served() as site, pytest.raises(AssertionError, match="the page went wrong"):
        _fails_to_open(site, engine)


def test_a_new_conversation_is_a_chat_with_her_nous_and_her_permission_under_its_box(
    project: Path, engine: str, tmp_path: Path
) -> None:
    wire = Wire()
    with served() as site, opened(site, engine=engine, routed=wire.routes) as page:
        go(page, f"/new/chat?workspace={project.resolve()}")
        drawer = _drawer(page)
        # None yet: the drawer says so, and offers to make one.
        none = drawer.locator("[data-hmz=aichan-none]")
        expect(none).to_contain_text("No conversations yet")
        none.get_by_role("button", name="New conversation").click()
        # A chat, with nothing said in it yet: no form, no tab, no field but its box.
        chat = drawer.locator("[data-hmz=aichan-chat]")
        expect(chat).to_be_visible()
        expect(chat.locator("[data-hmz=aichan-title]")).to_have_text("New conversation")
        expect(chat.locator("[data-hmz=aichan-log] .said")).to_have_count(0)
        expect(drawer.locator("form.form, .form, select, [role=tab]")).to_have_count(0)
        expect(drawer.locator("input, textarea")).to_have_count(1)
        box = chat.locator("[data-hmz=aichan-say]")
        typed = box.locator("textarea")
        expect(typed).to_be_focused()
        # No title to give before there is a conversation, nor a pencil to give one with;
        # and nowhere a network to allow: hers always.
        expect(chat.locator("[data-hmz=aichan-rename]")).to_be_hidden()
        expect(drawer).not_to_contain_text(re.compile("network|title", re.IGNORECASE))

        # Under the box, the two chips a new chat has under its own, drawn as they are there.
        under = box.locator("[data-hmz=composer-under]")
        nous = under.locator("[data-hmz=pick-model]")
        permission = under.locator("[data-hmz=permission]")
        expect(nous).to_have_attribute("data-value", "claude-haiku-4-5")
        mine = page.locator("[data-hmz=page] [data-hmz=composer-under]")
        for chip, same in (
            (nous, mine.locator("[data-hmz=pick-model]")),
            (permission, mine.locator("[data-hmz=permission]")),
        ):
            look = """(el) => {
                const drawn = getComputedStyle(el)
                return [el.className, drawn.height, drawn.font, drawn.color,
                    drawn.backgroundColor, drawn.borderRadius]
            }"""
            assert chip.evaluate(look) == same.evaluate(look)
        # Her permission starts read-only, on the scope the page shows: a folder's workspace.
        expect(permission).to_have_text("Read only · Workspace")
        expect(permission).to_have_attribute("data-permission", "read-only")
        # Her nous is picked a level at a time, as a new chat's is.
        nous.click()
        picking = page.get_by_role("menu", name="Nous")
        expect(picking.locator(".choice.step .choice-label")).to_have_text(
            ["Harness", "Model", "Effort"]
        )
        picking.locator("[data-hmz=step-model]").click()
        expect(picking.locator("[data-value=claude-opus-4-1]")).to_be_visible()
        page.keyboard.press("Escape")

        # Its menu: her two presets, as a chat's are named, and under them her scope.
        permission.click()
        menu = page.get_by_role("menu", name="Permissions")
        items = menu.get_by_role("menuitem")
        expect(items.locator(".choice-label")).to_have_text(
            ["Read only", "Full access", "Daemon", "Workspace", "Epic"]
        )
        expect(menu).not_to_contain_text(re.compile("network", re.IGNORECASE))
        expect(menu.locator("[data-scope=workspace]")).to_contain_text("project")
        expect(menu.locator(".choice.chosen .choice-label")).to_have_text(
            ["Read only", "Workspace"]
        )
        # No epic is shown: none to hold her to, which the row says and is not picked.
        epic = menu.locator("[data-scope=epic]")
        expect(epic).to_have_attribute("aria-disabled", "true")
        epic.click(force=True)
        expect(menu).to_be_visible()
        expect(permission).to_have_text("Read only · Workspace")
        page.screenshot(path=str(tmp_path / "aichan-new.png"))
        menu.locator("[data-scope=daemon]").click()
        expect(permission).to_have_text("Read only · Daemon")
        permission.click()
        menu.locator("[data-permission=danger-full-access]").click()
        expect(permission).to_have_text("Full access · Daemon")
        expect(permission).to_have_attribute("data-permission", "danger-full-access")

        # Nothing was made by any of it: the first line said makes it.
        assert wire.params("aichan.create") == []
        drawer.get_by_role("button", name="Close panel").click()
        expect(drawer).to_be_hidden()


def test_a_new_conversation_on_a_view_of_no_folder_is_of_the_daemons_scope(
    project: Path, engine: str
) -> None:
    with served() as site, opened(site, engine=engine) as page:
        go(page, "/flows")
        drawer = _drawer(page)
        drawer.locator("[data-hmz=aichan-new]").click()
        permission = drawer.locator("[data-hmz=aichan-say] [data-hmz=permission]")
        expect(permission).to_have_text("Read only · Daemon")


def test_her_conversations_are_listed_as_a_chat_app_lists_them(
    project: Path, engine: str, tmp_path: Path
) -> None:
    held = _listed()
    wire = _wire(held)
    with served() as site, opened(site, engine=engine, routed=wire.routes) as page:
        go(page, "/new/chat")
        drawer = _drawer(page)
        rows = drawer.locator("[data-hmz=aichan-conversation]")
        expect(rows).to_have_count(4)
        # The latest said in first: not the order they were made in.
        assert _titles(drawer) == [
            "What happened today, every bit of it, one line for each thing that was done",
            "Stop the refactor",
            "Run the tests",
            "Ai-chan #1",
        ]
        # A face, a title and one line: nothing of its scope, its nous, its permission
        # or how it stands, and no button of its own.
        for at in range(4):
            row = rows.nth(at)
            expect(row).not_to_contain_text(_UNSAID)
            face = row.locator("img.aichan-face")
            assert re.fullmatch(
                r"/ai-chan/face-(0[1-9]|1[0-6])\.webp", face.get_attribute("src") or ""
            )
            assert face.evaluate("(img) => img.complete && img.naturalWidth") == 160
            assert face.evaluate("(img) => getComputedStyle(img).borderRadius") != "0px"
            expect(row.locator("button:visible")).to_have_count(1)
            assert _box(row)["height"] <= 60
        expect(drawer.get_by_role("button", name="Forget")).to_have_count(0)
        # Her turn open: typing, in place of what was last said.
        expect(rows.nth(2).locator("[data-hmz=aichan-latest]")).to_have_text("typing…")
        expect(rows.nth(1).locator("[data-hmz=aichan-latest]")).to_have_text(
            "Told the actor to stop."
        )
        # A long title and a long line are each one line, cut short, inside the row.
        for cut in (".aichan-title", "[data-hmz=aichan-latest]"):
            long = rows.nth(0).locator(cut)
            assert long.evaluate("(el) => el.scrollWidth > el.clientWidth")
            assert (
                long.evaluate("(el) => getComputedStyle(el).textOverflow") == "ellipsis"
            )
            assert _box(long)["height"] <= 20
        # Two conversations are told apart by their faces.
        faces = {rows.nth(at).locator("img").get_attribute("src") for at in range(4)}
        assert len(faces) == 4
        page.screenshot(path=str(tmp_path / "aichan-list.png"))

        # Its menu, under the pointer's other button: three things.
        rows.nth(1).click(button="right")
        menu = page.locator(".popover.context")
        expect(menu.get_by_role("menuitem")).to_have_text(
            ["Pin", "Mark as unread", "Delete"]
        )
        assert menu.evaluate("(el) => getComputedStyle(el).boxShadow") == "none"
        menu.get_by_role("menuitem", name="Pin").click()
        # Pinned, it is first, and says so.
        assert _titles(drawer)[0] == "Stop the refactor"
        expect(rows.nth(0).locator("[data-hmz=aichan-pinned]")).to_have_count(1)
        # By the keys: Alt and Enter on the row, as the menu key.
        rows.nth(3).locator(".aichan-pick").focus()
        page.keyboard.press("Alt+Enter")
        expect(menu.get_by_role("menuitem")).to_have_text(
            ["Pin", "Mark as unread", "Delete"]
        )
        page.keyboard.press("Enter")
        assert _titles(drawer)[:2] == ["Stop the refactor", "Ai-chan #1"]
        rows.nth(1).locator(".aichan-pick").focus()
        page.keyboard.press("ContextMenu")
        expect(menu.get_by_role("menuitem").first).to_have_text("Unpin")
        menu.get_by_role("menuitem", name="Mark as unread").click()
        unread = rows.nth(1)
        expect(unread.locator("[data-hmz=aichan-unread]")).to_have_count(1)
        assert (
            unread.locator(".aichan-title").evaluate(
                "(el) => getComputedStyle(el).fontWeight"
            )
            == "700"
        )
        # Both are kept in this browser: there again once the page is read again.
        page.reload()
        drawer = page.locator("[data-hmz=aichan]")
        expect(drawer).to_be_visible()
        rows = drawer.locator("[data-hmz=aichan-conversation]")
        expect(rows).to_have_count(4)
        assert _titles(drawer)[:2] == ["Stop the refactor", "Ai-chan #1"]
        expect(rows.nth(1).locator("[data-hmz=aichan-unread]")).to_have_count(1)
        rows.nth(1).click(button="right")
        menu.get_by_role("menuitem", name="Mark as read").click()
        expect(rows.nth(1).locator("[data-hmz=aichan-unread]")).to_have_count(0)
        rows.nth(1).click(button="right")
        menu.get_by_role("menuitem", name="Unpin").click()
        assert _titles(drawer)[-1] == "Ai-chan #1"

        # Something said in one since it was read makes it unread, and puts it first
        # under the pinned.
        held[0] = {**held[0], "updated": "2026-02-01T00:00:00Z", "latest": "And done."}
        said = drawer.locator("[data-id='4']")
        expect(said.locator("[data-hmz=aichan-latest]")).to_have_text("And done.")
        expect(said.locator("[data-hmz=aichan-unread]")).to_have_count(1)
        held[2] = {**held[2], "updated": "2026-02-02T00:00:00Z", "latest": "More."}
        other = drawer.locator("[data-id='2']")
        expect(other.locator("[data-hmz=aichan-unread]")).to_have_count(1)
        assert _titles(drawer)[:2] == [
            "Stop the refactor",
            "What happened today, every bit of it, one line for each thing that was done",
        ]

        # Delete asks first, in the row's place, and Cancel and Escape take it back.
        other.click(button="right")
        menu.get_by_role("menuitem", name="Delete").click()
        ask = other.locator("[data-hmz=aichan-ask]")
        expect(ask).to_contain_text("Delete this conversation?")
        expect(ask.locator("[data-hmz=aichan-keep]")).to_be_focused()
        page.keyboard.press("Escape")
        expect(ask).to_have_count(0)
        expect(drawer).to_be_visible()
        assert wire.params("aichan.forget") == []
        other.click(button="right")
        menu.get_by_role("menuitem", name="Delete").click()
        ask.locator("[data-hmz=aichan-delete]").click()
        expect(rows).to_have_count(3)
        assert [one["id"] for one in wire.params("aichan.forget")] == [2]
        # Nothing is kept of it: the next conversation of its number starts unmarked.
        kept = page.evaluate("() => localStorage.getItem('hmz-aichan-marks')")
        assert '"2"' not in kept
        assert "[2" not in kept

        # The last gone, the drawer says there is none.
        del held[:]
        expect(drawer.locator("[data-hmz=aichan-none]")).to_be_visible()
        expect(rows).to_have_count(0)


def test_a_row_swiped_left_by_a_finger_shows_what_its_menu_offers(
    project: Path, engine: str, tmp_path: Path
) -> None:
    held = _listed()
    wire = _wire(held)
    with (
        served() as site,
        opened(
            site, engine=engine, width=390, height=844, touch=True, routed=wire.routes
        ) as page,
    ):
        go(page, "/new/chat")
        # On a phone the drawer covers the view, and its rows run its whole width.
        drawer = _drawer(page)
        rows = drawer.locator("[data-hmz=aichan-conversation]")
        expect(rows).to_have_count(4)
        assert _box(rows.nth(0))["width"] == 390
        tray = rows.nth(1).locator("[data-hmz=aichan-swipe]")
        expect(tray).to_be_hidden()
        # A short drag is no swipe: the row slides back.
        _swipe(page, rows.nth(1), -60)
        expect(rows.nth(1)).not_to_have_class(re.compile("swiped"))
        expect(tray).to_be_hidden()
        # Past the half of what stands beside it, it stays open on the same three.
        _swipe(page, rows.nth(1), -160)
        expect(rows.nth(1)).to_have_class(re.compile("swiped"))
        expect(tray.locator("button")).to_have_text(["Pin", "Mark as unread", "Delete"])
        # Slid in whole, its last at the row's right edge.
        page.wait_for_timeout(400)
        last = _box(tray.locator("button").last)
        assert round(last["x"] + last["width"]) == 390
        assert tray.evaluate("(el) => !el.inert")
        page.screenshot(path=str(tmp_path / "aichan-swiped.png"))
        # The view under the drawer scrolling, as one written in does, leaves it open; its
        # own list scrolling shuts it.
        scrolls = "(el) => el.dispatchEvent(new Event('scroll'))"
        page.locator("[data-hmz=page]").evaluate(scrolls)
        expect(rows.nth(1)).to_have_class(re.compile("swiped"))
        drawer.locator("[data-hmz=aichan-list]").evaluate(scrolls)
        expect(rows.nth(1)).not_to_have_class(re.compile("swiped"))
        # No row is moved while a finger drags one: the list is put in order once it lifts.
        dragged = drawer.locator("[data-id='1']")
        box = _box(dragged)
        touch = """(row, [type, x, y]) => row.querySelector('.aichan-pick').dispatchEvent(
            new PointerEvent(type, {pointerId: 5, pointerType: 'touch', isPrimary: true,
                bubbles: true, cancelable: true, clientX: x, clientY: y}))"""
        at = [box["x"] + box["width"] - 30, box["y"] + box["height"] / 2]
        dragged.evaluate(touch, ["pointerdown", *at])
        dragged.evaluate(touch, ["pointermove", at[0] - 40, at[1]])
        expect(dragged).to_have_class(re.compile("swiping"))
        before = _titles(drawer)
        held[3] = {**held[3], "updated": "2026-03-01T00:00:00Z", "latest": "Moved."}
        expect(dragged.locator("[data-hmz=aichan-latest]")).to_have_text("Moved.")
        assert _titles(drawer) == before
        dragged.evaluate(touch, ["pointerup", at[0] - 40, at[1]])
        expect(dragged).not_to_have_class(re.compile("swiping"))
        held[3] = {**held[3], "latest": "Moved up."}
        expect(dragged.locator("[data-hmz=aichan-latest]")).to_have_text("Moved up.")
        assert _titles(drawer)[0] == "Ai-chan #1"
        held[3] = _conversation(1, "", "hi")
        expect(dragged.locator("[data-hmz=aichan-latest]")).to_have_text("hi")
        assert _titles(drawer) == before
        _swipe(page, rows.nth(1), -160)
        expect(rows.nth(1)).to_have_class(re.compile("swiped"))
        # One row is open at a time.
        _swipe(page, rows.nth(2), -160)
        expect(rows.nth(2)).to_have_class(re.compile("swiped"))
        expect(rows.nth(1)).not_to_have_class(re.compile("swiped"))
        # A press of the row open shuts it, and opens no conversation.
        rows.nth(2).locator(".aichan-pick").click(position={"x": 250, "y": 20})
        expect(rows.nth(2)).not_to_have_class(re.compile("swiped"))
        expect(drawer.locator("[data-hmz=aichan-chat]")).to_have_count(0)
        # What stands beside it does what the menu does.
        _swipe(page, rows.nth(2), -160)
        rows.nth(2).locator("[data-act=pin]").click()
        assert _titles(drawer)[0] == "Run the tests"
        expect(rows.nth(0)).not_to_have_class(re.compile("swiped"))
        _swipe(page, rows.nth(0), -160)
        expect(rows.nth(0).locator("[data-act=pin]")).to_have_text("Unpin")
        rows.nth(0).locator("[data-act=read]").click()
        expect(rows.nth(0).locator("[data-hmz=aichan-unread]")).to_have_count(1)
        _swipe(page, rows.nth(3), -160)
        rows.nth(3).locator("[data-act=delete]").click()
        ask = rows.nth(3).locator("[data-hmz=aichan-ask]")
        expect(ask).to_be_visible()
        ask.locator("[data-hmz=aichan-delete]").click()
        expect(rows).to_have_count(3)
        assert [one["id"] for one in wire.params("aichan.forget")] == [1]

        # A finger resting on a row opens its menu, and the row is not opened by it.
        rows.nth(1).locator(".aichan-pick").evaluate(
            """(pick) => {
                const box = pick.getBoundingClientRect()
                pick.dispatchEvent(new PointerEvent('pointerdown', {pointerId: 9,
                    pointerType: 'touch', isPrimary: true, bubbles: true,
                    clientX: box.x + 100, clientY: box.y + 20}))
            }"""
        )
        menu = page.locator(".popover.context")
        expect(menu.get_by_role("menuitem")).to_have_text(
            ["Pin", "Mark as unread", "Delete"]
        )
        expect(drawer.locator("[data-hmz=aichan-chat]")).to_have_count(0)


def test_a_hold_on_a_row_opens_one_menu(project: Path, engine: str) -> None:
    """One hold on a row opens one menu: counted as it is added, not as it is left."""
    held = _listed()
    wire = _wire(held)
    with (
        served() as site,
        opened(
            site, engine=engine, width=390, height=844, touch=True, routed=wire.routes
        ) as page,
    ):
        go(page, "/new/chat")
        drawer = _drawer(page)
        row = drawer.locator("[data-hmz=aichan-conversation]").nth(1)
        row.locator(".aichan-pick").evaluate(
            """(pick) => {
                const box = pick.getBoundingClientRect()
                window.__opened = new Set()
                new MutationObserver((records) => {
                    for (const one of records)
                        for (const node of one.addedNodes)
                            if (node.nodeType === 1) {
                                const menu = node.matches('.popover.context')
                                    ? node : node.querySelector('.popover.context')
                                if (menu) window.__opened.add(menu)
                            }
                }).observe(document.body, {childList: true, subtree: true})
                pick.dispatchEvent(new PointerEvent('pointerdown', {pointerId: 9,
                    pointerType: 'touch', isPrimary: true, bubbles: true,
                    clientX: box.x + 100, clientY: box.y + 20}))
            }"""
        )
        menu = page.locator(".popover.context")
        expect(menu.get_by_role("menuitem")).to_have_text(
            ["Pin", "Mark as unread", "Delete"]
        )
        # A second menu would replace the first, so the count is of every menu added.
        page.wait_for_timeout(600)
        assert page.evaluate("window.__opened.size") == 1
        expect(drawer.locator("[data-hmz=aichan-chat]")).to_have_count(0)


def test_a_delete_answered_late_leaves_what_was_opened_meanwhile_and_takes_a_slow_press(
    project: Path, engine: str
) -> None:
    held = _listed()
    wire = _wire(held)
    forgets = wire.faked["aichan.forget"]
    # Answered when the test says so, as a daemon far away answers.
    wire.faked["aichan.forget"] = lambda _: None
    with (
        served() as site,
        opened(
            site, engine=engine, width=390, height=844, touch=True, routed=wire.routes
        ) as page,
    ):
        go(page, "/new/chat")
        drawer = _drawer(page)
        rows = drawer.locator("[data-hmz=aichan-conversation]")
        expect(rows).to_have_count(4)
        last = drawer.locator("[data-id='1']")
        _swipe(page, last, -160)
        expect(last).to_have_class(re.compile("swiped"))
        # Slid in whole before it is pressed.
        page.wait_for_timeout(400)
        last.locator("[data-act=delete]").click()
        ask = last.locator("[data-hmz=aichan-ask]")
        expect(ask).to_be_visible()
        # A finger slow on Delete presses it: what asks is not rested on as the row is, so
        # no menu opens and the click that follows the lift is the button's.
        ask.locator("[data-hmz=aichan-delete]").evaluate(
            """async (button) => {
                const box = button.getBoundingClientRect()
                const touch = (type) => button.dispatchEvent(new PointerEvent(type, {
                    pointerId: 11, pointerType: 'touch', isPrimary: true, bubbles: true,
                    cancelable: true, clientX: box.x + 8, clientY: box.y + 8}))
                touch('pointerdown')
                await new Promise((done) => setTimeout(done, 700))
                touch('pointerup')
                button.click()
            }"""
        )
        expect(ask.locator("[data-hmz=aichan-delete]")).to_have_text("Deleting…")
        expect(page.locator(".popover.context")).to_have_count(0)
        assert [one["id"] for one in wire.params("aichan.forget")] == [1]

        # A new conversation begun before the daemon answers stays, with what was typed.
        drawer.locator("[data-hmz=aichan-new]").click()
        form = drawer.locator("[data-hmz=aichan-chat]")
        typed = form.locator("[data-hmz=aichan-say] textarea")
        typed.fill("what is running")
        forgets({"id": 1})
        wire.answer(page, "aichan.forget", {})
        page.wait_for_timeout(300)
        expect(form).to_be_visible()
        expect(typed).to_have_value("what is running")
        expect(drawer.locator("[data-hmz=aichan-list]")).to_be_hidden()
        # On a phone's width her permission is still said whole, her scope after it.
        said = form.locator("[data-hmz=permission] .chip-value")
        expect(said).to_have_text("Read only · Workspace")
        assert said.evaluate("(el) => el.scrollWidth <= el.clientWidth")


@pytest.mark.usefixtures("linked")
def test_a_conversation_is_made_with_the_nous_picked_and_drawn_in_bubbles(
    project: Path, engine: str, tmp_path: Path
) -> None:
    wire = Wire()
    with served() as site, opened(site, engine=engine, routed=wire.routes) as page:
        go(page, "/new")
        drawer = _drawer(page)
        drawer.locator("[data-hmz=aichan-new]").click()
        chat = drawer.locator("[data-hmz=aichan-chat]")
        # Another nous than the one the chip starts on.
        chip = chat.locator("[data-hmz=pick-model]")
        expect(chip).to_have_attribute("data-value", "claude-haiku-4-5")
        chip.click()
        page.get_by_role("menu", name="Nous").locator("[data-hmz=step-model]").click()
        page.get_by_role("menu", name="Nous").locator(
            "[data-value=claude-opus-4-1]"
        ).click()
        expect(chip).to_have_attribute("data-value", "claude-opus-4-1")
        # Of the daemon's scope, not the folder's the view shows.
        chat.locator("[data-hmz=permission]").click()
        page.get_by_role("menu", name="Permissions").locator(
            "[data-scope=daemon]"
        ).click()
        # The view it is typed in is the one it goes on in: marked, to be found again.
        chat.evaluate("(el) => { el.dataset.kept = 'yes' }")
        task = chat.locator("[data-hmz=aichan-say] textarea")
        task.fill("hello there\nand more of it")
        task.press("Enter")

        # Made by that line, with no title and no network said, and gone on in where it
        # was typed: what was said at the right, her answer in a bubble at the left beside
        # the conversation's face.
        expect(chat.locator("[data-hmz=aichan-title]")).to_have_text("hello there")
        expect(chat).to_have_attribute("data-kept", "yes")
        assert wire.params("aichan.create") == [
            {
                "scope": "daemon",
                "nous": "claude/claude-opus-4-1",
                "preset": "read-only",
                "task": "hello there\nand more of it",
                "idem": wire.params("aichan.create")[0]["idem"],
            }
        ]
        # What it was made with is said under its box still, and picked no more.
        fixed = chat.locator("[data-hmz=composer-under] button")
        expect(fixed).to_have_count(2)
        expect(fixed.nth(0)).to_contain_text("Opus 4.1")
        expect(fixed.nth(1)).to_have_text("Read only · Daemon")
        for at in range(2):
            expect(fixed.nth(at)).to_be_disabled()
        log = chat.locator("[data-hmz=aichan-log]")
        mine = log.locator(".said.you .body").first
        expect(mine).to_have_text(re.compile(r"hello there\s+and more of it$"))
        hers = log.locator(".said.text").first
        expect(hers).to_be_visible()
        whole = _box(log)
        said, answered = _box(mine), _box(hers.locator(".body"))
        assert said["x"] + said["width"] == pytest.approx(
            whole["x"] + whole["width"], abs=1
        )
        face = _box(hers.locator(".g"))
        assert (face["width"], face["height"]) == (28, 28)
        assert face["x"] == pytest.approx(whole["x"], abs=1)
        assert answered["x"] > face["x"] + face["width"]
        shown = hers.locator(".g").evaluate(
            "(el) => getComputedStyle(el).backgroundImage"
        )
        assert re.search(r"/ai-chan/face-(0[1-9]|1[0-6])\.webp", shown)
        for bubble in (mine, hers.locator(".body")):
            style = bubble.evaluate(
                "(el) => [getComputedStyle(el).borderTopLeftRadius,"
                " getComputedStyle(el).backgroundColor, getComputedStyle(el).boxShadow]"
            )
            assert style[0] == "12px"
            assert style[1] != "rgba(0, 0, 0, 0)"
            assert style[2] == "none"
        # Nobody is named, nothing says she waits, and nothing is counted.
        expect(chat).not_to_contain_text(
            re.compile(r"is working|ai_chan|/1\b|Waiting|Folded|\$\d", re.IGNORECASE)
        )
        expect(
            chat.locator("[data-hmz=aichan-state], [data-hmz=aichan-folded]")
        ).to_have_count(0)
        expect(chat.locator(".usage-chip, [aria-label=Usage]")).to_have_count(0)
        expect(chat).to_have_attribute("data-state", "waiting")

        # While she answers: three dots in a bubble of hers at the foot, and Stop.
        say = chat.locator("[data-hmz=aichan-say] textarea")
        say.fill('run: [["sleep", "6"]]')
        say.press("Enter")
        typing = log.locator("[data-hmz=aichan-typing]")
        expect(typing).to_be_visible()
        expect(typing.locator("i")).to_have_count(3)
        assert (
            log.locator(":scope > *").last.get_attribute("data-hmz") == "aichan-typing"
        )
        # Stopped by her box's own button, as a chat's turn is.
        expect(
            chat.locator("[data-hmz=aichan-say]").get_by_role("button", name="Stop")
        ).to_be_visible()
        expect(chat).to_have_attribute("data-state", "running")
        page.screenshot(path=str(tmp_path / "aichan-chat.png"))
        expect(typing).to_have_count(0, timeout=30000)
        expect(log.locator(".said.ends .body").last).to_have_text(
            re.compile(r"^Worked for \d+s$")
        )

        # Beside its title, a grey pencil: nothing else of the title is pressed to rename
        # it. Escape leaves it as it was, Enter keeps what was typed, and so does leaving
        # the field.
        title = chat.locator("[data-hmz=aichan-title]")
        pencil = chat.get_by_role("button", name="Rename")
        expect(pencil).to_be_visible()
        gap = _box(pencil)["x"] - (_box(title)["x"] + _box(title)["width"])
        assert 0 <= gap <= 12
        grey, ink = (
            one.evaluate("(el) => getComputedStyle(el).color")
            for one in (pencil, title)
        )
        assert grey != ink
        title.click()
        field = chat.locator("[data-hmz=title-edit]")
        expect(field).to_have_count(0)
        pencil.click()
        expect(field).to_be_focused()
        expect(field).to_have_value("hello there")
        expect(title).to_be_hidden()
        field.fill("never kept")
        page.keyboard.press("Escape")
        expect(field).to_have_count(0)
        expect(title).to_have_text("hello there")
        expect(drawer).to_be_visible()
        assert wire.params("aichan.rename") == []
        pencil.click()
        field.fill("  What   happened ")
        page.keyboard.press("Enter")
        expect(title).to_have_text("What happened")
        expect(pencil).to_be_focused()
        pencil.click()
        field.fill("What happened today")
        say.click()
        expect(title).to_have_text("What happened today")
        assert [one["title"] for one in wire.params("aichan.rename")] == [
            "What happened",
            "What happened today",
        ]
        page.screenshot(path=str(tmp_path / "aichan-renamed.png"))

        # In the list it is a row of the same face, under its new title, and what she said
        # last.
        drawer.locator("[data-hmz=aichan-back]").click()
        row = drawer.locator("[data-hmz=aichan-conversation]")
        expect(row).to_have_count(1)
        assert (row.locator("img").get_attribute("src") or "") in shown
        expect(row.locator(".aichan-title")).to_have_text("What happened today")
        expect(row.locator("[data-hmz=aichan-latest]")).not_to_have_text("")
        expect(row.locator("[data-hmz=aichan-unread]")).to_have_count(0)
        # Nor once the list says when she last answered, which the daemon writes down a
        # moment after she did: what was read in the conversation open stays read.
        page.wait_for_timeout(7000)
        browser = Browser(site)
        browser.signs_in()
        with browser.session() as asked:
            (listed,) = asked.call("aichan.list")["conversations"]
        assert listed["updated"] > listed["created"]
        expect(row.locator("[data-hmz=aichan-latest]")).to_have_text(listed["latest"])
        expect(row.locator("[data-hmz=aichan-unread]")).to_have_count(0)
        kept = json.loads(
            page.evaluate("() => localStorage.getItem('hmz-aichan-marks')")
        )
        (marks,) = kept.values()
        assert marks["seen"] == {str(listed["id"]): listed["updated"]}

        # Her nous was written down as the one last used, by making her and by nothing
        # else: the next form starts on it, and Settings offers no such field.
        with browser.session() as asked:
            assert asked.call("settings.get")["ai_chan"] == "claude/claude-opus-4-1"
            (listed,) = asked.call("aichan.list")["conversations"]
        assert listed["nous"] == "claude/claude-opus-4-1"
        assert listed["title"] == "What happened today"
        assert "network" not in listed
        drawer.locator("[data-hmz=aichan-new]").click()
        expect(
            drawer.locator("[data-hmz=aichan-chat] [data-hmz=pick-model]")
        ).to_have_attribute("data-value", "claude-opus-4-1")
        expect(drawer.locator("[data-hmz=aichan-title]")).to_have_text(
            "New conversation"
        )
        go(page, "/settings/general")
        expect(page.locator("[data-hmz=harness-sessions]")).to_be_visible()
        expect(page.locator("[data-hmz=ai-chan-setting]")).to_have_count(0)
        expect(page.locator("[data-hmz=dialog-settings]")).not_to_contain_text(
            "Ai-chan"
        )


def test_in_the_macos_app_a_narrow_drawers_head_keeps_clear_of_the_lights(
    project: Path, engine: str
) -> None:
    """Covering the view of a narrow window, the drawer's head is the window's top left."""
    app = (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15"
        " (KHTML, like Gecko) humanize-desktop/0.0.0"
    )
    lights = 76
    with (
        served() as site,
        opened(site, engine=engine, width=700, user_agent=app) as page,
    ):
        go(page, "/new/chat")
        drawer = _drawer(page)
        assert _box(drawer)["x"] == 0
        # Nothing of its head stands under the window's own buttons, and it is the bar's height.
        assert _box(drawer.locator(".aichan-head h2"))["x"] >= lights
        assert _box(drawer.locator(".aichan-head"))["height"] == 44
        # It is the window's top row there, over the view's bar: the window is moved by it.
        expect(drawer.locator(".aichan-head")).to_have_attribute(
            "data-tauri-drag-region", "deep"
        )
        drawer.get_by_role("button", name="Close panel").click()
    # Beside the view of a wide window it is at the right, and starts where it stands.
    with served() as site, opened(site, engine=engine, user_agent=app) as page:
        go(page, "/new/chat")
        drawer = _drawer(page)
        head = _box(drawer.locator(".aichan-head"))
        assert _box(drawer.locator(".aichan-head h2"))["x"] - head["x"] == 16
        expect(drawer.locator(".aichan-head")).to_have_attribute(
            "data-tauri-drag-region", "deep"
        )


@pytest.mark.usefixtures("linked")
def test_a_conversation_whose_host_went_is_opened_again_and_carried_on(
    project: Path, engine: str, tmp_path: Path
) -> None:
    """Opened from the list once her host has gone: what was said is there, and she goes on."""
    with served() as site, opened(site, engine=engine) as page:
        browser = Browser(site)
        browser.signs_in()
        with browser.session() as asked:
            made = asked.call(
                "aichan.create",
                scope="daemon",
                nous="claude/claude-opus-4-1",
                task="hello there",
            )
            host = {"workspace": made["workspace"], "slot": made["slot"]}

            def listed() -> dict[str, Any]:
                (one,) = asked.call("aichan.list")["conversations"]
                return one

            # She answered, and her host went: the conversation is folded away.
            for _ in range(300):
                if (
                    listed()["state"] == "waiting"
                    and listed()["latest"] != "hello there"
                ):
                    break
                page.wait_for_timeout(100)
            asked.call("hosts.stop", **host)
            for _ in range(300):
                if listed()["state"] == "folded":
                    break
                page.wait_for_timeout(100)
            assert listed()["state"] == "folded"
            answered = listed()["latest"]

        go(page, "/new")
        drawer = _drawer(page)
        row = drawer.locator("[data-hmz=aichan-conversation]")
        expect(row.locator("[data-hmz=aichan-latest]")).to_have_text(answered)
        row.locator(".aichan-pick").click()
        chat = drawer.locator("[data-hmz=aichan-chat]")
        log = chat.locator("[data-hmz=aichan-log]")
        # What was said before is drawn, and nothing says it is still being opened.
        expect(chat.locator(".said.you .body").first).to_have_text("hello there")
        expect(chat.locator(".said.text").first).to_be_visible()
        expect(chat).to_have_attribute("data-state", "waiting")
        # Hers alone is what the person said, not what she was told of herself ahead of it
        # (which the stand-in says back); and nothing names the model she thought with.
        expect(chat.locator(".aichan-scroll")).not_to_contain_text(
            re.compile(r"Opus|think ·")
        )
        expect(chat.locator("[data-hmz=aichan-opening]")).to_have_count(0)
        page.screenshot(path=str(tmp_path / "aichan-reopened.png"))
        # And what is said next carries her on.
        say = chat.locator("[data-hmz=aichan-say] textarea")
        say.fill("and again")
        say.press("Enter")
        expect(log.locator(".said.you .body").last).to_have_text(
            re.compile("and again$")
        )
        expect(log.locator(".said.text").last).to_contain_text("and again")
        expect(chat).to_have_attribute("data-state", "waiting")
        # Read again by a page that is another client to her host, she still takes a line.
        page.reload()
        drawer = page.locator("[data-hmz=aichan]")
        drawer.locator("[data-hmz=aichan-conversation] .aichan-pick").click()
        say = chat.locator("[data-hmz=aichan-say] textarea")
        say.fill("a third")
        say.press("Enter")
        expect(log.locator(".said.text").last).to_contain_text("a third")
        expect(chat).to_have_attribute("data-state", "waiting")
        # Her host gone while the conversation is open, the very next line carries her on.
        with browser.session() as asked:
            asked.call("hosts.stop", **host)
        expect(chat).to_have_attribute("data-state", "folded")
        say.fill("a fourth")
        say.press("Enter")
        expect(log.locator(".said.text").last).to_contain_text(
            "a fourth", timeout=60000
        )
        expect(chat).to_have_attribute("data-state", "waiting")
        expect(chat.locator("[data-hmz=aichan-say] [role=alert]")).to_have_count(0)


def test_a_conversation_that_cannot_be_opened_says_why(
    project: Path, engine: str
) -> None:
    """Refused by the daemon, the drawer says so in place of that it is being opened."""
    held = [_conversation(1, "Gone wrong", "hi")]
    wire = _wire(held)
    wire.faked["epic.attach"] = lambda _: {
        "error": {"code": 409, "message": "Ai-chan could not start: no link"}
    }
    with served() as site, opened(site, engine=engine, routed=wire.routes) as page:
        go(page, "/new/chat")
        drawer = _drawer(page)
        drawer.locator("[data-hmz=aichan-conversation] .aichan-pick").click()
        note = drawer.locator("[data-hmz=aichan-chat] [data-hmz=aichan-opening]")
        expect(note).to_have_text("Ai-chan could not start: no link")
