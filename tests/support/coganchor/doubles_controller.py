"""A coganchor controller in memory, and the target behind it, for the anchor's unit tests.

:class:`Far` is the target: files and directories in dictionaries, what it says of itself, and
what each command run there says. :class:`FakePeer` is a session to the controller answering
its methods (`protocol/coganchor/openrpc.json`) from it, by name and with the params the
document gives them -- base64 for bytes, 409 carrying `data.errno` for what the target refused
-- and :func:`controlled` has :func:`hmz.coganchor.controller.connect` open one, under the real
:class:`hmz.coganchor.controller.Controller`.
"""

from __future__ import annotations

import base64
import errno
import itertools
import os
import posixpath
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

from hmz.coganchor import controller
from hmz.coganchor._internal.rpc.errors import Code, RpcError

if TYPE_CHECKING:
    from collections.abc import Callable

    import pytest

#: What a command run there comes to: what it writes, as `(stream, bytes)`, and the parameters
#: of its `exec.exited`; an `RpcError` it could not be started with; or None to run on until
#: the test ends it.
type Said = tuple[list[tuple[int, bytes]], dict[str, Any]] | RpcError | None


def refused(number: int, path: str) -> RpcError:
    """What the controller answers for a path the target refused (Section 5.6.3)."""
    why = os.strerror(number)
    return RpcError(
        Code.CONFLICT, why, {"errno": number, "strerror": why, "filename": path}
    )


@dataclass
class Exec:
    """One command started there, and what was done to it since."""

    argv: list[str]
    cwd: str
    env: dict[str, str]
    tty: bool
    winsize: list[int] | None
    sandbox: str | None
    sub: str
    peer: FakePeer
    stdin: list[bytes] = field(default_factory=list[bytes])
    eof: bool = False
    signals: list[int] = field(default_factory=list[int])
    sizes: list[tuple[int, int]] = field(default_factory=list[tuple[int, int]])
    holds: list[bool] = field(default_factory=list[bool])

    def wrote(self, stream: int, data: bytes) -> None:
        """Has it write, as the controller would say so."""
        self.peer.tell(
            "exec.output",
            sub=self.sub,
            stream=stream,
            data=base64.b64encode(data).decode(),
        )

    def exited(self, **said: Any) -> None:
        """Has it end, as the controller would say so."""
        self.peer.tell("exec.exited", sub=self.sub, **said)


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
      failing: What each method named here (`fs.stat`, ..., `session.hello` too) fails with,
        whatever it is asked.
      calls: Every call made, as `(method, params)`, `session.hello` left out.
      peers: Every session opened.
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
    calls: list[tuple[str, dict[str, Any]]] = field(
        default_factory=list[tuple[str, dict[str, Any]]]
    )
    peers: list[FakePeer] = field(default_factory=list["FakePeer"])
    #: Each pending write, by path: the bytes so far.
    pending: dict[str, bytes] = field(default_factory=dict[str, bytes])
    ids: itertools.count[int] = field(default_factory=lambda: itertools.count(1))


class FakePeer:
    """A session to the controller, each call answered from a :class:`Far`."""

    def __init__(self, far: Far, serve: Callable[[Any], None]) -> None:
        self.far = far
        self.serve = serve
        self.closed = False
        self._closing: list[Callable[[], None]] = []

    # --- the peer, as the controller's session uses it

    def call(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        timeout: float | None = None,
    ) -> Any:
        del timeout
        if self.closed:
            raise ConnectionResetError("closed")
        said = dict(params or {})
        if method == "session.hello":
            if (refused := self.far.failing.get(method)) is not None:
                raise refused
            return {"version": "coganchor 0", "protocol": controller.PROTOCOL, "pid": 7}
        self.far.calls.append((method, said))
        failure = self.far.failing.get(method)
        if failure is not None:
            raise failure
        answer = getattr(self, "_" + method.replace(".", "_"), None)
        if answer is None:
            raise RpcError(Code.METHOD_NOT_FOUND, f"There is no method {method}.")
        return answer(**said)

    def closing(self, told: Callable[[], None]) -> None:
        self._closing.append(told)

    def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        self.far.sessions += 1
        for told in self._closing:
            told()

    def tell(self, method: str, **params: Any) -> None:
        """Sends the session a notification."""
        self.serve(SimpleNamespace(method=method, params=params))

    # --- the methods

    def _targets_check(self, target: str, **_: Any) -> dict[str, Any]:
        del target
        return dict(self.far.info)

    def _anchors_open(
        self, target: str, exports: list[dict[str, str]], token: str | None = None
    ) -> dict[str, Any]:
        self.far.opened.append((target, [dict(one) for one in exports], token))
        if self.far.refuses is not None:
            raise self.far.refuses
        return {"anchor": f"a{next(self.far.ids)}"}

    def _anchors_close(self, anchor: str) -> dict[str, Any]:
        self.far.closed.append(anchor)
        return {}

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

    def _followed(self, path: str) -> str:
        """The file a path names, following links as the anchor's own OS does."""
        for _ in range(40):
            if path not in self.far.links:
                return path
            aimed = self.far.links[path]
            path = posixpath.normpath(posixpath.join(posixpath.dirname(path), aimed))
        raise refused(errno.ELOOP, path)

    def _fs_stat(self, anchor: str, path: str) -> dict[str, Any]:
        del anchor
        return self._entry(path)

    def _fs_listdir(self, anchor: str, path: str) -> dict[str, Any]:
        del anchor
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
            ],
            "mode": 0o755,
            "mtime_ns": 2_000_000_000,
        }

    def _fs_read(
        self, anchor: str, path: str, offset: int = 0, length: int = 1 << 20
    ) -> dict[str, Any]:
        del anchor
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
            "size": len(held),
            "mode": self.far.modes.get(path, 0o644),
            "mtime_ns": 1_500_000_000,
        }

    def _fs_write(
        self,
        anchor: str,
        path: str,
        data: str,
        offset: int = 0,
        mode: int | None = None,
        mtime_ns: int | None = None,
        eof: bool = True,
    ) -> dict[str, Any]:
        del anchor, mtime_ns
        held = self.far.pending.get(path, b"") if offset else b""
        if len(held) != offset:
            raise RpcError(Code.CONFLICT, f"Write at {len(held)}.")
        held += base64.b64decode(data)
        if not eof:
            self.far.pending[path] = held
            return {"size": len(held)}
        self.far.pending.pop(path, None)
        # Lands as PutObject does: through a link, the directories above it made, the mode
        # it had kept where none is given.
        real = self._followed(path)
        if real.startswith("/readonly"):
            raise refused(errno.EACCES, real)
        parent = posixpath.dirname(real)
        while parent not in self.far.dirs:
            self.far.dirs.add(parent)
            parent = posixpath.dirname(parent)
        self.far.files[real] = held
        if mode is not None:
            self.far.modes[real] = mode & 0o7777
        return {"size": len(held)}

    def _fs_mkdir(
        self, anchor: str, path: str, mode: int | None = None, parents: bool = False
    ) -> dict[str, Any]:
        del anchor, mode
        self.far.made.append((path, parents))
        if path.startswith("/readonly"):
            raise refused(errno.EACCES, path)
        while path not in self.far.dirs:
            self.far.dirs.add(path)
            path = posixpath.dirname(path)
        return {}

    def _fs_unlink(self, anchor: str, path: str) -> dict[str, Any]:
        del anchor
        if self.far.files.pop(path, None) is None:
            raise refused(errno.ENOENT, path)
        self.far.modes.pop(path, None)
        return {}

    def _fs_rename(
        self, anchor: str, src: str, dst: str, replace: bool | None = None
    ) -> dict[str, Any]:
        del anchor
        if src not in self.far.files:
            raise refused(errno.ENOENT, src)
        if replace is False and dst in self.far.files:
            raise refused(errno.EEXIST, dst)
        self.far.files[dst] = self.far.files.pop(src)
        self.far.modes.pop(dst, None)
        if src in self.far.modes:
            self.far.modes[dst] = self.far.modes.pop(src)
        return {}

    def _fs_chmod(self, anchor: str, path: str, mode: int) -> dict[str, Any]:
        del anchor
        if path not in self.far.files:
            raise refused(errno.ENOENT, path)
        self.far.modes[path] = mode
        return {}

    def _exec_start(
        self,
        anchor: str,
        argv: list[str],
        cwd: str,
        env: dict[str, str],
        tty: bool,
        winsize: list[int] | None = None,
        program: str | None = None,
        fence: dict[str, Any] | None = None,
        sandbox: str | None = None,
    ) -> dict[str, Any]:
        del anchor, program, fence
        said = self.far.answer(list(argv), cwd)
        if isinstance(said, RpcError):
            raise said
        sub = f"s{len(self.far.execs) + 1}"
        running = Exec(
            list(argv),
            cwd,
            dict(env),
            tty,
            list(winsize) if winsize is not None else None,
            sandbox,
            sub,
            self,
        )
        self.far.execs.append(running)
        if said is not None:
            # Heard before the call is answered, which the controller is free to do.
            wrote, exited = said
            for stream, data in wrote:
                running.wrote(stream, data)
            running.exited(**exited)
        return {"exec": f"x{len(self.far.execs)}", "sub": sub}

    def _exec(self, ident: str) -> Exec:
        return self.far.execs[int(ident.removeprefix("x")) - 1]

    def _exec_stdin(
        self,
        exec: str,  # noqa: A002 -- its name
        data: str,
        eof: bool | None = None,
    ) -> dict[str, Any]:
        if self.far.stdin_fails:
            raise RpcError(Code.UNAVAILABLE, "the session went away")
        running = self._exec(exec)
        if data:
            running.stdin.append(base64.b64decode(data))
        running.eof = running.eof or bool(eof)
        return {}

    def _exec_signal(self, exec: str, sig: int) -> dict[str, Any]:  # noqa: A002
        self._exec(exec).signals.append(sig)
        return {}

    def _exec_resize(self, exec: str, rows: int, cols: int) -> dict[str, Any]:  # noqa: A002
        self._exec(exec).sizes.append((rows, cols))
        return {}

    def _exec_hold(self, exec: str, held: bool) -> dict[str, Any]:  # noqa: A002
        self._exec(exec).holds.append(held)
        return {}


def controlled(monkeypatch: pytest.MonkeyPatch, far: Far | None = None) -> Far:
    """Has every session to the controller be one answered from `far`.

    Returns:
      The target, made fresh where none was given.
    """
    held = Far() if far is None else far

    def dial(serve: Callable[[Any], None]) -> FakePeer:
        peer = FakePeer(held, serve)
        held.peers.append(peer)
        return peer

    def connect(kind: controller.Kind, **_: Any) -> controller.Controller:
        return controller.Controller(dial, kind=kind)

    monkeypatch.setattr(controller, "connect", connect)
    return held
