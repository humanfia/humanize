"""Core epic workflow on phone viewports across Chromium and WebKit.

Exercises the phone workflow with touch enabled and no horizontal scrolling:
1. New epic via the touch-phone collapsible folder/flow panel (with Open folder..., Open Flows,
   and Copy here), single-tap @ completion drilldown, and Flow setup sheet drag-handle close.
2. Answering a pending question with >=2 open cards (keeping .epic-main >=150px when the keyboard
   is closed and yielding to 0px when data-keyboard="open"), stopping, resuming, and switching.
3. Short landscape keyboard clamping of .composer-complete below [data-hmz=bar].
4. Settings -> Notifications fitting on one 390x844 screen (no in-page bell), drawer/sheet
   touch swipe-to-close, visible Ai-chan More options hit room, and desktop/tablet regressions.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any, cast

import pytest
from playwright.sync_api import expect

from tests.e2e.web.doubles_browser import ENGINES, Wire, go, line, opened
from tests.support.doubles_core import install
from tests.support.doubles_web import served

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from playwright.sync_api import Page

pytestmark = [
    pytest.mark.parametrize("engine", ENGINES),
    pytest.mark.usefixtures("daemon"),
]


@pytest.fixture(autouse=True)
def _loops_installed() -> None:
    """Workflow tests fake flows and host events on the wire without remote flowverse clones."""


_PHONE_W = 390
_PHONE_H = 844
_CHAT_ID = "20261227T090000.000Z-c4a7e0"
_EPIC_STOPPED = "20261227T090100.000Z-e00001"
_EPIC_LIVE = "20261227T090200.000Z-e00002"
_SLOT = "flow:s1"
_STARTED_AT = 1798362000


def _assert_no_overflow(page: Page, width: int, label: str) -> None:
    """Asserts neither the document, body, open dialog, nor sidebar overflows horizontally."""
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
    assert metrics["docSW"] <= width, f"{label}: docSW={metrics['docSW']} > {width}"
    assert metrics["bodySW"] <= width, f"{label}: bodySW={metrics['bodySW']} > {width}"
    if metrics["dialogCW"] > 0:
        assert metrics["dialogSW"] <= metrics["dialogCW"] + 1, label
    if metrics["sideCW"] > 0:
        assert metrics["sideSW"] <= metrics["sideCW"] + 1, label


def _assert_hit_room(page: Page, selector: str, label: str) -> None:
    """Asserts a control's box or expanded ::after hit room is at least 40px tall."""
    height: float = page.evaluate(
        """(sel) => {
          const el = document.querySelector(sel)
          if (!el) return 0
          const r = el.getBoundingClientRect()
          let h = r.height
          const after = getComputedStyle(el, '::after')
          if (after.content && after.content !== 'none' && after.position === 'absolute') {
            const ah = parseFloat(after.height)
            if (!Number.isNaN(ah)) h = Math.max(h, ah)
          }
          return h
        }""",
        selector,
    )
    assert height >= 39.5, f"{label} ({selector}) hit room height={height} < 40px"


def _touch_drag(
    page: Page,
    selector: str,
    dx: float,
    dy: float,
    *,
    pointer_type: str = "touch",
    steps: int = 12,
) -> None:
    """Dispatches a multi-step PointerEvent drag starting inside `selector`."""
    page.evaluate(
        """({ selector, dx, dy, pointerType, steps }) => {
          const el = document.querySelector(selector)
          if (!el) throw new Error(`missing drag target: ${selector}`)
          const rect = el.getBoundingClientRect()
          const sx = rect.left + Math.min(rect.width * 0.5, rect.width - 12)
          const sy = rect.top + Math.min(rect.height * 0.5, rect.height - 12)
          const mk = (type, x, y) => new PointerEvent(type, {
            bubbles: true, cancelable: true, pointerId: 7, pointerType,
            isPrimary: true, clientX: x, clientY: y,
          })
          el.dispatchEvent(mk('pointerdown', sx, sy))
          for (let i = 1; i <= steps; i++) {
            el.dispatchEvent(mk('pointermove', sx + (dx * i) / steps, sy + (dy * i) / steps))
          }
          el.dispatchEvent(mk('pointerup', sx + dx, sy + dy))
        }""",
        {
            "selector": selector,
            "dx": dx,
            "dy": dy,
            "pointerType": pointer_type,
            "steps": steps,
        },
    )


def _mock_vv(page: Page, width: int, height: int, offset_top: int = 0) -> None:
    """Installs a controllable `window.visualViewport` stand-in and fires resize."""
    page.evaluate(
        """({ width, height, offsetTop }) => {
          const target = new EventTarget()
          const mock = {
            width, height, offsetTop, offsetLeft: 0, scale: 1,
            addEventListener: target.addEventListener.bind(target),
            removeEventListener: target.removeEventListener.bind(target),
          }
          Object.defineProperty(window, 'visualViewport', { configurable: true, value: mock })
          window.dispatchEvent(new Event('resize'))
        }""",
        {"width": width, "height": height, "offsetTop": offset_top},
    )


class _WorkflowWire(Wire):
    """Thin `Wire` subclass serving workflow RPCs and pushing `epic.event` records."""

    def __init__(self, workspace: Path) -> None:
        self.ws = str(workspace)
        self.stopped = False
        self.answered_ids: set[str] = set()
        self.answers: list[dict[str, Any]] = []
        self.started: list[dict[str, Any]] = []
        self._sub_seq = 0
        self._subs: list[str] = []
        super().__init__(faked=self._make_faked(workspace.name))

    def _pending(self) -> list[dict[str, Any]]:
        if self.stopped:
            return []
        all_q: list[dict[str, Any]] = [
            {
                "question": "q1",
                "run": 1,
                "role": "worker",
                "text": "Proceed with the phone release?",
                "options": ["Yes, ship", "Hold"],
                "context": [],
            },
            {
                "question": "q2",
                "run": 1,
                "role": "worker",
                "text": "Confirm mobile QA notes",
                "schema": {
                    "type": "object",
                    "required": ["notes"],
                    "properties": {"notes": {"type": "string", "title": "QA notes"}},
                },
                "context": [],
            },
        ]
        return [q for q in all_q if q["question"] not in self.answered_ids]

    def _push(self, sub: str, message: dict[str, Any]) -> None:
        if self._page is None:
            return
        self._page.send(
            line(
                {
                    "jsonrpc": "2.0",
                    "method": "epic.event",
                    "params": {"sub": sub, "message": message},
                }
            )
        )

    def _push_attach(self, sub: str) -> None:
        for ev in (
            {"type": "welcome", "epoch": "ep-1", "client": "web-1"},
            {
                "seq": 1,
                "type": "started",
                "run": 1,
                "epic": _EPIC_LIVE,
                "at": _STARTED_AT,
                "flow": "@official/ralph",
                "task": "Ship phone workflow improvements",
                "roles": ["worker"],
                "names": {"worker": "Ada"},
                "outworlders": [],
            },
            {
                "type": "run",
                "epic": _EPIC_LIVE,
                "state": "stopped" if self.stopped else "running",
                "run": 1,
                "turn": "done",
            },
            {"type": "pending", "pending": self._pending()},
            {"type": "sessions", "open": ["Ada/1"], "working": []},
            {"type": "clients", "clients": [{"client": "web-1", "name": "Phone"}]},
            {"type": "live"},
        ):
            self._push(sub, ev)

    def _make_faked(
        self, ws_name: str
    ) -> dict[str, Callable[[Any], dict[str, Any] | None]]:
        now = "2026-12-27T09:00:00.000Z"

        def chat_row() -> dict[str, Any]:
            return {
                "id": _CHAT_ID,
                "title": "Mobile workflow chat for switching test",
                "workspace": self.ws,
                "workdir": self.ws,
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

        def epic_row(name: str, live: bool) -> dict[str, Any]:
            running = live and not self.stopped
            return {
                "name": name,
                "workspace": self.ws,
                "slot": _SLOT if running else "",
                "kind": "flow",
                "flow": "@official/ralph",
                "ref": "@official/ralph",
                "task": "Ship phone workflow improvements",
                "began": now,
                "ended": "" if running else "2026-12-27T09:10:00.000Z",
                "how": "running" if running else "stopped",
                "held": running,
                "agents": [
                    {
                        "name": "Ada",
                        "role": "worker",
                        "runs": "claude/claude-haiku-4-5",
                    }
                ],
                "sessions": [
                    {
                        "key": "Ada/1",
                        "agent": "Ada",
                        "role": "worker",
                        "runs": "claude/claude-haiku-4-5",
                        "turns": 1,
                    }
                ],
                "resumable": True,
                "spent": {
                    "cost": 0.05,
                    "output_tokens": 500,
                    "seconds": 60,
                    "money": "$0.05",
                    "tokens": "500",
                    "worked": "1m",
                },
                "asking": [f"1:{q['question']}" for q in self._pending()]
                if running
                else [],
                "backup": [],
                "backed": {},
                "at": f"/nowhere/{name}",
                "envs": [],
                "used": [],
                "params": {},
                "budget": {"cost": 5.0, "duration": 600, "output_tokens": 100000},
                "picked_up": "",
                "picks_up": True,
                "foreign": "",
                "calls": [],
            }

        def _params(params: Any) -> dict[str, Any]:
            return cast("dict[str, Any]", params) if isinstance(params, dict) else {}

        def on_attach(params: Any) -> dict[str, Any]:
            self._sub_seq += 1
            sub = f"sub-{self._sub_seq}"
            self._subs.append(sub)
            self._push_attach(sub)
            p = _params(params)
            return {
                "result": {
                    "sub": sub,
                    "workspace": str(p.get("workspace") or self.ws),
                    "slot": str(p.get("slot") or ""),
                }
            }

        def on_detach(params: Any) -> dict[str, Any]:
            p = _params(params)
            sub = str(p.get("sub") or "")
            if sub in self._subs:
                self._subs.remove(sub)
            return {"result": {}}

        def on_answer(params: Any) -> dict[str, Any]:
            p = _params(params)
            qid = str(p.get("question") or "q1")
            self.answers.append(p)
            self.answered_ids.add(qid)
            for sub in list(self._subs):
                self._push(
                    sub,
                    {
                        "seq": 2,
                        "type": "answered",
                        "run": 1,
                        "question": qid,
                        "text": p.get("text", ""),
                        "client": "web-1",
                    },
                )
                self._push(sub, {"type": "pending", "pending": self._pending()})
            return {"result": {"ok": True}}

        def on_start(params: Any) -> dict[str, Any]:
            p = _params(params)
            self.started.append(p)
            return {"result": {"workspace": self.ws, "slot": _SLOT}}

        def on_runs_get(params: Any) -> dict[str, Any]:
            p = _params(params)
            is_live = p.get("name") == _EPIC_LIVE
            return {
                "result": epic_row(_EPIC_LIVE if is_live else _EPIC_STOPPED, is_live)
            }

        def on_stop(_: Any) -> dict[str, Any]:
            self.stopped = True
            for sub in list(self._subs):
                self._push(
                    sub,
                    {
                        "type": "run",
                        "epic": _EPIC_LIVE,
                        "state": "stopped",
                        "run": 1,
                        "turn": "done",
                    },
                )
                self._push(sub, {"seq": 3, "type": "ended", "run": 1, "how": "stopped"})
            return {"result": {"ok": True}}

        def on_paths(params: Any) -> dict[str, Any]:
            at = str(_params(params).get("at") or "").rstrip("/")
            if at.endswith("/src"):
                return {
                    "result": {
                        "whole": f"{self.ws}/src",
                        "entries": [
                            {"name": "app.js", "dir": False},
                            {"name": "checkout.js", "dir": False},
                            {"name": "styles.css", "dir": False},
                        ],
                    }
                }
            return {
                "result": {
                    "whole": self.ws,
                    "entries": [
                        {"name": "src", "dir": True},
                        {"name": "docs", "dir": True},
                        {"name": "README.md", "dir": False},
                        {"name": "package.json", "dir": False},
                        {"name": "pyproject.toml", "dir": False},
                        {"name": "AGENTS.md", "dir": False},
                        {"name": "Cargo.toml", "dir": False},
                    ],
                }
            }

        return {
            "workspaces.list": lambda _: {
                "result": {
                    "workspaces": [{"path": self.ws, "name": ws_name, "there": True}]
                }
            },
            "paths.list": on_paths,
            "flows.list": lambda _: {
                "result": {
                    "flows": [
                        {
                            "name": "@official/ralph",
                            "whose": "official",
                            "about": "Test phone workflow flow",
                        }
                    ]
                }
            },
            "flows.get": lambda _: {
                "result": {
                    "name": "@official/ralph",
                    "description": "Test phone workflow flow",
                    "agents": [
                        {
                            "name": "worker",
                            "auto": False,
                            "required": True,
                            "clis": ["claude"],
                            "harness": "claude",
                            "permission": {
                                "preset": "workspace-write",
                                "granular": [],
                                "network": False,
                            },
                            "skills": [],
                        }
                    ],
                    "envs": [],
                    "params": {"type": "object", "properties": {}},
                    "remembered": {
                        "agents": {"worker": "claude/claude-haiku-4-5"},
                        "budget": {"cost": 5.0},
                    },
                }
            },
            "flows.check": lambda _: {"result": {"ok": True}},
            "machines.list": lambda _: {"result": {"machines": [], "runtimes": []}},
            "settings.get": lambda _: {
                "result": {
                    "backup": {"targets": [], "defaults": []},
                    "chat": "claude/claude-haiku-4-5",
                }
            },
            "chat.list": lambda _: {
                "result": {
                    "chats": [chat_row()],
                    "total": 1,
                    "offset": 0,
                    "limit": 60,
                }
            },
            "chat.get": lambda _: {
                "result": {
                    **chat_row(),
                    "at": "/nowhere/chat",
                    "task": chat_row()["title"],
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
                            "target": self.ws,
                        }
                    ],
                    "earlier": 0,
                    "backup": [],
                    "backed": {},
                    "trace": [],
                }
            },
            "runs.list": lambda _: {
                "result": {
                    "runs": [
                        epic_row(_EPIC_LIVE, True),
                        epic_row(_EPIC_STOPPED, False),
                    ],
                    "total": 2,
                    "offset": 0,
                    "limit": 60,
                    "counts": {"running": 0 if self.stopped else 1, "stopped": 1},
                    "flows": ["@official/ralph"],
                }
            },
            "runs.get": on_runs_get,
            "runs.trace": lambda _: {"result": {"sessions": []}},
            "runs.artifacts": lambda _: {
                "result": {
                    "artifacts": [
                        {
                            "name": "mobile-audit.md",
                            "digest": "0" * 64,
                            "role": "worker",
                            "size": 1024,
                            "kind": "text/markdown",
                            "mime": "text/markdown",
                            "available": True,
                            "status": "available",
                            "at": now,
                        }
                    ]
                }
            },
            "btw.list": lambda _: {"result": {"asides": []}},
            "hosts.running": lambda _: {
                "result": {
                    "running": []
                    if self.stopped
                    else [
                        {
                            "workspace": self.ws,
                            "slot": _SLOT,
                            "epic": _EPIC_LIVE,
                            "asking": [f"1:{q['question']}" for q in self._pending()],
                        }
                    ]
                }
            },
            "hosts.list": lambda _: {"result": {"hosts": []}},
            "aichan.list": lambda _: {
                "result": {
                    "conversations": [
                        {
                            "id": 1,
                            "title": "Mobile helper chat",
                            "preview": "Hello from Ai-chan",
                            "scope": "daemon",
                            "workspace": self.ws,
                            "epic": "",
                            "slot": "",
                            "agent": "claude/claude-haiku-4-5",
                            "state": "resting",
                            "updated": now,
                        }
                    ]
                }
            },
            "aichan.get": lambda _: {
                "result": {
                    "id": 1,
                    "title": "Mobile helper chat",
                    "scope": "daemon",
                    "workspace": self.ws,
                    "epic": "",
                    "slot": "",
                    "agent": "claude/claude-haiku-4-5",
                    "permission": "read-only",
                    "state": "resting",
                    "updated": now,
                    "sessions": [],
                    "trace": [],
                }
            },
            "epic.attach": on_attach,
            "epic.detach": on_detach,
            "epic.answer": on_answer,
            "epic.stop": on_stop,
            "epic.start": on_start,
        }


def test_phone_new_epic_fold_panel_and_setup_sheet(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, asking: None, engine: str
) -> None:
    """New epic on 390x844 uses fold panel, single-insert @ completion tap, and setup sheet."""
    install(tmp_path, monkeypatch)
    (tmp_path / "home").mkdir(exist_ok=True)
    ws = tmp_path / "shop"
    ws.mkdir()
    wire = _WorkflowWire(ws)

    with (
        served() as site,
        opened(
            site,
            engine=engine,
            width=_PHONE_W,
            height=_PHONE_H,
            touch=True,
            routed=wire.routes,
        ) as page,
    ):
        go(page, "/new")
        fold = page.locator("[data-hmz=mobile-setup-fold]")
        expect(fold).to_be_visible()
        expect(page.locator("[data-hmz=composer-under]")).to_be_hidden()
        _assert_no_overflow(page, _PHONE_W, "new-epic-fold-closed")

        fold.locator("[data-hmz=mobile-setup-toggle]").tap()
        expect(fold).to_have_attribute("open", "")
        expect(fold.locator("[data-hmz=fold-open-folder]")).to_be_visible()
        expect(fold.locator("[data-hmz=fold-open-flows]")).to_be_visible()
        _assert_no_overflow(page, _PHONE_W, "new-epic-fold-open")
        fold.locator("[data-hmz=fold-flow]").first.tap()

        sheet = page.locator("[data-hmz=flow-setup]")
        expect(sheet).to_be_visible()
        expect(sheet.locator("[data-hmz=sheet-handle]")).to_be_visible()
        _assert_hit_room(page, ".setup-foot .btn", "save-setup")
        _assert_no_overflow(page, _PHONE_W, "flow-setup-sheet")

        _touch_drag(page, "[data-hmz=flow-setup] [data-hmz=sheet-handle]", 0, 140)
        expect(sheet).to_be_hidden()

        composer = page.locator("[data-hmz=composer-text]")
        composer.tap()
        composer.fill("@")
        src_item = page.locator("[data-hmz=completion]", has_text="src").first
        expect(src_item).to_be_visible()
        src_item.tap()
        expect(composer).to_have_value("@src/")
        app_item = page.locator("[data-hmz=completion]", has_text="app.js").first
        expect(app_item).to_be_visible()
        app_item.tap()
        expect(composer).to_have_value("@src/app.js ")

        composer.fill("Build the phone checkout flow")
        page.locator("[data-hmz=start] .send").tap()
        page.wait_for_function("() => location.hash.startsWith('#/live')")
        assert len(wire.started) == 1
        assert wire.started[0]["flow"] == "@official/ralph"


def test_phone_answer_question_stop_resume_and_switch_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, asking: None, engine: str
) -> None:
    """Live epic keeps .epic-main readable with 2 questions, yields on keyboard, and switches."""
    install(tmp_path, monkeypatch)
    (tmp_path / "home").mkdir(exist_ok=True)
    ws = tmp_path / "shop"
    ws.mkdir()
    wire = _WorkflowWire(ws)

    with (
        served() as site,
        opened(
            site,
            engine=engine,
            width=_PHONE_W,
            height=_PHONE_H,
            touch=True,
            routed=wire.routes,
        ) as page,
    ):
        go(page, f"/epics/{_EPIC_LIVE}")
        question = page.locator("[data-hmz=question]").first
        expect(question).to_be_visible()
        _assert_no_overflow(page, _PHONE_W, "live-epic-question")

        main_h: float = page.evaluate(
            "document.querySelector('.epic-main')?.getBoundingClientRect().height || 0"
        )
        assert main_h >= 150, f"epic-main collapsed with 2 questions: {main_h}px"
        _assert_hit_room(page, "[data-hmz=ask-option]", "ask-option")
        _assert_hit_room(page, "[data-hmz=ask-text]", "ask-text")

        page.locator("[data-hmz=view-list]").tap()
        expect(page.locator(".shape-list .list-agent .links a").first).to_be_visible()
        _assert_hit_room(page, ".shape-list .list-agent .links a", "list-session-link")
        page.locator("[data-hmz=bar] .panel-toggle").tap()
        expect(page.locator(".artifact-actions .btn").first).to_be_visible()
        _assert_hit_room(page, ".artifact-actions .btn", "artifact-download")
        page.locator(".inspector .panel-close").tap()

        _mock_vv(page, 390, 480)
        expect(page.locator("html")).to_have_attribute("data-keyboard", "open")
        kb_min_h: str = page.evaluate(
            "getComputedStyle(document.querySelector('.epic-main')).minHeight"
        )
        assert kb_min_h == "0px", f"epic-main did not yield to keyboard: {kb_min_h}"
        answer_input = question.locator("[data-hmz=ask-text]")
        answer_input.tap()
        answer_input.fill("Ship after smoke check")
        box = answer_input.bounding_box()
        assert box is not None
        assert box["y"] + box["height"] <= 480
        question.locator("button[type=submit]").tap()
        expect(page.locator("[data-hmz=ask-closed]").first).to_be_visible()
        assert wire.answers
        assert wire.answers[0]["text"] == "Ship after smoke check"

        stop_btn = page.locator("[data-hmz=bar] .bar-actions .btn.danger")
        expect(stop_btn).to_be_visible()
        stop_btn.tap()
        confirm_dialog = page.locator(
            "[data-hmz=bar] .bar-actions .confirm [role=dialog]"
        )
        expect(confirm_dialog).to_be_visible()
        _assert_no_overflow(page, _PHONE_W, "stop-confirm")
        confirm_box = confirm_dialog.bounding_box()
        assert confirm_box is not None
        assert confirm_box["x"] >= 0
        assert confirm_box["x"] + confirm_box["width"] <= _PHONE_W
        confirm_dialog.locator("button.danger").tap()
        expect(page.locator("[data-hmz=bar] .badge")).to_have_text(
            re.compile("stopped")
        )
        assert wire.stopped is True

        page.locator("[data-hmz=bar] .bar-side").tap()
        expect(page.locator("[data-hmz=app]")).to_have_class(re.compile("side-open"))
        _assert_no_overflow(page, _PHONE_W, "sidebar-drawer-open")
        _assert_hit_room(page, ".side-chat > a", "side-chat")
        _assert_hit_room(page, ".side-nav a", "side-nav")
        _assert_hit_room(page, ".side-account", "side-account")

        page.locator(f".side-item[data-epic='{_CHAT_ID}'] a").tap()
        expect(page.locator("[data-hmz=app]")).not_to_have_class(
            re.compile("side-open")
        )
        expect(page.locator("[data-hmz=chat-title]")).to_be_visible()

        go(page, f"/epics/{_EPIC_STOPPED}")
        resume_link = page.locator("[data-hmz=bar] a.btn.primary")
        expect(resume_link).to_be_visible()
        resume_link.tap()
        page.wait_for_function("() => location.hash.includes('resume=')")
        expect(page.locator("[data-hmz=mobile-setup-fold]")).to_be_visible()


def test_phone_notifications_settings_single_screen_and_drawer_gestures(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, asking: None, engine: str
) -> None:
    """Notification groups fit one 390x844 screen; drawers swipe shut cleanly over rows."""
    install(tmp_path, monkeypatch)
    (tmp_path / "home").mkdir(exist_ok=True)
    ws = tmp_path / "shop"
    ws.mkdir()
    wire = _WorkflowWire(ws)

    with (
        served() as site,
        opened(
            site,
            engine=engine,
            width=_PHONE_W,
            height=_PHONE_H,
            touch=True,
            routed=wire.routes,
        ) as page,
    ):
        go(page, "/settings/notifications")
        panel = page.locator(".notification-settings")
        expect(panel).to_be_visible()
        _assert_no_overflow(page, _PHONE_W, "settings-notifications")
        panel_box = panel.bounding_box()
        assert panel_box is not None
        assert panel_box["y"] + panel_box["height"] <= _PHONE_H
        expect(page.locator("[data-hmz=notifications]")).to_have_count(0)
        expect(page.get_by_role("button", name="Notifications")).to_have_count(0)

        go(page, "/new/chat")
        page.locator("[data-hmz=bar] .bar-side").tap()
        expect(page.locator("[data-hmz=app]")).to_have_class(re.compile("side-open"))
        _touch_drag(page, "[data-hmz=sidebar]", -140, 0)
        expect(page.locator("[data-hmz=app]")).not_to_have_class(
            re.compile("side-open")
        )

        page.locator("[data-hmz=aichan-toggle]").tap()
        aichan = page.locator("#aichan")
        expect(aichan.locator(".aichan-row").first).to_be_visible()
        _touch_drag(page, "#aichan .aichan-row", 140, 0)
        expect(aichan).to_be_hidden()

        page.locator("[data-hmz=aichan-toggle]").tap()
        expect(aichan).to_be_visible()
        more_btn = aichan.locator("[data-hmz=aichan-more]").first
        expect(more_btn).to_be_visible()
        _assert_hit_room(page, "#aichan [data-hmz=aichan-more]", "aichan-more")
        aichan.locator(".aichan-row .aichan-pick").first.tap()
        expect(aichan.locator(".aichan-chat")).to_be_visible()


def test_desktop_keeps_mobile_fold_hidden_and_ignores_mouse_drawer_drag(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, asking: None, engine: str
) -> None:
    """Desktop and narrow mouse windows keep phone-only chrome hidden and ignore mouse swipes."""
    install(tmp_path, monkeypatch)
    (tmp_path / "home").mkdir(exist_ok=True)
    ws = tmp_path / "shop"
    ws.mkdir()
    wire = _WorkflowWire(ws)

    with (
        served() as site,
        opened(
            site,
            engine=engine,
            width=1280,
            height=860,
            touch=False,
            routed=wire.routes,
        ) as page,
    ):
        go(page, "/new?flow=@official/ralph")
        expect(page.locator("[data-hmz=mobile-setup-fold]")).to_be_hidden()
        expect(page.locator("[data-hmz=flow-setup]")).to_be_visible()
        expect(
            page.locator("[data-hmz=flow-setup] [data-hmz=sheet-handle]")
        ).to_be_hidden()
        _touch_drag(page, "[data-hmz=sidebar]", -180, 0, pointer_type="mouse")
        expect(page.locator("[data-hmz=app]")).not_to_have_class(
            re.compile("side-folded")
        )

        # Narrow mouse window keeps composer-under chips and hides phone-only fold/handle.
        page.set_viewport_size({"width": 750, "height": 800})
        expect(page.locator("[data-hmz=mobile-setup-fold]")).to_be_hidden()
        expect(page.locator("[data-hmz=composer-under]")).to_be_visible()
        expect(
            page.locator("[data-hmz=flow-setup] [data-hmz=sheet-handle]")
        ).to_be_hidden()


def test_landscape_short_keyboard_clamps_completions_below_topbar(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, asking: None, engine: str
) -> None:
    """In a 667x190 short landscape keyboard viewport, completions stay below the top bar."""
    install(tmp_path, monkeypatch)
    (tmp_path / "home").mkdir(exist_ok=True)
    ws = tmp_path / "shop"
    ws.mkdir()
    wire = _WorkflowWire(ws)

    with (
        served() as site,
        opened(
            site,
            engine=engine,
            width=667,
            height=190,
            touch=True,
            routed=wire.routes,
        ) as page,
    ):
        go(page, "/new")
        _mock_vv(page, 667, 190)
        composer = page.locator("[data-hmz=composer-text]")
        composer.tap()
        composer.fill("@")
        completions = page.locator("[data-hmz=completions]")
        expect(completions).to_be_visible()
        metrics: dict[str, float] = page.evaluate(
            """() => {
              const br = document.querySelector('[data-hmz=bar]').getBoundingClientRect()
              const box = document.querySelector('[data-hmz=completions]')
              const cr = box.getBoundingClientRect()
              return {
                barBottom: br.y + br.height,
                completeY: cr.y,
                scrollHeight: box.scrollHeight,
                clientHeight: box.clientHeight,
              }
            }"""
        )
        assert metrics["completeY"] >= 0
        assert metrics["completeY"] >= metrics["barBottom"]
        assert metrics["scrollHeight"] > metrics["clientHeight"]
