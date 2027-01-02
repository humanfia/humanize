"""The calls the daemon makes of a flow worker, each answered once."""

from __future__ import annotations

import asyncio
import contextlib
import contextvars
import json
import logging
from typing import TYPE_CHECKING, Any, cast

from hmz.flows.wire import INTERNAL, METHOD_NOT_FOUND, Fault

from . import link
from .calling import top_called
from .client import LostError
from .faults import fault_of, words
from .firing import checked, fired, ran, used
from .modules import top
from .nodes import CALLING, Run
from .sampling import Sampler
from .specs import spec_of

if TYPE_CHECKING:
    from collections.abc import Mapping

    from .client import Daemon
    from .flows import FlowImpl

__all__ = ["Worker"]

log = logging.getLogger(__name__)

#: How long the daemon holds a `worker.take` with nothing to hand out, in seconds.
_WAIT = 25
#: How long the tasks a flow leaves behind are waited for once they are cancelled, in seconds.
_LEFT = 30.0
#: How long what was given up is given back before a run is answered, in seconds.
_SETTLED = 5.0
#: How long what is under way is waited for once the daemon is gone, in seconds.
_GONE = 10.0


class Worker:
    """A flow worker: the flows the daemon asks about and runs, in the process it started."""

    def __init__(self, daemon: Daemon) -> None:
        self._daemon = daemon
        self._run: Run | None = None
        self._tasks: set[asyncio.Task[None]] = set()
        self._working: dict[str | int, asyncio.Task[None]] = {}
        self._answered: set[str | int] = set()
        self._given_up: set[str | int] = set()
        self._unbegun: set[str | int] = set()
        self._expired: list[tuple[str, str]] = []

    async def serves(self) -> int:
        """Answers the daemon's calls until it has no more, and answers with what to exit with."""
        try:
            while True:
                said = await self._daemon.takes(_WAIT)
                for call in cast("list[dict[str, Any]]", said["calls"]):
                    self._takes(call)
                if said["stop"]:
                    return 0
        except (Fault, LostError) as error:
            log.warning("the daemon is gone: %s", error)
        self._daemon.missed.set()
        for task in list(self._working.values()):
            task.cancel()
        if self._tasks:
            await asyncio.wait(set(self._tasks), timeout=_GONE)
        return 1

    def _takes(self, call: dict[str, Any]) -> None:
        """Begins what one item of a `worker.take` asks for."""
        id_ = call.get("id")
        method = str(call["method"])
        if id_ is None:
            if method == "rpc.cancel":
                self._gives_up(call["params"]["id"])
            else:
                self._begins(self._told(call))
            return
        self._unbegun.add(id_)
        self._working[id_] = self._begins(self._answers(id_, method, call))

    def _begins(self, coro: Any) -> asyncio.Task[None]:
        # In a context of its own, by which it is told from the tasks a flow started.
        task = asyncio.get_running_loop().create_task(
            coro, context=contextvars.Context()
        )
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    def _gives_up(self, id_: str | int) -> None:
        task = self._working.get(id_)
        if task is not None and id_ not in self._unbegun:
            task.cancel()
        elif id_ not in self._answered:
            # Or not begun, though it is here: a task cancelled before it begins never runs, and
            # its call would never be answered.
            self._given_up.add(id_)

    def _starts(self, id_: str | int) -> None:
        """Begins a call that was not given up before.

        Raises:
          asyncio.CancelledError: It was.
        """
        self._unbegun.discard(id_)
        if id_ in self._given_up:
            self._given_up.discard(id_)
            raise asyncio.CancelledError

    async def _told(self, call: dict[str, Any]) -> None:
        """Acts on a notification that is no `rpc.cancel`."""
        try:
            said = await self._daemon.restores(call)
        except (Fault, LostError) as error:
            log.warning("%s could not be read: %s", call["method"], error)
            return
        if call["method"] != "call.expire":
            return
        if self._run is None:
            self._expired.append((said["call"], said["message"]))
        else:
            await self._run.times_out(said["call"], said["message"])

    async def _answers(self, id_: str | int, method: str, call: dict[str, Any]) -> None:
        """Does what one call asks for, and answers it."""
        which, said = "result", cast("Mapping[str, Any]", {})
        try:
            try:
                self._starts(id_)
            except asyncio.CancelledError:
                self._daemon.forgoes(call)
                raise
            params = await self._daemon.restores(call)
            said = await self._does(method, params)
        except BaseException as error:  # noqa: BLE001 -- what the call is answered with
            # The daemon hands what a hook raised back to the flow, which raises that very object.
            held = link.HELD if method == "hook.fire" else None
            fault = fault_of(error, held, ends=method == "flow.run")
            which, said = "error", fault.said()
        # Whoever gives the call up from here on finds it answered.
        self._working.pop(id_, None)
        self._answered.add(id_)
        try:
            await self._daemon.done(id_, method, which, said)
        except LostError:
            log.warning("the daemon went before %s was answered", method)
        except Exception as error:  # noqa: BLE001 -- the daemon waits for an answer all the same
            log.warning("the answer of %s could not be given: %r", method, error)
            fault = Fault(
                INTERNAL,
                "InternalError",
                f"the answer of {method} could not be given: {words(error)[:1000]}",
            )
            with contextlib.suppress(Fault, LostError):
                await self._daemon.done(id_, method, "error", fault.said())

    async def _does(self, method: str, said: Mapping[str, Any]) -> dict[str, Any]:
        """The result of one call.

        Raises:
          BaseException: What it fails with.
        """
        match method:
            case "flow.describe":
                return spec_of(_flow(said))
            case "flow.params":
                read = _flow(said).params_of(said["params"])
                return {"params": read.model_dump(mode="json")}
            case "flow.run":
                return {"value": _json(await self._runs(said))}
            case "hook.fire":
                return await fired(self._ran(), said["session"], said["moment"])
            case "tool.call":
                given = said["session"], said["tool"], said["arguments"]
                return await used(self._ran(), *given)
            case "cli.run":
                return await ran(
                    self._ran(), said["session"], said["tool"], said["argv"]
                )
            case "answer.check":
                return checked(self._ran(), said["ask"], said["value"])
            case _:
                raise Fault(
                    METHOD_NOT_FOUND, "MethodNotFound", f"a worker has no {method}"
                )

    def _ran(self) -> Run:
        if self._run is None:
            raise Fault(404, "NotFound", "no flow is under way here")
        return self._run

    # ---------------------------------------------------------------------------- a run

    async def _runs(self, said: Mapping[str, Any]) -> Any:
        """Runs a flow, and ends what it leaves behind before answering with its value."""
        run = self._run = Run(said["call"], said["attempt"])
        for call, message in self._expired:
            run.expires(call, message)
        flow = _flow(said)
        task = asyncio.current_task()
        assert task is not None  # noqa: S101 -- so by construction
        sampler = Sampler(task) if said["profile"] else None
        if sampler is not None:
            sampler.start()
        try:
            try:
                return await top_called(flow, run, said)
            finally:
                await self._ended(run)
        finally:
            if sampler is not None:
                await self._profiled(sampler)

    async def _ended(self, run: Run) -> None:
        """Ends what a flow leaves behind, whatever cancels the waiting for it.

        A stop that arrives meanwhile would otherwise cut it short, and lose what the flow's
        tasks still write on their way out.

        Raises:
          asyncio.CancelledError: Once it is over, where the waiting was cancelled.
        """

        async def ends() -> None:
            await _swept(run)
            await self._daemon.settled(_SETTLED)

        # In a context of its own, by which it is told from the tasks the flow started.
        ending = run.loop.create_task(ends(), context=contextvars.Context())
        stopped = False
        while not ending.done():
            try:
                await asyncio.shield(ending)
            except asyncio.CancelledError:
                stopped = True
        ending.result()
        if stopped:
            raise asyncio.CancelledError

    async def _profiled(self, sampler: Sampler) -> None:
        """Hands over what was sampled; one that cannot be kept is nothing to fail a run for."""
        with contextlib.suppress(Exception):
            samples = sampler.stop()
            await self._daemon.calls("profile.write", {"samples": samples})


def _flow(said: Mapping[str, Any]) -> FlowImpl:
    """The flow a call names: by its directory and entry, and its place and checkout for an id."""
    at, entry = said["at"], said["entry"]
    place, root = said.get("place"), said.get("root")
    package = top(at, place, root)
    return package.pick(entry, f"{package.place}:{entry}", assumed=True)


def _json(value: object) -> Any:
    """What a flow returned as JSON, whatever JSON has no shape for said as text."""
    with contextlib.suppress(
        Exception
    ):  # A class of the flow's own may raise anything.
        return json.loads(json.dumps(value, default=str))
    try:
        return str(value)
    except Exception:  # noqa: BLE001 -- the same
        return f"<{type(value).__name__}>"


async def _swept(run: Run) -> None:
    """Cancels every task the flow started that is still running, and waits for them a while.

    One being cancelled already is on its way out, which a second cancel would cut short; and a
    turn it asks for on that way is given up.
    """
    until = run.loop.time() + _LEFT
    met: set[asyncio.Task[Any]] = set()
    while left := _left(run):
        run.gives_up()
        for task in left - met:
            if not task.cancelling():
                task.cancel()
        met |= left
        within = until - run.loop.time()
        if within <= 0:
            log.warning("%d tasks of the flow did not end when cancelled", len(left))
            return
        await asyncio.wait(left, timeout=within, return_when=asyncio.FIRST_COMPLETED)


def _left(run: Run) -> set[asyncio.Task[Any]]:
    """The tasks of a flow still running, told by the call they were started in."""
    here = asyncio.current_task()
    found: set[asyncio.Task[Any]] = set()
    for task in asyncio.all_tasks():
        node = task.get_context().get(CALLING)
        if (
            node is not None
            and node.run is run
            and task is not here
            and task not in run.own
            and not task.done()
        ):
            found.add(task)
    return found
