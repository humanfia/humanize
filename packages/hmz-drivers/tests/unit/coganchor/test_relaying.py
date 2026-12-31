"""`hmz.coganchor.relaying`: a program a library starts itself, which the owner starts instead."""

from __future__ import annotations

import json
import os
import signal
import stat
import subprocess
import sys
import time
from typing import TYPE_CHECKING, Any

import pytest

from hmz.coganchor.launch import Launch
from hmz.coganchor.relaying import Relayed, relayed

from ...support.owner_here import Here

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


def test_its_socket_is_this_users_alone_and_gone_with_the_session(here: Here) -> None:
    command = through(here, "true")
    (socket,) = (here.at / "s1" / "given").iterdir()
    assert stat.S_IMODE(socket.stat().st_mode) == 0o600
    here.owner.leaves("s1")
    until(lambda: not socket.exists())
    ran = subprocess.run(command, capture_output=True, check=False)
    assert ran.returncode == 126
    assert b"nobody starts this program" in ran.stderr


@pytest.mark.skipif(sys.platform != "linux", reason="its path is too long elsewhere")
def test_a_directory_of_any_length_holds_the_socket(here: Here, tmp_path: Path) -> None:
    deep = tmp_path / ("d" * 120)
    deep.mkdir()
    ran = subprocess.run(
        through(here, "echo", "x", given=str(deep)), capture_output=True, check=True
    )
    assert ran.stdout == b"x\n"


def test_a_program_of_another_machine_or_of_ones_own_is_not_relayed(here: Here) -> None:
    with pytest.raises(NotImplementedError, match="this machine"):
        through(here, "true", where="there", given=None)
    with pytest.raises(NotImplementedError, match="the owner starts"):
        relayed(["true"])
