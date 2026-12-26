"""`hmz.trust.psk`: TLS 1.3 with a named secret as external PSK, over a pipe held in memory."""

from __future__ import annotations

import concurrent.futures
import os
import ssl
import threading
from typing import TYPE_CHECKING

import pytest

from hmz.sdk._internal.trust import psk
from hmz.sdk._internal.trust.secrets import Secret
from tests.support.core.doubles_trust import End, pipe

if TYPE_CHECKING:
    from collections.abc import Callable

SECRET = Secret(os.urandom(20))


def finder(**held: Secret) -> Callable[[str], tuple[str, Secret] | None]:
    """What a daemon holding these secrets, by name, finds an identity in."""

    def find(identity: str) -> tuple[str, Secret] | None:
        for name, secret in held.items():
            if secret.identity() == identity:
                return name, secret
        return None

    return find


def shake(
    secret: Secret, find: Callable[[str], tuple[str, Secret] | None]
) -> tuple[
    concurrent.futures.Future[psk.Secured],
    concurrent.futures.Future[psk.Secured],
    End,
    End,
]:
    """Both ends of a handshake, each in a thread of its own."""
    client, daemon = pipe()
    pool = concurrent.futures.ThreadPoolExecutor(2)
    dialed = pool.submit(psk.dial, client, secret, "box")
    answered = pool.submit(psk.answer, daemon, find)
    pool.shutdown(wait=False)
    return dialed, answered, client, daemon


def test_both_ends_holding_one_secret_open_a_session() -> None:
    dialed, answered, _, _ = shake(SECRET, finder(laptop=SECRET))
    client, daemon = dialed.result(10), answered.result(10)
    # The identity the handshake was completed under, which the daemon admits the session by.
    assert daemon.identity == SECRET.identity()
    client.sendall(b'{"jsonrpc":"2.0"}\n')
    assert daemon.recv(100) == b'{"jsonrpc":"2.0"}\n'
    daemon.sendall(b"back\n")
    assert client.recv(100) == b"back\n"
    client.close()
    assert daemon.recv(100) == b""
    daemon.close()


def test_a_wrong_secret_is_refused_with_the_name_and_nothing_is_sent() -> None:
    dialed, answered, client_end, daemon_end = shake(
        Secret(os.urandom(20)), finder(laptop=SECRET)
    )
    with pytest.raises(psk.RefusedError, match=r"^box did not accept this secret\.$"):
        dialed.result(10)
    with pytest.raises(psk.RefusedError):
        answered.result(10)
    assert client_end.closed
    assert daemon_end.closed


def test_a_secret_of_another_name_opens_under_its_own_identity() -> None:
    other = Secret(os.urandom(20))
    dialed, answered, _, _ = shake(other, finder(laptop=SECRET, phone=other))
    client, daemon = dialed.result(10), answered.result(10)
    assert daemon.identity == other.identity()
    client.close()
    daemon.close()


def test_a_daemon_that_closes_during_the_handshake_is_reported() -> None:
    client, daemon = pipe()
    daemon.close()
    with pytest.raises(psk.RefusedError, match="closed during the handshake"):
        psk.dial(client, SECRET, "box")


def test_reading_and_writing_at_once_from_two_threads() -> None:
    dialed, answered, _, _ = shake(SECRET, finder(laptop=SECRET))
    client, daemon = dialed.result(10), answered.result(10)
    lines = [f"{n}\n".encode() for n in range(200)]
    got = bytearray()

    def read() -> None:
        while len(got) < sum(map(len, lines)):
            got.extend(daemon.recv(1 << 16))

    def write(part: list[bytes]) -> None:
        for line in part:
            client.sendall(line)

    reader = threading.Thread(target=read)
    reader.start()
    writers = [
        threading.Thread(target=write, args=(part,))
        for part in (lines[:100], lines[100:])
    ]
    for writer in writers:
        writer.start()
    for writer in writers:
        writer.join(10)
    reader.join(10)
    assert sorted(got.splitlines(keepends=True)) == sorted(lines)
    client.close()
    daemon.close()


class Unread(End):
    """An end whose other side stops reading once told to: every write after waits, for good."""

    reading = True

    def sendall(self, data: bytes, /) -> None:
        if self.reading:
            super().sendall(data)
            return
        threading.Event().wait(30)


def test_the_daemons_end_closes_at_once_whether_or_not_its_client_reads() -> None:
    client_end, daemon_end = pipe()
    stuck = Unread(daemon_end._arriving, daemon_end._leaving)  # pyright: ignore[reportPrivateUsage]  # noqa: SLF001
    pool = concurrent.futures.ThreadPoolExecutor(3)
    dialed = pool.submit(psk.dial, client_end, SECRET, "box")
    answered = pool.submit(psk.answer, stuck, finder(laptop=SECRET))
    client, daemon = dialed.result(10), answered.result(10)
    stuck.reading = False

    # Nothing to say that could wait on a client that reads nothing: the carrier just closes.
    pool.submit(daemon.close).result(5)

    assert stuck.closed
    pool.shutdown(wait=False)
    client.close()


class Lingering(End):
    """An end whose close leaves the pipe open: a carrier whose own end comes late."""

    def close(self) -> None:
        pass


def test_a_close_notify_on_a_pipe_left_open_ends_the_reading() -> None:
    client_end, daemon_end = pipe()
    lingering = Lingering(client_end._arriving, client_end._leaving)  # pyright: ignore[reportPrivateUsage]  # noqa: SLF001
    pool = concurrent.futures.ThreadPoolExecutor(2)
    dialed = pool.submit(psk.dial, lingering, SECRET, "box")
    answered = pool.submit(psk.answer, daemon_end, finder(laptop=SECRET))
    client, daemon = dialed.result(10), answered.result(10)
    pool.shutdown()
    client.close()
    assert daemon.recv(100) == b""
    assert not daemon_end.closed
    daemon.close()


def test_the_daemon_sends_no_ticket_a_session_could_be_resumed_with() -> None:
    client_end, daemon_end = pipe()
    pool = concurrent.futures.ThreadPoolExecutor(1)
    answered = pool.submit(psk.answer, daemon_end, finder(laptop=SECRET))
    pool.shutdown(wait=False)
    # A client of the standard library's own, which keeps whatever ticket it is sent.
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.minimum_version = context.maximum_version = ssl.TLSVersion.TLSv1_3
    context.check_hostname = False
    context.set_alpn_protocols([psk.ALPN])
    context.set_psk_client_callback(lambda _: (SECRET.identity(), SECRET.psk()))
    incoming, outgoing = ssl.MemoryBIO(), ssl.MemoryBIO()
    client = context.wrap_bio(incoming, outgoing)

    def carried[T](step: Callable[[], T]) -> T:
        """Runs a step of the client's TLS, carrying its records each way until it is done."""
        while True:
            try:
                done = step()
            except ssl.SSLWantReadError:
                if said := outgoing.read():
                    client_end.sendall(said)
                incoming.write(client_end.recv(1 << 16))
            else:
                if said := outgoing.read():
                    client_end.sendall(said)
                return done

    carried(client.do_handshake)
    daemon = answered.result(10)
    daemon.sendall(b"said")
    # Read after whatever the daemon sent as its handshake ended, a ticket among it.
    assert carried(lambda: client.read(4)) == b"said"
    assert client.session is not None
    assert not client.session.has_ticket
    daemon.close()
