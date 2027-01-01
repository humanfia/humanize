"""One end of the conversation a driver process has with whoever started it.

Either end calls the other, over a line of JSON a message. A :class:`Peer` reads on one thread and
hands each call to its server there, in the order they arrived, so a server knows of a call before
it is told anything of it; what takes time the server has carried out on a thread of the call's own
(:meth:`Call.runs`). Everything here may be called from any thread.

A call given up on is still answered, once: the other end is told by `rpc.cancel`, and says whether
it stopped or had done the work already.
"""

from __future__ import annotations

import base64
import contextlib
import json
import logging
import threading
from concurrent.futures import Future
from queue import SimpleQueue
from typing import IO, TYPE_CHECKING, Any, Protocol, cast

from hmz.drivers._internal.wire import (
    INTERNAL,
    INVALID_REQUEST,
    PARSE,
    TOO_LARGE,
    Fault,
    Shapes,
    bytes_of,
    encode,
    fit,
    named,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from hmz.drivers._internal.wire import Moved, Shape

__all__ = ["LONGEST", "Call", "Cancelled", "LostError", "Peer", "Serve"]

#: The longest line, its line feed included.
LONGEST = 16_777_216
#: How much of a blob one call carries, which is well within a line in base64.
_PIECE = 8 << 20
#: How long what is written later is still written, once nothing more is read.
_LAST_SECONDS = 5

_log = logging.getLogger(__name__)


class LostError(Exception):
    """The conversation ended before a call was answered."""


class Cancelled:
    """Whether something was given up, and what is to be done as it is."""

    def __init__(self) -> None:
        self._set = threading.Event()
        self._lock = threading.Lock()
        self._then: list[Callable[[], None]] = []

    def __bool__(self) -> bool:
        return self._set.is_set()

    def set(self) -> None:
        with self._lock:
            self._set.set()
            then, self._then = self._then, []
        for one in then:
            one()

    def wait(self, timeout: float | None = None) -> bool:
        return self._set.wait(timeout)

    def then(self, does: Callable[[], None]) -> Callable[[], None]:
        """Has something done as this is given up, at once where it was already.

        Returns:
          What takes that back.
        """
        with self._lock:
            if not self._set.is_set():
                self._then.append(does)
                return lambda: self._forgets(does)
        does()
        return lambda: None

    def _forgets(self, does: Callable[[], None]) -> None:
        with self._lock, contextlib.suppress(ValueError):
            self._then.remove(does)


class Serve(Protocol):
    """What carries out the calls of the other end."""

    def serve(self, call: Call) -> None:
        """Takes a call, on the thread that reads: it answers at once or has the call run."""
        ...

    def fault(self, error: Exception) -> Fault:
        """What a call that raised this is answered with. A :class:`Fault` is not asked about."""
        ...


class Call:
    """A call of the other end's, answered once: the first answer is the one sent.

    Attributes:
      method: What is called.
      params: Its parameters, in which blobs are still named until the call is run.
      id: Its id, which is what the other end knows it by.
      cancelled: Set once the other end gives it up, or is gone.
    """

    def __init__(
        self, peer: Peer, method: str, params: dict[str, Any], id_: str | int
    ) -> None:
        self.method = method
        self.params = params
        self.id = id_
        self.cancelled = Cancelled()
        self._peer = peer

    def runs(self, does: Callable[[dict[str, Any]], Mapping[str, Any]]) -> None:
        """Has the call carried out on a thread of its own, and answered with what that answers.

        Args:
          does: Given the parameters, every blob back in its place.
        """
        threading.Thread(
            target=self._ran, args=(does,), name=f"call-{self.method}", daemon=True
        ).start()

    def _ran(self, does: Callable[[dict[str, Any]], Mapping[str, Any]]) -> None:
        try:
            self._peer.restores(self.params, self._peer.shape(self.method, "params"))
            answer = does(self.params)
        except Exception as error:  # noqa: BLE001 -- whatever it is, the call is answered
            self.fails(error)
        else:
            self.answers(answer)

    def answers(self, result: Mapping[str, Any]) -> None:
        self._peer.settles(self, "result", result)

    def taken(self) -> None:
        """Answers with nothing, and waits for nobody, though the other end read nothing now."""
        self._peer.settles(self, "result", {}, later=True)

    def fails(self, error: Exception) -> None:
        self._peer.settles(self, "error", self._peer.faulted(error).said())


class Peer:
    """One end of a conversation over a pair of pipes."""

    def __init__(self, reads: IO[bytes], writes: IO[bytes], serve: Serve) -> None:
        #: What the contract says of its messages, or None for one that has no blobs.
        self.shapes: Shapes | None = None
        self._reads = reads
        self._writes = writes
        self._serve = serve
        self._writing = threading.Lock()
        self._lock = threading.Lock()
        self._calls = 0
        self._waiting: dict[int, Future[dict[str, Any]]] = {}
        self._serving: dict[str | int, Call] = {}
        self._over = False
        self._reader: threading.Thread | None = None
        #: What is written by a thread of its own, and then None.
        self._later: SimpleQueue[bytes | None] = SimpleQueue()

    def reading(self) -> None:
        """Reads until the other end is gone. By then every call is given up, whoever made it."""
        self._reader = threading.current_thread()
        later = threading.Thread(target=self._writes_later, name="later", daemon=True)
        later.start()
        try:
            while (line := self._line()) is not None:
                self._takes(line)
        finally:
            with self._lock:
                self._over = True
                waiting, self._waiting = self._waiting, {}
                serving = list(self._serving.values())
            for one in waiting.values():
                one.set_exception(LostError("The conversation is over."))
            for call in serving:
                call.cancelled.set()
            self._later.put(None)
            later.join(_LAST_SECONDS)

    def _writes_later(self) -> None:
        while (line := self._later.get()) is not None:
            self._writes_out(line)

    def _line(self) -> bytes | None:
        """The next line that may be read, or None at the end; one with no line feed is none."""
        while True:
            line = self._reads.readline(LONGEST)
            if line.endswith(b"\n"):
                return line
            if len(line) < LONGEST:
                return None
            while line and not line.endswith(b"\n"):
                line = self._reads.readline(LONGEST)
            self._refuses(TOO_LARGE, "TooLarge", "That is longer than a line may be.")

    def _refuses(
        self, code: int, kind: str, message: str, id_: str | int | None = None
    ) -> None:
        self._sends({"id": id_, "error": Fault(code, kind, message).said()})

    def _sends(self, message: Mapping[str, Any]) -> None:
        self._writes_out(encode({"jsonrpc": "2.0", **message}))

    def _writes_out(self, line: bytes) -> None:
        # Where the other end is gone nobody reads it, which the end of the input says too.
        with self._writing, contextlib.suppress(OSError, ValueError):
            self._writes.write(line)
            self._writes.flush()

    def _takes(self, line: bytes) -> None:
        try:
            read: object = json.loads(line)
        except (ValueError, RecursionError):
            return self._refuses(PARSE, "ParseError", "Send JSON.")
        if not isinstance(read, dict):
            return self._refuses(
                INVALID_REQUEST, "InvalidRequest", "Send one request a line."
            )
        said = cast("dict[str, Any]", read)
        none = "That is not a JSON-RPC 2.0 request."
        if said.get("jsonrpc") != "2.0":
            return self._refuses(INVALID_REQUEST, "InvalidRequest", none)
        if "method" in said:
            return self._called(said)
        if "id" not in said or not ("result" in said or "error" in said):
            return self._refuses(INVALID_REQUEST, "InvalidRequest", none)
        id_: object = said["id"]
        with self._lock:
            waiting = self._waiting.pop(id_, None) if isinstance(id_, int) else None
        if waiting is not None:
            waiting.set_result(said)
        return None

    def _called(self, said: dict[str, Any]) -> None:
        none = "That is not a JSON-RPC 2.0 request."
        method, params = said["method"], said.get("params", {})
        id_ = said.get("id")
        # `True` is an int to Python alone.
        if "id" in said and (not isinstance(id_, (str, int)) or isinstance(id_, bool)):
            return self._refuses(INVALID_REQUEST, "InvalidRequest", none)
        if not isinstance(method, str) or not isinstance(params, dict):
            if id_ is not None:
                self._refuses(INVALID_REQUEST, "InvalidRequest", none, id_)
            return None
        params = cast("dict[str, Any]", params)
        if id_ is None:
            if method == "rpc.cancel" and isinstance(params.get("id"), (str, int)):
                with self._lock:
                    given_up = self._serving.get(params["id"])
                if given_up is not None:
                    given_up.cancelled.set()
            return None
        call = Call(self, method, params, id_)
        with self._lock:
            taken = id_ in self._serving
            if not taken:
                self._serving[id_] = call
        if taken:
            busy = "That id is in use by another call."
            return self._refuses(INVALID_REQUEST, "InvalidRequest", busy)
        try:
            self._serve.serve(call)
        except Exception as error:  # noqa: BLE001 -- whatever it is, the call is answered
            call.fails(error)
        return None

    def faulted(self, error: Exception) -> Fault:
        """What a call that raised something is answered with."""
        if isinstance(error, Fault):
            return error
        try:
            return self._serve.fault(error)
        except Exception:  # noqa: BLE001 -- said in the log, and the call is answered
            _log.exception("a failure could not be told")
            said = f"{type(error).__name__}: {error}"
            return Fault(INTERNAL, "InternalError", said)

    def shape(self, method: str, which: str) -> Shape | None:
        if self.shapes is None:
            return None
        if which == "params":
            return self.shapes.params(method)
        return self.shapes.result(method)

    def settles(
        self, call: Call, which: str, said: Mapping[str, Any], *, later: bool = False
    ) -> None:
        """Answers a call, where it was not answered yet.

        Args:
          call: The call.
          which: `result` or `error`.
          said: What that is.
          later: Whether another thread writes it, and this one waits for no room.
        """
        with self._lock:
            if self._serving.get(call.id) is not call:
                return
        shape = self.shape(call.method, "result")
        if which == "error" and self.shapes is not None:
            shape = self.shapes.error()
        try:
            if which == "result":
                line = self._fits({"id": call.id}, which, said, shape)
            else:
                line = self._fits(
                    {"id": call.id}, which, said["data"], shape, error=said
                )
        except (Fault, LostError):
            large = Fault(
                TOO_LARGE, "TooLarge", "That is more than an answer may carry."
            )
            line = encode({"jsonrpc": "2.0", "id": call.id, "error": large.said()})
        # Forgotten before it is said: once the other end reads it, the id may be used again.
        with self._lock:
            if self._serving.get(call.id) is not call:
                return
            del self._serving[call.id]
        if later:
            self._later.put(line)
        else:
            self._writes_out(line)

    def _fits(
        self,
        head: Mapping[str, Any],
        which: str,
        value: Mapping[str, Any],
        shape: Shape | None,
        *,
        error: Mapping[str, Any] | None = None,
    ) -> bytes:
        """The line of a message, what is too large in it written to blobs first."""

        def line(value: Mapping[str, Any]) -> bytes:
            said = value if error is None else {**error, "data": value}
            return encode({"jsonrpc": "2.0", **head, which: said})

        whole = line(value)
        if shape is not None and (len(whole) > LONGEST or b'"$blob"' in whole):
            room = LONGEST - (len(whole) - len(encode(value))) - 1
            said, moved = fit(value, shape, room)
            for one in moved:
                self._keeps(one)
            whole = line(said)
        if len(whole) > LONGEST:
            raise Fault(TOO_LARGE, "TooLarge", "That is more than a line may carry.")
        return whole

    def _keeps(self, one: Moved) -> None:
        if threading.current_thread() is self._reader:
            raise Fault(TOO_LARGE, "TooLarge", "That is more than a line may carry.")
        blob = self.call("blob.create", size=len(one.data), sha256=one.sha256)["id"]
        for at in range(0, len(one.data), _PIECE):
            piece = base64.b64encode(one.data[at : at + _PIECE]).decode()
            self.call("blob.write", blob=blob, offset=at, data=piece)
        one.kept(blob)

    def restores(self, value: object, shape: Shape | None) -> list[str]:
        """Puts back every blob a value names.

        Returns:
          Their ids, for whoever is to let go of them.
        """
        if shape is None:
            return []
        found = named(value, shape)
        for one in found:
            data = bytearray()
            while len(data) < one.size:
                asked = {"blob": one.id, "offset": len(data), "length": _PIECE}
                piece = bytes_of(self.call("blob.read", **asked)["data"])
                if not piece:
                    break
                data += piece
            one.put(bytes(data))
        return [one.id for one in found]

    def notify(self, method: str, **params: object) -> None:
        """Tells the other end something. In the order said, where one thread says it all.

        Raises:
          Fault: It is more than a line may carry.
          LostError: The conversation is over.
        """
        shape = self.shape(method, "params")
        self._writes_out(self._fits({"method": method}, "params", params, shape))

    def tells(
        self, method: str, says: Callable[[], Mapping[str, object] | None]
    ) -> bool:
        """Tells the other end something small, made out only once the line is free for it.

        Args:
          method: What it is.
          says: Its params, or None where there is nothing to say after all. Asked with the
            pipe held, so what one thread takes no other says after what it said later.

        Returns:
          Whether anything was said.
        """
        with self._writing:
            if (params := says()) is None:
                return False
            line = encode({"jsonrpc": "2.0", "method": method, "params": params})
            with contextlib.suppress(OSError, ValueError):
                self._writes.write(line)
                self._writes.flush()
        return True

    def call(
        self, method: str, given_up: Cancelled | None = None, /, **params: object
    ) -> dict[str, Any]:
        """Calls the other end, and waits for what it answers, however long that takes.

        Args:
          method: What to call.
          given_up: Tells the other end to stop, once set. Its answer is waited for all the same.
          **params: What to call it with.

        Raises:
          Fault: It was refused.
          LostError: The conversation is over.
        """
        shape = self.shape(method, "params")
        answer: Future[dict[str, Any]] = Future()
        with self._lock:
            self._calls += 1
            number = self._calls
        line = self._fits({"id": number, "method": method}, "params", params, shape)
        with self._lock:
            if self._over:
                raise LostError("The conversation is over.")
            self._waiting[number] = answer
        self._writes_out(line)

        def stops() -> None:
            self._sends({"method": "rpc.cancel", "params": {"id": number}})

        taken_back = given_up.then(stops) if given_up is not None else None
        try:
            said = answer.result()
        finally:
            if taken_back is not None:
                taken_back()
        if said.get("error") is not None:
            raise Fault.read(said["error"])
        result: dict[str, Any] = said.get("result") or {}
        for blob in self.restores(result, self.shape(method, "result")):
            self.call("blob.close", blob=blob)
        return result
