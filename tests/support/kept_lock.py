"""Another program that writes `settings.toml` as one under test does."""

from __future__ import annotations

import fcntl
import os
import shutil
import subprocess
import time
from pathlib import Path
from typing import TYPE_CHECKING, Self

if TYPE_CHECKING:
    from collections.abc import Callable

#: How long a program is waited for to come to the lock, in seconds.
PATIENCE = 60.0


def _opened(pid: int, path: Path) -> int:
    """How many descriptors a process has on a file."""
    if (held := Path(f"/proc/{pid}/fd")).is_dir():
        found = 0
        for one in held.iterdir():
            try:
                found += one.readlink() == path
            except OSError:  # closed since
                continue
        return found
    lsof = shutil.which("lsof", path=f"{os.defpath}:/usr/sbin")
    assert lsof, "neither /proc nor lsof says what a process has open"
    said = subprocess.run(
        [lsof, "-a", "-p", str(pid), "-Fn", str(path)],
        capture_output=True,
        text=True,
        timeout=PATIENCE,
        check=False,
    )
    return said.stdout.splitlines().count(f"n{path}")


class Writer:
    """It has read `settings.toml` under the lock, and is about to write a key of its own."""

    def __init__(self, directory: Path) -> None:
        directory.mkdir(parents=True, exist_ok=True)
        self.path = directory.resolve() / "settings.toml"
        self._lock = os.open(
            self.path.with_name(".settings.toml.lock"),
            os.O_CREAT | os.O_RDWR | os.O_CLOEXEC,
            0o600,
        )
        fcntl.flock(self._lock, fcntl.LOCK_EX)
        self._read = self._holds()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        os.close(self._lock)

    def _holds(self) -> str:
        return self.path.read_text() if self.path.exists() else ""

    def writes(self, pid: int, goes: Callable[[], bool]) -> None:
        """Writes its key once a process waits for the lock, and lets go of the lock.

        Args:
          pid: The process that is to wait. It may be this one.
          goes: Whether what is to wait goes on still.
        """
        mine = 1 if pid == os.getpid() else 0
        until = time.monotonic() + PATIENCE
        while _opened(pid, self.path.with_name(".settings.toml.lock")) == mine:
            assert goes(), "it ended without waiting for the lock"
            assert self._holds() == self._read, "it wrote without the lock"
            assert time.monotonic() < until, "it never came to the lock"
            time.sleep(0.005)
        aside = self.path.with_name("another")
        aside.write_text(f"details = true\n{self._read}")
        aside.replace(self.path)
        fcntl.flock(self._lock, fcntl.LOCK_UN)
