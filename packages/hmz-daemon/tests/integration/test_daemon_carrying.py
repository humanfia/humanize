"""A host carried over a link to the daemon, a socket pair here, as the host goes."""

from __future__ import annotations

import socket
import threading
import time
from typing import Any

import pytest

from hmz.daemon.carrying import serves
from hmz.rpc import Closed, Peer
from hmz.rpc.pipe import SocketPipe


class _Closing:
    """A host that has closed well before whoever asked it to is done with that."""

    idle = False

    def __init__(self, slow: float) -> None:
        self.closed = False
        self._slow = slow

    def close(self) -> None:
        self.closed = True

    def asked(self, client: str, said: dict[str, Any]) -> dict[str, Any]:
        assert (client, said) == ("c1", {"do": "quit"})
        self.close()
        # What the run held is let go of by whoever closed it, and nobody else waits for that.
        time.sleep(self._slow)
        return {"ok": True}

    def status(self) -> dict[str, Any]:
        return {"state": "idle"}


@pytest.mark.parametrize(("slow", "answered"), [(1.0, True), (60.0, False)])
def test_whoever_closes_a_host_is_answered_before_its_link_closes(
    slow: float, *, answered: bool
) -> None:
    """`epic.quit` closes the host, and is answered; but one that hangs holds nothing up."""
    near, far = socket.socketpair()
    told: list[str] = []
    daemon = Peer(SocketPipe(far, trusted=True), lambda call: told.append(call.method))
    carrying = threading.Thread(
        target=serves,
        args=(_Closing(slow), "/w", near),
        daemon=True,
    )
    carrying.start()
    asked = daemon.request("ask", {"client": "c1", "said": {"do": "quit"}})
    if answered:
        assert asked.result(30) == {"ok": True}
    else:
        with pytest.raises(Closed):
            asked.result(30)
    carrying.join(10)
    assert not carrying.is_alive()
    assert daemon.wait(10)
    # How it stood is the last thing it says, whoever it answered.
    assert told == ["went"]
