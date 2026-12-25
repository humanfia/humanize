"""`Hmz().settings`: a workspace's settings and its machine's, through `settings.*` alone."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Self

import pytest

from hmz.sdk._internal.model import Refused
from hmz.sdk.families.settings import Settings as Family
from hmz.sdk.settings import Settings

if TYPE_CHECKING:
    from pathlib import Path

KEPT: dict[str, Any] = {
    "workspace": "/w",
    "flow": "",
    "chat": "",
    "prefer": "native",
    "ai_chan": "",
    "details": False,
    "harness_sessions": False,
    "reports": None,
    "flows": [],
    "backup": {"targets": [], "defaults": []},
    "listen": [],
    "ice_servers": [],
}


class Daemon:
    """A daemon's `settings.*`, and every session opened to it."""

    def __init__(self) -> None:
        self.asked: list[tuple[str, dict[str, Any]]] = []
        self.opened = self.closed = 0
        self.refuse: Refused | None = None

    def connect(self) -> Session:
        self.opened += 1
        return Session(self)


class Session:
    """One session with the daemon, as `Client` is one."""

    def __init__(self, daemon: Daemon) -> None:
        self.daemon = daemon
        self.settings = Family(self)  # pyright: ignore[reportArgumentType]

    def call(
        self,
        method: str,
        params: dict[str, Any],
        *,
        idem: str | None = None,
        seconds: float | None = None,
    ) -> dict[str, Any]:
        del idem, seconds
        self.daemon.asked.append((method, params))
        if self.daemon.refuse is not None:
            raise self.daemon.refuse
        said = {**KEPT, **{key: value for key, value in params.items() if key in KEPT}}
        return said | ({"forgot": True} if method == "settings.forget" else {})

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.daemon.closed += 1


@pytest.fixture
def daemon() -> Daemon:
    return Daemon()


def test_making_one_reaches_no_daemon(daemon: Daemon) -> None:
    Settings("/w", daemon.connect)  # pyright: ignore[reportArgumentType]
    assert daemon.opened == 0


def test_get_is_settings_get_of_the_workspace_as_a_whole_path(
    daemon: Daemon, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    settings = Settings("proj", daemon.connect)  # pyright: ignore[reportArgumentType]
    assert settings.get()["prefer"] == "native"
    assert daemon.asked == [("settings.get", {"workspace": str(tmp_path / "proj")})]
    assert (daemon.opened, daemon.closed) == (1, 1)


def test_no_workspace_is_wherever_this_is_run(
    daemon: Daemon, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    Settings(None, daemon.connect).get()  # pyright: ignore[reportArgumentType]
    assert daemon.asked == [("settings.get", {"workspace": str(tmp_path)})]


def test_set_writes_the_settings_given_and_answers_as_get(daemon: Daemon) -> None:
    said = Settings("/w", daemon.connect).set(  # pyright: ignore[reportArgumentType]
        details=True, chat="claude/opus"
    )
    assert daemon.asked == [
        ("settings.set", {"workspace": "/w", "details": True, "chat": "claude/opus"})
    ]
    assert said["details"] is True


def test_set_of_no_such_setting_is_a_type_error(daemon: Daemon) -> None:
    with pytest.raises(TypeError):
        Settings("/w", daemon.connect).set(colour="red")  # pyright: ignore[reportArgumentType]
    assert daemon.asked == []


def test_a_refusal_is_raised_as_the_daemon_said_it(daemon: Daemon) -> None:
    daemon.refuse = Refused("prefer is native or flow.", code=400)
    with pytest.raises(Refused, match="native or flow"):
        Settings("/w", daemon.connect).set(prefer="both")  # pyright: ignore[reportArgumentType]


def test_forget_is_whether_there_was_anything(daemon: Daemon) -> None:
    assert Settings("/w", daemon.connect).forget()  # pyright: ignore[reportArgumentType]
    assert daemon.asked == [("settings.forget", {"workspace": "/w"})]


def test_hmz_holds_one_of_each_of_the_daemons() -> None:
    from hmz.sdk import Hmz, NousBook

    hmz = Hmz("/w")
    assert isinstance(hmz.settings, Settings)
    assert hmz.settings is hmz.settings
    assert isinstance(hmz.nous, NousBook)
    assert hmz.nous is hmz.nous
