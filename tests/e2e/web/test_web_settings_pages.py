"""`hmz-web`'s Daemons, Notifications, Usage and Accounts settings pages, driven in a browser.

The page is the real one, served in the test's own process. The daemons and the notification
settings are this browser's own, kept in its IndexedDB, and read back from there; what the page
asks of Local goes over `/rpc`, where a test holds a call back, or answers it itself, to see
what the page shows meanwhile. Each test runs in Chromium and in WebKit.
"""

from __future__ import annotations

import os
import re
import socket
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
from playwright.sync_api import expect

from hmz.sdk.client import Client
from tests.e2e.web.doubles_browser import (
    ENGINES,
    Wire,
    go,
    kept,
    opened,
    settled,
    toasted,
)
from tests.support.doubles_core import install
from tests.support.doubles_web import served

if TYPE_CHECKING:
    from playwright.sync_api import Locator, Page

pytestmark = [
    pytest.mark.parametrize("engine", ENGINES),
    pytest.mark.usefixtures("daemon"),
]

#: A daemon kept, that nothing answers where it is reached.
_BOX = {"name": "box", "routes": ["tcp://127.0.0.1:9"]}


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, asking: None) -> Path:
    """The stand-in `claude` alone on PATH, and a project to serve."""
    project = install(tmp_path, monkeypatch)
    # The home it gives the CLI is this machine's home, which the daemon's own settings are of.
    (tmp_path / "home").mkdir(exist_ok=True)
    return project


def _kept(page: Page) -> list[dict[str, Any]]:
    """Every remote daemon this browser keeps."""
    return page.evaluate("async () => (await import('/api.js')).daemons.list()")


def test_a_daemon_is_added_a_part_at_a_time(project: Path, engine: str) -> None:
    with served() as site, opened(site, engine=engine) as page:
        go(page, "/settings/daemons")
        rows = page.locator("[data-hmz=daemon]")
        expect(rows).to_have_count(1)
        expect(rows.first).to_contain_text("Local")
        expect(rows.first.get_by_role("button", name="Remove")).to_have_count(0)
        form = page.locator("[data-hmz=write-daemon]")
        form.get_by_label("Name").fill("lab")
        form.locator("[data-hmz=daemon-kind]").get_by_role("button", name="SSH").click()
        form.locator("#daemon-alias").select_option(label="Custom")
        form.locator("#daemon-host").fill("lab.example")
        form.locator("#daemon-user").fill("ann")
        form.locator("#daemon-port").fill("2222")
        form.locator("#daemon-identity").fill("~/.ssh/lab")
        form.locator("#daemon-jump").fill("me@jump")
        options = form.locator(".list-editor", has=page.locator("#daemon-options"))
        options.get_by_role("button", name="Add", exact=True).click()
        options.locator(".pair-key").fill("ServerAliveInterval")
        options.locator(".pair-value").fill("30")
        form.get_by_role("button", name="Add", exact=True).last.click()
        expect(rows).to_have_count(2)
        row = page.locator("[data-hmz=daemon][data-name=lab]")
        expect(row).to_contain_text("ann@lab.example:2222")
        ((saved),) = _kept(page)
        assert saved["name"] == "lab"
        assert saved["routes"] == [
            (
                "ssh://ann@lab.example:2222?identity=~%2F.ssh%2Flab&jump=me%40jump"
                "&option=ServerAliveInterval%3D30"
            )
        ]


def test_a_daemon_is_removed_once_confirmed(project: Path, engine: str) -> None:
    with served() as site, opened(site, engine=engine) as page:
        kept(page, _BOX)
        go(page, "/settings/daemons")
        row = page.locator("[data-hmz=daemon][data-name=box]")
        # Local's devices, listed over it, are read: nothing over it is still to be drawn.
        expect(
            page.locator("[data-hmz=daemon-devices][data-name=local] .loading")
        ).to_have_count(0)
        # Its button stays as it is, and asks by itself: nothing beside it moves.
        remove = row.locator("button[aria-haspopup=dialog]")
        expect(remove).to_have_text("Remove")
        asked = page.get_by_role("dialog", name="Remove box?")
        before = remove.bounding_box()
        remove.click()
        expect(asked.get_by_role("button", name="Cancel")).to_be_focused()
        expect(remove).to_have_attribute("aria-expanded", "true")
        assert remove.bounding_box() == before
        assert _kept(page) == [_BOX]
        asked.get_by_role("button", name="Cancel").click()
        expect(asked).to_have_count(0)
        expect(remove).to_have_attribute("aria-expanded", "false")

        # Escape takes the question back, and that alone: Settings stays, on the button.
        remove.click()
        expect(asked).to_be_visible()
        page.keyboard.press("Escape")
        expect(asked).to_have_count(0)
        expect(remove).to_be_focused()
        expect(page.locator("[data-hmz=settings-daemons]")).to_be_visible()
        assert _kept(page) == [_BOX]

        # It is the one thing that floats, and a press elsewhere takes it back unanswered.
        remove.click()
        expect(asked).to_be_visible()
        expect(page.locator(".popover:visible")).to_have_count(1)
        page.locator("[data-hmz=write-daemon] [data-hmz=daemon-kind]").get_by_role(
            "button", name="SSH"
        ).click()
        expect(asked).to_have_count(0)
        assert _kept(page) == [_BOX]

        remove.click()
        asked.get_by_role("button", name="Remove").click()
        expect(row).to_have_count(0)
        assert _kept(page) == []


def test_a_refused_connection_is_said_where_it_happened(
    project: Path, engine: str
) -> None:
    with served() as site, opened(site, engine=engine) as page:
        # With a secret, without which a daemon reached so is not asked at all.
        kept(page, {**_BOX, "secret": "-".join(["abcd"] * 8)})
        go(page, "/settings/daemons")
        row = page.locator("[data-hmz=daemon][data-name=box]")
        row.get_by_role("button", name="Connect").click()
        state = row.locator("[data-hmz=daemon-state]")
        expect(state).to_contain_text("failed")
        expect(state.locator(".daemon-detail").last).to_contain_text("refused")


#: The browser's notifications, as a page that was never asked sees them, granting when asked.
_NOTIFICATION = """
window.Notification = class { constructor() {} }
window.Notification.permission = 'default'
window.Notification.requestPermission = async () => {
  window.__asked = (window.__asked || 0) + 1
  window.Notification.permission = 'granted'
  return 'granted'
}
"""


def _preferences(page: Page) -> Any:
    """The notification settings this browser keeps."""
    return page.evaluate(
        "async () => (await import('/notifications.js')).kept.preferences()"
    )


def test_notification_kinds_are_saved_as_they_are_toggled(
    project: Path, engine: str
) -> None:
    with served() as site, opened(site, engine=engine, init=_NOTIFICATION) as page:
        page.evaluate(
            """async () => (await import('/notifications.js')).kept.prefer(
                {kinds: {done: true, failed: false}, system: true})"""
        )
        go(page, "/settings/notifications")
        expect(page.locator("[data-hmz=notify-failed]")).not_to_be_checked()
        expect(page.locator("[data-hmz=notify-asked]")).to_be_checked()
        for label in ("Done", "Failed", "Stopped", "Questions", "Waiting"):
            expect(page.get_by_label(label, exact=True)).to_be_visible()
        page.get_by_label("Questions", exact=True).uncheck()
        said = page.locator("[data-hmz=notifications-said]")
        expect(said).to_have_text("Saved")
        kinds = {
            "done": True,
            "failed": False,
            "stopped": True,
            "asked": False,
            "listening": True,
        }
        assert _preferences(page) == {"kinds": kinds, "system": True}
        page.locator("[data-hmz=notify-system]").uncheck()
        expect(said).to_have_text("Saved")
        assert _preferences(page) == {"kinds": kinds, "system": False}


def test_notifications_are_allowed_from_a_click(project: Path, engine: str) -> None:
    with served() as site, opened(site, engine=engine, init=_NOTIFICATION) as page:
        go(page, "/settings/notifications")
        state = page.locator("[data-hmz=permission-state]")
        shown_by = page.locator("[data-hmz=notifications-shown-by]")
        expect(state).to_have_text("Not asked")
        expect(shown_by).to_have_text("Shown by the browser, once you allow it.")
        # From the keyboard: the button goes once answered, and the focus stays in its place.
        page.locator("[data-hmz=allow-notifications]").focus()
        page.keyboard.press("Enter")
        expect(state).to_have_text("Allowed")
        expect(shown_by).to_have_text("Shown by the browser.")
        expect(page.locator("[data-hmz=allow-notifications]")).to_have_count(0)
        expect(state).to_be_focused()
        assert page.evaluate("window.__asked") == 1


def test_what_is_being_read_says_so_until_it_is_answered(
    project: Path, engine: str
) -> None:
    (project.parent / "home" / "keys").mkdir(parents=True)
    wire = Wire()
    with served() as site, opened(site, engine=engine, routed=wire.routes) as page:
        go(page, "/settings/daemons")
        expect(page.locator("[data-hmz=daemon]")).to_have_count(1)

        wire.holds("paths.list")
        form = page.locator("[data-hmz=write-daemon]")
        form.locator("[data-hmz=daemon-kind]").get_by_role("button", name="SSH").click()
        form.locator("#daemon-alias").select_option(label="Custom")
        form.locator("[data-hmz=path-browse]").click()
        panel = page.get_by_role("dialog", name="Choose Identity file")
        expect(panel.locator(".loading")).to_have_text("Reading…")
        wire.waits(page)
        wire.lets_through()
        expect(panel.locator(".path-list")).to_be_visible()
        wire.holds("paths.list")
        panel.locator(".path-entry", has_text="keys").click()
        expect(panel).to_have_attribute("aria-busy", "true")
        expect(panel.locator(".crumb").last).to_have_text("~")
        wire.waits(page)
        wire.lets_through()
        expect(panel).not_to_have_attribute("aria-busy", "true")
        expect(panel.locator(".crumb").last).to_have_text("keys")


def test_a_range_shown_stays_busy_until_the_next_is_read(
    project: Path, engine: str
) -> None:
    wire = Wire()
    with served() as site, opened(site, engine=engine, routed=wire.routes) as page:
        go(page, "/settings/usage")
        usage = page.locator("[data-hmz=usage]")
        expect(usage.locator(".panel").first).to_be_visible()
        wire.holds("runs.usage")
        page.get_by_role("button", name="7d").click()
        expect(usage).to_have_attribute("aria-busy", "true")
        expect(usage.locator(".panel").first).to_be_visible()
        wire.waits(page)
        # Under Daemon it is of everything the daemon ran: no folder is asked for, or picked.
        assert wire.params("runs.usage")[-1] == {"days": 7}
        expect(page.locator(".dialog select")).to_have_count(0)
        expect(page.locator("[data-hmz=settings-of] b")).to_have_text("Local")
        wire.lets_through()
        expect(usage).not_to_have_attribute("aria-busy", "true")


def test_what_the_chats_spent_is_named_in_the_pages_language(
    project: Path, engine: str
) -> None:
    spent = {"runs": 1, "cost": 0.5, "money": "$0.50", "tokens": "1.2k", "worked": "3m"}
    wire = Wire(
        faked={
            "runs.usage": lambda _: {
                "result": {
                    "days_back": 30,
                    "days": [{"day": "2026-01-01", **spent}],
                    # The chats are summed as of the flow `chat`: a word of the page's.
                    "flows": [{"flow": "chat", **spent}, {"flow": "goal", **spent}],
                    "ended": {"done": 2},
                    "whole": {**spent, "runs": 2},
                }
            }
        }
    )
    with (
        served() as site,
        opened(site, engine=engine, locale="zh-TW", routed=wire.routes) as page,
    ):
        go(page, "/settings/usage")
        named = page.locator("[data-hmz=usage] tbody td:first-child a")
        expect(named).to_have_text(["聊天", "goal"])
        expect(named.first).to_have_attribute("title", "聊天")
        # Each opens Search on what it counts: the chats on their tab, a flow's epics.
        expect(named.first).to_have_attribute("href", "#/search?kind=chat")
        expect(named.last).to_have_attribute("href", "#/search?flow=goal")
        # Usage is one page of Settings, the daemon's; a folder's is in its own settings.
        nav = page.locator(".settings-nav a", has_text="用量")
        expect(nav).to_have_count(1)
        expect(nav).to_have_attribute("aria-current", "page")
        # A folder's lists them in that folder.
        go(page, f"/workspace/usage?workspace={project}")
        expect(page.locator("[data-hmz=workspace-name]")).to_have_text(project.name)
        expect(nav).to_have_attribute("aria-current", "page")
        expect(named.first).to_have_attribute(
            "href", re.compile(r"^#/search\?kind=chat&workspace=")
        )
        named.first.click()
        expect(page.locator("[data-hmz=search-filters]")).to_be_visible()


def test_a_settings_list_with_nothing_in_it_offers_what_adds_to_it(
    project: Path, engine: str
) -> None:
    """Said in place of the list, with the way to its form."""
    with served() as site, opened(site, engine=engine) as page:
        for name, said, button, field in (
            ("backup", "No backup target yet.", "Add target", "#backup-name"),
            ("runtimes", "No other runtime yet.", "Add runtime", "#runtime-name"),
        ):
            go(page, f"/settings/{name}")
            empty = page.locator(f"[data-hmz=settings-{name}] .empty")
            expect(empty.locator("strong")).to_have_text(said)
            # Nothing is written by it: the form under the list takes the keys.
            empty.get_by_role("button", name=button).click()
            expect(page.locator(field)).to_be_focused()
            expect(empty).to_be_visible()
        # Nothing spent yet: a chat is what spends.
        go(page, "/settings/usage")
        none = page.locator("[data-hmz=usage] .empty")
        expect(none.locator("strong")).to_have_text("Nothing ran in this range.")
        expect(none.get_by_role("link", name="New chat")).to_have_attribute(
            "href", "#/new/chat"
        )


def test_an_account_saved_or_made_says_so_until_it_is_answered(
    project: Path, engine: str
) -> None:
    way = {
        "name": "api-key",
        "about": "A key of its own.",
        "terminal": False,
        "asks": [{"env": "KEY", "about": "", "secret": True, "fixed": ""}],
    }
    accounts = {
        "accounts": [
            {
                "cli": "claude",
                "name": "work",
                "way": "api-key",
                "sets": ["KEY"],
                "models": [],
                "asked": None,
                "serves": [],
            }
        ],
        "backends": [{"cli": "claude", "ways": [way]}],
    }
    # What is saved or made is held; what the page reads beside it is answered at once.
    wire = Wire(
        faked={
            "accounts.list": lambda _: {"result": accounts},
            "accounts.correct": lambda _: None,
            "accounts.create": lambda _: None,
        }
    )
    with served() as site, opened(site, engine=engine, routed=wire.routes) as page:
        go(page, "/settings/accounts")
        page.locator("[data-hmz=account]").get_by_role("button", name="Edit").click()
        correct = page.locator("[data-hmz=correct-account]")
        correct.get_by_label("KEY").fill("new")
        correct.get_by_role("button", name="Save").click()
        saving = correct.get_by_role("button", name="Saving…")
        expect(saving).to_be_disabled()
        wire.answer(page, "accounts.correct", accounts)
        expect(saving).to_have_count(0)

        made = page.locator("[data-hmz=make-account]")
        made.get_by_role("button", name="Cancel").click()
        made.get_by_label("Name").fill("home")
        made.get_by_label("KEY").fill("other")
        made.get_by_role("button", name="Create").click()
        creating = made.get_by_role("button", name="Creating…")
        expect(creating).to_be_disabled()
        wire.answer(page, "accounts.create", accounts)
        expect(made.get_by_role("button", name="Create")).to_be_enabled()


def test_what_else_is_done_with_an_account_is_behind_more_options(
    project: Path, engine: str
) -> None:
    one = {
        "cli": "claude",
        "name": "work",
        "way": "api-key",
        "sets": ["KEY"],
        "models": [],
        "asked": None,
        "serves": ["pi"],
    }
    listed = {"accounts": [one], "backends": []}
    none = {**listed, "accounts": []}
    wire = Wire(
        faked={
            "accounts.list": lambda _: {"result": listed},
            "accounts.copy": lambda _: {"result": listed},
            "accounts.remove": lambda _: {"result": none},
        }
    )
    with served() as site, opened(site, engine=engine, routed=wire.routes) as page:
        go(page, "/settings/accounts")
        row = page.locator("[data-hmz=account]")
        more = row.get_by_role("button", name="More options")
        more.click()
        menu = page.get_by_role("menu")
        expect(menu.get_by_role("menuitem")).to_have_text(
            ["Refresh models", "Copy to Pi", "Remove"]
        )
        with toasted(page, "Copied to Pi"):
            menu.get_by_role("menuitem", name="Copy to Pi").click()
        ((copied),) = wire.params("accounts.copy")
        assert copied["into"] == "pi"

        # Removing asks first, in the row, on the safe answer: Escape takes the question back
        # and leaves Settings open.
        more.click()
        page.get_by_role("menuitem", name="Remove").click()
        asked = row.locator("[data-hmz=account-removing]")
        expect(asked).to_contain_text("Remove Claude Code · work, credentials and all?")
        expect(asked.get_by_role("button", name="Cancel")).to_be_focused()
        page.keyboard.press("Escape")
        expect(asked).to_have_count(0)
        expect(more).to_be_focused()
        assert wire.params("accounts.remove") == []

        more.click()
        page.get_by_role("menuitem", name="Remove").click()
        asked.get_by_role("button", name="Remove").click()
        expect(row).to_have_count(0)
        ((removed),) = wire.params("accounts.remove")
        assert (removed["cli"], removed["name"]) == ("claude", "work")


@pytest.mark.parametrize("called", ["Pi", "Pi Agent"])
def test_what_is_pressed_as_the_harnesses_are_named_again_is_done(
    project: Path, engine: str, called: str
) -> None:
    """Named as before or otherwise, the choice pressed on gets its click."""
    one = {
        "cli": "claude",
        "name": "work",
        "way": "api-key",
        "sets": ["KEY"],
        "models": [],
        "asked": None,
        "serves": ["pi"],
    }
    listed = {"accounts": [one], "backends": []}
    wire = Wire(
        faked={
            "accounts.list": lambda _: {"result": listed},
            "accounts.copy": lambda _: {"result": listed},
        }
    )
    with served() as site, opened(site, engine=engine, routed=wire.routes) as page:
        go(page, "/settings/accounts")
        page.locator("[data-hmz=account]").get_by_role(
            "button", name="More options"
        ).click()
        item = page.get_by_role("menuitem", name="Copy to Pi")
        settled(item)
        item.hover()
        named: dict[str, object] = {"id": "pi", "name": called, "aliases": []}
        wire.faked["harnessdrivers.list"] = lambda _: {
            "result": {"harness_drivers": [named]}
        }
        page.mouse.down()
        page.evaluate(
            "import('/pickers.js').then((pickers) => pickers.readHarnesses())"
        )
        expect(page.get_by_role("menuitem", name=f"Copy to {called}")).to_have_count(1)
        page.mouse.up()
        # The choice closes the menu as it is made.
        expect(page.get_by_role("menu")).to_have_count(0)


def test_the_daemons_own_machine_is_first_of_the_runtimes_and_cannot_be_changed(
    project: Path, engine: str
) -> None:
    """Always there, with nothing to press."""
    with served() as site, opened(site, engine=engine) as page:
        go(page, "/settings/runtimes")
        listing = page.locator("[data-hmz=runtimes]")
        local = listing.locator("[data-hmz=runtime-local]")
        expect(local.locator("b")).to_have_text("This machine")
        expect(local.locator(".chip")).to_have_text("Built in")
        expect(local.locator("[data-hmz=runtime-local-has]")).to_contain_text(
            socket.gethostname()
        )
        expect(local).to_contain_text("Chats and epics run here")
        expect(local.locator("button, a, input, select")).to_have_count(0)
        # None written down is none other, not none.
        expect(listing.locator(".empty strong")).to_have_text("No other runtime yet.")

        # One written down stands under it, and it is still there.
        page.evaluate(
            "async () => (await import('/api.js')).call('runtimes.set',"
            " {driver: 'ssh', name: 'gpu', config: {host: 'gpu.lab'}})"
        )
        go(page, "/settings/general")
        go(page, "/settings/runtimes")
        expect(listing.locator("[data-hmz=runtime]")).to_have_count(1)
        expect(listing.locator(".empty")).to_have_count(0)
        # Its driver by the name the form picks it by, and how it was made.
        expect(listing.locator("[data-hmz=runtime] td").first).to_have_text("SSH host")
        expect(listing.locator("[data-hmz=runtime]")).to_contain_text("typed")
        expect(local.locator("b")).to_have_text("This machine")
        first = page.evaluate(
            "() => document.querySelector('[data-hmz=runtimes] :is("
            "[data-hmz=runtime-local], table)').dataset.hmz"
        )
        assert first == "runtime-local"


def test_a_runtime_falls_back_to_one_picked_of_any_driver_and_is_saved(
    project: Path, engine: str
) -> None:
    """What is picked is `<driver>:<name>`, and saved."""
    wire = Wire()
    with served() as site, opened(site, engine=engine, routed=wire.routes) as page:
        for driver, name, fields in (
            ("ssh", "gpu", "{host: 'gpu.lab'}"),
            ("ssh", "spare", "{host: 'spare.lab'}"),
            ("docker", "box", "{}"),
        ):
            page.evaluate(
                "async () => (await import('/api.js')).call('runtimes.set',"
                f" {{driver: '{driver}', name: '{name}', config: {fields}}})"
            )
        go(page, "/settings/runtimes")
        row = page.locator("[data-hmz=runtime]").filter(has_text="gpu.lab")
        row.get_by_role("button", name="Edit").click()
        editor = page.locator(".list-editor").filter(
            has=page.locator("#runtime-fallback")
        )
        editor.get_by_role("button", name="Add").click()
        picked = editor.locator("select")
        # Every other runtime, another driver's among them, and never itself: by driver,
        # then by name, as the daemon lists them.
        expect(picked.locator("option")).to_have_text(["docker:box", "ssh:spare"])
        picked.select_option("docker:box")
        page.locator("[data-hmz=write-runtime]").get_by_role(
            "button", name="Save", exact=True
        ).click()
        expect(page.locator("#runtime-name")).to_have_value("")
        saved = wire.params("machines.set")[-1]
        assert saved["fallback"] == ["docker:box"]
        kept_as = page.evaluate(
            "async () => (await (await import('/api.js')).call('runtimes.list'))"
            ".runtimes.find((one) => one.name === 'gpu').fallback"
        )
        assert kept_as == ["docker:box"]


def test_a_runtime_is_written_on_the_form_its_drivers_schema_draws(
    project: Path, engine: str, tmp_path: Path
) -> None:
    """Docker's fields as its Config declares them, written down as the old form wrote them."""
    wire = Wire()
    with served() as site, opened(site, engine=engine, routed=wire.routes) as page:
        go(page, "/settings/runtimes")
        page.locator("[data-hmz=runtime-add]").click()
        form = page.locator("[data-hmz=write-runtime]")
        form.locator("#runtime-driver").select_option("docker")
        form.locator("#runtime-name").fill("box")
        fields = form.locator("[data-hmz=runtime-fields] [data-field]")
        # In the order its schema says, each called what its hints call it.
        expect(fields.first.locator("label")).to_have_text("Endpoint")
        expect(form.locator("#runtime-endpoint")).to_have_value("local")
        expect(form.locator("label[for=runtime-container]")).to_have_text(
            "Running container"
        )
        form.locator("#runtime-memory").fill("16")
        gpus = form.locator("[data-field=gpus]")
        gpus.get_by_role("button", name="Add").click()
        gpus.locator("input").fill("0")
        form.get_by_role("button", name="Add", exact=True).last.click()
        row = page.locator("[data-hmz=runtime][data-name=box]")
        expect(row).to_contain_text("Memory 16 GiB")
        expect(row.locator("td").first).to_have_text("Docker container")
        saved = wire.params("machines.set")[-1]
        assert saved["config"]["memory"] == 16 * 2**30
        assert saved["config"]["gpus"] == ["0"]
        # Every field the form has, as the form before it wrote each: the same settings.
        written = (
            Path(os.environ["XDG_CONFIG_HOME"]) / "hmz" / "settings.toml"
        ).read_text()
        assert written.split("[machines.docker.box]\n", 1)[1].split("\n\n")[
            0
        ].strip() == (
            'endpoint = "local"\ntls_dir = ""\ncontainer = ""\nexec_user = ""\n'
            'exec_env = []\nexec_wrapper = []\nimage = ""\nruntime = ""\n'
            'run_args = []\nname_prefix = ""\ncpus = 0\nmemory = 17179869184\n'
            'gpus = ["0"]\ngpu_memory = 0\nmax_containers = 0\nfallback = []'
        )

        # What its Config refuses is said under the field it is of.
        row.get_by_role("button", name="Edit").click()
        form.locator("#runtime-cpus").fill("")
        page.evaluate(
            "() => { const one = document.querySelector('#runtime-cpus');"
            " one.type = 'text'; one.value = 'many' }"
        )
        form.get_by_role("button", name="Save", exact=True).click()
        expect(form.locator("[data-field=cpus] [data-hmz=field-error]")).to_have_text(
            "Write a number."
        )


#: A driver of the user's own, installed from a project: a field of every kind.
_TOY_TOML = """format = "0"
type = "env-driver"
id = "toy"
name = "Toy cloud"
description = "Machines of a cloud that is not there."

[driver]
object = "toy_driver:Toy"
env-mixins = ["cpu"]
pool = "compute"
"""

_TOY = """
from typing import Literal

from pydantic import Field, field_validator

from hmz.envdrivers import Check, Config, EnvUnavailable, hints


class ToyConfig(Config):
    region: str = Field(default="", json_schema_extra=hints(label="Region", order=0))
    slots: int = Field(default=2, ge=0, json_schema_extra=hints(label="Slots", order=1))
    fast: bool = Field(default=False, json_schema_extra=hints(label="Fast", order=2))
    tier: Literal["small", "large"] = Field(
        default="small", json_schema_extra=hints(label="Tier", order=3)
    )
    token: str = Field(
        default="", json_schema_extra=hints(label="Token", order=4, secret=True)
    )

    @field_validator("region")
    @classmethod
    def _somewhere(cls, region: str) -> str:
        if region == "nowhere":
            raise ValueError("there is no such region")
        return region


class Toy:
    config = ToyConfig

    async def open(self, config, req):
        raise EnvUnavailable("a toy opens nothing")

    async def close(self, sandbox):
        return None

    async def check(self, config):
        return Check(ok=True, message="here", details={"version": f"toy {config.tier}"})
"""


def _toy(at: Path, id_: str = "toy") -> Path:
    """Writes the toy driver's package, under `id_`."""
    at.mkdir(parents=True)
    (at / "hmz.toml").write_text(_TOY_TOML.replace('id = "toy"', f'id = "{id_}"'))
    (at / "toy_driver.py").write_text(_TOY)
    return at


def test_a_runtime_of_a_driver_of_the_users_own_is_written_and_checked(
    project: Path, engine: str, tmp_path: Path
) -> None:
    """A driver hmz never shipped: called what it calls itself, its form its Config's."""
    with Client.local() as client:
        client.envdrivers.install(str(_toy(project / ".hmz" / "envdrivers" / "toy")))
    wire = Wire()
    with served() as site, opened(site, engine=engine, routed=wire.routes) as page:
        go(page, "/settings/runtimes")
        form = page.locator("[data-hmz=write-runtime]")
        form.locator("#runtime-driver").select_option(label="Toy cloud")
        expect(form.locator("[data-hmz=runtime-driver-about]")).to_have_text(
            "Machines of a cloud that is not there."
        )
        expect(form.locator("[data-hmz=runtime-fields] label")).to_have_text(
            ["Region", "Slots", "Fast", "Tier", "Token"]
        )
        expect(form.locator("#runtime-slots")).to_have_value("2")
        expect(form.locator("#runtime-token")).to_have_attribute("type", "password")
        expect(form.locator("#runtime-tier option")).to_have_text(["small", "large"])
        form.locator("#runtime-name").fill("cloud")
        form.locator("#runtime-region").fill("nowhere")
        form.locator("#runtime-fast").check()
        form.locator("#runtime-tier").select_option("large")
        form.locator("#runtime-token").fill("s3cret")
        add = form.get_by_role("button", name="Add", exact=True).last
        add.click()
        # Its Config's own words, under the field they are of.
        expect(
            form.locator("[data-field=region] [data-hmz=field-error]")
        ).to_contain_text("there is no such region")
        form.locator("#runtime-region").fill("north")
        add.click()
        row = page.locator("[data-hmz=runtime][data-name=cloud]")
        expect(row.locator("td").first).to_have_text("Toy cloud")
        expect(row).to_contain_text("Region north")
        expect(row).not_to_contain_text("s3cret")
        assert wire.params("machines.set")[-1]["config"] == {
            "region": "north",
            "slots": 2,
            "fast": True,
            "tier": "large",
            "token": "s3cret",
        }
        row.get_by_role("button", name="Check").click()
        expect(row.locator("[data-hmz=check-said]")).to_contain_text("toy large")

        # A secret is never shown back, and kept where it is not typed again.
        row.get_by_role("button", name="Edit").click()
        expect(form.locator("#runtime-token")).to_have_value("")
        form.locator("#runtime-slots").fill("5")
        form.get_by_role("button", name="Save", exact=True).click()
        expect(row).to_contain_text("Slots 5")
        assert wire.params("machines.set")[-1]["config"]["token"] == "s3cret"


def test_runtimes_a_driver_finds_are_brought_in(
    project: Path, engine: str, tmp_path: Path
) -> None:
    """The hosts of an ssh config, as the ssh driver finds them, each brought in as found."""
    config = tmp_path / "ssh_config"
    config.write_text(
        "Host gpu1\n  HostName gpu1.example\n  User ann\n\n"
        "Host gpu2\n  HostName gpu2.example\n"
    )
    wire = Wire()
    with served() as site, opened(site, engine=engine, routed=wire.routes) as page:
        go(page, "/settings/runtimes")
        finding = page.locator("[data-hmz=discover-runtimes]")
        expect(finding.locator("#discover-driver option")).to_have_text(["SSH host"])
        finding.locator("#discover-source").fill(str(config))
        finding.get_by_role("button", name="Find").click()
        found = finding.locator("[data-hmz=discovered-one]")
        expect(found).to_have_count(2)
        expect(found.locator("b")).to_have_text(["gpu1", "gpu2"])
        found.first.locator("input[type=checkbox]").check()
        finding.get_by_role("button", name="Add picked").click()
        row = page.locator("[data-hmz=runtime][data-name=gpu1]")
        expect(row).to_contain_text("imported")
        expect(found.first.locator("input[type=checkbox]")).to_be_disabled()
        assert not [
            one for one, _ in wire.calls if one in ("runtimes.hosts", "runtimes.import")
        ]

        # Or opened on the form, to be changed first.
        found.nth(1).get_by_role("button", name="Edit first").click()
        form = page.locator("[data-hmz=write-runtime]")
        expect(form.locator("#runtime-name")).to_have_value("gpu2")
        expect(form.locator("#runtime-alias")).to_have_value("gpu2")


def test_env_drivers_are_listed_installed_and_removed(
    project: Path, engine: str, tmp_path: Path
) -> None:
    """Every driver with where it came from; one installed from a directory, then removed."""
    source = _toy(tmp_path / "toy-src", "toy2")
    with served() as site, opened(site, engine=engine) as page:
        go(page, "/settings/env-drivers")
        listing = page.locator("[data-hmz=env-drivers]")
        docker = listing.locator("[data-hmz=env-driver][data-id=docker]")
        expect(docker).to_contain_text("Built in")
        expect(docker).to_contain_text("accelerated")
        expect(docker.get_by_role("button", name="Remove")).to_have_count(0)
        installing = page.locator("[data-hmz=install-env-driver]")
        expect(installing.locator("[data-hmz=install-runs]")).to_contain_text(
            "Install only what you trust."
        )
        installing.locator("#env-driver-source").fill(str(source))
        installing.get_by_role("button", name="Install").click()
        toy = listing.locator("[data-hmz=env-driver][data-id=toy2]")
        expect(toy).to_contain_text("Toy cloud")
        expect(toy).to_contain_text("Installed")
        expect(toy).to_contain_text("compute")
        expect(toy.locator("[data-hmz=env-driver-error]")).to_have_count(0)
        toy.get_by_role("button", name="Remove").click()
        page.get_by_role("button", name="Remove").last.click()
        expect(toy).to_have_count(0)


def _heading(page: Page, path: Path | str) -> Locator:
    """The heading of a folder in the sidebar, pointed at so that its buttons are drawn."""
    head = page.locator(f"[data-hmz=workspace][data-path='{path}'] .side-folder")
    head.hover()
    return head


def test_a_workspace_has_settings_of_its_own_opened_from_its_folder(
    project: Path, engine: str, tmp_path: Path
) -> None:
    """A workspace has settings of its own, opened from its folder."""
    other = tmp_path / "elsewhere"
    other.mkdir()
    wire = Wire()
    with served() as site, opened(site, engine=engine, routed=wire.routes) as page:
        page.evaluate(
            "async (workspace) => (await import('/api.js')).call('workspaces.add',"
            " {workspace})",
            str(other),
        )
        # Settings holds no page of a workspace, and nothing in it picks one.
        go(page, "/settings/general")
        nav = page.locator(".settings-nav")
        expect(nav.locator(".settings-group")).to_have_text(["App", "Daemon"])
        expect(nav.locator("a")).not_to_contain_text(["Setup"])
        expect(nav.locator("a")).not_to_contain_text(["Archived chats"])
        expect(nav.get_by_role("link", name="Usage")).to_have_count(1)
        expect(page.locator(".dialog select[aria-label=Workspace]")).to_have_count(0)
        page.keyboard.press("Escape")
        expect(page.locator("[data-hmz=dialog-settings]")).to_have_count(0)

        # `Group and sort` on a folder's heading ends with that folder's settings.
        _heading(page, other).locator("[data-hmz=list-menu-open]").click()
        page.locator("[data-hmz=list-menu] [data-hmz=workspace-settings]").click()
        dialog = page.locator("[data-hmz=dialog-workspace]")
        expect(dialog).to_be_visible()
        expect(dialog).to_have_attribute(
            "aria-label", f"Workspace settings: {other.name}"
        )
        assert "#/workspace/setup?workspace=" in page.url
        nav = dialog.locator(".settings-nav")
        expect(nav.locator("h2")).to_have_text("Workspace settings")
        expect(nav.locator("a")).to_have_text(["Setup", "Usage", "Archived chats"])
        expect(nav.locator("a[aria-current=page]")).to_have_text("Setup")
        # The folder it was opened for is its subject, said and never picked.
        of = dialog.locator("[data-hmz=workspace-of]")
        expect(of.locator("[data-hmz=workspace-name]")).to_have_text(other.name)
        expect(of.locator(".path")).to_have_attribute("data-path", str(other))
        expect(dialog.locator("select")).to_have_count(0)
        expect(of.locator("button, a, input")).to_have_count(0)
        expect(dialog.locator("[data-hmz=workspace-setup] dt")).to_have_text(
            ["default flow", "configured"]
        )
        assert wire.params("settings.get")[-1] == {"workspace": str(other)}

        # Each page opens the others on the same folder.
        nav.get_by_role("link", name="Archived chats").click()
        expect(of.locator("[data-hmz=workspace-name]")).to_have_text(other.name)
        expect(page.locator("[data-hmz=archived-chats] .empty strong")).to_have_text(
            "No archived chats."
        )
        nav.get_by_role("link", name="Usage").click()
        expect(of.locator("[data-hmz=workspace-name]")).to_have_text(other.name)
        expect(page.locator("[data-hmz=usage] .panel").first).to_be_visible()
        assert "#/workspace/usage?" in page.url
        assert wire.params("runs.usage")[-1]["workspace"] == str(other)
        expect(nav.locator("a[aria-current=page]")).to_have_text("Usage")
        # A range picked stays in the address, with the folder.
        page.get_by_role("button", name="7d").click()
        expect(page).to_have_url(re.compile(r"workspace=.*&days=7$"))
        # Closed, the page is where it was before the first of them opened.
        page.keyboard.press("Escape")
        expect(dialog).to_have_count(0)

        # The folder's own menu offers the same, and its usage.
        _heading(page, project).click(button="right")
        labels = page.locator(".popover.context .choice-label")
        expect(labels).to_contain_text(["Workspace settings", "Usage"])
        page.get_by_role("menuitem", name="Workspace settings").click()
        expect(of.locator("[data-hmz=workspace-name]")).to_have_text(project.name)
        expect(nav.locator("a[aria-current=page]")).to_have_text("Setup")
        page.keyboard.press("Escape")
        expect(dialog).to_have_count(0)
        _heading(page, project).click(button="right")
        page.get_by_role("menuitem", name="Usage").click()
        expect(of.locator("[data-hmz=workspace-name]")).to_have_text(project.name)
        expect(nav.locator("a[aria-current=page]")).to_have_text("Usage")
        page.keyboard.press("Escape")

        # A directory gone is said beside the folder's name.
        expect(dialog).to_have_count(0)
        other.rmdir()
        go(page, f"/workspace/setup?workspace={other}")
        expect(of.locator("[data-hmz=workspace-missing]")).to_have_text("Missing")
        page.keyboard.press("Escape")
        expect(dialog).to_have_count(0)

        # The addresses these pages had in Settings open the folder's own settings.
        go(page, f"/settings/workspace-usage?workspace={project}&days=90")
        expect(dialog).to_be_visible()
        expect(of.locator("[data-hmz=workspace-name]")).to_have_text(project.name)
        expect(page).to_have_url(re.compile(r"#/workspace/usage\?workspace=.*days=90"))
        expect(page.get_by_role("button", name="90d", exact=True)).to_have_attribute(
            "aria-pressed", "true"
        )
        go(page, "/settings/general")
        # With no folder named, the one offered first.
        go(page, "/settings/workspace")
        expect(of.locator("[data-hmz=workspace-name]")).to_have_text(project.name)
        expect(nav.locator("a[aria-current=page]")).to_have_text("Setup")
        expect(page).to_have_url(re.compile(r"#/workspace/setup\?workspace="))

        # A daemon with no folder has those of `No folder` alone: its archived chats.
        wire.faked["workspaces.list"] = lambda _: {
            "result": {"here": "", "workspaces": []}
        }
        go(page, "/settings/general")
        go(page, "/settings/workspace")
        expect(of.locator("[data-hmz=workspace-name]")).to_have_text("No folder")
        expect(of.locator(".path")).to_have_count(0)
        expect(nav.locator("a")).to_have_text(["Archived chats"])
        expect(page.locator("[data-hmz=archived-chats] .empty strong")).to_have_text(
            "No archived chats."
        )


def test_no_daemon_is_chosen_but_at_the_foot_of_the_sidebar_and_under_daemons(
    project: Path, engine: str
) -> None:
    """Every view and every page, walked."""
    #: What would choose a daemon: a control named for one, or a list of them.
    chooser = (
        "select[aria-label=Daemon], [data-hmz=settings-daemon], [data-hmz=daemon],"
        " [data-hmz=setup-daemon], [role=menu][aria-label=Daemon],"
        " button[aria-label^='Daemon:'], [data-daemon]"
    )
    with served() as site, opened(site, engine=engine) as page:
        kept(page, _BOX)
        # The two places: the menu of the daemon bar, and Daemons of Settings.
        page.locator("[data-hmz=daemon-bar]").click()
        page.locator("[data-hmz=daemon-picker]").get_by_role(
            "menuitem", name="Daemon"
        ).hover()
        expect(page.locator("[data-hmz=daemons] .choice-label")).to_have_text(
            ["Local", "box", "Manage"]
        )
        page.keyboard.press("Escape")
        page.keyboard.press("Escape")
        go(page, "/settings/daemons")
        expect(page.locator("[data-hmz=daemon-use]")).to_have_count(1)
        page.keyboard.press("Escape")
        expect(page.locator(".overlay .dialog")).to_have_count(0)

        views = ["/new", "/new/chat", "/flows", "/envs", "/search"]
        pages = [
            f"/settings/{one}"
            for one in (
                "themes",
                "notifications",
                "language",
                "general",
                "accounts",
                "nous",
                "runtimes",
                "backup",
                "usage",
            )
        ]
        folder = [
            f"/workspace/{one}?workspace={project}"
            for one in ("setup", "usage", "archived")
        ]
        for address in (*views, *pages, *folder, "/workspace/archived?scratch=1"):
            go(page, address)
            page.wait_for_timeout(300)
            scope = ".dialog" if page.locator(".overlay .dialog").count() else "#page"
            found = page.locator(scope).locator(chooser)
            assert found.count() == 0, f"{address} offers a daemon"
            # Every control it holds, opened: none lists the daemons this browser keeps.
            for name in ("Local", "box"):
                options = page.locator(scope).locator("option", has_text=name)
                assert options.count() == 0, f"{address} offers {name}"
            if address in pages[3:]:
                expect(page.locator("[data-hmz=settings-of]")).to_have_text(
                    "DaemonLocal"
                )
            page.keyboard.press("Escape")
            expect(page.locator(".overlay .dialog")).to_have_count(0)

        # The box of a new epic and of a new chat: none of its chips or menus names one.
        for address in ("/new", "/new/chat"):
            go(page, address)
            for chip in page.locator("#page .chip-btn:visible").all():
                assert not (chip.get_attribute("aria-label") or "").startswith("Daemon")
