"""The coganchor controller, as the processes of the daemon side reach it.

A placeholder for the client the controller unit writes: the names and shapes its callers code
against, each raising :class:`NotImplementedError`. Every method takes the parameters of the
controller method it is named for and answers that method's result as it arrives, base64 left
as base64; a failure is an :class:`hmz.rpc.errors.RpcError` whose `data.errno`, where the
target's filesystem or process table refused, is the OS `errno`.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

__all__ = ["Controller", "Notified", "connect"]

#: What hears the notifications of one subscription: the method, then its parameters. Called
#: once more with `session.closed` and `{"error": <the failure>}` where the session to the
#: controller ends before the subscription does.
type Notified = Callable[[str, dict[str, Any]], None]


class Controller:
    """One session to the controller of this machine."""

    def close(self) -> None:
        """Ends the session."""
        raise NotImplementedError

    def targets_check(self, target: str) -> dict[str, Any]:
        """`targets.check`."""
        raise NotImplementedError

    def anchors_open(
        self,
        target: str,
        exports: Sequence[Mapping[str, str]],
        token: str | None = None,
    ) -> dict[str, Any]:
        """`anchors.open`."""
        raise NotImplementedError

    def anchors_close(self, anchor: str) -> dict[str, Any]:
        """`anchors.close`."""
        raise NotImplementedError

    def fs_stat(self, anchor: str, path: str) -> dict[str, Any]:
        """`fs.stat`."""
        raise NotImplementedError

    def fs_listdir(self, anchor: str, path: str) -> dict[str, Any]:
        """`fs.listdir`."""
        raise NotImplementedError

    def fs_read(
        self, anchor: str, path: str, offset: int, length: int
    ) -> dict[str, Any]:
        """`fs.read`: `{data, eof}`."""
        raise NotImplementedError

    def fs_write(
        self, anchor: str, path: str, offset: int, data: str
    ) -> dict[str, Any]:
        """`fs.write`: `{size}`."""
        raise NotImplementedError

    def fs_mkdir(
        self, anchor: str, path: str, *, parents: bool = False
    ) -> dict[str, Any]:
        """`fs.mkdir`."""
        raise NotImplementedError

    def fs_unlink(self, anchor: str, path: str) -> dict[str, Any]:
        """`fs.unlink`."""
        raise NotImplementedError

    def fs_rename(self, anchor: str, path: str, to: str) -> dict[str, Any]:
        """`fs.rename`."""
        raise NotImplementedError

    def fs_chmod(self, anchor: str, path: str, mode: int) -> dict[str, Any]:
        """`fs.chmod`."""
        raise NotImplementedError

    def exec_start(
        self,
        anchor: str,
        argv: Sequence[str],
        *,
        cwd: str,
        env: Mapping[str, str],
        tty: bool = False,
        winsize: Sequence[int] | None = None,
        notified: Notified,
    ) -> dict[str, Any]:
        """`exec.start`: `{exec, sub}`; `exec.output` and `exec.exited` reach `notified`."""
        raise NotImplementedError

    def exec_stdin(self, exec_: str, data: str, *, eof: bool = False) -> dict[str, Any]:
        """`exec.stdin`."""
        raise NotImplementedError

    def exec_signal(self, exec_: str, sig: int) -> dict[str, Any]:
        """`exec.signal`."""
        raise NotImplementedError

    def exec_resize(self, exec_: str, rows: int, cols: int) -> dict[str, Any]:
        """`exec.resize`."""
        raise NotImplementedError

    def exec_hold(self, exec_: str, *, held: bool) -> dict[str, Any]:
        """`exec.hold`."""
        raise NotImplementedError


def connect(kind: str) -> Controller:
    """Opens a session to the controller of this machine, starting it where none runs.

    Args:
      kind: What this process is to the controller: `daemon`, `worker` or `cli`.
    """
    raise NotImplementedError
