"""The views of `hmz web`'s page are structured as `protocol/web/aria/<view>.yaml` says.

Each file is a Playwright ARIA snapshot of one view, roles and accessible names alone, matched
partially (Section 3.4.7 of protocol/web/web.md). The test opens each view as a person does, by its
address, over an epic of the project's own flow `talk` and a chat, both run on the stand-in
`claude` and stopped, and over a second epic left going for the Environments view. Each in
Chromium and in WebKit, which the macOS app's window is.
"""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
from playwright.sync_api import expect

from tests.integration.doubles_core import AGENT, install
from tests.integration.doubles_tui import TALK
from tests.integration.doubles_web import Browser, served
from tests.system.web.doubles_browser import ENGINES, chatted, go, opened

if TYPE_CHECKING:
    from collections.abc import Callable

    from playwright.sync_api import Locator, Page

    from hmz.web.site import Site

pytestmark = [
    pytest.mark.parametrize("engine", ENGINES),
    pytest.mark.usefixtures("daemon"),
]

ARIA = Path(__file__).resolve().parents[3] / "protocol" / "web" / "aria"


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, asking: None) -> Path:
    """The stand-in `claude` alone on PATH, and a project with the flow `talk` of its own."""
    project = install(tmp_path, monkeypatch)
    (tmp_path / "home").mkdir(exist_ok=True)
    flows = project / ".hmz" / "flows" / "talk"
    flows.mkdir(parents=True)
    (flows / "__init__.py").write_text(TALK)
    return project


def _told(sub: str, of: str) -> Callable[[str, dict[str, Any]], bool]:
    """Whether a notification is a history record of that type, of the subscription `sub`."""

    def told(method: str, said: dict[str, Any]) -> bool:
        return (
            method == "epic.event"
            and said["sub"] == sub
            and said["message"].get("type") == of
        )

    return told


def _ran(site: Site, task: str, *, stopped: bool) -> str:
    """Runs `talk` on a task until it asks back, stopped or not; answers with its name."""
    browser = Browser(site)
    browser.signs_in()
    here = str(site.here)
    with browser.session() as page:
        sub = page.call("epic.attach", workspace=here)["sub"]
        page.call(
            "epic.start",
            sub=sub,
            flow="@local/talk",
            task=task,
            budget={"cost": 5},
            agents={"assistant": AGENT},
            idem=uuid.uuid4().hex,
        )
        page.until(_told(sub, "asked"), "the flow's agent answering")
        name = next(
            str(one["name"])
            for one in page.call("runs.list", workspace=here)["runs"]
            if one["task"] == task
        )
        if stopped:
            page.call("epic.stop", sub=sub, idem=uuid.uuid4().hex)
            page.until(_told(sub, "ended"), "the run ending")
        page.call("epic.detach", sub=sub)
    return name


def _snapshot(view: str) -> str:
    """The ARIA snapshot of a view, its comments left out."""
    lines = (ARIA / f"{view}.yaml").read_text().splitlines()
    return "\n".join(line for line in lines if not line.startswith("#"))


def _matches(page: Page, view: str, address: str, scope: Locator | None = None) -> None:
    go(page, address)
    try:
        expect(scope or page.locator("body")).to_match_aria_snapshot(_snapshot(view))
    except AssertionError as error:
        raise AssertionError(f"{view} at #{address}: {error}") from error


def test_every_view_is_structured_as_its_snapshot(project: Path, engine: str) -> None:
    del project
    with served() as site, opened(site, engine=engine) as page:
        name = _ran(site, "draw me", stopped=True)
        browser = Browser(site)
        browser.signs_in()
        with browser.session() as session:
            chatted(session, site.here, "hello there")

        _matches(page, "epics-list", f"/epics/{name}")
        expect(page.locator("[data-hmz=sidebar] li")).not_to_have_count(0)
        _matches(page, "epic", f"/epics/{name}")
        _matches(page, "exomyth", f"/epics/{name}/exomyth")
        chat = page.locator("[data-hmz=sidebar] a[href*='#/chats/']").first
        _matches(page, "chat", str(chat.get_attribute("href")).lstrip("#"))
        _matches(page, "new-epic", "/new?flow=%40local%2Ftalk")
        _matches(page, "flows", "/flows")
        _matches(page, "search", "/search")
        _matches(page, "settings", "/settings")

        _ran(site, "keep going", stopped=False)
        _matches(page, "environments", f"/envs/live?workspace={site.here}")
