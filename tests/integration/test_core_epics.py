"""What a run leaves behind -- its epic -- picked up by `hmz run --resume` and exported.

Each run is a real `python -m hmz run` driving the stand-in `claude`; what it wrote down is
read back through `hmz.sdk.Hmz.epics`, which is how every tool outside reads a run.
"""

from __future__ import annotations

import json
import os
import subprocess
import tarfile
from pathlib import Path

import pytest

from hmz.cli import main
from hmz.sdk import Hmz, Refused
from tests.support.doubles_core import (
    AGENT,
    hmz_run,
    install,
    priced,
    started,
    write_flow,
)
from tests.support.homes import rehome
from tests.support.integration import loop
from tests.support.records import Epic, logs, sessions, under

#: Every epic here is held by a daemon of the test's own.
pytestmark = pytest.mark.usefixtures("daemon", "loops")

#: Not a key anybody has: a value an account holds, long enough to be struck as one.
SECRET = "sk-ant-standin-0123456789abcdef"


@pytest.fixture(autouse=True)
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    return install(tmp_path, monkeypatch)


def _loop(*more: str) -> None:
    ran = hmz_run(
        "-f",
        loop("flame_chase"),
        "-a",
        f"first_chaser={AGENT}",
        "-a",
        f"second_chaser={AGENT}",
        "-p",
        "budget.duration=2s",
        *more,
        "work",
    )
    assert ran.returncode == 0, ran.stderr


def test_resume_carries_on_from_what_the_newest_run_kept(project: Path) -> None:
    epics = Hmz(project).epics
    # What the line spent known, for the epic picking it up to carry.
    priced()
    _loop()
    (first,) = epics.all()
    assert epics.picks_up(first)
    assert set(epics.state(first)) == {"turn"}
    assert epics.resumed(loop("flame_chase")) == first

    _loop("--resume")

    second = epics.all()[-1]
    assert second != first
    ran = epics.read(second)
    assert ran is not None
    assert ran.picked_up == first
    assert set(epics.state(second)) == {"turn"}
    # Picked up once: the line goes on from its newest, which carries what it spent.
    assert ran.spent_before is not None
    standing = epics.standing(first)
    assert standing.line == (first, second)
    assert not standing.picks_up
    assert f"picked up already by {second}" in standing.barred
    assert epics.resumed(loop("flame_chase")) == second


def test_an_epic_whose_record_cannot_be_read_is_listed_as_one_not_known(
    project: Path,
) -> None:
    epics = Hmz(project).epics
    with Epic("f", "t", project) as kept:
        pass
    with Epic("f", "t", project) as torn:
        pass
    torn.journal.write_text("not a line of a record\n")

    # Listed, for whatever asks which epics there are to know of it: never read as none.
    assert epics.all() == [kept.path.name, torn.path.name]
    assert torn.path.name in epics.every()
    with pytest.raises(OSError, match="cannot be read"):
        epics.read(torn.path.name)
    with pytest.raises(OSError, match="cannot be read"):
        epics.standing(torn.path.name)
    assert epics.going(torn.path.name)

    # One whose directory cannot be looked into is one of them too, and hides no other.
    shut = under(project) / "20990101T000000.000Z-ffffff"
    shut.mkdir()
    (shut / "epic.jsonl").write_text("{}\n")
    shut.chmod(0)
    try:
        if not os.access(shut, os.R_OK):
            assert epics.all() == [kept.path.name, torn.path.name, shut.name]
    finally:
        shut.chmod(0o700)

    # And where the epics of the workspace cannot be listed at all, nothing is said of them.
    under(project).chmod(0)
    try:
        if os.access(under(project), os.R_OK):
            pytest.skip("this user reads any directory")
        with pytest.raises(Refused) as refused:
            epics.all()
        assert refused.value.code == 503
    finally:
        under(project).chmod(0o700)


def test_what_an_epic_kept_or_opened_that_cannot_be_read_is_said_as_such(
    project: Path,
) -> None:
    epics = Hmz(project).epics
    with Epic("f", "t", project, resumable=True) as one:
        inner = one.called("inner", "a part")
        inner.session("helper", "codex", "", "s1")
        inner.ended()
    assert epics.state(one.path.name) == {}
    ran = epics.read(one.path.name)
    assert ran is not None
    assert (ran.unread, len(ran.sessions)) == ("", 1)

    # Something named as a called flow's record that is none, read past the daemon's cache.
    (one.path / "epic.inner_ffffff.jsonl").mkdir()
    ran = epics.read(one.path.name)
    assert ran is not None
    assert "is no file of a record" in ran.unread
    (one.path / "epic.inner_ffffff.jsonl").rmdir()

    with inner.journal.open("a") as torn:
        torn.write("not a line\n")
    ran = epics.read(one.path.name)
    assert ran is not None
    assert inner.record in ran.unread
    one.resume.unlink()
    with pytest.raises(OSError, match="cannot be read"):
        epics.state(one.path.name)


def test_resume_of_a_flow_that_cannot_be_picked_up_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as stopped:
        main(
            [
                "run",
                "-f",
                loop("goal"),
                "-a",
                f"worker={AGENT}",
                "-p",
                "budget.cost=1",
                "--resume",
                "win",
            ]
        )

    assert stopped.value.code == 2
    assert "resum" in capsys.readouterr().err
    assert not started(tmp_path)


GRANTS = """
from hmz.flows import (
    Agent,
    AgentCollection,
    EnvCollection,
    FlowParams,
    LocalEnv,
    Permission,
    flow,
)


class Coder(Agent):
    permission = Permission()


class Agents(AgentCollection):
    coder: Coder


class Envs(EnvCollection):
    workspace: LocalEnv


@flow(agents=Agents, envs=Envs, params=FlowParams, resumable=True)
async def grants(task, *, agents, envs, params, ctx):
    ctx.state["turn"] = 1
    coder = agents["coder"]
    return await coder.run(task, session=await coder.spawn(), env=envs["workspace"])
"""


def test_a_flow_of_an_earlier_name_starts_and_resumes_no_epic(
    project: Path, tmp_path: Path
) -> None:
    """Neither anew nor from an epic before, which is read as ever."""
    at = write_flow(project / "flows", "grants", GRANTS)
    line = ("-f", "./flows/grants", "-a", f"coder={AGENT}", "-p", "budget.duration=1m")
    ran = hmz_run(*line, "work")
    assert ran.returncode == 0, ran.stderr
    epics = Hmz(project).epics
    (first,) = epics.all()
    begun = len(started(tmp_path))

    old = GRANTS.replace("    permission = ", "    _permission = ")
    Path(at, "__init__.py").write_text(old)
    for more in ((), ("--resume",)):
        ran = hmz_run(*line, *more, "work")
        assert ran.returncode != 0
        said = " ".join(ran.stderr.split())
        assert "coder: Coder._permission is no longer read: name it permission" in said
    assert epics.all() == [first]
    assert len(started(tmp_path)) == begun
    kept = epics.read(first)
    assert kept is not None
    assert (kept.unread, epics.state(first)) == ("", {"turn": 1})


def test_an_epic_exports_whole_with_an_accounts_values_struck_out(
    tmp_path: Path, project: Path
) -> None:
    hmz = Hmz(project)
    hmz.accounts.make("claude", "work", "key", {"ANTHROPIC_API_KEY": SECRET})
    ran = hmz_run(
        "-f",
        loop("goal"),
        "-a",
        f"worker={AGENT}",
        "-p",
        "budget.cost=1",
        f"use {SECRET} please",
    )
    assert ran.returncode == 0, ran.stderr
    (epic,) = hmz.epics.all()
    (session,) = hmz.epics.sessions(epic)

    out = tmp_path / "out"
    out.mkdir()

    landed, manifest = hmz.epics.bundled(epic, output=out)

    # A directory is written into, under the run's own name.
    assert landed == out / f"{epic}.hmzepic"
    with tarfile.open(landed) as bundle:
        names = bundle.getnames()
        said = b"".join(
            got.read()
            for member in bundle.getmembers()
            if member.isfile() and (got := bundle.extractfile(member)) is not None
        )
    assert f"{epic}/manifest.json" in names
    assert f"{epic}/epic.jsonl" in names
    # The session's own log goes in under the session it is a log of.
    assert any(name.startswith(f"{epic}/sessions/{session.name}/") for name in names)
    assert SECRET.encode() not in said
    assert b"[redacted]" in said
    assert manifest["run"]["flow"] == loop("goal")
    assert manifest["run"]["how"] == "done"
    assert [one["runs"] for one in manifest["agents"]] == [f"{AGENT}:auto"]
    assert SECRET not in json.dumps(manifest)
    assert "[redacted]" in manifest["run"]["task"]


def test_an_exported_epic_imports_on_another_machine_and_picks_up_where_it_can(
    tmp_path: Path, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    epics = Hmz(project).epics
    _loop()
    (first,) = epics.all()
    before = epics.read(first)
    landed, _ = epics.bundled(first, output=tmp_path)

    # Another machine: a home of its own, the same workspace.
    rehome(monkeypatch, tmp_path / "elsewhere")
    assert epics.all() == []
    back = Hmz().epics.imported(landed)

    assert epics.all() == [back]
    assert back == first
    assert before is not None
    # The stand-in keeps its sessions in its own home, which is the other machine's: here
    # they are kept in the epic, as a session a turn kept would be.
    after = epics.read(back)
    assert after is not None
    assert after == before._replace(
        # This machine's home, not the other's.
        at=after.at,
        sessions=tuple(
            one._replace(where=f"sessions/{one.backend}") for one in before.sessions
        ),
    )
    assert after.at.name == back
    for was, now in zip(sessions(before.at), sessions(after.at), strict=True):
        assert set(logs(after.at, now)) == set(logs(before.at, was))
        assert logs(after.at, now)
    assert epics.picks_up(back)
    with pytest.raises(ValueError, match="already here"):
        epics.imported(landed)

    project.rename(tmp_path / "moved")
    assert "not on this machine" in epics.foreign(back)
    assert not epics.picks_up(back)


def test_a_commit_looked_for_in_a_workspace_is_never_fetched_from_another_machine(
    tmp_path: Path,
) -> None:
    """A commit a partial clone left out is looked for in the workspace alone.

    The control is the git installed here: 2.39.4 and the patched releases after it also
    honour `GIT_NO_LAZY_FETCH`, so on those a look that left `GIT_ALLOW_PROTOCOL` out alone
    would still fetch nothing.
    """
    root = tmp_path.resolve()
    work, fetched, reach = root / "work", root / "fetched", root / "reach"
    # Git as nothing around the test sets it up: none of its own variables inherited --
    # `GIT_DIR` would move the repository, `GIT_SSH_COMMAND` the command -- no system or
    # global settings, and its messages in English.
    around = {
        **{name: one for name, one in os.environ.items() if name[:4] != "GIT_"},
        "GIT_CONFIG_NOSYSTEM": "1",
        "HOME": str(root / "home"),
        "XDG_CONFIG_HOME": str(root / "config"),
        "LC_ALL": "C",
    }
    (root / "home").mkdir()
    (root / "config").mkdir()
    # The ssh command a repository may name for itself: this one only says it ran.
    reach.write_text(f'#!/bin/sh\ntouch "{fetched}"\nexit 1\n')
    reach.chmod(0o755)

    def git(*said: str, **env: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", *said],
            capture_output=True,
            text=True,
            check=False,
            env={**around, **env},
        )

    def ready(*said: str) -> None:
        done = git(*said)
        assert done.returncode == 0, done.stderr

    ready("init", "-q", str(work))
    identity = ("-c", "user.name=t", "-c", "user.email=t@example.invalid")
    ready("-C", str(work), *identity, "commit", "-q", "--allow-empty", "-m", "one")
    # A partial clone, its promisor reached over ssh through that command.
    for key, value in (
        ("core.repositoryformatversion", "1"),
        ("extensions.partialClone", "origin"),
        ("remote.origin.url", "ssh://example.invalid/r.git"),
        ("remote.origin.promisor", "true"),
        ("core.sshCommand", str(reach)),
    ):
        ready("-C", str(work), "config", key, value)
    missing = "0123456789abcdef" * 2 + "01234567"
    # The setup as the git here takes it: looking for a commit the clone left out, it runs
    # that command to fetch it; and under an empty list of the transports allowed, it takes
    # none at all.
    git("-C", str(work), "cat-file", "-e", f"{missing}^{{commit}}")
    assert fetched.exists(), "the git here never tried to fetch the missing commit"
    fetched.unlink()
    refused = git("ls-remote", f"file://{work}", GIT_ALLOW_PROTOCOL="")
    assert refused.returncode != 0
    assert "not allowed" in refused.stderr

    # A run imported from another machine, said to have been on that commit there.
    with Epic("f", "t", work) as epic:
        epic.write("imported", head=missing)
    assert f"has no commit {missing[:12]}" in Hmz(work).epics.foreign(epic.path.name)
    assert not fetched.exists()
