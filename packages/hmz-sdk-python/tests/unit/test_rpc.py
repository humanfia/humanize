"""A session as the SDK holds its end of one: its peer, its lines and its hello.

The pipe is held in memory; no daemon is asked.
"""

import errno
import json
import queue
import secrets
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any, NoReturn, cast

import pytest

from hmz.sdk._internal.rpc import (
    LONGEST,
    PROTOCOL,
    Call,
    Closed,
    Code,
    LineError,
    Lines,
    Peer,
    Pipe,
    RpcError,
    Unsent,
    Untaken,
    encode,
    hello,
)
from tests.support import held

type Pipes = Callable[[], tuple[Pipe, Pipe]]
type Received = Callable[[Pipe], dict[str, Any]]


class End:
    """One end of an in-memory pipe: what the other end writes, this one reads."""

    def __init__(self) -> None:
        self.inbox = bytearray()
        self.shut = False
        self.cond = threading.Condition()
        self.other: End = self

    def recv(self, size: int) -> bytes:
        with self.cond:
            self.cond.wait_for(lambda: bool(self.inbox) or self.shut)
            data = bytes(self.inbox[:size])
            del self.inbox[:size]
            return data

    def sendall(self, data: bytes) -> None:
        if self.shut:
            raise OSError("closed")
        with self.other.cond:
            if self.other.shut:
                raise OSError("closed")
            self.other.inbox += data
            self.other.cond.notify_all()

    def close(self) -> None:
        for end in (self, self.other):
            with end.cond:
                end.shut = True
                end.cond.notify_all()


def joined() -> tuple[End, End]:
    one, two = End(), End()
    one.other, two.other = two, one
    return one, two


@pytest.fixture
def pipes() -> Iterator[Callable[[], tuple[Pipe, Pipe]]]:
    made: list[End] = []

    def make() -> tuple[Pipe, Pipe]:
        one, two = joined()
        made.extend((one, two))
        return one, two

    yield make
    for end in made:
        end.close()


@pytest.fixture
def received() -> Callable[[Pipe], dict[str, Any]]:
    """Reads the next line's JSON off a pipe that has no peer on it."""
    lines: dict[int, tuple[Lines, list[bytes]]] = {}

    def receive(pipe: Pipe) -> dict[str, Any]:
        reader, held = lines.setdefault(id(pipe), (Lines(), []))
        while not held:
            data = pipe.recv(1 << 16)
            if not data:
                raise EOFError
            held.extend(reader.feed(data))
        return cast("dict[str, Any]", json.loads(held.pop(0)))

    return receive


def echo(call: Call) -> None:
    if call.id is not None:
        call.answer({"method": call.method, "params": call.params})


def test_a_call_is_answered_with_its_result(pipes: Pipes) -> None:
    near, far = pipes()
    Peer(far, echo)
    peer = Peer(near)
    assert peer.call("a.b", {"x": 1}, timeout=5) == {
        "method": "a.b",
        "params": {"x": 1},
    }
    assert peer.call("a.c", timeout=5) == {"method": "a.c", "params": {}}


def test_a_call_carries_a_fresh_integer_id_and_params_by_name(
    pipes: Pipes, received: Received
) -> None:
    near, far = pipes()
    peer = Peer(near)
    peer.request("a.b", {"x": 1})
    peer.request("a.b")
    first, second = received(far), received(far)
    assert first == {"jsonrpc": "2.0", "id": 1, "method": "a.b", "params": {"x": 1}}
    assert second == {"jsonrpc": "2.0", "id": 2, "method": "a.b"}


def test_answers_settle_the_calls_they_name_in_any_order(
    pipes: Pipes, received: Received
) -> None:
    near, far = pipes()
    peer = Peer(near)
    one, two = peer.request("a"), peer.request("b")
    received(far)
    received(far)
    far.sendall(encode({"jsonrpc": "2.0", "id": two.id, "result": "two"}))
    far.sendall(encode({"jsonrpc": "2.0", "id": 999, "result": "nobody's"}))
    far.sendall(encode({"jsonrpc": "2.0", "id": one.id, "result": "one"}))
    assert one.result(5) == "one"
    assert two.result(5) == "two"


def test_an_error_answer_is_raised_with_its_code_message_and_data(
    pipes: Pipes,
) -> None:
    def refuse(call: Call) -> None:
        call.fail(RpcError(Code.CONFLICT, "Not now.", {"why": "busy"}))

    near, far = pipes()
    Peer(far, refuse)
    with pytest.raises(RpcError) as refused:
        Peer(near).call("a.b", timeout=5)
    assert (refused.value.code, refused.value.message) == (409, "Not now.")
    assert refused.value.data == {"why": "busy"}


def test_either_end_calls_and_notifies(pipes: Pipes) -> None:
    told: list[tuple[str, dict[str, Any]]] = []
    arrived = threading.Event()

    def serve(call: Call) -> None:
        if call.id is None:
            told.append((call.method, call.params))
            arrived.set()
        else:
            call.answer(call.method)

    near, far = pipes()
    one, two = Peer(near, serve), Peer(far, serve)
    assert one.call("to.two", timeout=5) == "to.two"
    assert two.call("to.one", timeout=5) == "to.one"
    two.notify("x.event", {"n": 1})
    assert arrived.wait(5)
    assert told == [("x.event", {"n": 1})]


def test_a_notification_is_sent_without_an_id(pipes: Pipes, received: Received) -> None:
    near, far = pipes()
    Peer(near).notify("x.event", {"n": 1})
    assert received(far) == {"jsonrpc": "2.0", "method": "x.event", "params": {"n": 1}}


def test_a_call_with_no_serve_is_no_method(pipes: Pipes, received: Received) -> None:
    near, far = pipes()
    Peer(near)
    far.sendall(encode({"jsonrpc": "2.0", "id": "q", "method": "nope"}))
    assert received(far) == {
        "jsonrpc": "2.0",
        "id": "q",
        "error": {"code": -32601, "message": "There is no method nope."},
    }


def test_a_call_is_answered_once(pipes: Pipes, received: Received) -> None:
    def twice(call: Call) -> None:
        call.answer(1)
        call.answer(2)
        call.fail(RpcError(400, "No."))

    near, far = pipes()
    Peer(near, twice)
    far.sendall(encode({"jsonrpc": "2.0", "id": 7, "method": "a"}))
    far.sendall(encode({"jsonrpc": "2.0", "id": 8, "method": "a"}))
    assert received(far)["result"] == 1
    assert received(far) == {"jsonrpc": "2.0", "id": 8, "result": 1}


def line(payload: bytes) -> bytes:
    return payload + b"\n"


@pytest.mark.parametrize(
    ("payload", "code"),
    [
        (b"{not json", -32700),
        (b"", -32700),
        (b"\xff\xfe", -32700),
        (b"[]", -32600),
        (b'[{"jsonrpc": "2.0", "id": 1, "method": "a"}]', -32600),
        (b"3", -32600),
        (b'{"id": 1, "method": "a"}', -32600),
        (b'{"jsonrpc": "2.0", "id": true, "method": "a"}', -32600),
        (b'{"jsonrpc": "2.0", "id": 1.5, "method": "a"}', -32600),
        (b'{"jsonrpc": "2.0"}', -32600),
    ],
)
def test_what_is_not_a_request_is_refused_with_no_id(
    pipes: Pipes, received: Received, payload: bytes, code: int
) -> None:
    near, far = pipes()
    Peer(near, echo)
    far.sendall(line(payload))
    answer = received(far)
    assert answer["id"] is None
    assert answer["error"]["code"] == code
    if code == -32700:
        assert answer["error"]["message"] == "Send JSON."


def test_params_by_position_are_refused_with_the_calls_id(
    pipes: Pipes, received: Received
) -> None:
    near, far = pipes()
    Peer(near, echo)
    far.sendall(encode({"jsonrpc": "2.0", "id": 3, "method": "a", "params": [1]}))
    answer = received(far)
    assert (answer["id"], answer["error"]["code"]) == (3, -32600)


def test_an_id_still_in_use_is_refused(pipes: Pipes, received: Received) -> None:
    held: list[Call] = []
    near, far = pipes()
    Peer(near, held.append)
    far.sendall(encode({"jsonrpc": "2.0", "id": 1, "method": "a"}))
    far.sendall(encode({"jsonrpc": "2.0", "id": 1, "method": "b"}))
    answer = received(far)
    assert (answer["id"], answer["error"]["code"]) == (None, -32600)
    held[0].answer("first")
    assert received(far) == {"jsonrpc": "2.0", "id": 1, "result": "first"}


def test_a_failing_serve_still_answers(pipes: Pipes, received: Received) -> None:
    def broken(call: Call) -> None:
        raise KeyError("x")

    near, far = pipes()
    Peer(near, broken)
    far.sendall(encode({"jsonrpc": "2.0", "id": 1, "method": "a"}))
    error = received(far)["error"]
    assert error["code"] == -32603
    assert error["message"].startswith("Something went wrong here: ")


def test_an_unknown_notification_is_ignored(pipes: Pipes) -> None:
    near, far = pipes()
    Peer(near)
    peer = Peer(far)
    peer.notify("never.heard.of")
    with pytest.raises(RpcError) as refused:
        peer.call("a", timeout=5)
    assert refused.value.code == Code.METHOD_NOT_FOUND


def test_a_timeout_gives_the_call_up_and_asks_the_far_end_to(
    pipes: Pipes, received: Received
) -> None:
    near, far = pipes()
    peer = Peer(near)
    with pytest.raises(TimeoutError):
        peer.call("slow", timeout=0.05)
    call, cancel = received(far), received(far)
    assert cancel == {
        "jsonrpc": "2.0",
        "method": "session.cancel",
        "params": {"id": call["id"]},
    }
    far.sendall(encode({"jsonrpc": "2.0", "id": call["id"], "result": "late"}))
    again = peer.request("again")
    assert received(far)["id"] == again.id != call["id"]
    far.sendall(encode({"jsonrpc": "2.0", "id": again.id, "result": "now"}))
    assert again.result(5) == "now"


def test_cancel_marks_the_call_and_its_handler_answers_cancelled(
    pipes: Pipes,
) -> None:
    def patient(call: Call) -> None:
        def wait() -> None:
            if call.cancelled.wait(5):
                call.fail(RpcError(Code.CANCELLED, "The call was cancelled."))

        threading.Thread(target=wait).start()

    near, far = pipes()
    Peer(far, patient)
    pending = Peer(near).request("slow")
    pending.cancel()
    with pytest.raises(RpcError) as given_up:
        pending.result(5)
    assert given_up.value.code == Code.CANCELLED == -32800


def test_close_fails_every_waiting_call_and_cancels_every_call_served(
    pipes: Pipes,
) -> None:
    held: list[Call] = []
    arrived, closed = threading.Event(), threading.Event()

    def hold(call: Call) -> None:
        held.append(call)
        arrived.set()

    near, far = pipes()
    server = Peer(far, hold, on_close=closed.set)
    client = Peer(near)
    pending = client.request("slow")
    assert arrived.wait(5)
    client.close()
    with pytest.raises(Closed) as went:
        pending.result(5)
    # Sent before the session went: its answer lost, never said unsent.
    assert not isinstance(went.value, Unsent)
    assert server.wait(5)
    assert closed.is_set()
    assert held[0].cancelled.is_set()
    # One made once it had gone was never sent.
    with pytest.raises(Unsent):
        client.call("a")
    with pytest.raises(Closed):
        client.notify("a")
    held[0].answer("nobody hears this")


def test_a_call_its_waiter_cancelled_is_answered_to_nobody_and_the_session_goes_on(
    pipes: Pipes, received: Received
) -> None:
    near, far = pipes()
    told: list[str] = []
    peer = Peer(near, on_close=lambda: told.append("on_close"))
    peer.closing(lambda: told.append("closing"))
    given_up, waiting = peer.request("a"), peer.request("b")
    received(far)
    received(far)
    assert given_up.future.cancel()
    far.sendall(encode({"jsonrpc": "2.0", "id": given_up.id, "result": "late"}))
    far.sendall(encode({"jsonrpc": "2.0", "id": waiting.id, "result": "b"}))
    assert waiting.result(5) == "b"

    given_up, waiting = peer.request("c"), peer.request("d")
    assert given_up.future.cancel()
    peer.close()
    with pytest.raises(Closed):
        waiting.result(5)
    assert told == ["on_close", "closing"]


def test_a_line_longer_than_any_line_may_be_closes_the_session(pipes: Pipes) -> None:
    near, far = pipes()
    peer = Peer(near)
    pending = peer.request("a")
    far.sendall(b" " * (LONGEST + 1))
    assert peer.wait(5)
    with pytest.raises(Closed):
        pending.result(5)


def test_a_result_too_large_to_carry_is_answered_413(
    pipes: Pipes, received: Received
) -> None:
    near, far = pipes()
    Peer(near, lambda call: call.answer("x" * LONGEST))
    far.sendall(encode({"jsonrpc": "2.0", "id": 1, "method": "a"}))
    assert received(far) == {
        "jsonrpc": "2.0",
        "id": 1,
        "error": {
            "code": 413,
            "message": "That is more than an answer here may carry.",
        },
    }


def test_a_call_too_large_to_carry_is_not_sent(pipes: Pipes) -> None:
    near, _ = pipes()
    with pytest.raises(RpcError) as refused:
        Peer(near).request("a", {"x": "x" * LONGEST})
    assert refused.value.code == 413


def test_a_notification_too_large_to_carry_is_dropped(
    pipes: Pipes, received: Received
) -> None:
    near, far = pipes()
    peer = Peer(near)
    peer.notify("big", {"x": "x" * LONGEST})
    peer.notify("small")
    assert received(far)["method"] == "small"


def test_an_error_answer_out_of_shape_is_still_an_error(
    pipes: Pipes, received: Received
) -> None:
    near, far = pipes()
    pending = Peer(near).request("a")
    received(far)
    far.sendall(encode({"jsonrpc": "2.0", "id": pending.id, "error": "bad"}))
    with pytest.raises(RpcError) as refused:
        pending.result(5)
    assert refused.value.code == Code.INTERNAL_ERROR


def test_the_far_end_closing_closes_the_session(pipes: Pipes) -> None:
    near, far = pipes()
    peer = Peer(near)
    far.close()
    assert peer.wait(5)
    assert peer.closed


def test_a_pipe_that_fails_is_why_the_calls_waiting_closed(pipes: Pipes) -> None:
    near, _ = pipes()
    reading = threading.Event()

    class Failing:
        """A pipe whose carrier ends badly, saying why, once a call waits on it."""

        def recv(self, size: int) -> bytes:
            del size
            reading.wait(5)
            raise ConnectionError("ssh: Could not resolve hostname box")

        sendall = near.sendall
        close = near.close

    peer = Peer(Failing())
    pending = peer.request("a")
    reading.set()
    with pytest.raises(Closed) as closed:
        pending.result(5)
    assert str(closed.value.__cause__) == "ssh: Could not resolve hostname box"
    # A call made once it has closed is told the same.
    assert peer.wait(5)
    with pytest.raises(Closed) as later:
        peer.request("b")
    assert str(later.value.__cause__) == "ssh: Could not resolve hostname box"


def test_a_pipe_that_failed_is_why_it_takes_no_more() -> None:
    writing, closed = threading.Event(), threading.Event()

    class Failing:
        """A pipe whose carrier ends badly while a line is being written to it."""

        def recv(self, size: int) -> bytes:
            del size
            writing.wait(5)
            raise ConnectionError("ssh: Could not resolve hostname box")

        def sendall(self, data: bytes) -> None:
            del data
            writing.set()
            closed.wait(5)
            raise BrokenPipeError(errno.EPIPE, "Broken pipe")

        def close(self) -> None:
            closed.set()

    peer = Peer(Failing())
    with pytest.raises(Closed) as refused:
        peer.request("a")
    assert str(refused.value.__cause__) == "ssh: Could not resolve hostname box"


def test_closing_is_told_once_to_each_callback_and_at_once_after_it(
    pipes: Pipes,
) -> None:
    near, _ = pipes()
    told: list[str] = []
    peer = Peer(near, on_close=lambda: told.append("on_close"))
    peer.closing(lambda: told.append("first"))
    peer.close()
    peer.close()
    peer.closing(lambda: told.append("late"))
    assert told == ["on_close", "first", "late"]


def test_json_written_is_utf8_without_escapes(pipes: Pipes) -> None:
    near, far = pipes()
    Peer(near).notify("x", {"name": "日本"})
    data = far.recv(1 << 16)
    assert data.endswith(b"\n")
    assert json.loads(data) == {
        "jsonrpc": "2.0",
        "method": "x",
        "params": {"name": "日本"},
    }
    assert "日本".encode() in data


def test_nan_is_read_as_no_json_and_written_as_its_text(
    pipes: Pipes, received: Received
) -> None:
    near, far = pipes()
    Peer(near, lambda call: call.answer(float("nan")))
    far.sendall(
        line(b'{"jsonrpc": "2.0", "id": 1, "method": "a", "params": {"n": NaN}}')
    )
    assert received(far)["error"]["code"] == -32700
    far.sendall(encode({"jsonrpc": "2.0", "id": 2, "method": "a"}))
    assert received(far)["result"] == "NaN"


def test_a_result_json_cannot_hold_is_still_answered(
    pipes: Pipes, received: Received
) -> None:
    near, far = pipes()
    Peer(near, lambda call: call.answer({(1, 2): "tuple key"}))
    far.sendall(encode({"jsonrpc": "2.0", "id": 1, "method": "a"}))
    answer = received(far)
    assert (answer["id"], answer["error"]["code"]) == (1, -32603)


def test_lines_whole_ahead_of_one_too_long_are_still_handed_out(
    pipes: Pipes,
) -> None:
    served: list[str] = []
    near, far = pipes()
    peer = Peer(near, lambda call: served.append(call.method))
    far.sendall(encode({"jsonrpc": "2.0", "method": "first"}) + b" " * (LONGEST + 1))
    assert peer.wait(5)
    assert served == ["first"]


def _quoted() -> tuple[str, bytes]:
    """A text, and what it is as JSON writes it inside a line: a quote in it is escaped there.

    So the text, which the caller holds and passes, never holds what is looked for; only a line
    written from it does.
    """
    token = secrets.token_hex(12)
    text = f'{token}"{token}'
    return text, json.dumps(text)[1:-1].encode()


def _gone(ident: int, marker: bytes) -> list[str]:
    """What still holds `marker` in thread `ident`, once whatever holds it in passing is past."""
    deadline = time.monotonic() + 5
    while (found := held.in_thread(ident, marker)) and time.monotonic() < deadline:
        time.sleep(0.01)
    return found


def test_a_line_handed_on_is_held_no_longer_by_the_reader() -> None:
    text, marker = _quoted()
    lines: queue.Queue[bytes] = queue.Queue()
    readers: list[int] = []
    handed = threading.Event()

    class Reading:
        """A pipe read off a queue, which says which thread reads it."""

        def recv(self, size: int) -> bytes:
            del size
            readers.append(threading.get_ident())
            return lines.get()

        def sendall(self, data: bytes) -> None:
            del data

        def close(self) -> None:
            lines.put(b"")

    peer = Peer(Reading(), lambda call: handed.set())
    lines.put(encode({"jsonrpc": "2.0", "method": "told", "params": {"text": text}}))
    assert handed.wait(5)
    assert _gone(readers[0], marker) == []
    peer.close()


def _broken() -> NoReturn:
    """What a carrier that takes no more raises."""
    raise BrokenPipeError(errno.EPIPE, "Broken pipe")


def _as_it_is(failed: OSError) -> OSError:
    return failed


def _wrapped(failed: OSError) -> OSError:
    return ConnectionError(failed)


def _wrapped_with_its_number(failed: OSError) -> OSError:
    return ConnectionError(errno.EPIPE, failed)


@pytest.mark.parametrize("carried", [_as_it_is, _wrapped, _wrapped_with_its_number])
@pytest.mark.parametrize("send", [Peer.request, Peer.notify])
def test_a_message_that_cannot_be_sent_keeps_no_copy_of_its_line(
    send: Callable[[Peer, str, dict[str, Any]], object],
    carried: Callable[[OSError], OSError],
) -> None:
    text, marker = _quoted()
    shut = threading.Event()

    class Broken:
        """A pipe whose carrier takes no more, the line it was given in its own frame."""

        def recv(self, size: int) -> bytes:
            del size
            shut.wait(5)
            return b""

        def sendall(self, data: bytes) -> None:
            try:
                _broken()
            except BrokenPipeError as failed:
                # Raised as it is, or wrapped, as a carrier over another may: what failed holds
                # this frame.
                raise carried(failed) from None

        def close(self) -> None:
            shut.set()

    # This test's own frame holds the text it asked with: it is not looked in.
    asking = test_a_message_that_cannot_be_sent_keeps_no_copy_of_its_line.__code__
    peer = Peer(Broken())
    with pytest.raises(Closed) as refused:
        send(peer, "say", {"text": text})
    assert (
        held.in_error(refused.value, marker, skip=lambda one: one.f_code is asking)
        == []
    )
    # What the carrier said is said all the same.
    assert "[Errno 32] Broken pipe" in str(refused.value.__cause__)


@pytest.mark.parametrize("send", [Peer.request, Peer.notify])
def test_a_message_on_a_closed_session_keeps_no_copy_of_its_line(
    send: Callable[[Peer, str, dict[str, Any]], object], pipes: Pipes
) -> None:
    text, marker = _quoted()
    near, _ = pipes()
    peer = Peer(near)
    peer.close()
    # This test's own frame holds the text it asked with: it is not looked in.
    asking = test_a_message_on_a_closed_session_keeps_no_copy_of_its_line.__code__
    with pytest.raises(Closed) as refused:
        send(peer, "say", {"text": text})
    assert (
        held.in_error(refused.value, marker, skip=lambda one: one.f_code is asking)
        == []
    )


def test_a_call_holding_text_that_is_not_utf8_is_refused_keeping_none_of_it(
    pipes: Pipes,
) -> None:
    text, marker = _quoted()
    near, _ = pipes()
    # This test's own frame holds the text it asked with: it is not looked in.
    asking = (
        test_a_call_holding_text_that_is_not_utf8_is_refused_keeping_none_of_it.__code__
    )
    with pytest.raises(ValueError, match="not UTF-8") as refused:
        Peer(near).request("say", {"text": text + "\udcff"})
    assert (
        held.in_error(refused.value, marker, skip=lambda one: one.f_code is asking)
        == []
    )


def test_a_call_too_large_to_carry_is_refused_keeping_none_of_its_line(
    pipes: Pipes,
) -> None:
    text, marker = _quoted()
    near, _ = pipes()
    # This test's own frame holds the text it asked with: it is not looked in.
    asking = test_a_call_too_large_to_carry_is_refused_keeping_none_of_its_line.__code__
    with pytest.raises(RpcError) as refused:
        Peer(near).request("say", {"text": text + " " * LONGEST})
    assert refused.value.code == Code.TOO_LARGE
    assert (
        held.in_error(refused.value, marker, skip=lambda one: one.f_code is asking)
        == []
    )


def test_why_the_pipe_failed_is_kept_as_its_words_and_nothing_being_read() -> None:
    text, marker = _quoted()

    class Failing:
        """A pipe that fails as it reads, its own frame holding a line it was reading."""

        def recv(self, size: int) -> bytes:
            del size
            # Held here as it raises, as by a pipe partway through a read.
            _reading = encode({"jsonrpc": "2.0", "method": "told", "params": text})
            raise ConnectionResetError(errno.ECONNRESET, "reset")

        def sendall(self, data: bytes) -> None:
            del data

        def close(self) -> None:
            pass

    # This test's own frame holds the text the pipe read: it is not looked in.
    asking = (
        test_why_the_pipe_failed_is_kept_as_its_words_and_nothing_being_read.__code__
    )
    peer = Peer(Failing())
    assert peer.wait(5)
    with pytest.raises(Closed) as refused:
        peer.request("say")
    assert (
        held.in_error(refused.value, marker, skip=lambda one: one.f_code is asking)
        == []
    )
    # What the carrier said is said all the same.
    assert str(refused.value.__cause__) == f"[Errno {errno.ECONNRESET}] reset"


def test_a_line_its_pipe_took_none_of_is_unsent_and_never_lost(pipes: Pipes) -> None:
    near, _ = pipes()

    class _Shut:
        """A pipe that reads on, and takes no more lines: closed before it took this one."""

        def recv(self, size: int, /) -> bytes:
            return near.recv(size)

        def sendall(self, data: bytes, /) -> None:
            del data
            raise Untaken("the session has closed")

        def close(self) -> None:
            near.close()

    peer = Peer(cast("Pipe", _Shut()))
    with pytest.raises(Unsent):
        peer.call("a", timeout=5)
    # A pipe that takes no more is the session's end.
    assert peer.closed


def test_a_call_whose_session_closed_as_it_waited_its_turn_to_write_is_unsent(
    pipes: Pipes,
) -> None:
    near, _ = pipes()
    writing, let_go = threading.Event(), threading.Event()

    class _Slow:
        """A pipe whose first line takes until it is let go; once closed, it takes no more."""

        def __init__(self) -> None:
            self.shut = False

        def recv(self, size: int, /) -> bytes:
            return near.recv(size)

        def sendall(self, data: bytes, /) -> None:
            del data
            if self.shut:
                raise BrokenPipeError(errno.EPIPE, "closed")
            writing.set()
            assert let_go.wait(5)

        def close(self) -> None:
            self.shut = True
            near.close()

    peer = Peer(cast("Pipe", _Slow()))
    first = threading.Thread(target=peer.notify, args=("first",), daemon=True)
    first.start()
    assert writing.wait(5)
    said: list[BaseException] = []

    def second() -> None:
        try:
            peer.request("second")
        except Closed as why:
            said.append(why)

    waiting = threading.Thread(target=second, daemon=True)
    waiting.start()
    # Its turn to write behind the first line's, which the pipe is still taking.
    time.sleep(0.1)
    peer.close()
    let_go.set()
    waiting.join(5)
    first.join(5)
    assert len(said) == 1
    assert isinstance(said[0], Unsent)


def test_non_ascii_is_written_as_itself_and_other_values_as_text() -> None:
    line = encode({"name": "日本", "path": Path("/tmp/x")})
    assert "日本".encode() in line
    assert json.loads(line) == {"name": "日本", "path": "/tmp/x"}


def test_a_float_that_is_not_finite_is_written_as_its_text() -> None:
    line = encode(
        {"at": Path("/x"), "n": [float("nan"), float("inf")], "d": {"m": -float("inf")}}
    )
    assert json.loads(line, parse_constant=pytest.fail) == {
        "at": "/x",
        "n": ["NaN", "Infinity"],
        "d": {"m": "-Infinity"},
    }


def test_a_cycle_is_still_not_encoded() -> None:
    cycle: dict[str, object] = {"n": float("nan")}
    cycle["self"] = cycle
    with pytest.raises(ValueError, match="Circular"):
        encode(cycle)


def test_an_empty_line_is_handed_out_as_it_is() -> None:
    assert Lines().feed(b"\n{}\n") == [b"", b"{}"]


def test_the_longest_line_is_accepted() -> None:
    lines = Lines()
    assert lines.feed(b" " * LONGEST) == []
    assert lines.feed(b"\n") == [b" " * LONGEST]


def test_a_longer_line_is_refused_after_the_lines_ahead_of_it() -> None:
    with pytest.raises(LineError) as refused:
        Lines().feed(b"{}\n" + b" " * (LONGEST + 1) + b"\n")
    assert refused.value.whole == [b"{}"]


def test_a_longer_line_is_refused_before_its_line_feed_arrives() -> None:
    lines = Lines()
    assert lines.feed(b" " * LONGEST) == []
    with pytest.raises(LineError):
        lines.feed(b" ")


def test_a_line_longer_than_a_reader_accepts_is_not_encoded() -> None:
    with pytest.raises(LineError):
        encode({"a": "x" * LONGEST})


def test_hello_says_the_protocol_and_the_client_and_asks_for_the_newest_only_where_told(
    pipes: Pipes,
) -> None:
    said: list[tuple[str, dict[str, Any]]] = []

    def serve(call: Call) -> None:
        said.append((call.method, call.params))
        call.answer({"daemon_id": "d", "protocol": PROTOCOL})

    near, far = pipes()
    Peer(far, serve)
    client = Peer(near)
    answered = hello(client, "laptop", "tui", timeout=5)
    hello(client, "laptop", "cli", timeout=5, newest=True)

    assert answered == {"daemon_id": "d", "protocol": PROTOCOL}
    assert said == [
        (
            "session.hello",
            {"protocol": PROTOCOL, "client": {"name": "laptop", "kind": "tui"}},
        ),
        (
            "session.hello",
            {
                "protocol": PROTOCOL,
                "client": {"name": "laptop", "kind": "cli"},
                "newest": True,
            },
        ),
    ]
