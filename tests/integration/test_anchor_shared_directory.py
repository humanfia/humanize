"""A turn on a machine whose files are this one's at the same paths, its CLI run here.

As over `ssh` to a machine with the same home directory on a network, or to this one: the
stand-in `ssh` runs what it is sent on this machine, so the project it works in is the very
directory at that path here. Each run is a real `python -m hmz run`, with the stand-in `claude`
asked for on this machine. Nothing the user has in the project may be changed by it, but by what
the agent does.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest

from tests.support.doubles_anchor import fakes
from tests.support.doubles_core import AGENT, hmz_run, install, priced, write_flow

if TYPE_CHECKING:
    import subprocess
    from pathlib import Path

#: A flow of one turn in its environment, by a CLI on this machine.
THERE = """
from hmz.flows import Agent, AgentCollection, Env, EnvCollection, FlowParams, LocalEnv, flow


class Agents(AgentCollection):
    worker: Agent


class Envs(EnvCollection):
    there: Env
    workspace: LocalEnv


@flow(agents=Agents, envs=Envs, params=FlowParams)
async def there(task, *, agents, envs, params, ctx):
    worker = agents["worker"]
    return await worker.run(
        task,
        session=await worker.spawn(),
        env=envs["there"],
        harness_runtime=envs["workspace"].machine,
    )
"""

#: A project, by path: what the user has in it, none of it kept anywhere else.
PROJECT = {
    "README": b"not committed\n",
    "bytes.bin": bytes(range(256)) * 33,
    "empty": b"",
    "src/deep/one.py": b"print(1)\n",
    "src/run.sh": b"#!/bin/sh\necho two\n",
}

#: A CLI here working on another machine's project is supervised, on linux alone.
pytestmark = pytest.mark.usefixtures("supervised", "walled_in")


@pytest.fixture
def work(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The directory worked in over `ssh`, empty."""
    install(tmp_path, monkeypatch)
    priced()
    fakes(tmp_path, monkeypatch)
    write_flow(tmp_path / "flows", "there", THERE)
    work = tmp_path / "work"
    work.mkdir()
    return work


def _runs(work: Path, task: str) -> subprocess.CompletedProcess[str]:
    return hmz_run(
        "-f",
        str(work.with_name("flows") / "there"),
        "-a",
        f"worker={AGENT}",
        "-e",
        f"there=ssh@[me@box.example]{work}",
        "-p",
        "budget.cost=1",
        task,
    )


def _said(ran: subprocess.CompletedProcess[str]) -> str:
    assert ran.returncode == 0, ran.stderr
    return ran.stdout.strip().splitlines()[-1]


def _fills(work: Path) -> None:
    for name, held in PROJECT.items():
        at = work / name
        at.parent.mkdir(parents=True, exist_ok=True)
        at.write_bytes(held)
    (work / "src/run.sh").chmod(0o755)
    (work / "link").symlink_to("README")


def _stands(work: Path) -> dict[str, tuple[object, ...]]:
    """Everything in a directory, as it is: each file the same one, holding the same bytes."""
    found: dict[str, tuple[object, ...]] = {}
    for at in sorted(work.rglob("*")):
        info = at.lstat()
        held = (
            str(at.readlink())
            if at.is_symlink()
            else at.read_bytes()
            if at.is_file()
            else None
        )
        found[str(at.relative_to(work))] = (
            held,
            info.st_mode,
            info.st_ino,
            None if at.is_dir() else info.st_mtime_ns,
        )
    return found


def _read(said: str) -> dict[str, bytes]:
    """What the agent read, by path, but what it read through the link."""
    held = {name: one.encode("latin-1") for name, one in json.loads(said).items()}
    assert held.pop("link") == PROJECT["README"]
    return held


def test_a_project_put_where_an_agent_found_nothing_is_only_read_by_the_next(
    work: Path,
) -> None:
    _runs(work, "silent")
    _fills(work)
    before = _stands(work)

    ran = _runs(work, "looks")

    assert _stands(work) == before
    assert _read(_said(ran)) == PROJECT


def test_a_project_already_there_is_worked_in(work: Path) -> None:
    _fills(work)
    before = _stands(work)

    ran = _runs(work, "hello")

    assert _said(ran) == "did: hello"
    after = _stands(work)
    landed = after.pop("landed.txt")
    assert landed[0] == b"hello\n"
    assert after == before


def test_what_an_agents_own_command_makes_is_there_for_it_to_read(work: Path) -> None:
    makes = "mkdir sub; echo one > one.txt; echo two > sub/two.txt"
    _said(_runs(work, f"run: {json.dumps([['/bin/sh', '-c', makes]])}"))
    before = _stands(work)

    said = json.loads(_said(_runs(work, "looks")))

    assert said == {"one.txt": "one\n", "sub/two.txt": "two\n"}
    assert _stands(work) == before


def test_a_directory_holding_what_humanize_keeps_is_refused_and_left(
    work: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """As a home both machines have is: a copy kept in it would hold itself."""
    _fills(work)
    before = _stands(work)
    monkeypatch.setenv("XDG_STATE_HOME", str(work / ".state"))

    ran = _runs(work, "looks")

    assert ran.returncode != 0
    assert "unmirrored" in ran.stderr or "already contains files" in ran.stderr
    after = {
        name: held
        for name, held in _stands(work).items()
        if not name.startswith(".state")
    }
    assert after == before
