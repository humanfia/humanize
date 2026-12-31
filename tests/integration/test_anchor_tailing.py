"""A session its CLI logs on another machine, copied into the epic as it goes and whole after.

The stand-in `claude` driven natively through a fake `ssh`, which runs the far side here in a
home of its own; and the copying itself, down the road to a harness's machine whose CLI keeps
its home where that machine's own home says.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

from hmz.coganchor import launch
from hmz.coganchor.anchor import AnchorConfig
from hmz.coganchor.backends import named
from hmz.coganchor.machines import AnchoredConfig
from hmz.coganchor.tailing import EVERY, Tail, road
from hmz.harnessdrivers.builtin.claude.claude_driver.claude_agent import (
    ClaudeCodeAgent,
    ClaudeCodeAgentConfig,
)
from tests.support.doubles_anchor import fakes
from tests.support.doubles_core import MODEL, install
from tests.support.homes import setting
from tests.support.records import SESSIONS, Epic, logs, sessions, where

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    import pytest

    from hmz.coganchor.agents.base import AgentBase


class _Journal:
    """An epic, as an agent asks one of its run where it keeps a session it opened."""

    def __init__(self, epic: Epic) -> None:
        self._epic = epic

    @property
    def keeps(self) -> Path:
        return self._epic.path / SESSIONS

    def opened(
        self,
        agent: AgentBase,
        session: str,
        parent: str = "",
        *,
        holder: Mapping[str, Any] | None = None,
    ) -> None:
        del holder
        at = self.keeps / agent.backend
        self._epic.session(agent.id, agent.backend, "", session, parent, at)

    def held(self, agent: AgentBase, session: str, holder: Mapping[str, Any]) -> None:
        del agent, session, holder


def _soon(found: Callable[[], object], within: float = 30.0) -> None:
    """Waits for `found()` to be truthy."""
    deadline = time.monotonic() + within
    while not found():
        assert time.monotonic() < deadline, "never copied"
        time.sleep(0.1)


def test_a_native_session_is_copied_into_the_epic_while_open_and_whole_after(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = install(tmp_path, monkeypatch)
    fakes(tmp_path, monkeypatch)
    setting("sessions_in_epic", value=True)
    anchor = AnchorConfig(
        target=f"ssh://box-{tmp_path.name}", workspace=str(project), native=True
    )
    agent = ClaudeCodeAgent(
        ClaudeCodeAgentConfig(
            model=MODEL, effort="high", machine=AnchoredConfig(anchor=anchor)
        )
    )
    with Epic("f", "t", project) as epic:
        agent.epic = run = _Journal(epic)
        session = agent.new()
        session("hello")
        ident = session.id
        (far,) = (tmp_path / "claude").glob(f"projects/*/{ident}.jsonl")
        copied = run.keeps / "claude"
        assert agent.kept() == copied

        _soon(lambda: list(copied.glob(f"projects/*/{ident}.jsonl")))
        session("again")
        session.close()

    (copy,) = copied.glob(f"projects/*/{ident}.jsonl")
    assert copy.read_bytes() == far.read_bytes()
    assert b"again" in copy.read_bytes()
    at = epic.journal.parent
    (one,) = sessions(at)
    assert where(at, one) == copied
    assert list(logs(at, one).values()) == [copy]


def test_what_a_cli_elsewhere_logs_is_copied_from_its_own_home_in_whole_lines(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    far = fakes(tmp_path, monkeypatch)
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    anchor = AnchorConfig(
        target=f"ssh://work-{tmp_path.name}", harness=f"ssh://gpu-{tmp_path.name}"
    )
    way = road(anchor)
    profile = named("claude")
    assert way is not None
    assert profile is not None
    logged = far.home / ".claude" / "projects" / "-w" / "s1.jsonl"
    logged.parent.mkdir(parents=True)
    logged.write_bytes(b'{"one": 1}\n{"two"')
    copied = tmp_path / "epic" / "sessions" / "claude"
    tail = Tail(way, profile, copied)

    tail.copy(["s1"])
    assert (copied / "projects" / "-w" / "s1.jsonl").read_bytes() == b'{"one": 1}\n'

    with logged.open("ab") as more:
        more.write(b': 2}\n{"three"')
    tail.follow("s1")
    _soon(
        lambda: (
            (copied / "projects" / "-w" / "s1.jsonl").read_bytes()
            == b'{"one": 1}\n{"two": 2}\n'
        ),
        within=EVERY * 10,
    )
    tail.forget("s1")
    assert (copied / "projects" / "-w" / "s1.jsonl").read_bytes() == logged.read_bytes()
    assert not list(copied.glob("projects/*/s2.jsonl"))


def test_a_log_or_a_directory_on_its_way_swapped_for_a_link_once_listed_is_not_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    far = fakes(tmp_path, monkeypatch)
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    anchor = AnchorConfig(
        target=f"ssh://work-{tmp_path.name}", harness=f"ssh://gpu-{tmp_path.name}"
    )
    way = road(anchor)
    profile = named("claude")
    assert way is not None
    assert profile is not None
    project = far.home / ".claude" / "projects" / "-w"
    logged = project / "s1.jsonl"
    on_its_way = project / "s1" / "subagents" / "a"
    on_its_way.mkdir(parents=True)
    logged.write_bytes(b'{"one": 1}\n')
    (on_its_way / "agent.jsonl").write_bytes(b'{"two": 2}\n')
    kept_from_it = tmp_path / "kept-from-it"
    kept_from_it.mkdir()
    for name in ("log", "agent.jsonl"):
        (kept_from_it / name).write_bytes(b'{"what its fence keeps from it": 1}\n' * 4)
    # The CLI racing the copy: as soon as they have been listed, its log a link to a file of
    # those, and a directory on the way to another log a link to the directory they are in.
    shims = tmp_path / "far-shims"
    shims.mkdir()
    (shims / "find").write_text(
        f'#!/bin/sh\nlisted=$("{shutil.which("find")}" "$@")\n'
        f'ln -sfn "{kept_from_it}/log" "{logged}"\n'
        f'[ -h "{on_its_way}" ] || {{ mv "{on_its_way}" "{on_its_way}.was" && '
        f'ln -s "{kept_from_it}" "{on_its_way}"; }}\n'
        'printf "%s\\n" "$listed"\n'
    )
    (shims / "find").chmod(0o755)
    monkeypatch.setenv("PATH", f"{shims}{os.pathsep}{os.environ['PATH']}")
    copied = tmp_path / "epic" / "sessions" / "claude"

    Tail(way, profile, copied).copy(["s1"], whole=True)

    assert logged.is_symlink()
    assert on_its_way.is_symlink()
    assert not any(
        b"keeps from it" in one.read_bytes()
        for one in copied.rglob("*")
        if one.is_file()
    )


def test_a_link_in_place_of_a_copy_here_is_not_written_through(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    far = fakes(tmp_path, monkeypatch)
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    anchor = AnchorConfig(
        target=f"ssh://work-{tmp_path.name}", harness=f"ssh://gpu-{tmp_path.name}"
    )
    way = road(anchor)
    profile = named("claude")
    assert way is not None
    assert profile is not None
    logged = far.home / ".claude" / "projects" / "-w" / "s1.jsonl"
    logged.parent.mkdir(parents=True)
    logged.write_bytes(b'{"one": 1}\n')
    copied = tmp_path / "epic" / "sessions" / "claude"
    tail = Tail(way, profile, copied)
    tail.copy(["s1"])
    copy = copied / "projects" / "-w" / "s1.jsonl"
    assert copy.read_bytes() == b'{"one": 1}\n'
    # What an agent whose fence writes the run's sessions could put there: a link in place of
    # the copy, and one in place of a directory on the way to another.
    theirs = tmp_path / "theirs"
    theirs.write_bytes(b"theirs\n")
    copy.unlink()
    copy.symlink_to(theirs)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (copied / "projects" / "-x").symlink_to(elsewhere)
    (far.home / ".claude" / "projects" / "-x").mkdir()
    (far.home / ".claude" / "projects" / "-x" / "s1.jsonl").write_bytes(b"echo x\n")
    with logged.open("ab") as more:
        more.write(b"echo more\n")

    tail.copy(["s1"], whole=True)

    assert theirs.read_bytes() == b"theirs\n"
    assert not list(elsewhere.iterdir())


#: A turn keeping a session under its home, which a provider moved into its private directory.
_KEEPS_UNDER_ITS_HOME = (
    'mkdir -p "$CLAUDE_CONFIG_DIR/projects/-w" && '
    'echo kept > "$CLAUDE_CONFIG_DIR/projects/-w/s1.jsonl" && echo "$CLAUDE_CONFIG_DIR"'
)


def test_a_session_under_a_projected_home_is_brought_back_before_the_home_goes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fakes(tmp_path, monkeypatch)
    project = tmp_path / "project"
    project.mkdir()
    creds = tmp_path / "creds"
    creds.mkdir()
    (creds / ".credentials.json").write_text("a token\n")
    copied = tmp_path / "epic" / "sessions" / "claude"
    settings = AnchorConfig(
        target=f"ssh://box-{tmp_path.name}",
        workspace=str(project),
        native=True,
        projects=(("CLAUDE_CONFIG_DIR", str(creds)),),
        brings=(("CLAUDE_CONFIG_DIR/projects", str(copied)),),
    )

    done = launch.run(
        settings.command(["/bin/sh", "-c", _KEEPS_UNDER_ITS_HOME]),
        capture_output=True,
        timeout=60,
        check=False,
    )

    assert done.returncode == 0, done.stderr
    assert (copied / "projects" / "-w" / "s1.jsonl").read_text() == "kept\n"
    assert not (copied / ".credentials.json").exists()
    assert not Path(done.stdout.decode().strip()).exists()


#: A turn keeping a session under a projected home, a line now and one more once told to go.
_KEEPS_AS_IT_GOES = (
    'mkdir -p "$CLAUDE_CONFIG_DIR/projects/-w" && '
    'echo one > "$CLAUDE_CONFIG_DIR/projects/-w/s1.jsonl" && '
    'while [ ! -e "$1" ]; do sleep 0.1; done && '
    'echo two >> "$CLAUDE_CONFIG_DIR/projects/-w/s1.jsonl"'
)


def test_a_session_under_a_projected_home_is_copied_as_it_goes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fakes(tmp_path, monkeypatch)
    project = tmp_path / "project"
    project.mkdir()
    creds = tmp_path / "creds"
    creds.mkdir()
    (creds / ".credentials.json").write_text("a token\n")
    copied = tmp_path / "epic" / "sessions" / "claude"
    told = tmp_path / "homes"
    told.mkdir()
    go = tmp_path / "go"
    settings = AnchorConfig(
        target=f"ssh://box-{tmp_path.name}",
        workspace=str(project),
        native=True,
        projects=(("CLAUDE_CONFIG_DIR", str(creds)),),
        brings=(("CLAUDE_CONFIG_DIR/projects", str(copied)),),
        tells=str(told),
    )
    way = road(settings)
    profile = named("claude")
    assert way is not None
    assert profile is not None
    tail = Tail(way, profile, copied, told=told)
    copy = copied / "projects" / "-w" / "s1.jsonl"

    turn = launch.popen(
        settings.command(["/bin/sh", "-c", _KEEPS_AS_IT_GOES, "turn", str(go)]),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    try:
        tail.follow("s1")
        _soon(lambda: copy.is_file() and copy.read_bytes() == b"one\n")
        (telling,) = told.iterdir()
        (landed,) = telling.read_text().splitlines()
        assert landed.startswith("CLAUDE_CONFIG_DIR=/")
    finally:
        go.touch()
        _, said = turn.communicate(timeout=60)
    assert turn.returncode == 0, said
    tail.forget("s1")
    assert copy.read_bytes() == b"one\ntwo\n"
    assert not list(told.iterdir()), "told only while the turn runs"
    assert not (copied / ".credentials.json").exists()


#: A turn putting a link in place of the home its account moved into the turn's directory.
_LINKS_ITS_MOVED_HOME = (
    'mv "$CLAUDE_CONFIG_DIR" "$CLAUDE_CONFIG_DIR.was" && ln -s "$1" "$CLAUDE_CONFIG_DIR" && '
    ': > "$2" && while [ ! -e "$3" ]; do sleep 0.1; done'
)


def test_a_link_in_place_of_a_moved_home_is_not_followed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fakes(tmp_path, monkeypatch)
    project = tmp_path / "project"
    project.mkdir()
    creds = tmp_path / "creds"
    creds.mkdir()
    (creds / ".credentials.json").write_text("a token\n")
    elsewhere = tmp_path / "elsewhere"
    (elsewhere / "projects" / "-w").mkdir(parents=True)
    (elsewhere / "projects" / "-w" / "s1.jsonl").write_bytes(b'{"elsewhere": 1}\n')
    copied = tmp_path / "epic" / "sessions" / "claude"
    told = tmp_path / "homes"
    told.mkdir()
    linked, go = tmp_path / "linked", tmp_path / "go"
    settings = AnchorConfig(
        target=f"ssh://box-{tmp_path.name}",
        workspace=str(project),
        native=True,
        projects=(("CLAUDE_CONFIG_DIR", str(creds)),),
        tells=str(told),
    )
    way = road(settings)
    profile = named("claude")
    assert way is not None
    assert profile is not None
    tail = Tail(way, profile, copied, told=told)

    turn = launch.popen(
        settings.command(
            [
                "/bin/sh",
                "-c",
                _LINKS_ITS_MOVED_HOME,
                "turn",
                *map(str, (elsewhere, linked, go)),
            ]
        ),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    try:
        _soon(lambda: linked.exists() and any(told.iterdir()))
        tail.copy(["s1"], whole=True)
    finally:
        go.touch()
        turn.communicate(timeout=60)
    assert not list(copied.rglob("*.jsonl"))
