#!/usr/bin/env python3
"""Runs a command for so long and no longer: `limited.py SECONDS COMMAND [ARGUMENT...]`.

Its output is handed on as it comes, and its exit status is its own. One that has not ended in time
is ended with all it started, and the status is 124: before that is said which of its tests were
still running, by the notices of a Rust test binary, and on a Mac what each of its processes was at.

For a Mac above all, which has no `timeout`: one test that never ends costs these seconds and not
the job, whose other tests still run.
"""

from __future__ import annotations

import contextlib
import os
import re
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

NOTICE = re.compile(rb"^test (?P<name>\S+)(?P<slow> has been running for over )?.*$")
COLOR = re.compile(rb"\x1b\[[0-9;]*m")
SAMPLER = Path("/usr/bin/sample")
# For all of them, however many there are: whoever runs this one has a limit too.
LOOKS_WITHIN = 45


def under(pid: int) -> list[int]:
    """A process, those of its group, and all that any of these started."""
    said = subprocess.run(
        ["ps", "-A", "-o", "pid=", "-o", "ppid=", "-o", "pgid="],
        check=True,
        capture_output=True,
    )
    rows = [tuple(map(int, line.split())) for line in said.stdout.splitlines()]
    found = {pid} | {one for one, _, group in rows if group == pid}
    while more := {one for one, above, _ in rows if above in found} - found:
        found |= more
    return sorted(found)


def main() -> int:
    """Runs what the arguments say, and gives the status to end with."""
    seconds, command = float(sys.argv[1]), sys.argv[2:]
    out = sys.stdout.buffer
    running = subprocess.Popen(
        command,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        # A group to be ended by, and no session: the leader of one with no terminal is given on a
        # Mac the first it opens, and ended with it.
        process_group=0,
    )
    lines, slow = running.stdout or (), set[bytes]()

    def hands_on() -> None:
        for line in lines:
            out.write(line)
            out.flush()
            if told := NOTICE.match(COLOR.sub(b"", line)):
                (slow.add if told["slow"] else slow.discard)(told["name"])

    def says(text: str) -> None:
        out.write(f"{text}\n".encode())
        out.flush()

    def ends(*_: object) -> None:
        for one in under(running.pid):
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.kill(one, signal.SIGKILL)

    def told_to_end(*_: object) -> None:
        ends()
        sys.exit(128 + signal.SIGTERM)

    signal.signal(signal.SIGTERM, told_to_end)
    reading = threading.Thread(target=hands_on, daemon=True)
    reading.start()
    try:
        status = running.wait(seconds)
    except subprocess.TimeoutExpired:
        names = b", ".join(sorted(slow)).decode() or "none that was told of"
        says(
            f"::error::{Path(command[0]).name} did not end within {seconds:g} seconds;"
            f" tests still running: {names}"
        )
        until = time.monotonic() + LOOKS_WITHIN
        found = under(running.pid) if SAMPLER.exists() else []
        for at, one in enumerate(found):
            if (left := until - time.monotonic()) <= 0:
                says(f"{len(found) - at} of its processes were not looked at")
                break
            try:
                subprocess.run([SAMPLER, str(one), "1"], check=False, timeout=left)
            except subprocess.TimeoutExpired:
                says(f"{one} could not be looked at")
        ends()
        running.wait()
        status = 124
    # What it left running may hold its output open for as long as it likes.
    reading.join(5)
    return status if status >= 0 else 128 - status


if __name__ == "__main__":
    sys.exit(main())
