"""`hmz.daemon.sessions`: one session's queue of what it is sent, and writes carried out once."""

from __future__ import annotations

import gc
import json
import secrets
import threading
import time
import weakref
from typing import Any
from unittest import mock

import pytest

from hmz.daemon import sessions
from hmz.daemon._internal.rpc import RpcError, Untaken
from hmz.daemon.sessions import Idems, Outgoing, Session
from tests.support import held


def _line(said: dict[str, Any]) -> bytes:
    return json.dumps(said, separators=(",", ":")).encode() + b"\n"


def _told(sub: str, size: int = 0) -> bytes:
    return _line(
        {
            "jsonrpc": "2.0",
            "method": "epic.event",
            "params": {"sub": sub, "message": {"text": "x" * size}},
        }
    )


def _answer(ident: int) -> bytes:
    return _line({"jsonrpc": "2.0", "id": ident, "result": {}})


class _Pipe:
    """A pipe whose writes wait until it is let write, and are kept."""

    def __init__(self) -> None:
        self.wrote: list[bytes] = []
        self.flowing = threading.Event()
        self.closed = threading.Event()

    def recv(self, size: int) -> bytes:
        del size
        return b""

    def sendall(self, data: bytes) -> None:
        self.flowing.wait(5)
        self.wrote.append(data)

    def close(self) -> None:
        self.closed.set()


def test_what_is_queued_is_written_in_order() -> None:
    pipe = _Pipe()
    out = Outgoing(pipe, mock.Mock())
    pipe.flowing.set()
    out.sendall(_answer(1))
    out.sendall(_told("s1"))
    out.flush_then_close()

    assert pipe.closed.wait(5)
    assert pipe.wrote == [_answer(1), _told("s1")]


def test_a_session_too_far_behind_keeps_its_answers_and_drops_what_it_was_told(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(sessions, "BEHIND", 1000)
    pipe = _Pipe()
    behind = mock.Mock()
    called = threading.Event()
    behind.side_effect = called.set
    out = Outgoing(pipe, behind)
    out.sendall(_answer(0))  # being written while the rest wait
    out.sendall(_told("s1", 400))
    out.sendall(_answer(1))
    out.sendall(_told("s1", 400))
    assert called.wait(5)
    behind.assert_called_once()
    pipe.flowing.set()
    out.flush_then_close()

    assert pipe.closed.wait(5)
    assert pipe.wrote == [_answer(0), _answer(1)]


def _gone(sub: str) -> bytes:
    return _line(
        {
            "jsonrpc": "2.0",
            "method": "epic.event",
            "params": {
                "sub": sub,
                "message": {"type": "gone", "why": "too far behind; attach again"},
            },
        }
    )


def _notices_gone(sub: str) -> bytes:
    return _line(
        {
            "jsonrpc": "2.0",
            "method": "notices.event",
            "params": {"sub": sub, "gone": "too far behind; subscribe again"},
        }
    )


def test_what_ended_a_subscription_and_was_dropped_is_sent_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(sessions, "BEHIND", 1000)
    pipe = _Pipe()
    out = Outgoing(pipe, lambda: out.again())  # noqa: PLW0108 -- made after
    out.sendall(_answer(0))  # being written while the rest wait
    # Ended for an earlier fall behind, and not written yet when the session falls again.
    out.sendall(_gone("s1"))
    out.sendall(_notices_gone("s2"))
    out.sendall(_told("s3", 1200))
    pipe.flowing.set()
    out.flush_then_close()

    assert pipe.closed.wait(5)
    assert pipe.wrote == [_answer(0), _gone("s1"), _notices_gone("s2")]


class _Peer:
    """What a session notifies with, a line as `hmz.rpc` writes it, into its queue."""

    def __init__(self, out: Outgoing) -> None:
        self.out = out
        self.closed = False

    def notify(self, method: str, params: dict[str, Any]) -> None:
        self.out.sendall(_line({"jsonrpc": "2.0", "method": method, "params": params}))


def test_a_subscription_ended_for_falling_behind_is_told_so_after_another_fall(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A page whose epic subscription went quiet with no `gone` (#897).

    Its session falls behind and the subscription is ended; before its `gone` is written, one
    attached meanwhile fills the queue again, and that fall drops the `gone`.
    """
    from hmz.daemon.hosts import Subscription

    monkeypatch.setattr(sessions, "BEHIND", 1000)
    pipe = _Pipe()
    behind = threading.Semaphore(0)

    def falls() -> None:
        session.behind()
        behind.release()

    out = Outgoing(pipe, falls)
    session = Session(out, device="local")
    session.peer = _Peer(out)  # pyright: ignore[reportAttributeAccessIssue]
    out.sendall(
        _answer(0)
    )  # being written while the rest wait, to a page reading slowly
    first = Subscription(session, "s1", mock.Mock(), figures=False)
    session.subs["s1"] = first
    first.opened()
    first.told({"type": "event", "seq": 1, "text": "x" * 1200})
    assert behind.acquire(timeout=5)
    assert first.gone
    second = Subscription(session, "s2", mock.Mock(), figures=False)
    session.subs["s2"] = second
    second.opened()
    second.told({"type": "event", "seq": 1, "text": "x" * 1200})
    assert behind.acquire(timeout=5)
    pipe.flowing.set()
    out.flush_then_close()

    assert pipe.closed.wait(5)
    ended = [json.loads(one)["params"]["sub"] for one in pipe.wrote if b'"gone"' in one]
    assert ended == ["s1", "s2"]


def test_a_closed_queue_takes_nothing() -> None:
    pipe = _Pipe()
    out = Outgoing(pipe, mock.Mock())
    out.close()

    assert pipe.closed.is_set()
    # Taken none of, which its peer says apart from a line lost on its way.
    with pytest.raises(Untaken, match="closed"):
        out.sendall(_answer(1))


def test_falling_behind_ends_every_subscription_of_the_session() -> None:
    out = mock.Mock(ended=set())
    session = Session(out, device="local")
    session.peer = mock.Mock()
    epic = mock.Mock()
    session.subs["s1"] = epic
    session.notices.add("s2")

    session.behind()

    epic.end.assert_called_once_with("too far behind; attach again")
    session.peer.notify.assert_called_once_with(
        "notices.event", {"sub": "s2", "gone": "too far behind; subscribe again"}
    )
    assert out.ended == {"s2"}


def test_a_session_names_its_subscriptions_afresh() -> None:
    session = Session(mock.Mock(), device="laptop", identity="i" * 32)
    assert (session.device, session.trusted) == ("laptop", False)
    assert [session.named(), session.named()] == ["s1", "s2"]


def test_a_write_is_carried_out_once_per_device_and_key() -> None:
    idems = Idems()
    doing = mock.Mock(return_value={"run": 1})

    assert idems.once("d", "k", "epic.start", doing) == {"run": 1}
    assert idems.once("d", "k", "epic.start", doing) == {"run": 1}
    assert idems.once("e", "k", "epic.start", doing) == {"run": 1}
    assert doing.call_count == 2


def test_a_refusal_is_kept_as_the_answer() -> None:
    idems = Idems()
    doing = mock.Mock(side_effect=RpcError(409, "no"))

    for _ in range(2):
        with pytest.raises(RpcError, match="no"):
            idems.once("d", "k", "epic.say", doing)
    assert doing.call_count == 1


def test_a_key_used_for_another_method_is_refused() -> None:
    idems = Idems()
    idems.once("d", "k", "epic.say", dict)

    with pytest.raises(RpcError, match="used for another method") as refused:
        idems.once("d", "k", "epic.stop", dict)
    assert refused.value.code == 409


def test_an_answer_is_kept_ten_minutes() -> None:
    now = [0.0]
    idems = Idems(clock=lambda: now[0])
    doing = mock.Mock(return_value={})
    idems.once("d", "k", "epic.say", doing)
    now[0] = 601.0
    idems.once("d", "k", "epic.say", doing)

    assert doing.call_count == 2


def test_a_line_written_is_held_no_longer_by_the_writer() -> None:
    marker = secrets.token_hex(24).encode()
    writers: list[int] = []
    written = threading.Event()

    class Writing(_Pipe):
        """A pipe that keeps how long each line was, never the line."""

        def sendall(self, data: bytes) -> None:
            writers.append(threading.get_ident())
            self.wrote.append(b"x" * len(data))
            written.set()

    out = Outgoing(Writing(), mock.Mock())
    out.sendall(_line({"jsonrpc": "2.0", "id": 1, "result": {"text": marker.decode()}}))
    assert written.wait(5)
    deadline = time.monotonic() + 5
    while (found := held.in_thread(writers[0], marker)) and time.monotonic() < deadline:
        time.sleep(0.01)
    assert found == []
    out.close()


class _RefusalError(RpcError):
    """A refusal of the test's own, which a weak reference can follow."""


class _Local:
    """What a frame the refusal was raised through holds."""


def test_a_refusal_is_kept_as_its_words_and_nothing_it_was_raised_with() -> None:
    idems = Idems()
    followed: list[weakref.ref[object]] = []

    def doing() -> object:
        local = _Local()
        refusal = _RefusalError(409, "no", {"why": "taken"})
        followed.extend((weakref.ref(local), weakref.ref(refusal)))
        raise refusal

    with pytest.raises(_RefusalError):
        idems.once("d", "k", "epic.start", doing)
    gc.collect()
    assert [one() for one in followed] == [None, None]
    with pytest.raises(RpcError) as again:
        idems.once("d", "k", "epic.start", doing)
    assert type(again.value) is RpcError
    assert (again.value.code, again.value.message, again.value.data) == (
        409,
        "no",
        {"why": "taken"},
    )


def test_a_failure_nobody_anticipated_is_answered_again_as_it_was_answered() -> None:
    idems = Idems()
    doing = mock.Mock(side_effect=ValueError("boom"))

    with pytest.raises(ValueError, match="boom"):
        idems.once("d", "k", "epic.say", doing)
    with pytest.raises(RpcError) as again:
        idems.once("d", "k", "epic.say", doing)
    assert (again.value.code, again.value.message) == (
        -32603,
        "Something went wrong here: boom",
    )
    assert doing.call_count == 1


class _Halt(BaseException):
    """What cuts a write short that is no exception, as an exit or an interrupt is."""


def test_a_write_cut_short_is_answered_minus_32603_and_no_repeat_waits_for_ever() -> (
    None
):
    idems = Idems()
    doing = mock.Mock(side_effect=_Halt())
    answered: list[tuple[int, str]] = []

    def repeats() -> None:
        try:
            idems.once("d", "k", "epic.say", doing)
        except RpcError as why:
            answered.append((int(why.code), why.message))

    with pytest.raises(_Halt):
        idems.once("d", "k", "epic.say", doing)
    # On a thread of its own: a repeat waiting for ever holds up nothing but itself.
    repeat = threading.Thread(target=repeats, daemon=True)
    repeat.start()
    repeat.join(5)

    assert answered == [(-32603, "Something went wrong here: _Halt")]
    assert doing.call_count == 1
