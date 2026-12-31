"""REQ-TUI-007: every way the interface has to a daemon is `hmz.sdk`'s, and none its own."""

from __future__ import annotations

import ast
import contextlib
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any
from unittest import mock

import pytest

import hmz.sdk
import hmz.sdk.frontend
import hmz.tui
from hmz.tui import noticing
from hmz.tui.app import _glances, _newer  # pyright: ignore[reportPrivateUsage]
from hmz.tui.interface.chats import _chats  # pyright: ignore[reportPrivateUsage]
from hmz.tui.pick.calls import (
    LOCAL_DAEMON,
    _rpc,
    let_go,
    remotes,
)
from hmz.tui.views import _rows
from hmz.tui.views.newepic import _started_there  # pyright: ignore[reportPrivateUsage]

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

SOURCES = Path(hmz.tui.__file__).parent

#: Every way to a daemon there is of `hmz.sdk`'s, as a client may name it.
WAYS = (
    "hmz.sdk.Client.local",
    "hmz.sdk.Client.named",
    "hmz.sdk.Remotes.client",
    "hmz.sdk.frontend.reached",
    "hmz.sdk.frontend.attach",
    "hmz.sdk.frontend.remote",
)

#: What the interface asks a daemon, by each place of it that reaches one.
ASKS: dict[str, Callable[[], object]] = {
    "a sheet": lambda: _rpc(LOCAL_DAEMON, "flows.list"),
    "a sheet of another's": lambda: _rpc("far", "flows.list"),
    "a chat": lambda: _chats(None, "chat.list", {}),
    "a chat of another's": lambda: _chats(("far", "/w"), "chat.list", {}),
    "an epic of another folder": lambda: _started_there("/w", {"flow": "x"}),
    "an epic stopped": lambda: _rows.local(_rows.STOP, workspace="/w"),
    "the notices": noticing.local,
    "a report": lambda: _glances("accounts.list"),
    "the release": _newer,
}

#: The places that go on without a daemon, and what each says then.
WITHOUT: dict[str, object] = {"a report": {}, "the release": ""}


@pytest.fixture
def opened() -> Iterator[list[str]]:
    """Every socket connected and program started meanwhile, of which there is to be none."""
    said: list[str] = []
    on = [True]

    def hears(event: str, args: tuple[Any, ...]) -> None:
        if on[0] and event in {"socket.connect", "subprocess.Popen", "os.posix_spawn"}:
            said.append(f"{event}: {args[1:2]}")

    # Never taken off again, which no interpreter does: it says nothing once the test ends.
    sys.addaudithook(hears)
    yield said
    on[0] = False


@pytest.mark.parametrize("where", ASKS)
def test_nothing_is_opened_where_the_sdk_reaches_nothing(
    where: str, opened: list[str]
) -> None:
    """REQ-TUI-007."""
    refuses = OSError("no way to a daemon")
    with contextlib.ExitStack() as held:
        ways = [
            held.enter_context(mock.patch(way, side_effect=refuses)) for way in WAYS
        ]
        if where in WITHOUT:
            assert ASKS[where]() == WITHOUT[where]
        else:
            with pytest.raises(OSError, match="no way to a daemon"):
                ASKS[where]()
        assert sum(way.call_count for way in ways) == 1
    assert opened == []


def _named(source: Path) -> Iterator[tuple[str, str]]:
    """Every module a source imports, with each name it takes from it."""
    for node in ast.walk(ast.parse(source.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            yield from ((one.name, "") for one in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0:
            yield from ((node.module or "", one.name) for one in node.names)


def test_only_what_the_sdk_makes_public_is_taken_of_it() -> None:
    """REQ-TUI-007."""
    public = {
        "hmz.sdk": hmz.sdk.__all__,
        "hmz.sdk.frontend": hmz.sdk.frontend.__all__,
    }
    seen = 0
    for source in SOURCES.rglob("*.py"):
        for module, name in _named(source):
            if module.partition(".")[0] in {"socket", "_socket", "asyncssh"}:
                pytest.fail(f"{source} opens a connection of its own with {module}")
            if module == "hmz" and name == "sdk":
                pytest.fail(f"{source} takes the whole of hmz.sdk")
            if module.startswith("hmz.sdk"):
                assert module in public, (source, module)
                assert name in public[module], (source, module, name)
                seen += 1
    assert seen


class _Ending:
    """A session with this machine's daemon that refuses what it is asked, ended or not."""

    def __init__(self, refused: Exception, *, ended: bool) -> None:
        self.refused = refused
        self.ended = ended

    def call(self, *_: object, **__: object) -> None:
        raise self.refused

    def wait(self, seconds: float | None = None) -> bool:
        del seconds
        return self.ended


@pytest.mark.parametrize(
    ("code", "ended", "said"),
    [
        (503, True, (OSError, "This machine's daemon went away while it was asked.")),
        # A daemon that answers it is one that is there.
        (503, False, (hmz.sdk.Refused, "said")),
        (404, True, (hmz.sdk.Refused, "said")),
    ],
)
def test_a_daemon_that_went_away_is_told_from_one_that_refused(
    code: int, ended: bool, said: tuple[type[Exception], str]
) -> None:
    session = _Ending(hmz.sdk.Refused("said", code=code), ended=ended)
    with (
        mock.patch(
            "hmz.sdk.Client.local", return_value=contextlib.nullcontext(session)
        ),
        pytest.raises(said[0], match=f"^{said[1]}$"),
    ):
        _rpc(LOCAL_DAEMON, "flows.list")


def test_no_daemon_of_another_machine_is_waited_for_while_hmz_is_installed_there() -> (
    None
):
    client = object()
    with mock.patch("hmz.sdk.frontend.reached", return_value=client) as reached:
        try:
            assert remotes().client("far") is client
            assert reached.call_args.args == (remotes(), "far")
        finally:
            let_go()
