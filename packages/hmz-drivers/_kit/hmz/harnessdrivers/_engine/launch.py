"""A program of a turn, started by the owner of this process as `subprocess` starts one.

A driver starts no program of its harness itself: :class:`Launch` is the command and, beside it,
what the owner starts it with (:mod:`.owned`), and is still the program's own argv
wherever it is read as a list, so that a failure names the program the turn was.

Started with :func:`popen`, held open and read and written as a `Popen`, or with :func:`run`, to
its end.
"""

from __future__ import annotations

import contextlib
import subprocess
import threading
from typing import IO, TYPE_CHECKING, Any, cast

from hmz.harnessdrivers._engine.owned import Refused, unsessioned

if TYPE_CHECKING:
    import os
    from collections.abc import Iterable, Mapping, Sequence

    from hmz.harnessdrivers._engine.owned import Process, Start

__all__ = ["Launch", "feeds", "popen", "run", "signalled"]


class Launch(list[str]):
    """A program and its arguments, with what the owner of this process starts it with.

    A list of the program's own argv, so that everything reading a command as one -- a failure
    naming what failed, a check of which CLI it is -- reads the program.

    Attributes:
      owned: What it is started with; None for a program of no session.
    """

    owned: Start | None

    def __init__(self, argv: Iterable[str] = (), *, owned: Start | None = None) -> None:
        super().__init__(argv)
        self.owned = owned

    @classmethod
    def of(cls, argv: Iterable[str]) -> Launch:
        """`argv` as a launch, keeping what it is started with where it is one already."""
        return argv if isinstance(argv, Launch) else cls(argv)

    def start(self) -> Start:
        """What it is started with, its own or that of a program of no session.

        Raises:
          Refused: Where this process has no owner, and so nobody to start it.
        """
        start = self.owned or unsessioned()
        if start is None:
            raise Refused(f"nobody started this process who would start {self[0]}")
        return start


def popen(
    argv: Sequence[str],
    *,
    stdin: int | IO[Any] | None = None,
    stdout: int | IO[Any] | None = None,
    stderr: int | IO[Any] | None = None,
    encoding: str | None = None,
    errors: str | None = None,
    bufsize: int = -1,
    env: Mapping[str, str] | None = None,
    cwd: str | os.PathLike[str] | None = None,
    start_new_session: bool = False,
) -> Process:
    """Has a launch started, as `subprocess.Popen` starts a command.

    Args:
      argv: The launch, or a plain command.
      stdin: As `Popen` takes it.
      stdout: As `Popen` takes it.
      stderr: As `Popen` takes it.
      encoding: As `Popen` takes it.
      errors: As `Popen` takes it.
      bufsize: As `Popen` takes it; 1 reads and writes a line at a time.
      env: As `Popen` takes it.
      cwd: As `Popen` takes it.
      start_new_session: As `Popen` takes it: always so.

    Returns:
      The process.

    Raises:
      OSError: Where it could not be started, as `Popen` raises it.
    """
    del start_new_session
    launch = Launch.of(argv)
    start = launch.start()
    return start.owner.starts(
        start,
        launch,
        env=env,
        cwd=cwd,
        stdin=stdin,
        stdout=stdout,
        stderr=stderr,
        encoding=encoding,
        errors=errors,
        lines=bufsize == 1,
    )


def run(
    argv: Sequence[str],
    *,
    input: str | bytes | None = None,  # noqa: A002 -- as `subprocess.run` names it
    capture_output: bool = False,
    text: bool | None = None,
    encoding: str | None = None,
    errors: str | None = None,
    env: Mapping[str, str] | None = None,
    cwd: str | os.PathLike[str] | None = None,
    timeout: float | None = None,
    stdin: int | None = None,
    check: bool = False,
) -> subprocess.CompletedProcess[Any]:
    """Has a launch run to its end, as `subprocess.run` runs a command.

    Its streams are always captured, and its input ends where `input` does.

    Returns:
      What it exited with, and what it wrote.

    Raises:
      OSError: Where it cannot be started.
      subprocess.TimeoutExpired: Past `timeout`.
      subprocess.CalledProcessError: Where `check` is set and it exits other than 0.
    """
    del capture_output, stdin
    launch = Launch.of(argv)
    start = launch.start()
    fed = input.encode(encoding or "utf-8") if isinstance(input, str) else input
    said = start.owner.runs(start, launch, input=fed, env=env, cwd=cwd, timeout=timeout)
    out, err = cast("tuple[Any, Any]", (said.stdout or b"", said.stderr or b""))
    if text or encoding or errors:
        # As `subprocess.run` reads text.
        out, err = (
            one.decode(encoding or "utf-8", errors or "strict")
            .replace("\r\n", "\n")
            .replace("\r", "\n")
            for one in (out, err)
        )
    ran = subprocess.CompletedProcess(list(launch), said.returncode, out, err)
    if check:
        ran.check_returncode()
    return ran


def signalled(proc: Process, sig: int) -> None:
    """Signals a process and everything it started; nothing where its owner has gone."""
    with contextlib.suppress(OSError):
        proc.signals(sig)


def feeds(stdin: IO[Any] | None, text: Any) -> tuple[threading.Thread, list[Exception]]:
    """Writes a turn all it is to read, then its end, on a thread of its own.

    A write waits until the turn's program took it, which one that is timed, read, or sent a
    signal meanwhile may never do; it is let go of as that program ends.

    Args:
      stdin: The turn's standard input, or None where it has none.
      text: All that is written there.

    Returns:
      The thread, and what the write could not be made for: nothing where the program merely
      reads no more, which its own exit tells of.
    """
    wrong: list[Exception] = []

    def writes() -> None:
        if stdin is None:
            return
        try:
            if text:
                stdin.write(text)
        except OSError:
            pass
        except Exception as why:  # noqa: BLE001 -- raised by whoever waits for the turn
            wrong.append(why)
        finally:
            with contextlib.suppress(OSError, ValueError):
                stdin.close()

    thread = threading.Thread(target=writes, daemon=True)
    thread.start()
    return thread, wrong
