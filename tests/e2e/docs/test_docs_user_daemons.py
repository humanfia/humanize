"""The pictures of `docs/user/daemons.md`: other machines' daemons, reached from this one.

A second machine, `devbox`, whose daemon is real and listens on a port of loopback: added to
the app by its address and a secret it made, listed in Settings, turned to from the foot of
the sidebar and written this machine's settings by Batch apply; the form that adds a machine
over SSH; and the same in the terminal interface's `/settings daemons`.

Run it by naming it: `uv run pytest e2e/docs/test_docs_user_daemons.py`.
"""

from __future__ import annotations

import contextlib
import dataclasses
import os
import re
import socket
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
from playwright.sync_api import expect

from hmz.sdk._internal.reach import daemon as daemon_bin
from tests.e2e.docs import shots
from tests.e2e.docs.conftest import MODEL, keeps_quiet
from tests.e2e.web.doubles_browser import go, holds
from tests.support.doubles_tui import on, onto, picks, shows, typed
from tests.support.homes import own

if TYPE_CHECKING:
    from collections.abc import Generator

    from playwright.sync_api import Locator, Page

    from tests.e2e.docs.conftest import World

_PAGE = "user-daemons"

#: The second machine, and the port its daemon listens on.
_DEVBOX = "devbox"
_LISTENS = 41820

#: A secret as `hmz secret create` prints it.
_SECRET = re.compile(r"\b[a-z2-7]{4}(?:-[a-z2-7]{4}){7}\b")

#: The hosts of the person's ssh config.
_SSH_CONFIG = """
Host gpu-box
    HostName gpu.example
    User alex

Host build-server
    HostName build.example
    User alex
    Port 2222
"""


@dataclasses.dataclass(frozen=True)
class _Devbox:
    """`hmz-daemon serve` on a machine called `devbox`, under a home of its own."""

    env: dict[str, str]
    port: int

    secret: str


@contextlib.contextmanager
def _devbox(world: World, port: int = _LISTENS) -> Generator[_Devbox]:
    """Another machine's daemon, listening on a TCP port, until the block ends.

    Every Python it starts is told it is `devbox`, as the world's are told they are `studio`.
    """
    base = world.home.parent
    site = base / "devbox-site"
    site.mkdir()
    (site / "sitecustomize.py").write_text(
        f"import socket\nsocket.gethostname = lambda: {_DEVBOX!r}\n"
    )
    home = base / _DEVBOX / "alex"
    home.mkdir(parents=True)
    keeps_quiet(home)
    # Short, as a socket's path under it must be; and its daemon's own, waited for below.
    short = tempfile.mkdtemp(prefix="d", dir=str(base))
    there = dict(
        os.environ,
        HOME=str(home),
        **own(home),
        PYTHONPATH=str(site),
        TMPDIR=short,
        XDG_RUNTIME_DIR=short,
        HMZ_PYTHON_FOUND=sys.executable,
    )
    serving = subprocess.Popen(
        [
            str(daemon_bin.found()),
            "serve",
            "--listen",
            f"tcp://127.0.0.1:{port}",
        ],
        env=there,
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        # A secret is asked of it once it holds its directory, else the asking starts another.
        holds(serving, Path(short) / "hmz")
        # Its tcp listener opens once it holds a secret: the one this machine is given.
        made = subprocess.run(
            [sys.executable, "-m", "hmz", "secret", "create", "studio"],
            env=there,
            capture_output=True,
            text=True,
            check=True,
            timeout=60,
        ).stdout
        secret = _SECRET.search(made)
        assert secret, made
        assert serving.stdout is not None
        said = serving.stdout.readline()
        assert "listening on tcp://" in said, said
        yield _Devbox(there, int(said.strip().rsplit(":", 1)[1]), secret[0])
    finally:
        serving.terminate()
        serving.wait(10)


@pytest.fixture
def _named(monkeypatch: pytest.MonkeyPatch) -> None:
    """`devbox` is a machine this one finds by its name: its address is this machine's own."""
    asked = socket.getaddrinfo

    def found(host: Any, *more: Any, **how: Any) -> Any:
        return asked("127.0.0.1" if host == _DEVBOX else host, *more, **how)

    monkeypatch.setattr(socket, "getaddrinfo", found)


def _form(page: Page, kind: str, title: str) -> Locator:
    """The New daemon form of Settings > Daemons, turned to one kind."""
    form = page.locator("[data-hmz=write-daemon]")
    form.locator("[data-hmz=daemon-kind]").get_by_role(
        "button", name=kind, exact=True
    ).click()
    expect(form.locator("[data-hmz=daemon-about] h3")).to_have_text(title)
    return form


def _centred(page: Page, part: Locator) -> None:
    """Scrolls a part of Settings to the middle of what shows, so that all of it does."""
    part.evaluate("el => el.scrollIntoView({ block: 'center' })")
    page.wait_for_timeout(400)


def _filled(form: Locator, devbox: _Devbox) -> None:
    """The TCP form, filled in with where `devbox` listens and the secret it made."""
    form.get_by_label("Name").fill(_DEVBOX)
    form.get_by_label("Address").fill(f"{_DEVBOX}:{devbox.port}")
    form.get_by_label("Secret").fill(devbox.secret)


def _added(page: Page, devbox: _Devbox) -> Locator:
    """Adds `devbox` to the page by its address and secret, and answers its line once up."""
    form = _form(page, "TCP", "Reach over TCP")
    _filled(form, devbox)
    form.get_by_role("button", name="Add", exact=True).click()
    return _up(page, devbox)


def _up(page: Page, devbox: _Devbox) -> Locator:
    """The line of `devbox`, once it is reached."""
    row = page.locator(f"[data-hmz=daemon][data-name={_DEVBOX}]")
    expect(row).to_contain_text(f"tcp://{_DEVBOX}:{devbox.port}")
    connect = row.get_by_role("button", name="Connect")
    if connect.count() and connect.is_visible():
        connect.click()
    expect(row.locator("[data-hmz=daemon-state]")).to_contain_text("up")
    return row


@pytest.mark.usefixtures("_named")
def test_a_machine_is_added_by_its_secret_and_turned_to(world: World) -> None:
    with _devbox(world) as devbox, world.page(desktop=True) as page:
        go(page, "/settings/daemons")
        dialog = page.get_by_role("dialog")
        form = page.locator("[data-hmz=write-daemon]")
        tcp = form.locator("[data-hmz=daemon-kind]").get_by_role(
            "button", name="TCP", exact=True
        )
        expect(tcp).to_be_visible()
        page.wait_for_timeout(400)
        reel = shots.Reel(f"{_PAGE}-add", clip=dialog, pad=0)
        reel.web(page, hold=1.8, pointer=tcp, click=True)
        tcp.click()
        expect(form.locator("[data-hmz=daemon-about] h3")).to_have_text(
            "Reach over TCP"
        )
        _filled(form, devbox)
        add = form.get_by_role("button", name="Add", exact=True)
        add.scroll_into_view_if_needed()
        page.wait_for_timeout(300)
        reel.web(page, hold=2.4, pointer=add, click=True)
        add.click()
        row = _up(page, devbox)
        row.scroll_into_view_if_needed()
        page.wait_for_timeout(500)
        reel.web(page, hold=4, pointer=row, poster=True)
        reel.save()

        # The list alone: each machine's line, clear of the heading that stays at the top
        # of the page.
        _centred(page, page.locator("[data-hmz=daemons]"))
        shots.web(page, f"{_PAGE}-list", clip="[data-hmz=daemons]", pad=8)

        # Back on the page, the foot of the sidebar turns it to the other machine.
        go(page, "/new/chat")
        expect(page.get_by_role("textbox", name="First message")).to_be_visible()
        bar = page.locator("[data-hmz=daemon-bar]")
        expect(bar).to_be_visible()
        page.wait_for_timeout(400)
        reel = shots.Reel(f"{_PAGE}-switch", window="desktop")
        reel.web(page, hold=1.6, pointer=bar, click=True)
        bar.click()
        picker = page.locator("[data-hmz=daemon-picker]")
        expect(picker).to_be_visible()
        pick = page.get_by_role("menuitemradio", name=re.compile(_DEVBOX)).first
        if not pick.count():
            pick = page.locator(".popover").get_by_text(_DEVBOX, exact=True).first
        if not pick.is_visible():
            daemon = picker.get_by_text("Daemon", exact=True).first
            page.wait_for_timeout(300)
            reel.web(page, hold=1.4, pointer=daemon, click=True)
            daemon.click()
            expect(pick).to_be_visible()
        page.wait_for_timeout(300)
        reel.web(page, hold=2.2, pointer=pick, click=True)
        pick.click()
        expect(page.locator("[data-hmz=daemon-name]")).to_have_text(_DEVBOX)
        page.wait_for_timeout(1500)
        expect(page.get_by_text(re.compile("^Asking"))).to_have_count(0)
        reel.web(page, hold=4, poster=True)
        reel.save()


@pytest.mark.usefixtures("_named")
def test_settings_are_batch_applied_to_another_machine(world: World) -> None:
    with _devbox(world, _LISTENS + 1) as devbox, world.page(desktop=True) as page:
        go(page, "/settings/daemons")
        _added(page, devbox)
        go(page, "/settings/general")
        batch = page.locator("[data-hmz=batch-apply]").first
        expect(batch).to_be_visible()
        batch.click()
        dialog = page.locator("[data-hmz=batch-dialog]")
        expect(dialog).to_be_visible()
        dialog.locator(f"input[data-daemon={_DEVBOX}]").check()
        dialog.locator("[data-hmz=batch-go]").click()
        expect(dialog.locator("[data-hmz=batch-result]")).to_contain_text("Applied")
        page.wait_for_timeout(300)
        shots.web(page, f"{_PAGE}-batch", clip=dialog, pad=24)


def test_a_machine_is_added_over_ssh(world: World) -> None:
    ssh = world.home / ".ssh"
    ssh.mkdir(mode=0o700)
    (ssh / "config").write_text(_SSH_CONFIG)
    with world.page(desktop=True) as page:
        go(page, "/settings/daemons")
        form = _form(page, "SSH", "Reach over SSH")
        host = form.locator("#daemon-alias")
        expect(host.locator("option", has_text="gpu-box")).to_be_attached()
        host.select_option("gpu-box")
        expect(form.get_by_label("Name")).to_have_value("gpu-box")
        _centred(page, form)
        shots.web(page, f"{_PAGE}-ssh", clip=form, pad=8)


@pytest.mark.usefixtures("_named")
async def test_a_machine_is_added_in_the_terminal(world: World) -> None:
    from hmz.tui.pick.daemons import Daemoning
    from hmz.tui.pick.sheet import Acts
    from hmz.tui.settings import Adjusts

    with _devbox(world, _LISTENS + 2) as devbox:
        async with world.tui((100, 26)) as (app, pilot):
            await shows(pilot, MODEL)
            reel = shots.Reel(f"{_PAGE}-terminal")
            await typed(pilot, "/settings daemons")
            await on(pilot, Adjusts)
            await shows(pilot, "Local", "Only Local so far")
            await pilot.pause(0.4)
            reel.tui(app, hold=2.2, keys="/settings daemons")

            await pilot.click("#act-add")
            await on(pilot, Daemoning)
            await pilot.press(*_DEVBOX, "enter")
            await shows(pilot, "SSH config")
            await pilot.pause(0.4)
            reel.tui(app, hold=2.6, caption="New daemon")
            await picks(pilot, "mode", "routes")
            await onto(pilot, "routes")
            await pilot.press(*f"tcp://{_DEVBOX}:{devbox.port}", "enter")
            await onto(pilot, "secret")
            await pilot.press(*devbox.secret, "enter")
            await pilot.click("#act-done")
            await on(pilot, Adjusts)
            await shows(pilot, f"{_DEVBOX} saved", "idle")
            await pilot.pause(0.4)
            reel.tui(app, hold=2.2)

            # Its menu: reaching it now.
            await onto(pilot, _DEVBOX)
            await pilot.press("enter")
            await on(pilot, Acts)
            await shows(pilot, "Connect", "Copy name")
            await pilot.pause(0.4)
            reel.tui(app, hold=2.6, keys="enter")
            await onto(pilot, "connect")
            await pilot.press("enter")
            await on(pilot, Adjusts)
            await shows(pilot, "up, hmz")
            await pilot.pause(0.4)
            reel.tui(app, hold=4, keys="enter", poster=True)
            reel.save()
