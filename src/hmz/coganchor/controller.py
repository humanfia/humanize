# ruff: noqa: ARG001, ARG002 -- placeholders, whose arguments are the shape of the calls
"""The `coganchor controller`, as the daemon side reaches it: a placeholder.

Every coganchor session -- a turn, an anchor, a check, a file or a command on a target -- goes
through the controller over its Unix socket (protocol/coganchor/controller.md). The client and
its lifecycle are written elsewhere; this module states the calls the rest of hmz makes so
that the code calling them is written against them, and each refuses, as a controller that
could not be reached, until it lands.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, BinaryIO

if TYPE_CHECKING:
    from collections.abc import Callable

__all__ = [
    "Anchor",
    "ControllerError",
    "Exec",
    "RemoteOSError",
    "Turn",
    "check",
    "open_anchor",
    "turns_start",
]

_PENDING = "the coganchor controller client is not here yet"


class ControllerError(ConnectionError):
    """The controller refused a call, or could not be reached."""


class RemoteOSError(OSError):
    """An anchor answered a call with the target's own OS error (`data.errno`)."""


class Exec:
    """One command an anchor runs (`exec.start`), and what may be done to it."""

    def send_stdin(self, data: bytes) -> None:
        """`exec.stdin`."""
        raise ControllerError(_PENDING)

    def close_stdin(self) -> None:
        """`exec.stdin` with `eof`."""
        raise ControllerError(_PENDING)

    def signal(self, signum: int) -> None:
        """`exec.signal`."""
        raise ControllerError(_PENDING)

    def resize(self, rows: int, cols: int) -> None:
        """`exec.resize`."""
        raise ControllerError(_PENDING)

    def hold(self, *, held: bool) -> None:
        """`exec.hold`."""
        raise ControllerError(_PENDING)


class Anchor:
    """An anchor the controller holds open on a target (`anchors.open`).

    Attributes:
      info: What the target said of itself (`targets.check`).
      closed: Whether it has gone: closed here, or lost by the controller.
    """

    info: dict[str, Any]
    closed: bool = False

    def close(self) -> None:
        """`anchors.close`."""
        raise ControllerError(_PENDING)

    def stat(self, path: str) -> dict[str, Any]:
        """`fs.stat`."""
        raise ControllerError(_PENDING)

    def listdir(self, path: str) -> dict[str, Any]:
        """`fs.listdir`."""
        raise ControllerError(_PENDING)

    def read_file(self, path: str, sink: BinaryIO) -> dict[str, Any]:
        """`fs.read`, every chunk of the file into `sink`."""
        raise ControllerError(_PENDING)

    def write_file(
        self, path: str, source: BinaryIO, mode: int | None = None
    ) -> dict[str, Any]:
        """`fs.write`, all of `source` in place of the file, made `mode` where given."""
        raise ControllerError(_PENDING)

    def mkdir(self, path: str, *, parents: bool = False) -> None:
        """`fs.mkdir`."""
        raise ControllerError(_PENDING)

    def rename(self, src: str, dst: str) -> None:
        """`fs.rename`."""
        raise ControllerError(_PENDING)

    def unlink(self, path: str) -> None:
        """`fs.unlink`."""
        raise ControllerError(_PENDING)

    def start_exec(
        self,
        argv: list[str],
        cwd: str,
        env: dict[str, str],
        on_output: Callable[[int, bytes], None],
        on_exit: Callable[[dict[str, Any] | None, OSError | None], None],
        *,
        tty: bool = False,
        winsize: tuple[int, int] | None = None,
    ) -> Exec:
        """`exec.start`, heard back through `exec.output` and `exec.exited`."""
        raise ControllerError(_PENDING)


class Turn:
    """A turn the controller runs (`turns.start`): a Popen-like handle on it."""

    def wait(self) -> int:
        """Its exit status, or 128 plus the signal that ended it, once `turns.exited`."""
        raise ControllerError(_PENDING)

    def send_signal(self, signum: int) -> None:
        """`turns.signal`."""
        raise ControllerError(_PENDING)


def check(target: str) -> dict[str, Any]:
    """`targets.check`: what a target says of itself, nothing run on it."""
    raise ControllerError(_PENDING)


def open_anchor(target: str, exports: list[str], token: str | None = None) -> Anchor:
    """`anchors.open`: an anchor on `target` exporting `exports`, each `VIRTUAL[:REAL]`."""
    raise ControllerError(_PENDING)


def turns_start(cog: dict[str, Any], argv: list[str]) -> Turn:
    """`turns.start`: a turn of `argv` under `coganchor cog` with the options `cog`."""
    raise ControllerError(_PENDING)
