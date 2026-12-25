"""Running a coding agent whose credentials are somewhere other than where it looks.

Every one of these CLIs keeps its account in one place under a home directory of its own,
found by a path it decides for itself. Moving that home moves the sessions, the settings and
the skills with it; asking the CLI nicely is not a thing any of them offers. So the paths are
answered rather than moved: the agent is run as a turn of the coganchor controller with a
credential map, under a seccomp-filtered ptrace supervisor -- the same technique the anchor
runs a whole session under -- and the handful of syscalls that name one of its credential
files are handed a path inside the provider's directory instead.

Only those paths. Everything else the agent does runs at native speed, untouched but for the
few calls its supervisor could not follow, which fail; and the agent is told none of it: what
it reads back is a credentials file at the name it wrote, and what it writes when a token is
refreshed lands where it read from.

Two supervisors cannot be nested -- a process has one tracer -- so a turn that is also
anchored is not wrapped in this: the anchor is told the same swaps and its own supervisor
makes them. This is the case where the agent runs on this machine, which is most of them.

The same supervisor keeps a CLI's sessions where Humanize keeps them, which is the other half of
what a turn is pointed elsewhere for: the transcripts and the indexes of them, answered with a
directory of the run's own, while the settings, the skills and the credentials stay the CLI's.
Those are *kept* rather than swapped, and differ in one thing: a read of one is never answered
with a copy.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import TYPE_CHECKING

# The one rule both halves of a supervised turn answer a path by, which is `coganchor`'s too.
from hmz.coganchor.policy import answered

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

    from hmz.coganchor.launch import Launch

__all__ = ["Swaps", "command", "supervises"]


def _table(pairs: Iterable[tuple[str, str]]) -> tuple[tuple[str, str], ...]:
    """`(what the agent names, what it gets)` pairs, tidied, longest first."""
    held = tuple(
        (os.path.normpath(one), os.path.normpath(other))
        for one, other in pairs
        if one and other
    )
    return tuple(sorted(held, key=lambda pair: -len(pair[0])))


@dataclass(frozen=True, slots=True)
class Swaps:
    """Which paths a traced process is given instead of the ones it named.

    A prefix apiece: a credential kept in a directory -- kimi keeps one file per endpoint it
    has signed into -- is a directory that moves whole, and one kept in a file is that file.
    Longest first, so a path under two of them takes the one that says most about it.

    Two tables. `pairs` are credentials, whose reads may be answered with a copy held in
    memory; `kept` are sessions, whose every call is answered with the file itself.
    """

    pairs: tuple[tuple[str, str], ...] = ()
    kept: tuple[tuple[str, str], ...] = ()

    @classmethod
    def of(
        cls,
        pairs: Iterable[tuple[str, str]],
        kept: Iterable[tuple[str, str]] = (),
    ) -> Swaps:
        """Builds a table from `(what the agent names, what it gets)` pairs.

        Args:
          pairs: The credentials.
          kept: The sessions.

        Returns:
          The table.
        """
        return cls(_table(pairs), _table(kept))

    def __bool__(self) -> bool:
        """Whether anything is pointed anywhere else at all."""
        return bool(self.pairs or self.kept)

    def swap(self, path: str) -> str | None:
        """What one path is answered with.

        Args:
          path: The absolute, normalised path the process named.

        Returns:
          The path to give it instead, or None for a path that is its own -- which is nearly
          all of them.
        """
        found = self.answer(path)
        return found[0] if found is not None else None

    def answer(self, path: str) -> tuple[str, bool] | None:
        """What one path is answered with, and whether it is a session's.

        Longest entry first across both tables, as :func:`answered` reads each.

        Args:
          path: The absolute, normalised path the process named.

        Returns:
          The path to give it instead and whether it is kept -- a session's, whose reads are
          never answered with a copy -- or None for a path that is its own.
        """
        best: tuple[int, str, bool] | None = None
        for held, kept in ((self.pairs, False), (self.kept, True)):
            for named, instead in held:
                if best is not None and len(named) <= best[0]:
                    break
                found = answered(named, instead, path)
                if found is not None:
                    best = (len(named), found, kept)
                    break
        return (best[1], best[2]) if best is not None else None


def supervises() -> bool:
    """Whether a turn can be supervised on this machine at all.

    Linux, with a `coganchor` for this machine, and a kernel that will hand it a tracee, which
    only starting one answers: a container without `CAP_SYS_PTRACE`, or a Yama that forbids
    tracing outright, supervises nothing. Asked by supervising a program that does nothing,
    and a yes kept for the life of the process; a no for a minute and then asked again, since a
    supervisor that could not start once under a machine's load is not a machine that cannot
    trace -- and a turn, a tally and a trace each asking where sessions are would otherwise
    start one apiece.

    Returns:
      Whether it can.
    """
    import time

    if _SUPERVISES:
        said, when = _SUPERVISES[-1]
        if said or time.monotonic() - when < _AGAIN:
            return said
    import shutil
    import subprocess
    import sys

    from hmz.coganchor import binary
    from hmz.coganchor.launch import run

    nothing = shutil.which("true")
    if (
        not sys.platform.startswith("linux")
        or nothing is None
        or binary.found() is None
    ):
        _SUPERVISES.append((False, float("inf")))
        return False
    try:
        done = run(
            command(
                [],
                [nothing],
                [("/nonexistent/hmz-probe", "/nonexistent/hmz-probed")],
            ),
            capture_output=True,
            # Somewhere that is there whatever this process is standing in, since a program
            # started in a directory that has gone away fails before it is supervised.
            cwd="/",
            timeout=60,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        done = None
    answer = done is not None and done.returncode == 0
    _SUPERVISES.append((answer, time.monotonic()))
    return answer


#: What :func:`supervises` last answered in this process, and when: a machine that cannot
#: supervise at all is answered once and for good, which the moment `inf` says.
_SUPERVISES: list[tuple[bool, float]] = []

#: How long a no is taken as the answer before the kernel is asked again.
_AGAIN = 60.0


def command(
    swaps: Iterable[tuple[str, str]],
    argv: Sequence[str] | list[str],
    kept: Iterable[tuple[str, str]] = (),
) -> Launch:
    """Says what runs `argv` with those paths pointed elsewhere.

    A method of its own rather than the loop it starts, for the reason
    :meth:`hmz.coganchor.AnchorConfig.command` is one: a turn is pumped from threads of
    its own, and a supervisor that forks the agent and takes the process's signal handling
    cannot be given those.

    Args:
      swaps: What to point where: the credentials.
      argv: The backend to run and its own arguments.
      kept: What to point where and never answer with a copy: the sessions.

    Returns:
      `argv`, with the paths the controller answers for it (:attr:`Launch.cred`) -- or held
      under nothing where there is nothing to point anywhere, so that a provider which is only
      variables costs no supervisor and no ptrace at all.
    """
    from hmz.coganchor.launch import Launch

    launch = Launch.of(argv)
    held = Swaps.of(swaps, kept)
    if not held:
        return launch
    return Launch(
        launch,
        cog=launch.cog,
        cred={
            "map": [[named, instead] for named, instead in held.pairs],
            "keep": [[named, instead] for named, instead in held.kept],
        },
        fence=launch.fence,
    )
