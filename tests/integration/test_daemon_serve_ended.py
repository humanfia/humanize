"""What `hmz serve` runs beside it, and what goes on once it ends: the runs, first of all.

The Linux login service has systemd end `hmz serve` alone and start another in its place, so
that the runs it holds go on, as hmz-ctl(1) has flow runners do. What it started ends with it,
though it was killed: hmz-serve(1) has the next one ensure that this machine's controller runs,
and open its listeners.
"""

from __future__ import annotations

import contextlib
import os
import pty
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from hmz import where
from hmz.reach import local
from hmz.trust.secrets import Secrets
from tests.support.doubles_daemon import (
    SAYS,
    Heard,
    hosting,
    login_shell,
    project,
    until,
    written,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

pytestmark = pytest.mark.timeout(180)

type _Serves = Callable[..., subprocess.Popen[bytes]]


@pytest.fixture
def serves(tmp_path: Path) -> Iterator[_Serves]:
    """Starts an `hmz serve` of this machine, leading a session of its own as a service does."""
    started: list[subprocess.Popen[bytes]] = []
    shell = login_shell(tmp_path / "login")

    def starts(*argv: str, terminal: int | None = None) -> subprocess.Popen[bytes]:
        one = subprocess.Popen(
            # `-P` as the installed `hmz` is: nothing is imported from where it is run.
            [sys.executable, "-Pm", "hmz", "serve", *argv],
            env={**os.environ, "SHELL": shell},
            stdin=subprocess.DEVNULL if terminal is None else terminal,
            stdout=terminal,
            stderr=terminal,
            start_new_session=True,
        )
        started.append(one)
        return one

    with hosting():
        try:
            yield starts
        finally:
            for one in started:
                # The whole group: what a killed one started is in it still.
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(one.pid, signal.SIGKILL)
                one.wait()


def _daemon(but: int = 0) -> int:
    """The pid of this machine's daemon, once one other than `but` answers."""
    found = 0

    def answers() -> bool:
        nonlocal found
        found = where.held(where.at()).get("pid", 0)
        if found in (0, but):
            return False
        with contextlib.suppress(OSError):
            where.connects(where.at(), 1.0).close()
            return True
        return False

    assert until(answers), "no daemon came up"
    return found


def _listener() -> tuple[tuple[str, str], int]:
    """What has `hmz serve` listen on a port of this machine that is free, and that port."""
    # A listener opens only while there is a secret.
    Secrets().generate("phone")
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    return ("--listen", f"tcp://127.0.0.1:{port}"), port


def _listens(port: int) -> bool:
    with contextlib.suppress(OSError):
        socket.create_connection(("127.0.0.1", port), 1.0).close()
        return True
    return False


def test_a_run_goes_on_where_the_serve_that_held_it_ends(
    serves: _Serves, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    written(project(tmp_path, monkeypatch), "says", SAYS)
    first = serves()
    _daemon()
    held = local.host()
    heard = Heard()
    with held.link(name="starter") as link:
        link.heard(heard)
        assert link.start("./says", "the parser", budget={"cost": 1})["run"] == 1
        assert until(lambda: heard.of("started"))

    # launchd ends what is left of a job's process group, which the runner is not in.
    assert os.getpgid(held.pid) != first.pid
    if sys.platform.startswith("linux"):
        # systemd goes by control group instead, which a session of its own does not leave:
        # the unit has to say that `hmz serve` alone is to be ended.
        groups = [Path(f"/proc/{pid}/cgroup") for pid in (first.pid, held.pid)]
        assert groups[0].read_text() == groups[1].read_text()

    first.terminate()
    assert first.wait(30) == 0
    assert held.alive

    serves()
    _daemon()
    again = local.host()
    assert again.pid == held.pid
    heard = Heard()
    with again.link(name="back") as link:
        link.heard(heard)
        Path("go").touch()
        assert until(lambda: heard.of("ended"))
    assert heard.of("ended")[0]["how"] == "done"


def test_a_serve_starts_a_daemon_once_the_one_that_ran_before_it_ends(
    serves: _Serves,
) -> None:
    local.start()
    # Held to, as one started on demand goes with its last client.
    with contextlib.closing(where.connects(where.at())):
        before = _daemon()
        serving = serves()
        time.sleep(3.0)
        assert serving.poll() is None
        assert _daemon() == before, "it is let be while it runs"
        os.kill(before, signal.SIGTERM)
    theirs = _daemon(but=before)

    # Which is that one's own: it ends with it.
    serving.terminate()
    assert serving.wait(30) == 0
    assert until(lambda: not where.alive(theirs))


def test_what_a_serve_starts_imports_nothing_from_where_it_is_run(
    serves: _Serves, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A project's own module, named as one of the standard library's that they import.
    marks = tmp_path / "imported"
    (project(tmp_path, monkeypatch) / "argparse.py").write_text(
        "import sys\n"
        f"with open({str(marks)!r}, 'a') as marks:\n"
        "    print(sys.argv, file=marks)\n"
        "del sys.path[0], sys.modules['argparse']\n"
        "import argparse\n"
    )

    listen, port = _listener()
    serves(*listen)
    _daemon()
    assert until(lambda: _listens(port))

    assert not marks.exists(), marks.read_text()


def test_a_serve_goes_on_while_the_machine_directory_cannot_be_used(
    serves: _Serves,
) -> None:
    serving = serves()
    daemon = _daemon()
    machine = where.at()

    # As it is refused where somebody else could write to it.
    machine.chmod(0o777)
    os.kill(daemon, signal.SIGKILL)
    time.sleep(2.0)
    machine.chmod(0o700)
    assert serving.poll() is None
    assert _daemon(but=daemon)

    # One that finds it so as it starts is refused, and says why.
    serving.terminate()
    assert serving.wait(30) == 0
    machine.chmod(0o777)
    assert serves().wait(30) == 1


def _connector(serving: subprocess.Popen[bytes]) -> int:
    """The pid of the connector `serving` runs."""
    listed = subprocess.run(
        ["ps", "-A", "-o", "pid=,ppid=,args="],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    (found,) = (
        int(pid)
        for pid, parent, args in (one.split(None, 2) for one in listed.splitlines())
        if int(parent) == serving.pid and " connector " in args
    )
    return found


def test_a_serve_goes_on_once_its_terminal_is_closed(serves: _Serves) -> None:
    listen, port = _listener()
    terminal, theirs = pty.openpty()
    serving = serves(*listen, terminal=theirs)
    os.close(theirs)
    assert until(lambda: _listens(port))
    daemon = _daemon()

    # As closing a terminal does: whatever is written there from now on fails.
    os.close(terminal)
    serving.send_signal(signal.SIGHUP)
    with pytest.raises(subprocess.TimeoutExpired):
        serving.wait(2)
    assert _daemon() == daemon

    # What it says of each that ends, and of the listener opened anew, has nowhere to go.
    os.kill(daemon, signal.SIGTERM)
    again = _daemon(but=daemon)
    connector = _connector(serving)
    os.kill(connector, signal.SIGKILL)
    assert until(lambda: not where.alive(connector))
    assert until(lambda: _listens(port))
    assert _daemon() == again, "the connector's end took the daemon with it"
    assert local.host().alive, "a daemon with nowhere to write holds no run"

    serving.terminate()
    assert serving.wait(30) == 0


@pytest.mark.skipif(
    not sys.platform.startswith("linux"),
    reason="launchd ends what a job leaves behind itself",
)
def test_what_a_killed_serve_started_makes_way_for_the_next(
    serves: _Serves,
) -> None:
    listen, port = _listener()
    first = serves(*listen)
    assert until(lambda: _listens(port))
    left = _daemon()

    first.kill()
    first.wait()
    second = serves(*listen)
    assert until(lambda: not where.alive(left)), "its daemon goes on"
    theirs = _daemon(but=left)
    assert until(lambda: _listens(port))

    second.terminate()
    assert second.wait(30) == 0
    assert not _listens(port), "a connector goes on"
    assert until(lambda: not where.alive(theirs))
