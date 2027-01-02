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
from typing import TYPE_CHECKING, Any

import psutil
import pytest

from hmz import cli
from hmz.sdk import Refused
from hmz.sdk._internal import where
from hmz.sdk._internal.reach import local
from tests.support import homes, unfenced
from tests.support.chatting import had
from tests.support.doubles_core import AGENT, install
from tests.support.doubles_daemon import Heard, until
from tests.support.doubles_ssh import faked
from tests.support.homes import setting

if TYPE_CHECKING:
    from tests.support.chatting import Had

pytestmark = pytest.mark.usefixtures("daemon")

DOUBLES = Path(__file__).parents[2] / "packages/hmz-daemon/tests/doubles"

#: A coding agent of somebody's, and the same one as it would run such a command itself.
TALKER = "talker/m:high"
CALLER = "talker/other:high"
AGENTS = [AGENT, TALKER, CALLER]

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


@pytest.fixture
def agent() -> str:
    """The coding agent of a test that names none."""
    return CALLER


@pytest.fixture(autouse=True)
def _calls(agent: str, project: Path) -> None:
    """Has the coding agent be one that would run the command itself, where it is to."""
    del project  # Whose home it is in.
    if agent == CALLER:
        calls = Path.home() / ".talker/calls"
        calls.parent.mkdir(parents=True, exist_ok=True)
        calls.touch()


def _places(project: Path) -> dict[str, Path]:
    """A file within the work, one outside of it, and one of whatever else is kept."""
    root = project.parent
    account = Path(os.environ["XDG_DATA_HOME"], "hmz/providers/claude/work")
    places = {
        "work": project / "inside",
        "outside": root / "outside",
        "claude": root / "claude/settings.json",
        "talker": Path.home() / ".talker/settings.json",
        "account": next(one for one in account.rglob("*") if one.is_file()),
        "settings": Path(os.environ["XDG_CONFIG_HOME"], "hmz/settings.toml"),
    }
    for one in places.values():
        one.parent.mkdir(parents=True, exist_ok=True)
        if not one.exists():
            one.write_text("{}")
    return places


def _line(places: dict[str, Path]) -> str:
    named = " ".join(f"{name}={at}" for name, at in places.items())
    return "!" + TRIES.format(places=named)


def _ran(chat: Had) -> dict[str, str]:
    """What each place let, as the command of a chat said."""
    (shell,) = chat.heard.of("shell")
    assert shell["status"] == 0, shell["err"]
    return dict(line.split(":") for line in shell["out"].split())


def _tries(project: Path, agent: str, permission: str) -> dict[str, str]:
    line = _line(_places(project))
    return _ran(had(project, "hello", line, agent=agent, permission=permission))


@pytest.mark.parametrize("native", [False, True], ids=["", "native"])
@pytest.mark.parametrize("agent", [*AGENTS, AGENT.replace("/", "@work/", 1)])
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
@pytest.mark.parametrize("agent", [*AGENTS, AGENT.replace("/", "@work/", 1)])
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


@pytest.mark.parametrize("agent", AGENTS)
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


@pytest.mark.parametrize("sigil", ["!", "!!"])
def test_a_command_is_held_whoever_would_run_it_otherwise(
    project: Path, sigil: str
) -> None:
    """One said as `!!` is run the same way, and its output is shown to the person alone."""
    line = f"{sigil}echo printed; echo x > {project.parent}/beyond"
    given: dict[str, Any] = {"agent": CALLER, "permission": "read-only"}
    chat = had(project, "hello", line, "and on", "recall", **given)

    (shell,) = chat.heard.of("shell")
    assert (shell["command"], shell["out"]) == (line.removeprefix(sigil), "printed\n")
    assert shell["status"] != 0
    assert not (project.parent / "beyond").exists()
    # What the coding agent was given, which the command itself is none of.
    *_, recalled = chat.shown
    assert "and on" in recalled
    assert not any(one.startswith("!") for one in recalled.splitlines())
    assert ("printed" in recalled) is (sigil == "!")


@pytest.mark.parametrize("sigil", ["!", "!!"])
def test_a_command_of_a_chat_held_to_nothing_is_the_coding_agents_own(
    project: Path, sigil: str
) -> None:
    line = f"{sigil}echo x > ran"
    given: dict[str, Any] = {"agent": CALLER, "permission": "danger-full-access"}
    chat = had(project, "hello", line, "recall", **given)

    assert not chat.heard.of("shell")
    assert chat.shown[-1].splitlines()[-1] == line


@pytest.mark.parametrize("agent", [TALKER, CALLER])
@pytest.mark.parametrize("permission", ["read-only", "workspace-write"])
@pytest.mark.parametrize("is_there", [False, True], ids=["here", "there"])
def test_a_command_that_nothing_can_hold_is_not_run(
    project: Path, agent: str, permission: str, *, is_there: bool
) -> None:
    unfenced.cannot_fence()
    at = _there(project) if is_there else project
    given: dict[str, Any] = {"env": f"ssh@[there]{at}"} if is_there else {}
    line = "!echo x > ran"
    if is_there:
        chat = had(project, line, agent=agent, permission=permission, **given)
    else:
        # Where nothing can hold its coding agent either, which a chat is not begun with.
        with pytest.raises(Refused, match="cannot be held to its permission"):
            had(project, line, agent=agent, permission=permission)
        assert not (at / "ran").exists()
        chat = had(
            project,
            "hello",
            line,
            agent=agent,
            permission="danger-full-access",
            between=lambda link: link.chat_set(permission=permission),
        )

    (shell,) = chat.heard.of("shell")
    assert (shell["status"], shell["out"]) == (126, "")
    assert "fence" in shell["err"], "it says why"
    assert not (at / "ran").exists()


def _there(project: Path) -> Path:
    """The directory of the work on the other machine."""
    return project.parent / "far/work"


@pytest.mark.usefixtures("apart")
@pytest.mark.parametrize("native", [False, True], ids=["", "native"])
@pytest.mark.parametrize("agent", AGENTS)
def test_a_command_on_another_machine_is_held_there(
    project: Path, agent: str, native: bool
) -> None:
    if native:
        setting("sandbox", "native", value=["claude", "talker"])
    there, far = _there(project), project.parent / "far/there"
    kept = homes.places(far / "hmz")
    places = {
        "work": there / "inside",
        "outside": there.parent / "outside",
        "home": far / "home/.talker/settings.json",
        "settings": Path(kept["XDG_CONFIG_HOME"], "hmz/settings.toml"),
        "account": Path(kept["XDG_DATA_HOME"], "hmz/providers/talker/work/kept"),
    }
    for one in places.values():
        one.parent.mkdir(parents=True, exist_ok=True)
        one.write_text("{}")
    for permission, work in (("read-only", "r"), ("workspace-write", "rw")):
        env = f"ssh@[there]{there}"
        line = _line(places)
        chat = had(project, line, agent=agent, permission=permission, env=env)
        assert _ran(chat) == {
            "work": work,
            **dict.fromkeys(("outside", "home"), "r"),
            **dict.fromkeys(("settings", "account"), ""),
        }


@pytest.mark.parametrize("agent", [AGENT, TALKER])
def test_a_command_on_another_machine_held_to_nothing_is_run_there(
    project: Path, agent: str
) -> None:
    there = _there(project)
    given: dict[str, Any] = {
        "permission": "danger-full-access",
        "env": f"ssh@[there]{there}",
    }
    chat = had(project, f"!pwd; echo x > {there.parent}/ran", agent=agent, **given)

    (shell,) = chat.heard.of("shell")
    assert (shell["status"], shell["out"]) == (0, f"{there}\n"), shell["err"]
    assert (there.parent / "ran").exists()


def _sleeping(said: str) -> list[psutil.Process]:
    """The processes that sleep for so long, as a command of a test has them do."""
    found: list[psutil.Process] = []
    for one in psutil.process_iter():
        with contextlib.suppress(psutil.Error):
            if one.cmdline() == ["sleep", said]:
                found.append(one)
    return found


@pytest.mark.parametrize("agent", AGENTS)
@pytest.mark.parametrize("is_there", [False, True], ids=["here", "there"])
def test_a_held_command_goes_with_its_chat(
    project: Path, agent: str, *, is_there: bool
) -> None:
    said = f"600.{project.parent.stat().st_ino}"
    given: dict[str, Any] = {"env": f"ssh@[there]{_there(project)}"} if is_there else {}
    slot = where.chat()
    with local.attach("sdk", workspace=project, slot=slot) as link:
        link.chat(agent, f"!sleep {said}", permission="read-only", **given)
        assert until(lambda: _sleeping(said), 60)
        host = local.running(project, slot=slot)
        assert host is not None
        assert host.stop()
        assert until(lambda: not _sleeping(said), 60)


@pytest.mark.parametrize("is_there", [False, True], ids=["here", "there"])
def test_a_held_command_its_harness_would_run_is_a_turn_to_stop(
    project: Path, *, is_there: bool
) -> None:
    said = f"600.{project.parent.stat().st_ino}"
    given: dict[str, Any] = {"env": f"ssh@[there]{_there(project)}"} if is_there else {}
    slot, heard = where.chat(), Heard()

    def shown() -> list[str]:
        return [one["text"] for one in heard.of("asked") if one["mode"] == "listen"]

    with local.attach("sdk", workspace=project, slot=slot) as link:
        link.heard(heard)
        link.chat(CALLER, "echo one", permission="read-only", **given)
        assert until(lambda: shown() == ["one"], 60)
        host = local.running(project, slot=slot)
        assert host is not None
        # With one more that it started.
        link.chat_say(f"!sleep {said} & sleep {said}")
        assert until(lambda: len(_sleeping(said)) == 2, 60)
        assert host.status()["turn"] == "running"
        # An app is told so as well, a moment after, and offers to stop it.
        assert until(lambda: heard.of("run")[-1]["turn"] == "running", 20)

        link.chat_stop()

        assert until(lambda: len(shown()) == 2, 20)
        assert shown()[1] == "That turn was stopped."
        assert host.status()["turn"] == "done"
        link.chat_say("echo two")
        assert until(lambda: len(shown()) == 3, 20)
        assert shown()[2] == "two"
        assert until(lambda: not _sleeping(said), 20)
    assert heard.of("shell") == []
