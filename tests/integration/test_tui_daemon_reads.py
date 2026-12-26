"""What the interface reads of this machine it reads of the daemon: the chat agent, `/prefer`.

Written to the daemon by `settings.set` rather than by this process -- as another frontend
writes them -- and taken by the interface as it opens and each time it reads them again.
"""

from __future__ import annotations

import secrets
import socket
from typing import TYPE_CHECKING, Any

import pytest

from hmz.sdk.client import Client
from hmz.tui import Humanize
from hmz.tui._internal import where
from hmz.tui._internal.rpc import PROTOCOL, Peer
from hmz.tui._internal.rpc.pipe import SocketPipe
from tests.support.doubles_tui import (
    MODEL,
    SIZE,
    screen,
    shows,
    stand_in,
    status,
    typed,
)

if TYPE_CHECKING:
    from pathlib import Path

#: Every setting here is held by a daemon of the test's own.
pytestmark = pytest.mark.usefixtures("daemon", "loops")


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, asking: None) -> Path:
    """The stand-in `claude` on `PATH`, really asked what it runs as the interface opens."""
    del asking
    return stand_in(tmp_path, monkeypatch)


def _sets(workspace: Path, **said: Any) -> None:
    """Writes settings as another frontend would: `settings.set`, over a session of its own."""
    with Client.local():
        pass  # which starts the daemon, where it is not running yet
    one = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    one.connect(str(where.at() / where.SOCKET))
    peer = Peer(SocketPipe(one, trusted=True), name="test-session")
    try:
        peer.call(
            "session.hello",
            {"protocol": PROTOCOL, "client": {"name": "test", "kind": "cli"}},
            timeout=10,
        )
        peer.call(
            "settings.set",
            {"workspace": str(workspace), "idem": secrets.token_urlsafe(12), **said},
            timeout=30,
        )
    finally:
        peer.close()


async def test_the_chat_agent_and_the_preference_are_the_daemon_s(
    workspace: Path,
) -> None:
    _sets(workspace, chat=f"claude/{MODEL}:low", prefer="flow")
    app = Humanize()
    async with app.run_test(size=SIZE) as pilot:
        await shows(pilot, f"claude/{MODEL}:low")
        await typed(pilot, "/prefer")
        await shows(pilot, "flow, from the settings file")

        # Changed on the daemon while the interface is open: the next chat takes it.
        _sets(workspace, chat=f"claude/{MODEL}:high", prefer="native")
        await typed(pilot, "/clear")
        await shows(pilot, f"claude/{MODEL}:high")
        await typed(pilot, "/prefer")
        await shows(pilot, "native, from the settings file")
        assert f"{MODEL}:low" not in status(screen(app))
