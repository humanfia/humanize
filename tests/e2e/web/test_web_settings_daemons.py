"""Settings, per daemon.

The app's own pages apart from a daemon's, which daemon those read and write -- the one the
page shows, switched under Daemons -- and what a page holds copied to several daemons at once.

`gpu` is another machine's daemon, real and reached with a secret it made, through `/dial`;
`lab` is kept, but nothing answers where it is reached, as a daemon that is not up.

Then the New daemon form, on each carrier, with what is said beside it, and what stands under
Local's line: its secrets. TCP and P2P with `gpu`'s secret; a Host of the ssh config against the
real ssh config of the test's home; Custom with what Local answers of the ssh config faked on its
wire; and Local's secrets with what it answers of them faked there too.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest
from playwright.sync_api import expect

from tests.e2e.web.doubles_browser import (
    ENGINES,
    Wire,
    another,
    go,
    kept,
    opened,
)
from tests.support.doubles_core import install
from tests.support.doubles_web import served

if TYPE_CHECKING:
    from pathlib import Path

    from playwright.sync_api import Locator, Page

pytestmark = pytest.mark.parametrize("engine", ENGINES)

#: A daemon kept, with a secret, whose route nothing listens on.
_LAB = {"name": "lab", "routes": ["tcp://127.0.0.1:9"], "secret": "lab"}


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, asking: None) -> Path:
    """The stand-in `claude` alone on PATH, asked what it runs, and a project to serve."""
    return install(tmp_path, monkeypatch)


def _settings(page: Page, on: str) -> dict[str, Any]:
    """What a daemon's settings are now, as the page reads them."""
    return page.evaluate(
        "async (on) => (await import('/api.js')).call('settings.get', {}, { on })", on
    )


def _kept(page: Page) -> list[dict[str, Any]]:
    """Every remote daemon this browser keeps."""
    return page.evaluate("async () => (await import('/api.js')).daemons.list()")


def test_the_app_and_the_daemon_are_set_apart(project: Path, engine: str) -> None:
    with served() as site, opened(site, engine=engine) as page:
        go(page, "/settings/general")
        nav = page.locator(".settings-nav")
        expect(nav.locator(".settings-group")).to_have_text(["App", "Daemon"])
        expect(nav.locator("a:visible").first).to_have_text("Themes")
        expect(nav.locator("a:visible")).to_have_text(
            [
                "Themes",
                "Daemons",
                "Notifications",
                "Language",
                "General",
                "Accounts",
                "Nous",
                "Runtimes",
                "Env drivers",
                "Backup",
                "Usage",
            ]
        )
        # Whose the page is, said and not picked: a line of words, with nothing to press.
        of = page.locator("[data-hmz=settings-of]")
        expect(of).to_have_text("DaemonLocal")
        expect(of.locator("select, button, a, input")).to_have_count(0)
        expect(page.get_by_label("Daemon", exact=True)).to_have_count(0)
        go(page, "/settings/themes")
        expect(page.locator("[data-hmz=settings-of]")).to_have_count(0)


def test_the_daemon_shown_is_the_one_read_and_written_and_is_switched_under_daemons(
    project: Path, tmp_path: Path, engine: str
) -> None:
    """The daemon shown is the one Settings reads and writes, and `Switch` changes it there."""
    with (
        another(tmp_path) as gpu,
        served() as site,
        opened(site, engine=engine) as page,
    ):
        kept(page, gpu.entry("gpu"), _LAB)
        go(page, "/settings/daemons")
        rows = page.locator("[data-hmz=daemon]")
        expect(rows).to_have_count(3)
        local, remote, lab = (rows.nth(at) for at in range(3))
        # The one shown is said on its line; every other is switched to from its own.
        expect(local.locator("[data-hmz=daemon-current]")).to_have_text("Current")
        expect(local.locator("[data-hmz=daemon-use]")).to_have_count(0)
        expect(remote.locator("[data-hmz=daemon-current]")).to_have_count(0)
        expect(remote.locator("[data-hmz=daemon-use]")).to_have_text("Switch")
        expect(lab.locator("[data-hmz=daemon-use]")).to_have_text("Switch")

        remote.locator("[data-hmz=daemon-use]").click()
        # The whole page is gpu's, and Settings stays open on Daemons.
        expect(page.locator("[data-hmz=daemon-name]")).to_have_text("gpu")
        expect(page.locator("[data-hmz=settings-daemons]")).to_be_visible()
        assert page.url.endswith("#/@gpu/settings/daemons")
        rows = page.locator("[data-hmz=daemon]")
        expect(rows.nth(1).locator("[data-hmz=daemon-current]")).to_have_text("Current")
        expect(rows.nth(0).locator("[data-hmz=daemon-use]")).to_have_text("Switch")

        # Its pages are gpu's now: said over them, read from it and written to it.
        page.locator(".settings-nav a", has_text="General").click()
        expect(page.locator("[data-hmz=settings-of] b")).to_have_text("gpu")
        expect(page.locator("[data-hmz=harness-sessions]")).to_be_visible()
        page.locator("[data-hmz=settings-general] input[type=checkbox]").first.check()
        page.get_by_role("button", name="Save").click()
        expect(page.get_by_role("button", name="Saved")).to_be_visible()
        assert _settings(page, "gpu")["details"] is True
        assert _settings(page, "local")["details"] is False

        # Closed, the page is still gpu's: it never goes back to the daemon left.
        page.keyboard.press("Escape")
        expect(page.locator("[data-hmz=dialog-settings]")).to_have_count(0)
        expect(page.locator("[data-hmz=daemon-name]")).to_have_text("gpu")
        expect(page.locator("div[data-hmz=new-chat]")).to_be_visible()
        assert "#/@gpu/new/chat" in page.url

        # An address that names a daemon in its query is that daemon's page as a whole.
        go(page, "/settings/backup?daemon=local")
        expect(page.locator("[data-hmz=backups] h2")).to_have_text("Targets")
        expect(page.locator("[data-hmz=daemon-name]")).to_have_text("Local")
        expect(page.locator("[data-hmz=settings-of] b")).to_have_text("Local")
        assert page.url.endswith("#/settings/backup")

        # One that is not up is said to be unavailable, with its state.
        go(page, "/settings/backup?daemon=lab")
        expect(page.locator("[data-hmz=daemon-name]")).to_have_text("lab")
        expect(page.locator("[data-hmz=settings-backup] .error")).to_contain_text(
            "lab is unavailable, failed"
        )
        assert page.url.endswith("#/@lab/settings/backup")


def test_batch_apply_sends_the_page_to_each_daemon_ticked(
    project: Path, tmp_path: Path, engine: str
) -> None:
    with (
        another(tmp_path) as gpu,
        served() as site,
        opened(site, engine=engine) as page,
    ):
        kept(page, gpu.entry("gpu"), _LAB)
        go(page, "/settings/general")
        page.locator("[data-hmz=settings-general] input[type=checkbox]").first.check()
        page.locator("[data-hmz=batch-apply]").click()
        dialog = page.locator("[data-hmz=batch-dialog]")
        expect(dialog.locator("label.check")).to_have_text(["All", "gpu", "lab"])
        dialog.locator("[data-hmz=batch-all]").check()
        dialog.locator("[data-hmz=batch-go]").click()

        results = dialog.locator("[data-hmz=batch-result]")
        expect(results.and_(page.locator("[data-daemon=gpu]"))).to_contain_text(
            "Applied"
        )
        expect(results.and_(page.locator("[data-daemon=lab]"))).to_contain_text(
            "lab is unavailable"
        )
        assert _settings(page, "gpu")["details"] is True

        # Closed, it leaves Settings open; nothing was written on Local.
        page.keyboard.press("Escape")
        expect(dialog).to_have_count(0)
        expect(page.locator("[data-hmz=settings-general]")).to_be_visible()
        assert _settings(page, "local")["details"] is False

        # A press beside it closes it as Escape does, and Settings stays.
        page.locator("[data-hmz=batch-apply]").click()
        expect(dialog).to_be_visible()
        page.mouse.click(4, 4)
        expect(dialog).to_have_count(0)
        expect(page.locator("[data-hmz=settings-general]")).to_be_visible()


def test_accounts_keep_their_secrets_on_their_daemon(
    project: Path, engine: str
) -> None:
    with served() as site, opened(site, engine=engine) as page:
        go(page, "/settings/accounts")
        expect(page.locator("[data-hmz=batch-apply]")).to_be_disabled()
        expect(page.locator("[data-hmz=batch-off]")).to_have_text("Secrets stay put")
        go(page, "/settings/usage")
        expect(page.locator("[data-hmz=usage] .panel").first).to_be_visible()
        expect(page.locator("[data-hmz=batch-apply]")).to_have_count(0)


def test_settings_fit_a_phone(project: Path, engine: str) -> None:
    with served() as site, opened(site, engine=engine, width=390, height=800) as page:
        kept(page, _LAB)
        go(page, "/settings/runtimes")
        expect(page.locator("[data-hmz=settings-of]")).to_be_visible()
        page.locator("[data-hmz=batch-apply]").click()
        dialog = page.locator("[data-hmz=batch-dialog]")
        expect(dialog).to_be_visible()
        box = dialog.bounding_box()
        assert box
        assert box["x"] >= 0
        assert box["x"] + box["width"] <= 390


def _pressed(form: Locator, group: str) -> Locator:
    return form.locator(f"[data-hmz={group}] button[aria-pressed=true]")


def test_a_daemon_is_reached_over_tcp_and_p2p_with_its_secret(
    project: Path, tmp_path: Path, engine: str
) -> None:
    with (
        another(tmp_path) as gpu,
        served() as site,
        opened(site, engine=engine) as page,
    ):
        go(page, "/settings/daemons")
        form = page.locator("[data-hmz=write-daemon]")
        # The carriers stand side by side, with nothing under them.
        kinds = form.locator("[data-hmz=daemon-kind]")
        expect(kinds.locator("button")).to_have_text(["SSH", "TCP", "P2P"])
        expect(_pressed(form, "daemon-kind")).to_have_text("SSH")
        # Beside the form, what the carrier chosen is and what the other machine needs for it.
        about = form.locator("[data-hmz=daemon-about]")
        expect(about.locator("h3")).to_have_text("Reach over SSH")
        kinds.get_by_role("button", name="P2P", exact=True).click()
        expect(about.locator("h3")).to_have_text("Reach over P2P")
        expect(form.locator("#daemon-address")).to_have_count(0)
        kinds.get_by_role("button", name="TCP", exact=True).click()
        expect(about.locator("h3")).to_have_text("Reach over TCP")
        expect(about).to_contain_text("hmz secret create")
        # With only Local, the page says so, and what its secrets are.
        expect(page.locator("[data-hmz=daemons-none]")).to_contain_text("Only Local")
        expect(page.locator("[data-hmz=daemons-about]")).to_contain_text(
            "Under Local are its secrets"
        )
        form.get_by_label("Name").fill("gpu")
        form.locator("#daemon-address").fill(f"127.0.0.1:{gpu.port}")
        add = form.get_by_role("button", name="Add", exact=True)
        add.click()
        expect(form.locator(".error")).to_have_text(
            f"tcp://127.0.0.1:{gpu.port} needs the secret of the daemon it reaches."
        )
        # A secret is typed as a password is, never shown, and read as one is read.
        secret = form.locator("#daemon-secret")
        expect(secret).to_have_attribute("type", "password")
        secret.fill("not-a-secret")
        add.click()
        expect(form.locator(".error")).to_have_text("That is not a secret.")
        assert _kept(page) == []
        secret.fill(gpu.secret.upper().replace("-", " "))
        add.click()
        row = page.locator("[data-hmz=daemon][data-name=gpu]")
        expect(row.locator("[data-hmz=daemon-via]")).to_have_text("TCP")
        expect(row).to_contain_text(f"tcp://127.0.0.1:{gpu.port}")
        assert _kept(page) == [gpu.entry("gpu")]
        expect(page.locator("[data-hmz=daemons-none]")).to_have_count(0)

        # Reached with its secret, it offers no Connect; Local, up from the start, never did.
        row.get_by_role("button", name="Connect").click()
        expect(row.locator("[data-hmz=daemon-state]")).to_contain_text("up")
        expect(row.get_by_role("button", name="Connect")).to_have_count(0)
        local = page.locator("[data-hmz=daemon][data-name=local]")
        expect(local.get_by_role("button", name="Connect")).to_have_count(0)
        # A remote daemon has nothing of its own under its line.
        expect(page.locator("[data-hmz=daemon-own][data-name=gpu]")).to_have_count(0)

        # Edited, its secret is kept where none is typed, and P2P is tried after TCP.
        row.get_by_role("button", name="Edit").click()
        expect(_pressed(form, "daemon-kind")).to_have_text("TCP")
        expect(form.locator("#daemon-secret")).to_have_value("")
        routes = form.locator("[data-hmz=route-editor]")
        form.get_by_role("button", name="Add", exact=True).first.click()
        routes.locator("input").last.fill("p2p")
        form.get_by_role("button", name="Save", exact=True).click()
        expect(row).to_contain_text("p2p")
        assert _kept(page) == [
            {**gpu.entry("gpu"), "routes": [f"tcp://127.0.0.1:{gpu.port}", "p2p"]}
        ]

        # A P2P daemon is its secret alone.
        kinds.get_by_role("button", name="P2P", exact=True).click()
        form.get_by_label("Name").fill("far")
        form.locator("#daemon-secret").fill(gpu.secret)
        form.get_by_role("button", name="Add", exact=True).last.click()
        far = page.locator("[data-hmz=daemon][data-name=far]")
        expect(far.locator("[data-hmz=daemon-via]")).to_have_text("P2P")
        (kept_as,) = [one for one in _kept(page) if one["name"] == "far"]
        assert kept_as == {
            "name": "far",
            "routes": ["p2p"],
            "secret": gpu.secret,
        }


class _Secrets:
    """Local's secrets, as its wire answers them; each made, rotated and revoked."""

    def __init__(self) -> None:
        self.kept: dict[str, dict[str, Any]] = {
            "laptop": {"name": "laptop", "created": 1.7e9, "used": None}
        }
        self.made = 0

    def _list(self, _params: dict[str, Any]) -> dict[str, Any]:
        return {"result": list(self.kept.values())}

    def _new(self, params: dict[str, Any]) -> dict[str, Any]:
        self.made += 1
        name = params["name"]
        self.kept[name] = {"name": name, "created": 1.8e9, "used": None}
        return {
            "result": {
                "name": name,
                "secret": f"{self.made}aaa-" + "-".join(["bbbb"] * 7),
            }
        }

    def _revoke(self, params: dict[str, Any]) -> dict[str, Any]:
        del self.kept[params["name"]]
        return {"result": {}}

    def wire(self) -> Wire:
        return Wire(
            faked={
                "secrets.list": self._list,
                "secrets.generate": self._new,
                "secrets.rotate": self._new,
                "secrets.revoke": self._revoke,
            }
        )


def test_local_secrets_are_generated_rotated_and_revoked(
    project: Path, engine: str
) -> None:
    secrets = _Secrets()
    wire = secrets.wire()
    with served() as site, opened(site, engine=engine, routed=wire.routes) as page:
        go(page, "/settings/daemons")
        panel = page.locator(
            "[data-hmz=daemon-own][data-name=local] [data-hmz=daemon-secrets]"
        )
        expect(panel.locator("h3")).to_have_text("Secrets")
        expect(panel.locator("[data-hmz=secrets-give]")).to_have_text(
            "Whoever holds a secret can do on this machine what you can."
        )
        listed = panel.locator("[data-hmz=secret]")
        expect(listed).to_have_count(1)
        expect(listed.first).to_contain_text("laptop")
        expect(listed.first).to_contain_text("never used")

        # Made under a name, it is shown this once, in a dialog, to be copied.
        panel.locator("#secret-name").fill("phone")
        panel.get_by_role("button", name="New secret").click()
        shown = page.locator("[data-hmz=secret-shown]")
        expect(shown.locator("[data-hmz=secret-value]")).to_have_text(
            "1aaa-" + "-".join(["bbbb"] * 7)
        )
        expect(shown).to_contain_text("it is not shown again")
        expect(shown.get_by_role("button", name="Copy")).to_be_visible()
        shown.get_by_role("button", name="Done").click()
        expect(shown).to_have_count(0)
        expect(listed).to_have_count(2)
        expect(panel.locator("#secret-name")).to_have_value("")

        # Rotated once confirmed, the new one is shown in its place.
        phone = panel.locator("[data-hmz=secret][data-name=phone]")
        phone.get_by_role("button", name="Rotate").click()
        page.get_by_role("button", name="Rotate").last.click()
        expect(shown.locator("[data-hmz=secret-value]")).to_have_text(
            "2aaa-" + "-".join(["bbbb"] * 7)
        )
        shown.get_by_role("button", name="Done").click()

        # Revoked once confirmed.
        phone.get_by_role("button", name="Revoke").click()
        page.get_by_role("button", name="Revoke").last.click()
        expect(listed).to_have_count(1)
        assert sorted(secrets.kept) == ["laptop"]


#: A host of the ssh config, as `ssh -G` resolves it.
_SSH_CONFIG = """\
Host gpu
  HostName gpu.example
  User ann
  Port 2200
  IdentityFile ~/.ssh/gpu
"""


def _ssh_config(project: Path) -> None:
    """Writes the ssh config of the test's home."""
    ssh = project.parent / "home" / ".ssh"
    ssh.mkdir(parents=True)
    (ssh / "config").write_text(_SSH_CONFIG)


def test_a_host_of_the_ssh_config_is_picked(project: Path, engine: str) -> None:
    _ssh_config(project)
    with served() as site, opened(site, engine=engine) as page:
        go(page, "/settings/daemons")
        form = page.locator("[data-hmz=write-daemon]")
        expect(_pressed(form, "daemon-kind")).to_have_text("SSH")
        form.locator("#daemon-alias").select_option("gpu")
        expect(form.get_by_label("Name")).to_have_value("gpu")
        form.get_by_role("button", name="Add", exact=True).click()
        row = page.locator("[data-hmz=daemon][data-name=gpu]")
        expect(row.locator("[data-hmz=daemon-via]")).to_have_text("SSH")
        assert _kept(page) == [{"name": "gpu", "routes": ["ssh://gpu"]}]

        # Edited, it opens on SSH, its host picked.
        row.get_by_role("button", name="Edit").click()
        expect(_pressed(form, "daemon-kind")).to_have_text("SSH")
        expect(form.locator("#daemon-alias")).to_have_value("gpu")


#: The hosts of the ssh config, as its ssh driver finds them, which reads the real home's.
_HOSTS = {
    "found": [
        {
            "name": "gpu",
            "config": {"alias": "gpu", "made": "imported"},
            "saved": False,
        }
    ]
}


def test_a_custom_daemon_is_written_a_part_at_a_time(
    project: Path, engine: str
) -> None:
    wire = Wire(faked={"runtimes.discover": lambda _: {"result": _HOSTS}})
    with served() as site, opened(site, engine=engine, routed=wire.routes) as page:
        go(page, "/settings/daemons")
        form = page.locator("[data-hmz=write-daemon]")
        custom = form.locator("[data-hmz=daemon-custom]")
        expect(custom).to_be_hidden()
        form.locator("#daemon-alias").select_option(label="Custom")
        expect(custom).to_be_visible()
        form.get_by_label("Name").fill("box")
        form.locator("#daemon-host").fill("gpu.example")
        form.locator("#daemon-user").fill("ann")
        form.locator("#daemon-port").fill("2200")
        form.locator("#daemon-identity").fill("~/.ssh/gpu")
        form.get_by_role("button", name="Add", exact=True).last.click()
        row = page.locator("[data-hmz=daemon][data-name=box]")
        expect(row.locator("[data-hmz=daemon-via]")).to_have_text("SSH")
        route = "ssh://ann@gpu.example:2200?identity=~%2F.ssh%2Fgpu"
        expect(row).to_contain_text(route)
        assert _kept(page) == [{"name": "box", "routes": [route]}]

        row.get_by_role("button", name="Edit").click()
        expect(custom).to_be_visible()
        expect(form.locator("#daemon-host")).to_have_value("gpu.example")
        expect(form.locator("#daemon-identity")).to_have_value("~/.ssh/gpu")
