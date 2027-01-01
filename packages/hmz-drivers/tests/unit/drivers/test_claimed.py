"""What a call claims of a session or a turn, and what becomes of one that came too late."""

from __future__ import annotations

import os
import threading
from typing import TYPE_CHECKING, Any, cast

import pytest

from hmz.drivers._internal.hello import Hello
from hmz.drivers._internal.peer import Call
from hmz.drivers._internal.wire import Fault
from hmz.drivers.harnessdriving import opening as opening_module
from hmz.drivers.harnessdriving.serving import Harness
from hmz.drivers.harnessdriving.session import Session
from hmz.drivers.harnessdriving.turn import Turn

from ...support.harness_owner import runs_here
from ...support.harness_talk import opening, steps
from .harness_here import Peer, lacking, scripted, serving

if TYPE_CHECKING:
    from collections.abc import Generator
    from pathlib import Path

#: Longer than anything here takes, and shorter than a test may.
SOON = 20.0


class Asked:
    """One call the owner made, and its answer."""

    def __init__(self, call: Call) -> None:
        self.call = call
        self.done = threading.Event()
        self.said: Any = None

    def result(self) -> Any:
        assert self.done.wait(SOON), f"{self.call.method} was not answered"
        if isinstance(self.said, Fault):
            raise self.said
        return self.said

    def refused(self) -> str:
        with pytest.raises(Fault) as why:
            self.result()
        return why.value.kind


class Owner(Peer):
    """The owner of a whole driver process, whose calls are taken in the order it makes them."""

    def __init__(self, root: Path) -> None:
        super().__init__()
        self.shapes: Any = None
        self.asked: dict[str | int, Asked] = {}
        plugin = {"id": "scripted", "root": str(root), "format": "0", "object": "x:y"}
        started = {"pid": os.getpid(), "started": "2026-01-01T00:00:00Z"}
        hello = {"protocol": "1", "owner": started, "plugin": plugin}
        self.harness = Harness(cast("Any", self), Hello.read(hello))

    def start(self, method: str, **said: Any) -> Asked:
        said = runs_here(method, said)
        call = Call(cast("Any", self), method, said, len(self.asked))
        self.asked[call.id] = one = Asked(call)
        try:
            self.harness.serve(call)
        except Fault as why:
            self.settles(call, "error", why)
        return one

    def restores(self, *_said: Any) -> None:
        """Nothing here is long enough to go as a blob."""

    def faulted(self, error: Exception) -> Any:
        fault = error if isinstance(error, Fault) else self.harness.fault(error)
        return _Said(fault)

    def settles(self, call: Call, _kind: str, said: Any) -> None:
        one = self.asked[call.id]
        one.said = said
        one.done.set()


class _Said:
    """A fault as it is, where the owner's end would have its JSON."""

    def __init__(self, fault: Fault) -> None:
        self._fault = fault

    def said(self) -> Fault:
        return self._fault


@pytest.fixture
def package(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    return scripted(tmp_path, monkeypatch)


@pytest.fixture
def owner(package: Path) -> Generator[Owner]:
    with serving(package):
        one = Owner(package)
        yield one
        for id_ in ("s1", "s2"):
            one.start("session.close", session_id=id_).result()


class Gate:
    """A step of the work held up until the test lets it go on."""

    def __init__(self) -> None:
        self.reached, self.open = threading.Event(), threading.Event()

    def __call__(self) -> None:
        self.reached.set()
        assert self.open.wait(SOON)


def _turn(turn_id: str, prompt: str) -> dict[str, Any]:
    return {"session_id": "s1", "turn_id": turn_id, "prompt": prompt, "hooks": []}


def test_the_id_of_a_session_that_was_closed_is_not_used_again(
    owner: Owner, tmp_path: Path
) -> None:
    assert owner.start("session.open", **opening(tmp_path)).result() == {}
    assert owner.start("session.close", session_id="s1").result() == {}

    assert owner.start("session.open", **opening(tmp_path)).refused() == "Conflict"
    assert owner.start("session.open", **opening(tmp_path, "s2")).result() == {}


def test_a_session_still_being_opened_is_none_yet(
    owner: Owner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    gate, really = Gate(), opening_module.opened

    def slow(*asked: Any) -> Session:
        gate()
        return really(*asked)

    monkeypatch.setattr(opening_module, "opened", slow)
    going = owner.start("session.open", **opening(tmp_path))
    assert gate.reached.wait(SOON)

    assert owner.start("turn.start", **_turn("t1", "hi")).refused() == "NotFound"
    assert owner.start("session.natives", session_id="s1").refused() == "NotFound"
    gate.open.set()
    assert going.result() == {}
    assert owner.start("turn.start", **_turn("t1", "hi")).result()["text"] == "did: hi"


def test_a_session_opened_after_it_was_given_up_is_closed(
    owner: Owner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    gate, really = Gate(), opening_module.opened
    made: list[Session] = []
    closed: list[Session] = []
    closes = Session.closes

    def late(*asked: Any) -> Session:
        made.append(really(*asked))
        gate()
        return made[0]

    def closing(session: Session) -> None:
        closed.append(session)
        closes(session)

    monkeypatch.setattr(opening_module, "opened", late)
    monkeypatch.setattr(Session, "closes", closing)
    going = owner.start("session.open", **opening(tmp_path))
    assert gate.reached.wait(SOON)
    going.call.cancelled.set()
    gate.open.set()

    assert going.refused() == "Cancelled"
    assert closed == made
    assert owner.start("session.natives", session_id="s1").refused() == "NotFound"


def test_a_copy_made_after_it_was_given_up_is_taken_away(
    owner: Owner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert owner.start("session.open", **opening(tmp_path)).result() == {}
    gate, copy = Gate(), tmp_path / "copy"
    left = threading.Event()

    def keeps(_session: Session, _under: Path) -> dict[str, Any]:
        gate()
        copy.mkdir()
        (copy / "said").write_text("alpha")
        left.set()
        return {"at": str(copy), "session": "one"}

    monkeypatch.setattr(Session, "keeps", keeps)
    asked = {"session_id": "s1", "sessions": str(tmp_path)}
    going = owner.start("session.keep", **asked)
    assert gate.reached.wait(SOON)
    going.call.cancelled.set()
    assert going.refused() == "Cancelled"
    gate.open.set()

    assert left.wait(SOON)
    for _ in range(200):
        if not copy.exists():
            break
        threading.Event().wait(0.05)
    assert not copy.exists()


def test_words_are_put_in_one_after_another(
    owner: Owner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert owner.start("session.open", **opening(tmp_path)).result() == {}
    gate = Gate()
    put: list[str] = []

    def steered(_turn: Turn, text: str) -> None:
        if text == "first":
            gate()
        put.append(text)

    monkeypatch.setattr(Turn, "steered", steered)
    going = owner.start("turn.start", **_turn("t1", steps(["wait"])))
    word = {"session_id": "s1", "turn_id": "t1"}
    first = owner.start("turn.steer", **word, text="first")
    assert gate.reached.wait(SOON)
    second = owner.start("turn.steer", **word, text="second")

    assert not second.done.wait(0.5)
    gate.open.set()
    assert (first.result(), second.result()) == ({}, {})
    assert put == ["first", "second"]
    going.call.cancelled.set()
    assert going.refused() == "Cancelled"


def test_a_harness_that_takes_no_word_is_sent_none(
    package: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lacking(package, "steering")
    put: list[str] = []

    def steered(_turn: Turn, text: str) -> None:
        put.append(text)

    monkeypatch.setattr(Turn, "steered", steered)
    with serving(package):
        owner = Owner(package)
        assert owner.start("session.open", **opening(tmp_path)).result() == {}
        going = owner.start("turn.start", **_turn("t1", steps(["wait"])))
        word = {"session_id": "s1", "turn_id": "t1", "text": "more"}

        assert owner.start("turn.steer", **word).refused() == "UnsupportedOperation"
        assert put == []
        going.call.cancelled.set()
        assert going.refused() == "Cancelled"
        assert owner.start("session.close", session_id="s1").result() == {}
