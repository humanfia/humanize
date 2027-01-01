"""One end of a driver process's conversation, against another end in the same process.

As far as they are the wire's and no driver's.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import random
import threading
import time
from importlib.resources import files
from typing import IO, TYPE_CHECKING, Any, cast

import pytest

from hmz.drivers._internal import peer as peers
from hmz.drivers._internal.peer import Call, Cancelled, LostError, Peer
from hmz.drivers._internal.wire import CANCELLED, Fault, Shapes

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping

HARNESS = Shapes(files("hmz.drivers._internal").joinpath("shapes.json"))


class Driver:
    """Does what the prompt of a `turn.start` says."""

    def __init__(self) -> None:
        self.peer: Peer
        self.heard: list[str] = []

    def serve(self, call: Call) -> None:
        self.heard.append(call.method)
        if call.method == "session.close":
            call.answers({})
        elif call.method == "process.output":
            call.taken()
        else:
            call.runs(lambda params: self.turned(call, params["prompt"]))

    def turned(self, call: Call, prompt: str) -> Mapping[str, Any]:
        does, _, rest = prompt.partition(" ")
        if does == "wait":
            assert call.cancelled.wait(10)
            raise Fault.cancelled()
        if does == "ask":
            moment: dict[str, Any] = {
                "hook": "ask_user",
                "question": rest,
                "options": [],
            }
            answer = self.peer.call("hook.invoke", call.cancelled, moment=moment)
            return {"text": answer["answer"]}
        if does == "raise":
            raise KeyError(rest)
        if does == "tell":
            for n in range(int(rest)):
                self.peer.notify("turn.event", kind="text", text=str(n))
        return {"text": prompt}

    def fault(self, error: Exception) -> Fault:
        return Fault(502, "HarnessError", f"{type(error).__name__}: {error}")


class Owner:
    """Keeps blobs, and hears everything else."""

    def __init__(self) -> None:
        self.told: list[Any] = []
        self.blobs: dict[str, bytearray] = {}
        self.sizes: dict[str, int] = {}
        self.asked: list[Call] = []
        self.came = threading.Event()

    def serve(self, call: Call) -> None:
        said = call.params
        match call.method:
            case "blob.create":
                blob = f"{len(self.blobs):032x}"
                self.blobs[blob], self.sizes[blob] = bytearray(), said["size"]
                call.answers({"id": blob})
            case "blob.write":
                assert said["offset"] == len(self.blobs[said["blob"]])
                self.blobs[said["blob"]] += base64.b64decode(said["data"])
                call.answers({})
            case "blob.read":
                at = said["offset"]
                some = self.blobs[said["blob"]][at : at + said["length"]]
                call.answers({"data": base64.b64encode(some).decode()})
            case "blob.close":
                del self.blobs[said["blob"]]
                call.answers({})
            case _:
                self.asked.append(call)
                self.came.set()

    def fault(self, error: Exception) -> Fault:
        return Fault(-32603, "InternalError", str(error))


class Overheard:
    """A pipe's reading end, which keeps every line read from it."""

    def __init__(self, reads: IO[bytes]) -> None:
        self._reads = reads
        self.lines: list[bytes] = []

    def readline(self, most: int) -> bytes:
        line = self._reads.readline(most)
        if line:
            self.lines.append(line)
        return line

    def said(self) -> list[dict[str, Any]]:
        return [json.loads(line) for line in self.lines]


class Pair:
    """A driver's end, the owner's, and the pipes between them."""

    def __init__(self) -> None:
        here, there = os.pipe(), os.pipe()
        self.driver, self.owner = Driver(), Owner()
        self.heard = Overheard(os.fdopen(there[0], "rb"))
        self.writes = os.fdopen(here[1], "wb")
        self.inner = Peer(
            os.fdopen(here[0], "rb"), os.fdopen(there[1], "wb"), self.driver
        )
        self.outer = Peer(cast("IO[bytes]", self.heard), self.writes, self.owner)
        self.inner.shapes = HARNESS
        self.driver.peer = self.inner
        self.threads = [
            threading.Thread(target=one.reading, daemon=True)
            for one in (self.inner, self.outer)
        ]
        for one in self.threads:
            one.start()

    def turn(self, prompt: Any, given_up: Cancelled | None = None) -> Any:
        return self.outer.call("turn.start", given_up, prompt=prompt)["text"]

    def ends(self) -> None:
        self.writes.close()
        self.threads[0].join(10)
        assert not self.threads[0].is_alive()


@pytest.fixture
def pair(monkeypatch: pytest.MonkeyPatch) -> Iterator[Pair]:
    # Short enough that a few kilobytes go by blobs.
    monkeypatch.setattr(peers, "LONGEST", 4096)
    monkeypatch.setattr(peers, "_PIECE", 1024)
    pair = Pair()
    yield pair
    pair.ends()


def test_calls_are_answered_in_the_order_they_end(pair: Pair) -> None:
    given_up = Cancelled()
    first: list[Exception] = []

    def waits() -> None:
        try:
            pair.turn("wait", given_up)
        except Fault as why:
            first.append(why)

    waiting = threading.Thread(target=waits)
    waiting.start()

    assert pair.turn("hi") == "hi"
    assert first == []

    given_up.set()
    waiting.join(10)
    assert isinstance(first[0], Fault)
    assert first[0].code == CANCELLED


def test_a_call_within_a_call(pair: Pair) -> None:
    def answers() -> None:
        assert pair.owner.came.wait(10)
        call = pair.owner.asked[0]
        assert call.params["moment"]["question"] == "why?"
        call.answers({"answer": "because"})

    threading.Thread(target=answers).start()

    assert pair.turn("ask why?") == "because"


def test_giving_up_a_call_gives_up_what_it_asked(pair: Pair) -> None:
    given_up = Cancelled()

    def stops() -> None:
        assert pair.owner.came.wait(10)
        given_up.set()
        assert pair.owner.asked[0].cancelled.wait(10)
        pair.owner.asked[0].fails(Fault.cancelled())

    threading.Thread(target=stops).start()

    with pytest.raises(Fault) as refused:
        pair.turn("ask why?", given_up)
    assert refused.value.kind == "Cancelled"


def test_what_is_raised_is_answered(pair: Pair) -> None:
    with pytest.raises(Fault) as refused:
        pair.turn("raise zone")

    assert refused.value.said() == {
        "code": 502,
        "message": "KeyError: 'zone'",
        "data": {"kind": "HarnessError"},
    }


def test_values_of_any_size_arrive_whole(pair: Pair) -> None:
    chance = random.Random(9)  # noqa: S311
    for _ in range(100):
        text = "".join(chance.choices('ab\n"é漢', k=chance.choice([1, 900, 9000])))
        prompt: Any = text
        if len(text.encode()) > 2000:
            kept = f"{chance.randrange(10**9)}"
            pair.owner.blobs[kept] = bytearray(text.encode())
            named = {"id": kept, "size": len(text.encode())}
            sha256 = hashlib.sha256(text.encode()).hexdigest()
            prompt = {"$blob": {**named, "sha256": sha256}}

        said = pair.turn(prompt)

        if isinstance(said, dict):
            said = pair.owner.blobs[said["$blob"]["id"]].decode()
        assert said == text


def test_events_come_in_order_and_before_the_answer(pair: Pair) -> None:

    pair.turn("tell 200")

    read = pair.heard.said()
    assert [one["params"]["text"] for one in read[:-1]] == [str(n) for n in range(200)]
    assert "result" in read[-1]


def test_a_line_too_long_is_refused_and_the_next_one_served(pair: Pair) -> None:

    pair.writes.write(b"x" * 10_000 + b"\n")
    pair.writes.flush()

    assert pair.turn("hi") == "hi"
    assert pair.heard.said()[0]["id"] is None
    assert pair.heard.said()[0]["error"]["data"] == {"kind": "TooLarge"}


@pytest.mark.parametrize(
    ("line", "kind"),
    [
        (b"no json", "ParseError"),
        (b"[]", "InvalidRequest"),
        (b"3", "InvalidRequest"),
        (b'{"id": 99, "method": "a"}', "InvalidRequest"),
        (b'{"jsonrpc": "2.0"}', "InvalidRequest"),
        (b'{"jsonrpc": "2.0", "id": true, "method": "a"}', "InvalidRequest"),
        (
            b'{"jsonrpc": "2.0", "id": 99, "method": "a", "params": []}',
            "InvalidRequest",
        ),
        (b'{"jsonrpc": "2.0", "id": 99, "method": 2}', "InvalidRequest"),
    ],
)
def test_what_is_no_request_is_refused(pair: Pair, line: bytes, kind: str) -> None:

    pair.writes.write(line + b"\n")
    pair.writes.flush()

    assert pair.turn("hi") == "hi"
    assert pair.heard.said()[0]["error"]["data"]["kind"] == kind


def test_the_end_gives_up_every_call(pair: Pair) -> None:
    failed: list[Exception] = []

    def waits() -> None:
        try:
            pair.inner.call("hook.invoke", moment={})
        except LostError as why:
            failed.append(why)

    waiting = threading.Thread(target=waits)
    waiting.start()
    assert pair.owner.came.wait(10)

    pair.ends()
    waiting.join(10)

    assert len(failed) == 1
    with pytest.raises(LostError):
        pair.inner.call("hook.invoke", moment={})


def test_what_is_done_as_it_is_given_up() -> None:
    done: list[int] = []
    given_up = Cancelled()
    given_up.then(lambda: done.append(1))
    given_up.then(lambda: done.append(2))()
    assert not given_up

    given_up.set()
    given_up.set()
    given_up.then(lambda: done.append(3))

    assert given_up
    assert done == [1, 3]


def test_a_second_answer_is_not_sent(pair: Pair) -> None:
    serve = pair.driver.serve

    def twice(call: Call) -> None:
        serve(call)
        call.answers({"text": "again"})
        call.fails(ValueError("again"))

    pair.driver.serve = twice  # type: ignore[method-assign]
    pair.outer.call("session.close")
    time.sleep(0.05)

    assert len(pair.heard.lines) == 1


def test_what_is_taken_is_answered_with_nobody_waiting_for_the_other_end() -> None:
    """Though that reads nothing: what it says is read on."""
    (reads, told), (said, writes) = os.pipe(), os.pipe()
    driver = Driver()
    inner = Peer(os.fdopen(reads, "rb"), os.fdopen(writes, "wb"), driver)
    threading.Thread(target=inner.reading, daemon=True).start()
    # Their answers are more than the pipe holds.
    params: dict[str, Any] = {}
    line = {"jsonrpc": "2.0", "method": "process.output", "params": params}
    with os.fdopen(told, "wb") as tells, os.fdopen(said, "rb") as answers:
        for n in range(5000):
            tells.write(json.dumps({**line, "id": n}).encode() + b"\n")
        tells.flush()
        until = time.monotonic() + 10
        while len(driver.heard) < 5000:
            assert time.monotonic() < until, len(driver.heard)
            time.sleep(0.01)
        ids = [json.loads(answers.readline())["id"] for _ in range(5000)]
    assert ids == list(range(5000))
