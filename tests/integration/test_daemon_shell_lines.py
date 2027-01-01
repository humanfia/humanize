"""What a `!` command of a chat can read and write, run by the real daemon under each permission.

Whoever starts the chat's coding agent and whatever holds that, the command is held to the chat's
permission, and reaches nothing that Humanize keeps.
"""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import psutil
import pytest

from hmz import cli
from hmz.sdk._internal import where
from hmz.sdk._internal.reach import local
from tests.support import unfenced
from tests.support.chatting import had
from tests.support.doubles_core import AGENT, install
from tests.support.doubles_daemon import until
from tests.support.doubles_ssh import faked
from tests.support.homes import setting

if TYPE_CHECKING:
    from tests.support.chatting import Had

pytestmark = pytest.mark.usefixtures("daemon")

DOUBLES = Path(__file__).parents[2] / "packages/hmz-daemon/tests/doubles"

#: A coding agent its own driver starts, and one the daemon does.
TALKER = "talker/m:high"

#: Says of each `<name>=<path>` which of reading it and writing it was let, and changes nothing.
TRIES = (
    "for one in {places}; do name=${{one%%=*}} at=${{one#*=}}; can=; "
    'cat "$at" >/dev/null 2>&1 && can=r; '
    '(: >>"$at") 2>/dev/null && can=${{can}}w; echo "$name:$can"; done'
)


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A project, with both coding agents, an account of one, and another machine."""
    project = install(tmp_path, monkeypatch)
    # Before the daemon starts, which finds `ssh` on the `PATH` it was given.
    (tmp_path / "far/work").mkdir(parents=True)
    faked(tmp_path / "far", monkeypatch)
    package = Path(os.environ["XDG_DATA_HOME"]) / "hmz/harnessdrivers/talker"
    package.mkdir(parents=True)
    for of, name, to in [
        ("harness", "harness_driver.py", "base.py"),
        ("harness", "host.py", "host.py"),
        ("talker", "harness_driver.py", "harness_driver.py"),
    ]:
        shutil.copyfile(DOUBLES / of / name, package / to)
    said = (DOUBLES / "talker/hmz.toml").read_text()
    assert '"python3"' in said
    said = said.replace('"python3"', json.dumps(sys.executable))
    (package / "hmz.toml").write_text(said)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "nobody-s-key")
    add = ["account", "add", "claude", "work", "--way", "key"]
    assert cli.main([*add, "--env", "ANTHROPIC_API_KEY"]) == 0
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    return project


def _places(project: Path) -> dict[str, Path]:
    """A file within the work, one outside of it, and one of whatever else is kept."""
    root = project.parent
    account = Path(os.environ["XDG_DATA_HOME"], "hmz/providers/claude/work")
    places = {
        "work": project / "inside",
        "outside": root / "outside",
        "claude": root / "claude/settings.json",
        "talker": root / "home/.talker/settings.json",
        "account": next(one for one in account.rglob("*") if one.is_file()),
        "settings": Path(os.environ["XDG_CONFIG_HOME"], "hmz/settings.toml"),
    }
    for one in places.values():
        one.parent.mkdir(parents=True, exist_ok=True)
        if not one.exists():
            one.write_text("{}")
    return places


def _ran(chat: Had) -> dict[str, str]:
    """What each place let, as the command of a chat said."""
    (shell,) = chat.heard.of("shell")
    assert shell["status"] == 0, shell["err"]
    return dict(line.split(":") for line in shell["out"].split())


def _tries(project: Path, agent: str, permission: str) -> dict[str, str]:
    places = _places(project)
    named = " ".join(f"{name}={at}" for name, at in places.items())
    line = "!" + TRIES.format(places=named)
    return _ran(had(project, "hello", line, agent=agent, permission=permission))


@pytest.mark.parametrize("native", [False, True], ids=["", "native"])
@pytest.mark.parametrize("agent", [AGENT, AGENT.replace("/", "@work/", 1), TALKER])
def test_a_command_under_read_only_writes_nothing(
    project: Path, agent: str, native: bool
) -> None:
    if native:
        setting("sandbox", "native", value=["claude", "talker"])
    assert _tries(project, agent, "read-only") == {
        **dict.fromkeys(("work", "outside", "claude", "talker"), "r"),
        **dict.fromkeys(("account", "settings"), ""),
    }


@pytest.mark.usefixtures("apart")
@pytest.mark.parametrize("native", [False, True], ids=["", "native"])
@pytest.mark.parametrize("agent", [AGENT, AGENT.replace("/", "@work/", 1), TALKER])
def test_a_command_under_workspace_write_writes_the_work_alone(
    project: Path, agent: str, native: bool
) -> None:
    if native:
        setting("sandbox", "native", value=["claude", "talker"])
    assert _tries(project, agent, "workspace-write") == {
        "work": "rw",
        **dict.fromkeys(("outside", "claude", "talker"), "r"),
        **dict.fromkeys(("account", "settings"), ""),
    }


@pytest.mark.parametrize("agent", [AGENT, TALKER])
def test_a_command_under_danger_full_access_is_held_to_nothing(
    project: Path, agent: str
) -> None:
    could = _tries(project, agent, "danger-full-access")
    assert set(could.values()) == {"rw"}


@pytest.mark.parametrize("agent", [AGENT, TALKER])
def test_a_command_is_held_to_what_the_chat_was_last_set_to(
    project: Path, agent: str
) -> None:
    chat = had(
        project,
        "hello",
        "!echo x > ran",
        agent=agent,
        permission="danger-full-access",
        between=lambda link: link.chat_set(permission="read-only"),
    )

    (shell,) = chat.heard.of("shell")
    assert shell["status"] != 0
    assert not (project / "ran").exists()


@pytest.mark.parametrize("permission", ["read-only", "workspace-write"])
def test_a_command_that_nothing_can_hold_is_not_run(
    project: Path, permission: str
) -> None:
    unfenced.cannot_fence()
    chat = had(project, "hello", "!echo x > ran", agent=TALKER, permission=permission)

    (shell,) = chat.heard.of("shell")
    assert (shell["status"], shell["out"]) == (126, "")
    assert shell["err"], "it says why"
    assert not (project / "ran").exists()


@pytest.mark.parametrize("agent", [AGENT, TALKER])
@pytest.mark.parametrize("native", [False, True], ids=["", "native"])
def test_a_command_on_another_machine_is_run_only_where_nothing_is_to_hold_it(
    project: Path, agent: str, native: bool
) -> None:
    if native:
        setting("sandbox", "native", value=["claude", "talker"])
    there = project.parent / "far/work"
    for permission in ("read-only", "workspace-write", "danger-full-access"):
        line, env = f"!echo x > {permission}", f"ssh@[there]{there}"
        chat = had(project, line, agent=agent, permission=permission, env=env)

        (shell,) = chat.heard.of("shell")
        is_free = permission == "danger-full-access"
        assert shell["status"] == (0 if is_free else 126), shell["err"]
        assert ("another machine" in shell["err"]) is not is_free
        assert (there / permission).exists() is is_free


@pytest.mark.parametrize("agent", [AGENT, TALKER])
def test_a_held_command_goes_with_its_chat(project: Path, agent: str) -> None:
    said = f"600.{project.parent.stat().st_ino}"

    def running() -> list[psutil.Process]:
        found: list[psutil.Process] = []
        for one in psutil.process_iter():
            with contextlib.suppress(psutil.Error):
                if one.cmdline() == ["sleep", said]:
                    found.append(one)
        return found

    slot = where.chat()
    with local.attach("sdk", workspace=project, slot=slot) as link:
        link.chat(agent, f"!sleep {said}", permission="read-only")
        assert until(running, 60)
        host = local.running(project, slot=slot)
        assert host is not None
        assert host.stop()
        assert until(lambda: not running(), 60)
