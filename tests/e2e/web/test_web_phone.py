"""Phone viewport usability: 320-430px widths, touch rooms, visualViewport keyboard and landscape.

Verifies phone viewport layouts across both Chromium and WebKit at 320, 375, 390 and 430 CSS
pixels with touch enabled, plus short landscape phone viewports: no horizontal scrolling across
sidebar, lists, epic, chat/session, settings and dialogs; expanded `::after` touch hit areas
without enlarging compact controls; full-width dialogs on narrow portrait and landscape screens;
`viewport-fit=cover`; pinch zoom staying distinct from an open keyboard; and the composer staying
visible above an on-screen keyboard when `visualViewport` shrinks or offsets.
"""

from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING, Any

import pytest
from playwright.sync_api import expect

from tests.e2e.web.doubles_browser import ENGINES, Wire, go, opened
from tests.support.doubles_core import install
from tests.support.doubles_web import served

if TYPE_CHECKING:
    from pathlib import Path

    from playwright.sync_api import Page

pytestmark = [
    pytest.mark.parametrize("engine", ENGINES),
    pytest.mark.usefixtures("daemon"),
]


@pytest.fixture(autouse=True)
def _reaches_github() -> None:
    """Phone layout tests serve mocked flows on the wire, and fetch none."""


#: Phone portrait viewports (width, height) covering small to large phones.
_PHONE_VIEWPORTS = (
    (320, 568),
    (375, 667),
    (390, 844),
    (430, 932),
)

#: Short landscape phone viewports, including one wider than 860px.
_LANDSCAPE_VIEWPORTS = (
    (667, 375),
    (932, 430),
)

_CHAT_ID = "20261201T090000.000Z-c4a7e0"
_EPIC_NAME = "20261201T090000.000Z-f10e00"


def _wired(
    workspace: Path, *, archived_chat: str = "20261201T080000.000Z-a1b2c3"
) -> Wire:
    """Fakes a realistic chat, epic, session trace and archived chat on `/rpc`."""
    ws = str(workspace)
    now = "2026-12-01T09:00:00.000Z"
    chat_row: dict[str, Any] = {
        "id": _CHAT_ID,
        "title": "A very long chat title to verify narrow phone layout without horizontal scroll",
        "workspace": ws,
        "workdir": ws,
        "agent": "claude/claude-haiku-4-5",
        "model": "claude-haiku-4-5",
        "began": now,
        "updated": now,
        "state": "resting",
        "slot": "",
        "asking": [],
        "permission": "workspace-write",
        "archived": False,
        "spent": None,
    }
    archived_row: dict[str, Any] = {
        **chat_row,
        "id": archived_chat,
        "title": "An archived phone conversation with a long title",
        "archived": True,
    }
    chat_detail: dict[str, Any] = {
        **chat_row,
        "at": "/nowhere/chat",
        "task": chat_row["title"],
        "prefer": "",
        "forked": "",
        "agents": [
            {
                "name": "Ada",
                "role": "assistant",
                "runs": "claude/claude-haiku-4-5",
                "backend": "claude",
                "model": "claude-haiku-4-5",
                "effort": "",
                "provider": "",
            }
        ],
        "sessions": [
            {
                "key": "Ada/1",
                "agent": "Ada",
                "role": "assistant",
                "runs": "claude/claude-haiku-4-5",
                "turns": 1,
                "env": "workspace",
                "kind": "local",
                "target": ws,
            }
        ],
        "earlier": 0,
        "backup": [],
        "backed": {},
    }
    epic_detail: dict[str, Any] = {
        "name": _EPIC_NAME,
        "workspace": ws,
        "slot": "",
        "kind": "flow",
        "flow": "github.com/humanfia/basic-flows/ralph_loop",
        "ref": "github.com/humanfia/basic-flows/ralph_loop:main",
        "task": "Verify phone layouts across sidebar, lists, epic, chat, settings and dialogs",
        "began": now,
        "ended": "2026-12-01T09:10:00.000Z",
        "how": "done",
        "held": False,
        "agents": [
            {"name": "Ada", "role": "coder", "runs": "claude/claude-haiku-4-5"},
            {"name": "Bob", "role": "reviewer", "runs": "claude/claude-haiku-4-5"},
        ],
        "sessions": [
            {
                "key": "Ada/1",
                "agent": "Ada",
                "role": "coder",
                "runs": "claude/claude-haiku-4-5",
                "turns": 1,
            }
        ],
        "resumable": True,
        "spent": {
            "cost": 0.12,
            "output_tokens": 1200,
            "seconds": 600,
            "money": "$0.12",
            "tokens": "1,200",
            "worked": "10m",
        },
        "asking": [],
        "backup": [],
        "backed": {},
        "at": "/nowhere/epic",
        "envs": [],
        "used": [],
        "params": {},
        "budget": {"cost": 5.0, "duration": 600, "output_tokens": 100000},
        "picked_up": "",
        "picks_up": True,
        "foreign": "",
        "calls": [],
    }
    trace_events = [
        {
            "type": "turn_begins",
            "agent": "Ada",
            "session": "Ada/1",
            "turn": 1,
            "prompt": "Check phone layout at 320px width",
        },
        {
            "type": "text",
            "agent": "Ada",
            "session": "Ada/1",
            "text": (
                "Checked all views with "
                "long_unbreakable_identifier_name_for_narrow_phone_viewports_320px."
            ),
        },
        {
            "type": "turn_ends",
            "agent": "Ada",
            "session": "Ada/1",
            "turn": 1,
            "duration": 3.4,
        },
    ]
    trace_lines = "\n".join(json.dumps(event) for event in trace_events)

    def chat_list(params: Any) -> dict[str, Any]:
        archived = bool(params.get("archived"))
        rows = [archived_row] if archived else [chat_row]
        return {"result": {"chats": rows, "total": len(rows), "offset": 0, "limit": 60}}

    return Wire(
        faked={
            "chat.list": chat_list,
            "chat.get": lambda _: {"result": chat_detail},
            "chat.log": lambda _: {
                "result": {"text": trace_lines, "at": len(trace_lines)}
            },
            "runs.list": lambda _: {
                "result": {
                    "runs": [epic_detail],
                    "total": 1,
                    "offset": 0,
                    "limit": 60,
                    "counts": {"done": 1},
                    "flows": ["github.com/humanfia/basic-flows/ralph_loop"],
                }
            },
            "runs.get": lambda _: {"result": epic_detail},
            "runs.log": lambda _: {
                "result": {"text": trace_lines, "at": len(trace_lines)}
            },
            "hosts.running": lambda _: {"result": {"running": []}},
            "workspaces.list": lambda _: {"result": {"workspaces": [{"path": ws}]}},
        }
    )


def _assert_no_horizontal_overflow(page: Page, width: int, label: str) -> None:
    """Asserts neither the document nor any open dialog overflows horizontally."""
    metrics: dict[str, int] = page.evaluate(
        """() => {
          const dialog = document.querySelector('.dialog')
          const sidebar = document.querySelector('[data-hmz=sidebar]')
          return {
            docSW: document.documentElement.scrollWidth,
            bodySW: document.body.scrollWidth,
            dialogSW: dialog ? dialog.scrollWidth : 0,
            dialogCW: dialog ? dialog.clientWidth : 0,
            sideSW: sidebar ? sidebar.scrollWidth : 0,
            sideCW: sidebar ? sidebar.clientWidth : 0,
          }
        }"""
    )
    assert metrics["docSW"] <= width, f"{label} at {width}px: docSW={metrics['docSW']}"
    assert metrics["bodySW"] <= width, (
        f"{label} at {width}px: bodySW={metrics['bodySW']}"
    )
    if metrics["dialogCW"] > 0:
        assert metrics["dialogSW"] <= metrics["dialogCW"] + 1, (
            f"{label} at {width}px: dialogSW={metrics['dialogSW']} > {metrics['dialogCW']}"
        )
    if metrics["sideCW"] > 0:
        assert metrics["sideSW"] <= metrics["sideCW"] + 1, (
            f"{label} at {width}px: sideSW={metrics['sideSW']} > {metrics['sideCW']}"
        )


def _assert_touch_rooms(page: Page, selectors: tuple[str, ...], label: str) -> None:
    """Asserts coarse-pointer controls expand their ::after hit room to at least 40px tall."""
    small: list[str] = page.evaluate(
        """(selectors) => {
          const bad = []
          const vw = window.innerWidth
          const vh = window.innerHeight
          for (const sel of selectors) {
            for (const el of document.querySelectorAll(sel)) {
              const st = getComputedStyle(el)
              if (
                st.display === 'none' ||
                st.visibility === 'hidden' ||
                el.closest('[hidden], [inert]')
              ) continue
              const r = el.getBoundingClientRect()
              if (r.width === 0 || r.height === 0) continue
              if (r.right <= 0 || r.left >= vw || r.bottom <= 0 || r.top >= vh) continue
              let h = r.height
              const after = getComputedStyle(el, '::after')
              if (after.content && after.content !== 'none' && after.position === 'absolute') {
                const ah = parseFloat(after.height)
                if (!Number.isNaN(ah)) h = Math.max(h, ah)
              }
              if (h < 39.5) {
                bad.push(`${sel} (h=${Math.round(h)})`)
              }
            }
          }
          return bad
        }""",
        list(selectors),
    )
    assert not small, f"{label} has touch hit rooms < 40px tall: {small}"


@pytest.mark.parametrize(("width", "height"), _PHONE_VIEWPORTS)
def test_all_six_views_fit_phone_widths_without_horizontal_scroll(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    engine: str,
    width: int,
    height: int,
) -> None:
    """All six views fit 320-430px without horizontal scroll and keep expanded touch hit rooms."""
    install(tmp_path, monkeypatch)
    (tmp_path / "home").mkdir(exist_ok=True)
    workspace = tmp_path / "very-long-workspace-folder-name-for-mobile"
    workspace.mkdir()
    wire = _wired(workspace)

    with (
        served() as site,
        opened(
            site,
            engine=engine,
            width=width,
            height=height,
            touch=True,
            routed=wire.routes,
        ) as page,
    ):
        # Meta viewport declares viewport-fit=cover.
        viewport_meta = page.locator("meta[name=viewport]").get_attribute("content")
        assert viewport_meta is not None
        assert "viewport-fit=cover" in viewport_meta

        # 1. Sidebar drawer (opened by tap, expanded icon-btn touch rooms, no horizontal scroll).
        page.locator("[data-hmz=bar] .bar-side").tap()
        expect(page.locator("[data-hmz=app]")).to_have_class(re.compile("side-open"))
        _assert_no_horizontal_overflow(page, width, "sidebar")
        _assert_touch_rooms(
            page,
            ("[data-hmz=sidebar] .side-top .icon-btn",),
            f"sidebar {width}px",
        )
        page.keyboard.press("Escape")
        expect(page.locator("[data-hmz=app]")).not_to_have_class(
            re.compile("side-open")
        )

        # 2. Lists (Flows view and Search results).
        go(page, "/flows")
        _assert_no_horizontal_overflow(page, width, "flows")
        _assert_touch_rooms(
            page,
            ("[data-hmz=bar] .icon-btn",),
            f"flows {width}px",
        )

        # 3. Epic (new epic, epic graph + list shape + inspector sheet).
        go(page, "/new")
        _assert_no_horizontal_overflow(page, width, "new-epic")
        go(page, f"/epics/{_EPIC_NAME}")
        expect(page.locator("[data-hmz=bar]")).to_be_visible()
        _assert_no_horizontal_overflow(page, width, "epic-graph")
        list_btn = page.locator("[data-hmz=epic-views] [data-hmz=view-list]")
        if list_btn.count():
            list_btn.tap()
            _assert_no_horizontal_overflow(page, width, "epic-list")
        panel_toggle = page.locator("[data-hmz=bar] .panel-toggle")
        if panel_toggle.count():
            panel_toggle.tap()
            expect(page.locator("[data-hmz=inspector]")).to_be_visible()
            _assert_no_horizontal_overflow(page, width, "epic-panel")
            page.keyboard.press("Escape")

        # 4. Chat & Session (new chat, chat view + bar + details + Ai-chan, session transcript).
        go(page, "/new/chat")
        expect(page.locator("[data-hmz=composer-text]")).to_be_visible()
        _assert_no_horizontal_overflow(page, width, "new-chat")
        _assert_touch_rooms(
            page,
            (
                "[data-hmz=bar] .icon-btn",
                "[data-hmz=composer-add]",
                ".composer .send",
                "[data-hmz=composer-under] .chip-btn",
            ),
            f"new-chat {width}px",
        )

        go(page, f"/chats/{_CHAT_ID}")
        expect(page.locator("[data-hmz=chat-title]")).to_be_visible()
        _assert_no_horizontal_overflow(page, width, "chat")
        _assert_touch_rooms(
            page,
            (
                "[data-hmz=bar] .icon-btn",
                ".composer .send",
            ),
            f"chat {width}px",
        )
        page.locator("[data-hmz=bar] [data-hmz=pane-details]").tap()
        expect(page.locator("[data-hmz=inspector]")).to_be_visible()
        _assert_no_horizontal_overflow(page, width, "chat-details")
        page.keyboard.press("Escape")

        go(page, f"/epics/{_EPIC_NAME}/sessions/Ada/1")
        _assert_no_horizontal_overflow(page, width, "session")

        # 5. Settings (app + daemon + workspace settings with a long folder name).
        for settings_page in (
            "general",
            "themes",
            "language",
            "accounts",
            "nous",
            "runtimes",
            "backup",
            "usage",
            "daemons",
            "notifications",
        ):
            go(page, f"/settings/{settings_page}")
            expect(page.locator(f"[data-hmz=settings-{settings_page}]")).to_be_visible()
            _assert_no_horizontal_overflow(page, width, f"settings-{settings_page}")
            _assert_touch_rooms(
                page,
                (".settings-head > .icon-btn",),
                f"settings-{settings_page} {width}px",
            )

        for ws_page in ("setup", "usage", "archived"):
            go(page, f"/workspace/{ws_page}?workspace={workspace}")
            expect(page.locator(f"[data-hmz=workspace-{ws_page}]")).to_be_visible()
            _assert_no_horizontal_overflow(page, width, f"workspace-{ws_page}")

        # 6. Dialogs (Search + filters, Download, Delete chat) span full width.
        for label, route in (
            ("search", "/search"),
            ("download", "/download"),
            ("delete", f"/delete/{_CHAT_ID}"),
        ):
            go(page, route)
            dialog = page.locator(".dialog")
            expect(dialog).to_be_visible()
            _assert_no_horizontal_overflow(page, width, f"dialog-{label}")
            box = dialog.bounding_box()
            assert box is not None
            assert round(box["width"]) == width, (
                f"dialog-{label} width={box['width']} != {width}"
            )
            if label == "search":
                page.locator(".search-filtering").tap()
                _assert_no_horizontal_overflow(page, width, "dialog-search-filters")


def test_soft_keyboard_raises_composer_and_send_button_via_visual_viewport(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, engine: str
) -> None:
    """Soft keyboard shrinking visualViewport keeps composer and send button visible."""
    install(tmp_path, monkeypatch)
    (tmp_path / "home").mkdir(exist_ok=True)
    wire = _wired(tmp_path)

    with (
        served() as site,
        opened(
            site,
            engine=engine,
            width=390,
            height=844,
            touch=True,
            routed=wire.routes,
        ) as page,
    ):
        go(page, "/new/chat")
        textarea = page.locator("[data-hmz=composer-text]")
        send = page.locator(".composer .send")
        expect(textarea).to_be_visible()
        expect(send).to_be_visible()

        # Touch input focuses the composer and enters text.
        expect(page.locator(".composer-under .model-pick button")).to_be_visible()
        textarea.tap()
        textarea.fill("Hello from mobile keyboard")
        expect(textarea).to_have_value("Hello from mobile keyboard")

        before_send = send.bounding_box()
        assert before_send is not None

        # Emulate a soft keyboard shrinking visualViewport from 844px to 500px (offsetTop=20).
        page.evaluate(
            """() => {
              const target = new EventTarget()
              let height = 500
              let offsetTop = 20
              let scale = 1
              const mock = {
                get width() { return window.innerWidth / scale },
                get height() { return height },
                get offsetTop() { return offsetTop },
                get offsetLeft() { return 0 },
                get scale() { return scale },
                addEventListener: target.addEventListener.bind(target),
                removeEventListener: target.removeEventListener.bind(target),
                dispatchEvent: target.dispatchEvent.bind(target),
                _set(h, top, sc = 1) {
                  height = h
                  offsetTop = top
                  scale = sc
                  target.dispatchEvent(new Event('resize'))
                },
              }
              Object.defineProperty(window, 'visualViewport', { configurable: true, value: mock })
              window.__mockVV = mock
              window.dispatchEvent(new Event('resize'))
            }"""
        )

        # Root reflects keyboard state and bottom inset.
        expect(page.locator("html")).to_have_attribute("data-keyboard", "open")
        vv_bottom = page.evaluate(
            "getComputedStyle(document.documentElement).getPropertyValue('--vv-bottom').trim()"
        )
        assert vv_bottom == "324px"

        text_box = textarea.bounding_box()
        send_box = send.bounding_box()
        assert text_box is not None
        assert send_box is not None

        # Composer moved up and both textarea and Send stay inside [offsetTop, offsetTop + height].
        assert send_box["y"] < before_send["y"] - 200
        assert text_box["y"] >= 20
        assert text_box["y"] + text_box["height"] <= 520
        assert send_box["y"] >= 20
        assert send_box["y"] + send_box["height"] <= 520

        # Composer textarea stays >= 16px on coarse pointers so iOS does not auto-zoom on focus.
        ta_font = page.evaluate(
            "parseFloat(getComputedStyle(document.querySelector('.composer textarea')).fontSize)"
        )
        assert ta_font >= 16, f"composer textarea font-size={ta_font}px < 16px"

        # Switching colour scheme while the soft keyboard is open keeps --vv-* insets intact.
        page.emulate_media(color_scheme="dark")
        expect(page.locator("html")).to_have_attribute("data-theme", "dark")
        vv_after_theme = page.evaluate(
            "getComputedStyle(document.documentElement).getPropertyValue('--vv-bottom').trim()"
        )
        assert vv_after_theme == "324px"
        send_after_theme = send.bounding_box()
        assert send_after_theme is not None
        assert send_after_theme["y"] + send_after_theme["height"] <= 520
        page.emulate_media(color_scheme="light")

        # Closing the soft keyboard restores layout cleanly.
        page.evaluate(
            "() => { window.__mockVV._set(844, 0, 1); window.dispatchEvent(new Event('resize')) }"
        )
        expect(page.locator("html")).not_to_have_attribute("data-keyboard", "open")
        restored_send = send.bounding_box()
        assert restored_send is not None
        assert abs(restored_send["y"] - before_send["y"]) <= 2

        # Pinch zoom (2x) shrinks visualViewport.height without triggering keyboard mode or
        # hiding composer chips.
        page.evaluate(
            "() => { window.__mockVV._set(422, 0, 2); window.dispatchEvent(new Event('resize')) }"
        )
        expect(page.locator("html")).not_to_have_attribute("data-keyboard", "open")
        vv_zoomed = page.evaluate(
            "getComputedStyle(document.documentElement).getPropertyValue('--vv-bottom').trim()"
        )
        assert vv_zoomed in ("", "0px")
        expect(page.locator(".composer-under .model-pick button")).to_be_visible()
        page.evaluate(
            "() => { window.__mockVV._set(844, 0, 1); window.dispatchEvent(new Event('resize')) }"
        )

        # Short landscape keyboard (837x325 -> vv 160) on /new/chat keeps composer wholly visible.
        page.set_viewport_size({"width": 837, "height": 325})
        page.evaluate(
            "() => { window.__mockVV._set(160, 0); window.dispatchEvent(new Event('resize')) }"
        )
        desk_ta_box = textarea.bounding_box()
        desk_send_box = send.bounding_box()
        assert desk_ta_box is not None
        assert desk_send_box is not None
        assert desk_ta_box["y"] >= 0
        assert desk_ta_box["y"] + desk_ta_box["height"] <= 160
        assert desk_send_box["y"] + desk_send_box["height"] <= 160

        # In an active chat session, closed chips fit cleanly at 320x568 and short visualViewport
        # (compact phone or landscape keyboard) yields .epic-main so the composer stays visible.
        page.set_viewport_size({"width": 320, "height": 568})
        page.evaluate(
            "() => { window.__mockVV._set(568, 0); window.dispatchEvent(new Event('resize')) }"
        )
        go(page, f"/chats/{_CHAT_ID}")
        chat_textarea = page.locator(".composer textarea")
        chat_send = page.locator(".composer .send")
        expect(chat_textarea).to_be_visible()
        closed_composer = page.locator(".composer").bounding_box()
        assert closed_composer is not None
        assert closed_composer["y"] + closed_composer["height"] <= 568

        page.evaluate(
            "() => { window.__mockVV._set(280, 0); window.dispatchEvent(new Event('resize')) }"
        )
        expect(page.locator("html")).to_have_attribute("data-keyboard", "open")
        chat_ta_box = chat_textarea.bounding_box()
        chat_send_box = chat_send.bounding_box()
        assert chat_ta_box is not None
        assert chat_send_box is not None
        assert chat_ta_box["y"] >= 0
        assert chat_ta_box["y"] + chat_ta_box["height"] <= 280
        assert chat_send_box["y"] + chat_send_box["height"] <= 280

        # A context menu opened by a pointer near the keyboard edge stays inside visualViewport.
        page.evaluate(
            """() => {
              const title = document.querySelector('[data-hmz=chat-title]')
              title.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true }))
              title.dispatchEvent(
                new MouseEvent('contextmenu', {
                  bubbles: true,
                  cancelable: true,
                  clientX: 120,
                  clientY: 260,
                })
              )
            }"""
        )
        ctx_menu = page.locator(".popover.context")
        expect(ctx_menu).to_be_visible()
        ctx_box = ctx_menu.bounding_box()
        assert ctx_box is not None
        assert ctx_box["y"] >= 0
        assert ctx_box["y"] + ctx_box["height"] <= 280
        page.keyboard.press("Escape")
        expect(ctx_menu).to_have_count(0)

        page.set_viewport_size({"width": 667, "height": 375})
        page.evaluate(
            "() => { window.__mockVV._set(180, 0); window.dispatchEvent(new Event('resize')) }"
        )
        land_ta_box = chat_textarea.bounding_box()
        land_send_box = chat_send.bounding_box()
        assert land_ta_box is not None
        assert land_send_box is not None
        assert land_ta_box["y"] >= 0
        assert land_ta_box["y"] + land_ta_box["height"] <= 180
        assert land_send_box["y"] + land_send_box["height"] <= 180

        # Ai-chan drawer stays unclipped in landscape (667x375) and under direct layout-viewport
        # shrink (Android resizes-content at 667x180 without visualViewport inset).
        page.evaluate(
            "() => { window.__mockVV._set(375, 0); window.dispatchEvent(new Event('resize')) }"
        )
        page.locator("[data-hmz=bar] .aichan-btn").click()
        expect(page.locator(".inspector.aichan")).to_be_visible()
        aichan_ta = page.locator(".inspector.aichan .composer textarea")
        if aichan_ta.count() == 0:
            page.locator(".inspector.aichan button.btn").first.click()
        expect(aichan_ta).to_be_visible()
        aichan_send = page.locator(".inspector.aichan .composer .send")
        for vp_h in (375, 180):
            page.set_viewport_size({"width": 667, "height": vp_h})
            page.evaluate(
                "(h) => { window.__mockVV._set(h, 0); window.dispatchEvent(new Event('resize')) }",
                vp_h,
            )
            a_ta = aichan_ta.bounding_box()
            a_send = aichan_send.bounding_box()
            a_comp = page.locator(".inspector.aichan .composer").bounding_box()
            assert a_ta is not None
            assert a_send is not None
            assert a_comp is not None
            assert a_ta["y"] >= 0
            assert a_ta["y"] + a_ta["height"] <= vp_h
            assert a_send["y"] + a_send["height"] <= vp_h
            assert a_comp["y"] + a_comp["height"] <= vp_h


@pytest.mark.parametrize(("width", "height"), _LANDSCAPE_VIEWPORTS)
def test_landscape_phone_renders_full_width_dialogs_without_overflow(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    engine: str,
    width: int,
    height: int,
) -> None:
    """Landscape phone viewports (including >860px wide) show full-width dialogs with no scroll."""
    install(tmp_path, monkeypatch)
    (tmp_path / "home").mkdir(exist_ok=True)
    wire = _wired(tmp_path)

    with (
        served() as site,
        opened(
            site,
            engine=engine,
            width=width,
            height=height,
            touch=True,
            routed=wire.routes,
        ) as page,
    ):
        for label, route in (
            ("search", "/search"),
            ("settings", "/settings/general"),
            ("delete", f"/delete/{_CHAT_ID}"),
        ):
            go(page, route)
            dialog = page.locator(".dialog")
            expect(dialog).to_be_visible()
            _assert_no_horizontal_overflow(page, width, f"landscape-{label}")
            box = dialog.bounding_box()
            assert box is not None
            assert round(box["width"]) == width, (
                f"landscape {width}x{height} {label}: width={box['width']} != {width}"
            )

        # Non-zero landscape safe-area insets keep Search controls, Settings nav and Epic graph
        # floats clear of display cutouts.
        page.add_style_tag(
            content=":root{--safe-top:0px!important;--safe-bottom:21px!important;"
            "--safe-left:47px!important;--safe-right:47px!important}"
        )
        go(page, "/search")
        expect(page.locator(".dialog-search-box")).to_be_visible()
        close_box = page.locator(
            ".dialog-search-box .dialog-head .icon-btn"
        ).bounding_box()
        assert close_box is not None
        assert close_box["x"] + close_box["width"] <= width - 46.5
        page.locator(".search-filtering").click()
        sel_font = page.evaluate(
            "(s) => parseFloat(getComputedStyle(document.querySelector(s)).fontSize)",
            ".dialog-filters select",
        )
        assert sel_font >= 16

        go(page, "/settings/general")
        expect(page.locator(".dialog-settings")).to_be_visible()
        page.evaluate("document.querySelector('.settings-nav').scrollLeft = 0")
        nav_box = page.locator(".settings-nav a").first.bounding_box()
        settings_close = page.locator(".settings-head > .icon-btn").bounding_box()
        assert nav_box is not None
        assert settings_close is not None
        assert nav_box["x"] >= 46.5
        assert nav_box["height"] >= 24
        assert settings_close["x"] + settings_close["width"] <= width - 46.5

        go(page, f"/epics/{_EPIC_NAME}")
        expect(page.locator(".zoom")).to_be_visible()
        zoom_box = page.locator(".zoom").bounding_box()
        graph_tab = page.locator(
            "[data-hmz=epic-views] [data-hmz=view-graph]"
        ).bounding_box()
        assert zoom_box is not None
        assert graph_tab is not None
        assert zoom_box["x"] >= 46.5
        assert graph_tab["x"] >= 46.5
