"""Flows named by a `git+` ref, fetched by the git on this machine out of a repository on it.

Each repository here is one in the test's own directory, reached by a `file://` URL as any
remote is, by the git on `PATH`: one of the test's own in front of the machine's where something
has to happen at a given moment of a fetch.
"""

from __future__ import annotations

import errno
import os
import re
import shutil
import subprocess
import threading
from typing import TYPE_CHECKING

import pytest

from hmz.sdk import Ask, Hmz, Refused
from hmz.sdk._internal.places import machine
from tests.support.doubles_core import hmz_run, install, write_flow
from tests.support.doubles_daemon import until

if TYPE_CHECKING:
    from pathlib import Path

#: A flow that needs no agent, and adds the task it was given to a list in the workspace.
FETCHED = """
from hmz.flows import AgentCollection, EnvCollection, FlowParams, flow


@flow(agents=AgentCollection, envs=EnvCollection, params=FlowParams)
async def fetched(task, *, agents, envs, params, ctx):
    with open("fetched.txt", "a") as tasks:
        tasks.write(task + "\\n")
    return task
"""


#: A flow that asks its one `Outworlder` role once, and returns what it said.
ASKING = """
from hmz.flows import AgentCollection, EnvCollection, FlowParams, Outworlder, flow


class Agents(AgentCollection):
    boss: Outworlder


@flow(agents=Agents, envs=EnvCollection, params=FlowParams)
async def asking(task, *, agents, envs, params, ctx):
    boss = await agents["boss"].spawn()
    return await agents["boss"].run(f"ok {task}?", session=boss)
"""


@pytest.fixture(autouse=True)
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    return install(tmp_path, monkeypatch)


@pytest.fixture
def repository(tmp_path: Path) -> Path:
    """A repository holding the flow `fetched` in `fetched/`, with one commit."""
    at = tmp_path / "flows.git"
    write_flow(at, "fetched", FETCHED)
    git = ["git", "-C", str(at), "-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run([*git, "init", "-q"], check=True)
    subprocess.run([*git, "add", "."], check=True)
    subprocess.run([*git, "commit", "-q", "-m", "fetched"], check=True)
    return at


def _commit(repository: Path) -> str:
    return subprocess.run(
        ["git", "-C", str(repository), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()


#: A `git` that is the machine's, but whose first clone of a flow is done only once the file
#: `landed` beside it is there, having made the file `cloned`. A daemon also clones the official
#: flowverse as it starts, `--depth 1`, which is let through.
_GIT = """#!/bin/sh
{git} "$@"
status=$?
here=$(dirname "$0")
case " $* " in
  *" clone --depth "*) ;;
  *" clone "*)
    if mkdir "$here/first" 2>/dev/null; then
      touch "$here/cloned"
      while [ ! -e "$here/landed" ]; do sleep 0.02; done
    fi ;;
esac
exit $status
"""


@pytest.mark.usefixtures("daemon")
def test_two_runs_fetching_one_git_flow_at_once_both_get_it(
    repository: Path, project: Path, tmp_path: Path
) -> None:
    ref = f"git+file://{repository}#fetched"
    binaries = tmp_path / "bin"
    real = shutil.which("git")
    (binaries / "git").write_text(_GIT.format(git=real))
    (binaries / "git").chmod(0o755)
    slower: list[subprocess.CompletedProcess[str]] = []
    run = threading.Thread(
        target=lambda: slower.append(
            hmz_run("-f", ref, "-p", "budget.cost=1", "second")
        )
    )
    run.start()
    try:
        # The window two processes cloning one commit race in: the first has looked for a
        # checkout of it, found none, and is about to put its own clone in place. The other
        # run lands its checkout first.
        assert until((binaries / "cloned").exists)
        ran = hmz_run("-f", ref, "-p", "budget.cost=1", "first")
    finally:
        (binaries / "landed").touch()
        run.join(60)

    assert ran.returncode == 0, ran.stderr
    (late,) = slower
    assert late.returncode == 0, late.stderr
    assert (project / "fetched.txt").read_text() == "first\nsecond\n"
    # One checkout of the commit, the one that landed first, and no clone left beside it.
    (kept,) = (machine() / "pinned").iterdir()
    assert [one.name for one in kept.iterdir()] == [_commit(repository)]


@pytest.mark.usefixtures("daemon")
def test_a_clone_that_cannot_be_put_in_place_is_not_fetched(
    repository: Path, project: Path
) -> None:
    ref = f"git+file://{repository}#fetched"
    line = ["-f", ref, "-p", "budget.cost=1", "go"]
    Hmz(project).exec(line)
    (project / "fetched.txt").unlink()
    # Something other than a checkout of the commit in the way of the next run's clone.
    (kept,) = (machine() / "pinned").iterdir()
    at = kept / _commit(repository)
    shutil.rmtree(at)
    (at / "unrelated").mkdir(parents=True)

    # Either is what a file system may say of a directory with something in it (POSIX `rename`).
    full = f"(?:{errno.ENOTEMPTY}|{errno.EEXIST})"
    with pytest.raises(Refused, match=rf"could not be fetched: \[Errno {full}\]"):
        Hmz(project).exec(line)

    assert not (project / "fetched.txt").exists()
    # This run's clone is removed all the same.
    assert [one.name for one in kept.iterdir()] == [at.name]


@pytest.mark.usefixtures("daemon")
def test_a_clone_kept_out_by_another_error_is_not_fetched(
    repository: Path, project: Path, tmp_path: Path
) -> None:
    if os.geteuid() == 0:
        pytest.skip("nothing is kept from being written by its mode here")
    ref = f"git+file://{repository}#fetched"
    line = ["-f", ref, "-p", "budget.cost=1", "go"]
    Hmz(project).exec(line)
    (project / "fetched.txt").unlink()
    (kept,) = (machine() / "pinned").iterdir()
    shutil.rmtree(kept / _commit(repository))
    binaries = tmp_path / "bin"
    (binaries / "git").write_text(_GIT.format(git=shutil.which("git")))
    (binaries / "git").chmod(0o755)
    refused: list[Refused] = []

    def fetches() -> None:
        with pytest.raises(Refused) as why:
            Hmz(project).exec(line)
        refused.append(why.value)

    run = threading.Thread(target=fetches)
    run.start()
    try:
        assert until((binaries / "cloned").exists)
        # What was cloned can be moved nowhere from here on.
        kept.chmod(0o500)
        (binaries / "landed").touch()
        run.join(60)
    finally:
        kept.chmod(0o700)
        (binaries / "landed").touch()
        run.join(60)

    (why,) = refused
    assert re.search(rf"could not be fetched: \[Errno {errno.EACCES}\]", str(why))
    assert not (project / "fetched.txt").exists()
    assert not (kept / _commit(repository)).exists()


class _Boss:
    """Somebody outside the run who answers whatever is asked the same way."""

    def __init__(self) -> None:
        self.asked: list[str] = []

    def away_for(self, role: str) -> bool:
        del role
        return False

    async def run(self, ask: Ask, role: str) -> str:
        del role
        self.asked.append(ask.prompt)
        return "yes boss"


@pytest.mark.usefixtures("daemon")
def test_a_git_flow_run_with_an_outworlder_has_its_questions_answered_by_it(
    tmp_path: Path, project: Path
) -> None:
    at = tmp_path / "asking.git"
    write_flow(at, "asking", ASKING)
    git = ["git", "-C", str(at), "-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run([*git, "init", "-q"], check=True)
    subprocess.run([*git, "add", "."], check=True)
    subprocess.run([*git, "commit", "-q", "-m", "asking"], check=True)
    boss = _Boss()

    # No check answers a flow not fetched yet: its roles are claimed as it starts.
    run = Hmz(project).run(
        f"git+file://{at}#asking", "it", budget={"cost": 1}, outworlder=boss
    )
    run.start()
    try:
        assert run.wait(20)
    finally:
        run.close()

    assert run.result == "yes boss"
    assert boss.asked == ["ok it?"]
    assert (run.ref, run.budget.cost) == ("asking:asking", 1)
