"""`/settings`: walking its pages, and what is saved there landing in the settings file."""

from __future__ import annotations

import asyncio
import inspect
import sys
import threading
import tomllib
from typing import TYPE_CHECKING, Any

import pytest
from textual.widgets import Button, OptionList

from hmz.sdk._internal.places import config
from hmz.sdk.client import Client
from hmz.sdk.frontend import MachineRecord
from hmz.tui import Humanize
from hmz.tui.dropdown import Dropdown
from hmz.tui.pick import machines
from hmz.tui.pick.agents import Agent, Catalogue, Clis
from hmz.tui.pick.envdrivers import EnvDrivers, Installing
from hmz.tui.pick.form import Confirms
from hmz.tui.pick.runtimes import Discovering, Hosts, Runtiming
from hmz.tui.settings import PAGES, Adjusts
from tests.support.doubles_tui import (
    MODEL,
    PATIENCE,
    RUNS,
    SIZE,
    leaves,
    on,
    onto,
    opened,
    opens,
    picks,
    rows,
    shows,
    stand_in,
    started,
    trail,
    typed,
    until,
    worked,
    wrapped,
)
from tests.support.records import Epic

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from textual.pilot import Pilot

#: Every epic here is held by a daemon of the test's own.
pytestmark = pytest.mark.usefixtures("daemon")


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, asking: None) -> Path:
    """The stand-in `claude` on `PATH`, really asked what it runs as the interface opens."""
    del asking
    return stand_in(tmp_path, monkeypatch)


def kept(tmp_path: Path) -> dict[str, object]:
    """The settings file, as read back, or nothing where none was written."""
    at = config() / "settings.toml"
    return tomllib.loads(at.read_text()) if at.exists() else {}


async def into_settings(pilot: Pilot[None], page: str = "") -> Adjusts:
    """Opens `/settings`, on one of its pages where one is named."""
    await opened(pilot)
    await typed(pilot, f"/settings {page}".strip())
    return await on(pilot, Adjusts)


async def test_settings_opens_on_its_pages_in_their_groups_and_esc_closes_it(
    workspace: Path,
) -> None:
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await into_settings(pilot)

        # A card per page, in the order they are named, the Daemon group's opening on the
        # daemon its pages are of; a heading is no page.
        listed = [row for row in rows(app) if row != "None"]
        assert listed.pop(listed.index("general") - 1) == "target"
        assert listed == list(PAGES)
        drawn = await shows(
            pilot,
            "APP",
            "Themes",
            "Daemons",
            "Notifications",
            "Language",
            "DAEMON",
            "Daemon",
            "Local",
            "General",
            "Accounts",
            "Nous",
            "Runtimes",
            "Backup",
            "Usage",
            "WORKSPACE",
        )
        # What is this person's stands over what the daemon keeps, and the folder is last.
        assert drawn.index("APP") < drawn.index("Themes") < drawn.index("DAEMON")
        assert drawn.index("DAEMON") < drawn.index("General") < drawn.index("WORKSPACE")

        await pilot.press("escape")
        await shows(pilot, f"◉ {RUNS}")
        assert len(app.screen_stack) == 1


async def test_details_turned_on_and_saved_is_written_and_applied(
    workspace: Path, tmp_path: Path
) -> None:
    async with Humanize().run_test(size=SIZE) as pilot:
        await into_settings(pilot)
        await shows(pilot, "Display and reporting", "Details Off")
        await opens(pilot, "general")
        drawn = await shows(pilot, "Tool calls and thinking")
        # Her nous is the one last used, which `/ai` asks: nothing here sets it.
        assert "Ai-chan" not in drawn

        await picks(pilot, "details", "on")
        await shows(pilot, "● On")
        await leaves(pilot)

        await shows(pilot, "Details are on")
    assert kept(tmp_path)["details"] is True

    async with Humanize().run_test(size=SIZE) as pilot:
        await into_settings(pilot)
        await shows(pilot, "Details On")


async def test_a_change_discarded_on_the_way_out_is_not_written(
    workspace: Path, tmp_path: Path
) -> None:
    async with Humanize().run_test(size=SIZE) as pilot:
        await into_settings(pilot)
        await opens(pilot, "general")
        await picks(pilot, "details", "on")
        await shows(pilot, "● Unsaved")

        await leaves(pilot, saving=False)

        await shows(pilot, f"◉ {RUNS}")
    assert "details" not in kept(tmp_path)


async def test_what_dollar_prefers_in_a_chat_is_saved_for_this_machine(
    workspace: Path, tmp_path: Path
) -> None:
    async with Humanize().run_test(size=SIZE) as pilot:
        await into_settings(pilot, "general")
        await shows(pilot, "When $name is both", "What $name starts in a chat")

        await picks(pilot, "prefer", "flow")
        await shows(pilot, "● Unsaved")
        await leaves(pilot)

    assert kept(tmp_path)["chat"] == {"prefer": "flow", "titles": False}


async def test_listing_harness_sessions_is_saved_for_this_machine(
    workspace: Path, tmp_path: Path
) -> None:
    async with Humanize().run_test(size=SIZE) as pilot:
        await into_settings(pilot, "general")
        await shows(
            pilot,
            "Harness sessions",
            "/resume in a chat lists the sessions each harness had of its own",
        )

        await picks(pilot, "harness_sessions", "on")
        await shows(pilot, "● Unsaved")
        await leaves(pilot)

    assert kept(tmp_path)["harness_sessions"] is True


async def test_the_chat_agent_set_up_on_the_workspace_page_is_remembered_there(
    workspace: Path, tmp_path: Path
) -> None:
    async with Humanize().run_test(size=SIZE) as pilot:
        await into_settings(pilot, "workspace")
        await shows(
            pilot, "Default agent", "The agent a new chat in this folder talks to"
        )

        await opens(pilot, "chat-agent")
        await on(pilot, Agent)
        await shows(pilot, "Set up the chat's agent")
        await opens(pilot, "cli")
        await on(pilot, Clis)
        await opens(pilot, "claude")
        await on(pilot, Agent)
        await opens(pilot, "model")
        await on(pilot, Catalogue)
        await opens(pilot, MODEL)
        await on(pilot, Agent)
        await picks(pilot, "effort", "low")
        await leaves(pilot)
        # No chat was had here yet, so it is the one the next line talks to.
        await shows(pilot, f"◉ claude/{MODEL}:low")

    workspaces = kept(tmp_path)["workspaces"]
    assert isinstance(workspaces, dict)
    assert workspaces[str(workspace)]["chat"] == {"agent": f"claude/{MODEL}:low"}


async def test_the_chat_agent_set_on_the_workspace_page_is_the_next_chats(
    workspace: Path, tmp_path: Path
) -> None:
    async with Humanize().run_test(size=SIZE) as pilot:
        await opened(pilot)
        await typed(pilot, "hello there")
        await shows(pilot, "heard hello there")

        await typed(pilot, "/settings workspace")
        await on(pilot, Adjusts)
        await opens(pilot, "chat-agent")
        await on(pilot, Agent)
        await picks(pilot, "effort", "low")
        await leaves(pilot)

        await typed(pilot, "/clear")
        await shows(pilot, f"◉ claude/{MODEL}:low")
        await typed(pilot, "second chat")
        await shows(pilot, "heard second chat")

    was, now = started(workspace)
    assert was[was.index("--effort") + 1] == "high"
    assert now[now.index("--effort") + 1] == "low"
    # And the chat started with it leaves it the one remembered, not the one before it.
    workspaces = kept(tmp_path)["workspaces"]
    assert isinstance(workspaces, dict)
    assert workspaces[str(workspace)]["chat"] == {"agent": f"claude/{MODEL}:low"}


async def test_a_page_named_on_the_command_opens_on_that_page(workspace: Path) -> None:
    async with Humanize().run_test(size=SIZE) as pilot:
        await into_settings(pilot, "workspace")

        await shows(
            pilot,
            trail("/settings", "Workspace"),
            f"{workspace.parent.name}/workspace · What this folder was last set up",
        )


async def test_a_page_that_is_not_one_is_said_so(workspace: Path) -> None:
    async with Humanize().run_test(size=SIZE) as pilot:
        await opened(pilot)
        await typed(pilot, "/settings nowhere")

        await shows(pilot, "has no page 'nowhere'")


async def test_the_accounts_and_runtimes_pages_start_empty(workspace: Path) -> None:
    async with Humanize().run_test(size=SIZE) as pilot:
        await into_settings(pilot)
        await shows(pilot, "0 accounts", "0 runtimes", "1 daemon", "0 targets")

        await opens(pilot, "accounts")
        await shows(pilot, "No account yet.", "Add account")


async def test_the_accounts_page_says_what_the_page_says_in_chinese(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from hmz.coganchor import providers
    from hmz.tui import words

    providers.add("claude", "work", env={"ANTHROPIC_API_KEY": "key"})
    for name in ("LC_ALL", "LC_MESSAGES"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("LANG", "zh_CN.UTF-8")
    try:
        app = Humanize()
        async with app.run_test(size=SIZE) as pilot:
            await into_settings(pilot, "accounts")
            # What the page says of accounts, its row of one made here, its buttons and
            # the keys under them: each as the page says it in Chinese.
            drawn = await shows(
                pilot,
                "在设置智能体时为其指定账户",
                "cli@account/model",
                "work",
                "通过",
                "创建",
                "ANTHROPIC_API_KEY",
                "添加账户",
                "搜索",
                "保存",
                "打开",
                "返回",
            )
            for english in ("Add account", "made by", "Search", "Save", "Back"):
                assert english not in drawn

            # And the form an account is made on: its title and the rows the page has.
            await pilot.click("#act-add")
            made = await shows(pilot, "新建账户", "运行框架", "登录方式", "名称")
            for english in ("New account", "Sign-in method", "Name"):
                assert english not in made
    finally:
        words.speak("en")


async def test_an_account_that_cannot_be_removed_is_said_on_saving(
    workspace: Path,
) -> None:
    from hmz.coganchor import providers

    providers.add("claude", "work", env={"ANTHROPIC_API_KEY": "key"})
    # Its directory kept from being emptied, as one another user owns would be.
    held = providers.where("claude", "work")
    (held / "credentials").write_text("{}")
    held.chmod(0o500)
    try:
        async with Humanize().run_test(size=SIZE) as pilot:
            await into_settings(pilot, "accounts")
            await opens(pilot, "claude/work")
            await pilot.click("#act-remove")
            await shows(pilot, "is removed when saved")
            await leaves(pilot)

            await shows(pilot, "Permission denied")
    finally:
        held.chmod(0o700)
    assert held.is_dir()


#: A stand-in `sinfo`: Slurm's version, and three nodes of which two may take a job.
_SINFO = """
import sys

if "--version" in sys.argv:
    print("slurm 23.02.7")
else:
    print("gpu-01|64|512000|idle")
    print("gpu-02|64|512000|mix")
    print("gpu-03|64|512000|drain")
"""


async def adds(pilot: Pilot[None], driver: str) -> Runtiming:
    """Opens the form a runtime of a driver is added on, from the runtimes page."""
    await into_settings(pilot, "runtimes")
    await pilot.click("#act-add")
    await on(pilot, Dropdown)
    await onto(pilot, driver, "OptionList")
    await pilot.press("enter")
    return await on(pilot, Runtiming)


async def test_a_slurm_cluster_made_on_its_form_is_saved_listed_and_checked(
    workspace: Path, tmp_path: Path
) -> None:
    sinfo = tmp_path / "bin" / "sinfo"
    sinfo.write_text(f"#!{sys.executable}\n{_SINFO}")
    sinfo.chmod(0o755)
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await adds(pilot, "slurm")
        await shows(pilot, "New runtime · Slurm", "Partition", "Max jobs")

        await onto(pilot, "partition")
        await pilot.press(*"gpu", "enter")
        # The name follows the first field until somebody types over it.
        assert rows(app)[:2] == ["partition", "name"]  # type: ignore[arg-type]
        await onto(pilot, "max_jobs")
        await pilot.press("4", "enter")
        await pilot.click("#act-done")

        await shows(
            pilot,
            "slurm/gpu answers: slurm 23.02.7; 2 nodes: gpu-01, gpu-02; "
            "128 CPUs, 1000G all told",
            "Partition: gpu · Max jobs: 4",
        )
    saved = kept(tmp_path)["machines"]
    assert isinstance(saved, dict)
    assert saved["slurm"]["gpu"]["partition"] == "gpu"
    assert saved["slurm"]["gpu"]["max_jobs"] == 4


async def test_an_answer_that_comes_as_the_interface_ends_is_put_up_nowhere(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await into_settings(pilot, "runtimes")
        sheet = app.screen
        assert isinstance(sheet, Adjusts)
        answered = asyncio.Event()

        async def late(*_: object, **__: object) -> str:
            # The sheet is on the interface's stack until all it draws on is gone.
            while sheet.query("#asked"):  # noqa: ASYNC110 -- nothing says it
                await asyncio.sleep(0)
            answered.set()
            return "it has gone"

        monkeypatch.setattr("hmz.tui.pick.machines._checked", late)
        box = MachineRecord(driver="docker", name="box", config={})
        sheet._checks(box)  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]
        await shows(pilot, "checking docker/box")
    assert answered.is_set()


@pytest.mark.parametrize("closed", [False, True], ids=["interface", "sheet"])
@pytest.mark.parametrize(
    ("asks", "reads"), [("_reads_nous", "_read_nous"), ("_picks_kind", "_drivers_of")]
)
async def test_what_is_read_as_the_settings_go_puts_the_focus_nowhere(
    workspace: Path,
    monkeypatch: pytest.MonkeyPatch,
    asks: str,
    reads: str,
    *,
    closed: bool,
) -> None:
    """The nous are read whenever the settings open, and may come as they are left."""
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        sheet = await into_settings(pilot, "runtimes")
        await until(
            pilot, lambda: all(one.is_finished for one in app.workers), "all to be read"
        )
        read, answered = asyncio.to_thread, asyncio.Event()

        async def late(asked: Callable[..., Any], *said: Any) -> Any:
            if asked.__name__ != reads:
                return await read(asked, *said)
            # The sheet is run until all it draws on is gone, and what waits for it is too.
            while sheet.query("#choices"):  # noqa: ASYNC110 -- nothing says it
                await asyncio.sleep(0)
            answered.set()
            return {}

        monkeypatch.setattr("asyncio.to_thread", late)
        # As it is before the daemon has said which there are.
        sheet._drivers = {}  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]
        getattr(sheet, asks)()
        await pilot.pause()
        if closed:
            await leaves(pilot)
    assert answered.is_set()


async def test_a_docker_runtime_is_written_as_its_hand_written_form_wrote_it(
    workspace: Path, tmp_path: Path
) -> None:
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        form = await adds(pilot, "docker")
        await shows(pilot, "New runtime · Docker", "Endpoint", "Detect")
        assert rows(app)[:2] == ["endpoint", "name"]
        # What the driver keeps for rare needs is folded away under one row, until asked.
        assert "exec_user" not in rows(app)
        await picks(pilot, "\x1eadvanced", "on")
        await shows(pilot, "Running container")
        assert {"exec_user", "name_prefix"} <= set(rows(app))
        await picks(pilot, "\x1eadvanced", "off")
        assert "exec_user" not in rows(app)

        await onto(pilot, "image")
        await pilot.press(*"ubuntu:24.04", "enter")
        await onto(pilot, "cpus")
        await pilot.press("2", "enter")
        await onto(pilot, "memory")
        # Memory is written as a number and a unit; a bare number is said to be none.
        await pilot.press("4", "enter")
        await pilot.click("#act-done")
        await shows(pilot, "Memory '4' has to be a number and a unit")
        assert app.screen is form
        await pilot.press("tab")
        await onto(pilot, "memory")
        await pilot.press("G", "enter")
        await onto(pilot, "gpus")
        await pilot.press(*"0, 1", "enter")
        await onto(pilot, "fallback")
        await pilot.press(*"ssh:gpu2", "enter")
        await pilot.click("#act-done")

        await shows(pilot, "Image: ubuntu:24.04 · CPUs: 2 · Memory: 4G · GPUs: 0, 1")
    saved = kept(tmp_path)["machines"]
    assert isinstance(saved, dict)
    # Every field of a docker runtime, as the form written for docker alone wrote them.
    assert saved["docker"]["local"] == {
        "endpoint": "local",
        "tls_dir": "",
        "container": "",
        "exec_user": "",
        "exec_env": [],
        "exec_wrapper": [],
        "image": "ubuntu:24.04",
        "runtime": "",
        "run_args": [],
        "name_prefix": "",
        "cpus": 2.0,
        "memory": 4 * 1024**3,
        "gpus": ["0", "1"],
        "gpu_memory": 0,
        "max_containers": 0,
        "made": "typed",
        "fallback": ["ssh:gpu2"],
    }


#: A driver of the workspace's own, which no form here was written for: a field of each kind.
_TOY = '''
from typing import Literal

from pydantic import Field

from hmz.envdrivers import Check, Config, Resources, hints


class ToyConfig(Config):
    """A toy machine.

    Attributes:
      endpoint: Where the toy is reached.
      slots: How many environments it holds at once.
      fast: Whether it hurries.
      flavour: What it tastes of.
      token: What it is signed into with.
    """

    endpoint: str = Field(json_schema_extra=hints(label="Endpoint", order=0))
    slots: int = Field(default=1, json_schema_extra=hints(label="Slots", order=1))
    fast: bool = Field(default=False, json_schema_extra=hints(label="Fast", order=2))
    flavour: Literal["plain", "spicy"] = Field(
        default="plain", json_schema_extra=hints(label="Flavour", order=3)
    )
    token: str = Field(
        default="", json_schema_extra=hints(label="Token", order=4, secret=True)
    )


class Toy:
    config = ToyConfig

    async def open(self, config, req):
        raise NotImplementedError

    async def close(self, sandbox):
        return None

    async def check(self, config):
        if config.slots > 8:
            return Check(ok=False, message="a toy holds 8 at most")
        return Check(
            ok=True,
            message="here",
            resources=Resources(cpu_count=config.slots, memory=1024**3),
            details={"version": "1.0"},
        )
'''


def _toy(workspace: Path) -> None:
    at = workspace / ".hmz" / "envdrivers" / "toy"
    at.mkdir(parents=True)
    (at / "hmz.toml").write_text(
        'format = "0"\ntype = "env-driver"\nid = "toy"\nname = "Toy"\n'
        'description = "A toy machine."\n\n'
        '[driver]\nobject = "toy_driver:Toy"\nenv-mixins = ["cpu", "memory"]\n'
    )
    (at / "toy_driver.py").write_text(_TOY)
    with Client.local() as hmz:
        hmz.envdrivers.install(str(at))


async def test_a_driver_nobody_wrote_a_form_for_gets_one_from_its_schema(
    workspace: Path, tmp_path: Path
) -> None:
    _toy(workspace)
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        form = await adds(pilot, "toy")
        await shows(
            pilot,
            "New runtime · Toy",
            "A toy machine.",
            "Endpoint",
            "where the toy is reached",
            "Slots",
            "Fast",
            "Flavour",
            "Token",
        )
        # Nothing of it is a resource a check measures, so there is nothing to detect.
        assert "Detect" not in await shows(pilot, "Done")
        assert rows(app) == [
            "endpoint",
            "name",
            "slots",
            "fast",
            "flavour",
            "token",
            "workdir",
            "fallback",
        ]

        # Required: what the driver's Config says of it, said on the form.
        await pilot.click("#act-done")
        await shows(pilot, "endpoint")
        assert app.screen is form
        await pilot.press("tab")  # from the button back to the rows

        await onto(pilot, "endpoint")
        await pilot.press(*"tcp://toybox:9", "enter")
        await onto(pilot, "slots")
        await pilot.press("backspace", *"x", "enter")
        await pilot.click("#act-done")
        await shows(pilot, "Slots: This needs a whole number.")
        await pilot.press("tab")
        await onto(pilot, "slots")
        await pilot.press("backspace", "3", "enter")
        await picks(pilot, "fast", "on")
        await picks(pilot, "flavour", "spicy")
        await onto(pilot, "token")
        await pilot.press(*"s3cret", "enter")
        await shows(pilot, "••••••")
        await pilot.click("#act-done")

        await shows(pilot, "toy/toybox answers: toy 1.0; 3 CPUs, 1G")
        drawn = await shows(pilot, "Endpoint: tcp://toybox:9 · Slots: 3 · Fast: Yes")
        assert "s3cret" not in drawn
    saved = kept(tmp_path)["machines"]
    assert isinstance(saved, dict)
    assert saved["toy"]["toybox"] == {
        "endpoint": "tcp://toybox:9",
        "slots": 3,
        "fast": True,
        "flavour": "spicy",
        "token": "s3cret",
        "fallback": [],
    }


async def test_a_runtime_edited_keeps_what_its_form_does_not_ask(
    workspace: Path, tmp_path: Path
) -> None:
    _toy(workspace)
    config = {"endpoint": "tcp://toybox:9", "slots": 2, "token": "s3cret"}
    with Client.local() as hmz:
        hmz.machines.set(
            "toy", "box", config, workdir="/srv", fallback=("ssh:gpu2",), auto=True
        )
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await into_settings(pilot, "runtimes")
        page = await on(pilot, Adjusts)
        # Its driver is known once its fields go by what the driver calls them.
        await shows(pilot, "Endpoint: tcp://toybox:9")
        await opens(pilot, "toy/box")
        await until(pilot, lambda: "corrects" in rows(app), "what to do with it")
        await opens(pilot, "corrects")
        await on(pilot, Runtiming)
        await onto(pilot, "slots")
        await pilot.press("backspace", "3", "enter")
        await pilot.click("#act-done")
        await until(pilot, lambda: app.screen is page, "the form to close")
        await shows(pilot, "toy/box answers: toy 1.0; 3 CPUs, 1G")
    saved = kept(tmp_path)["machines"]
    assert isinstance(saved, dict)
    # `fast` and `flavour`, which nobody said, are still left for the driver to say.
    assert saved["toy"]["box"] == {
        **config,
        "slots": 3,
        "workdir": "/srv",
        "fallback": ["ssh:gpu2"],
        "auto": True,
    }


async def test_the_runtimes_page_moves_no_button_once_the_drivers_are_read(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    said = threading.Event()
    read = inspect.getattr_static(machines, "_drivers_of")

    def held(daemon: str) -> dict[str, dict[str, Any]]:
        assert said.wait(PATIENCE), "the drivers were never let be read"
        return read(daemon)

    monkeypatch.setattr(machines, "_drivers_of", held)
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        try:
            page = await into_settings(pilot, "runtimes")
            aimed = page.query_one("#act-drivers", Button).region
            assert aimed.width
            # Nothing is known to discover yet, so there is nothing to import from.
            unable = [str(one.id) for one in page.query(Button) if one.disabled]
        finally:
            said.set()
        await worked(pilot, "drivers")
        await pilot.pause()

        # Where Env drivers stood as the pointer was brought to it is where it is pressed.
        await pilot.click(offset=(aimed.x + aimed.width // 2, aimed.y))
        await on(pilot, EnvDrivers)
        assert unable == ["act-imports"]
        assert not page.query_one("#act-imports", Button).disabled


async def test_import_can_be_pressed_once_adding_a_runtime_has_read_the_drivers(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    read, asked = inspect.getattr_static(machines, "_drivers_of"), list[str]()

    def answered(daemon: str) -> dict[str, dict[str, Any]]:
        asked.append(daemon)
        if len(asked) == 1:
            raise RuntimeError("the drivers are not to be had yet")
        return read(daemon)

    monkeypatch.setattr(machines, "_drivers_of", answered)
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        page = await into_settings(pilot, "runtimes")
        await shows(pilot, "the drivers are not to be had yet")
        assert page.query_one("#act-imports", Button).disabled

        await pilot.click("#act-add")
        await on(pilot, Dropdown)
        await pilot.press("escape")
        await on(pilot, Adjusts)
        assert len(asked) == 2

        await pilot.click("#act-imports")
        await on(pilot, Discovering)


async def test_an_env_driver_is_installed_and_removed_from_its_page(
    workspace: Path, tmp_path: Path
) -> None:
    package = tmp_path / "toy"
    package.mkdir()
    (package / "hmz.toml").write_text(
        'format = "0"\ntype = "env-driver"\nid = "toy"\nname = "Toy"\n\n'
        '[driver]\nobject = "toy_driver:Toy"\nenv-mixins = ["cpu", "memory"]\n'
        'pool = "compute"\n'
    )
    (package / "toy_driver.py").write_text(_TOY)
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await into_settings(pilot, "runtimes")
        await pilot.click("#act-drivers")
        await on(pilot, EnvDrivers)
        await shows(pilot, "Env drivers", "docker", "builtin · Docker ·")

        await pilot.click("#act-add")
        await on(pilot, Installing)
        await wrapped(
            pilot,
            "Runtimes of it are added on the Runtimes page.",
            "A package may run a command of its own as it is installed or updated, with "
            "all your rights and outside the sandbox. Install only what you trust.",
        )
        await onto(pilot, "source")
        await pilot.press(*str(package), "enter")
        await pilot.click("#act-done")
        await on(pilot, EnvDrivers)
        await shows(
            pilot,
            "installed toy",
            "user · current · Toy · Mixins: cpu, memory · Pool: compute",
        )

        await opens(pilot, "toy")
        await opens(pilot, "remove")
        await on(pilot, EnvDrivers)
        await shows(pilot, "removed toy")
        assert "toy" not in rows(app)

        await pilot.press("escape")
        await on(pilot, Adjusts)


async def test_usage_says_what_the_epics_spent_by_day_and_by_flow(
    workspace: Path, tmp_path: Path
) -> None:
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    for flow, cost, where in (
        ("chat", 1.5, workspace),
        ("ralph", 0.5, workspace),
        ("ralph", 2.0, elsewhere),
    ):
        with Epic(flow, "fix it", where) as epic:
            epic.write("usage", cost=cost, output_tokens=2000, seconds=90)
    async with Humanize().run_test(size=SIZE) as pilot:
        await into_settings(pilot)
        await shows(pilot, "30d")
        await opens(pilot, "usage")

        await shows(
            pilot, "$2.00", "over 2 epics · 4.0k output tokens", "COST BY DAY", "75%"
        )
        await shows(
            pilot,
            "chat",
            "ralph",
            "over 1 epic · 2.0k output tokens · 1m30s agent time",
        )

        await picks(pilot, "scope", "every")
        await shows(pilot, "Every folder", "$4.00", "over 3 epics")
        await picks(pilot, "range", "7")
        await shows(pilot, "7d", "$4.00")
        await pilot.press("escape")
        await shows(pilot, "$4.00 · 7d")
        await pilot.press("escape")
        await shows(pilot, f"◉ {RUNS}")


async def test_a_role_is_placed_on_a_runtime_of_a_driver_added_on_the_way(
    workspace: Path,
) -> None:
    from hmz.tui.pick.calls import LOCAL_DAEMON
    from hmz.tui.pick.placing import Placing
    from hmz.tui.pick.runtimes import read_drivers, read_machines

    _toy(workspace)
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await opened(pilot)
        described = await read_drivers(LOCAL_DAEMON)
        saved = await read_machines(LOCAL_DAEMON)
        placed: list[str | None] = []
        app.push_screen(
            Placing("box", daemon=LOCAL_DAEMON, saved=saved, described=described),
            placed.append,
        )
        await on(pilot, Placing)

        # Every driver a runtime may be written for, this machine first.
        await opens(pilot, "driver")
        dropped = await on(pilot, Dropdown)
        kinds = [str(one.id) for one in dropped.query_one(OptionList).options]
        assert kinds[0] == "=local"
        assert {"=ssh", "=docker", "=toy"} <= set(kinds)
        await onto(pilot, "toy", "OptionList")
        await pilot.press("enter")
        await on(pilot, Placing)
        await shows(pilot, "A toy machine.", "pick a saved runtime, or add one")

        await opens(pilot, "provider")
        await on(pilot, Hosts)
        await pilot.click("#act-add")
        await on(pilot, Runtiming)
        await onto(pilot, "endpoint")
        await pilot.press(*"tcp://toybox:9", "enter")
        await pilot.click("#act-done")

        await on(pilot, Placing)
        await shows(pilot, "Endpoint: tcp://toybox:9")
        await onto(pilot, "workdir")
        await pilot.press(*"/srv", "enter")
        await shows(pilot, "toy@toybox/srv")
        await pilot.click("#act-done")
        await until(pilot, lambda: bool(placed), "the role to be placed")
    assert placed == ["toy@toybox/srv"]


@pytest.mark.parametrize("asks", ["runtime", "driver", "settings"])
async def test_a_sheet_that_is_saved_closes_though_it_asks_whether_to_save(
    workspace: Path, monkeypatch: pytest.MonkeyPatch, asks: str
) -> None:
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        let = asyncio.Event()
        read = asyncio.to_thread
        writes = {"_sets_runtime", "_rpc", "_writes"}

        async def late(asked: Callable[..., Any], *said: Any, **given: Any) -> Any:
            if asked.__name__ not in writes or not sent or let.is_set():
                return await read(asked, *said, **given)
            sent.append(asked.__name__)
            await let.wait()
            return {"said": "installed"} if asked.__name__ == "_rpc" else None

        sent: list[str] = []
        sheet: Any
        if asks == "runtime":
            sheet = await adds(pilot, "docker")
        else:
            sheet = await into_settings(pilot, "runtimes")
        if asks == "driver":
            await pilot.click("#act-drivers")
            await on(pilot, EnvDrivers)
            await pilot.click("#act-add")
            sheet = await on(pilot, Installing)
            sheet._typed_in["source"] = "@toy/toy"  # noqa: SLF001
        await until(
            pilot,
            lambda: all(one.is_finished for one in app.workers if one.node is sheet),
            "all to be read",
        )
        under = app.screen_stack[-2]
        monkeypatch.setattr("asyncio.to_thread", late)
        monkeypatch.setattr("hmz.tui.settings.to_the_end", late)
        sheet._holding = lambda: True  # noqa: SLF001
        sent.append("")
        if asks == "settings":
            sheet.applied()
        else:
            sheet.action_done()
        await until(pilot, lambda: len(sent) == 2, "it to be sent")
        # As a step of the way across the top does, which leaves what is between.
        sheet.closes()
        await on(pilot, Confirms)

        let.set()

        await until(pilot, lambda: sheet not in app.screen_stack, "it to close")
        await until(pilot, lambda: app.screen is under, "the sheet under it")
        assert len(sent) == 2
