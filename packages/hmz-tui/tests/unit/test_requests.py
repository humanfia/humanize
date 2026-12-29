"""What the interface asks: in order, and a chat that is slow to open holding up its own alone."""

from __future__ import annotations

import threading
import time
from typing import TYPE_CHECKING, Any

import pytest

from hmz.tui._internal.model import Refused
from hmz.tui._internal.reach.link import Link
from hmz.tui.app import Humanize
from hmz.tui.interface import state

if TYPE_CHECKING:
    from collections.abc import Callable, Generator

#: How long anything here is waited for, in seconds.
PATIENCE = 20.0

BOX = ("box", "/w")


def until(ready: Callable[[], bool], what: str) -> None:
    by = time.monotonic() + PATIENCE
    while not ready():
        assert time.monotonic() < by, f"never: {what}"
        time.sleep(0.01)


def _undrawn(*_: object, **__: object) -> None:
    """What draws, on an interface that is not."""


class Asking:
    """An interface that is not drawn, and the daemon and the host it asks.

    Attributes:
      asked: What reached either, as `(do, slot, afar, task or text)`, in the order it did.
      opening: Set to have the `chat.start` or `chat.move` of a slot held until it is set.
      held: The host that holds the chat asked to start on a slot already, by that slot.
      refused: Why what is asked of a slot is refused, by what is asked and the slot.
      shown: What the transcript was told.
      cards: What was told in cards.
    """

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.asked: list[tuple[str, str, tuple[str, str] | None, str]] = []
        self.opening: dict[str, threading.Event] = {}
        self.held: dict[str, str] = {}
        self.refused: dict[tuple[str, str], str] = {}
        self.shown: list[str] = []
        self.cards: list[str] = []
        self._drawing = threading.RLock()

        def nothing(*_: object, **__: object) -> dict[str, Any]:
            return {}

        for name in ("kept_here", "declared_of", "params_of"):
            monkeypatch.setattr(state, name, nothing)
        self.app = app = Humanize()

        def link(said: dict[str, Any], _: float | None) -> dict[str, Any]:
            self.asked.append((str(said["do"]), "", None, str(said.get("text") or "")))
            return {"ok": True}

        def on_screen(
            doing: Callable[..., None], *said: object, **and_so: object
        ) -> None:
            with self._drawing:
                doing(*said, **and_so)

        def show(said: str, *_: object) -> None:
            self.shown.append(said)

        def notify(said: str, **_: object) -> None:
            self.cards.append(said)

        def forgets() -> None:
            # What `_forgets` does but for what is drawn.
            for name in ("_starting", "_continuing", "_env_wanted", "_run"):
                setattr(app, name, None)
            app._turn, app._epic_as = "", {}  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]

        def reaches(*_: object) -> Link:
            return Link(link, lambda: None)

        puts: dict[str, object] = {
            "_forgets": forgets,
            "_forgets_prefer": _undrawn,
            "_reaches": reaches,
            "_said_by_you": _undrawn,
            "_chat_asked": self._chat,
            "_linked": Link(link, lambda: None),
            "_on_screen": on_screen,
            "_draw": _undrawn,
            "show": show,
            "notify": notify,
        }
        for name, put in puts.items():
            monkeypatch.setattr(app, name, put, raising=False)

    def _chat(
        self, request: dict[str, Any], afar: tuple[str, str] | None = None
    ) -> dict[str, Any]:
        do, slot = str(request["do"]), str(request["slot"])
        line = str(request.get("task") or request.get("text") or "")
        self.asked.append((do, slot, afar, line))
        if do in ("chat.start", "chat.move") and slot in self.opening:
            assert self.opening[slot].wait(PATIENCE)
        if why := self.refused.get((do, slot)):
            raise Refused(why)
        return {"slot": self.held.get(slot, slot), "chat": f"id of {slot}"}

    def of(self, name: str) -> Any:
        """One thing the interface holds or does, named rather than reached into."""
        return getattr(self.app, name)

    def goes_to(self, slot: str, afar: tuple[str, str] | None = None) -> None:
        """Puts the screen on another host, as `_moves` does before it is reached."""
        setattr(self.app, "_slot", slot)  # noqa: B010
        setattr(self.app, "_afar", afar)  # noqa: B010

    def starts(self, task: str) -> None:
        """Starts a chat in the slot the screen is on, having gone there."""
        with pytest.MonkeyPatch.context() as undrawn:
            undrawn.setattr(self.app, "_moves", _undrawn)
            self.app.starts_chat(task, agent="claude/fable")

    def carries_on(self, chat: str, task: str) -> None:
        """Carries a chat on in the slot the screen is on, as a line said after `/resume` does."""
        setattr(self.app, "_chat_id", chat)  # noqa: B010
        setattr(self.app, "_continuing", chat)  # noqa: B010
        self.of("_chat_starts")(task)

    def runs_a_flow(self) -> None:
        """Leaves the chat for the workspace's own host, where a flow runs and ends."""
        self.of("_moves")("", None)
        setattr(self.app, "_flow_shown", True)  # noqa: B010

    def types(self, text: str) -> None:
        """Types a line where the chat is what a line is said to."""
        self.of("_says_to_chat")(text)

    def says(self, text: str) -> None:
        """Says a line to the chat of the slot the screen is on."""
        self.of("_asks")("chat.say", slot=self.of("_slot"), text=text)

    def waits(self, *asked: tuple[str, str, str]) -> None:
        """Waits until all of these, as `(do, slot, line)`, have been asked."""

        def ready() -> bool:
            had = [(do, slot, line) for do, slot, _, line in self.asked]
            return all(one in had for one in asked)

        until(ready, f"{asked} of {self.asked}")

    def lines(self, slot: str) -> list[tuple[str, str]]:
        """What was asked of one slot and with what line, in the order it was."""
        return [(do, line) for do, at, _, line in self.asked if at == slot]


@pytest.fixture
def asking(monkeypatch: pytest.MonkeyPatch) -> Generator[Asking]:
    held = Asking(monkeypatch)
    asks = threading.Thread(target=held.of("_requested"), daemon=True)
    asks.start()
    try:
        yield held
    finally:
        for one in held.opening.values():
            one.set()
        held.of("_requests").put(None)
        asks.join(PATIENCE)
    assert not asks.is_alive()


@pytest.mark.parametrize("afar", [None, BOX])
def test_a_chat_slow_to_open_holds_up_only_what_is_said_to_it(
    asking: Asking, afar: tuple[str, str] | None
) -> None:
    asking.opening["chat:a"] = opened = threading.Event()
    asking.goes_to("chat:a", afar)
    asking.starts("one")
    asking.says("two")
    asking.says("three")
    asking.waits(("chat.start", "chat:a", "one"))

    # Everything else goes on: the host gone to is reached, and is asked and told things.
    reached: list[str] = []
    asking.goes_to("chat:b", afar)
    asking.of("_requests").put(lambda: reached.append("chat:b"))
    asking.of("_asks")("chat.stop", slot="chat:b")
    asking.of("_asks")("afk", on=True)
    asking.starts("other")
    asking.waits(
        ("chat.stop", "chat:b", ""), ("afk", "", ""), ("chat.start", "chat:b", "other")
    )
    assert reached == ["chat:b"]
    assert asking.lines("chat:a") == [("chat.start", "one")]

    opened.set()

    asking.waits(("chat.say", "chat:a", "three"))
    assert asking.lines("chat:a") == [
        ("chat.start", "one"),
        ("chat.say", "two"),
        ("chat.say", "three"),
    ]
    # Each to the daemon its chat is of, wherever the screen is by then.
    assert {at for _, slot, at, _ in asking.asked if slot} == {afar}


def test_what_is_said_as_a_chat_opens_goes_to_the_daemon_it_was_said_to(
    asking: Asking,
) -> None:
    asking.opening["chat:a"] = opened = threading.Event()
    asking.goes_to("chat:a")
    asking.starts("one")
    asking.says("two")
    asking.goes_to("", BOX)
    opened.set()

    asking.waits(("chat.say", "chat:a", "two"))
    assert {at for *_, at, _ in asking.asked} == {None}


def test_a_chat_its_host_says_has_begun_is_told_what_is_said_though_it_opens_still(
    asking: Asking,
) -> None:
    asking.opening["chat:a"] = threading.Event()
    asking.goes_to("chat:a")
    asking.starts("one")
    asking.says("two")
    asking.waits(("chat.start", "chat:a", "one"))
    assert asking.lines("chat:a") == [("chat.start", "one")]

    asking.of("_requests").began((None, "chat:a"))
    asking.waits(("chat.say", "chat:a", "two"))
    asking.says("three")
    asking.waits(("chat.say", "chat:a", "three"))
    asking.opening["chat:a"].set()
    until(lambda: asking.app.chat_followed() == "id of chat:a", "the chat's id")

    # Once each, though its start has been answered since.
    assert [line for _, line in asking.lines("chat:a") if line] == [
        "one",
        "two",
        "three",
    ]


def test_a_chat_being_moved_is_told_what_is_said_once_it_has_moved(
    asking: Asking,
) -> None:
    asking.opening["chat:a"] = opened = threading.Event()
    asking.goes_to("chat:a")
    asking.of("_asks")("chat.move", slot="chat:a", env="docker/x")
    asking.says("one")
    # Not told of by a run read back, which began before.
    asking.of("_requests").began((None, "chat:a"))
    asking.of("_asks")("stop")
    asking.waits(("chat.move", "chat:a", ""), ("stop", "", ""))
    assert asking.lines("chat:a") == [("chat.move", "")]

    opened.set()
    asking.waits(("chat.say", "chat:a", "one"))


def test_a_host_is_let_go_of_once_the_chat_asked_to_start_there_has(
    asking: Asking, monkeypatch: pytest.MonkeyPatch
) -> None:
    done: list[str] = []

    def reaches(slot: str, *_: object) -> Link:
        def asks(said: dict[str, Any], _: float | None) -> dict[str, Any]:
            return {"ok": True, **said}

        return Link(asks, lambda: done.append(f"left {slot}"))

    monkeypatch.setattr(asking.app, "_reaches", reaches)

    def goes(slot: str) -> None:
        asking.goes_to(slot)
        reattaches = asking.of("_reattaches")
        asking.of("_requests").put(lambda: reattaches(slot, None, None))
        asking.of("_requests").put(lambda: done.append(f"on {slot}"))

    asking.opening["chat:a"] = opened = threading.Event()
    goes("chat:a")
    asking.starts("one")
    asking.says("two")
    goes("chat:b")
    goes("chat:c")
    until(lambda: "on chat:c" in done, "the last host")
    # Left with nobody on it, its host would be gone before the start had reached it.
    assert done == ["on chat:a", "on chat:b", "left chat:b", "on chat:c"]

    opened.set()
    until(lambda: "left chat:a" in done, "the first host left")
    assert asking.lines("chat:a") == [("chat.start", "one"), ("chat.say", "two")]


def test_a_refusal_however_late_is_shown_where_its_chat_is_on_the_screen(
    asking: Asking,
) -> None:
    asking.opening["chat:a"] = opened = threading.Event()
    asking.refused["chat.start", "chat:a"] = "no such image"
    asking.goes_to("chat:a")
    asking.starts("one")
    asking.waits(("chat.start", "chat:a", "one"))
    assert asking.of("_starting") is True
    opened.set()

    until(lambda: bool(asking.shown), "the refusal")
    until(lambda: asking.of("_starting") is False, "it to be starting no more")
    assert asking.shown == ["hmz: no such image"]
    assert asking.cards == []


@pytest.mark.parametrize("refused", [False, True])
def test_what_comes_late_is_kept_out_of_the_chat_the_screen_has_gone_on_to(
    asking: Asking, *, refused: bool
) -> None:
    asking.opening = {"chat:a": threading.Event(), "chat:b": threading.Event()}
    if refused:
        asking.refused["chat.start", "chat:a"] = "no [such] image"
        asking.refused["chat.say", "chat:a"] = "no chat is going here"
    asking.goes_to("chat:a")
    asking.starts("one")
    asking.says("two")
    asking.goes_to("chat:b")
    asking.starts("other")
    asking.waits(("chat.start", "chat:b", "other"))

    asking.opening["chat:a"].set()
    asking.waits(("chat.say", "chat:a", "two"))
    until(lambda: len(asking.cards) == (2 if refused else 0), "what is told in cards")

    # Nothing of it is in the other's transcript, which is starting still, and is no other's.
    assert asking.shown == []
    assert asking.of("_starting") is True
    assert asking.app.chat_followed() == ""
    if refused:
        assert "one" in asking.cards[0]
        assert r"no \[such] image" in asking.cards[0]
        assert "two" in asking.cards[1]

    asking.opening["chat:b"].set()
    until(lambda: asking.app.chat_followed() == "id of chat:b", "the other's id")


def test_a_chat_left_for_a_flow_while_it_opened_is_still_the_one_to_come_back_to(
    asking: Asking,
) -> None:
    asking.opening["chat:a"] = opened = threading.Event()
    asking.goes_to("chat:a")
    asking.starts("one")
    asking.goes_to("")
    opened.set()

    until(lambda: asking.of("_chat_id") == "id of chat:a", "the chat's id")
    assert asking.of("_chat_slot") == "chat:a"
    # And what its harness takes is not asked for a screen that is not on it.
    assert asking.lines("chat:a") == [("chat.start", "one")]


@pytest.mark.parametrize(
    ("carried", "back"),
    # A new chat has no id until it is open, and is in no list to be resumed from.
    [("", ""), ("", "/chat"), ("c1", ""), ("c1", "/chat"), ("c1", "/resume")],
)
def test_a_line_typed_after_a_flow_goes_to_the_chat_that_opens_still(
    asking: Asking, carried: str, back: str
) -> None:
    asking.opening["chat:a"] = opened = threading.Event()
    asking.goes_to("chat:a")
    if carried:
        asking.carries_on(carried, "one")
    else:
        asking.starts("one")
    asking.runs_a_flow()

    if back == "/chat":
        asking.app.action_chat()
    elif back:
        # As the list has it: the daemon names no host for it until it is open.
        asking.app.follows_chat(carried, "")
    if back:
        assert asking.of("_slot") == "chat:a"
        assert asking.of("_starting") is True
    # At once, before its host has been reached or has told anything.
    asking.types("two")
    asking.types("three")
    opened.set()
    asking.waits(("chat.say", "chat:a", "three"))

    assert asking.of("_slot") == asking.of("_chat_slot") == "chat:a"
    said = [one for one in asking.lines("chat:a") if one[0] != "chat.commands"]
    assert said == [("chat.start", "one"), ("chat.say", "two"), ("chat.say", "three")]
    assert [slot for do, slot, *_ in asking.asked if do == "chat.start"] == ["chat:a"]


def test_a_chat_refused_while_a_flow_was_on_is_none_to_go_back_to(
    asking: Asking,
) -> None:
    asking.opening["chat:a"] = opened = threading.Event()
    asking.refused["chat.start", "chat:a"] = "no such image"
    asking.goes_to("chat:a")
    asking.starts("one")
    asking.runs_a_flow()
    opened.set()
    until(lambda: asking.cards == ["one · no such image"], "the refusal")
    until(lambda: asking.of("_chat_slot") == "", "it to be no chat of this one's")

    asking.app.action_chat()

    assert asking.of("_slot") not in ("", "chat:a")
    assert not asking.of("_starting")


def test_a_chat_whose_host_cannot_be_reached_is_starting_no_more(
    asking: Asking, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked = threading.Event()

    def reaches(*_: object) -> Link:
        assert asked.wait(PATIENCE)
        raise OSError("no room for a host")

    monkeypatch.setattr(asking.app, "_reaches", reaches)
    asking.refused["chat.start", "chat:a"] = "no room to start"
    asking.goes_to("chat:a")
    reattaches = asking.of("_reattaches")
    asking.of("_requests").put(lambda: reattaches("chat:a", None, None))
    asking.starts("one")
    asked.set()

    until(lambda: len(asking.cards) == 1, "the refusal of the start")
    # On the host it is back on nothing starts, and both refusals have been told.
    assert asking.of("_slot") == ""
    assert asking.of("_starting") is False
    assert asking.shown == ["hmz: no room for a host"]
    assert asking.cards == ["one · no room to start"]


@pytest.mark.parametrize("left", [False, True])
def test_an_epic_set_up_for_another_machine_is_started_there_alone(
    asking: Asking, monkeypatch: pytest.MonkeyPatch, *, left: bool
) -> None:
    reaching, reached = threading.Event(), threading.Event()
    asked: list[tuple[tuple[str, str] | None, str, str]] = []
    listening: list[bool] = []

    def reaches(slot: str, afar: tuple[str, str] | None, *_: object) -> Link:
        def asks(said: dict[str, Any], _: float | None) -> dict[str, Any]:
            asked.append((afar, slot, str(said["do"])))
            listening.append(asking.of("_hearing") is not None)
            return {"ok": True}

        if afar is not None:
            reaching.set()
            assert reached.wait(PATIENCE)
        return Link(asks, lambda: None)

    monkeypatch.setattr(asking.app, "_reaches", reaches)
    moves, settled = asking.of("_moves"), threading.Event()
    try:
        moves("", BOX, {"flow": "ralph", "task": "far"})
        until(reaching.is_set, "its host to be asked for")
        if left:
            # As esc does, which leaves an epic going there.
            moves("", None)
    finally:
        reached.set()
    until(lambda: bool(asked), "the epic to be asked to start")
    asking.of("_requests").put(settled.set)
    until(settled.is_set, "what is asked to have been")

    assert asked == [(BOX, "", "start")]
    # What it tells as it starts is drawn on no screen that has gone on.
    assert listening == [not left]
    assert asking.of("_afar") == (None if left else BOX)
    # What starts there is not starting here.
    assert bool(asking.of("_starting")) is not left


def test_an_epic_refused_on_a_machine_left_since_is_told_in_a_card(
    asking: Asking, monkeypatch: pytest.MonkeyPatch
) -> None:
    reaching, reached = threading.Event(), threading.Event()

    def reaches(_: str, afar: tuple[str, str] | None, *__: object) -> Link:
        def asks(_: dict[str, Any], __: float | None) -> dict[str, Any]:
            raise Refused("no such flow")

        if afar is not None:
            reaching.set()
            assert reached.wait(PATIENCE)
        return Link(asks, lambda: None)

    monkeypatch.setattr(asking.app, "_reaches", reaches)
    try:
        asking.of("_moves")("", BOX, {"flow": "ralph", "task": "far"})
        until(reaching.is_set, "its host to be asked for")
        asking.of("_moves")("", None)
    finally:
        reached.set()

    until(lambda: bool(asking.cards), "the refusal")
    assert asking.cards == ["far · no such flow"]
    assert asking.shown == []


def test_what_waits_for_a_chat_another_host_holds_is_said_there(asking: Asking) -> None:
    asking.opening["chat:a"] = opened = threading.Event()
    asking.held["chat:a"] = "chat:h"
    asking.goes_to("chat:a")
    asking.carries_on("c1", "one")
    asking.types("two")
    asking.waits(("chat.start", "chat:a", "one"))
    # Left for a flow, it is still said where the chat is, and come back to there.
    asking.runs_a_flow()
    opened.set()

    asking.waits(("chat.say", "chat:h", "two"))
    assert asking.lines("chat:a") == [("chat.start", "one")]
    assert asking.of("_chat_slot") == "chat:h"
    assert asking.of("_slot") == ""


@pytest.mark.parametrize(
    "left", [("ai:1", None, {"id": 1}), ("", BOX, None)], ids=["ai-chan", "afar"]
)
def test_a_chat_left_for_what_is_no_chat_of_its_own_is_not_on_the_screen_after(
    asking: Asking, left: tuple[str, tuple[str, str] | None, dict[str, object] | None]
) -> None:
    asking.goes_to("chat:a")
    asking.starts("one")
    until(lambda: asking.app.chat_followed() == "id of chat:a", "the chat's id")
    assert asking.app.refused_chat() == "The chat is already open."

    slot, afar, ai = left
    # There, and back on this directory's own host, as `/clear` and esc go.
    for there in ((slot, afar, ai), ("", None, None)):
        asking.goes_to(*there[:2])
        setattr(asking.app, "_ai", there[2])  # noqa: B010
        assert asking.app.refused_chat() == ""
        assert asking.app.chat_followed() == asking.app.showing() == ""

    asking.goes_to("chat:a")
    assert asking.app.refused_chat() == "The chat is already open."
    assert asking.app.showing() == "id of chat:a"
