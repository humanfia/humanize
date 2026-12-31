"""What the process of an env driver serves: `protocol/envdriver/openrpc.json`."""

from __future__ import annotations

import asyncio
import logging
import platform
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING, Any, cast

from hmz.drivers import manifest
from hmz.drivers._internal.wire import METHOD_NOT_FOUND, Fault
from hmz.envdrivers import EnvUnavailable
from hmz.envdrivers._shared.owner import owned_by

from . import finding
from .answering import Progress, checked, informed, opened
from .asking import (
    Addressing,
    Closing,
    Configured,
    Discovering,
    Nothing,
    Opening,
    read,
)
from .failing import fault
from .hosting import Host
from .installing import Installing, in_thread

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from hmz.drivers._internal.hello import Hello, Plugin
    from hmz.drivers._internal.peer import Call, Peer

    from .asking import Params

    type Answer = dict[str, Any]

__all__ = ["Env"]

_log = logging.getLogger(__name__)

#: How many calls may wait at once: more than an owner has environments to bring up.
_WAITING = 256
#: How long the calls given up at the end are waited for before what is up is closed.
_SOON = 5.0
#: How long what is still stopping then is given, where it leaves no sandbox up.
_LATE = 900.0
#: The calls that may leave one up as they stop, and so are waited for as long as that takes.
_MOVING = frozenset({"env.open", "env.close"})


def _found(plugin: Plugin) -> finding.Driver:
    """The driver a hello named, by its manifest as it is now.

    Raises:
      ValueError: If it is no env driver that runs here.
    """
    said = manifest.read(plugin.root)
    if not isinstance(said, manifest.EnvDriver) or said.id != plugin.id:
        raise ValueError(f"{plugin.root} is not of the env driver {plugin.id}: {said}")
    python = platform.python_version()
    if not said.runs_on(python):
        raise ValueError(
            f"{said.id} runs on Python {said.requires_python}, and Humanize runs on "
            f"{python}"
        )
    own = plugin.root.resolve().is_relative_to(finding.builtin().resolve())
    origin = "builtin" if own else "user"
    return finding.Driver(said.id, origin, plugin.root, plugin.root, said)


class Env:
    """One env driver's package, served to the process that started this one.

    A call is carried out on a loop of this class's own as it is read. The driver's code runs
    on its host's loop, or on threads, so nothing it does keeps another call, or the giving up
    of its own, from being taken.
    """

    def __init__(self, peer: Peer, hello: Hello) -> None:
        owned_by(hello.owner.pid)
        self._peer = peer
        self._id = hello.plugin.id
        self._host = Host(hello.plugin, lambda: _found(hello.plugin))
        self._installing = Installing(lambda: _found(hello.plugin))
        self._running: set[asyncio.Task[None]] = set()
        #: Those of them of `_MOVING`.
        self._moving: set[asyncio.Task[None]] = set()
        self._loop = asyncio.new_event_loop()
        self._loop.set_default_executor(ThreadPoolExecutor(_WAITING))
        threading.Thread(
            target=self._loop.run_forever, name="hmz-serving", daemon=True
        ).start()
        #: What each method takes, and what carries it out.
        self._methods: dict[
            str, tuple[type[Params], Callable[[Call, Any], Awaitable[Answer]]]
        ] = {
            "driver.prepare": (Nothing, self._prepare),
            "driver.info": (Nothing, self._info),
            "env.validate": (Configured, self._validate),
            "env.open": (Opening, self._open),
            "env.close": (Closing, self._close),
            "env.check": (Configured, self._check),
            "env.sweep": (Configured, self._sweep),
            "env.discover": (Discovering, self._discover),
            "env.address": (Addressing, self._address),
            "env.unfenced": (Configured, self._unfenced),
        }

    # --- the conversation

    def serve(self, call: Call) -> None:
        """Takes a call, on the thread that reads."""
        method = self._methods.get(call.method)
        if method is None:
            said = f"There is no method {call.method}."
            raise Fault(METHOD_NOT_FOUND, "MethodNotFound", said)
        takes, does = method
        asked = read(takes, call.params)

        def begins() -> None:
            task = self._loop.create_task(self._carries(call, does(call, asked)))
            self._running.add(task)
            task.add_done_callback(self._running.discard)
            if call.method in _MOVING:
                self._moving.add(task)
                task.add_done_callback(self._moving.discard)

        self._loop.call_soon_threadsafe(begins)

    def fault(self, error: Exception) -> Fault:
        """What a call that raised this is answered with."""
        return fault(error)

    def ends(self) -> None:
        """Waits for the calls given up to stop, and closes every sandbox still up.

        However long a sandbox takes to go: nobody else takes it down.
        """
        ending = asyncio.run_coroutine_threadsafe(self._ending(), self._loop)
        try:
            ending.result()
        except Exception:  # noqa: BLE001 -- and the process ends all the same
            _log.exception("not everything was ended")

    async def _ending(self) -> None:
        if self._running:
            await asyncio.wait(self._running, timeout=_SOON)
        may_leave = bool(self._moving)
        await asyncio.gather(self._host.closes_all(), self._stopping())
        # An open under way may have brought one up since, or held the name of another.
        if may_leave and self._host.is_keeping:
            await self._host.closes_all()

    async def _stopping(self) -> None:
        """Waits for what did not stop at once, for good where it may leave a sandbox up."""
        if self._moving:
            await asyncio.wait(self._moving)
        if self._running:
            await asyncio.wait(self._running, timeout=_LATE)

    async def _carries(self, call: Call, does: Awaitable[Answer]) -> None:
        """Carries out one call and answers it, given up or not, once it is over."""

        async def guarded() -> Answer:
            try:
                return await does
            except (SystemExit, KeyboardInterrupt) as why:
                # Either would end the loop, and every other call with it.
                raise fault(why) from why

        work = asyncio.ensure_future(guarded())

        def stops() -> None:
            self._loop.call_soon_threadsafe(work.cancel)

        taken_back = call.cancelled.then(stops)
        await asyncio.wait({work})
        taken_back()
        error = await self._told(call, work)
        if error is None:
            try:
                call.answers(work.result())
            except Exception as why:  # noqa: BLE001 -- nothing JSON has a word for
                error = why
        if error is not None:
            call.fails(error)

    async def _told(self, call: Call, work: asyncio.Future[Answer]) -> Exception | None:
        """What a call that is over is refused with, or None where it is answered."""
        if work.cancelled():
            return Fault.cancelled()
        error = cast("Exception | None", work.exception())
        if not call.cancelled:
            return error
        if error is None:
            if call.method != "env.open":
                return None
            # The cancel was read as the sandbox came up.
            await self._host.gives_back(work.result()["handle"])
        return Fault.cancelled()

    # --- the methods

    async def _prepare(self, _call: Call, _asked: Nothing) -> Answer:
        try:
            await self._installing.done()
        except (OSError, ValueError) as why:
            raise EnvUnavailable(str(why)) from why
        return {}

    async def _loaded(self) -> Host:
        """The driver's host, with what the driver depends on installed."""
        if not self._host.is_made:
            try:
                await self._installing.done()
            except (OSError, ValueError) as why:
                text = f"the env driver {self._id} cannot be loaded: {why}"
                raise EnvUnavailable(text) from why
        return self._host

    async def _info(self, _call: Call, _asked: Nothing) -> Answer:
        host = await self._loaded()
        return informed(self._id, await host.schema(), await host.can())

    async def _validate(self, _call: Call, asked: Configured) -> Answer:
        host = await self._loaded()
        await host.validate(asked.config)
        return {}

    async def _open(self, call: Call, asked: Opening) -> Answer:
        host = await self._loaded()
        progress = Progress(self._peer, call.id)
        request = asked.asks().model_copy(update={"progress": progress})
        try:
            return opened(await host.open(asked.config, request))
        finally:
            progress.ends()

    async def _close(self, _call: Call, asked: Closing) -> Answer:
        box = asked.box()
        if box.managed:
            host = await self._loaded()
            await host.close(box)
        return {}

    async def _check(self, _call: Call, asked: Configured) -> Answer:
        host = await self._loaded()
        return checked(await host.check(asked.config))

    async def _sweep(self, _call: Call, asked: Configured) -> Answer:
        host = await self._loaded()
        await host.sweep(asked.config)
        return {}

    async def _discover(self, _call: Call, asked: Discovering) -> Answer:
        host = await self._loaded()
        return {"machines": await host.discover(asked.source)}

    async def _address(self, _call: Call, asked: Addressing) -> Answer:
        host = await self._loaded()
        return await host.address(asked.address)

    async def _unfenced(self, _call: Call, asked: Configured) -> Answer:
        # Waits for nobody, so neither for what the driver depends on nor for a free thread.
        said = await in_thread(lambda: self._host.unfenced(asked.config))
        return {"unfenced": said}
