"""An anchor the controller holds open on a target, as Python reaches it.

What a caller that works on a target *itself* -- reads a file there, lists a directory, runs a
command -- is handed: never a channel of its own to the target, but an anchor the controller
(:mod:`hmz.coganchor.controller`) opened, asked through the controller's `fs.*` and `exec.*`
methods. A failure the target reported carries its `errno` and is raised as
:class:`TargetError`, an :class:`OSError` that says the target answered; the session to the
controller ending is a :class:`ConnectionError`.
"""

from __future__ import annotations

import contextlib
import errno
from typing import TYPE_CHECKING, Any, Self, cast

from hmz.coganchor._internal.rpc import Code, RpcError

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Mapping, Sequence

    from hmz.coganchor.anchor import AnchorConfig
    from hmz.coganchor.controller import Controller

__all__ = ["Opened", "Running", "TargetError", "checked"]

#: What the processes reaching the controller through here are to it.
_KIND = "worker"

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


@contextlib.contextmanager
def _translated() -> Generator[None]:
    """Raises a failed controller call as what it stands for.

    One carrying an `errno` -- the controller raises it as the `OSError` it names, the
    controller's answer its cause -- is the target's own answer. One saying the target or the
    session is gone is the road, and not the path. Anything else -- a call that took too long,
    one the controller would not take -- is about what was asked, over a road that works, and
    is the target's answer too, as an I/O error.
    """
    try:
        yield
    except TargetError:
        raise
    except RpcError as error:
        if error.code in _GONE:
            raise ConnectionError(error.message) from error
        raise TargetError(errno.EIO, error.message) from error
    except OSError as error:
        if not isinstance(error.__cause__, RpcError):
            raise
        raise TargetError(error.errno, error.strerror, error.filename) from error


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
                self._controller.exec_stdin(self.exec, data)

    def close_stdin(self) -> None:
        """Ends its input."""
        if self.exec is not None:
            with _translated():
                self._controller.exec_stdin(self.exec, b"", eof=True)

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

    def __init__(
        self,
        controller: Controller,
        target: str,
        anchor: str,
        *,
        machine_id: str | None = None,
        uid: int | None = None,
    ) -> None:
        """Holds an anchor already opened.

        Args:
          controller: The session it was opened on, which closing this closes.
          target: The target it is open on, as a setting spells it.
          anchor: What the controller calls it.
          machine_id: Canonical machine instance identifier reported by `anchors.open`.
          uid: Numeric OS user ID reported by `anchors.open`.
        """
        self._controller: Controller | None = controller
        self.target = target
        self.anchor = anchor
        self.machine_id = machine_id
        self.uid = uid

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

        try:
            held = controller.connect(_KIND)
        except RpcError as error:
            # The controller would not take the session: it cannot be reached, as far as
            # anything opened through it goes -- never the controller's protocol to its caller.
            raise ConnectionError(error.message) from error
        try:
            with _translated():
                said = held.anchors_open_info(
                    target,
                    [{"virtual": virtual, "real": real} for virtual, real in exports],
                    token=token,
                )
        except BaseException:
            held.close()
            raise
        anchor = str(said["anchor"])
        machine_id = said.get("machine_id")
        uid = said.get("uid")
        return cls(
            held,
            target,
            anchor,
            machine_id=machine_id if isinstance(machine_id, str) else None,
            uid=uid if isinstance(uid, int) and not isinstance(uid, bool) else None,
        )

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
        with _translated():
            return self._held().read_file(self.anchor, path)

    def write(self, path: str, data: bytes, mode: int | None = None) -> None:
        """Writes a whole file in one step.

        The anchor lands it whole or not at all, following a link at the path to the file it
        names, making the directories above it, and keeping the permissions it had where
        `mode` says none.

        Raises:
          TargetError: If it cannot be written.
        """
        with _translated():
            self._held().write_file(self.anchor, path, data, mode=mode)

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
        from hmz.coganchor.controller import decoded

        controller = self._held()
        over = [False]

        def told(method: str, params: dict[str, Any]) -> None:
            if over[0]:
                return
            if method == "exec.output":
                with contextlib.suppress(ValueError):
                    wrote(
                        int(params.get("stream") or 1),
                        decoded(str(params.get("data") or "")),
                    )
            elif method == "exec.exited":
                over[0] = True
                ended({k: v for k, v in params.items() if k != "sub"}, None)
            elif method == "closed":
                over[0] = True
                ended(None, ConnectionError("the session to the controller ended"))

        try:
            with _translated():
                said = controller.exec_start(
                    self.anchor,
                    list(argv),
                    cwd=cwd,
                    env=dict(env),
                    tty=tty,
                    winsize=winsize,
                )
        except TargetError as error:
            # The target said why it could not run it, which is how it ended.
            over[0] = True
            ended(None, error)
            return Running(controller, None)
        controller.listen(str(said["sub"]), told)
        return Running(controller, str(said["exec"]))


def checked(config: AnchorConfig, fence: Mapping[str, Any]) -> dict[str, Any]:
    """What the target a session's work lands on says of itself, and of a fence held there.

    Its `targets.check` answer, as :meth:`Opened.check` gives it, with the session's workspace
    served for the length of the call and no anchor left open; and what `fence` -- the rules
    and whether it is `online`, which the target draws on its own paths -- withholds there
    (`readonly`, `terminals`).

    Raises:
      ValueError: If the target cannot be read.
      TargetError: If the target answered with a failure, or the controller would not take the
        session (another Humanize's, refusing this one's protocol).
      ConnectionError: If the target, or the controller, cannot be reached.
    """
    from hmz.coganchor import controller

    target, workspace, real = config.exported()
    with _translated(), contextlib.closing(controller.connect(_KIND)) as held:
        return held.targets_check(
            target.describe(),
            exports=[{"virtual": workspace, "real": real}],
            token=config.token,
            fence=dict(fence),
        )
