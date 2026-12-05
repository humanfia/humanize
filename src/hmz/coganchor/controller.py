"""The `coganchor controller` this machine's Humanize asks for everything coganchor does.

A stand-in with the signatures of the controller's client (:func:`shared`, :class:`Controller`
and the `Popen`-shaped :class:`Turn` it starts): what calls it is written against these, and the
client itself -- the Unix socket, the record, the session -- replaces this module. Until it
does, asking says the controller cannot be reached, as a machine without one would.
"""

from __future__ import annotations

import subprocess
from typing import TYPE_CHECKING, Any, Literal, Protocol

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path
    from typing import IO

__all__ = ["Controller", "Kind", "Turn", "acting_as", "connect", "shared"]

#: What a client is to the controller.
Kind = Literal["daemon", "worker", "cli"]


class Turn(Protocol):
    """A turn the controller runs, read and written as a `Popen` is.

    Attributes:
      stdin: What reaches the turn's standard input.
      stdout: What it writes to its standard output.
      stderr: What it writes to its standard error.
      pid: None: the process is the controller's, maybe on another machine.
      returncode: Its status once it has exited, negative for a signal; None before.
    """

    stdin: IO[Any] | None
    stdout: IO[Any] | None
    stderr: IO[Any] | None
    pid: int | None
    returncode: int | None

    def poll(self) -> int | None:
        """Its status where it has exited, and None where it has not."""
        ...

    def wait(self, timeout: float | None = None) -> int:
        """Waits for it to exit, raising `subprocess.TimeoutExpired` past `timeout`."""
        ...

    def send_signal(self, sig: int) -> None:
        """Sends it a signal."""
        ...


class Controller:
    """A session with this machine's controller."""

    def fence_able(
        self, *, policy: dict[str, Any] | None = None, sandbox: str | None = None
    ) -> dict[str, Any]:
        """`fence.able`: what this machine can fence."""
        raise _unreached("fence.able", policy, sandbox)

    def procs_run(
        self,
        argv: list[str],
        *,
        cred: dict[str, Any] | None = None,
        fence: dict[str, Any] | None = None,
        cwd: str | None = None,
        env: dict[str, str] | None = None,
        input: bytes | None = None,  # noqa: A002 -- as `subprocess.run` names it
        timeout: float | None = None,
    ) -> subprocess.CompletedProcess[bytes]:
        """`procs.run`: runs a command on this machine to its end, under a cred or a fence."""
        del cred, fence, cwd, env, input, timeout
        raise _unreached("procs.run", *argv)

    def start_turn(
        self,
        cog: dict[str, Any],
        argv: list[str],
        *,
        cred: dict[str, Any] | None = None,
        fence: dict[str, Any] | None = None,
        cwd: str | None = None,
        env: Mapping[str, str] | None = None,
        stdout: int | None = subprocess.PIPE,
        stderr: int | None = subprocess.PIPE,
        encoding: str | None = None,
        errors: str | None = None,
    ) -> Turn:
        """`turns.start`: an agent's command under a cog, shaped as `subprocess.Popen`."""
        del cog, cred, fence, cwd, env, stdout, stderr, encoding, errors
        raise _unreached("turns.start", *argv)


def connect(kind: Kind, *, name: str = "hmz", mdir: Path | None = None) -> Controller:
    """Opens a session to this machine's controller, started where none runs.

    Raises:
      OSError: If the controller could not be started or reached.
    """
    raise _unreached(kind, name, mdir)


def acting_as(kind: Kind) -> None:
    """Says what this process is to the controller, before :func:`shared` is first called."""
    del kind


def shared() -> Controller:
    """This process's session to the controller, opened as it is first needed.

    Raises:
      OSError: If the controller could not be started or reached.
    """
    return Controller()


def _unreached(*asked: object) -> ConnectionError:
    """What asking a controller nothing here can reach yet comes to."""
    return ConnectionError(f"no coganchor controller client to ask: {asked!r}")
