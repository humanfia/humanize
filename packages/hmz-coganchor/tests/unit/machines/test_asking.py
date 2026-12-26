"""A question of a platform's command, given up with whoever waits for it."""

from __future__ import annotations

import asyncio
import subprocess
import sys
import threading
import time
from typing import TYPE_CHECKING

import pytest

from hmz.coganchor.machines import asking

if TYPE_CHECKING:
    from pathlib import Path

#: Starts a process as `docker` starts an `ssh`, says both pids, and never ends.
NEVER = """
import os, pathlib, subprocess, sys, time
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(3600)"])
at = pathlib.Path(sys.argv[1])
at.with_suffix(".new").write_text(f"{os.getpid()} {child.pid}")
at.with_suffix(".new").rename(at)
time.sleep(3600)
"""


def _lives(pid: int) -> bool:
    try:
        with open(f"/proc/{pid}/stat", encoding="utf-8") as said:  # noqa: PTH123
            return said.read().rpartition(")")[2].split()[0] != "Z"
    except OSError:
        return False


@pytest.mark.parametrize("ends", ["given up", "in time"])
def test_a_question_that_is_over_leaves_nothing_it_started(
    tmp_path: Path, ends: str
) -> None:
    at = tmp_path / "pids"
    given_up = threading.Event()

    def gives_up() -> None:
        while not at.exists():
            time.sleep(0.005)
        if ends == "given up":
            given_up.set()

    giving = threading.Thread(target=gives_up)
    giving.start()
    argv = [sys.executable, "-c", NEVER, str(at)]
    kind = asking.GivenUpError if ends == "given up" else TimeoutError
    with asking.until(given_up), pytest.raises(kind):
        asking.run(argv, 60 if ends == "given up" else 3)
    giving.join()

    until = time.monotonic() + 5
    pids = [int(one) for one in at.read_text().split()]
    while any(_lives(pid) for pid in pids) and time.monotonic() < until:
        time.sleep(0.01)
    assert not any(_lives(pid) for pid in pids)


def test_a_question_asked_for_nobody_is_not_asked(tmp_path: Path) -> None:
    given_up = threading.Event()
    given_up.set()

    with asking.until(given_up), pytest.raises(asking.GivenUpError):
        asking.run(["touch", str(tmp_path / "asked")], 60)

    assert not (tmp_path / "asked").exists()
    asking.run(["touch", str(tmp_path / "asked")], 60)
    assert (tmp_path / "asked").exists()


async def test_what_gives_up_is_of_the_task_and_the_threads_it_starts() -> None:
    first, second = threading.Event(), threading.Event()
    first.set()

    async def asks(given_up: threading.Event) -> str:
        with asking.until(given_up):
            await asyncio.sleep(0)
            said = await asyncio.to_thread(asking.run, ["echo", "yes"], 60)
            return said.stdout

    said = await asyncio.gather(asks(first), asks(second), return_exceptions=True)

    assert isinstance(said[0], asking.GivenUpError)
    assert said[1] == "yes\n"
    assert asking.giving_up() is None


@pytest.mark.parametrize("ambient", [False, True])
def test_an_answer_is_as_the_command_ended(ambient: bool) -> None:
    argv = [
        sys.executable,
        "-c",
        "import sys; print(sys.stdin.read()); sys.exit('no')",
    ]

    with asking.until(threading.Event() if ambient else None):
        said = asking.run(argv, 60)

        assert (said.returncode, said.stdout, said.stderr) == (1, "\n", "no\n")
        with pytest.raises(FileNotFoundError):
            asking.run(["/nowhere/at/all"], 60)


def test_removing_is_not_given_up_and_says_why_it_failed(tmp_path: Path) -> None:
    given_up = threading.Event()
    given_up.set()
    with asking.until(given_up):
        assert asking.removed(["touch", str(tmp_path / "removed")], 60) is None
        assert (tmp_path / "removed").exists()
        assert "/nowhere" in (asking.removed(["/nowhere/at/all"], 60) or "")
        assert asking.removed(["false"], 60) == "false exited 1"
        assert "did not answer" in (asking.removed(["sleep", "60"], 0.1) or "")
        gone = ["sh", "-c", "echo 'No such container: x' >&2; exit 1"]
        assert asking.removed(gone, 60) is None
        assert asking.removed(gone, 60, ["no such service"]) == "No such container: x"


def test_a_question_takes_what_a_command_takes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asked: list[dict[str, object]] = []

    def run(argv: list[str], **said: object) -> subprocess.CompletedProcess[str]:
        asked.append(said)
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(subprocess, "run", run)
    asking.run(["docker"], 3, env={"A": "b"})

    assert (asked[0]["env"], asked[0]["timeout"]) == ({"A": "b"}, 3)
