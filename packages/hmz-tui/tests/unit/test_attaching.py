"""The interface attached to a host of another machine, which may be closing as it is."""

from __future__ import annotations

import threading
from typing import TYPE_CHECKING, Any
from unittest import mock

import pytest

from hmz.tui._internal.model import Refused
from hmz.tui._internal.rpc import RpcError
from hmz.tui.app import Humanize
from hmz.tui.interface import hosts
from hmz.tui.views import newepic

if TYPE_CHECKING:
    from collections.abc import Callable


class _Daemon:
    """The session to another machine's daemon, which refuses `epic.attach` as told first."""

    def __init__(self, *refuses: Exception) -> None:
        self.refuses = list(refuses)
        self.attaches: list[dict[str, Any]] = []
        self.ended = threading.Event()

    def heard(self, _listener: Callable[[str, dict[str, Any]], None]) -> None:
        """Tells its listener nothing."""

    def call(self, method: str, params: dict[str, Any], **_: Any) -> dict[str, Any]:
        if method != "epic.attach":
            return {}
        self.attaches.append(params)
        if self.refuses:
            raise self.refuses.pop(0)
        return {"sub": "s1", "client": "c7", "workspace": "/w", "slot": ""}

    def wait(self, seconds: float | None = None) -> bool:
        return self.ended.wait(seconds)

    def close(self) -> None:
        self.ended.set()


def _reaches(monkeypatch: pytest.MonkeyPatch, daemon: _Daemon) -> Any:
    monkeypatch.setattr("time.sleep", mock.Mock())
    held = mock.Mock(client=mock.Mock(return_value=daemon))
    monkeypatch.setattr(hosts, "remotes", lambda: held)
    return Humanize()._reaches("", ("box", "/w"))  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]


def test_a_host_of_another_machine_that_closes_is_asked_for_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """openrpc.json, `info.description`: a host that had closed took nobody on."""
    daemon = _Daemon(Refused("this host has closed", code=409, data={"lost": True}))

    link = _reaches(monkeypatch, daemon)

    assert link.client == "c7"
    asked = {"workspace": "/w", "slot": "", "replay": True, "figures": True}
    assert daemon.attaches == [asked, asked]
    link.close()


@pytest.mark.parametrize(
    ("message", "tries"),
    [("this host has closed", 3), ("This chat has folded away.", 1)],
)
def test_a_host_of_another_machine_refused_for_good_says_why(
    monkeypatch: pytest.MonkeyPatch, message: str, tries: int
) -> None:
    daemon = _Daemon(*[Refused(message, code=409)] * 9)

    with pytest.raises(OSError, match=f"^{message}$"):
        _reaches(monkeypatch, daemon)

    assert len(daemon.attaches) == tries


def _starts(monkeypatch: pytest.MonkeyPatch, *refuses: Exception) -> list[str]:
    """Has this machine's daemon refuse `epic.attach` as told first, and says what is asked."""
    monkeypatch.setattr("time.sleep", mock.Mock())
    monkeypatch.setattr("hmz.tui._internal.reach.local.start", mock.Mock())
    asked: list[str] = []
    left = list(refuses)

    def call(method: str, _params: dict[str, Any], **_: Any) -> dict[str, Any]:
        asked.append(method)
        if method == "epic.attach" and left:
            raise left.pop(0)
        return {"sub": "s1", "workspace": "/w"} if method == "epic.attach" else {}

    dialed = mock.Mock(return_value=(mock.Mock(call=call), {}))
    monkeypatch.setattr("hmz.tui._internal.reach.link.dialed", dialed)
    return asked


@pytest.mark.parametrize("data", [{"lost": True}, None])
def test_an_epic_of_another_folder_starts_though_its_host_was_closing(
    monkeypatch: pytest.MonkeyPatch, data: dict[str, Any] | None
) -> None:
    """openrpc.json, `info.description`: a host that had closed took nobody on."""
    asked = _starts(monkeypatch, RpcError(409, "this host has closed", data))

    assert newepic._started_there("/w", {"flow": "goal"}) == "/w"  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]
    assert asked == ["epic.attach", "epic.attach", "epic.start"]


@pytest.mark.parametrize(
    ("message", "tries"),
    [("this host has closed", 3), ("There is no such workspace.", 1)],
)
def test_an_epic_of_another_folder_refused_for_good_says_why(
    monkeypatch: pytest.MonkeyPatch, message: str, tries: int
) -> None:
    asked = _starts(monkeypatch, *[RpcError(409, message)] * 9)

    with pytest.raises(OSError, match=f"^{message}$"):
        newepic._started_there("/w", {"flow": "goal"})  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]
    assert asked == ["epic.attach"] * tries
