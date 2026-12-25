"""What `settings.*` keeps of a frontend's own: its notices, its look, Ai-chan's nous.

Called from a client `Peer` of a `Dispatcher` serving the settings family over a real socket
pair, in a temporary home, with what each write leaves read back out of the settings file and
what it refuses refused with the protocol's code, and nothing of it written.
"""

from __future__ import annotations

import contextlib
import socket
import tomllib
from typing import TYPE_CHECKING, Any

import pytest

from hmz.daemon._internal import settings as kept
from hmz.daemon._internal.places import config
from hmz.daemon._internal.rpc import (
    PROTOCOL,
    Call,
    Dispatcher,
    Peer,
    RpcError,
    admit,
    hello,
)
from hmz.daemon.api import settings

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

#: Every kind of notice, as the protocol's `Notice` names them.
_KINDS = ("done", "failed", "stopped", "asked", "listening")


class _Shut(socket.socket):
    """A stream socket shut down before it is closed, so that closing it wakes its reader."""

    def close(self) -> None:
        with contextlib.suppress(OSError):
            self.shutdown(socket.SHUT_RDWR)
        super().close()


def _hello(call: Call) -> dict[str, Any]:
    admit(call.params["protocol"])
    return {"protocol": PROTOCOL, "device": "local"}


@pytest.fixture
def client() -> Iterator[Peer]:
    """A client's end of a session whose daemon end serves `settings.*`."""
    serving = Dispatcher()
    serving.register("session.hello", _hello)
    for name, handler in settings.METHODS.items():
        serving.register(name, handler)
    daemon_end, client_end = socket.socketpair()
    daemon = Peer(_Shut(fileno=daemon_end.detach()), serving, name="daemon")
    there = Peer(client_end, Dispatcher(), name="client")
    hello(there, "test", "tui", timeout=5)
    yield there
    there.close()
    daemon.close()


@pytest.fixture
def workspace(tmp_path: Path) -> str:
    return str(tmp_path)


def _call(client: Peer, method: str, **params: Any) -> Any:
    return client.call(method, params, timeout=30)


def _refused(client: Peer, method: str, **params: Any) -> str:
    with pytest.raises(RpcError) as refused:
        _call(client, method, **params)
    assert refused.value.code == 400, refused.value.message
    return refused.value.message


def _file() -> dict[str, Any]:
    at = config() / "settings.toml"
    return tomllib.loads(at.read_text()) if at.exists() else {}


def test_nothing_written_is_every_notice_told_and_no_look_kept(
    client: Peer, workspace: str
) -> None:
    said = _call(client, "settings.get", workspace=workspace)

    assert said["notifications"] == {
        "kinds": dict.fromkeys(_KINDS, True),
        "system": True,
    }
    assert said["look"] == {"theme": "", "appearance": "auto", "language": ""}


def test_notifications_change_only_what_is_sent(client: Peer, workspace: str) -> None:
    first = _call(
        client,
        "settings.set",
        workspace=workspace,
        notifications={"kinds": {"done": False}},
    )
    second = _call(
        client,
        "settings.set",
        workspace=workspace,
        notifications={"kinds": {"asked": False}, "system": False},
    )

    assert first["notifications"]["kinds"] == dict.fromkeys(_KINDS, True) | {
        "done": False
    }
    assert second["notifications"] == {
        "kinds": dict.fromkeys(_KINDS, True) | {"done": False, "asked": False},
        "system": False,
    }
    assert _file()["notifications"] == second["notifications"]
    assert (
        _call(client, "settings.get", workspace=workspace)["notifications"]
        == second["notifications"]
    )


def test_the_look_changes_only_what_is_sent_beside_whatever_else_is_under_tui(
    client: Peer, workspace: str
) -> None:
    kept.changes(lambda held: held.update(tui={"somebody": "else's", "theme": "x"}))

    _call(client, "settings.set", workspace=workspace, look={"appearance": "dark"})
    said = _call(
        client,
        "settings.set",
        workspace=workspace,
        look={"theme": "devoted-pink", "language": "zh-Hans"},
    )

    assert said["look"] == {
        "theme": "devoted-pink",
        "appearance": "dark",
        "language": "zh-Hans",
    }
    assert _file()["tui"] == {
        "somebody": "else's",
        "theme": "devoted-pink",
        "appearance": "dark",
        "language": "zh-Hans",
    }


def test_what_is_written_by_hand_and_is_none_is_read_as_none_kept(
    client: Peer, workspace: str
) -> None:
    kept.changes(
        lambda held: held.update(
            tui={"appearance": "sideways", "theme": 3, "language": "tlh"}
        )
    )
    said = _call(client, "settings.get", workspace=workspace)

    assert said["look"] == {"theme": "", "appearance": "auto", "language": ""}
    # And sent back as it was read, it is taken.
    assert (
        _call(client, "settings.set", workspace=workspace, look=said["look"])["look"]
        == (said["look"])
    )


def test_ai_chans_nous_is_written_and_read_back(client: Peer, workspace: str) -> None:
    said = _call(
        client, "settings.set", workspace=workspace, ai_chan="claude/opus:high"
    )

    assert said["ai_chan"] == "claude/opus:high"
    assert _file()["ai_chan"] == "claude/opus:high"
    assert (
        _call(client, "settings.set", workspace=workspace, ai_chan="")["ai_chan"] == ""
    )


@pytest.mark.parametrize(
    ("params", "message"),
    [
        (
            {"notifications": {"kinds": {"sneezed": False}}},
            "notifications is {kinds: {<kind>: boolean}, system: boolean}.",
        ),
        (
            {"notifications": {"system": "no"}},
            "notifications is {kinds: {<kind>: boolean}, system: boolean}.",
        ),
        (
            {"notifications": {"kinds": {"done": False}, "sound": True}},
            "notifications is {kinds: {<kind>: boolean}, system: boolean}.",
        ),
        (
            {"look": {"colour": "red"}},
            "look is {theme, appearance, language}, each text.",
        ),
        ({"look": {"theme": 3}}, "look is {theme, appearance, language}, each text."),
        (
            {"look": {"appearance": "sideways"}},
            "appearance is one of auto, light, dark, terminal.",
        ),
        (
            {"look": {"language": "tlh"}},
            "language is one of en, zh-Hans, zh-Hant, or `` for the system's.",
        ),
        (
            {"ai_chan": "no such/thing:at all"},
            "no such/thing:at all is not a nous or an agent spec.",
        ),
    ],
)
def test_what_is_not_one_is_refused_and_nothing_is_written(
    client: Peer, workspace: str, params: dict[str, Any], message: str
) -> None:
    was = _call(client, "settings.get", workspace=workspace)
    before = _file()

    assert (
        _refused(client, "settings.set", workspace=workspace, details=True, **params)
        == message
    )
    assert _file() == before
    assert _call(client, "settings.get", workspace=workspace) == was
