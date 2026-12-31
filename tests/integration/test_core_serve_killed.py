"""`serve` where one before it was ended by force, with the real daemon and connector.

systemd ends `hmz serve`, or `hmz-daemon serve`, alone and starts another in its place, so that
running epics go on (REQ-DAEMON-025). What a killed one leaves behind is that other's to look after:
hmz-serve(1) and hmz-daemon(1) have it see that a daemon runs, and its listeners open.
"""

from __future__ import annotations

import contextlib
import os
import signal
import socket
import sys
import time
from typing import TYPE_CHECKING

import pytest

from hmz.sdk._internal.reach import connector as connector_bin
from hmz.sdk._internal.reach import daemon as daemon_bin
from tests.support.core.machine import PATIENCE, Machine, runs, until

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

pytestmark = pytest.mark.skipif(
    daemon_bin.found() is None or connector_bin.found() is None,
    reason="needs hmz-daemon and hmz-connector built",
)


def _listens(port: int) -> bool:
    with contextlib.suppress(OSError):
        socket.create_connection(("127.0.0.1", port), 1.0).close()
        return True
    return False


@pytest.fixture(params=["hmz", "hmz-daemon"])
def machine(tmp_path: Path, request: pytest.FixtureRequest) -> Iterator[Machine]:
    made = Machine(tmp_path)
    made.serving = request.param
    try:
        yield made
    finally:
        made.ends()


def test_the_next_one_starts_a_daemon_where_the_one_left_behind_ends(
    machine: Machine,
) -> None:
    """REQ-DAEMON-080."""
    first = machine.serves()
    left = machine.daemon()
    first.kill()
    first.wait()
    assert runs(left), "the daemon goes on"

    second = machine.serves()
    time.sleep(2.0)
    assert second.poll() is None
    assert machine.daemon() == left, "and is let be while it does"

    os.kill(left, signal.SIGTERM)
    theirs = machine.daemon(but=left)

    # Which is that one's own: it ends with it.
    second.terminate()
    assert second.wait(PATIENCE) == 0
    until(lambda: None if runs(theirs) else True, "its daemon to end")


def test_two_that_see_one_daemon_end_go_on_beside_one_other(machine: Machine) -> None:
    # Ended by force, and reaped by nobody while this waits, as where process 1 reaps none.
    left = machine.controls()
    assert machine.daemon() == left.pid
    both = [machine.serves() for _ in range(2)]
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
    """REQ-CLI-012, REQ-DAEMON-082."""
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    listen = ("--listen", f"tcp://127.0.0.1:{port}")
    first = machine.serves(*listen)
    machine.daemon()
    # A listener opens only while there is a secret.
    assert machine.starts("secret", "create", "phone").wait(PATIENCE) == 0
    until(lambda: _listens(port) or None, "the listener")

    first.kill()
    first.wait()
    until(lambda: None if _listens(port) else True, "its connector to end")

    second = machine.serves(*listen)
    until(lambda: _listens(port) or None, "the listener of the next")
    second.terminate()
    assert second.wait(PATIENCE) == 0
    assert not _listens(port)
