"""The calls a flow worker makes of the daemon, over the socket `HMZ_FLOW_CALLBACK` names.

A connection carries one unanswered call, so there are as many as there are calls under way. A call
is made from a coroutine of any event loop (:meth:`Daemon.calls`) or, for a method the contract
marks `x-sync`, from any thread (:meth:`Daemon.asks`), a loop's own included: the daemon answers one
of those without waiting for this process.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import contextvars
import itertools
import json
import select
import socket
import sys
import threading
from dataclasses import dataclass
from importlib.resources import files
from typing import TYPE_CHECKING, Any, cast

from hmz.flows.wire import TOO_LARGE, Fault, Shape, Shapes, bytes_of, encode, fit, named

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Iterable, Mapping, Sequence

    from hmz.flows.wire import Moved

__all__ = ["LONGEST", "Daemon", "LostError"]

#: The longest line either side sends, its line feed included.
LONGEST = 65_536
#: The most bytes of a blob one call carries.
_PIECE = 45_056
#: How many pieces of a blob go at once, each on a connection of its own.
_AT_ONCE = 8
#: How many connections with nothing to do are kept for the next call.
_IDLE = 8


class LostError(Exception):
    """A connection ended with its call unanswered."""


@dataclass(frozen=True)
class _Ask:
    """One line to send, and the id it is answered by."""

    method: str
    id: int
    line: bytes


#: What asks for lines to be sent, several of which may go at once, and is given their answers.
type _Steps[T] = Generator[list[_Ask], list[dict[str, Any]], T]


class _Connection:
    """One connection, which whoever took it out of the pool has to itself."""

    def __init__(self, at: str, token: str) -> None:
        self._socket = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._read = bytearray()
        try:
            self._socket.connect(at)
            hello = {"method": "callback.hello", "params": {"token": token}}
            self._socket.sendall(encode({"jsonrpc": "2.0", **hello}))
        except BaseException:
            self._socket.close()
            raise

    def live(self) -> bool:
        """Whether it can carry a call: nothing is to be read off one with none unanswered."""
        try:
            self._socket.recv(1, socket.MSG_PEEK | socket.MSG_DONTWAIT)
        except BlockingIOError:
            return True
        except OSError:
            return False
        return False

    def left(self) -> None:
        """Waits, on any thread, until the other side has ended it, and reads nothing of it."""
        with (
            self._socket.dup() as held
        ):  # Its number is not another's once this is closed.
            if sys.platform == "linux":
                watch = select.poll()
                watch.register(held, select.POLLRDHUP)
                watch.poll()
                return
            # Its poll tells of a hang-up only with whatever else is to be read.
            with contextlib.closing(select.kqueue()) as queue:
                adds = select.KQ_EV_ADD | select.KQ_EV_CLEAR
                queue.control([select.kevent(held, select.KQ_FILTER_READ, adds)], 0)
                while not any(
                    one.flags & select.KQ_EV_EOF for one in queue.control(None, 1)
                ):
                    pass

    def asks(self, ask: _Ask) -> dict[str, Any]:
        try:
            self._socket.setblocking(True)  # noqa: FBT003
            self._socket.sendall(ask.line)
            while (line := self._line()) is None:
                self._took(self._socket.recv(LONGEST), ask)
        except OSError as why:
            raise self._lost(ask) from why
        return _answer(line, ask)

    async def calls(self, ask: _Ask) -> dict[str, Any]:
        loop = asyncio.get_running_loop()
        try:
            self._socket.setblocking(False)  # noqa: FBT003
            await loop.sock_sendall(self._socket, ask.line)
            while (line := self._line()) is None:
                self._took(await loop.sock_recv(self._socket, LONGEST), ask)
        except OSError as why:
            raise self._lost(ask) from why
        return _answer(line, ask)

    def tells(self, line: bytes) -> None:
        self._socket.setblocking(True)  # noqa: FBT003
        self._socket.sendall(line)

    def close(self) -> None:
        self._socket.close()

    def _line(self) -> bytes | None:
        at = self._read.find(b"\n")
        if at < 0:
            return None
        line = bytes(self._read[:at])
        del self._read[: at + 1]
        return line

    def _took(self, data: bytes, ask: _Ask) -> None:
        self._read += data
        if not data or (len(self._read) > LONGEST and b"\n" not in self._read):
            raise self._lost(ask)

    @staticmethod
    def _lost(ask: _Ask) -> LostError:
        return LostError(f"the connection to the daemon was lost under {ask.method}")


def _answer(line: bytes, ask: _Ask) -> dict[str, Any]:
    try:
        said: object = json.loads(line)
    except ValueError as why:
        raise LostError(f"the daemon answered {ask.method} with no JSON") from why
    if isinstance(said, dict):
        answer = cast("dict[str, Any]", said)
        # Of a line it found too long the daemon knows no id.
        if answer.get("id", ask.id) == ask.id and ("result" in answer) != (
            "error" in answer
        ):
            return answer
    raise LostError(f"the daemon answered {ask.method} with no answer to it")


class _Holding(Shape):
    """The shape of an object each member of which has the shape given."""

    def __init__(self, held: Shape) -> None:
        super().__init__({"members": {}})
        self._held = held

    def member(self, name: str) -> Shape:
        del name
        return self._held


class Daemon:
    """The daemon, as the process of a flow reaches it."""

    def __init__(self, callback: str, gone: Callable[[], None] | None = None) -> None:
        """Holds where it is.

        Args:
          callback: `<token>:<socket>`, as `HMZ_FLOW_CALLBACK` has it.
          gone: Called on a thread of its own once the daemon has ended the connection its calls
            come over, whatever the other threads are at.

        Raises:
          ValueError: It is not written so.
        """
        self._token, _, self._at = callback.partition(":")
        if not self._token or not self._at:
            raise ValueError("HMZ_FLOW_CALLBACK is not <token>:<socket>")
        self._shapes = Shapes(files("hmz.flows").joinpath("shapes.json"))
        self._ids = itertools.count(1)
        self._lock = threading.Lock()
        self._idle: list[_Connection] = []
        self._closed = False
        self._taking: _Connection | None = None
        self._gone = gone
        #: Set once whoever takes its calls has found it gone.
        self.missed = threading.Event()
        self._loosening: set[asyncio.Task[None]] = set()

    # ------------------------------------------------------------------ the calls of a flow

    def asks(self, method: str, params: Mapping[str, Any]) -> dict[str, Any]:
        """Makes a call of a method marked `x-sync`, and waits for it on this thread.

        Raises:
          Fault: What it was refused with.
          LostError: The connection ended first.
        """
        steps = self._carried(next(self._ids), method, params, set())
        answers: list[dict[str, Any]] | None = None
        while True:
            try:
                asked = next(steps) if answers is None else steps.send(answers)
            except StopIteration as over:
                return cast("dict[str, Any]", over.value)
            answers = [self._asked(one) for one in asked]

    async def calls(
        self,
        method: str,
        params: Mapping[str, Any],
        *,
        id: int | None = None,  # noqa: A002 -- what the contract calls it
        undo: Callable[[dict[str, Any]], tuple[str, dict[str, Any]]] | None = None,
    ) -> dict[str, Any]:
        """Makes a call and waits for it.

        Cancelled, it is given up, and ends once the daemon has answered it all the same; cancelled
        again, at once.

        Args:
          method: What is called.
          params: Its parameters.
          id: The id it goes by, of :meth:`fresh`, or None for one of its own.
          undo: Given its result, what gives back what it brought: called where that arrives though
            the call was given up.

        Raises:
          Fault: What it was refused with.
          LostError: The connection ended first.
        """
        id_ = next(self._ids) if id is None else id
        left: set[str] = set()
        steps = self._carried(id_, method, params, left)
        brought: list[dict[str, Any]] = []

        def undoes(answer: dict[str, Any]) -> None:
            if undo is not None and "result" in answer:
                self.loosens(*undo(answer["result"]))

        def crossed(answer: dict[str, Any]) -> None:
            undoes(answer)
            self._leaves(_names(answer))

        def made(answer: dict[str, Any]) -> None:
            if "result" in answer:
                self._leaves({str(answer["result"]["id"])})

        answers: list[dict[str, Any]] | None = None
        try:
            while True:
                try:
                    asked = next(steps) if answers is None else steps.send(answers)
                except StopIteration as over:
                    return cast("dict[str, Any]", over.value)
                own = any(one.id == id_ for one in asked)
                makes = asked[0].method == "blob.create"
                late = crossed if own else made if makes else None
                answers = await self._gathered(asked, late)
                if own:
                    brought = answers
        except asyncio.CancelledError:
            if brought:
                undoes(brought[0])
            self._leaves(left)
            raise

    async def done(
        self,
        id: str | int,  # noqa: A002 -- what the contract calls it
        method: str,
        which: str,
        said: Mapping[str, Any],
    ) -> None:
        """Answers a call :meth:`takes` handed out.

        Args:
          id: The call's id.
          method: What was called, which says what stands where in its result.
          which: `result` or `error`.
          said: The result, or the error with its code, message and data.
        """
        shape = (
            self._shapes.result(method)
            if which == "result"
            else _Holding(self._shapes.error())
        )
        await self._drives(
            self._carried(
                next(self._ids),
                "worker.done",
                {"id": id},
                set(),
                last=(which, said, shape),
            )
        )

    async def takes(self, wait: int) -> dict[str, Any]:
        """Waits for the daemon's own calls, on the connection kept for it.

        The parameters of each still name their blobs: :meth:`restores` puts them back.

        Raises:
          Fault: What it was refused with.
          LostError: The connection ended, and the daemon with it.
        """
        if self._taking is None:
            taking = self._taking = self._connected()
            if (gone := self._gone) is not None:

                def watches() -> None:
                    with contextlib.suppress(OSError):  # Closed here first.
                        taking.left()
                    gone()

                threading.Thread(target=watches, name="hmz-daemon", daemon=True).start()
        id_ = next(self._ids)
        params = {"protocol": "1", "wait": wait}
        line = _line({"id": id_, "method": "worker.take", "params": params})
        answer = await self._taking.calls(_Ask("worker.take", id_, line))
        if "error" in answer:
            raise Fault.read(answer["error"])
        return cast("dict[str, Any]", answer["result"])

    async def restores(self, call: dict[str, Any]) -> dict[str, Any]:
        """The parameters of a call :meth:`takes` handed out, every blob back in its place.

        Raises:
          Fault: A blob is not what its name says, or does not hold what stands there.
        """
        shape = self._shapes.params(str(call.get("method")))
        left: set[str] = set()
        try:
            await self._drives(self._restored(call, _Holding(shape), left))
        except asyncio.CancelledError:
            self._leaves(left)
            raise
        return cast("dict[str, Any]", call["params"])

    def forgoes(self, call: dict[str, Any]) -> None:
        """Lets go of the blobs of a call :meth:`takes` handed out that nobody is to carry out."""
        self._leaves(_names(call))

    def tells(self, method: str, params: Mapping[str, Any]) -> None:
        """Sends a notification; where the daemon is gone nobody hears it."""
        with contextlib.suppress(OSError, LostError):
            connection = self._connection()
            try:
                connection.tells(_line({"method": method, "params": params}))
            except BaseException:
                connection.close()
                raise
            self._rests(connection)

    def fresh(self) -> int:
        """An id for a call to be made."""
        return next(self._ids)

    async def settled(self, within: float) -> None:
        """Waits for what was given up to be given back."""
        if self._loosening:
            await asyncio.wait(set(self._loosening), timeout=within)

    def close(self) -> None:
        with self._lock:
            self._closed = True
            idle, self._idle = self._idle, []
        for one in idle:
            one.close()
        if self._taking is not None:
            self._taking.close()

    # ------------------------------------------------------------------------ connections

    def _connected(self) -> _Connection:
        try:
            return _Connection(self._at, self._token)
        except OSError as why:
            raise LostError(f"the daemon cannot be reached: {why}") from why

    def _connection(self) -> _Connection:
        while True:
            with self._lock:
                one = self._idle.pop() if self._idle else None
            if one is None:
                return self._connected()
            if one.live():
                return one
            one.close()

    def _rests(self, connection: _Connection) -> None:
        with self._lock:
            if not self._closed and len(self._idle) < _IDLE:
                self._idle.append(connection)
                return
        connection.close()

    def _asked(self, ask: _Ask) -> dict[str, Any]:
        connection = self._connection()
        try:
            answer = connection.asks(ask)
        except BaseException:
            connection.close()
            raise
        self._rests(connection)
        return answer

    async def _called(self, ask: _Ask) -> dict[str, Any]:
        connection = self._connection()
        try:
            answer = await connection.calls(ask)
        except BaseException:
            connection.close()
            raise
        self._rests(connection)
        return answer

    # ------------------------------------------------------------------------ giving calls up

    async def _gathered(
        self,
        asked: Sequence[_Ask],
        crossed: Callable[[dict[str, Any]], None] | None = None,
    ) -> list[dict[str, Any]]:
        """Sends lines, a few at once, and answers with what each was answered."""
        if len(asked) == 1:
            return [await self._given(asked[0], crossed)]
        answers: list[dict[str, Any]] = []
        for at in range(0, len(asked), _AT_ONCE):
            answers += await asyncio.gather(
                *(self._given(one, None) for one in asked[at : at + _AT_ONCE])
            )
        return answers

    async def _given(
        self, ask: _Ask, crossed: Callable[[dict[str, Any]], None] | None
    ) -> dict[str, Any]:
        """The answer to one line, which is given up where whoever waits for it is cancelled.

        Args:
          ask: The line.
          crossed: What is told of an answer that arrives all the same.
        """
        loop = asyncio.get_running_loop()
        # In a context of its own, by which it is told from the tasks a flow started.
        under = loop.create_task(self._called(ask), context=contextvars.Context())
        try:
            return await asyncio.shield(under)
        except asyncio.CancelledError:

            def late(done: asyncio.Task[dict[str, Any]]) -> None:
                if (
                    not done.cancelled()
                    and done.exception() is None
                    and crossed is not None
                ):
                    crossed(done.result())

            under.add_done_callback(late)
            if not under.done():
                self.tells("rpc.cancel", {"id": ask.id})
                await asyncio.wait((under,))
            raise

    def loosens(self, method: str, params: dict[str, Any]) -> None:
        """Gives back what arrived though it was given up, while the flow goes on."""

        async def gives() -> None:
            with contextlib.suppress(Fault, LostError):
                await self.calls(method, params)

        task = asyncio.get_running_loop().create_task(
            gives(), context=contextvars.Context()
        )
        self._loosening.add(task)
        task.add_done_callback(self._loosening.discard)

    def _leaves(self, blobs: set[str]) -> None:
        """Lets go of blobs of a call that was given up, which the daemon keeps until then."""
        for one in blobs:
            self.loosens("blob.close", {"blob": one})

    # ---------------------------------------------------------------- lines, and their blobs

    async def _drives[T](self, steps: _Steps[T]) -> T:
        answers: list[dict[str, Any]] | None = None
        while True:
            try:
                asked = next(steps) if answers is None else steps.send(answers)
            except StopIteration as over:
                return cast("T", over.value)
            answers = await self._gathered(asked)

    def _carried(
        self,
        id_: int,
        method: str,
        params: Mapping[str, Any],
        left: set[str],
        last: tuple[str, Mapping[str, Any], Shape] | None = None,
    ) -> _Steps[dict[str, Any]]:
        """A call, from the blobs its parameters need to those its result names.

        Args:
          id_: Its id.
          method: What is called.
          params: Its parameters.
          left: Has the blobs yet to be let go of added to it, for whoever goes no further.
          last: One more of them: its name, its value and its shape, where that is not what the
            contract says of the method. The value is what is moved into blobs.
        """
        shape = self._shapes.params(method)
        head = {"id": id_, "method": method}

        def line(value: Mapping[str, Any]) -> bytes:
            said = value if last is None else {**params, last[0]: value}
            return _line({**head, "params": said})

        value = params
        if last is not None:
            _, value, shape = last
        whole = line(value)
        kept: list[str] = []
        if len(whole) > LONGEST or b'"$blob"' in whole:
            said, moved = fit(value, shape, LONGEST - len(whole) + len(encode(value)))
            for one in moved:
                kept.append((yield from self._keeps(one, left)))  # noqa: PERF401 -- a yield
            whole = line(said)
            if len(whole) > LONGEST:
                much = f"{method} is given more than a line can carry"
                raise Fault(TOO_LARGE, "TooLarge", much)
        (answer,) = yield [_Ask(method, id_, whole)]
        if kept:
            left.update(_names(answer))
            yield [self._ask("blob.close", {"blob": one}) for one in kept]
            left.difference_update(kept)
        if "error" in answer:
            fault = Fault.read(answer["error"])
            yield from self._restored(
                {"params": fault.data}, _Holding(self._shapes.error()), left
            )
            try:
                raise fault
            finally:
                # In a cycle with its own traceback otherwise, and all its frames hold with it.
                del fault
        yield from self._restored(answer, _Holding(self._shapes.result(method)), left)
        return cast("dict[str, Any]", answer["result"])

    def _ask(self, method: str, params: Mapping[str, Any]) -> _Ask:
        id_ = next(self._ids)
        return _Ask(method, id_, _line({"id": id_, "method": method, "params": params}))

    def _keeps(self, moved: Moved, left: set[str]) -> _Steps[str]:
        data = moved.data
        (made,) = yield [
            self._ask("blob.create", {"size": len(data), "sha256": moved.sha256})
        ]
        blob = str(_result(made)["id"])
        left.add(blob)
        for asked in itertools.batched(
            range(0, len(data), _PIECE), _AT_ONCE, strict=False
        ):
            pieces = [
                {
                    "blob": blob,
                    "offset": at,
                    "data": base64.b64encode(data[at : at + _PIECE]).decode(),
                }
                for at in asked
            ]
            _all((yield [self._ask("blob.write", one) for one in pieces]))
        moved.kept(blob)
        return blob

    def _restored(
        self, value: dict[str, Any], shape: Shape, left: set[str]
    ) -> _Steps[None]:
        """Puts back the blobs named within a member of an object, and lets go of them."""
        held = named(value, shape)
        left.update(one.id for one in held)
        for one in held:
            data = bytearray()
            for asked in itertools.batched(
                range(0, one.size, _PIECE), _AT_ONCE, strict=False
            ):
                answers = yield [
                    self._ask(
                        "blob.read",
                        {
                            "blob": one.id,
                            "offset": at,
                            "length": min(_PIECE, one.size - at),
                        },
                    )
                    for at in asked
                ]
                for piece in _all(answers):
                    data += bytes_of(str(piece.get("data", "")))
            one.put(bytes(data))
        if held:
            yield [
                self._ask("blob.close", {"blob": one}) for one in {o.id for o in held}
            ]


def _names(message: dict[str, Any]) -> set[str]:
    """The ids of the blobs a message names, whatever stands where."""
    return {one.id for one in named(message, Shape({}))}


def _line(message: Mapping[str, Any]) -> bytes:
    return encode({"jsonrpc": "2.0", **message})


def _result(answer: dict[str, Any]) -> dict[str, Any]:
    if "error" in answer:
        raise Fault.read(answer["error"])
    return cast("dict[str, Any]", answer["result"])


def _all(answers: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    return [_result(one) for one in answers]
