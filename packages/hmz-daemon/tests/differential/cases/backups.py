"""`backups.*` and `runs.backup`: epics backed up to a git repository, and brought back."""

from __future__ import annotations

import json
import shutil
import subprocess
import time
from typing import TYPE_CHECKING

from records import Record, began

from . import case
from .runs import DONE, HOST, ONE, SPENT, TWO

if TYPE_CHECKING:
    from pathlib import Path

    from sides import Side

GIT = {
    r"/calls/\d+/found/.*manifest.json/(python|machine)": "who made it, which is no Python",
    r"/files/.*/manifest\.json/text": "the same, as it is kept",
}


def git(at: Path, *said: str) -> str:
    return subprocess.run(
        ["git", "-C", str(at), *said], check=True, capture_output=True, text=True
    ).stdout


def repository(on: Side, name: str) -> Path:
    at = on.root / name
    at.mkdir()
    git(at, "init", "-q", "--bare", "--initial-branch=main")
    return at


def target(name: str, url: Path | str, more: str = "") -> str:
    return f'[[backup.targets]]\nname = "{name}"\nurl = "{url}"\n{more}'


def went(epic: Record, many: int) -> None:
    """Waits for so many backups of an epic to have gone some way."""
    until = time.monotonic() + 30
    while (epic.at / epic.own).read_text().count('"backed"') < many:
        assert time.monotonic() < until
        time.sleep(0.05)


@case(drives=True, differs=GIT, due=HOST)
def kept(on: Side) -> None:
    own = repository(on, "own.git")
    on.settings(
        target("own", own)
        + target("gone", on.root / "gone.git")
        + target("own", "/other")
    )
    epic = Record(
        on, ONE, began(on, task="at https://me:pass@host/x", backup=["own"]), SPENT
    )
    epic.registers("out.txt", b"made")
    epic.says(DONE)
    chat = Record(on, TWO, began(on, kind="chat", flow=""), DONE, chat=True)
    client = on.start()
    client.call("runs.backup", name=ONE)
    went(epic, 1)
    # Nothing has changed but how it was backed up: no commit is made of that.
    client.call("runs.backup", name=ONE, to=["own", "own"])
    went(epic, 2)
    client.call("runs.backup", name=ONE, to=[])
    client.call("runs.backup", name=ONE, to=["no", "own", "none"])
    client.call("runs.backup", name=ONE, to=[1])
    client.call("runs.backup", name=TWO)
    client.call("runs.backup", name="none")
    on.says("commits", git(own, "log", "--format=%s %an", "main").splitlines())
    names = git(own, "ls-tree", "-r", "--name-only", "main").splitlines()
    files = {one: git(own, "show", f"main:{one}") for one in names}
    on.says(
        "files",
        {name: json.loads(said) if name.endswith("manifest.json") else said
         for name, said in files.items()},
    )  # fmt: skip
    client.call("backups.epics", target="own")
    client.call("backups.epics", target="no")
    key = names[0].rsplit("/", 1)[0]
    client.call("backups.pull", target="own", key=key)
    shutil.rmtree(epic.at)
    client.call("backups.epics", target="own")
    for bad in ("a/b", "a/b/c/d", "a//c", "a/../c", "a/.b/c", "a/b/c", f"{key}x"):
        client.call("backups.pull", target="own", key=bad)
    client.call("backups.pull", target="own", key=key)
    client.call("runs.get", name=ONE)
    assert chat.at.is_dir()


@case()
def none_set(on: Side) -> None:
    epic = Record(on, ONE, began(on), DONE)
    client = on.start()
    client.call("runs.backup", name=ONE)
    client.call("backups.epics", target="own")
    client.call("backups.pull", target="own", key="a/b/c")
    assert epic.at.is_dir()
