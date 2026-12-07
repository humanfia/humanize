"""`hmz.trust.psk`: TLS 1.3 with a named secret as external PSK, over a pipe held in memory."""

from __future__ import annotations

import concurrent.futures
import threading
from typing import TYPE_CHECKING

import pytest

from hmz.trust import psk
from hmz.trust.secrets import Secret, generate
from tests.unit.trust.doubles_trust import End, pipe

if TYPE_CHECKING:
    import ssl
    from collections.abc import Callable

SECRET = generate()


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
    assert daemon.device == "laptop"
    assert client.device == "box"
    client.sendall(b'{"jsonrpc":"2.0"}\n')
    assert daemon.recv(100) == b'{"jsonrpc":"2.0"}\n'
    daemon.sendall(b"back\n")
    assert client.recv(100) == b"back\n"
    client.close()
    assert daemon.recv(100) == b""
    daemon.close()


def test_the_session_is_tls13_psk_of_a_sha256_suite_and_alpn_hmz() -> None:
    dialed, answered, client_end, _ = shake(SECRET, finder(laptop=SECRET))
    client, daemon = dialed.result(10), answered.result(10)
    tls: ssl.SSLObject = client._tls  # pyright: ignore[reportPrivateUsage]  # noqa: SLF001
    assert tls.version() == "TLSv1.3"
    assert tls.selected_alpn_protocol() == "hmz"
    suite = tls.cipher()
    assert suite is not None
    assert suite[0] in psk.CIPHERS
    # No certificate crosses: what the client sent holds no X.509 at all.
    assert b"\x30\x82" not in bytes(client_end.sent)
    client.close()
    daemon.close()


def test_a_wrong_secret_is_refused_with_the_name_and_nothing_is_sent() -> None:
    dialed, answered, client_end, daemon_end = shake(generate(), finder(laptop=SECRET))
    with pytest.raises(psk.RefusedError, match=r"^box did not accept this secret\.$"):
        dialed.result(10)
    with pytest.raises(psk.RefusedError):
        answered.result(10)
    assert client_end.closed
    assert daemon_end.closed


def test_a_secret_of_another_name_opens_as_that_name() -> None:
    other = generate()
    dialed, answered, _, _ = shake(other, finder(laptop=SECRET, phone=other))
    client, daemon = dialed.result(10), answered.result(10)
    assert daemon.device == "phone"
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
