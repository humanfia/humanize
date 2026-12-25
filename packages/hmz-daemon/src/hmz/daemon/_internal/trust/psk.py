"""TLS 1.3 with an external PSK, over any pipe at all.

A carrier is a pipe of bytes each way -- a socket, the standard streams of a process, a p2p
data channel -- and the standard library's TLS runs over memory as well as over sockets. So
OpenSSL is run here over memory: what it wants to send is read out of it and written to the
pipe, and what arrives on the pipe is written into it.

Both sides prove they hold one named secret and nothing else: the client offers the secret's
identity and its PSK, the daemon looks the identity up among its secrets, and the handshake
ends only where both hold the same PSK. TLS 1.3 alone, `TLS_AES_128_GCM_SHA256` or
`TLS_CHACHA20_POLY1305_SHA256`, always with a fresh (EC)DHE share (`psk_dhe_ke`), ALPN `hmz`;
no certificate is shown either way, and nothing is sent until the handshake is over.
"""

from __future__ import annotations

import contextlib
import socket
import ssl
import threading
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable

    from hmz.daemon._internal.rpc.pipe import Pipe
    from hmz.daemon._internal.trust.secrets import Secret

__all__ = ["ALPN", "CIPHERS", "RefusedError", "Secured", "answer", "dial"]

#: The one application protocol either side offers, and the one it closes a handshake without.
ALPN = "hmz"

#: The cipher suites a session may use: those of SHA-256, which the PSK is for.
CIPHERS = frozenset({"TLS_AES_128_GCM_SHA256", "TLS_CHACHA20_POLY1305_SHA256"})

#: How much is read off the pipe at a time: a TLS record and then some.
_CHUNK = 1 << 16


class RefusedError(ConnectionError):
    """The handshake did not end in a session: the pipe is closed, and nothing was sent."""


@dataclass
class _Memory:
    """TLS run over memory: the object, what arrives into it, and what it writes to send."""

    tls: ssl.SSLObject
    incoming: ssl.MemoryBIO
    outgoing: ssl.MemoryBIO


class Secured:
    """A :class:`hmz.rpc.Pipe` whose bytes cross inside TLS: itself one, of the same three calls.

    One thread may read while another writes, which is how a session is carried: a reader
    waiting on what the other side says next, and whoever has something to say. Two writers
    are written one after the other, whole.

    Attributes:
      identity: On the daemon's end, the PSK identity of the secret the handshake was completed
        under, which only then is proved held; "" on the client's.
    """

    def __init__(self, tls: _Memory, pipe: Pipe) -> None:
        """Takes TLS whose handshake is over, and the pipe it was carried on.

        Args:
          tls: The TLS, run over memory.
          pipe: The carrier.
        """
        self.identity = ""
        self._tls = tls.tls
        self._incoming = tls.incoming
        self._outgoing = tls.outgoing
        self._pipe = pipe
        #: Held for each call into OpenSSL, which is not to be entered by two threads.
        self._lock = threading.Lock()
        #: Held from taking what OpenSSL wrote until the pipe has it, so that records cross
        #: in the order they were made.
        self._out = threading.Lock()
        #: What OpenSSL wrote that is not on the pipe yet, oldest first. Under `_lock`.
        self._owed = bytearray()
        self._closed = False

    def recv(self, bufsize: int, /) -> bytes:
        """What the other side sent next, at most `bufsize` bytes of it.

        Returns:
          At least one byte, or `b""` once the other side has closed -- with a close_notify
          or without one, since a line cut short is told apart one layer up.

        Raises:
          ConnectionError: If what arrived is not TLS from the other side.
        """
        while True:
            got = None
            with self._lock:
                try:
                    got = self._tls.read(bufsize)
                except ssl.SSLWantReadError:
                    pass
                except (ssl.SSLZeroReturnError, ssl.SSLEOFError):
                    return b""
                except ssl.SSLError as why:
                    raise ConnectionError(f"the session broke: {why}") from why
            # What reading made OpenSSL say back -- a key update answered -- sent now.
            self._kicked()
            # An empty read is the other side's close_notify.
            if got is not None:
                return got
            arrived = self._pipe.recv(_CHUNK)
            if not arrived:
                return b""
            with self._lock:
                self._incoming.write(arrived)

    def sendall(self, data: bytes, /) -> None:
        """Writes all of `data` to the other side.

        Raises:
          ConnectionError: If the session is broken.
          OSError: If the pipe cannot be written.
        """
        with self._out:
            with self._lock:
                try:
                    self._tls.write(data)
                except ssl.SSLError as why:
                    raise ConnectionError(f"the session broke: {why}") from why
            self._pumped()
        self._kicked()

    def close(self) -> None:
        """Says close_notify where it can without waiting, on the client's end; closes the pipe.

        A writer stuck on a pipe nobody reads is not waited for: the pipe is closed under it,
        which is what makes it give up. The daemon's end says nothing, since even close_notify
        may wait on a client that reads nothing: it closes its carrier at once, which ends the
        session as well.
        """
        if self._closed:
            return
        self._closed = True
        if not self._tls.server_side and self._out.acquire(blocking=False):
            try:
                with self._lock, contextlib.suppress(ssl.SSLError):
                    self._tls.unwrap()
                with contextlib.suppress(OSError):
                    self._pumped()
            finally:
                self._out.release()
        if isinstance(self._pipe, socket.socket):
            # Closing a socket wakes no thread waiting on it, on Linux; shutting it does.
            with contextlib.suppress(OSError):
                self._pipe.shutdown(socket.SHUT_RDWR)
        self._pipe.close()

    def _pumped(self) -> None:
        """Writes to the pipe whatever OpenSSL has to send, in order. Called holding `_out`."""
        while True:
            with self._lock:
                self._owed += self._outgoing.read()
                out = bytes(self._owed)
                self._owed.clear()
            if not out:
                return
            self._pipe.sendall(out)

    def _kicked(self) -> None:
        """Sends what OpenSSL has to send, unless another thread is sending, which then does.

        Never waits on the pipe: a reader that waited for a writer stuck on a pipe the other
        side is not reading -- because its own reader is waiting the same way -- is two sides
        waiting on each other. Whoever is sending looks again once it lets go, so nothing put
        aside meanwhile is left behind.
        """
        while self._out.acquire(blocking=False):
            try:
                self._pumped()
            finally:
                self._out.release()
            with self._lock:
                self._owed += self._outgoing.read()
                if not self._owed:
                    return


def dial(pipe: Pipe, secret: Secret, name: str) -> Secured:
    """Opens TLS as the client, offering one secret.

    Args:
      pipe: The carrier, open.
      secret: The secret of the daemon it reaches.
      name: What the client calls the daemon, or the route where it is given no name, for
        the refusal.

    Returns:
      The session, before any byte of it was sent.

    Raises:
      RefusedError: If the daemon did not accept the secret, closed during the handshake, or
        agreed on what this does not speak.
    """
    context = _context(serving=False)
    # No authority is loaded, so a daemon that answers with a certificate is refused.
    context.check_hostname = False
    context.set_psk_client_callback(lambda _: (secret.identity(), secret.psk()))
    incoming, outgoing = ssl.MemoryBIO(), ssl.MemoryBIO()
    tls = _Memory(context.wrap_bio(incoming, outgoing), incoming, outgoing)
    return _shaken(tls, pipe, f"{name} did not accept this secret.")


def answer(pipe: Pipe, find: Callable[[str], tuple[str, Secret] | None]) -> Secured:
    """Answers TLS as the daemon, admitting a client that holds one of its secrets.

    Args:
      pipe: The carrier, open.
      find: The secret a PSK identity is of, and its name, or None.

    Returns:
      The session; its :attr:`Secured.identity` is that of the secret it was opened with,
      which only now is proved held.

    Raises:
      RefusedError: If the client offered no secret `find` knows, or the handshake fails.
    """
    found: list[str] = []

    def psk(identity: str | None) -> bytes:
        held = find(identity) if identity else None
        if held is None or identity is None:
            return b""
        found.append(identity)
        return held[1].psk()

    context = _context(serving=True)
    # A session is never resumed: each is opened with the secret, as it is now.
    context.num_tickets = 0
    context.set_psk_server_callback(psk)
    incoming, outgoing = ssl.MemoryBIO(), ssl.MemoryBIO()
    tls = _Memory(
        context.wrap_bio(incoming, outgoing, server_side=True), incoming, outgoing
    )
    secured = _shaken(tls, pipe, "the client offered no secret of this daemon")
    if not found:
        secured.close()
        raise RefusedError("the client offered no secret of this daemon")
    secured.identity = found[-1]
    return secured


def _context(*, serving: bool) -> ssl.SSLContext:
    """What either side's TLS is: 1.3 alone, ALPN `hmz`."""
    context = ssl.SSLContext(
        ssl.PROTOCOL_TLS_SERVER if serving else ssl.PROTOCOL_TLS_CLIENT
    )
    context.minimum_version = ssl.TLSVersion.TLSv1_3
    context.maximum_version = ssl.TLSVersion.TLSv1_3
    context.set_alpn_protocols([ALPN])
    return context


def _shaken(tls: _Memory, pipe: Pipe, refused: str) -> Secured:
    """Runs a handshake over a pipe to its end, closing the pipe where it fails.

    Args:
      tls: The TLS, in its client or server state.
      pipe: The carrier.
      refused: What a handshake OpenSSL refuses is reported as.

    Returns:
      The session.

    Raises:
      RefusedError: If the handshake fails, the other side closes during it, or it agrees on
        another application protocol than `hmz` or another cipher suite than :data:`CIPHERS`.
    """
    try:
        _handshake(tls, pipe)
    except ssl.SSLError as why:
        # The alert that says why, where OpenSSL wrote one.
        with contextlib.suppress(OSError):
            _sent(tls, pipe)
        pipe.close()
        raise RefusedError(refused) from why
    except BaseException:
        pipe.close()
        raise
    suite = tls.tls.cipher()
    if tls.tls.selected_alpn_protocol() != ALPN or not suite or suite[0] not in CIPHERS:
        pipe.close()
        raise RefusedError("the other side does not speak hmz")
    return Secured(tls, pipe)


def _handshake(tls: _Memory, pipe: Pipe) -> None:
    """Carries a handshake's records each way until OpenSSL says it is over.

    Raises:
      ssl.SSLError: If OpenSSL refuses the other side, or is refused by it.
      RefusedError: If the other side closes before the handshake is over.
    """
    while True:
        try:
            tls.tls.do_handshake()
        except ssl.SSLWantReadError:
            _sent(tls, pipe)
            arrived = pipe.recv(_CHUNK)
            if not arrived:
                raise RefusedError(
                    "the other side closed during the handshake"
                ) from None
            tls.incoming.write(arrived)
        else:
            _sent(tls, pipe)
            return


def _sent(tls: _Memory, pipe: Pipe) -> None:
    """Writes to the pipe whatever OpenSSL has to send, where it has anything."""
    out = tls.outgoing.read()
    if out:
        pipe.sendall(out)
