"""`hmz serve` where one before it was ended by force, with the real daemon and connector.

systemd ends `hmz serve` alone and starts another in its place, so that running epics go on
(REQ-DAEMON-025). What a killed one leaves behind is that other's to look after: hmz-serve(1)
has it see that a controller runs, and its listeners open.
"""

from __future__ import annotations

import contextlib
import json
import os
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

from hmz.cli._internal.reach import connector as connector_bin
from hmz.cli._internal.reach import daemon as daemon_bin

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

pytestmark = pytest.mark.skipif(
    daemon_bin.found() is None or connector_bin.found() is None,
    reason="needs hmz-daemon and hmz-connector built",
)

#: How long anything here is waited for, in seconds.
_PATIENCE = 30.0


def _until[T](said: Callable[[], T | None], what: str) -> T:
    """What `said` says once it says something."""
    until = time.monotonic() + _PATIENCE
    while (found := said()) is None:
        assert time.monotonic() < until, f"waited for {what}"
        time.sleep(0.05)
    return found


class Machine:
    """One user's machine, in a home of its own."""

    def __init__(self, home: Path) -> None:
        # The suite's own for each test, short enough for a socket to be reached in.
        self.run = Path(os.environ["XDG_RUNTIME_DIR"])
        kinds = ("CONFIG", "DATA", "STATE", "CACHE")
        self.env = {
            "HOME": str(home),
            "PATH": "/usr/bin:/bin",
            "TMPDIR": os.environ["TMPDIR"],
            "XDG_RUNTIME_DIR": str(self.run),
            **{f"XDG_{kind}_HOME": str(home / kind.lower()) for kind in kinds},
        }
        self.started: list[subprocess.Popen[bytes]] = []

    def starts(self, *argv: str) -> subprocess.Popen[bytes]:
        """An `hmz` of this machine, leading a process group of its own."""
        started = subprocess.Popen(
            [sys.executable, "-m", "hmz", *argv],
            env=self.env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        self.started.append(started)
        return started

    def controls(self) -> subprocess.Popen[bytes]:
        """A daemon of this machine that a client of it might have started."""
        started = subprocess.Popen(
            [str(daemon_bin.found()), "run"],
            env=self.env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        self.started.append(started)
        return started

    def daemon(self, but: int = 0) -> int:
        """The pid of the daemon running, once one other than `but` does."""

        def said() -> int | None:
            with contextlib.suppress(OSError, ValueError):
                record: dict[str, Any] = json.loads(
                    (self.run / "hmz" / "daemon.json").read_text()
                )
                if record["pid"] != but and _runs(record["pid"]):
                    return record["pid"]
            return None

        return _until(said, "a daemon")

    def ends(self) -> None:
        for one in self.started:
            # The whole group: what a killed one started is in it still. A Mac refuses it where
            # nothing of it is left but what has ended.
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(one.pid, signal.SIGKILL)
            one.wait()


def _runs(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def _listens(port: int) -> bool:
    with contextlib.suppress(OSError):
        socket.create_connection(("127.0.0.1", port), 1.0).close()
        return True
    return False


@pytest.fixture
def machine(tmp_path: Path) -> Iterator[Machine]:
    made = Machine(tmp_path)
    try:
        yield made
    finally:
        made.ends()


def test_the_next_one_starts_a_daemon_where_the_one_left_behind_ends(
    machine: Machine,
) -> None:
    first = machine.starts("serve")
    left = machine.daemon()
    first.kill()
    first.wait()
    assert _runs(left), "the daemon goes on"

    second = machine.starts("serve")
    time.sleep(2.0)
    assert second.poll() is None
    assert machine.daemon() == left, "and is let be while it does"

    os.kill(left, signal.SIGTERM)
    theirs = machine.daemon(but=left)

    # Which is that one's own: it ends with it.
    second.terminate()
    assert second.wait(_PATIENCE) == 0
    _until(lambda: None if _runs(theirs) else True, "its daemon to end")


def test_two_that_see_one_daemon_end_go_on_beside_one_other(machine: Machine) -> None:
    # Ended by force, and reaped by nobody while this waits, as where process 1 reaps none.
    left = machine.controls()
    assert machine.daemon() == left.pid
    both = [machine.starts("serve") for _ in range(2)]
    time.sleep(2.0)
    os.kill(left.pid, signal.SIGKILL)

    theirs = machine.daemon(but=left.pid)
    # One whose daemon was refused looks for the other's for 5 seconds before it gives up.
    time.sleep(7.0)
    assert [one.poll() for one in both] == [None, None]
    assert machine.daemon() == theirs


@pytest.mark.skipif(
    not sys.platform.startswith("linux"),
    reason="launchd ends what a job leaves behind itself",
)
def test_the_connectors_of_one_killed_leave_their_ports_to_the_next(
    machine: Machine,
) -> None:
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    listen = ("serve", "--listen", f"tcp://127.0.0.1:{port}")
    first = machine.starts(*listen)
    machine.daemon()
    # A listener opens only while there is a secret.
    assert machine.starts("secret", "create", "phone").wait(_PATIENCE) == 0
    _until(lambda: _listens(port) or None, "the listener")

    first.kill()
    first.wait()
    _until(lambda: None if _listens(port) else True, "its connector to end")

    second = machine.starts(*listen)
    _until(lambda: _listens(port) or None, "the listener of the next")
    second.terminate()
    assert second.wait(_PATIENCE) == 0
    assert not _listens(port)
