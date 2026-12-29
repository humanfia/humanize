"""TLS keyed by a daemon's secret over real TCP, and `hmz daemon connect --stdio --route`.

A daemon of a few lines here listens on loopback and answers each carrier with
`hmz.trust.psk.answer`, finding the secret by the identity the client offers, then echoes what
the session says: the part of trust a daemon builds out of `hmz.trust`, without the daemon,
which carries JSON-RPC over the same session.
"""

from __future__ import annotations

import base64
import contextlib
import json
import os
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
from typing import TYPE_CHECKING

import pytest

from hmz.reach import OPENING, SYNC, TcpListener
from hmz.reach.daemons import secured
from hmz.trust import psk, secrets

if TYPE_CHECKING:
    from collections.abc import Iterator

    from hmz.rpc import Pipe


def made() -> str:
    """A secret, as `hmz secret create` writes one: 20 random bytes."""
    said = base64.b32encode(os.urandom(20)).decode().lower()
    return "-".join(said[at : at + 4] for at in range(0, len(said), 4))


class Daemon:
    """A TCP listener whose sessions are let in by the secrets it holds, each echoing."""

    def __init__(self, texts: dict[str, str]) -> None:
        self.secrets = texts
        held = {name: secrets.Secret.read(text) for name, text in texts.items()}
        self.known = {one.identity(): (name, one) for name, one in held.items()}
        self.devices: list[str] = []
        self.refused: list[BaseException] = []
        self.listener = TcpListener("127.0.0.1", 0)
        threading.Thread(target=self.accepts, daemon=True).start()

    @property
    def route(self) -> str:
        return str(self.listener.route)

    def accepts(self) -> None:
        while True:
            try:
                pipe = self.listener.accept()
            except OSError:
                return
            threading.Thread(target=self.serves, args=(pipe,), daemon=True).start()

    def serves(self, pipe: Pipe) -> None:
        try:
            session = psk.answer(pipe, self.known.get)
        except Exception as why:  # noqa: BLE001 -- whatever refused it is kept
            self.refused.append(why)
            pipe.close()
            return
        self.devices.append(self.known[session.identity][0])
        with contextlib.suppress(OSError):
            while said := session.recv(1 << 16):
                session.sendall(said)
        session.close()

    def close(self) -> None:
        self.listener.close()


@pytest.fixture
def daemon() -> Iterator[Daemon]:
    one = Daemon({"laptop": made(), "phone": made()})
    yield one
    one.close()


def round_trip(pipe: Pipe, said: bytes = b'{"jsonrpc":"2.0"}\n') -> bytes:
    """What comes back over a pipe to an echo for what is written."""
    pipe.sendall(said)
    heard = b""
    while len(heard) < len(said):
        read = pipe.recv(len(said) - len(heard))
        if not read:
            break
        heard += read
    return heard


def test_a_client_holding_a_secret_is_let_in_under_its_name(daemon: Daemon) -> None:
    pipe = secured(daemon.route, daemon.secrets["phone"], "box")
    assert round_trip(pipe) == b'{"jsonrpc":"2.0"}\n'
    pipe.close()
    assert daemon.devices == ["phone"]


def test_a_secret_the_daemon_does_not_hold_is_refused(daemon: Daemon) -> None:
    with pytest.raises(Exception, match=r"^box did not accept this secret\.$"):
        secured(daemon.route, made(), "box")
    assert daemon.devices == []


def test_an_untrusted_route_without_a_secret_is_refused_before_it_opens(
    daemon: Daemon,
) -> None:
    with pytest.raises(
        ValueError, match=r"needs the secret of the daemon it reaches\.$"
    ):
        secured(daemon.route)
    assert daemon.devices == daemon.refused == []


def connects(route: str, said: bytes) -> subprocess.Popen[bytes]:
    """`hmz daemon connect --stdio --route <route>`, told `said` on standard input."""
    child = subprocess.Popen(
        [sys.executable, "-m", "hmz", "connector", "stdio", "--route", route],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    assert child.stdin is not None
    child.stdin.write(said)
    child.stdin.flush()
    return child


def heard(child: subprocess.Popen[bytes], size: int) -> bytes:
    """The first `size` bytes a child writes, its standard input then closed."""
    assert child.stdout is not None
    assert child.stdin is not None
    read = b""
    while len(read) < size and (
        more := os.read(child.stdout.fileno(), size - len(read))
    ):
        read += more
    child.stdin.close()
    child.wait(30)
    return read


def test_connect_stdio_splices_its_streams_to_the_daemon_a_tcp_route_reaches(
    daemon: Daemon,
) -> None:
    line = b'{"jsonrpc":"2.0","method":"session.hello"}\n'
    secret = json.dumps({"secret": daemon.secrets["laptop"]}).encode() + b"\n"
    child = connects(daemon.route, secret + line)
    assert heard(child, len(SYNC) + len(line)) == SYNC + line
    assert daemon.devices == ["laptop"]


@pytest.mark.parametrize("first", [b"not json\n", b'{"secret": ""}\n', b""])
def test_connect_stdio_to_an_untrusted_route_needs_a_secret_line(
    daemon: Daemon, first: bytes
) -> None:
    child = connects(daemon.route, first)
    assert child.stdin is not None
    child.stdin.close()
    _, said = child.communicate(timeout=30)
    assert child.returncode == 1
    assert said.decode().startswith("hmz: the daemon cannot be reached: ")
    assert daemon.devices == []


def test_connect_stdio_to_a_trusted_route_reads_no_secret() -> None:
    where = tempfile.mkdtemp(prefix="c", dir=os.environ.get("TMPDIR", "/tmp"))
    path = os.path.join(where, "s")  # noqa: PTH118 -- short, as a socket's path must be
    listening = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    listening.bind(path)
    listening.listen()

    def echoes() -> None:
        one, _ = listening.accept()
        with one, contextlib.suppress(OSError):
            while said := one.recv(1 << 16):
                one.sendall(said)

    threading.Thread(target=echoes, daemon=True).start()
    try:
        child = connects(f"unix:{path}", b"hello\n")
        assert heard(child, len(SYNC) + 6) == SYNC + b"hello\n"
    finally:
        listening.close()
        os.unlink(path)  # noqa: PTH108 -- as it was made
        os.rmdir(where)  # noqa: PTH106 -- as it was made


def test_connect_stdio_to_a_route_refusing_fails_at_once_writing_no_sync() -> None:
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port: int = free.getsockname()[1]
    child = connects(
        f"tcp://127.0.0.1:{port}", b'{"secret": "' + made().encode() + b'"}\n'
    )
    out, said = child.communicate(timeout=30)
    assert (child.returncode, out) == (1, b"")
    assert said.decode().startswith("hmz: the daemon cannot be reached: ")


def test_connect_stdio_gives_up_on_a_daemon_silent_past_the_opening_time() -> None:
    """Within the opening time, 30 seconds and here one, failing as the route did.

    A listener that takes the connection and never answers its handshake.
    """
    assert OPENING == 30.0
    silent = TcpListener("127.0.0.1", 0)
    held: list[Pipe] = []
    threading.Thread(target=lambda: held.append(silent.accept()), daemon=True).start()
    route = str(silent.route)
    began = time.monotonic()
    child = subprocess.Popen(
        [
            sys.executable,
            "-c",
            (
                "import sys, hmz.reach; hmz.reach.OPENING = 1.0; "
                "from hmz.connector_stdio import main; "
                "sys.exit(main(['--route', sys.argv[1]]))"
            ),
            route,
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    out, said = child.communicate(
        b'{"secret": "' + made().encode() + b'"}\n', timeout=30
    )
    assert time.monotonic() - began < 20
    assert (child.returncode, out) == (1, b"")
    assert said.decode() == (
        f"hmz: the daemon cannot be reached: {route} did not open within 1 seconds.\n"
    )
    silent.close()


def terminated(child: subprocess.Popen[bytes]) -> tuple[int, bytes, bytes]:
    """How a child ends on SIGTERM while its standard input stays open, and what it said."""
    assert child.stdout is not None
    assert child.stderr is not None
    try:
        child.send_signal(signal.SIGTERM)
        code = child.wait(10)
        return code, child.stdout.read(), child.stderr.read()
    finally:
        child.kill()
        child.communicate()


def test_connect_stdio_terminated_while_awaiting_the_secret_line_leaves_at_once() -> (
    None
):
    # It says so on standard error as it begins to read the line, its handlers then in place.
    child = subprocess.Popen(
        [
            sys.executable,
            "-c",
            (
                "import os, sys; from hmz.connector_stdio import main; read = os.read; "
                "os.read = lambda fd, size: "
                "(fd == 0 and os.write(2, b'reading\\n'), read(fd, size))[1]; "
                "sys.exit(main(['--route', 'tcp://127.0.0.1:9']))"
            ),
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    assert child.stderr is not None
    assert child.stderr.readline() == b"reading\n"
    assert terminated(child) == (0, b"", b"")


def test_connect_stdio_terminated_while_the_route_opens_leaves_at_once() -> None:
    """A listener that takes the connection and never answers its handshake."""
    silent = TcpListener("127.0.0.1", 0)
    child = connects(str(silent.route), b'{"secret": "' + made().encode() + b'"}\n')
    held = silent.accept()
    try:
        # The client has begun its handshake.
        assert held.recv(1)
        assert terminated(child) == (0, b"", b"")
    finally:
        held.close()
        silent.close()
