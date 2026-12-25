"""Calling an env driver: the driver, imported into this process, and the loop it runs on.

A driver is imported into the process that opens its environments -- the daemon's, a run's, a
worker's -- the first time that process asks something of it (:mod:`.loaded`), with what it
depends on installed first, and made there. There is one :class:`Host` of a driver per
process, and so one driver made of it: what it holds -- the machines it is opening, a lock per
name -- is held for every ask of it by this process. A process forked from one holding a host
makes its own when it asks.

Its methods are coroutines, and are called from wherever the process asks: a loop of the
daemon's, one a thread opening a machine runs (`asyncio.run`), one a runtime is checked on.
What a driver holds of the loop it is called on -- an :class:`asyncio.Lock` it made, a
subprocess it started -- is that loop's alone, so every call of one driver is carried out on
one loop of the host's own, run on a thread of its own, started with the first ask: the
caller awaits the call's outcome on its own loop. So a driver's methods are called
concurrently, as :class:`~hmz.envdrivers.EnvDriver` says they may be, and always from the same
loop.

Cancelling an ask cancels the driver's own coroutine on that loop; one `open` the caller gave
up whose machine came up regardless is closed. A line of progress the driver reports while it
opens a machine is handed to the callback the ask gave, on the host's thread. What the driver
raises of the flow API's errors (:class:`~hmz.flows.EnvError`,
:class:`~hmz.flows.ResourceUnmet`) is raised to the caller as it is; anything else as an
:class:`~hmz.flows.EnvError` saying what it was; a driver that cannot be loaded or made as
:class:`~hmz.flows.EnvUnavailable`.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import contextlib
import inspect
import logging
import os
import threading
from typing import TYPE_CHECKING, Any, cast

import pydantic

from hmz.envdrivers import (
    CanAddress,
    CanDeclareUnfenced,
    CanDiscover,
    CanExec,
    CanSweep,
    Check,
    Config,
    OpenRequest,
    Sandbox,
)
from hmz.envdrivers.bridge import BRIDGED, target
from hmz.flows import EnvError, EnvUnavailable, ResourceUnmet

from .loaded import made
from .sites import prepared, site

if TYPE_CHECKING:
    from collections.abc import Callable, Coroutine, Mapping

    from hmz.envdrivers import EnvDriver

    from .finding import Driver

__all__ = ["Host", "hosted", "stop_all"]

_log = logging.getLogger(__name__)


def _failed(error: BaseException) -> BaseException:
    """What a caller is raised for an exception out of the driver."""
    if isinstance(error, (EnvError, ResourceUnmet)):
        return error
    said = f"{type(error).__name__}: {error}" if str(error) else type(error).__name__
    return EnvError(said)


class Host:
    """One driver, made in this process, and the loop every call of it is carried out on.

    Attributes:
      driver: The driver, as it was found.
    """

    def __init__(self, driver: Driver) -> None:
        """Initializes a host whose driver is made the first time it is asked something."""
        self.driver = driver
        self._lock = threading.Lock()
        self._made: EnvDriver[Any] | None = None
        self._site = ""
        #: Whether a declaration made as a coroutine has been told of in the log.
        self._told = False
        self._loop: asyncio.AbstractEventLoop | None = None
        #: Every call being carried out, on the host's loop.
        self._carrying: set[asyncio.Task[Any]] = set()
        #: The outcome of every call asked and not yet answered, by the loop it was asked of:
        #: what a loop let go of before it carried a call out answers that call.
        self._pending: dict[
            asyncio.AbstractEventLoop, set[concurrent.futures.Future[Any]]
        ] = {}

    # --- the driver and its loop

    def _held(self) -> tuple[EnvDriver[Any], asyncio.AbstractEventLoop]:
        """The driver, made where it is not yet, and the loop it runs on, started likewise.

        Raises:
          EnvUnavailable: If what it depends on cannot be installed, or it cannot be loaded
            or made.
        """
        with self._lock:
            if self._made is None:
                driver = self.driver
                try:
                    site = prepared(driver)
                    self._made = made(driver)
                except (OSError, ValueError) as why:
                    raise EnvUnavailable(
                        f"the env driver {driver.id} cannot be loaded: {why}"
                    ) from why
                self._site = str(site) if site is not None else ""
            loop = self._loop
            if loop is None or loop.is_closed():
                loop = self._loop = asyncio.new_event_loop()
                threading.Thread(
                    target=self._runs,
                    args=(loop,),
                    name=f"hmz-envdriver-{self.driver.id}",
                    daemon=True,
                ).start()
            return self._made, loop

    def unfenced(self, config: Mapping[str, Any]) -> bool | None:
        """Whether the driver declares that no machine of a runtime can fence what runs there.

        What it says as :class:`~hmz.envdrivers.CanDeclareUnfenced`, asked here on the
        caller's thread, as that says it may be: True, False, or None where it is not known.
        Asked of the driver as it is, nothing installed for it and never waiting for it: one
        whose dependencies are not installed yet, that is being made or installed meanwhile,
        that cannot be made, or that declares nothing answers None, and so does one whose
        answer raises or is no boolean -- a coroutine among them, closed unrun and told of
        once in the log.

        Args:
          config: The runtime's settings, its name under `name`.
        """
        driver = self._as_it_is()
        if not isinstance(driver, CanDeclareUnfenced):
            return None
        try:
            said = cast("CanDeclareUnfenced[Any]", driver).unfenced(
                _config(driver, config)
            )
        except Exception:  # noqa: BLE001 -- a declaration that fails declares nothing
            return None
        if inspect.iscoroutine(said):
            said.close()
            if not self._told:
                self._told = True
                _log.warning(
                    "the env driver %s declares unfenced as a coroutine, which is read as "
                    "declaring nothing: make it a plain method",
                    self.driver.id,
                )
            return None
        return said if isinstance(said, bool) else None

    def _as_it_is(self) -> EnvDriver[Any] | None:
        """The driver, made where what it depends on is installed already; None otherwise.

        Never waits for one being made: the lock held is the driver being made, what it
        depends on being installed, or it being let go of, meanwhile.
        """
        found = self._made
        if found is not None:
            return found
        if not self._lock.acquire(blocking=False):
            return None
        try:
            if self._made is None:
                try:
                    self._made = made(self.driver, prepare=False)
                except (OSError, ValueError):
                    return None
                at = site(self.driver)
                self._site = str(at) if at is not None else ""
            return self._made
        finally:
            self._lock.release()

    def forgotten(self) -> None:
        """Lets go of the driver and its loop, in a child forked from this process.

        The loop's thread is not the child's: the child makes the driver again when it asks.
        Takes no lock, since it runs in a child just forked, where a lock another thread held
        at the fork is held for good.
        """
        self._lock = threading.Lock()
        self._made, self._loop = None, None
        self._carrying = set()
        self._pending = {}

    def stop(self) -> None:
        """Lets go of the driver, giving up every call of it; the next ask makes another."""
        with self._lock:
            loop, self._loop, self._made = self._loop, None, None
        if loop is None or loop.is_closed():
            return

        def stopping() -> None:
            for task in list(self._carrying):
                task.cancel()
            loop.stop()

        with contextlib.suppress(RuntimeError):  # its thread has ended already
            loop.call_soon_threadsafe(stopping)

    def _runs(self, loop: asyncio.AbstractEventLoop) -> None:
        """Runs the host's loop until it is let go of, then closes it.

        Every call asked of it and not answered then -- one whose task it never started --
        is answered that the driver was let go of.
        """
        asyncio.set_event_loop(loop)
        try:
            loop.run_forever()
        finally:
            with contextlib.suppress(Exception):
                pending = asyncio.all_tasks(loop)
                for task in pending:
                    task.cancel()
                loop.run_until_complete(
                    asyncio.gather(*pending, return_exceptions=True)
                )
                loop.run_until_complete(loop.shutdown_asyncgens())
            loop.close()
            with self._lock:
                left = self._pending.pop(loop, set())
            # A snapshot: settling an outcome takes it out of the set.
            for outcome in tuple(left):
                _settled(outcome, error=self._let_go())

    def _let_go(self) -> EnvUnavailable:
        """What a call the driver was let go of under answers."""
        return EnvUnavailable(
            f"the env driver {self.driver.id} was let go of under the call"
        )

    # --- asking

    async def _call[T](
        self,
        asking: Callable[[EnvDriver[Any]], Coroutine[Any, Any, T]],
        *,
        opening: bool = False,
    ) -> T:
        """Carries out one call of the driver on the host's loop, and answers its outcome.

        Args:
          asking: What to call of the driver, given it.
          opening: Whether it opens a machine, which is closed if it comes up after the call
            was given up.

        Raises:
          EnvError: The flow API's error the driver raised, an `EnvError` saying what else it
            raised, or `EnvUnavailable` for a driver that cannot be loaded.
          ResourceUnmet: Likewise.
        """
        driver, loop = await asyncio.to_thread(self._held)
        outcome: concurrent.futures.Future[T] = concurrent.futures.Future()
        # Running, so that awaiting it cancels nothing of it: the driver's task settles it, and
        # a caller that gave the call up leaves no future with an error nobody reads.
        outcome.set_running_or_notify_cancel()
        started: list[asyncio.Task[T]] = []
        with self._lock:
            held = self._pending.setdefault(loop, set())
            held.add(outcome)
        outcome.add_done_callback(held.discard)

        def landed(task: asyncio.Task[T]) -> None:
            self._carrying.discard(task)
            if task.cancelled():
                _settled(
                    outcome,
                    error=self._let_go()
                    if self._loop is not loop
                    else EnvError(f"the env driver {self.driver.id} gave the call up"),
                )
            elif (why := task.exception()) is not None:
                _settled(outcome, error=_failed(why))
            else:
                _settled(outcome, result=task.result())

        def start() -> None:
            task = loop.create_task(asking(driver))
            started.append(task)
            self._carrying.add(task)
            task.add_done_callback(landed)

        try:
            loop.call_soon_threadsafe(start)
        except RuntimeError:
            raise self._let_go() from None
        try:
            return await asyncio.wrap_future(outcome)
        except asyncio.CancelledError:

            def given_up() -> None:
                if started:
                    started[0].cancel()

            with contextlib.suppress(RuntimeError):
                loop.call_soon_threadsafe(given_up)
            if opening:
                outcome.add_done_callback(self._closed_late)
            raise

    def _closed_late(self, answered: concurrent.futures.Future[Any]) -> None:
        """Closes a machine whose `open` answered after it was given up."""
        if answered.cancelled() or answered.exception() is not None:
            return
        box = answered.result()
        if not isinstance(box, Sandbox) or not box.managed:
            return
        with self._lock:
            driver, loop = self._made, self._loop
        if driver is None or loop is None or loop.is_closed():
            return

        async def closing() -> None:
            with contextlib.suppress(Exception):
                await driver.close(box)

        with contextlib.suppress(RuntimeError):
            asyncio.run_coroutine_threadsafe(closing(), loop)

    async def can(self) -> frozenset[str]:
        """What the driver does besides opening, closing and checking.

        Each of `sweep`, `discover`, `exec` and `address` that it does.
        """
        driver, _ = await asyncio.to_thread(self._held)
        return frozenset(
            name
            for name, kind in (
                ("sweep", CanSweep),
                ("discover", CanDiscover),
                ("exec", CanExec),
                ("address", CanAddress),
            )
            if isinstance(driver, kind)
        )

    async def schema(self) -> dict[str, Any]:
        """The JSON Schema of the driver's `Config`: the form a runtime is edited in."""
        driver, _ = await asyncio.to_thread(self._held)
        return driver.config.model_json_schema()

    async def validate(self, config: Mapping[str, Any]) -> dict[str, Any]:
        """A runtime's settings as the driver's `Config` reads them, reaching nothing.

        Args:
          config: The runtime's settings, its name under `name`.

        Returns:
          Every field of the `Config`, as JSON holds it, defaults filled in.

        Raises:
          EnvUnavailable: If they are not what the `Config` takes, saying why in its words.
        """
        driver, _ = await asyncio.to_thread(self._held)
        return _config(driver, config).model_dump(mode="json", by_alias=True)

    async def open(
        self,
        config: Mapping[str, Any],
        req: OpenRequest,
    ) -> Sandbox:
        """Brings a machine up for a role, as :meth:`hmz.envdrivers.EnvDriver.open` does.

        A sandbox whose target is `exec` is answered with the `exec://` target of the
        driver's bridge (:func:`hmz.envdrivers.bridge.target`) in its place.

        Args:
          config: The runtime's settings, its name under `name`.
          req: What the role asks; its `progress` is told each line the driver reports.
        """

        async def opening(driver: EnvDriver[Any]) -> Sandbox:
            read = _config(driver, config)
            box = cast("object", await driver.open(read, req))
            if not isinstance(box, Sandbox):
                raise EnvError(f"open answered {type(box).__name__}, not a Sandbox")
            if box.target == BRIDGED:
                if not isinstance(driver, CanExec):
                    raise EnvError(
                        f"open answered the target {BRIDGED}, and the driver has no exec"
                    )
                box = box.model_copy(
                    update={
                        "target": target(
                            self.driver.root, self._site, read.name, box.handle
                        )
                    }
                )
            # Read again from what the driver set alone, as JSON holds it: a field of
            # `resources` the driver did not say is one read off the machine.
            return Sandbox.model_validate(
                box.model_dump(mode="json", exclude_unset=True)
            )

        return await self._call(opening, opening=True)

    async def close(self, box: Sandbox) -> None:
        """Takes a machine `open` brought up down."""

        async def closing(driver: EnvDriver[Any]) -> None:
            await driver.close(box)

        await self._call(closing)

    async def check(self, config: Mapping[str, Any]) -> Check:
        """Says whether a runtime is usable."""

        async def checking(driver: EnvDriver[Any]) -> Check:
            said = cast("object", await driver.check(_config(driver, config)))
            if not isinstance(said, Check):
                raise EnvError(f"check answered {type(said).__name__}, not a Check")
            return said

        return await self._call(checking)

    async def sweep(self, config: Mapping[str, Any]) -> None:
        """Takes down what runs that died left on a runtime, where the driver can."""

        async def sweeping(driver: EnvDriver[Any]) -> None:
            read = _config(driver, config)
            if isinstance(driver, CanSweep):
                await cast("CanSweep[Config]", driver).sweep(read)

        await self._call(sweeping)

    async def discover(self, source: str = "") -> list[dict[str, Any]]:
        """The runtimes the driver finds set up on this machine, each its settings.

        Args:
          source: Where it is to look, as it reads it, or "" for where it looks by default.
        """

        async def discovering(driver: EnvDriver[Any]) -> list[dict[str, Any]]:
            if not isinstance(driver, CanDiscover):
                return []
            finding = cast("CanDiscover[Config]", driver)
            # Passed only where somebody named a place, so that a driver whose `discover`
            # takes no argument is called as well.
            found = (
                await finding.discover(source) if source else await finding.discover()
            )
            return [one.model_dump(mode="json") for one in found]

        return await self._call(discovering)

    async def address(self, address: str) -> dict[str, Any]:
        """The runtime a machine nobody saved is, its settings, as the driver reads it.

        Args:
          address: What `-e` wrote in brackets.

        Raises:
          EnvUnavailable: If the driver takes no such address.
        """

        async def addressing(driver: EnvDriver[Any]) -> dict[str, Any]:
            if not isinstance(driver, CanAddress):
                raise EnvUnavailable(
                    "this env driver reaches no machine nobody saved: name a runtime "
                    "saved for it"
                )
            said = cast("object", await driver.address(address))
            if not isinstance(said, Config):
                raise EnvError(f"address answered {type(said).__name__}, not a Config")
            return said.model_dump(mode="json")

        return await self._call(addressing)


def _config(driver: EnvDriver[Any], given: Mapping[str, Any]) -> Config:
    """A runtime's settings, read as the driver's `Config`.

    Raises:
      EnvUnavailable: If they are not what it takes.
    """
    said = dict(given)
    try:
        return driver.config.model_validate(said)
    except pydantic.ValidationError as why:
        name = said.get("name") or "(none)"
        raise EnvUnavailable(f"the runtime {name} cannot be read: {why}") from None


def _settled(
    outcome: concurrent.futures.Future[Any],
    *,
    result: object = None,
    error: BaseException | None = None,
) -> None:
    """Answers a call, unless it was answered already."""
    with contextlib.suppress(concurrent.futures.InvalidStateError):
        if error is not None:
            outcome.set_exception(error)
        else:
            outcome.set_result(result)


#: Every host of this process, by the process, the driver and where it is.
_HOSTS: dict[tuple[int, str, str], Host] = {}
_guard = threading.Lock()


def _forked() -> None:
    """In a child forked from a process with hosts: lets go of them all.

    Takes no lock, as :meth:`Host.forgotten` says why: the child runs one thread, this one.
    """
    global _guard  # noqa: PLW0603 -- one another thread held at the fork is held for good
    _guard = threading.Lock()
    hosts = list(_HOSTS.values())
    _HOSTS.clear()
    for host in hosts:
        host.forgotten()


os.register_at_fork(after_in_child=_forked)


def hosted(driver: Driver) -> Host:
    """This process's host of a driver: the one it asks everything of that driver.

    The driver is loaded and made the first time it is asked something, not here.
    """
    key = (os.getpid(), driver.id, str(driver.root))
    with _guard:
        host = _HOSTS.get(key)
        if host is None:
            host = _HOSTS[key] = Host(driver)
        return host


def stop_all() -> None:
    """Lets go of every driver this process made, giving up every call of each."""
    with _guard:
        hosts = [host for key, host in _HOSTS.items() if key[0] == os.getpid()]
    for host in hosts:
        host.stop()
