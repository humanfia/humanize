#!/usr/bin/env python3
"""Runs the tests of cargo packages as `cargo test` does, several of their executables at once.

    side_by_side.py [--jobs N] [--limit SECONDS] [--within SECONDS] [--first NAME]...
                    [--without NAME]... [--apart DIRECTORY] PACKAGE...

`cargo test` runs one executable after another, however little each asks of the machine. Here each
is run where cargo runs it, and what it says is printed once it has ended, whole and by itself.
One that has not ended within the limit is ended with all it started, and has failed: a job whose
time is over tells the shell of its step alone, and nobody would say which of them hung.
`--within` is for all of it, the build too: whoever ends this one after so long is given less, for
one that begins late and hangs. What then still runs is ended and has failed, and so has what never
ran; both are named.
Those named `--first` are started first, in that order: the longest, for none to be left over at
the end. Those named `--without` are not run, for whoever asks for that runs them elsewhere, and are
said at the end. With `--apart` each has in that directory a home, a runtime directory and a
temporary one of its own: what there is one of on a machine is then one of each. A name is
`PACKAGE/TARGET`, as `hmz-daemon/golden`; the library of a package is `PACKAGE/lib`, and the
documentation tests of all of them are `doc`.

Exit status: 0 where every one of them passed, 1 where any did not, 2 where a name is of none.
Every one is run, whatever became of another.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import contextlib
import itertools
import json
import math
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import IO

from limited import under


@dataclass(frozen=True)
class Suite:
    """What is run as one: an executable, or the documentation tests of the packages."""

    name: str
    command: tuple[str, ...]
    at: Path
    package: str = ""


@dataclass(frozen=True)
class Ended:
    """How one ended: its status, 124 where it was out of time, and how long it took.

    One that never ran, as there was no time left, has no status.
    """

    suite: Suite
    status: int | None
    seconds: float


def built(packages: list[str]) -> list[Suite]:
    """Builds the tests of packages, and says which executables they came to, in cargo's order."""
    command = ["cargo", "test", "--locked", "--no-run"]
    command += ["--message-format=json-render-diagnostics"]
    command += [word for one in packages for word in ("-p", one)]
    made = subprocess.run(command, check=False, stdout=subprocess.PIPE)
    if made.returncode:
        sys.exit(made.returncode)
    found = []
    for line in made.stdout.splitlines():
        said = json.loads(line)
        if said["reason"] != "compiler-artifact":
            continue
        target, at = said["target"], Path(said["manifest_path"]).parent
        package = at.name
        if said["executable"] and said["profile"]["test"]:
            name = "lib" if "lib" in target["kind"] else target["name"]
            if "bin" in target["kind"]:
                name = f"bin-{name}"
            # `path+file:///where#name@version`, or without the name where the directory has it.
            named = said["package_id"].partition("#")[2].rpartition("@")[0] or package
            made = (said["executable"],)
            found.append(Suite(f"{package}/{name}", made, at, named))
    # Of all at once: for one alone, cargo builds what they share with other features, again.
    command = [word if word != "--no-run" else "--doc" for word in command]
    command.remove("--message-format=json-render-diagnostics")
    return [*found, Suite("doc", tuple(command), Path.cwd())]


class Running:
    """Suites as they are run, and what each has said, for whoever ends this one to be told."""

    def __init__(
        self,
        limit: float,
        apart: Path | None = None,
        within: float = math.inf,
        began: float = 0,
    ) -> None:
        self.limit = limit
        self.within = within
        self.over_at = began + within
        self.apart = apart
        self.numbers = itertools.count()
        self.going: dict[int, tuple[Suite, IO[bytes]]] = {}
        # Held by whoever has one begin, or tells of one that ended.
        self.changing = threading.Lock()
        self.is_over = False

    def runs(self, suite: Suite) -> Ended:
        """Runs one to its end, and prints what it said."""
        if time.monotonic() >= self.over_at:
            return Ended(suite, None, 0)
        env = dict(os.environ)
        # As cargo has them for an executable. Told them itself, it builds what has a build script
        # that reads them again, and all that is built on it.
        if suite.command[0] != "cargo":
            env |= {
                "CARGO_MANIFEST_DIR": str(suite.at),
                "CARGO_PKG_NAME": suite.package,
            }
        if self.apart:
            # Short: a socket's path has a length it may not pass.
            number = next(self.numbers)
            for name, kind in (
                ("HOME", "h"),
                ("XDG_RUNTIME_DIR", "r"),
                ("TMPDIR", "t"),
            ):
                own = self.apart / f"{kind}{number}"
                own.mkdir(mode=0o700)
                env[name] = str(own)
        with tempfile.TemporaryFile() as out:
            with self.changing:
                prints(f"Running {suite.name}")
                began = time.monotonic()
                one = subprocess.Popen(
                    suite.command,
                    cwd=suite.at,
                    env=env,
                    stdin=subprocess.DEVNULL,
                    stdout=out,
                    stderr=subprocess.STDOUT,
                    process_group=0,
                )
                self.going[one.pid] = suite, out
            left = self.over_at - began
            try:
                status = one.wait(min(self.limit, max(left, 0)))
                how = "" if status == 0 else f", and ended with {status}"
                head = f"     Ran {suite.name} in {time.monotonic() - began:.1f} s{how}"
            except subprocess.TimeoutExpired:
                kills(one.pid)
                one.wait()
                status = 124
                head = f"::error::{suite.name} "
                if left < self.limit:
                    head += f"was still running when the {self.within:g} seconds for all were over"
                else:
                    head += f"did not end within {self.limit:g} seconds"
            ended = Ended(suite, status, time.monotonic() - began)
            with self.changing:
                del self.going[one.pid]
                prints(head, out)
        return ended

    def ends(self, number: int, _: object) -> None:
        """Ends what is still running, and says which that is and what it had said."""
        if self.is_over:
            return
        self.is_over = True
        # And never let go of: none begins any more, nor takes what it said away as it ends.
        self.changing.acquire()
        for pid, (suite, out) in list(self.going.items()):
            kills(pid)
            prints(f"::error::{suite.name} was still running", out)
        os._exit(128 + number)


def kills(pid: int) -> None:
    """Ends a process and all it started, those too that are in a group of their own."""
    for one in under(pid):
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.kill(one, signal.SIGKILL)


def prints(line: str, said: IO[bytes] | None = None) -> None:
    """Prints a line, and after it the whole of a file."""
    out = sys.stdout.buffer
    out.write(line.encode() + b"\n")
    if said:
        said.seek(0)
        out.write(said.read())
    out.flush()


def main() -> int:
    """Runs what the arguments say, and gives the status to end with."""
    started = time.monotonic()
    asked = argparse.ArgumentParser(description=__doc__)
    asked.add_argument("--jobs", type=int, default=4)
    asked.add_argument("--limit", type=float, default=900)
    asked.add_argument("--within", type=float, default=math.inf)
    asked.add_argument("--first", action="append", default=[])
    asked.add_argument("--without", action="append", default=[])
    asked.add_argument("--apart", type=Path)
    asked.add_argument("packages", nargs="+")
    asked = asked.parse_args()
    suites = built(asked.packages)
    names = {one.name for one in suites}
    named = asked.first + asked.without
    if unknown := [one for one in named if one not in names]:
        prints(
            f"there is no {', '.join(unknown)}; there are {', '.join(sorted(names))}"
        )
        return 2
    suites = [one for one in suites if one.name not in asked.without]
    first = {name: at for at, name in enumerate(asked.first)}
    suites.sort(key=lambda one: first.get(one.name, len(first)))
    running = Running(asked.limit, asked.apart, asked.within, started)
    for one in (signal.SIGTERM, signal.SIGINT):
        signal.signal(one, running.ends)
    began = time.monotonic()
    with concurrent.futures.ThreadPoolExecutor(asked.jobs) as pool:
        runs = [pool.submit(running.runs, one) for one in suites]
        # A signal that comes just before this thread waits does not wake it, and nothing else
        # runs what is to be done about one: it never waits for long.
        while concurrent.futures.wait(runs, timeout=1).not_done:
            pass
        ended = [one.result() for one in runs]
    for one in (signal.SIGTERM, signal.SIGINT):
        signal.signal(one, signal.SIG_DFL)
    took = time.monotonic() - began
    late = [one.suite.name for one in ended if one.status is None]
    ended = [one for one in ended if one.status is not None]
    prints(f"\n{len(ended)} ran in {took:.1f} s, the longest first:")
    for one in sorted(ended, key=lambda one: -one.seconds)[:15]:
        prints(f"  {one.seconds:6.1f} s  {one.suite.name}")
    for one in asked.without:
        prints(f"  not run here: {one}")
    failed = [one for one in ended if one.status]
    for one in failed:
        prints(f"::error::{one.suite.name} failed, with {one.status}")
    for one in late:
        prints(f"::error::{one} never ran: there was no time left")
    return 1 if failed or late else 0


if __name__ == "__main__":
    sys.exit(main())
