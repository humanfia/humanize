"""What an epic keeps of its environments is its line's: its own, and of those it goes on from.

Epics of one flow, each on a host of its own, work in one git repository. The flow does what its
task says, step by step, and answers what each step came to.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import pytest

from hmz.sdk import Hmz
from hmz.sdk.client import Client
from tests.support.doubles_anchor import fakes
from tests.support.doubles_daemon import hosting, project, until, written
from tests.support.records import under

if TYPE_CHECKING:
    from collections.abc import Iterator

    from hmz.sdk import Run

pytestmark = [pytest.mark.timeout(180)]

SNAPSHOTS = "refs/hmz/snapshots"

FLOW = """
import asyncio
import json
import pathlib

from hmz.flows import (
    AgentCollection, EnvCollection, FlowParams, GitEnvMixin, LocalEnv, RewindError,
    SshEnv, flow,
)


class Repo(LocalEnv, GitEnvMixin): ...


class Envs(EnvCollection):
    code: Repo


class There(SshEnv, GitEnvMixin): ...


class Away(EnvCollection):
    code: There


async def does(env, what, *given):
    match what:
        case "write":
            return await env.write("text", given[0].encode())
        case "snapshot":
            return await env.snapshot(*given)
        case "snapshots":
            return await env.snapshots()
        case "rewind":
            await env.rewind(given[0])
            return (await env.read("text")).decode()
        case "wait":
            while not pathlib.Path(given[0]).exists():
                await asyncio.sleep(0.02)
            return None
        case "clone" | "scratch":
            at = env.derive_temp_clone if what == "clone" else env.derive_scratch
            held = await at(given[0])
            try:
                was = (await held.read("mark")).decode()
            except FileNotFoundError:
                was = None
            await held.write("mark", given[1].encode())
            return [str(held.workdir), was]


async def every(task, env):
    said = []
    for step in json.loads(task):
        try:
            said.append(await does(env, *step))
        except RewindError as why:
            said.append({"refused": str(why)})
    return said


@flow(agents=AgentCollection, envs=Envs, params=FlowParams, resumable=True)
async def main(task, *, agents, envs, params, ctx):
    # An epic is resumed only where it saved something.
    ctx.state["ran"] = True
    return await every(task, envs["code"])


@flow(agents=AgentCollection, envs=Envs, params=FlowParams)
async def once(task, *, agents, envs, params, ctx):
    return await every(task, envs["code"])


@flow(agents=AgentCollection, envs=Away, params=FlowParams, resumable=True)
async def away(task, *, agents, envs, params, ctx):
    ctx.state["ran"] = True
    return await every(task, envs["code"])
"""


def _git(where: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(where), *args], check=True, capture_output=True, text=True
    ).stdout.strip()


@pytest.fixture
def repository(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    fakes(tmp_path, monkeypatch)
    at = project(tmp_path, monkeypatch)
    written(at, "steps", FLOW)
    _git(at, "init", "-q", "-b", "main")
    _git(at, "config", "user.email", "a@example.com")
    _git(at, "config", "user.name", "Ada")
    _git(at, "config", "commit.gpgsign", "false")
    (at / "text").write_text("committed")
    _git(at, "add", "-A")
    _git(at, "commit", "-q", "-m", "first")
    with hosting():
        yield at


def _made(
    at: Path,
    *steps: list[str],
    entry: str = "main",
    resume: Any = False,
    envs: dict[str, str] | None = None,
) -> Run:
    return Hmz(at).run(
        f"./steps:{entry}",
        json.dumps(steps),
        budget={"cost": 1},
        resume=resume,
        envs=envs or {},
    )


def _ran(at: Path, *steps: list[str], **how: Any) -> tuple[str, list[Any]]:
    """An epic run to its end: its name, and what each step came to."""
    run = _made(at, *steps, **how)
    said = cast("list[Any]", run.run())
    assert isinstance(said, list)
    assert run.epic is not None
    return run.epic, said


def test_req_daemon_134_a_snapshot_is_kept_by_the_line_that_took_it(
    repository: Path,
) -> None:
    """REQ-DAEMON-134: no epic replaces another line's snapshot; a resumed one keeps its own."""
    first, said = _ran(repository, ["write", "of the first"], ["snapshot", "before"])
    ref = f"{SNAPSHOTS}/{first}/before"
    assert said[1] == ref
    kept = _git(repository, "rev-parse", ref)

    other, said = _ran(repository, ["write", "of the other"], ["snapshot", "before"])
    assert said[1] == f"{SNAPSHOTS}/{other}/before" != ref
    assert _git(repository, "rev-parse", ref) == kept

    second, said = _ran(repository, ["rewind", ref], resume=first)
    assert said == ["of the first"]
    # Two steps on, it is the first's still, and replaced by the line itself.
    steps = [["write", "of the third"], ["snapshot", "before"], ["snapshot", "a/b"]]
    third, said = _ran(repository, *steps, resume=second)
    assert said[1:] == [ref, f"{SNAPSHOTS}/{first}/a/b"]
    assert _git(repository, "show", f"{ref}:text") == "of the third"

    # The same where a flow names none, though the first is no longer there to say so; and what
    # git takes for no name is refused.
    shutil.rmtree(under(repository) / first)
    _, said = _ran(repository, ["snapshot"], ["snapshot", "a..b"], resume=third)
    assert said[0].startswith(f"{SNAPSHOTS}/{first}/20")
    assert "is not a name git keeps a ref under" in said[1]["refused"]


def test_req_daemon_134_snapshots_of_others_and_of_the_earlier_form_are_listed(
    repository: Path,
) -> None:
    """REQ-DAEMON-134: every ref below `refs/hmz/snapshots/` is listed, and rewound to."""
    first, said = _ran(repository, ["write", "of the first"], ["snapshot", "before"])
    old = f"{SNAPSHOTS}/before"
    # What was kept before each line had its own.
    _git(repository, "update-ref", old, said[1])
    _git(repository, "commit", "-q", "--allow-empty", "-m", "later")
    all_kept = {old, f"{SNAPSHOTS}/{first}/before"}
    _, said = _ran(
        repository,
        ["snapshots"],
        ["write", "lost"],
        ["rewind", old],
        ["write", "lost"],
        ["rewind", f"{SNAPSHOTS}/{first}/before"],
    )
    assert set(said[0]) == all_kept
    assert (said[2], said[4]) == ("of the first", "of the first")

    done = repository.parent / "done"
    run = _made(repository, ["snapshot", "mine"], ["wait", str(done)])
    run.start()
    assert until(lambda: "/mine" in _git(repository, "for-each-ref", SNAPSHOTS))
    with Client.local() as client:
        (held,) = client.call("hosts.list")["held"]
        with client.envs.attached(str(repository), slot=held["slot"]) as host:
            assert host.envs(wait=30)
            listed = host.env().git.snapshots()
    done.touch()
    assert run.wait(60)
    assert set(listed) == {*all_kept, f"{SNAPSHOTS}/{run.epic}/mine"}


def test_req_daemon_134_a_snapshot_of_the_earlier_form_named_as_the_epic_stays(
    repository: Path,
) -> None:
    """REQ-DAEMON-134: git keeps no ref below another, so the epic is told, and nothing is lost."""
    first, said = _ran(repository, ["snapshot", "before"])
    kept = _git(repository, "rev-parse", said[0])
    old = f"{SNAPSHOTS}/{first}"
    _git(repository, "update-ref", "-d", said[0])
    _git(repository, "update-ref", old, kept)
    steps = [["snapshot", "before"], ["snapshots"], ["write", "lost"], ["rewind", old]]
    _, said = _ran(repository, *steps, resume=first)
    assert old in said[0]["refused"]
    assert said[1:] == [[old], None, "committed"]
    assert _git(repository, "rev-parse", old) == kept


def test_req_daemon_134_a_line_keeps_its_snapshots_on_another_machine(
    repository: Path,
) -> None:
    """REQ-DAEMON-134: a snapshot taken on a machine reached over ssh is its line's too."""
    there: dict[str, Any] = {
        "entry": "away",
        "envs": {"code": f"ssh@[there]{repository}"},
    }
    steps = (["write", "of the first"], ["snapshot", "before"])
    first, said = _ran(repository, *steps, **there)
    ref = f"{SNAPSHOTS}/{first}/before"
    assert said[1] == ref

    second, said = _ran(repository, ["write", "of the second"], steps[1], **there)
    assert said[1] == f"{SNAPSHOTS}/{second}/before"

    _, said = _ran(
        repository, ["rewind", ref], ["snapshot", "after"], resume=first, **there
    )
    assert said == ["of the first", f"{SNAPSHOTS}/{first}/after"]


@pytest.mark.parametrize("kind", ["clone", "scratch"])
def test_req_daemon_135_a_copy_is_the_lines_that_made_it(
    repository: Path, kind: str
) -> None:
    """REQ-DAEMON-135: a copy or scratch directory is only its line's, to have and to take away."""
    done = repository.parent / "done"
    run = _made(repository, [kind, "try", "of the first"], ["wait", str(done)])
    run.start()
    state = Path(os.environ["XDG_STATE_HOME"])
    assert until(lambda: any(state.glob("hmz/envs/*/*/try*/mark")))
    # At once with it, and not refused as held by another.
    _, said = _ran(repository, [kind, "try", "of the other"], entry="once")
    there, was = said[0]
    assert was is None
    done.touch()
    assert run.wait(60)
    mine, was = run.result[0]
    assert was is None
    assert there != mine
    assert not Path(there).exists()
    assert run.epic is not None

    # Kept for the line, and only for it: what another made is gone with it.
    _, said = _ran(repository, [kind, "try", "of the other"], entry="once")
    assert said[0][1] is None
    second, said = _ran(repository, [kind, "try", "of the second"], resume=run.epic)
    assert said == [[mine, "of the first"]]
    _, said = _ran(repository, [kind, "try", "of the third"], resume=second)
    assert said == [[mine, "of the second"]]
