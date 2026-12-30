"""Epics backed up to git repositories, with git itself stood in for."""

from __future__ import annotations

import json
import shutil
import socket
import subprocess
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any
from unittest.mock import Mock
from urllib.parse import unquote

import pytest

from hmz.places import machine
from hmz.runtime import backing
from hmz.runtime.epic import Epic, chats, read
from hmz.runtime.exporting import REDACTED, unpacked
from hmz.runtime.settings import Target

if TYPE_CHECKING:
    from collections.abc import Iterable
    from pathlib import Path

LAB = Target("lab", "ssh://me:pw@host/epics", policies=("session", "end"))
HOME = Target("home", "/srv/epics", policies=("interval",), every=60)


@pytest.fixture(autouse=True)
def configured(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(backing, "configured", lambda: ((LAB, HOME), ("lab",)))
    monkeypatch.setattr(socket, "gethostname", lambda: "box.example.com")


@dataclass
class Git:
    """What git was asked, and what it answers: everything goes, the branch is new."""

    asked: list[list[str]] = field(default_factory=list[list[str]])
    refuses: str = ""
    refused: str = "push"

    def __call__(self, argv: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        said = argv[3:] if argv[:2] == ["git", "-C"] else argv[1:]
        self.asked.append(said)
        failed = (
            said[:1] == ["rev-parse"]
            or said[:3] == ["diff", "--cached", "--quiet"]
            or said == ["config", "user.email"]
            or (said[:1] == [self.refused] and bool(self.refuses))
        )
        return subprocess.CompletedProcess(argv, int(failed), "", self.refuses)


@pytest.fixture
def git(monkeypatch: pytest.MonkeyPatch) -> Git:
    made = Git()
    monkeypatch.setattr(subprocess, "run", made)
    return made


@pytest.fixture
def ran(tmp_path: Path) -> Path:
    workspace = tmp_path / "project"
    workspace.mkdir()
    with Epic("ralph", "fix it with sk-ant-abcdefghijklmnopq", workspace) as one:
        pass
    return one.path


def test_no_names_are_the_defaults_and_names_are_checked() -> None:
    assert backing.chosen(None) == ("lab",)
    assert backing.chosen(["home", "lab", "home"]) == ("home", "lab")
    assert backing.chosen([]) == ()
    with pytest.raises(ValueError, match="no backup target is named x, y"):
        backing.chosen(["lab", "x", "y"])


def test_an_epic_goes_under_this_machine_and_its_workspace(ran: Path) -> None:
    assert backing.where(ran) == f"box/{ran.parent.name}/{ran.name}"


def test_an_epic_is_committed_and_pushed_and_says_so(git: Git, ran: Path) -> None:
    backing.push(ran, ["lab"], "manual")

    assert backing.wait(10)
    clone = machine() / "backup" / "lab"
    into = backing.where(ran)
    assert (clone / into / "epic.jsonl").is_file()
    assert "sk-ant-" not in (clone / into / "epic.jsonl").read_text()
    assert (clone / into / "manifest.json").is_file()
    assert ["config", "remote.origin.url", LAB.url] in git.asked
    assert ["symbolic-ref", "HEAD", "refs/heads/main"] in git.asked
    assert ["commit", "-q", "-m", f"Back up epic {ran.name} (manual)"] in git.asked
    assert ["push", "-q", "origin", "HEAD:refs/heads/main"] in git.asked
    said = read(ran)
    assert said is not None
    assert said.backed["lab"]["ok"] is True
    assert said.backed["lab"]["why"] == "manual"


def test_a_linked_backup_destination_is_refused_before_cleanup(
    git: Git, ran: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    destination = machine() / "backup" / LAB.name / backing.where(ran)
    destination.parent.parent.mkdir(parents=True)
    destination.parent.symlink_to(tmp_path, target_is_directory=True)
    cleanup = Mock()
    monkeypatch.setattr(shutil, "rmtree", cleanup)

    backing.push(ran, [LAB.name], "manual")

    assert backing.wait(10)
    said = read(ran)
    assert said is not None
    assert said.backed[LAB.name]["ok"] is False
    assert backing.where(ran) in said.backed[LAB.name]["error"]
    cleanup.assert_not_called()
    assert not (tmp_path / ran.name).exists()


def test_a_push_refused_twice_is_said_with_no_credential_in_it(
    git: Git, ran: Path
) -> None:
    git.refuses = "rejected by https://me:pw@host/epics"

    backing.push(ran, ["lab"], "end")

    assert backing.wait(10)
    assert sum(one[:1] == ["push"] for one in git.asked) == 2
    said = read(ran)
    assert said is not None
    assert said.backed["lab"]["ok"] is False
    assert said.backed["lab"]["error"] == f"rejected by https://{REDACTED}@host/epics"


def test_a_target_since_gone_from_settings_is_said(git: Git, ran: Path) -> None:
    backing.push(ran, ["gone"], "manual")

    assert backing.wait(10)
    said = read(ran)
    assert said is not None
    assert said.backed["gone"]["error"] == "no backup target is named gone"
    assert git.asked == []


def test_nothing_queued_is_nothing_to_wait_for() -> None:
    assert backing.wait(0)


def test_each_policy_backs_up_to_the_targets_that_hold_it(
    monkeypatch: pytest.MonkeyPatch, ran: Path
) -> None:
    pushed: list[tuple[Any, ...]] = []

    def push(epic: Path, names: Iterable[str], why: str) -> None:
        pushed.append((epic, tuple(names), why))

    monkeypatch.setattr(backing, "push", push)

    keeping = backing.Keeping(ran, ["lab", "home"])
    keeping.closed()
    keeping.ended()

    assert pushed == [(ran, ("lab",), "session"), (ran, ("lab",), "end")]


def test_an_epic_backed_up_nowhere_asks_nothing_of_settings(
    monkeypatch: pytest.MonkeyPatch, ran: Path
) -> None:
    def asked() -> None:
        raise AssertionError

    monkeypatch.setattr(backing, "configured", asked)

    backing.Keeping(ran, ()).ended()


def _held(ran: Path) -> str:
    """The epic as a target holds it, in this machine's clone of it."""
    key = f"other/{ran.parent.name}/{ran.name}"
    unpacked(ran, machine() / "backup" / "lab" / key)
    return key


def test_a_target_lists_the_epics_it_holds_after_a_fetch(git: Git, ran: Path) -> None:
    key = _held(ran)

    held = backing.listed("lab")

    assert ["fetch", "-q", "--prune", "origin"] in git.asked
    assert [one.key for one in held] == [key]
    one = held[0]
    assert (one.machine, one.epic, one.flow) == ("other", ran.name, "ralph")
    assert one.chat is False
    said = read(ran)
    assert said is not None
    assert (one.workspace, one.began, one.ended, one.how) == (
        said.workspace,
        said.began,
        said.ended,
        said.how,
    )
    assert "sk-ant-" not in one.task


def test_an_epic_pulled_lands_as_an_import_saying_where_it_came_from(
    git: Git, ran: Path
) -> None:
    key = _held(ran)
    shutil.rmtree(ran)

    at = backing.pulled("lab", key)

    assert at == ran
    said = read(at)
    assert said is not None
    assert said.flow == "ralph"
    came = [
        json.loads(line)
        for line in (at / "epic.jsonl").read_text().splitlines()
        if '"imported"' in line
    ]
    assert came[-1]["from"] == f"{key} on lab (ssh://{REDACTED}@host/epics)"


def test_an_epic_still_here_is_not_pulled_again(git: Git, ran: Path) -> None:
    key = _held(ran)

    with pytest.raises(ValueError, match="already here"):
        backing.pulled("lab", key)


@pytest.mark.parametrize("key", ["a/b", "/etc/x", "a/../b", "a/b/c/d", "a/b/none"])
def test_a_key_that_names_no_epic_held_is_refused(git: Git, key: str) -> None:
    with pytest.raises(ValueError, match=r"is not|holds no epic"):
        backing.pulled("lab", key)


def test_an_epic_reached_through_a_link_in_the_repository_is_not_one(
    git: Git, ran: Path
) -> None:
    key = _held(ran)
    clone = machine() / "backup" / "lab"
    (clone / "linked").symlink_to(clone / "other")
    linked = "linked/" + key.split("/", 1)[1]

    assert [one.key for one in backing.listed("lab")] == [key]
    with pytest.raises(ValueError, match="holds no epic"):
        backing.pulled("lab", linked)


def test_a_target_settings_has_none_of_lists_nothing(git: Git) -> None:
    with pytest.raises(ValueError, match="no backup target is named gone"):
        backing.listed("gone")
    assert git.asked == []


def test_a_chat_an_earlier_humanize_backed_up_as_an_epic_is_listed_as_a_chat(
    git: Git, ran: Path
) -> None:
    del git
    record = ran / "epic.jsonl"
    record.write_text(record.read_text().replace('"kind": "flow"', '"kind": "chat"'))
    key = _held(ran)

    (held,) = backing.listed("lab")

    assert (held.key, held.chat) == (key, True)
    shutil.rmtree(ran)
    # And pulled among the chats, where a chat of its name would be here already.
    at = backing.pulled("lab", key)
    assert chats() == [at]
    assert (at / "chat.jsonl").is_file()
    with pytest.raises(ValueError, match="already here"):
        backing.pulled("lab", key)


@pytest.fixture
def chat(tmp_path: Path) -> Path:
    workspace = tmp_path / "project"
    workspace.mkdir(exist_ok=True)
    with Epic("", "what is here?", workspace, kind="chat") as one:
        pass
    return one.path


def test_a_chat_a_target_holds_is_listed_as_one_and_pulled_among_the_chats(
    git: Git, ran: Path, chat: Path
) -> None:
    del git
    keys = [_held(ran), _held(chat)]

    held = backing.listed("lab")

    assert [(one.key, one.chat) for one in held] == [(keys[0], False), (keys[1], True)]
    assert (held[1].epic, held[1].flow, held[1].task) == (
        chat.name,
        "",
        "what is here?",
    )

    with pytest.raises(ValueError, match="already here"):
        backing.pulled("lab", keys[1])
    shutil.rmtree(chat)

    at = backing.pulled("lab", keys[1])

    # Among the chats of the workspace it was had in, never among its epics.
    assert at == chat
    assert chats() == [chat]
    said = read(at)
    assert said is not None
    assert (said.kind, said.task) == ("chat", "what is here?")
    came = [
        json.loads(line)
        for line in (at / "chat.jsonl").read_text().splitlines()
        if '"imported"' in line
    ]
    assert came[-1]["from"] == f"{keys[1]} on lab (ssh://{REDACTED}@host/epics)"


@pytest.mark.parametrize("asked", ["fetch", "push"])
@pytest.mark.parametrize("signed", ["me:pw", "a%40b:pw", ":pw", "a%40b:x%20pw"])
def test_what_ssh_says_of_a_target_is_shown_without_what_signs_in(
    git: Git, ran: Path, monkeypatch: pytest.MonkeyPatch, asked: str, signed: str
) -> None:
    lab = Target("lab", f"ssh://{signed}@host/epics")
    monkeypatch.setattr(backing, "configured", lambda: ((lab,), ()))
    git.refuses, git.refused = f"{unquote(signed)}@host: Permission denied.", asked

    backing.push(ran, ["lab"], "end")

    assert backing.wait(10)
    said = read(ran)
    assert said is not None
    assert said.backed["lab"]["error"] == f"{REDACTED}@host: Permission denied."
