"""What a session's lines are carried over: a byte pipe, shaped like a connected socket.

A carrier is an ordered, reliable stream of bytes in each direction
which either side may close, and the mutual TLS of Section 4.4 of [RPC] over an untrusted one is
another such stream. Lines go over whichever is the top of the two (Section 3.5.3 of [RPC]), so
both are a :class:`Pipe`: each carrier of `hmz.reach`, the TLS session of `hmz.trust`, and a WebRTC
data channel of `hmz.p2p` implement these three methods, and a :class:`hmz.rpc.Peer` runs over any
of them. This is the one definition of it; the others import it from here.

The three are a connected socket's own, so a stream socket is a pipe as it is -- but for
:meth:`Pipe.close` waking a reader, which closing a socket alone does not promise on every
system: a socket wanting that is shut down (`socket.SHUT_RDWR`) before it is closed, as
:class:`SocketPipe` does.

Blocking rather than awaited, because the daemon is threads and so are pyOpenSSL and
websockets' synchronous client and server; an asyncio carrier (aiortc's data channel) puts a
blocking face on itself with a queue, and an asyncio caller reaches a peer through
`asyncio.to_thread`.
"""

from __future__ import annotations

import contextlib
import socket
import threading
from typing import Protocol

__all__ = ["Pipe", "SocketPipe"]


class Pipe(Protocol):
    """An ordered, reliable stream of bytes in each direction, which either side may close.

    A peer calls :meth:`recv` from one thread of its own and :meth:`sendall` from any, one
    call at a time, and :meth:`close` from any thread, while a :meth:`recv` may be blocked in
    another.
    """

    def recv(self, size: int, /) -> bytes:
        """Waits for bytes, and gives back between one and `size` of them.

        Returns:
          What arrived, in order; `b""` once the far end has closed or :meth:`close` was called,
          which a pipe may also say by raising :class:`OSError`.
        """
        ...

    def sendall(self, data: bytes, /) -> None:
        """Sends all of `data`, in order, waiting as long as the pipe needs.

        Raises:
          OSError: If the pipe is closed or broke.
        """
        ...

    def close(self) -> None:
        """Closes both directions, and wakes a :meth:`recv` blocked in another thread.

        Closing a pipe already closed does nothing.
        """
        ...


class SocketPipe:
    """A connected stream socket: a Unix socket, or TCP however it was reached."""

    def __init__(self, sock: socket.socket, *, trusted: bool) -> None:
        """Holds a socket.

        Args:
          sock: It, connected and blocking.
          trusted: Whether its carrier is trusted.
        """
        self._sock = sock
        self._trusted = trusted
        self._closing = threading.Lock()
        self._closed = False

    @property
    def trusted(self) -> bool:
        return self._trusted

    def recv(self, size: int) -> bytes:
        try:
            return self._sock.recv(size)
        except OSError:
            if self._closed:
                return b""
            raise

    def sendall(self, data: bytes) -> None:
        self._sock.sendall(data)

    def close(self) -> None:
        with self._closing:
            if self._closed:
                return
            self._closed = True
        # Shut down before it is closed, which is what wakes a read waiting on it.
        with contextlib.suppress(OSError):
            self._sock.shutdown(socket.SHUT_RDWR)
        self._sock.close()
