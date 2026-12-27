"""The sheets a chat written down is tidied from: `/resume`'s list, and the archived chats."""

from __future__ import annotations

import contextlib
from typing import TYPE_CHECKING, Any

import pytest

from hmz.tui._internal.reach import link, local
from hmz.tui.chats import Archived, Deletes, Renames, Resumes
from hmz.tui.interface import chats
from hmz.tui.views.chips import calls

if TYPE_CHECKING:
    from collections.abc import Generator

_ONE: dict[str, Any] = {"id": "c1", "title": "the  parser\nand more"}
_LONG: dict[str, Any] = {"id": "c2", "title": "x" * 80}
_BARE: dict[str, Any] = {"id": "c3", "title": ""}


def test_each_chat_is_a_row_by_its_id_with_its_title_on_one_line() -> None:
    sheet = Resumes([_ONE, _LONG, _BARE])

    assert sheet.rows() == [
        ("c1", "the parser and more", "c1"),
        ("c2", f"{'x' * 59}…", "c2"),
        # One with no title is called by its id.
        ("c3", "c3", "c3"),
    ]
    assert sheet.nothing() == ""
    assert sheet.gone == set()


def test_the_archived_chats_say_they_are_being_read_until_they_are() -> None:
    sheet = Archived("/w")

    assert sheet.rows() == []
    assert sheet.nothing() == "Reading archived chats…"


def test_a_title_is_asked_for_on_one_row_until_it_says_something() -> None:
    form = Renames("the parser")

    (asked,) = form.asked()
    assert (asked.held, asked.needed) == ("title", False)
    assert form.done_about() == "renames the chat"


def test_deleting_says_it_is_permanent_and_keeping_is_the_first_answer() -> None:
    box = Deletes("the [parser]")

    assert box.asked == r"Delete the \[parser]?"
    assert "permanently removes" in box.about
    assert "cannot be undone" in box.about
    assert [answer for answer, _, _ in box.rows()] == ["no", "yes"]


async def test_a_title_holding_what_a_text_s_note_is_marked_with_is_asked_about_whole() -> (
    None
):
    from textual.app import App
    from textual.widgets import Label

    app: App[None] = App()
    async with app.run_test(size=(80, 24)) as pilot:
        app.push_screen(Deletes("fix @@todo parser"))
        await pilot.pause()
        asked = app.screen.query_one("#asked", Label)
        assert str(asked.content) == "Delete fix @@todo parser?"
    assert Deletes.PRIMARY == "yes"


class _Slow:
    """A daemon that answers every call after so many seconds, to whoever waits for that long."""

    def __init__(self, seconds: float = 60) -> None:
        self.seconds = seconds

    def call(
        self,
        method: str,
        params: object,
        *,
        idem: str | None = None,
        seconds: float | None = None,
        timeout: float | None = None,
    ) -> dict[str, str]:
        del params, idem
        limit = seconds if timeout is None else timeout
        if limit is not None and limit < self.seconds:
            msg = f"no answer to {method!r} in {limit}s"
            raise TimeoutError(msg)
        return {"slot": "chat:1", "chat": "c1"}

    def close(self) -> None:
        """Nothing is held open."""

    @contextlib.contextmanager
    def client(self, _daemon: str) -> Generator[_Slow]:
        yield self


def _answers(monkeypatch: pytest.MonkeyPatch, slow: _Slow) -> None:
    """Has this machine's daemon, and any other, be this one."""

    def dialed(at: object, *, kind: str) -> tuple[_Slow, dict[str, Any]]:
        del at, kind
        return slow, {}

    monkeypatch.setattr(local, "start", lambda: None)
    monkeypatch.setattr(link, "dialed", dialed)
    monkeypatch.setattr(chats, "remotes", lambda: slow)


@pytest.mark.parametrize("afar", [None, ("box", "/w")])
def test_a_chat_that_is_slow_to_open_is_waited_for(
    monkeypatch: pytest.MonkeyPatch, afar: tuple[str, str] | None
) -> None:
    _answers(monkeypatch, _Slow())

    for method in ("chat.start", "chat.move"):
        said = chats._chats(afar, method, {})  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]
        assert said["chat"] == "c1"
    # What opens nothing is answered at once or not at all.
    with pytest.raises(TimeoutError):
        chats._chats(afar, "chat.say", {})  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]


def test_the_sheets_wait_for_a_chat_that_opens_for_longer_than_for_anything_else(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _answers(monkeypatch, _Slow(seconds=3600))

    for method in ("chat.start", "chat.move"):
        assert calls(method, workspace="/w", env=None)["chat"] == "c1"
    # What opens nothing is given up on, as a daemon that answers nobody is.
    with pytest.raises(OSError, match=r"chat\.set"):
        calls("chat.set", workspace="/w")
