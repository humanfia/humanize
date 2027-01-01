"""`hmz-web`'s page as a desktop app is used: right-clicked, hovered, and filled in by picking.

A right click opens what can be done to the thing under it and never the browser's own menu,
save where there is text to read or write; what is cut short says itself in full on hover; and
a path or an agent is picked a step at a time rather than spelled. Each in Chromium and WebKit.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

import pytest
from playwright.sync_api import expect

from tests.e2e.web.doubles_browser import ENGINES, go, opened, settled
from tests.support.doubles_core import install
from tests.support.doubles_web import Browser, served

if TYPE_CHECKING:
    from pathlib import Path

    from playwright.sync_api import Locator, Page

pytestmark = [
    pytest.mark.parametrize("engine", ENGINES),
    pytest.mark.usefixtures("daemon"),
]


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, asking: None) -> Path:
    """The stand-in `claude` alone on PATH, a home of its own with folders in it, a project."""
    at = install(tmp_path, monkeypatch)
    home = tmp_path / "home"
    (home / "work" / "app").mkdir(parents=True)
    (home / ".ssh").mkdir()
    (home / ".ssh" / "id_ed25519").write_text("not a key\n")
    return at


def _menu(page: Page, target: Locator) -> Locator:
    """Right-clicks something, and answers the menu it opened."""
    target.click(button="right")
    menu = page.locator(".popover.context")
    expect(menu).to_be_visible()
    return menu


def _prevented(page: Page, selector: str) -> bool:
    """Whether a right click there is kept from opening the browser's own menu."""
    return bool(
        page.evaluate(
            """(selector) => {
                const at = document.querySelector(selector)
                const event = new MouseEvent('contextmenu', {bubbles: true, cancelable: true})
                at.dispatchEvent(event)
                document.querySelector('.popover.context')?.remove()
                return event.defaultPrevented
            }""",
            selector,
        )
    )


def _touch_point(target: Locator) -> dict[str, float]:
    """Where the middle of something is, as a pointer sees it, once it has settled."""
    box = settled(target)
    return {"x": box["x"] + box["width"] / 2, "y": box["y"] + box["height"] / 2}


def _touch(target: Locator, kind: str, point: dict[str, float], buttons: int) -> None:
    """Sends one pointer event of a finger's, at a point.

    To the target as it stands at that moment, as a finger's is: found and sent to in one step,
    since the list may be drawn anew at any time, and one found a step before may be gone.
    """
    target.dispatch_event(  # pyright: ignore[reportUnknownMemberType]
        kind,
        {
            "bubbles": True,
            "cancelable": True,
            "composed": True,
            "pointerType": "touch",
            "pointerId": 1,
            "isPrimary": True,
            "button": 0,
            "buttons": buttons,
            "clientX": point["x"],
            "clientY": point["y"],
        },
    )


def _long_press(page: Page, target: Locator, hold: int = 550) -> None:
    """Holds a finger on something, still, as a phone's long press is."""
    point = _touch_point(target)
    _touch(target, "pointerdown", point, 1)
    page.wait_for_timeout(hold)
    _touch(target, "pointerup", point, 0)


def _folder(page: Page, project: Path) -> Locator:
    """The workspace of the project, in the sidebar, which has a menu of its own."""
    folder = page.locator(
        f"[data-hmz=workspace][data-path='{project.resolve()}'] .side-folder"
    )
    expect(folder).to_be_visible()
    settled(folder)
    return folder


def test_a_long_press_opens_what_a_right_click_opens(
    project: Path, engine: str
) -> None:
    """A finger held on a thing opens its menu, as a phone's long press must."""
    with served() as site, opened(site, engine=engine, touch=True) as page:
        folder = _folder(page, project)
        _long_press(page, folder)
        menu = page.locator(".popover.context")
        expect(menu).to_be_visible()
        expect(menu.locator(".context-head")).to_have_text(str(project.resolve()))


def test_a_long_press_counts_though_the_page_was_busy(
    project: Path, engine: str
) -> None:
    """A finger held long enough opens the menu, though the page only hears so as it lifts."""
    with served() as site, opened(site, engine=engine, touch=True) as page:
        folder = _folder(page, project)
        point = _touch_point(folder)
        # In one task, so that no timer of the page is heard between the press and the lift, on
        # what stands at the point as it begins.
        page.evaluate(
            """(point) => {
                const el = document.elementFromPoint(point.x, point.y)
                const sends = (kind, buttons) => el.dispatchEvent(new PointerEvent(kind, {
                    bubbles: true, cancelable: true, composed: true, pointerType: 'touch',
                    pointerId: 1, isPrimary: true, button: 0, buttons,
                    clientX: point.x, clientY: point.y}))
                sends('pointerdown', 1)
                const began = performance.now()
                while (performance.now() - began < 550);
                sends('pointerup', 0)
            }""",
            point,
        )
        menu = page.locator(".popover.context")
        expect(menu).to_be_visible()
        expect(menu.locator(".context-head")).to_have_text(str(project.resolve()))


def test_a_long_press_that_moves_first_opens_nothing(
    project: Path, engine: str
) -> None:
    """A finger that slides first, as scrolling one does, leaves the menu closed."""
    with served() as site, opened(site, engine=engine, touch=True) as page:
        folder = _folder(page, project)
        point = _touch_point(folder)
        _touch(folder, "pointerdown", point, 1)
        page.wait_for_timeout(100)
        _touch(folder, "pointermove", {"x": point["x"] + 40, "y": point["y"]}, 1)
        page.wait_for_timeout(500)
        expect(page.locator(".popover.context")).to_have_count(0)
        _touch(folder, "pointerup", point, 0)


def test_a_long_press_that_scrolls_first_opens_nothing(
    project: Path, engine: str
) -> None:
    """A finger that scrolls first, as reading a list, leaves the menu closed."""
    with served() as site, opened(site, engine=engine, touch=True) as page:
        folder = _folder(page, project)
        point = _touch_point(folder)
        _touch(folder, "pointerdown", point, 1)
        page.wait_for_timeout(100)
        folder.evaluate("(el) => el.dispatchEvent(new Event('scroll'))")
        page.wait_for_timeout(500)
        expect(page.locator(".popover.context")).to_have_count(0)
        _touch(folder, "pointerup", point, 0)


def test_a_scroll_elsewhere_leaves_the_hold_its_menu(
    project: Path, engine: str
) -> None:
    """A list scrolling elsewhere, as the thread follows an answer, is not the finger's."""
    with served() as site, opened(site, engine=engine, touch=True) as page:
        folder = _folder(page, project)
        point = _touch_point(folder)
        _touch(folder, "pointerdown", point, 1)
        page.locator("[data-hmz=page]").evaluate(
            "(el) => el.dispatchEvent(new Event('scroll'))"
        )
        page.wait_for_timeout(550)
        expect(page.locator(".popover.context")).to_be_visible()
        _touch(folder, "pointerup", point, 0)


def test_a_scroll_elsewhere_after_the_menu_opens_keeps_its_lift_eaten(
    project: Path, engine: str
) -> None:
    """The swallow is the lift's to settle: a scroll elsewhere does not free the click."""
    with served() as site, opened(site, engine=engine, touch=True) as page:
        folder = _folder(page, project)
        point = _touch_point(folder)
        _touch(folder, "pointerdown", point, 1)
        page.wait_for_timeout(550)
        expect(page.locator(".popover.context")).to_be_visible()
        page.locator("[data-hmz=page]").evaluate(
            "(el) => el.dispatchEvent(new Event('scroll'))"
        )
        outcome = folder.evaluate(_LIFT, point)
        assert outcome == {"afterLift": True, "afterTap": False}


_COUNT_MENUS = """() => {
    window.__menus = new Set()
    new MutationObserver((records) => {
        for (const one of records)
            for (const node of one.addedNodes)
                if (node.nodeType === 1) {
                    const menu = node.matches('.popover.context')
                        ? node : node.querySelector('.popover.context')
                    if (menu) window.__menus.add(menu)
                }
    }).observe(document.body, {childList: true, subtree: true})
}"""

_FOCUS_AND_CONTEXTMENU = """(el, [x, y]) => {
    el.focus()
    el.dispatchEvent(new PointerEvent('contextmenu', {
        bubbles: true, cancelable: true, composed: true, pointerType: 'touch',
        pointerId: 1, isPrimary: true, button: 0, buttons: 0,
        clientX: x, clientY: y}))
}"""

_LIFT_CLICKS_ITEM = """(el, point) => {
    el.dispatchEvent(new PointerEvent('pointerup', {
        bubbles: true, cancelable: true, composed: true, pointerType: 'touch',
        pointerId: 1, isPrimary: true, button: 0, buttons: 0,
        clientX: point.x, clientY: point.y}))
    const item = [...document.querySelectorAll('.popover.context [role=menuitem]')]
        .find((one) => one.textContent.includes('Copy path'))
    item.click()
    return Boolean(document.querySelector('.popover.context'))
}"""

_TAP_ITEM = """() => {
    const item = [...document.querySelectorAll('.popover.context [role=menuitem]')]
        .find((one) => one.textContent.includes('Copy path'))
    const box = item.getBoundingClientRect()
    const at = {x: box.x + box.width / 2, y: box.y + box.height / 2}
    const send = (kind, buttons) => item.dispatchEvent(new PointerEvent(kind, {
        bubbles: true, cancelable: true, composed: true, pointerType: 'touch',
        pointerId: 2, isPrimary: true, button: 0, buttons,
        clientX: at.x, clientY: at.y}))
    send('pointerdown', 1)
    send('pointerup', 0)
    item.click()
    return Boolean(document.querySelector('.popover.context'))
}"""


def test_a_hold_keeps_its_menu_when_the_press_moves_focus_and_contextmenu(
    project: Path, engine: str
) -> None:
    """The focus a long press moves into the pressed control does not close the hold's menu."""
    with served() as site, opened(site, engine=engine, touch=True) as page:
        folder = _folder(page, project)
        control = folder.locator(".side-toggle")
        point = _touch_point(control)
        page.evaluate(_COUNT_MENUS)
        _touch(control, "pointerdown", point, 1)
        menu = page.locator(".popover.context")
        expect(menu).to_be_visible()
        # The browser's long press moves the focus to the pressed button, then raises contextmenu;
        # the menu keeps the focus, without a ring.
        control.evaluate(_FOCUS_AND_CONTEXTMENU, [point["x"], point["y"]])
        expect(menu).to_be_visible()
        first = menu.get_by_role("menuitem").first
        expect(first).to_be_focused()
        assert not first.evaluate("(el) => el.matches(':focus-visible')")
        # The lift's click is eaten; the menu stays, and the next tap chooses its item.
        assert control.evaluate(_LIFT_CLICKS_ITEM, point) is True
        expect(menu).to_be_visible()
        assert control.evaluate(_TAP_ITEM) is False
        expect(menu).to_have_count(0)
        assert page.evaluate("window.__menus.size") == 1


def test_arrow_down_and_enter_choose_new_epic_after_the_press_moves_focus(
    project: Path, engine: str
) -> None:
    """After the press moves the focus, the menu keeps the keys: ArrowDown then Enter chooses."""
    with served() as site, opened(site, engine=engine, touch=True) as page:
        folder = _folder(page, project)
        control = folder.locator(".side-toggle")
        point = _touch_point(control)
        _touch(control, "pointerdown", point, 1)
        menu = page.locator(".popover.context")
        expect(menu).to_be_visible()
        control.evaluate(_FOCUS_AND_CONTEXTMENU, [point["x"], point["y"]])
        expect(menu.get_by_role("menuitem").first).to_be_focused()
        # Lift, wait out the guard, and walk the menu with the keys.
        _touch(control, "pointerup", point, 0)
        page.wait_for_timeout(300)
        page.keyboard.press("ArrowDown")
        expect(menu.get_by_role("menuitem", name="New epic here")).to_be_focused()
        page.keyboard.press("Enter")
        page.wait_for_url(re.compile(r"#/new\?workspace="))
        expect(menu).to_have_count(0)


def test_enter_after_a_lift_that_made_no_click_chooses_the_item(
    project: Path, engine: str
) -> None:
    """A key pressed after a silent lift settles the guard: Enter chooses the focused item."""
    with served() as site, opened(site, engine=engine, touch=True) as page:
        folder = _folder(page, project)
        control = folder.locator(".side-toggle")
        point = _touch_point(control)
        _touch(control, "pointerdown", point, 1)
        menu = page.locator(".popover.context")
        expect(menu).to_be_visible()
        _touch(control, "pointerup", point, 0)
        page.keyboard.press("Enter")
        expect(menu).to_have_count(0)


def test_a_contextmenu_before_the_hold_timer_completes_the_hold(
    project: Path, engine: str
) -> None:
    """An early contextmenu opens the hold's menu once, and a lift right after keeps it."""
    with served() as site, opened(site, engine=engine, touch=True) as page:
        folder = _folder(page, project)
        control = folder.locator(".side-toggle")
        point = _touch_point(control)
        page.evaluate(_COUNT_MENUS)
        _touch(control, "pointerdown", point, 1)
        page.wait_for_timeout(150)
        control.evaluate(_FOCUS_AND_CONTEXTMENU, [point["x"], point["y"]])
        # Lifted right after, before the hold's timer would have fired.
        assert control.evaluate(_LIFT_CLICKS_ITEM, point) is True
        menu = page.locator(".popover.context")
        expect(menu).to_be_visible()
        page.wait_for_timeout(600)
        expect(menu).to_be_visible()
        assert control.evaluate(_TAP_ITEM) is False
        expect(menu).to_have_count(0)
        assert page.evaluate("window.__menus.size") == 1


def test_escape_still_closes_a_hold_menu(project: Path, engine: str) -> None:
    with served() as site, opened(site, engine=engine, touch=True) as page:
        folder = _folder(page, project)
        control = folder.locator(".side-toggle")
        point = _touch_point(control)
        _touch(control, "pointerdown", point, 1)
        menu = page.locator(".popover.context")
        expect(menu).to_be_visible()
        page.keyboard.press("Escape")
        expect(menu).to_have_count(0)
        _touch(control, "pointerup", point, 0)


def test_a_right_click_menu_closes_when_focus_moves_to_the_headings_button(
    project: Path, engine: str
) -> None:
    with served() as site, opened(site, engine=engine) as page:
        folder = _folder(page, project)
        folder.click(button="right")
        menu = page.locator(".popover.context")
        expect(menu).to_be_visible()
        folder.locator(".side-sort").focus()
        expect(menu).to_have_count(0)


def test_a_long_press_on_text_keeps_the_browsers_own_menu(
    project: Path, engine: str
) -> None:
    """A finger held on what is read leaves the browser to select and offer its menu."""
    with served() as site, opened(site, engine=engine, touch=True) as page:
        go(page, "/new?flow=chat")
        composer = page.locator("[data-hmz=composer-text]")
        _long_press(page, composer)
        expect(page.locator(".popover.context")).to_have_count(0)


_LIFT = """(el, point) => new Promise((done) => {
    el.dispatchEvent(new PointerEvent('pointerup', {
        bubbles: true, cancelable: true, composed: true, pointerType: 'touch',
        pointerId: 1, isPrimary: true, button: 0, buttons: 0,
        clientX: point.x, clientY: point.y}))
    const item = [...document.querySelectorAll('.popover.context [role=menuitem]')]
        .find((one) => one.textContent.includes('Copy path'))
    item.click()
    const afterLift = Boolean(document.querySelector('.popover.context'))
    setTimeout(() => {
        item.click()
        done({afterLift, afterTap: Boolean(document.querySelector('.popover.context'))})
    }, 300)
})"""


def test_the_lift_of_a_long_press_does_not_choose_an_item(
    project: Path, engine: str
) -> None:
    """The click a lifting finger makes is eaten; the tap after it is the user's own."""
    with served() as site, opened(site, engine=engine, touch=True) as page:
        folder = _folder(page, project)
        point = _touch_point(folder)
        _touch(folder, "pointerdown", point, 1)
        page.wait_for_timeout(550)
        expect(page.locator(".popover.context")).to_be_visible()
        outcome = folder.evaluate(_LIFT, point)
        assert outcome == {"afterLift": True, "afterTap": False}


def test_a_long_hold_still_eats_the_click_its_lift_makes(
    project: Path, engine: str
) -> None:
    """However long the finger stays, the click its lift makes does not choose an item."""
    with served() as site, opened(site, engine=engine, touch=True) as page:
        folder = _folder(page, project)
        point = _touch_point(folder)
        _touch(folder, "pointerdown", point, 1)
        page.wait_for_timeout(2500)
        expect(page.locator(".popover.context")).to_be_visible()
        outcome = folder.evaluate(_LIFT, point)
        assert outcome == {"afterLift": True, "afterTap": False}


_NO_LIFT_CLICK = """(el, point) => {
    el.dispatchEvent(new PointerEvent('pointerup', {
        bubbles: true, cancelable: true, composed: true, pointerType: 'touch',
        pointerId: 1, isPrimary: true, button: 0, buttons: 0,
        clientX: point.x, clientY: point.y}))
    const item = [...document.querySelectorAll('.popover.context [role=menuitem]')]
        .find((one) => one.textContent.includes('Copy path'))
    const box = item.getBoundingClientRect()
    const at = {x: box.x + box.width / 2, y: box.y + box.height / 2}
    const send = (kind, buttons) => item.dispatchEvent(new PointerEvent(kind, {
        bubbles: true, cancelable: true, composed: true, pointerType: 'touch',
        pointerId: 2, isPrimary: true, button: 0, buttons,
        clientX: at.x, clientY: at.y}))
    send('pointerdown', 1)
    send('pointerup', 0)
    item.click()
    return Boolean(document.querySelector('.popover.context'))
}"""


def test_a_tap_right_after_a_lift_that_made_no_click_chooses_the_item(
    project: Path, engine: str
) -> None:
    """A lift that makes no click leaves the next press its own click to choose with."""
    with served() as site, opened(site, engine=engine, touch=True) as page:
        folder = _folder(page, project)
        point = _touch_point(folder)
        _touch(folder, "pointerdown", point, 1)
        page.wait_for_timeout(550)
        expect(page.locator(".popover.context")).to_be_visible()
        still_open = folder.evaluate(_NO_LIFT_CLICK, point)
        assert still_open is False


def test_a_click_while_the_finger_rests_chooses_the_item(
    project: Path, engine: str
) -> None:
    """The swallow is for the lift's click; a click while the finger still rests is the user's."""
    with served() as site, opened(site, engine=engine, touch=True) as page:
        folder = _folder(page, project)
        point = _touch_point(folder)
        _touch(folder, "pointerdown", point, 1)
        menu = page.locator(".popover.context")
        expect(menu).to_be_visible()
        menu.get_by_role("menuitem", name="Collapse").evaluate("(el) => el.click()")
        expect(menu).to_have_count(0)
        _touch(folder, "pointerup", point, 0)


def test_a_menu_opened_by_the_keyboard_stands_by_its_thing_focused(
    project: Path, engine: str
) -> None:
    """The menu key opens the menu under the thing, its first item showing the focus ring."""
    if engine == "webkit":
        pytest.skip("WebKit raises no contextmenu for the menu key")
    with served() as site, opened(site, engine=engine) as page:
        folder = _folder(page, project)
        folder.locator(".side-toggle").focus()
        page.keyboard.press("ContextMenu")
        menu = page.locator(".popover.context")
        expect(menu).to_be_visible()
        first = menu.get_by_role("menuitem").first
        expect(first).to_be_focused()
        assert first.evaluate("(el) => el.matches(':focus-visible')")
        box = menu.bounding_box()
        at = folder.bounding_box()
        assert box is not None
        assert at is not None
        assert box["y"] >= at["y"] + at["height"] or box["y"] + box["height"] <= at["y"]


def test_a_long_pressed_menu_fits_a_320_pixel_phone(project: Path, engine: str) -> None:
    """A menu opened by a held finger is drawn whole within a 320-pixel window."""
    with served() as site, opened(site, engine=engine, touch=True) as page:
        go(page, "/new?flow=chat")
        page.set_viewport_size({"width": 320, "height": 568})
        page.locator(".bar-side").click()
        expect(page.locator(".app")).to_have_class(re.compile(r"\bside-open\b"))
        page.wait_for_timeout(250)
        folder = _folder(page, project)
        _long_press(page, folder)
        menu = page.locator(".popover.context")
        expect(menu).to_be_visible()
        _whole(page, menu)


def test_a_workdir_says_its_whole_path_on_hover_and_offers_it_on_a_right_click(
    project: Path, engine: str
) -> None:
    with served() as site, opened(site, engine=engine) as page:
        folder = page.locator(f"[data-hmz=workspace][data-path='{project.resolve()}']")
        folder.locator(".side-folder-name").hover()
        expect(page.locator(".tip")).to_have_text(str(project.resolve()))

        menu = _menu(page, folder.locator(".side-folder"))
        expect(menu.locator(".context-head")).to_have_text(str(project.resolve()))
        expect(menu.locator(".choice-label")).to_contain_text(
            [
                "New chat here",
                "New epic here",
                "Search here",
                "Copy path",
                "Collapse",
            ]
        )
        menu.get_by_role("menuitem", name="New epic here").click()
        expect(page.locator(".popover.context")).to_have_count(0)
        expect(page.locator("[data-hmz=start] [data-hmz=folder] b")).to_have_text(
            project.name
        )


def test_the_page_keeps_the_browsers_menu_to_what_is_there_to_read_or_write(
    project: Path, engine: str
) -> None:
    with served() as site, opened(site, engine=engine) as page:
        go(page, "/new?flow=chat")
        expect(page.locator("[data-hmz=composer-text]")).to_be_visible()
        assert _prevented(page, "[data-hmz=sidebar] .brand")
        assert _prevented(page, "[data-hmz=bar] h1")
        assert not _prevented(page, "[data-hmz=composer-text]")
        user_select = page.evaluate(
            "(() => { const said = getComputedStyle(document.querySelector('.side-nav a'));"
            " return said.webkitUserSelect || said.userSelect })()"
        )
        assert user_select == "none"


def test_a_folder_is_browsed_for_a_step_at_a_time(project: Path, engine: str) -> None:
    with served() as site, opened(site, engine=engine) as page:
        go(page, "/new?flow=chat")
        page.locator("[data-hmz=start] [data-hmz=folder]").click()
        page.get_by_role("menuitem", name="Open folder…").click()
        page.get_by_role("button", name="Browse for Folder").click()
        panel = page.get_by_role("dialog", name="Choose Folder")
        expect(panel.locator(".crumb").last).to_have_text("~")
        panel.locator(".path-entry", has_text="work").click()
        expect(panel.locator(".crumb").last).to_have_text("work")
        panel.locator(".path-entry", has_text="app").click()
        expect(panel.locator(".crumb").last).to_have_text("app")
        panel.locator("[data-hmz=path-choose]").click()
        expect(page.locator("[data-hmz=workspace-path]")).to_have_value("~/work/app")
        page.get_by_role("button", name="Open", exact=True).click()
        expect(page.locator("[data-hmz=start] [data-hmz=folder] b")).to_have_text("app")


def test_a_runtime_is_set_up_field_by_field(project: Path, engine: str) -> None:
    with served() as site, opened(site, engine=engine) as page:
        go(page, "/settings/runtimes")
        # Read whole -- what is saved and what the SSH config names -- before anything is typed.
        expect(
            page.locator("[data-hmz=discover-runtimes] #discover-driver")
        ).to_be_visible()
        page.locator("#runtime-driver").select_option("ssh")
        page.locator("#runtime-name").fill("box")
        page.locator("#runtime-host").fill("box.example")
        page.get_by_role("button", name="Browse for Identity file").click()
        panel = page.locator("[data-hmz=path-panel]")
        panel.get_by_label("Hidden").check()
        panel.locator(".path-entry", has_text=".ssh").click()
        expect(panel.locator(".crumb").last).to_have_text(".ssh")
        panel.locator(".path-entry", has_text="id_ed25519").click()
        expect(page.locator("#runtime-identity_file")).to_have_value(
            "~/.ssh/id_ed25519"
        )
        options = page.locator("#runtime-options").locator("xpath=..")
        options.get_by_role("button", name="Add").click()
        options.get_by_label("Name").fill("ServerAliveInterval")
        options.get_by_label("Value").fill("30")
        # Where a harness runs is the flow's to say, not the runtime's.
        expect(page.locator("#runtime-harness")).to_have_count(0)
        page.locator("[data-hmz=write-runtime] .row > .confirm > .btn.primary").click()
        listed = page.locator("[data-hmz=runtime]")
        refused = page.locator("[data-hmz=write-runtime] .error")
        expect(listed.or_(refused)).to_be_visible()
        assert not refused.count(), refused.inner_text()
        expect(listed).to_have_count(1)

        browser = Browser(site)
        browser.signs_in()
        with browser.session() as asked:
            (saved,) = asked.call("machines.list")["machines"]
        assert saved["config"]["identity_file"] == "~/.ssh/id_ed25519"
        assert saved["config"]["options"] == {"ServerAliveInterval": "30"}
        assert "harness" not in saved["config"]


def test_a_nous_is_picked_not_spelled(project: Path, engine: str) -> None:
    """Found, and picked by levels."""
    with served() as site, opened(site, engine=engine) as page:
        # What a backend runs is asked as a new chat offers it, and offered here once it said.
        expect(
            page.locator("[data-role=assistant] [data-hmz=pick-model]")
        ).to_have_attribute("data-value", "claude-haiku-4-5")
        go(page, "/settings/nous")
        listing = page.locator("[data-hmz=nous]")
        # Every concrete nous found is listed under its harness, though nothing is written of
        # any: the page never says that there is no nous, and none is made by hand.
        found = listing.locator("[data-hmz=nous-harness][data-cli=claude]")
        expect(found.locator("summary")).to_contain_text("Claude Code")
        rows = found.locator("[data-hmz=concrete-row]")
        expect(rows.first).to_be_visible()
        assert rows.count() > 1
        expect(listing.locator("[data-hmz=nous-scanned]")).to_have_text(
            re.compile(r"^\d+ concrete nous of \d+ harnesses\.$")
        )
        expect(listing.locator("[data-hmz=nous-no-virtual]")).to_contain_text(
            "None yet."
        )
        expect(listing.locator(".empty")).to_have_count(0)
        expect(page.locator("#nous-kind, [data-hmz=nous-spec]")).to_have_count(0)
        expect(page.locator("[data-hmz=write-nous] h2")).to_have_text(
            "New virtual nous"
        )

        # A wait is named shortly in its select, and explained beside it.
        policy = page.locator("[data-hmz=nous-policy]")
        said = policy.locator("option").all_inner_texts()
        assert said[:2] == ["No wait", "Constant"]
        assert not any("—" in one or ":" in one for one in said)
        about = page.locator("[data-hmz=policy-about]")
        expect(about).to_contain_text("for agents that fail at the same moment")
        policy.select_option("fibonacci")
        expect(about).to_have_text("The Fibonacci sequence: 1s, 1s, 2s, 3s, 5s.")

        # A scan asks the harnesses again, and says what there is once it has.
        scan = listing.locator("[data-hmz=nous-scan]")
        scan.click()
        expect(scan).to_have_text("Scan")
        expect(scan).to_be_enabled()
        expect(listing.locator("[data-hmz=nous-scan-failed]")).to_have_count(0)

        # What is written of a concrete nous is edited from its row; its `then` names a nous
        # picked a level at a time, on the first there is until another is.
        opus = rows.and_(page.locator("[data-name='claude/claude-opus-4-1']"))
        opus.get_by_role("button", name="Edit").click()
        then = page.locator("[data-hmz=nous-then]")
        then.locator("[data-hmz=graph-add-use]").click()
        chip = then.locator("[data-hmz=graph-nous] [data-hmz=pick-model]")
        chip.click()
        menu = then.locator("[role=menu]")
        # A row a level, each saying what is picked at it: one account alone is no level.
        expect(menu.locator(".choice.step .choice-label")).to_have_text(
            ["Harness", "Model", "Effort"]
        )
        menu.locator("[data-hmz=step-model]").click()
        expect(menu.locator("[data-hmz=step-back]")).to_have_text("Model")
        menu.locator(".nous-list [data-value=claude-haiku-4-5]").click()
        expect(menu).to_have_count(0)
        expect(chip).to_have_attribute("data-agent", "claude/claude-haiku-4-5")
        page.get_by_role("button", name="Save").click()
        expect(opus.get_by_role("button", name="Reset")).to_be_visible()

        # A virtual nous is made by its name, and is then offered first wherever one is picked.
        listing.locator("[data-hmz=nous-add]").click()
        expect(page.locator("#nous-name")).to_be_focused()
        page.locator("#nous-name").fill("careful")
        graph = page.locator("[data-hmz=nous-graph]")
        graph.locator("[data-hmz=graph-add-use]").click()
        page.get_by_role("button", name="Save").click()
        expect(listing.locator("[data-hmz=nous-row]")).to_have_count(1)
        expect(listing.locator("[data-hmz=nous-row]")).to_have_attribute(
            "data-name", "careful"
        )
        go(page, "/new/chat")
        picker = page.locator("[data-role=assistant] [data-hmz=pick-model]")
        picker.click()
        virtual = page.locator("[role=menu] [data-hmz=pick-virtual]")
        expect(virtual).to_have_text(["careful"])
        virtual.click()
        expect(picker).to_have_text("careful")
        page.keyboard.press("Escape")

        # Ai-chan's is no setting: it is picked on the chip of her box (test_web_aichan.py).
        go(page, "/settings/general")
        expect(page.locator("[data-hmz=harness-sessions]")).to_be_visible()
        expect(page.locator("[data-hmz=ai-chan-setting]")).to_have_count(0)

        browser = Browser(site)
        browser.signs_in()
        with browser.session() as asked:
            nous, careful = asked.call("nous.list")["nous"]
        assert nous["name"] == "claude/claude-opus-4-1"
        assert [one["use"] for one in nous["then"]["nodes"]] == [
            "claude/claude-haiku-4-5"
        ]
        assert (careful["name"], careful["virtual"]) == ("careful", True)
        assert [one["use"] for one in careful["graph"]["nodes"]] == [
            "claude/claude-haiku-4-5"
        ]


def test_settings_fit_a_phone(project: Path, engine: str) -> None:
    with served() as site, opened(site, engine=engine, width=390, height=844) as page:
        for one in ("general", "runtimes", "usage"):
            go(page, f"/settings/{one}")
            expect(page.locator(f"[data-hmz=settings-{one}]")).to_be_visible()
            wide = page.evaluate("document.querySelector('.dialog').scrollWidth")
            assert wide <= 390, f"{one} is {wide} wide"
            assert re.match(r"\d", str(wide))
        # And so do a folder's own settings, which fill the window as Settings does.
        for one in ("setup", "usage", "archived"):
            go(page, f"/workspace/{one}?workspace={project}")
            expect(page.locator(f"[data-hmz=workspace-{one}]")).to_be_visible()
            wide = page.evaluate("document.querySelector('.dialog').scrollWidth")
            assert wide <= 390, f"{one} is {wide} wide"
            box = page.locator("[data-hmz=workspace-of]").bounding_box()
            assert box
            assert box["x"] >= 0
            assert box["x"] + box["width"] <= 390


def _whole(page: Page, popup: Locator) -> None:
    """Asserts a popup is drawn whole within the window: no edge of it past the window's."""
    box = popup.bounding_box()
    assert box is not None
    size = page.viewport_size
    assert size is not None
    assert box["x"] >= 0, box
    assert box["y"] >= 0, box
    assert box["x"] + box["width"] <= size["width"], (box, size)
    assert box["y"] + box["height"] <= size["height"], (box, size)


def test_every_popup_opens_whole_within_the_window(project: Path, engine: str) -> None:
    """A menu opens on the side of its button there is room on, however far down a list it is."""
    with served() as site, opened(site, engine=engine, width=900, height=420) as page:
        # The daemon picker, at the foot of the window: over its button, as wide as it.
        page.locator("[data-hmz=daemon-bar]").click()
        _whole(page, page.get_by_role("menu", name="Daemon"))
        page.keyboard.press("Escape")

        # A path browsed for from the folder a new epic opens, in a window too short for it.
        go(page, "/new?flow=chat")
        page.locator("[data-hmz=start] [data-hmz=folder]").click()
        _whole(page, page.get_by_role("menu", name="Folder"))
        page.get_by_role("menuitem", name="Open folder…").click()
        _whole(page, page.locator(".workdir-open:not(.env-dir-open)"))
        page.get_by_role("button", name="Browse for Folder").click()
        panel = page.get_by_role("dialog", name="Choose Folder")
        expect(panel.locator(".crumb").last).to_have_text("~")
        _whole(page, panel)

        # What a right click opens, at the window's foot.
        go(page, "/settings/themes")
        row = page.locator("[data-hmz=theme]").last
        row.scroll_into_view_if_needed()
        row.click(button="right", position={"x": 300, "y": 20})
        _whole(page, page.locator(".popover.context"))


def _popups(page: Page) -> list[str]:
    """What is open over the page: every popup drawn, by its label or its class."""
    return page.evaluate(
        """() => [...document.querySelectorAll('.popover, [role=menu], [role=tooltip]')]
            .filter((one) => one.getClientRects().length)
            .filter((one) => getComputedStyle(one).visibility !== 'hidden')
            .map((one) => one.getAttribute('aria-label') || one.className)"""
    )


def _flat(page: Page) -> bool:
    """Whether nothing open over the page casts a shadow: a popup is edged by a hairline."""
    return page.evaluate(
        """() => [...document.querySelectorAll('.popover, [role=menu], .dialog, .toast')]
            .filter((one) => one.getClientRects().length)
            .every((one) => getComputedStyle(one).boxShadow === 'none')"""
    )


def test_one_popup_is_open_at_a_time_and_goes_with_what_it_was_opened_on(
    project: Path, engine: str
) -> None:
    """Opening one popup closes the others; a press outside, Escape or leaving closes it."""
    with served() as site, opened(site, engine=engine, width=1296, height=792) as page:
        # A new epic keeps the folder and the flow a picker each.
        go(page, "/new")
        folders = page.locator("[data-hmz=start] [data-hmz=folder]")
        where = page.locator("[data-hmz=start] [data-hmz=flow]")
        folders.click()
        expect(page.get_by_role("menu", name="Folder")).to_be_visible()
        assert _popups(page) == ["Folder"]
        assert _flat(page)

        # A press on another's button is not swallowed: one click closes this and opens that.
        where.click()
        expect(page.get_by_role("menu", name="Folder")).to_have_count(0)
        expect(where).to_have_attribute("aria-expanded", "true")
        expect(folders).to_have_attribute("aria-expanded", "false")
        assert len(_popups(page)) == 1
        # Its own button pressed again closes it.
        where.click()
        expect(where).to_have_attribute("aria-expanded", "false")
        assert _popups(page) == []

        # The form a folder is opened by, and the panel it is browsed for in, are one chain:
        # Escape closes the topmost alone, and a menu opened elsewhere closes the whole of it.
        folders.click()
        page.get_by_role("menuitem", name="Open folder…").click()
        form = page.locator(".workdir-open:not(.env-dir-open)")
        expect(form).to_be_visible()
        expect(page.get_by_role("menu", name="Folder")).to_have_count(0)
        page.get_by_role("button", name="Browse for Folder").click()
        panel = page.get_by_role("dialog", name="Choose Folder")
        expect(panel).to_be_visible()
        assert _flat(page)
        page.keyboard.press("Escape")
        expect(panel).to_be_hidden()
        expect(form).to_be_visible()
        where.click()
        expect(form).to_be_hidden()
        expect(where).to_have_attribute("aria-expanded", "true")
        assert len(_popups(page)) == 1
        page.keyboard.press("Escape")
        assert _popups(page) == []

        # A press on nothing closes it, and so does going elsewhere: nothing is left over
        # the dialog the page goes to.
        folders.click()
        page.get_by_role("menuitem", name="Open folder…").click()
        expect(form).to_be_visible()
        page.mouse.click(1000, 600)
        expect(form).to_be_hidden()
        folders.click()
        page.get_by_role("menuitem", name="Open folder…").click()
        expect(form).to_be_visible()
        page.get_by_role("button", name="Browse for Folder").click()
        expect(panel).to_be_visible()
        go(page, "/settings/themes")
        expect(page.locator("[data-hmz=theme]").first).to_be_visible()
        assert _popups(page) == []
        assert _flat(page)
