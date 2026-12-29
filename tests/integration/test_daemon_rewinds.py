"""`env.git.rewind` under the open turns of a workspace, held by hosts of their own.

A run that rewinds is held in one runner, and the agent working on the same files in another, by
the machine's own daemon: what is looked at is whether the files under its turn are left alone.
"""

from __future__ import annotations

import json
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING, Any

import pytest

from hmz import where
from hmz.model import Refused
from hmz.reach import local
from tests.support.doubles_core import AGENT, install
from tests.support.doubles_daemon import WAITS, Heard, hosting, until, written

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from hmz.reach.link import Link

pytestmark = [pytest.mark.timeout(120)]

#: Takes one turn saying the task, in the workspace.
WORKS = """
from hmz.flows import (
    Agent, AgentCollection, EnvCollection, FlowParams, LocalEnv, Permission, flow,
)


class Coder(Agent):
    permission = Permission(preset="danger-full-access")


class Agents(AgentCollection):
    coder: Coder


class Envs(EnvCollection):
    workspace: LocalEnv


@flow(agents=Agents, envs=Envs, params=FlowParams, name="works")
async def works(task, *, agents, envs, params, ctx):
    coder = agents["coder"]
    await coder.run(task, session=await coder.spawn(), env=envs["workspace"])
"""

#: Takes a first turn in the workspace, and one saying the task in a worktree of it.
MOVES = """
from hmz.flows import (
    Agent, AgentCollection, EnvCollection, FlowParams, ForkAgentMixin, GitWorktreeEnvMixin,
    LocalEnv, Permission, flow,
)


class Coder(Agent, ForkAgentMixin):
    permission = Permission(preset="danger-full-access")


class Agents(AgentCollection):
    coder: Coder


class Repo(LocalEnv, GitWorktreeEnvMixin): ...


class Envs(EnvCollection):
    workspace: Repo


@flow(agents=Agents, envs=Envs, params=FlowParams, name="moves")
async def moves(task, *, agents, envs, params, ctx):
    coder, workspace = agents["coder"], envs["workspace"]
    session = await coder.spawn()
    await coder.run("silent", session=session, env=workspace)
    tree = await workspace.derive_worktree()
    await coder.run(task, session=session, env=tree)
"""


def _git(at: Path, *args: str) -> None:
    said = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-C", str(at), *args]
    subprocess.run(said, check=True, capture_output=True)


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """A repository of one commit, whose `kept.txt` was changed since."""
    at = install(tmp_path, monkeypatch)
    for name, source in (("waits", WAITS), ("works", WORKS), ("moves", MOVES)):
        written(at, name, source)
    (at / "kept.txt").write_text("as committed\n")
    _git(at, "init", "-q")
    _git(at, "add", "-A")
    _git(at, "commit", "-qm", "first")
    (at / "kept.txt").write_text("worked on\n")
    with hosting():
        yield at


def _started(workspace: Path, flow: str, task: str, **said: Any) -> tuple[Link, Heard]:
    """An epic going in a host of its own, once it lists an environment."""
    link = local.attach("sdk", workspace=workspace, slot=where.chat("exec"))
    heard = Heard()
    link.heard(heard)
    link.start(f"./{flow}", task, budget={"cost": 1}, **said)
    assert until(lambda: _envs(heard))
    return link, heard


def _envs(heard: Heard) -> list[dict[str, Any]]:
    said = heard.of("envs")
    return said[-1]["envs"] if said else []


def _waiting(tmp_path: Path) -> str:
    """A prompt whose turn says it is open with a file, and ends once another is there."""
    script = f"touch {tmp_path}/began; until [ -e {tmp_path}/go ]; do sleep 0.05; done"
    return f"run: {json.dumps([['/bin/sh', '-c', script]])}"


def _rewinds(link: Link, env: str) -> str:
    """Why an environment was not rewound to its last commit, or "" where it was."""
    try:
        link.asked({"do": "env.git.rewind", "env": env, "ref": "HEAD"})
    except Refused as why:
        return str(why)
    return ""


def test_a_rewind_is_refused_under_a_turn_another_host_has_open(
    workspace: Path, tmp_path: Path
) -> None:
    works, worked = _started(
        workspace, "works", _waiting(tmp_path), agents={"coder": AGENT}
    )
    with works:
        assert until((tmp_path / "began").exists), worked.messages[-5:]
        rewinds, seen = _started(workspace, "waits", "forever")
        with rewinds:
            env = _envs(seen)[0]["id"]

            assert _rewinds(rewinds, env) == "coder is working here; stop it first"
            assert (workspace / "kept.txt").read_text() == "worked on\n"

            (tmp_path / "go").touch()
            assert until(lambda: worked.of("ended"))
            assert _rewinds(rewinds, env) == ""
            assert (workspace / "kept.txt").read_text() == "as committed\n"
            rewinds.stop()


def test_a_rewind_of_a_worktree_is_refused_under_the_session_that_moved_there(
    workspace: Path, tmp_path: Path
) -> None:
    link, heard = _started(
        workspace, "moves", _waiting(tmp_path), agents={"coder": AGENT}
    )
    with link:
        assert until((tmp_path / "began").exists), heard.messages[-5:]
        assert until(lambda: len(_envs(heard)) > 1)

        assert (
            _rewinds(link, _envs(heard)[1]["id"])
            == "coder is working here; stop it first"
        )
        (tmp_path / "go").touch()
        assert until(lambda: heard.of("ended"))


def test_a_turn_of_another_host_begins_once_the_rewind_is_over(
    workspace: Path, tmp_path: Path
) -> None:
    # Checking `kept.txt` out takes until it is let go of.
    smudge = f"touch {tmp_path}/rewinding; until [ -e {tmp_path}/on ]; do sleep 0.05; done; cat"
    _git(workspace, "config", "filter.slow.smudge", smudge)
    (workspace / ".git" / "info" / "attributes").write_text("kept.txt filter=slow\n")
    rewinds, seen = _started(workspace, "waits", "forever")
    with rewinds, ThreadPoolExecutor(1) as aside:
        rewinding = aside.submit(_rewinds, rewinds, _envs(seen)[0]["id"])
        assert until((tmp_path / "rewinding").exists)
        works, worked = _started(
            workspace, "works", _waiting(tmp_path), agents={"coder": AGENT}
        )
        with works:
            assert until(lambda: worked.of("opened"))
            time.sleep(2)
            assert not (tmp_path / "began").exists()

            (tmp_path / "on").touch()
            assert rewinding.result(60) == ""
            assert until((tmp_path / "began").exists)
            (tmp_path / "go").touch()
            assert until(lambda: worked.of("ended"))
        rewinds.stop()
