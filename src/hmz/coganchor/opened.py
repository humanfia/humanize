"""An anchor the controller holds open on a target, as Python reaches it.

What a caller that works on a target *itself* -- reads a file there, lists a directory, runs a
command -- is handed: never a channel of its own to the target, but an anchor the controller
(:mod:`hmz.coganchor.controller`) opened, asked through the controller's `fs.*` and `exec.*`
methods. A failure the target reported carries its `errno` and is raised as
:class:`TargetError`, an :class:`OSError` that says the target answered; the session to the
controller ending is a :class:`ConnectionError`.
"""

from __future__ import annotations

import base64
import contextlib
import errno
import posixpath
import secrets
from typing import TYPE_CHECKING, Any, Self, cast

from hmz.rpc.errors import Code, RpcError

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Mapping, Sequence

    from hmz.coganchor.anchor import AnchorConfig
    from hmz.coganchor.controller import Controller

__all__ = ["CHUNK", "Opened", "Running", "TargetError"]

#: The most one `fs.read` or `fs.write` carries.
CHUNK = 1 << 20

#: What the processes reaching the controller through here are to it.
_KIND = "worker"

#: How many links a write follows to the file it lands in, as a kernel gives up on a loop.
_HOPS = 40

#: What the controller answers where the target, or the session to it, is gone: the road
#: rather than what was asked of it.
_GONE = frozenset({Code.UPSTREAM, Code.UNAVAILABLE})

#: What hears a command's output: the stream (1 or 2), then the bytes.
type Wrote = Callable[[int, bytes], None]

#: What hears how it ended: `exec.exited`'s parameters, or why it never will.
type Ended = Callable[[dict[str, Any] | None, OSError | None], None]


class TargetError(OSError):
    """An :class:`OSError` the target answered with, its `errno` verbatim.

    Its own kind, because the target answering is the connection working: whoever reads one
    knows the failure is about what was asked rather than about the road to it.
    """


def _raised(error: RpcError) -> OSError:
    """What a failed controller call is raised as.

    One carrying an `errno` is the target's own answer. One saying the target or the session is
    gone is the road, and not the path. Anything else -- a call that took too long, one the
    controller would not take -- is about what was asked, over a road that works, and is the
    target's answer too, as an I/O error.
    """
    data: dict[str, Any] = error.data if isinstance(error.data, dict) else {}
    held = data.get("errno")
    if isinstance(held, int) and not isinstance(held, bool) and held > 0:
        return TargetError(held, error.message, data.get("path"))
    if error.code in _GONE:
        return ConnectionError(error.message)
    return TargetError(errno.EIO, error.message)


@contextlib.contextmanager
def _translated() -> Generator[None]:
    """Raises a failed controller call as the OS error it stands for."""
    try:
        yield
    except RpcError as error:
        raise _raised(error) from error


class Running:
    """One command started on an anchor, which may be typed to, signalled and resized.

    A command that never started has no `exec`, and doing anything to it does nothing: how it
    failed has been handed to whoever hears it end.
    """

    __slots__ = ("_controller", "exec")

    def __init__(self, controller: Controller, exec_: str | None) -> None:
        self._controller = controller
        self.exec = exec_

    def send_stdin(self, data: bytes) -> None:
        """Types to it."""
        if self.exec is not None:
            with _translated():
                self._controller.exec_stdin(self.exec, base64.b64encode(data).decode())

    def close_stdin(self) -> None:
        """Ends its input."""
        if self.exec is not None:
            with _translated():
                self._controller.exec_stdin(self.exec, "", eof=True)

    def signal(self, sig: int) -> None:
        """Signals its process group."""
        if self.exec is not None:
            with _translated():
                self._controller.exec_signal(self.exec, int(sig))

    def resize(self, rows: int, cols: int) -> None:
        """Sets the window of the terminal it runs on."""
        if self.exec is not None:
            with _translated():
                self._controller.exec_resize(self.exec, rows, cols)

    def hold(self, *, held: bool) -> None:
        """Stops reading what it writes, or reads it again."""
        if self.exec is not None:
            with _translated():
                self._controller.exec_hold(self.exec, held=held)


class Opened:
    """An anchor open on a target, and the session to the controller that holds it."""

    def __init__(self, controller: Controller, target: str, anchor: str) -> None:
        """Holds an anchor already opened.

        Args:
          controller: The session it was opened on, which closing this closes.
          target: The target it is open on, as a setting spells it.
          anchor: What the controller calls it.
        """
        self._controller: Controller | None = controller
        self.target = target
        self.anchor = anchor

    @classmethod
    def open(
        cls,
        target: str,
        exports: Sequence[tuple[str, str]],
        token: str | None = None,
    ) -> Self:
        """Opens an anchor on a target, through the controller of this machine.

        Args:
          target: The target, as a setting spells it.
          exports: What it exports, as `(virtual, real)` pairs.
          token: The secret the target asks for, or None.

        Raises:
          TargetError: If the target refused what it was to export.
          ConnectionError: If the target, or the controller, cannot be reached.
          OSError: Likewise.
        """
        from hmz.coganchor import controller

        held = controller.connect(_KIND)
        try:
            with _translated():
                said = held.anchors_open(
                    target,
                    [{"virtual": virtual, "real": real} for virtual, real in exports],
                    token,
                )
        except BaseException:
            held.close()
            raise
        return cls(held, target, str(said["anchor"]))

    @classmethod
    def at(cls, config: AnchorConfig) -> tuple[Self, str]:
        """Opens an anchor on where a session's work lands, exporting its workspace.

        Returns:
          The anchor, and the workspace's absolute path, which is what the target names it.

        Raises:
          ValueError: If the target cannot be read.
          OSError: If it cannot be reached.
        """
        target, workspace, real = config.exported()
        return cls.open(target.describe(), [(workspace, real)], config.token), workspace

    def close(self) -> None:
        """Closes the anchor and the session. Doing it twice does it once."""
        held, self._controller = self._controller, None
        if held is None:
            return
        try:
            with contextlib.suppress(RpcError, OSError):
                held.anchors_close(self.anchor)
        finally:
            held.close()

    def _held(self) -> Controller:
        """The session, while the anchor is open."""
        if self._controller is None:
            raise ConnectionError(f"the anchor {self.anchor} was closed")
        return self._controller

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_why: object) -> None:
        self.close()

    def check(self) -> dict[str, Any]:
        """What the target says of itself: `hostname`, `platform`, `pid`, `exports`, `fence`.

        Raises:
          ConnectionError: If it cannot be reached.
        """
        with _translated():
            return self._held().targets_check(self.target)

    # --- files

    def stat(self, path: str) -> dict[str, Any]:
        """What is at a path, not following a link there.

        Raises:
          TargetError: If nothing is, or it may not be looked at.
        """
        with _translated():
            return self._held().fs_stat(self.anchor, path)

    def listdir(self, path: str) -> list[dict[str, Any]]:
        """What a directory holds, one entry apiece.

        Raises:
          TargetError: If it is not there, or not a directory.
        """
        with _translated():
            said = self._held().fs_listdir(self.anchor, path)
        return list(cast("list[dict[str, Any]]", said.get("entries") or []))

    def read(self, path: str) -> bytes:
        """The whole of a file.

        Raises:
          TargetError: If it is not there, or cannot be read.
        """
        pieces: list[bytes] = []
        offset = 0
        while True:
            with _translated():
                said = self._held().fs_read(self.anchor, path, offset, CHUNK)
            piece = base64.b64decode(str(said.get("data") or ""))
            pieces.append(piece)
            offset += len(piece)
            if said.get("eof") or not piece:
                return b"".join(pieces)

    def write(self, path: str, data: bytes, mode: int | None = None) -> None:
        """Writes a whole file in one step, making the directories above it.

        Written beside it under a name of its own and moved over it, so that nothing reads
        half of it, and kept at the permissions it had where `mode` says none. A link at the
        path is followed, as opening it would be: what is written is the file it names.

        Raises:
          TargetError: If it cannot be written.
        """
        path, had = self._landing(path)
        parent, name = posixpath.split(path)
        if parent:
            self.mkdir(parent, parents=True)
        if mode is None and had is not None and had.get("kind") == "file":
            held = had.get("mode")
            mode = int(held) & 0o7777 if isinstance(held, int) else None
        aside = posixpath.join(parent, f".{name}.hmz-{secrets.token_hex(4)}")
        try:
            offset = 0
            while True:
                piece = data[offset : offset + CHUNK]
                with _translated():
                    self._held().fs_write(
                        self.anchor, aside, offset, base64.b64encode(piece).decode()
                    )
                offset += len(piece)
                if offset >= len(data):
                    break
            if mode is not None:
                with _translated():
                    self._held().fs_chmod(self.anchor, aside, mode)
            with _translated():
                self._held().fs_rename(self.anchor, aside, path)
        except BaseException:
            with contextlib.suppress(RpcError, OSError):
                self.unlink(aside)
            raise

    def _landing(self, path: str) -> tuple[str, dict[str, Any] | None]:
        """Where a write to a path lands, following the links on the way, and what is there.

        Raises:
          TargetError: If it cannot be looked at, or the links go round.
        """
        for _ in range(_HOPS):
            try:
                had = self.stat(path)
            except TargetError as error:
                if error.errno in (errno.ENOENT, errno.ENOTDIR):
                    return path, None
                raise
            if had.get("kind") != "link":
                return path, had
            aimed = str(had.get("target") or "")
            path = posixpath.normpath(posixpath.join(posixpath.dirname(path), aimed))
        raise TargetError(errno.ELOOP, "Too many levels of symbolic links", path)

    def mkdir(self, path: str, *, parents: bool = True) -> None:
        """Makes a directory, and those above it where `parents`.

        Raises:
          TargetError: If it cannot be made.
        """
        with _translated():
            self._held().fs_mkdir(self.anchor, path, parents=parents)

    def unlink(self, path: str) -> None:
        """Takes a file or a link away.

        Raises:
          TargetError: If it cannot be.
        """
        with _translated():
            self._held().fs_unlink(self.anchor, path)

    def rename(self, path: str, to: str) -> None:
        """Moves a path to another, replacing what was there.

        Raises:
          TargetError: If it cannot be.
        """
        with _translated():
            self._held().fs_rename(self.anchor, path, to)

    # --- commands

    def start(
        self,
        argv: Sequence[str],
        cwd: str,
        env: Mapping[str, str],
        wrote: Wrote,
        ended: Ended,
        *,
        tty: bool = False,
        winsize: tuple[int, int] | None = None,
    ) -> Running:
        """Starts a command, heard back on the controller session's reader.

        Args:
          argv: What to run.
          cwd: Where, as the target names it.
          env: What it runs with on top of the target's own environment.
          wrote: Hears what it writes, in the order it wrote it.
          ended: Hears how it ended, once and after everything it wrote: `exec.exited`'s
            parameters, or a :class:`TargetError` for a command that could not be started,
            or a :class:`ConnectionError` for a session that ended first.
          tty: Whether it runs on a terminal of its own.
          winsize: That terminal's window, as `(rows, cols)`.

        Returns:
          The command, to type to and signal.

        Raises:
          ConnectionError: If the controller cannot be asked.
        """
        controller = self._held()
        over = [False]

        def notified(method: str, params: dict[str, Any]) -> None:
            if over[0]:
                return
            if method == "exec.output":
                wrote(
                    int(params.get("stream") or 1),
                    base64.b64decode(str(params.get("data") or "")),
                )
            elif method == "exec.exited":
                over[0] = True
                ended(params, None)
            elif method == "session.closed":
                over[0] = True
                why = params.get("error")
                ended(
                    None,
                    why
                    if isinstance(why, ConnectionError)
                    else ConnectionError(str(why or "the controller went away")),
                )

        try:
            with _translated():
                said = controller.exec_start(
                    self.anchor,
                    list(argv),
                    cwd=cwd,
                    env=dict(env),
                    tty=tty,
                    winsize=list(winsize) if winsize is not None else None,
                    notified=notified,
                )
        except TargetError as error:
            # The target said why it could not run it, which is how it ended.
            over[0] = True
            ended(None, error)
            return Running(controller, None)
        return Running(controller, str(said["exec"]))
