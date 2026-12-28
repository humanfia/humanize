#!/usr/bin/env python3
"""Runs a command for so long and no longer: `limited.py SECONDS COMMAND [ARGUMENT...]`.

Its output is handed on as it comes, and its exit status is its own. One that has not ended in time
is ended with all it started, and the status is 124: before that is said which of its tests were
still running, by the notices of a Rust test binary, and on a Mac what each of its processes was at.
What it had said last comes once more after that: of the log of a task its report keeps the end.

For a Mac above all, which has no `timeout`: one test that never ends costs these seconds and not
the job, whose other tests still run.
"""

from __future__ import annotations

import collections
import concurrent.futures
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
AT_ONCE = 4
# Of one process: what comes after is of threads that all wait alike.
LOOKED_AT = 60
# What is said again, in lines and in bytes: less than the end of a log that a report keeps.
LAST_LINES, LAST_BYTES = 40, 3000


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


def is_there(pid: int) -> bool:
    """Whether a process has not ended, whoever may not have taken note of its end yet."""
    said = subprocess.run(
        ["ps", "-o", "stat=", "-p", str(pid)], check=False, capture_output=True
    )
    return said.stdout.strip()[:1] not in (b"", b"Z")


def looked_at(pid: int, until: float) -> str | None:
    """What each thread of a process is at, without the libraries it has loaded.

    Of one that has ended there is nothing to say, and of one that cannot be looked at, why. None
    where the time was over first.
    """
    if (left := until - time.monotonic()) <= 0:
        return None
    try:
        ran = subprocess.run(
            [SAMPLER, str(pid), "1"],
            check=False,
            capture_output=True,
            timeout=left,
            text=True,
            errors="replace",
        )
    except subprocess.TimeoutExpired:
        return None
    if ran.returncode or not ran.stdout.strip():
        why = ran.stderr.strip().splitlines()[-1:] or [f"status {ran.returncode}"]
        return f"{pid} could not be looked at: {why[0]}" if is_there(pid) else ""
    lines = ran.stdout.partition("\nBinary Images:")[0].rstrip().splitlines()
    if (more := len(lines) - LOOKED_AT) > 0:
        lines[LOOKED_AT:] = [f"and {more} lines more"]
    return "\n".join(line[:300] for line in lines)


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
    last = collections.deque[bytes](maxlen=LAST_LINES)

    def hands_on() -> None:
        for line in lines:
            last.append(line)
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
        late = f"{Path(command[0]).name} did not end within {seconds:g} seconds"
        says(f"::error::{late}; tests still running: {names}")
        until = time.monotonic() + LOOKS_WITHIN
        found = under(running.pid) if SAMPLER.exists() else []
        missed = 0
        pool = concurrent.futures.ThreadPoolExecutor(AT_ONCE)
        try:
            for said in pool.map(lambda one: looked_at(one, until), found):
                missed += said is None
                if said:
                    says(said)
        finally:
            pool.shutdown(wait=False, cancel_futures=True)
        if missed:
            says(f"{missed} of its processes were not looked at")
        ends()
        running.wait()
        # The rest of a line that it was in the middle of comes with its end.
        reading.join(5)
        if found:
            again = b"".join(last)[-LAST_BYTES:].decode(errors="replace")
            # Behind a bar: what is a command to GitHub at the start of a line is one only once.
            words = "\n".join(f"| {line}" for line in again.splitlines())
            had = (
                f"What it had said last:\n{words}" if words else "It had said nothing."
            )
            says(f"{late}. {had}")
        status = 124
    # What it left running may hold its output open for as long as it likes.
    reading.join(5)
    return status if status >= 0 else 128 - status


if __name__ == "__main__":
    sys.exit(main())
