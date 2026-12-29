"""What `TcpListener` makes of the clients it accepts, with every socket faked."""

from __future__ import annotations

import errno
import socket
from typing import TYPE_CHECKING
from unittest import mock

from hmz.reach import TcpListener

if TYPE_CHECKING:
    import pytest


def test_a_client_whose_nagle_cannot_be_switched_off_is_accepted_all_the_same(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """MacOS answers so for a client that has already gone, whose session then just ends."""
    client = mock.Mock()
    client.setsockopt.side_effect = OSError(errno.EINVAL, "Invalid argument")
    client.recv.return_value = b""
    bound = mock.Mock()
    bound.accept.return_value = (client, ("127.0.0.1", 50000))
    monkeypatch.setattr(socket, "create_server", mock.Mock(return_value=bound))

    pipe = TcpListener("127.0.0.1", 0).accept()

    client.setsockopt.assert_called_once_with(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    assert pipe.recv(1) == b""
    client.recv.assert_called_once_with(1)
