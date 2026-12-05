"""What `dial` opens for each route, with every socket, child and other package faked."""

from __future__ import annotations

import io
import shlex
import socket
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any
from unittest import mock

import pytest

from hmz.daemon import where
from hmz.reach import ProcessPipe, Route, SocketPipe, StreamPipe, command, dial

if TYPE_CHECKING:
    from hmz.rpc import Pipe

#: Over ssh and WSL: the login shell of the user, `/bin/sh` standing for it, asked only to run
#: `/bin/sh`, `~/.local/bin` in front of the `PATH` it gives, and `hmz` connecting on the
#: carrier handed on as descriptors 3 and 4. What it prints goes to standard error and what it
#: reads is nothing.
CONNECT = [
    "/bin/sh",
    "-c",
    'exec "${SHELL:-/bin/sh}" -lc '
    + shlex.quote(
        "exec /bin/sh -c "
        + shlex.quote(
            'PATH="$HOME/.local/bin:$PATH"; export PATH; '
            "exec hmz daemon connect --stdio <&3 >&4 3<&- 4>&-"
        )
    )
    + " 3<&0 4>&1 </dev/null >&2",
]


class Road:
    """`hmz.coganchor.transport.Road`, answering with what it was asked to reach."""

    @classmethod
    def to(cls, target: Any) -> Road:
        road = cls()
        road.target = target
        return road

    target: Any = None

    def line(self, argv: list[str]) -> list[str]:
        return ["ssh-to", repr(self.target), *argv]


def test_wsl_runs_connect_in_the_distribution_named_or_the_default() -> None:
    assert command(Route.parse("wsl")) == ["wsl.exe", "--exec", *CONNECT]
    assert command(Route.parse("wsl:Ubuntu-22.04"))[:4] == [
        "wsl.exe",
        "-d",
        "Ubuntu-22.04",
        "--exec",
    ]


def test_ssh_runs_ssh_in_batch_mode_before_what_the_route_says(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("hmz.coganchor.transport.Road", Road)
    target = mock.Mock()
    monkeypatch.setattr("hmz.coganchor.transport.Target", target)
    route = Route.parse("ssh://me@box:2222?identity=k&jump=j&option=BatchMode=no")
    assert command(route)[-3:] == CONNECT
    target.assert_called_once_with(
        "ssh",
        host="me@box",
        port=2222,
        options=(
            ("BatchMode", "yes"),
            ("ConnectTimeout", "30"),
            ("IdentityFile", "k"),
            ("ProxyJump", "j"),
            ("BatchMode", "no"),
        ),
    )


@pytest.mark.parametrize("route", ["tcp://box:1", "unix:", "p2p"])
def test_a_route_that_is_not_run_has_no_command(route: str) -> None:
    with pytest.raises(ValueError, match="is not run as a command"):
        command(Route.parse(route))


def test_a_string_is_read_as_a_route_first() -> None:
    with pytest.raises(ValueError, match=r"^nonsense is not a route\.$"):
        dial("nonsense")


def test_p2p_is_no_carrier_dial_opens() -> None:
    with pytest.raises(ValueError, match=r"^p2p cannot be reached from here\.$"):
        dial("p2p")


@pytest.mark.skipif(sys.platform == "win32", reason="WSL is reached from Windows")
def test_wsl_cannot_be_reached_but_from_windows() -> None:
    with pytest.raises(ValueError, match=r"^wsl cannot be reached from here\.$"):
        dial("wsl")


def test_a_carrier_not_open_in_time_says_so(monkeypatch: pytest.MonkeyPatch) -> None:
    hangs = mock.Mock(side_effect=TimeoutError("timed out"))
    monkeypatch.setattr(socket, "create_connection", hangs)
    with pytest.raises(
        TimeoutError, match=r"^tcp://box:1 did not open within 30 seconds\.$"
    ):
        dial("tcp://box:1")


def test_tcp_is_an_untrusted_connection_without_nagle(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sock = mock.Mock(spec=socket.socket)
    connecting = mock.Mock(return_value=sock)
    monkeypatch.setattr(socket, "create_connection", connecting)
    pipe = dial("tcp://box:7000", timeout=3)
    assert isinstance(pipe, SocketPipe)
    assert not trusted(pipe)
    connecting.assert_called_once_with(("box", 7000), timeout=3)
    sock.settimeout.assert_called_once_with(None)
    sock.setsockopt.assert_called_once_with(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)


def test_unix_starts_this_machine_s_daemon_where_none_answers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sock = mock.Mock(spec=socket.socket)
    connects = mock.Mock(side_effect=[FileNotFoundError(), FileNotFoundError(), sock])
    monkeypatch.setattr(where, "at", lambda: Path("/daemon"))
    monkeypatch.setattr(where, "connects", connects)
    start = mock.Mock()
    pipe = dial("unix:", start=start)
    assert trusted(pipe)
    start.assert_called_once_with()
    assert connects.call_count == 3
    assert connects.call_args.args[0] == Path("/daemon")


def test_unix_without_a_way_to_start_one_fails_as_the_socket_did(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(where, "at", lambda: Path("/daemon"))
    monkeypatch.setattr(where, "connects", mock.Mock(side_effect=FileNotFoundError()))
    with pytest.raises(FileNotFoundError):
        dial("unix:")


def test_ssh_is_a_trusted_child(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("hmz.coganchor.transport.Road", Road)
    monkeypatch.setattr("hmz.coganchor.transport.Target", mock.Mock())
    child = mock.Mock(stdin=io.BytesIO(), stdout=io.BytesIO(), stderr=io.BytesIO())
    popen = mock.Mock(return_value=child)
    monkeypatch.setattr(subprocess, "Popen", popen)
    assert trusted(dial("ssh://box"))
    assert popen.call_args.args[0][-3:] == CONNECT
    assert popen.call_args.kwargs["stdin"] == subprocess.PIPE
    assert popen.call_args.kwargs["stdout"] == subprocess.PIPE
    assert popen.call_args.kwargs["stderr"] == subprocess.PIPE


@pytest.mark.parametrize(
    "text", ["ssh://-oProxyCommand=evil", "ssh://a%20b", "ssh://-u@h"]
)
def test_an_ssh_destination_ssh_would_misread_cannot_be_reached(text: str) -> None:
    with pytest.raises(ValueError, match=r"cannot be reached from here\.$"):
        command(Route.parse(text))


def trusted(pipe: Pipe) -> bool:
    """Whether a pipe `hmz.reach` made says its carrier is trusted."""
    assert isinstance(pipe, SocketPipe | ProcessPipe | StreamPipe)
    return pipe.trusted
