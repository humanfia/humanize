"""A coganchor controller in memory, and the target behind it, for the anchor's unit tests.

:class:`Far` is the target: files and directories in dictionaries, what it says of itself, and
what each command run there says. :class:`FakeController` answers the controller's methods
from it the way the controller does -- base64 for bytes, an `RpcError` carrying `data.errno` for
what the target refused -- and :func:`controlled` hands it out where
`hmz.coganchor.controller.connect` would have connected.
"""

from __future__ import annotations

import base64
import errno
import itertools
import posixpath
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from hmz.rpc.errors import Code, RpcError

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

    import pytest

    from hmz.coganchor.controller import Notified

#: What a command run there comes to: what it writes, as `(stream, bytes)`, and the parameters
#: of its `exec.exited`; an `RpcError` it could not be started with; or None to run on until
#: the test ends it.
type Said = tuple[list[tuple[int, bytes]], dict[str, Any]] | RpcError | None


def refused(number: int, path: str) -> RpcError:
    """What the controller answers for a path the target refused."""
    return RpcError(
        Code.REFUSED,
        f"{errno.errorcode[number]}: {path}",
        {"errno": number, "path": path},
    )


@dataclass
class Exec:
    """One command started there, and what was done to it since."""

    argv: list[str]
    cwd: str
    env: dict[str, str]
    tty: bool
    winsize: list[int] | None
    notified: Notified
    stdin: list[bytes] = field(default_factory=list[bytes])
    eof: bool = False
    signals: list[int] = field(default_factory=list[int])
    sizes: list[tuple[int, int]] = field(default_factory=list[tuple[int, int]])
    holds: list[bool] = field(default_factory=list[bool])

    def wrote(self, stream: int, data: bytes) -> None:
        """Has it write, as the controller would say so."""
        self.notified(
            "exec.output", {"stream": stream, "data": base64.b64encode(data).decode()}
        )

    def exited(self, **said: Any) -> None:
        """Has it end, as the controller would say so."""
        self.notified("exec.exited", said)


@dataclass
class Far:
    """The target behind the controller; see the module docstring.

    Attributes:
      files: Every file, by absolute path.
      modes: The permissions of each file that was given some.
      dirs: Every directory, by absolute path.
      links: Every symbolic link, by absolute path, and what it holds.
      info: What it says of itself to `targets.check`.
      answer: What each command run there says.
      refuses: What opening an anchor there fails with, or None.
      opened: Every anchor opened, as `(target, exports, token)`.
      closed: Every anchor closed.
      sessions: How many sessions to the controller were closed.
      made: Every directory asked for, with whether its parents were.
      execs: Every command started, in order.
      stdin_fails: Whether typing to a command fails, as a session gone would.
      denied: Every path whose reading or listing is refused, as a permission is.
      asked: Every path read or listed, in order, a listing's with a `/` after it.
      failing: What each `fs.*` method named here fails with, whatever it is asked.
    """

    files: dict[str, bytes] = field(default_factory=dict[str, bytes])
    modes: dict[str, int] = field(default_factory=dict[str, int])
    dirs: set[str] = field(default_factory=lambda: {"/"})
    links: dict[str, str] = field(default_factory=dict[str, str])
    info: dict[str, Any] = field(
        default_factory=lambda: {
            "hostname": "box",
            "platform": "linux",
            "pid": 7,
            "exports": [],
            "fence": {"fs": True, "net": False},
        }
    )
    answer: Callable[[list[str], str], Said] = field(
        default=lambda argv, cwd: ([], {"exit_code": 0})
    )
    refuses: RpcError | None = None
    opened: list[tuple[str, list[dict[str, str]], str | None]] = field(
        default_factory=list[tuple[str, list[dict[str, str]], str | None]]
    )
    closed: list[str] = field(default_factory=list[str])
    sessions: int = 0
    made: list[tuple[str, bool]] = field(default_factory=list[tuple[str, bool]])
    execs: list[Exec] = field(default_factory=list[Exec])
    stdin_fails: bool = False
    denied: set[str] = field(default_factory=set[str])
    asked: list[str] = field(default_factory=list[str])
    failing: dict[str, RpcError] = field(default_factory=dict[str, RpcError])


class FakeController:
    """The controller's methods, answered from a :class:`Far`."""

    def __init__(self, far: Far) -> None:
        self.far = far
        self._ids = itertools.count(1)

    def close(self) -> None:
        self.far.sessions += 1

    def targets_check(self, target: str) -> dict[str, Any]:
        del target
        return dict(self.far.info)

    def anchors_open(
        self,
        target: str,
        exports: Sequence[Mapping[str, str]],
        token: str | None = None,
    ) -> dict[str, Any]:
        self.far.opened.append((target, [dict(one) for one in exports], token))
        if self.far.refuses is not None:
            raise self.far.refuses
        return {"anchor": f"a{next(self._ids)}"}

    def anchors_close(self, anchor: str) -> dict[str, Any]:
        self.far.closed.append(anchor)
        return {}

    def _failing(self, method: str) -> None:
        failure = self.far.failing.get(method)
        if failure is not None:
            raise failure

    def _entry(self, path: str) -> dict[str, Any]:
        if path in self.far.links:
            return {
                "kind": "link",
                "size": 1,
                "mtime_ns": 0,
                "mode": 0o777,
                "target": self.far.links[path],
            }
        if path in self.far.dirs:
            return {"kind": "dir", "size": 64, "mtime_ns": 2_000_000_000, "mode": 0o755}
        if path in self.far.files:
            return {
                "kind": "file",
                "size": len(self.far.files[path]),
                "mtime_ns": 1_500_000_000,
                "mode": self.far.modes.get(path, 0o644),
            }
        raise refused(errno.ENOENT, path)

    def fs_stat(self, anchor: str, path: str) -> dict[str, Any]:
        del anchor
        self._failing("fs_stat")
        return self._entry(path)

    def fs_listdir(self, anchor: str, path: str) -> dict[str, Any]:
        del anchor
        self._failing("fs_listdir")
        self.far.asked.append(f"{path}/")
        if path in self.far.denied:
            raise refused(errno.EACCES, path)
        if path in self.far.files:
            raise refused(errno.ENOTDIR, path)
        if path not in self.far.dirs:
            raise refused(errno.ENOENT, path)
        under = sorted(
            one
            for one in (*self.far.dirs, *self.far.files)
            if one != path and posixpath.dirname(one) == path
        )
        return {
            "entries": [
                {**self._entry(one), "name": posixpath.basename(one)} for one in under
            ]
        }

    def fs_read(
        self, anchor: str, path: str, offset: int, length: int
    ) -> dict[str, Any]:
        del anchor
        self._failing("fs_read")
        if not offset:
            self.far.asked.append(path)
        if path in self.far.denied:
            raise refused(errno.EACCES, path)
        if path not in self.far.files:
            raise refused(errno.ENOENT, path)
        held = self.far.files[path]
        piece = held[offset : offset + length]
        return {
            "data": base64.b64encode(piece).decode(),
            "eof": offset + len(piece) >= len(held),
        }

    def fs_write(
        self, anchor: str, path: str, offset: int, data: str
    ) -> dict[str, Any]:
        del anchor
        self._failing("fs_write")
        if posixpath.dirname(path) not in self.far.dirs:
            raise refused(errno.ENOENT, path)
        held = self.far.files.get(path, b"") if offset else b""
        if len(held) != offset:
            raise RpcError(Code.CONFLICT, f"Write at {len(held)}.")
        self.far.files[path] = held + base64.b64decode(data)
        return {"size": len(self.far.files[path])}

    def fs_mkdir(
        self, anchor: str, path: str, *, parents: bool = False
    ) -> dict[str, Any]:
        del anchor
        self._failing("fs_mkdir")
        self.far.made.append((path, parents))
        if path.startswith("/readonly"):
            raise refused(errno.EACCES, path)
        while path not in self.far.dirs:
            self.far.dirs.add(path)
            path = posixpath.dirname(path)
        return {}

    def fs_unlink(self, anchor: str, path: str) -> dict[str, Any]:
        del anchor
        self._failing("fs_unlink")
        if self.far.files.pop(path, None) is None:
            raise refused(errno.ENOENT, path)
        self.far.modes.pop(path, None)
        return {}

    def fs_rename(self, anchor: str, path: str, to: str) -> dict[str, Any]:
        del anchor
        self._failing("fs_rename")
        if path not in self.far.files:
            raise refused(errno.ENOENT, path)
        self.far.files[to] = self.far.files.pop(path)
        self.far.modes.pop(to, None)
        if path in self.far.modes:
            self.far.modes[to] = self.far.modes.pop(path)
        return {}

    def fs_chmod(self, anchor: str, path: str, mode: int) -> dict[str, Any]:
        del anchor
        self._failing("fs_chmod")
        if path not in self.far.files:
            raise refused(errno.ENOENT, path)
        self.far.modes[path] = mode
        return {}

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
        del anchor
        said = self.far.answer(list(argv), cwd)
        if isinstance(said, RpcError):
            raise said
        running = Exec(
            list(argv),
            cwd,
            dict(env),
            tty,
            list(winsize) if winsize is not None else None,
            notified,
        )
        self.far.execs.append(running)
        ident = f"x{len(self.far.execs)}"
        if said is not None:
            # Heard before the call is answered, which the controller is free to do.
            wrote, exited = said
            for stream, data in wrote:
                running.wrote(stream, data)
            running.exited(**exited)
        return {"exec": ident, "sub": f"s{ident}"}

    def _exec(self, exec_: str) -> Exec:
        return self.far.execs[int(exec_.removeprefix("x")) - 1]

    def exec_stdin(self, exec_: str, data: str, *, eof: bool = False) -> dict[str, Any]:
        if self.far.stdin_fails:
            raise RpcError(Code.UNAVAILABLE, "the session went away")
        running = self._exec(exec_)
        if data:
            running.stdin.append(base64.b64decode(data))
        running.eof = running.eof or eof
        return {}

    def exec_signal(self, exec_: str, sig: int) -> dict[str, Any]:
        self._exec(exec_).signals.append(sig)
        return {}

    def exec_resize(self, exec_: str, rows: int, cols: int) -> dict[str, Any]:
        self._exec(exec_).sizes.append((rows, cols))
        return {}

    def exec_hold(self, exec_: str, *, held: bool) -> dict[str, Any]:
        self._exec(exec_).holds.append(held)
        return {}


def controlled(monkeypatch: pytest.MonkeyPatch, far: Far | None = None) -> Far:
    """Has every session to the controller be one answered from `far`.

    Returns:
      The target, made fresh where none was given.
    """
    from hmz.coganchor import controller

    held = Far() if far is None else far

    def connect(kind: str) -> FakeController:
        del kind
        return FakeController(held)

    monkeypatch.setattr(controller, "connect", connect)
    return held
