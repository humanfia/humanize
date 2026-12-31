"""`hmz.sdk.client.Client`: every frontend's client, with this machine's daemon reached, mocked."""

from __future__ import annotations

import os
from unittest import mock

import pytest

import hmz.sdk._internal.reach.daemons as _hmz_reach_daemons
import hmz.sdk._internal.reach.local as _hmz_reach_local
import hmz.sdk._internal.rpc.pipe as _hmz_rpc_pipe
from hmz.sdk._internal import where
from hmz.sdk.client import Client, Remotes


def test_the_client_is_the_one_every_frontend_holds() -> None:
    assert issubclass(Client, _hmz_reach_daemons.Client)


@pytest.fixture
def reached(monkeypatch: pytest.MonkeyPatch) -> mock.Mock:
    """Starting the daemon, its socket and a session over it, each a stand-in."""
    held = mock.Mock()
    monkeypatch.setattr(_hmz_reach_local, "start", held.start)
    monkeypatch.setattr(where, "at", held.at)
    monkeypatch.setattr(where, "connects", held.connects)
    monkeypatch.setattr(_hmz_rpc_pipe, "SocketPipe", held.pipe)
    monkeypatch.setattr(Client, "over", held.over)
    return held


def test_local_starts_the_daemon_and_holds_a_session_of_its_own(
    reached: mock.Mock,
) -> None:
    made = Client.local(name="ci", kind="cli")

    assert made is reached.over.return_value
    reached.start.assert_called_once_with(10.0)
    reached.connects.assert_called_once_with(reached.at.return_value, 10.0)
    reached.connects.return_value.settimeout.assert_called_once_with(None)
    reached.pipe.assert_called_once_with(reached.connects.return_value, trusted=True)
    reached.over.assert_called_once_with(
        reached.pipe.return_value, name="ci", kind="cli", newest=False, seconds=10.0
    )


def test_local_reaches_a_daemon_once_more_where_one_goes_as_it_is_reached(
    reached: mock.Mock,
) -> None:
    session = mock.Mock()
    gone = ConnectionResetError("unix: closed before it said hello.")
    reached.over.side_effect = [gone, session]

    assert Client.local() is session
    # Started again, which waits on the daemon that went, and reached once more.
    assert reached.start.call_count == 2
    assert reached.connects.call_count == 2

    # Once: a daemon that goes again is said.
    reached.over.side_effect = [gone, gone]
    with pytest.raises(ConnectionResetError):
        Client.local()
    # Neither a daemon that would not speak this protocol, which is said at once.
    reached.over.side_effect = [OSError(98, "older")]
    reached.start.reset_mock()
    with pytest.raises(OSError, match="older"):
        Client.local()
    reached.start.assert_called_once_with(10.0)


def test_local_cannot_reach_a_daemon_that_will_not_start(reached: mock.Mock) -> None:
    reached.start.side_effect = OSError("no fork")

    with pytest.raises(OSError, match="no fork"):
        Client.local()
    reached.over.assert_not_called()


def test_local_only_reaches_a_daemon_that_runs_where_it_may_start_none(
    reached: mock.Mock,
) -> None:
    made = Client.local(start=False, seconds=2.0)

    assert made is reached.over.return_value
    reached.start.assert_not_called()
    reached.connects.assert_called_once_with(reached.at.return_value, 2.0)
    assert reached.over.call_args.kwargs["seconds"] == 2.0

    # Once: nothing brings back one that went.
    reached.connects.reset_mock()
    reached.connects.side_effect = ConnectionRefusedError("none")
    with pytest.raises(ConnectionRefusedError):
        Client.local(start=False)
    reached.connects.assert_called_once()
    reached.start.assert_not_called()


def test_local_gives_a_daemon_it_starts_as_long_as_it_is_told(
    reached: mock.Mock,
) -> None:
    Client.local(seconds=30.0)

    reached.start.assert_called_once_with(30.0)
    reached.connects.assert_called_once_with(reached.at.return_value, 30.0)


def test_ai_chan_speaks_over_her_scoped_link_and_starts_no_daemon(
    reached: mock.Mock, monkeypatch: pytest.MonkeyPatch
) -> None:
    import socket

    def ours(_: object) -> int:
        return os.getuid()

    held = mock.Mock()
    monkeypatch.setattr(socket, "socket", held.socket)
    # What listens on her link is this user's, as the system would say of the daemon's.
    monkeypatch.setattr(where, "peer", ours)
    monkeypatch.setenv("HUMANIZE_AICHAN_LINK", "/tmp/humanize-1/ai-ab.sock")

    made = Client.local(kind="ai-chan")

    assert made is reached.over.return_value
    reached.start.assert_not_called()
    held.socket.return_value.connect.assert_called_once_with(
        "/tmp/humanize-1/ai-ab.sock"
    )
    reached.over.assert_called_once_with(
        reached.pipe.return_value,
        name="",
        kind="ai-chan",
        newest=False,
        seconds=10.0,
    )


def test_ai_chan_with_no_link_named_is_refused(
    reached: mock.Mock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("HUMANIZE_AICHAN_LINK", raising=False)

    with pytest.raises(OSError, match="HUMANIZE_AICHAN_LINK is unset"):
        Client.local(kind="ai-chan")
    reached.start.assert_not_called()


def test_remotes_hand_out_clients_of_what_one_registry_reaches(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    held = mock.Mock()
    monkeypatch.setattr(_hmz_reach_daemons, "Remotes", held.made)
    reached = held.made.return_value

    remotes = Remotes(install=None, update=False, kind="web")

    held.made.assert_called_once_with(install=None, replace=False, kind="web")
    assert remotes.state("box") is reached.state.return_value
    assert remotes.connect("box") is reached.connect.return_value
    assert remotes.answer("box", install=True) is reached.answer.return_value
    reached.answer.assert_called_once_with("box", True)
    assert remotes.client("box") is reached.client.return_value
    reached.client.assert_called_once_with("box", Client, installing=True)
    reached.close.assert_not_called()
    remotes.close()
    reached.close.assert_called_once_with()
