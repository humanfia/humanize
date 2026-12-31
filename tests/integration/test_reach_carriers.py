"""Carriers opened for real: a Unix socket, `ssh`, TCP, and routes raced over them.

`ssh` is the stand-in of `doubles_ssh`. What answers at the far end is an echo, standing in for
a daemon: L0 carries bytes and knows nothing of what they say.
"""

from __future__ import annotations

import contextlib
import errno
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
from importlib import import_module
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from hmz.coganchor.transport import Road, Target
from hmz.sdk._internal import where
from hmz.sdk._internal.reach import (
    ProcessPipe,
    Route,
    SocketPipe,
    StreamPipe,
    TcpListener,
    dial,
    race,
)
from tests.support import doubles_ssh
from tests.support.core.copies import copies
from tests.support.homes import setting

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from hmz.sdk._internal.rpc import Pipe


def echoes(accept: Callable[[], socket.socket]) -> None:
    """Answers every connection accepted with what it says, until accepting fails."""

    def answers(one: socket.socket) -> None:
        with one, contextlib.suppress(OSError):
            while said := one.recv(65536):
                one.sendall(said)

    while True:
        try:
            one = accept()
        except OSError:
            return
        threading.Thread(target=answers, args=(one,), daemon=True).start()


def round_trip(pipe: Pipe, said: bytes = b"hello, daemon") -> bytes:
    """What comes back over a pipe to an echo for what is written."""
    # Written while it is read, as a buffer each way holds less than a long write.
    writing = threading.Thread(target=pipe.sendall, args=(said,), daemon=True)
    writing.start()
    heard = b""
    while len(heard) < len(said):
        read = pipe.recv(len(said) - len(heard))
        if not read:
            break
        heard += read
    return heard


@pytest.fixture
def unix_echo() -> Iterator[Path]:
    """An echo on a Unix socket, at a path short enough to be one."""
    where = Path(tempfile.mkdtemp(prefix="e", dir=os.environ.get("TMPDIR", "/tmp")))
    path = where / "s"
    listening = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    listening.bind(str(path))
    listening.listen()
    listening.settimeout(0.1)
    stopped = threading.Event()

    def accept() -> socket.socket:
        # Asked again every tenth of a second, whether to go on: neither closing nor shutting
        # down a listening socket wakes an accept that waits, on every system.
        while not stopped.is_set():
            with contextlib.suppress(TimeoutError):
                return listening.accept()[0]
        raise OSError("stopped")

    accepting = threading.Thread(target=echoes, args=(accept,), daemon=True)
    accepting.start()
    yield path
    stopped.set()
    accepting.join(timeout=5)
    listening.close()
    path.unlink(missing_ok=True)
    try:
        where.rmdir()
    except OSError as why:
        # On NFS a file removed while something still has it open stays, as `.nfs*`, until it
        # is closed: that is not a leftover of the test, whatever else is.
        if why.errno != errno.ENOTEMPTY or any(
            not one.name.startswith(".nfs") for one in where.iterdir()
        ):
            raise


def test_a_unix_route_names_a_socket_by_its_path(unix_echo: Path) -> None:
    pipe = dial(f"unix:{unix_echo}")
    assert trusted(pipe)
    assert round_trip(pipe) == b"hello, daemon"
    pipe.close()


@pytest.mark.parametrize("named", [True, False], ids=["unix-path", "unix"])
def test_a_unix_route_to_a_listener_of_another_user_is_refused_at_once(
    unix_echo: Path, monkeypatch: pytest.MonkeyPatch, named: bool
) -> None:
    def another(_: socket.socket) -> int:
        return os.getuid() + 1

    # What listens there is told to be another user's, as the system would say of one put
    # where this user's own daemon was looked for: refused, never taken for a daemon that is
    # absent, waited for and started.
    monkeypatch.setattr(where, "peer", another)
    at = unix_echo.parent
    monkeypatch.setattr(where, "at", lambda: at)
    listening = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    listening.bind(str(at / where.SOCKET))
    listening.listen()
    started: list[None] = []
    try:
        with pytest.raises(where.NotOurs, match="is another user's"):
            dial(
                f"unix:{unix_echo}" if named else "unix:",
                start=lambda: started.append(None),
                timeout=2.0,
            )
    finally:
        listening.close()
        (at / where.SOCKET).unlink()
    assert not started


@pytest.mark.parametrize("shell", [None, "tcsh"], ids=["sh", "tcsh"])
def test_ssh_reaches_connect_stdio_spliced_to_the_daemon_there(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, unix_echo: Path, shell: str | None
) -> None:
    host = doubles_ssh.faked(tmp_path, monkeypatch, shell=shell)
    # The `hmz-connector` there is `hmz-connector stdio` as `hmz.reach` makes it: its standard
    # streams spliced to the socket of the daemon of that machine once it has said the sync
    # line, after what a shell there printed first.
    host.installs(None)
    there = host.home / ".local" / "bin" / "hmz-connector"
    login_check = ""
    if shell == "tcsh":
        (host.home / ".cshrc").write_text(
            'if ( $?prompt ) setenv RC_READ yes\nset path = ( "$HOME/tools" )\n'
        )
        (host.home / ".login").write_text(
            'echo "login banner"\nsetenv LOGIN_READ "$RC_READ"\n'
            'set path = ( "$HOME/login-bin" $path )\n'
        )
        there = host.home / "login-bin" / "hmz-connector"
        there.parent.mkdir()
        login_check = '[ "$LOGIN_READ" = yes ] || exit 65\n'
    there.write_text(
        f"#!/bin/sh\n"
        f'[ "$*" != --version ] || {{ echo hmz-connector 0.0.1; exit; }}\n'
        f'[ "$*" = stdio ] || exit 64\n'
        f"{login_check}"
        f"echo 'Welcome to box'\n"
        f"exec {sys.executable} -c "
        f'"from hmz.sdk._internal.reach import SYNC, dial, splice, stdio; '
        f"here = stdio(); here.sendall(SYNC); "
        f"splice(here, dial('unix:{unix_echo}'))\"\n"
    )
    there.chmod(0o755)
    setting("ssh_reuse", value=False)
    pipe = dial("ssh://me@box:2222?identity=~%2Fkey&option=ServerAliveCountMax=2")
    assert trusted(pipe)
    assert round_trip(pipe) == b"hello, daemon"
    assert round_trip(pipe, b"x" * 300_000) == b"x" * 300_000
    pipe.close()
    (told,) = host.told()
    assert told[:10] == [
        "-o",
        "ControlPath=none",
        "-o",
        "BatchMode=yes",
        "-o",
        "ConnectTimeout=30",
        "-o",
        "IdentityFile=~/key",
        "-o",
        "ServerAliveCountMax=2",
    ]
    assert told[told.index("-p") + 1] == "2222"
    assert "me@box" in told


def test_ssh_that_cannot_reach_the_host_fails_with_what_ssh_said(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    doubles_ssh.faked(tmp_path, monkeypatch)
    setting("ssh_reuse", value=False)
    pipe = dial("ssh://unreachable.example")
    with pytest.raises(ConnectionError, match="Could not resolve hostname"):
        pipe.recv(1)
    pipe.close()


@pytest.mark.parametrize("account", ["sh", "bash", "ksh", "zsh", "csh", "tcsh"])
def test_ssh_preserves_arguments_read_by_the_account_shell(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, account: str
) -> None:
    doubles_ssh.faked(tmp_path, monkeypatch, shell=account)
    road = Road.to(Target.parse("ssh://box"))
    for words in (
        ["=sh", "=missing-program"],
        [
            "",
            "v1!2",
            "!7",
            "a!0b",
            "it's $HOME!history",
            "literal \\041\nand a trailing newline\n",
        ],
    ):
        said = road.run(["/bin/sh", "-c", r'printf "%s\0" "$@"', "sh", *words])
        assert said.returncode == 0, said.stderr
        assert said.stdout == b"".join(os.fsencode(word) + b"\0" for word in words)


@pytest.mark.parametrize("package", ["coganchor", *copies("reach/ssh")])
@pytest.mark.parametrize(
    ("key", "value", "read"),
    [
        ("IdentityFile", "/a/id two", "identityfile /a/id two"),
        ("identityfile", "/a/id two", "identityfile /a/id two"),
        ("CertificateFile", "/a/id two", "certificatefile /a/id two"),
        ("IdentityAgent", "/a/an agent", "identityagent /a/an agent"),
        ("ControlPath", "/a/a socket", "controlpath /a/a socket"),
        ("RevokedHostKeys", "/a/no more", "revokedhostkeys /a/no more"),
        ("XAuthLocation", "/an x/xauth", "xauthlocation /an x/xauth"),
        ("User", "a b", "user a b"),
        ("ProxyCommand", "nc gw 22", "proxycommand nc gw 22"),
        ("SendEnv", "ONE TWO", "sendenv TWO"),
        ("SetEnv", "ONE='a b' TWO=c", "setenv ONE=a b"),
        ("LocalForward", "8080 there:80", "localforward 8080 [there]:80"),
    ],
)
def test_ssh_reads_an_option_whose_value_holds_a_space_as_it_was_written(
    package: str, key: str, value: str, read: str
) -> None:
    """The real `ssh -G` says how it read what it is told, and reaches nobody."""
    ssh = import_module(f"hmz.{package}._internal.reach.ssh")
    dump = subprocess.run(
        ["ssh", "-F", "/dev/null", "-G", *ssh.flags(((key, value),)), "box"],
        check=False,
        capture_output=True,
        text=True,
    )
    assert dump.returncode == 0, dump.stderr
    assert read in dump.stdout.splitlines()


def test_tcp_is_listened_on_and_dialed_untrusted() -> None:
    listener = TcpListener("127.0.0.1", 0)
    assert listener.route == Route("tcp", host="127.0.0.1", port=listener.port)
    accepted: list[Pipe] = []
    taking = threading.Thread(target=lambda: accepted.append(listener.accept()))
    taking.start()
    pipe = dial(str(listener.route))
    taking.join(5)
    (far,) = accepted
    assert not trusted(pipe)
    assert not trusted(far)
    pipe.sendall(b"to the daemon")
    assert far.recv(64) == b"to the daemon"
    far.sendall(b"to the client")
    assert pipe.recv(64) == b"to the client"
    pipe.close()
    assert far.recv(64) == b""
    far.close()
    listener.close()
    with pytest.raises(OSError):  # noqa: PT011 -- closed, whatever errno says
        listener.accept()


def test_a_listener_on_any_address_is_routed_to_by_this_machine_s_name() -> None:
    listener = TcpListener("0.0.0.0", 0)  # noqa: S104 -- what the spec may say
    try:
        assert listener.route == Route(
            "tcp", host=socket.gethostname(), port=listener.port
        )
    finally:
        listener.close()


def test_routes_race_and_the_second_wins_where_the_first_hangs() -> None:
    hangs = TcpListener("127.0.0.1", 0)
    held: list[Pipe] = []
    threading.Thread(target=lambda: held.append(hangs.accept()), daemon=True).start()
    answers = TcpListener("127.0.0.1", 0)

    def greets() -> None:
        far = answers.accept()
        far.sendall(b"hello")

    threading.Thread(target=greets, daemon=True).start()

    def handshake(pipe: Pipe) -> bytes:
        said = pipe.recv(5)
        if not said:
            raise ConnectionError("closed before it said hello")
        return said

    began = time.monotonic()
    won = race(
        [str(hangs.route), str(answers.route)],
        dial,
        handshake,
    )
    assert won.route == str(answers.route)
    assert won.answer == b"hello"
    assert 0.25 <= time.monotonic() - began < 5
    # The loser was closed, as its far end sees.
    (loser,) = held
    assert loser.recv(1) == b""
    won.pipe.close()
    hangs.close()
    answers.close()


def trusted(pipe: Pipe) -> bool:
    """Whether a pipe `hmz.reach` made says its carrier is trusted."""
    assert isinstance(pipe, SocketPipe | ProcessPipe | StreamPipe)
    return pipe.trusted
