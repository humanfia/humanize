"""Other machines' daemons from the terminal: the daemons page, `/epics @<name>`, and `m`.

The other machine is this one under a home of its own: reached over `ssh` by the stand-in
`ssh` of `doubles_ssh`, whose `hmz daemon connect --stdio` starts that home's daemon as the
real one would start the one installed there. The secrets of this machine's daemon are those
of a double of its store.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import signal
import tarfile
import threading
import tomllib
from importlib.metadata import version
from pathlib import Path
from typing import TYPE_CHECKING, Any, Self

import pytest
from textual.widgets import OptionList

from hmz.coganchor._internal.model import machines
from hmz.sdk import Hmz
from hmz.sdk._internal import where
from hmz.sdk._internal.places import config
from hmz.sdk._internal.reach import link
from hmz.sdk._internal.reach.daemons import Daemons
from hmz.tui import Humanize
from hmz.tui.asking import Asks
from hmz.tui.pick import calls, daemons
from hmz.tui.pick.daemons import (
    Batching,
    Confirming,
    Daemoning,
    Naming,
    Revealed,
    Secreted,
    Secrets,
)
from hmz.tui.pick.epics import Epics
from hmz.tui.pick.questions import Installs
from hmz.tui.pick.remote import RemoteEpics, Starting
from hmz.tui.pick.runs import Exporting
from hmz.tui.pick.sheet import Acts
from hmz.tui.settings import Adjusts
from tests.support.doubles_daemon import ASKS
from tests.support.doubles_ssh import Host, faked
from tests.support.doubles_tui import (
    OWN,
    PATIENCE,
    RUNS,
    SIZE,
    contains_wrapped,
    install_claude,
    leaves,
    on,
    onto,
    opened,
    opens,
    own_flow,
    picks,
    screen,
    shows,
    stand_in,
    typed,
    until,
    wrapped,
)
from tests.support.homes import homed
from tests.support.kept import Settings
from tests.support.kept_lock import Writer
from tests.support.records import Epic

if TYPE_CHECKING:
    from collections.abc import Iterator

    from textual.pilot import Pilot

#: Every epic here is held by a daemon of the test's own.
pytestmark = [
    pytest.mark.usefixtures("daemon"),
    pytest.mark.filterwarnings("ignore:.*use of fork.*:DeprecationWarning"),
]


@pytest.fixture
def host(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, asking: None
) -> Iterator[Host]:
    """The stand-in `claude` here, and another machine `ssh` reaches, holding one epic."""
    del asking
    stand_in(tmp_path, monkeypatch)
    far = tmp_path / "far"
    far.mkdir()
    found = faked(far, monkeypatch)
    install_claude(found.home / ".local" / "bin")
    # Written there as a run there writes it: under that machine's own home.
    project = found.home / "project"
    project.mkdir()
    with homed(found.humanize), Epic("ralph", "tidy the far project", project):
        pass
    yield found
    # The daemon `hmz-connector stdio` started there, which outlives its client.
    pid = where.held(found.tmp / f"hmz-{os.getuid()}").get("pid")
    if isinstance(pid, int):
        with contextlib.suppress(OSError):
            os.kill(pid, signal.SIGTERM)


async def _menu(pilot: Pilot[None], row: str = "") -> Acts:
    """Walks on to one row of the sheet on top, or stays, and opens its menu with `m`."""
    if row:
        await onto(pilot, row)
    await pilot.press("m")
    return await on(pilot, Acts)


async def _adds(pilot: Pilot[None], name: str) -> None:
    """Opens the form that adds a daemon, and names it."""
    await pilot.click("#act-add")
    await on(pilot, Daemoning)
    await pilot.press(*name, "enter")


async def test_a_daemon_is_added_and_its_epics_listed_and_exported(
    host: Host, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # And one started there in no folder, in a directory that machine made for it alone.
    made = host.humanize.resolve() / "state" / "hmz" / "nofolder" / "tmpab12cd34"
    made.mkdir(parents=True)
    with homed(host.humanize), Epic("ralph", "nowhere at all", made):
        pass
    async with Humanize().run_test(size=SIZE) as pilot:
        await opened(pilot)
        await typed(pilot, "/settings daemons")
        await on(pilot, Adjusts)
        await shows(pilot, "Local", "Only Local so far.")
        pilot.app.save_screenshot("daemons-empty.svg", str(tmp_path))

        await _adds(pilot, "box")
        await picks(pilot, "mode", "routes")
        await onto(pilot, "routes")
        await pilot.press(*"ssh://box.example", "enter")
        await pilot.click("#act-done")
        await on(pilot, Adjusts)
        await shows(pilot, "box saved", "ssh://box.example · idle")

        # Its menu, on `m`: reaching it now.
        await _menu(pilot, "box")
        await onto(pilot, "connect")
        await pilot.press("enter")
        await on(pilot, Adjusts)
        await shows(pilot, f"up, hmz {version('hmz')}")
        pilot.app.save_screenshot("daemons-up.svg", str(tmp_path))
        await leaves(pilot)

        # Its epics, by `@<name>`.
        await typed(pilot, "/epics @box")
        await on(pilot, RemoteEpics)
        await wrapped(pilot, "Epics on box", "tidy the far project", "ralph")
        # Said to be of no folder, never by the directory made for it (Section 17.3.1.1).
        said = await shows(pilot, "No folder · nowhere at all")
        assert not contains_wrapped(said, made.name)
        pilot.app.save_screenshot("epics-box.svg", str(tmp_path))

        # And one brought here from its menu.
        await _menu(pilot)
        await shows(pilot, "Export", "Upload", "Copy name")
        pilot.app.save_screenshot("epic-menu.svg", str(tmp_path))
        await onto(pilot, "export")
        await pilot.press("enter")
        await on(pilot, Exporting)
        out = tmp_path / "out"
        await pilot.press(*f"{out}/", "enter")
        await pilot.click("#act-done")
        await on(pilot, RemoteEpics)
        await wrapped(pilot, ".hmzepic")
        (bundle,) = out.iterdir()
        with tarfile.open(bundle) as archive:
            assert any(name.endswith("epic.jsonl") for name in archive.getnames())

        # Back to this machine's, from the list's own button.
        await pilot.click("#act-daemon")
        await onto(pilot, "local")
        await pilot.press("enter")
        await on(pilot, Epics)
        await leaves(pilot)

    assert [one["name"] for one in Daemons().all()] == ["box"]


async def test_a_machine_with_no_hmz_is_asked_about_before_any_is_installed(
    host: Host, monkeypatch: pytest.MonkeyPatch
) -> None:
    host.installs(None)
    Daemons().write("box", {"routes": ["ssh://box.example"]})
    question = "hmz is not installed on box. Install it?"
    async with Humanize().run_test(size=SIZE) as pilot:
        await opened(pilot)
        # Once this machine's daemon is up, which a release would look for as its own.
        host.releases(monkeypatch, "1.2.3")
        await typed(pilot, "/settings daemons")
        await on(pilot, Adjusts)
        await _menu(pilot, "box")
        await onto(pilot, "connect")
        await pilot.press("enter")

        # Asked over the page, with nothing installed meanwhile; esc is not now.
        asked = await on(pilot, Installs)
        assert asked.asked == question
        await shows(pilot, question, "Install", "Not now")
        assert (host.held(), host.fetched()) == ([], [])
        await pilot.press("escape")
        await on(pilot, Adjusts)
        await shows(pilot, "failed: hmz is not installed on box.")
        assert (host.held(), host.fetched()) == ([], [])

        # Not reached again by itself; connect asks again, and install brings it up.
        await _menu(pilot, "box")
        await onto(pilot, "connect")
        await pilot.press("enter")
        await on(pilot, Installs)
        await pilot.press("enter")
        await on(pilot, Adjusts)
        await shows(pilot, "up, hmz ")
        assert host.held() == ["1.2.3"]


async def test_a_question_over_the_form_of_a_run_is_asked_still_once_the_form_goes(
    host: Host,
) -> None:
    host.installs(None)
    Daemons().write("box", {"routes": ["ssh://box.example"]})
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await opened(pilot)
        app._opens_form(  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]
            {"question": "1", "text": "Which?", "schema": {"type": "string"}}
        )
        form = await on(pilot, Asks)
        calls.remotes().connect("box")
        asked = await on(pilot, Installs)

        # The run has its answer from elsewhere.
        app._withdraws_form(set())  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]
        for _ in range(3):
            await pilot.pause()
        assert app.screen is asked
        assert calls.remotes().state("box")["state"] == "asking"
        await pilot.press("escape")

        await until(pilot, lambda: len(app.screen_stack) == 1, "both to go")
        assert not form.is_attached
        await until(
            pilot,
            lambda: calls.remotes().state("box")["state"] == "failed",
            "the daemon to be answered",
        )
        # And asked again, as whoever waited for the answer has it.
        calls.remotes().connect("box")
        await on(pilot, Installs)
        await pilot.press("escape")


async def test_a_question_goes_once_its_daemon_no_longer_asks(host: Host) -> None:
    host.installs(None)
    Daemons().write("box", {"routes": ["ssh://box.example"]})
    async with Humanize().run_test(size=SIZE) as pilot:
        await opened(pilot)
        calls.remotes().connect("box")
        # Over whatever is on the screen: here, the prompt.
        await on(pilot, Installs)
        calls.remotes().answer("box", False)
        await until(
            pilot, lambda: not isinstance(pilot.app.screen, Installs), "it to go"
        )
        assert calls.remotes().state("box")["state"] == "failed"
        assert (host.held(), host.fetched()) == ([], [])


async def test_epics_of_no_such_daemon_are_refused(host: Host) -> None:
    del host
    async with Humanize().run_test(size=SIZE) as pilot:
        await opened(pilot)
        await typed(pilot, "/epics @nowhere")
        await shows(
            pilot, "`/epics` takes a daemon as `@<name>`; the daemons are @local"
        )


async def test_settings_are_batch_applied_to_another_daemon(host: Host) -> None:
    Daemons().write("box", {"routes": ["ssh://box.example"]})
    Settings().sets(details=True)
    async with Humanize().run_test(size=SIZE) as pilot:
        await opened(pilot)
        await typed(pilot, "/settings daemons")
        await on(pilot, Adjusts)
        await shows(pilot, "box")

        await pilot.click("#act-batch")
        await on(pilot, Batching)
        await shows(pilot, "general", "nous", "runtimes", "backup", "box")
        await picks(pilot, "daemon:box", "on")
        await pilot.click("#act-done")
        await on(pilot, Adjusts)
        await shows(pilot, "box: Applied")

    with homed(host.humanize):
        assert Settings().details


async def test_a_batch_this_machines_daemon_refuses_to_read_is_written_nowhere(
    host: Host, monkeypatch: pytest.MonkeyPatch
) -> None:
    Daemons().write("box", {"routes": ["ssh://box.example"]})
    Settings().sets(details=True)
    real = vars(calls)["_rpc"]

    def answers(daemon: str, method: str, *args: Any, **kwargs: Any) -> Any:
        if daemon == calls.LOCAL_DAEMON and method == "settings.get":
            raise OSError("the settings could not be read")
        return real(daemon, method, *args, **kwargs)

    monkeypatch.setattr(calls, "_rpc", answers)
    monkeypatch.setattr(daemons, "_rpc", answers)
    async with Humanize().run_test(size=SIZE) as pilot:
        await opened(pilot)
        await typed(pilot, "/settings daemons")
        await on(pilot, Adjusts)
        await pilot.click("#act-batch")
        await on(pilot, Batching)
        await picks(pilot, "daemon:box", "on")
        await pilot.click("#act-done")
        await on(pilot, Adjusts)
        await shows(pilot, "the settings could not be read")

    with homed(host.humanize):
        assert not Settings().details


async def test_the_daemon_group_of_settings_reads_and_saves_another_daemons(
    host: Host,
) -> None:
    Daemons().write("box", {"routes": ["ssh://box.example"]})
    from hmz.coganchor.machines import store

    with homed(host.humanize):
        Settings().back_up_to([{"name": "far", "url": "file:///far.git"}])
        Hmz().nous.write("claude/opus", tries=2)
        store.add(machines.new("ssh", "gpu", host="gpu.example"))
    async with Humanize().run_test(size=SIZE) as pilot:
        await opened(pilot)
        await typed(pilot, "/settings")
        await on(pilot, Adjusts)
        await shows(pilot, "Daemon", "Local", "0 targets", "0 nous", "0 runtimes")

        # A change held for Local keeps the group on Local, saying why.
        await opens(pilot, "general")
        await picks(pilot, "harness_sessions", "on")
        await pilot.press("escape")
        await picks(pilot, "target", "box")
        await shows(pilot, "hold unsaved changes for Local")
        await opens(pilot, "general")
        await picks(pilot, "harness_sessions", "off")
        await pilot.press("escape")

        # Aimed at box, its pages are box's: its backup target, and General saved there.
        await picks(pilot, "target", "box")
        await shows(pilot, "1 target", "1 nous", "1 runtime")
        await opens(pilot, "nous")
        await shows(pilot, "claude/opus", "2 more goes")
        await pilot.press("escape")
        await opens(pilot, "runtimes")
        await shows(pilot, "gpu", "gpu.example")
        await pilot.press("escape")
        await opens(pilot, "backup")
        await shows(pilot, "far", "file:///far.git")
        await pilot.press("escape")
        await opens(pilot, "general")
        await picks(pilot, "details", "on")
        await leaves(pilot)
        await shows(pilot, "Details saved on box")

    with homed(host.humanize):
        assert Settings().details
    assert not Settings().details
    assert not Settings().harness_sessions


async def test_an_epic_is_started_on_another_daemon_and_steered_here(
    host: Host, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    Daemons().write("box", {"routes": ["ssh://box.example"]})
    project = host.home / "project"
    own_flow(project, ASKS)
    # Set up there as that directory last ran it: under that machine's own home.
    with homed(host.humanize):
        Settings(project).remember(OWN, {}, budget={"cost": 1.0})
    async with Humanize().run_test(size=SIZE) as pilot:
        await opened(pilot)
        await typed(pilot, "/epics @box")
        await on(pilot, RemoteEpics)
        await wrapped(pilot, "tidy the far project")

        await pilot.press("n")
        await on(pilot, Starting)
        await pilot.press(*str(project), "enter")
        await onto(pilot, "flow")
        await pilot.press(*OWN, "enter")
        await pilot.press(*"the far plan", "enter")
        await pilot.click("#act-done")
        # Followed on the interface's own screen, as an epic of this machine is.
        await until(pilot, lambda: len(pilot.app.screen_stack) == 1, "the epic")
        await shows(pilot, "@box", "plan the far plan?")
        pilot.app.save_screenshot("followed-box.svg", str(tmp_path))

        # Left going there, asking still, and followed again from its own menu.
        await pilot.press("escape")
        await on(pilot, RemoteEpics)
        listing = pilot.app.screen.query_one("#choices", OptionList)
        await _menu(pilot, str(listing.options[0].id).removeprefix("="))
        await onto(pilot, "follow")
        await pilot.press("enter")
        await until(pilot, lambda: len(pilot.app.screen_stack) == 1, "the epic")
        await shows(pilot, "@box", "plan the far plan?")

        # Steered from here: each question answered, as an epic of this machine is.
        await typed(pilot, "a plan")
        await shows(pilot, "is 'a plan' good?")
        await typed(pilot, "it is")
        await until(pilot, (project / "result.json").exists, "the epic to end")
        await pilot.press("escape")
        await on(pilot, RemoteEpics)
        await leaves(pilot)
        await until(pilot, lambda: "@box" not in screen(pilot.app), "this machine's")

    assert json.loads((project / "result.json").read_text()) == {
        "plan": "a plan",
        "review": "it is",
    }


@pytest.mark.usefixtures("bubblewrap")
async def test_a_chat_followed_on_another_daemon_is_not_this_directorys(
    host: Host,
) -> None:
    Daemons().write("box", {"routes": ["ssh://box.example"]})
    project = host.home / "project"

    def starts() -> dict[str, Any]:
        with calls.remotes().client("box") as client:
            return client.call(
                "chat.start",
                {"workspace": str(project), "agent": RUNS, "task": "hi far"},
                idem="abc123abc123",
                seconds=PATIENCE,
            )

    async with Humanize().run_test(size=SIZE) as pilot:
        await opened(pilot)
        made = await asyncio.to_thread(starts)
        await typed(pilot, "/epics @box")
        await on(pilot, RemoteEpics)
        await wrapped(pilot, "hi far")
        # A chat going there is no epic of that daemon, and is listed as a chat to follow.
        await wrapped(pilot, " · chat")
        await _menu(pilot, str(made["chat"]))
        assert "export" not in screen(pilot.app)
        await onto(pilot, "follow")
        await pilot.press("enter")
        await until(pilot, lambda: len(pilot.app.screen_stack) == 1, "the chat")
        await shows(pilot, "@box", "heard hi far")
        await typed(pilot, "more far")
        await shows(pilot, "heard more far")

        # Left going there: a line typed back here is this directory's own chat's.
        await pilot.press("escape")
        await on(pilot, RemoteEpics)
        await leaves(pilot)
        await until(pilot, lambda: "@box" not in screen(pilot.app), "this machine's")
        await typed(pilot, "hello local")
        await shows(pilot, "heard hello local")
        assert "is not a chat of" not in screen(pilot.app)


async def test_chat_while_another_daemons_epic_is_followed_is_this_machines(
    host: Host, monkeypatch: pytest.MonkeyPatch
) -> None:
    Daemons().write("box", {"routes": ["ssh://box.example"]})
    project = host.home / "project"
    own_flow(project, ASKS)
    with homed(host.humanize):
        Settings(project).remember(OWN, {}, budget={"cost": 1.0})

    def held() -> list[str]:
        with calls.remotes().client("box") as client:
            listed = client.call("hosts.list", {}, seconds=PATIENCE)
        return [str(one["slot"]) for one in listed["held"]]

    async with Humanize().run_test(size=SIZE) as pilot:
        await opened(pilot)
        await typed(pilot, "hello local chat")
        await shows(pilot, "heard hello local chat")
        await typed(pilot, "/epics @box")
        await on(pilot, RemoteEpics)
        await pilot.press("n")
        await on(pilot, Starting)
        await pilot.press(*str(project), "enter")
        await onto(pilot, "flow")
        await pilot.press(*OWN, "enter")
        await pilot.press(*"the far plan", "enter")
        await pilot.click("#act-done")
        await until(pilot, lambda: len(pilot.app.screen_stack) == 1, "the epic")
        await shows(pilot, "@box", "plan the far plan?")

        # A line typed there once it has ended is no word to this machine's chat.
        await typed(pilot, "a plan")
        await shows(pilot, "is 'a plan' good?")
        await typed(pilot, "it is")
        await until(pilot, (project / "result.json").exists, "the epic to end")
        await shows(pilot, "Flow done")
        await typed(pilot, "not from there")
        # Nor the start of a chat there: what `n` on that daemon's list starts is an epic.
        await shows(pilot, "An epic is started on box with `n` on `/epics @box`")
        assert "start a chat on" not in screen(pilot.app)

        # The chat of this frontend is this machine's: back on its own host, here.
        await typed(pilot, "/chat")
        await until(pilot, lambda: "@box" not in screen(pilot.app), "this machine's")
        await shows(pilot, "heard hello local chat")
        await typed(pilot, "are you there")
        await shows(pilot, "heard are you there")
        assert "no chat is going here" not in screen(pilot.app)
        assert not [slot for slot in await asyncio.to_thread(held) if slot]


class _Gated:
    """Another daemon, holding each answer but the list's until it is let go."""

    def __init__(self) -> None:
        self.gates: dict[str, threading.Event] = {}

    def gate(self, method: str) -> threading.Event:
        return self.gates.setdefault(method, threading.Event())

    def client(self, _daemon: str) -> Self:
        return self

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_args: object) -> None:
        pass

    def call(self, method: str, *_args: Any, **_kwargs: Any) -> object:
        # The list is read by both: its epics and, beside them, its chats.
        if method not in {"runs.list", "chat.list"}:
            self.gate(method).wait(PATIENCE)
        return {
            "workspaces.list": {"here": "", "workspaces": [{"path": "/w"}]},
            "runs.get": {"task": "tidy the whole far project"},
            "runs.backup": {"queued": ["s3"]},
        }.get(
            method,
            {
                "runs": [
                    {
                        "name": "e1",
                        "flow": "ralph",
                        "task": "tidy the far project",
                        "workspace": "/w",
                        "sessions": 1,
                        "how": "done",
                        "held": True,
                        "slot": "",
                    }
                ],
                "total": 1,
            },
        )

    def close(self) -> None:
        for one in self.gates.values():
            one.set()


async def test_what_is_asked_of_another_daemon_is_said_while_it_is_under_way(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, asking: None
) -> None:
    del asking
    stand_in(tmp_path, monkeypatch)
    held = _Gated()
    monkeypatch.setattr(calls, "remotes", lambda: held)
    following = threading.Event()

    def remote(*_args: object, **_kwargs: object) -> object:
        following.wait(PATIENCE)
        raise OSError("box went away")

    monkeypatch.setattr(link, "remote", remote)
    Daemons().write("box", {"routes": ["ssh://box.example"]})
    try:
        async with Humanize().run_test(size=SIZE) as pilot:
            await opened(pilot)
            await typed(pilot, "/epics @box")
            await on(pilot, RemoteEpics)
            await shows(pilot, "tidy the far project")

            await pilot.press("n")
            await shows(pilot, "Connecting box…")
            held.gate("workspaces.list").set()
            await on(pilot, Starting)
            await shows(pilot, "/w")
            await pilot.press("escape")
            await on(pilot, RemoteEpics)
            assert "Connecting box…" not in screen(pilot.app)

            await _menu(pilot, "e1")
            await onto(pilot, "copy-task")
            await pilot.press("enter")
            await shows(pilot, "fetching the task…")
            held.gate("runs.get").set()
            await shows(pilot, "Task copied")

            await _menu(pilot, "e1")
            await onto(pilot, "upload")
            await pilot.press("enter")
            await shows(pilot, "Uploading…")
            held.gate("runs.backup").set()
            await shows(pilot, "Uploading to s3")

            # Followed on the interface's own screen, which says why it could not be.
            await _menu(pilot, "e1")
            await onto(pilot, "follow")
            await pilot.press("enter")
            await shows(pilot, "Following /w on box")
            following.set()
            await shows(pilot, "hmz: box went away")
            await until(
                pilot, lambda: "@box" not in screen(pilot.app), "this machine's"
            )
    finally:
        held.close()
        following.set()


async def test_another_daemons_epics_left_while_they_are_read_have_nothing_to_show(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, asking: None
) -> None:
    del asking
    stand_in(tmp_path, monkeypatch)

    class Slow(_Gated):
        """Another daemon, holding the list as well until it is let go."""

        def call(self, method: str, *args: Any, **kwargs: Any) -> object:
            self.gate("asked").set()
            self.gate("left").wait(PATIENCE)
            return super().call(method, *args, **kwargs)

    held = Slow()
    monkeypatch.setattr(calls, "remotes", lambda: held)
    Daemons().write("box", {"routes": ["ssh://box.example"]})

    def emptied(sheet: RemoteEpics) -> None:
        """Lets the list go once the sheet is taken apart, and not yet taken off."""
        if sheet.query("#about"):
            asyncio.get_running_loop().call_soon(emptied, sheet)
        else:
            held.gate("left").set()

    try:
        async with Humanize().run_test(size=SIZE) as pilot:
            await opened(pilot)
            await typed(pilot, "/epics @box")
            sheet = await on(pilot, RemoteEpics)
            await until(pilot, held.gate("asked").is_set, "the list to be asked for")
            # A sheet closed loses what it draws on before it is off the interface: the
            # list read by then has nothing to be put up on, and nothing comes of it.
            emptied(sheet)
            await pilot.press("escape")
            await until(pilot, held.gate("left").is_set, "the sheet to be taken apart")
            await until(pilot, lambda: not sheet.workers, "the read to end")
            await until(pilot, lambda: len(pilot.app.screen_stack) == 1, "the prompt")
    finally:
        held.close()


@pytest.fixture
def ssh_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, asking: None) -> None:
    """The stand-in `claude` here, and an ssh config in the test's own home naming two hosts."""
    del asking
    stand_in(tmp_path, monkeypatch)
    at = Path.home() / ".ssh" / "config"
    at.parent.mkdir(parents=True, exist_ok=True)
    at.write_text(
        "Host gpu\n  HostName gpu.example\n  User me\n  Port 2222\n"
        "Host box\n  HostName box.example\n"
    )


def _written() -> dict[str, dict[str, Any]]:
    """Each daemon as the settings file holds it, by name."""
    held = tomllib.loads((config() / "settings.toml").read_text())
    return {one.pop("name"): one for one in held["daemons"]}


#: A secret of another machine's daemon, as `hmz secret create` writes one.
_SECRET = "abcd-efgh-ijkl-mnop-qrst-uvwx-yz23-4567"


async def test_a_daemon_is_added_in_each_mode(ssh_config: None, tmp_path: Path) -> None:
    del ssh_config
    async with Humanize().run_test(size=SIZE) as pilot:
        await opened(pilot)
        await typed(pilot, "/settings daemons")
        await on(pilot, Adjusts)

        # SSH config, the mode a new one opens in: a Host of the ssh config, and nothing else.
        await _adds(pilot, "cfg")
        await shows(pilot, "a Host of your ssh config")
        await picks(pilot, "alias", "gpu")
        pilot.app.save_screenshot("daemon-ssh-config.svg", str(tmp_path))
        await pilot.click("#act-done")
        await on(pilot, Adjusts)
        await shows(pilot, "cfg saved", "ssh://gpu ·")

        # Routes, in order: a tcp one is refused without the secret of its daemon.
        await _adds(pilot, "far")
        await picks(pilot, "mode", "routes")
        await shows(pilot, "tcp://host:port, ssh://user@host, wsl, p2p", "Secret")
        await onto(pilot, "routes")
        await pilot.press(*"ssh://box, tcp://10.0.0.1:41817", "enter")
        await pilot.click("#act-done")
        await shows(
            pilot, "tcp://10.0.0.1:41817 needs the secret of the daemon it reaches."
        )
        await pilot.press("tab")
        await onto(pilot, "secret")
        await pilot.press(*"nope", "enter")
        await pilot.click("#act-done")
        await shows(pilot, "That is not a secret.")
        # Typed with capitals and spaces, written as a secret is written.
        await pilot.press("tab")
        await onto(pilot, "secret")
        await pilot.press("enter", *["backspace"] * 4)
        await pilot.press(*_SECRET.upper().replace("-", " "), "enter")
        # Drawn masked, never as it was typed.
        assert _SECRET not in await shows(pilot, "Secret")
        pilot.app.save_screenshot("daemon-routes.svg", str(tmp_path))
        await pilot.click("#act-done")
        await on(pilot, Adjusts)
        await shows(pilot, "far saved", "ssh://box, tcp://10.0.0.1:41817")

    written = _written()
    assert written["cfg"] == {"routes": ["ssh://gpu"]}
    assert written["far"]["routes"] == ["ssh://box", "tcp://10.0.0.1:41817"]
    assert written["far"]["secret"] == _SECRET


async def _fills_box(pilot: Pilot[None]) -> None:
    """Fills the form that adds a daemon with `box`, over ssh: `#act-done` keeps it."""
    await _adds(pilot, "box")
    await picks(pilot, "mode", "routes")
    await onto(pilot, "routes")
    await pilot.press(*"ssh://box.example", "enter")


async def test_a_daemon_kept_as_another_program_writes_loses_neither(
    ssh_config: None,
) -> None:
    """REQ-TUI-005: what another wrote while it had the lock is there still, and so is this."""
    del ssh_config
    async with Humanize().run_test(size=SIZE) as pilot:
        await opened(pilot)
        await typed(pilot, "/settings daemons")
        await on(pilot, Adjusts)
        # Before the other looks at this process over and over: the pilot takes a key for done once
        # the process is idle, or else after 2 seconds, and there are some 30 keys.
        await _fills_box(pilot)
        with Writer(config()) as writer:
            ended = threading.Event()
            # Beside the interface, which may wait for the lock with all it does.
            writes = asyncio.create_task(
                asyncio.to_thread(
                    writer.writes, os.getpid(), lambda: not ended.is_set()
                )
            )
            try:
                await pilot.click("#act-done")
                await on(pilot, Adjusts)
                await shows(pilot, "box saved")
            finally:
                ended.set()
                await writes
    held = tomllib.loads(writer.path.read_text())
    assert held["details"] is True
    assert _written()["box"] == {"routes": ["ssh://box.example"]}


async def test_the_first_daemon_kept_leaves_the_settings_and_their_lock(
    ssh_config: None,
) -> None:
    """REQ-TUI-005: each for this user alone, the lock empty, and nothing else beside them."""
    del ssh_config
    async with Humanize().run_test(size=SIZE) as pilot:
        await opened(pilot)
        await typed(pilot, "/settings daemons")
        await on(pilot, Adjusts)
        for one in config().glob("*settings.toml*"):
            one.unlink()
        config().mkdir(parents=True, exist_ok=True)
        before = {one.name for one in config().iterdir()}
        await _fills_box(pilot)
        await pilot.click("#act-done")
        await on(pilot, Adjusts)
        await shows(pilot, "box saved")
    left = {
        one.name: one.stat() for one in config().iterdir() if one.name not in before
    }
    assert {name: oct(one.st_mode & 0o7777) for name, one in left.items()} == {
        "settings.toml": "0o600",
        ".settings.toml.lock": "0o600",
    }
    assert left[".settings.toml.lock"].st_size == 0


async def test_a_daemon_edited_opens_in_its_mode_and_keeps_its_secret(
    ssh_config: None,
) -> None:
    del ssh_config
    Daemons().write("box", {"routes": ["ssh://me@box.example:2200"]})
    Daemons().write("lab", {"routes": ["tcp://10.0.0.1:41817"], "secret": _SECRET})
    async with Humanize().run_test(size=SIZE) as pilot:
        await opened(pilot)
        await typed(pilot, "/settings daemons")
        await on(pilot, Adjusts)
        await shows(pilot, "ssh://me@box.example:2200")

        await _menu(pilot, "box")
        await onto(pilot, "edit")
        await pilot.press("enter")
        await on(pilot, Daemoning)
        await shows(pilot, "Routes", "ssh://me@box.example:2200")
        await onto(pilot, "routes")
        await pilot.press("enter", *["backspace"] * 4, *"2222", "enter")
        await pilot.click("#act-done")
        await on(pilot, Adjusts)
        await shows(pilot, "box saved", "ssh://me@box.example:2222")

        # A secret left blank keeps the one the daemon has.
        await _menu(pilot, "lab")
        await onto(pilot, "edit")
        await pilot.press("enter")
        await on(pilot, Daemoning)
        await shows(pilot, "blank keeps the one it has")
        await pilot.click("#act-done")
        await on(pilot, Adjusts)
        await shows(pilot, "lab saved")

    written = _written()
    assert written["box"] == {"routes": ["ssh://me@box.example:2222"]}
    assert written["lab"]["secret"] == _SECRET


class _Secrets:
    """`secrets.*` of this machine's daemon, kept here: what the test double answers with."""

    def __init__(self) -> None:
        """Holds no secret yet."""
        self.held: dict[str, dict[str, Any]] = {}
        #: How many secrets it has made, which tells each from the last.
        self.made = 0

    def __call__(self, method: str, params: dict[str, Any]) -> Any:
        """Answers one call as the daemon does, refusing as it refuses."""
        name = str(params.get("name") or "")
        if method == "secrets.list":
            return [{"name": key, **one} for key, one in self.held.items()]
        if method == "secrets.generate" and name in self.held:
            raise OSError(f"There is already a secret {name}; rotate it instead.")
        if method in ("secrets.rotate", "secrets.revoke") and name not in self.held:
            raise OSError(f"There is no secret {name}.")
        if method == "secrets.revoke":
            del self.held[name]
            return {}
        self.held[name] = {"created": "2026-12-05T10:00:00Z", "used": None}
        self.made += 1
        return {"name": name, "secret": _made(self.made)}


def _made(n: int) -> str:
    """The `n`th secret the double makes."""
    return f"{_SECRET[:-4]}{n:04d}"


@pytest.fixture
def secrets(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, asking: None) -> _Secrets:
    """The stand-in `claude` here, and `secrets.*` answered by a double of the daemon's store."""
    del asking
    stand_in(tmp_path, monkeypatch)
    held = _Secrets()
    # The one call every page of the interface makes, which the daemons page holds by name.
    real = vars(daemons)["_rpc"]

    def answers(
        daemon: str,
        method: str,
        params: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> Any:
        if daemon == calls.LOCAL_DAEMON and method.startswith("secrets."):
            return held(method, params or {})
        return real(daemon, method, params, **kwargs)

    monkeypatch.setattr(daemons, "_rpc", answers)
    return held


async def _secrets_of_local(pilot: Pilot[None]) -> None:
    """Opens the secrets of this machine's daemon, from its menu on the daemons page."""
    await _menu(pilot, "Local")
    await onto(pilot, "secrets")
    await pilot.press("enter")
    await on(pilot, Secrets)


async def test_a_secret_is_generated_shown_once_rotated_and_revoked(
    secrets: _Secrets, tmp_path: Path
) -> None:
    async with Humanize().run_test(size=SIZE) as pilot:
        await opened(pilot)
        await typed(pilot, "/settings daemons")
        await on(pilot, Adjusts)

        await _secrets_of_local(pilot)
        await shows(pilot, "No secret yet.")

        # Generated under a name, and shown once with a way to copy it.
        await pilot.click("#act-add")
        await on(pilot, Naming)
        await wrapped(
            pilot, "Whoever holds a secret can do on this machine what you can."
        )
        await pilot.press(*"laptop", "enter")
        await pilot.click("#act-done")
        await on(pilot, Revealed)
        await shows(pilot, _made(1), "it is not shown again", "Copy")
        pilot.app.save_screenshot("secret-shown.svg", str(tmp_path))
        await pilot.click("#act-copy")
        await on(pilot, Adjusts)
        assert _made(1) not in await shows(pilot, "laptop saved")

        # Listed with when it was made; rotated, the new one shown once.
        await _secrets_of_local(pilot)
        await shows(pilot, "laptop", "created 2026-12-05 10:00", "never used")
        await onto(pilot, "laptop")
        await pilot.press("enter")
        await on(pilot, Secreted)
        await pilot.click("#act-rotate")
        await on(pilot, Confirming)
        await shows(pilot, "Rotate laptop?")
        await pilot.click("#act-rotate")
        await on(pilot, Revealed)
        await shows(pilot, _made(2))
        await pilot.press("escape")
        await on(pilot, Adjusts)

        # Revoked once confirmed, and not before.
        await _secrets_of_local(pilot)
        await onto(pilot, "laptop")
        await pilot.press("enter")
        await on(pilot, Secreted)
        await pilot.click("#act-revoke")
        await on(pilot, Confirming)
        await shows(pilot, "Revoke laptop?")
        await pilot.click("#act-revoke")
        await on(pilot, Adjusts)
        await shows(pilot, "laptop revoked")

    assert not secrets.held
