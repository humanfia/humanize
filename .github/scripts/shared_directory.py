#!/usr/bin/env python3
"""Says who makes a directory: `shared_directory.py LOG DIRECTORY`, until it is ended.

For `/tmp/hmz-<uid>`, beside a task: the machine directory of every Humanize here that has neither a
runtime directory nor a temporary one of its own. While it is there Landlock refuses each fence that
writes `/tmp`, so a test that makes it fails others by chance, and none of its own.

Each time it comes to be there, `LOG` is told of every program of Humanize that runs then, those at
work in it first: its number and its parent's, where it is, its HOME, and whether the directories it
was given are still there.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

PROGRAMS = ("coganchor", "hmz-daemon", "hmz-connector", "bwrap")
TOLD = ("HOME", "XDG_RUNTIME_DIR", "TMPDIR")


def is_there(path: str) -> str:
    """A path, and whether nothing is there."""
    return path if os.path.lexists(path) else f"{path} (gone)"


def programs(shared: str) -> list[tuple[bool, str]]:
    """Each program of Humanize that runs, and whether it is at work in the shared directory."""
    rows = subprocess.run(
        ["ps", "-A", "-ww", "-o", "pid=", "-o", "ppid=", "-o", "args="],
        check=True,
        capture_output=True,
        text=True,
        errors="replace",
    ).stdout.splitlines()
    found: list[tuple[bool, str]] = []
    for row in rows:
        pid, parent, line = [*row.split(None, 2), "", ""][:3]
        if not any(name in line for name in PROGRAMS) or pid == str(os.getpid()):
            continue
        said, held = [f"pid {pid} of {parent}"], f"{shared}/" in line
        at = Path("/proc") / pid
        try:
            said.append(f"in {(at / 'cwd').readlink()}")
            given = (at / "environ").read_bytes().decode(errors="replace").split("\0")
            told = dict(one.partition("=")[::2] for one in given)
            said += [
                f"{name}={is_there(told[name]) if name in told else 'unset'}"
                for name in TOLD
            ]
            held |= any(
                str(one.readlink()).startswith(f"{shared}/")
                for one in (at / "fd").iterdir()
            )
        except OSError:
            # Ended meanwhile, or of a system that has no such files.
            pass
        found.append((held, f"{', '.join(said)}: {line[:600]}"))
    return sorted(found, reverse=True)


def main() -> int:
    """Looks for as long as it runs."""
    log, shared = Path(sys.argv[1]), sys.argv[2]
    there = os.path.lexists(shared)
    while True:
        now = os.path.lexists(shared)
        if now and not there:
            when = time.strftime("%H:%M:%S", time.gmtime())
            lines = [
                f"{'at work in it' if held else 'beside it'}: {said}"
                for held, said in programs(shared)
            ]
            with log.open("a", encoding="utf-8") as told:
                told.write("\n  ".join([f"{when} {shared} was made", *lines]) + "\n")
        there = now
        time.sleep(0.02)


if __name__ == "__main__":
    sys.exit(main())
