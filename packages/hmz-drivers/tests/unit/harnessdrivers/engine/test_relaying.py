"""`_engine.relaying`: a program a library starts itself, which the owner starts instead."""

from __future__ import annotations

import errno
import json
import os
import signal
import socket
import stat
import subprocess
import sys
import time
from typing import TYPE_CHECKING, Any

import pytest

from hmz.harnessdrivers._engine.launch import Launch
from hmz.harnessdrivers._engine.relaying import Relayed, relayed

from ....support.owner_here import Here

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from pathlib import Path


@pytest.fixture
def here(tmp_path: Path) -> Iterator[Here]:
    made = Here(tmp_path)
    yield made
    made.owner.leaves("s1")


def through(here: Here, *argv: str, **given: Any) -> Relayed:
    return relayed(Launch(argv, owned=here.session(**given).start({})))


def shell(here: Here, script: str) -> Relayed:
    return through(here, "sh", "-c", script, "sh")


def until(is_so: Callable[[], bool]) -> None:
    end = time.monotonic() + 20
    while not is_so():
        assert time.monotonic() < end
        time.sleep(0.01)


def test_it_reads_writes_and_ends_as_the_program(here: Here) -> None:
    command = shell(here, 'cat; echo "$1" >&2; exit 7')
    for said in ("one", "two"):
        ran = subprocess.run(
            [*command, said], input=b"in\xff\n", capture_output=True, check=False
        )
        assert (ran.stdout, ran.stderr) == (b"in\xff\n", f"{said}\n".encode())
        assert ran.returncode == 7
    assert len(here.of("process.start")) == 2


def test_much_goes_through_both_ways(here: Here) -> None:
    whole = os.urandom(5 << 20)
    ran = subprocess.run(
        through(here, "cat"), input=whole, capture_output=True, check=True
    )
    assert ran.stdout == whole


def test_the_program_has_the_environment_and_directory_of_the_relay(
    here: Here, tmp_path: Path
) -> None:
    other = tmp_path / "other"
    other.mkdir()
    said = "import json, os; print(json.dumps([os.getcwd(), os.environ['ADDED']]))"
    ran = subprocess.run(
        through(here, sys.executable, "-c", said),
        cwd=other,
        env={**os.environ, "ADDED": "é"},
        capture_output=True,
        check=True,
    )
    assert json.loads(ran.stdout) == [str(other), "é"]
    (asked,) = here.of("process.start")
    assert asked["env"] == {"ADDED": "é"}


def test_nothing_is_imported_from_where_the_program_works(
    here: Here, tmp_path: Path
) -> None:
    work = tmp_path / "work"
    (work / "hmz").mkdir(parents=True)
    planted = "import sys; sys.exit('imported from where the program works')"
    for name in ("json", "socket", "hmz/__init__", "site", "sitecustomize"):
        (work / f"{name}.py").write_text(planted)
    for path in (None, str(work)):
        env = {**os.environ, **({} if path is None else {"PYTHONPATH": path})}
        ran = subprocess.run(
            shell(here, "echo ran"), cwd=work, env=env, capture_output=True, check=False
        )
        assert (ran.returncode, ran.stdout) == (0, b"ran\n"), ran.stderr


def test_a_signal_is_passed_on(here: Here) -> None:
    command = shell(
        here, "trap 'echo told; exit 5' TERM; echo up; while :; do sleep 0.05; done"
    )
    with subprocess.Popen(command, stdout=subprocess.PIPE) as started:
        assert started.stdout is not None
        assert started.stdout.readline() == b"up\n"
        started.terminate()
        assert started.stdout.read() == b"told\n"
        assert started.wait(20) == 5


def test_it_ends_by_the_signal_its_program_ended_by(here: Here) -> None:
    ran = subprocess.run(shell(here, "kill -KILL $$"), check=False)
    assert ran.returncode == -signal.SIGKILL


def test_a_relay_that_is_killed_leaves_no_program(here: Here) -> None:
    with subprocess.Popen(
        shell(here, "echo up; sleep 60"), stdout=subprocess.PIPE
    ) as started:
        assert started.stdout is not None
        assert started.stdout.readline() == b"up\n"
        started.kill()
    until(lambda: here.programs.last().ran.poll() is not None)


@pytest.mark.parametrize(
    ("kind", "status"), [("HarnessNotInstalled", 127), ("InvalidPlacement", 126)]
)
def test_a_program_that_does_not_start_fails_as_in_a_shell(
    here: Here, kind: str, status: int
) -> None:
    here.on["process.start"] = lambda _asked: {
        "error": {"message": "it would not", "data": {"kind": kind}}
    }
    ran = subprocess.run(through(here, "cli"), capture_output=True, check=False)
    assert ran.returncode == status
    assert b"cli: " in ran.stderr
    assert b"it would not" in ran.stderr


def test_what_its_owner_refused_is_kept_until_a_program_starts(here: Here) -> None:
    starts = here.on["process.start"]
    here.on["process.start"] = lambda _asked: {
        "error": {"message": "no fence", "data": {"kind": "HarnessSandboxed"}}
    }
    made = relayed(Launch(["true"], owned=here.session().start({})))
    assert made.refused is None
    assert subprocess.run(made, capture_output=True, check=False).returncode != 0
    assert made.refused is not None
    assert (made.refused.kind, made.refused.strerror) == (
        "HarnessSandboxed",
        "no fence",
    )
    here.on["process.start"] = starts
    assert subprocess.run(made, capture_output=True, check=False).returncode == 0
    assert made.refused is None
    made.close()


def test_its_socket_is_this_users_alone_and_gone_with_the_session(here: Here) -> None:
    command = through(here, "true")
    (at,) = (here.at / "s1" / "given").iterdir()
    assert stat.S_IMODE(at.stat().st_mode) == 0o600
    here.owner.leaves("s1")
    assert not at.exists()
    ran = subprocess.run(command, capture_output=True, check=False)
    assert ran.returncode == 126
    assert b"nobody starts this program" in ran.stderr


def test_its_socket_is_gone_as_soon_as_it_is_closed(here: Here) -> None:
    """Not a moment later: what comes next finds its directory as it was."""
    left: list[Path] = []
    for _ in range(20):
        made = through(here, "true")
        made.close()
        left += (here.at / "s1" / "given").iterdir()
        made.close()
    assert left == []


def test_a_directory_of_any_length_holds_the_socket(here: Here, tmp_path: Path) -> None:
    deep = tmp_path / ("d" * 120)
    deep.mkdir()
    ran = subprocess.run(
        through(here, "echo", "x", given=str(deep)), capture_output=True, check=True
    )
    assert ran.stdout == b"x\n"


#: Has a process go on as no child of whoever started it.
DETACHED = """
if os.fork():
    os._exit(0)
os.setsid()
time.sleep(0.5)
"""


def connects(command: Relayed, does: str) -> bytes:
    """What a Python that imports the relay wrote, given the path of its socket."""
    prelude = "import os, runpy, sys, time\nrelay = runpy.run_path(sys.argv[1])\n"
    argv = [sys.executable, "-c", prelude + does, *command[2:]]
    return subprocess.run(argv, stdout=subprocess.PIPE, timeout=60, check=False).stdout


@pytest.mark.parametrize("orphan", [False, True])
def test_only_what_this_process_started_has_a_program_started(
    here: Here, *, orphan: bool
) -> None:
    relays = "sys.exit(relay['main'](['relay', sys.argv[2]]))"
    said = connects(through(here, "echo", "x"), DETACHED * orphan + relays)
    assert said == (b"" if orphan else b"x\n")
    assert len(here.of("process.start")) == (not orphan)


def test_one_that_says_nothing_is_let_go_of(
    here: Here, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("hmz.harnessdrivers._engine.relaying._SAYING", 0.2)
    says = "print(relay['connected'](sys.argv[2]).recv(1), flush=True)"
    assert connects(through(here, "true"), says) == b"b''\n"
    assert not here.of("process.start")


def test_what_cannot_be_taken_in_is_not_asked_for_without_a_pause(
    here: Here, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[float] = []
    accept = socket.socket.accept

    def full(self: socket.socket) -> Any:
        asked.append(time.monotonic())
        if len(asked) < 4:
            raise OSError(errno.EMFILE, "too many open files")
        return accept(self)

    monkeypatch.setattr(socket.socket, "accept", full)
    ran = subprocess.run(through(here, "echo", "x"), capture_output=True, check=True)
    assert ran.stdout == b"x\n"
    assert asked[3] - asked[0] >= 0.5


def test_a_program_of_another_machine_or_of_ones_own_is_not_relayed(here: Here) -> None:
    with pytest.raises(NotImplementedError, match="this machine"):
        through(here, "true", where="there", given=None)
    with pytest.raises(NotImplementedError, match="the owner starts"):
        relayed(["true"])
