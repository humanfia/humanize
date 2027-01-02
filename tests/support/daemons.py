"""What the black-box tests run the daemon with, and how every process of one ends with it.

`hmz`, the page's server and the SDK each find `hmz-daemon` by themselves: in the programs
directory of the home a test has, in this checkout's `target/`, else on `PATH`. No home has one
unless its test puts one there, so that a run of the suite is over the one in `target/`.
"""

from __future__ import annotations

import contextlib
import os
import signal
import subprocess
import sys
import threading
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

if TYPE_CHECKING:
    from collections.abc import Iterator

#: How long what puts chats away is given to stop.
_PATIENCE = 30.0


def path(*directories: Path | str) -> str:
    """A `PATH` of these directories, on which the daemon finds its Python.

    A test that names a whole `PATH` makes it with this. The daemon is told the interpreter
    flows and drivers run on by the `hmz` on `PATH`, which is last here: this environment's.
    """
    named = list(map(str, directories))
    environment = str(Path(sys.executable).parent)
    if environment not in named:
        named.append(environment)
    return os.pathsep.join(named)


def program(data: Path | str) -> Path:
    """Where a home has the `hmz-daemon` that every client there starts, before any other.

    Args:
      data: What its `XDG_DATA_HOME` names.

    Returns:
      The path, whether or not there is one.
    """
    # The version a checkout's packages say.
    return Path(data) / "hmz" / "programs" / "0.0.0" / "hmz-daemon"


#: What a process finds its machine directory by, and so is told apart from another test's by.
_FOUND_BY = (b"XDG_RUNTIME_DIR", b"TMPDIR")


def of_this_test(*places: str) -> list[tuple[int, str]]:
    """Every other process that was given one of these directories, and the program each runs.

    As its runtime or its temporary directory: one of them, one under it, or that of a machine
    the test moved to (`homes.rehome`), which is named after it. Read out of `/proc`, and so
    none but on Linux.
    """
    exact = {os.fsencode(one) for one in places}
    under = tuple(at + after for at in exact for after in (b"/", b"."))
    found: list[tuple[int, str]] = []
    for one in Path("/proc").glob("[0-9]*"):
        with contextlib.suppress(OSError):
            given = {
                value
                for each in (one / "environ").read_bytes().split(b"\0")
                for name, _, value in (each.partition(b"="),)
                if name in _FOUND_BY
            }
            if any(value in exact or value.startswith(under) for value in given):
                found.append((int(one.name), (one / "exe").readlink().name))
    return [one for one in found if one[0] != os.getpid()]


#: Waits for the end of its input, which the suite's process holds, however that ends; then ends
#: every process that has the directory it is given for its runtime or temporary directory.
_REAPER = """
import os, signal, sys, time
from tests.support.daemons import of_this_test

sys.stdin.read()
for _ in range(20):
    left = of_this_test(sys.argv[1])
    for pid, _ in left:
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass
    if not left:
        break
    time.sleep(0.1)
"""


@pytest.fixture(autouse=True, scope="session")
def _nothing_outlives_the_suite(_sockets: Path) -> Iterator[None]:
    """Ends what the tests started where the suite is cut off, before any fixture ends it.

    A daemon and a `coganchor` are in sessions of their own, which no signal sent to the
    suite's process group reaches.
    """
    ends = subprocess.Popen(
        [sys.executable, "-c", _REAPER, str(_sockets)],
        cwd=Path(__file__).resolve().parents[2],
        stdin=subprocess.PIPE,
        start_new_session=True,
    )
    try:
        yield
    finally:
        ends.communicate()


@pytest.fixture(autouse=True)
def _daemons_end_with_their_test(
    request: pytest.FixtureRequest, _machine_temp: None
) -> Iterator[None]:
    """Ends every process a test left in its own runtime or temporary directory.

    Read out of `/proc`; where there is none, those its machine directory names.
    """
    places = os.environ["XDG_RUNTIME_DIR"], os.environ["TMPDIR"]
    yield
    if not {"integration", "e2e"} & set(request.path.parts):
        return
    if not Path("/proc/self/environ").exists():
        from tests.support.doubles_daemon import hosting

        with hosting():
            return
    left = of_this_test(*places)
    for pid, _ in left:
        with contextlib.suppress(OSError):
            os.kill(pid, signal.SIGKILL)


@pytest.fixture
def daemon(_machine_temp: None, _humanize_home: None) -> None:
    """This machine's daemon, on the test's own socket, until the test ends.

    Started by the first client that reaches it, as any is, and so with the environment the
    test has set up by then.
    """


def _between_turns(status: dict[str, Any]) -> bool:
    return (
        status.get("epic_kind") == "chat"
        and not status.get("attached")
        and status.get("turn") == "done"
    )


@pytest.fixture
def folding(_machine_temp: None, _humanize_home: None) -> Iterator[threading.Event]:
    """Puts a chat nobody reads away within a second of its turn's end, once this is set.

    A daemon folds one after a minute. Closing its host leaves the same
    behind it: a chat at rest, its record ended, which carries on when it is spoken to.
    """
    from hmz.sdk._internal.reach import local

    begun, over = threading.Event(), threading.Event()

    def folds() -> None:
        while not over.wait(0.3):
            if not begun.is_set():
                continue
            with contextlib.suppress(OSError):
                for host in local.daemons():
                    if host.slot.startswith("chat:") and _between_turns(host.status()):
                        host.stop()

    thread = threading.Thread(target=folds, daemon=True, name="folds-fast")
    thread.start()
    try:
        yield begun
    finally:
        over.set()
        thread.join(_PATIENCE)


@pytest.fixture
def folds_fast(folding: threading.Event) -> None:
    """Puts a chat nobody reads away within a second of its turn's end, all through the test."""
    folding.set()
