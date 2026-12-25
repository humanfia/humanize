"""`hmz web` stopped from outside: by a signal, or by whatever started it letting go of its stdin.

Each is `hmz web` itself, a process of its own, opening its browser on a stand-in that opens
nothing -- so that the page forwarding a browser is written, and can be found gone.
"""

from __future__ import annotations

import os
import re
import signal
import socket
import subprocess
import sys
import threading
import time
from typing import TYPE_CHECKING

import pytest

from hmz.web._internal.places import machine
from tests.support.doubles_web import PATIENCE

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

#: How many requests are answered before a signal is sent among them.
_ANSWERED = 50

#: A request for a file the page does not have, answered and then let go of.
_ASKED = b"GET /nothing.js HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n"

#: Runs the line after it with every signal that stops `hmz web` ignored, which they stay
#: across the exec, as a hangup stays ignored under `nohup`.
_IGNORING = (
    "import os, signal, sys\n"
    "for one in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):\n"
    "    signal.signal(one, signal.SIG_IGN)\n"
    "os.execv(sys.executable, [sys.executable, *sys.argv[1:]])\n"
)


def _stops(
    tmp_path: Path,
    stop: Callable[[subprocess.Popen[str], int], object],
    *,
    ignoring: bool = False,
) -> None:
    """Starts `hmz web --attached`, stops it with `stop` once it listens, and checks it let go.

    `stop` is given the process and the port it listens on. `ignoring`, it is started with
    every signal that stops it ignored.
    """
    line = [sys.executable, "-m", "hmz", "web", "--port", "0", "--attached"]
    if ignoring:
        line[1:1] = ["-c", _IGNORING]
    started = subprocess.Popen(
        line,
        cwd=tmp_path,
        env={**os.environ, "BROWSER": "true", "DISPLAY": ":0"},
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        assert started.stdout is not None
        said = re.fullmatch(
            r"hmz web: http://127\.0\.0\.1:(\d+)/\?key=\S+\n", started.stdout.readline()
        )
        assert said is not None
        port = int(said[1])
        page = machine() / f"web-{port}.html"
        # Written once the address is said, as the browser is opened on it.
        waited = time.monotonic() + PATIENCE
        while not page.exists():
            assert time.monotonic() < waited, "no page forwarding a browser was written"
            time.sleep(0.05)
        stop(started, port)
        # Waited on rather than communicated with, which would close stdin itself -- a stop
        # of its own beside the one being tested -- and fails on one closed already.
        started.wait(timeout=PATIENCE)
        assert started.stderr is not None
        errors = started.stderr.read()
    finally:
        if started.poll() is None:
            started.kill()
            started.wait()
        for held in (started.stdin, started.stdout, started.stderr):
            if held is not None:
                held.close()
    assert started.returncode == 0, errors
    assert "Traceback" not in errors
    assert not page.exists()
    with socket.socket() as again:
        # Listened on by nothing: what TCP keeps for a while of a connection the server ended
        # first is not the port held.
        again.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        again.bind(("127.0.0.1", port))


def _asks(port: int, until: threading.Event, answered: list[int]) -> None:
    """Asks for a file the page does not have, a connection apiece, until told or refused.

    Each connection is a thread the server starts on the thread that serves, as a browser
    loading the page's files has it start one.
    """
    while not until.is_set():
        try:
            with socket.create_connection(("127.0.0.1", port), PATIENCE) as asked:
                asked.sendall(_ASKED)
                while asked.recv(1 << 16):
                    pass
        except OSError:
            return
        answered.append(1)


@pytest.mark.parametrize("ignoring", [False, True])
def test_it_stops_once_its_stdin_closes(tmp_path: Path, ignoring: bool) -> None:
    # Whatever its signals: the end of stdin is a word to stop of its own.
    def closes(started: subprocess.Popen[str], _port: int) -> None:
        assert started.stdin is not None
        started.stdin.close()

    _stops(tmp_path, closes, ignoring=ignoring)


@pytest.mark.parametrize("signum", [signal.SIGTERM, signal.SIGHUP, signal.SIGINT])
def test_a_signal_stops_it_as_an_interrupt_does(
    tmp_path: Path, signum: signal.Signals
) -> None:
    def signals(started: subprocess.Popen[str], port: int) -> None:
        # Among requests still coming, which keep the thread that serves starting threads:
        # wherever it stands, the signal is the word to stop, never an exception there.
        until = threading.Event()
        answered: list[int] = []
        asking = [
            threading.Thread(target=_asks, args=(port, until, answered), daemon=True)
            for _ in range(2)
        ]
        for one in asking:
            one.start()
        try:
            waited = time.monotonic() + PATIENCE
            while len(answered) < _ANSWERED:
                assert time.monotonic() < waited, f"{len(answered)} requests answered"
                time.sleep(0.01)
            started.send_signal(signum)
        finally:
            until.set()
            for one in asking:
                one.join(PATIENCE)

    _stops(tmp_path, signals)


@pytest.mark.parametrize("first", [signal.SIGTERM, signal.SIGHUP, signal.SIGINT])
def test_an_interrupt_while_it_lets_go_leaves_nothing_behind(
    tmp_path: Path, first: signal.Signals
) -> None:
    # After a terminate or a hangup it is ignored; after an interrupt it cuts the stopping
    # short, which leaves no page behind either: the page goes first.
    def stops_twice(started: subprocess.Popen[str], _port: int) -> None:
        started.send_signal(first)
        time.sleep(0.1)
        started.send_signal(signal.SIGINT)

    _stops(tmp_path, stops_twice)
