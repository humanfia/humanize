"""One user's machine: a home of its own, with the real `hmz` and controller run in it."""

from __future__ import annotations

import contextlib
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

from hmz.cli._internal.reach import daemon as daemon_bin

if TYPE_CHECKING:
    from collections.abc import Callable

#: How long anything here is waited for, in seconds.
PATIENCE = 30.0


def until[T](said: Callable[[], T | None], what: str) -> T:
    """What `said` says once it says something."""
    deadline = time.monotonic() + PATIENCE
    while (found := said()) is None:
        assert time.monotonic() < deadline, f"waited for {what}"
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
        #: What has `serve` run here: `hmz` or `hmz-daemon`.
        self.serving = "hmz"

    def starts(self, *argv: str) -> subprocess.Popen[bytes]:
        """An `hmz` of this machine, leading a process group of its own."""
        return self._runs(sys.executable, "-m", "hmz", *argv)

    def serves(self, *argv: str) -> subprocess.Popen[bytes]:
        """The `serve` of the program this machine is served by."""
        if self.serving == "hmz":
            return self.starts("serve", *argv)
        return self._runs(str(daemon_bin.found()), "serve", *argv)

    def controls(self) -> subprocess.Popen[bytes]:
        """A daemon of this machine that a client of it might have started."""
        return self._runs(str(daemon_bin.found()), "run")

    def _runs(self, *argv: str) -> subprocess.Popen[bytes]:
        started = subprocess.Popen(
            argv,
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
                if record["pid"] != but and runs(record["pid"]):
                    return record["pid"]
            return None

        return until(said, "a daemon")

    def ends(self) -> None:
        for one in self.started:
            # The whole group: what a killed one started is in it still. A Mac refuses it where
            # nothing of it is left but what has ended.
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(one.pid, signal.SIGKILL)
            one.wait()
        # One a client started leads a session of its own, which it is in no group of here.
        with contextlib.suppress(OSError, ValueError):
            record = json.loads((self.run / "hmz" / "daemon.json").read_text())
            os.kill(record["pid"], signal.SIGKILL)


def runs(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True
