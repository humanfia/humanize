"""A flow rewinds no working tree that a session of another epic or chat is working in.

A flow does what its task says, step by step, in a git repository; beside it a chat, or another
epic, has a turn open that lasts until the test lets it go. Every agent is the stand-in `claude`.
"""

from __future__ import annotations

import json
import subprocess
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any, cast

import pytest

from hmz.sdk import Hmz
from hmz.sdk._internal import where
from hmz.sdk._internal.reach import local
from tests.support.doubles_core import AGENT, install
from tests.support.doubles_daemon import Heard, hosting, until, written

if TYPE_CHECKING:
    from collections.abc import Generator, Iterator
    from pathlib import Path

pytestmark = [pytest.mark.timeout(180)]

FLOW = """
import asyncio
import json
import pathlib

from hmz.flows import (
    Agent, AgentCollection, EnvCollection, FlowParams, GitEnvMixin, LocalEnv, Permission,
    RewindError, flow,
)


class Repo(LocalEnv, GitEnvMixin): ...


class Free(Agent):
    permission = Permission(preset="danger-full-access")


class Agents(AgentCollection):
    worker: Free


class Envs(EnvCollection):
    code: Repo


async def exists(path):
    while not pathlib.Path(path).exists():
        await asyncio.sleep(0.02)


async def rewinds(env, ref):
    try:
        await env.rewind(ref)
    except RewindError as why:
        return str(why)
    return None


@flow(agents=AgentCollection, envs=Envs, params=FlowParams)
async def main(task, *, agents, envs, params, ctx):
    "Rewinds, and says what it was refused with; and once more when what it is told of is there."
    said = [await rewinds(envs["code"], "HEAD")]
    for path in json.loads(task):
        await exists(path)
        said.append(await rewinds(envs["code"], "HEAD"))
    return said


@flow(agents=Agents, envs=Envs, params=FlowParams)
async def works(task, *, agents, envs, params, ctx):
    "Has its agent take the turn it is told, and rewinds meanwhile where it is to."
    begun, prompt, over = json.loads(task)
    worker = agents["worker"]
    turn = asyncio.create_task(worker.run(prompt, session=await worker.spawn(), env=envs["code"]))
    said = None
    if over:
        await exists(begun)
        said = await rewinds(envs["code"], "HEAD")
        pathlib.Path(over).touch()
    await turn
    return said
"""


def _git(at: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(at), *args], check=True, capture_output=True, text=True
    ).stdout.strip()


@pytest.fixture
def repository(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """A repository of one commit whose working tree has since been changed."""
    at = install(tmp_path, monkeypatch)
    written(at, "steps", FLOW)
    _git(at, "init", "-q", "-b", "main")
    _git(at, "config", "user.email", "a@example.com")
    _git(at, "config", "user.name", "Ada")
    _git(at, "config", "commit.gpgsign", "false")
    (at / "below").mkdir()
    (at / "below" / "text").write_text("committed")
    (at / ".gitignore").write_text(".hmz/\n")
    _git(at, "add", "-A")
    _git(at, "commit", "-q", "-m", "first")
    (at / "below" / "text").write_text("staged")
    _git(at, "add", "-A")
    (at / "below" / "text").write_text("changed")
    (at / "new").write_text("untracked")
    with hosting():
        yield at


def _stands(at: Path) -> list[str]:
    """The commit, the index and the files, as git and the disk say them."""
    text = (at / "below" / "text").read_text()
    new = (at / "new").exists()
    return [_git(at, "rev-parse", "HEAD"), _git(at, "ls-files", "-s"), text, str(new)]


def _long(tmp_path: Path) -> tuple[str, Path, Path]:
    """What has the stand-in's turn go on, and the files that say it began and that end it."""
    begun, over = tmp_path / "begun", tmp_path / "over"
    waits = f"touch '{begun}'; while [ ! -e '{over}' ]; do sleep 0.02; done"
    return "run: " + json.dumps([["sh", "-c", waits]]), begun, over


@contextmanager
def _chatting(workspace: Path, prompt: str, env: str) -> Generator[tuple[str, Heard]]:
    """A chat whose first turn is that prompt: its name, and what is heard of it."""
    heard = Heard()
    with local.attach("sdk", workspace=workspace, slot=where.chat()) as link:
        link.heard(heard)
        yield (
            link.chat(AGENT, prompt, permission="danger-full-access", env=env)["chat"],
            heard,
        )


def _waits(heard: Heard) -> bool:
    return any(one.get("mode") == "listen" for one in heard.of("asked"))


def _rewinds(at: Path, *after: Path) -> list[Any]:
    """What the flow's rewinds were refused with, or None for each that was not."""
    task = json.dumps([str(one) for one in after])
    return cast(
        "list[Any]", Hmz(at).run("./steps:main", task, budget={"cost": 1}).run()
    )


def _is_put_back(at: Path) -> bool:
    return (at / "below" / "text").read_text() == "committed" and not (
        at / "new"
    ).exists()


@pytest.mark.parametrize("where_at", ["root", "link"])
def test_a_chat_at_work_there_is_not_rewound(
    repository: Path, tmp_path: Path, where_at: str
) -> None:
    """Refused naming the chat, wherever in the tree and however it got there."""
    link = tmp_path / "link"
    link.symlink_to(repository / "below")
    env = "" if where_at == "root" else f"local{link}"
    prompt, begun, over = _long(tmp_path)
    before = _stands(repository)
    with _chatting(repository, prompt, env) as (chat, heard):
        assert until(begun.exists)
        (why,) = _rewinds(repository)
        assert why is not None
        assert chat in why
        assert _stands(repository) == before
        over.touch()
        assert until(lambda: _waits(heard))
        assert _rewinds(repository) == [None]
        assert _is_put_back(repository)


def test_another_epic_at_work_there_is_not_rewound(
    repository: Path, tmp_path: Path
) -> None:
    """Refused naming the epic, whose own rewind its own turn does not stop."""
    prompt, begun, over = _long(tmp_path)
    before = _stands(repository)
    task = json.dumps([str(begun), prompt, ""])
    agents = {"worker": AGENT}
    run = Hmz(repository).run("./steps:works", task, agents=agents, budget={"cost": 1})
    run.start()
    assert until(begun.exists)
    (why,) = _rewinds(repository)
    assert run.epic
    assert why is not None
    assert run.epic in why
    assert _stands(repository) == before
    over.touch()
    assert run.wait(60)
    assert _rewinds(repository) == [None]
    assert _is_put_back(repository)


def test_a_turn_of_its_own_stops_no_rewind(repository: Path, tmp_path: Path) -> None:
    """A flow rewinds under an agent of its own, as it always did."""
    prompt, begun, over = _long(tmp_path)
    task = json.dumps([str(begun), prompt, str(over)])
    agents = {"worker": AGENT}
    run = Hmz(repository).run("./steps:works", task, agents=agents, budget={"cost": 1})
    assert run.run() is None
    assert (repository / "below" / "text").read_text() == "committed"


def test_a_worktree_is_a_tree_of_its_own(repository: Path, tmp_path: Path) -> None:
    """A turn in another worktree of the repository stops no rewind."""
    apart = tmp_path / "apart"
    _git(repository, "worktree", "add", "-q", "--detach", str(apart))
    prompt, begun, over = _long(tmp_path)
    with _chatting(repository, prompt, f"local{apart}"):
        assert until(begun.exists)
        assert _rewinds(repository) == [None]
        assert _is_put_back(repository)
        over.touch()


def test_a_turn_asked_for_meanwhile_waits(repository: Path, tmp_path: Path) -> None:
    """No turn opens in a tree while a flow's rewind of it is going."""
    slow, go = tmp_path / "slow", tmp_path / "go"
    waits = f"touch '{slow}'; while [ ! -e '{go}' ]; do sleep 0.02; done; cat"
    _git(repository, "config", "filter.slow.smudge", waits)
    (repository / ".git" / "info" / "attributes").write_text("text filter=slow\n")
    prompt, begun, over = _long(tmp_path)
    over.touch()
    run = Hmz(repository).run("./steps:main", "[]", budget={"cost": 1})
    run.start()
    assert until(slow.exists)
    with _chatting(repository, prompt, "") as (_, heard):
        assert not until(begun.exists, 3)
        go.touch()
        assert run.wait(60)
        assert run.result == [None]
        assert until(lambda: _waits(heard))
        assert begun.exists()
