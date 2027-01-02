"""Calling an env driver: the driver, imported into this process, and the loop it runs on.

A driver is imported into its process the first time something is asked of it (:mod:`.loaded`),
with what it depends on installed first, and made there. There is one :class:`Host` of a driver
per process, and so one driver made of it: what it holds -- the machines it is opening, a lock
per name -- is held for every ask of it by this process. A process forked from one holding a
host makes its own when it asks.

Its methods are coroutines, and are called from wherever the process asks.
What a driver holds of the loop it is called on -- an :class:`asyncio.Lock` it made, a
subprocess it started -- is that loop's alone, so every call of one driver is carried out on
one loop of the host's own, run on a thread of its own, started with the first ask: the
caller awaits the call's outcome on its own loop. So a driver's methods are called
concurrently, as :class:`~hmz.envdrivers.EnvDriver` says they may be, and always from the same
loop.

Cancelling an ask cancels the driver's own coroutine on that loop and waits for it to stop; a
machine that came up regardless is closed first. A line of progress the driver reports while it
opens a machine is handed to the callback the ask gave, on the host's thread. What the driver
raises of the errors of :mod:`hmz.envdrivers` (:class:`~hmz.envdrivers.EnvError`,
:class:`~hmz.envdrivers.ResourceUnmet`) is raised to the caller as it is; anything else as an
:class:`~hmz.envdrivers.EnvError` saying what it was; a driver that cannot be loaded or made as
:class:`~hmz.envdrivers.EnvUnavailable`.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import contextlib
import inspect
import logging
import os
import threading
from typing import TYPE_CHECKING, Any, Protocol, cast

import pydantic

from hmz.envdrivers import (
    CanAddress,
    CanDeclareUnfenced,
    CanDiscover,
    CanExec,
    CanSweep,
    Check,
    Config,
    EnvError,
    EnvUnavailable,
    OpenRequest,
    Sandbox,
)
from hmz.envdrivers._shared import asking as questions
from hmz.envdrivers._shared.leaving import LeftUpError
from hmz.envdrivers._shared.threads import to_its_end
from hmz.envdrivers.bridge import BRIDGED, target

from .failing import failed, worded
from .keeping import Kept
from .loaded import made
from .sites import prepared, site

if TYPE_CHECKING:
    from collections.abc import Callable, Coroutine, Mapping
    from pathlib import Path

    from hmz.envdrivers import EnvDriver

    from .finding import Driver

__all__ = ["Host", "hosted", "stop_all"]

_log = logging.getLogger(__name__)

#: How many of a driver's calls may block a thread at once: an `open` waiting in a queue does
#: for as long as the queue takes, and none may keep a `check` waiting for a thread.
_THREADS = 256


class _Package(Protocol):
    """What a host knows of a driver before it is found."""

    @property
    def id(self) -> str: ...

    @property
    def root(self) -> Path: ...


class Host:
    """One driver, made in this process, and the loop every call of it is carried out on."""

    def __init__(
        self, driver: _Package, finds: Callable[[], Driver] | None = None
    ) -> None:
        """Initializes a host whose driver is made the first time it is asked something.

        Args:
          driver: The driver as it was found, or with `finds`, its id and root alone.
          finds: Finds the driver, each time it is to be made; it is made once.
        """
        self._id, self._root = driver.id, driver.root
        self._finds = finds or (lambda: cast("Driver", driver))
        self._kept = Kept()
        self._lock = threading.Lock()
        self._made: EnvDriver[Any] | None = None
        self._site = ""
        #: Whether a declaration made as a coroutine has been told of in the log.
        self._told = False
        self._loop: asyncio.AbstractEventLoop | None = None
        #: Every call being carried out, on the host's loop, and what gives up the questions
        #: its driver asks.
        self._carrying: dict[asyncio.Task[Any], threading.Event] = {}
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
                try:
                    driver = self._finds()
                    site = prepared(driver)
                    self._made = made(driver)
                except BaseException as why:
                    # What is said of loading it is one of these already, and needs no type.
                    text = (
                        why if isinstance(why, (OSError, ValueError)) else worded(why)
                    )
                    raise EnvUnavailable(
                        f"the env driver {self._id} cannot be loaded: {text}"
                    ) from why
                self._site = str(site) if site is not None else ""
            loop = self._loop
            if loop is None or loop.is_closed():
                loop = self._loop = asyncio.new_event_loop()
                threading.Thread(
                    target=self._runs,
                    args=(loop,),
                    name=f"hmz-envdriver-{self._id}",
                    daemon=True,
                ).start()
            return self._made, loop

    @property
    def is_made(self) -> bool:
        """Whether the driver is loaded and made already."""
        return self._made is not None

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
        except (Exception, SystemExit):  # noqa: BLE001 -- one that fails declares nothing
            return None
        if inspect.iscoroutine(said):
            said.close()
            if not self._told:
                self._told = True
                _log.warning(
                    "the env driver %s declares unfenced as a coroutine, which is read as "
                    "declaring nothing: make it a plain method",
                    self._id,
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
                    driver = self._finds()
                    at = site(driver)
                    self._made = made(driver, prepare=False)
                except BaseException:  # noqa: BLE001 -- whatever importing it raises
                    return None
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
        self._kept = Kept()
        self._carrying = {}
        self._pending = {}

    def stop(self) -> None:
        """Lets go of the driver, giving up every call of it; the next ask makes another."""
        with self._lock:
            loop, self._loop, self._made = self._loop, None, None
        if loop is None or loop.is_closed():
            return

        def stopping() -> None:
            for task, gives_up in list(self._carrying.items()):
                # Not those of the loop that took its place, which may have begun already.
                if task.get_loop() is loop:
                    gives_up.set()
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
        loop.set_default_executor(concurrent.futures.ThreadPoolExecutor(_THREADS))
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
        return EnvUnavailable(f"the env driver {self._id} was let go of under the call")

    # --- asking

    async def _call[T](
        self,
        asking: Callable[[EnvDriver[Any]], Coroutine[Any, Any, T]],
        *,
        given_up: Callable[[], Coroutine[Any, Any, None]] | None = None,
    ) -> T:
        """Carries out one call of the driver on the host's loop, and answers its outcome.

        One that is cancelled is over before this is, unless it is cancelled again.

        Args:
          asking: What to call of the driver, given it.
          given_up: Undoes, on the host's loop, what a call that was cancelled did.

        Raises:
          EnvError: The `EnvError` the driver raised, an `EnvError` saying what else it
            raised, or `EnvUnavailable` for a driver that cannot be loaded.
          ResourceUnmet: Likewise.
        """
        driver, loop = await asyncio.to_thread(self._held)
        outcome: concurrent.futures.Future[T] = concurrent.futures.Future()
        # Running, so that awaiting it cancels nothing of it: the driver's task settles it, and
        # a caller that gave the call up leaves no future with an error nobody reads.
        outcome.set_running_or_notify_cancel()
        started: list[asyncio.Task[T]] = []
        gives_up = threading.Event()
        with self._lock:
            held = self._pending.setdefault(loop, set())
            held.add(outcome)
        outcome.add_done_callback(held.discard)

        def landed(task: asyncio.Task[T]) -> None:
            self._carrying.pop(task, None)
            if task.cancelled():
                _settled(
                    outcome,
                    error=self._let_go()
                    if self._loop is not loop
                    else EnvError(f"the env driver {self._id} gave the call up"),
                )
            elif (why := task.exception()) is not None:
                _settled(outcome, error=failed(why))
            else:
                _settled(outcome, result=task.result())

        async def carried() -> T:
            try:
                with questions.until(gives_up):
                    return await asking(driver)
            except (SystemExit, KeyboardInterrupt) as why:
                # Either would end the loop, and every call of the driver with it.
                raise failed(why) from why

        def start() -> None:
            task = loop.create_task(carried())
            started.append(task)
            self._carrying[task] = gives_up
            task.add_done_callback(landed)

        try:
            loop.call_soon_threadsafe(start)
        except RuntimeError:
            raise self._let_go() from None
        try:
            return await asyncio.wrap_future(outcome)
        except asyncio.CancelledError:

            async def stopping() -> None:
                gives_up.set()
                started[0].cancel()
                await asyncio.wait(started)
                if given_up is not None:
                    await given_up()

            await self._on_loop(loop, stopping())
            raise

    async def _on_loop(
        self, loop: asyncio.AbstractEventLoop | None, does: Coroutine[Any, Any, None]
    ) -> None:
        """Does something on the host's loop, to its end even where whoever waits is cancelled.

        Nothing where that loop is gone, and the calls carried out on it with it.
        """
        over = None
        with contextlib.suppress(RuntimeError):  # The loop is closed.
            over = loop and asyncio.run_coroutine_threadsafe(does, loop)
        if loop is None or over is None:
            does.close()
            return
        with self._lock:
            held = self._pending.setdefault(loop, set())
            held.add(over)
        over.add_done_callback(held.discard)
        if loop.is_closed():
            _settled(over)
        with contextlib.suppress(EnvUnavailable):
            await asyncio.shield(asyncio.wrap_future(over))

    async def gives_back(self, handle: str) -> None:
        """Takes a sandbox `open` answered down, unless another `open` answered it too."""
        await self._on_loop(self._loop, self._kept.gives_back(handle))

    @property
    def is_keeping(self) -> bool:
        """Whether a managed sandbox `open` answered, or left up, is up still."""
        return not self._kept.is_empty

    async def closes_all(self) -> None:
        """Takes down every managed sandbox `open` answered that was not closed since."""
        await self._on_loop(self._loop, self._kept.closes_all())

    async def can(self) -> frozenset[str]:
        """What the driver does besides opening, closing and checking.

        Each of `sweep`, `discover`, `exec`, `address` and `unfenced` that it does.
        """
        driver, _ = await asyncio.to_thread(self._held)
        return frozenset(
            name
            for name, kind in (
                ("sweep", CanSweep),
                ("discover", CanDiscover),
                ("exec", CanExec),
                ("address", CanAddress),
                ("unfenced", CanDeclareUnfenced),
            )
            if isinstance(driver, kind)
        )

    async def schema(self) -> dict[str, Any]:
        """The JSON Schema of the driver's `Config`: the form a runtime is edited in."""
        driver, _ = await asyncio.to_thread(self._held)
        return await asyncio.to_thread(driver.config.model_json_schema)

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
        read = await _read(driver, config)
        return read.model_dump(mode="json", by_alias=True)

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
        up: list[str] = []

        async def given_up() -> None:
            while up:
                await self._kept.gives_back(up.pop())

        async def opening(driver: EnvDriver[Any]) -> Sandbox:
            read = await _read(driver, config)
            try:
                box = cast("object", await driver.open(read, req))
            except LeftUpError as left:
                # Whoever asked is told only what ended it, so nobody else will close it.
                self._kept.keeps(driver, left.box)
                up.append(left.box.handle)
                await to_its_end(given_up())
                raise left.error from left
            if not isinstance(box, Sandbox):
                raise EnvError(f"open answered {type(box).__name__}, not a Sandbox")
            self._kept.keeps(driver, box)
            up.append(box.handle)
            try:
                return spelled(driver, read, box)
            except Exception:
                # Nobody is told of it, so nobody else will close it.
                await to_its_end(given_up())
                raise

        def spelled(driver: EnvDriver[Any], read: Config, box: Sandbox) -> Sandbox:
            if box.target == BRIDGED:
                if not isinstance(driver, CanExec):
                    raise EnvError(
                        f"open answered the target {BRIDGED}, and the driver has no exec"
                    )
                box = box.model_copy(
                    update={
                        "target": target(self._root, self._site, read.name, box.handle)
                    }
                )
            # Read again from what the driver set alone, as JSON holds it: a field of
            # `resources` the driver did not say is one read off the machine.
            return Sandbox.model_validate(
                box.model_dump(mode="json", exclude_unset=True)
            )

        return await self._call(opening, given_up=given_up)

    async def close(self, box: Sandbox) -> None:
        """Takes a machine `open` brought up down, however often that takes.

        One that does not go at once raises why, and is tried again from then on.
        """

        async def closing(driver: EnvDriver[Any]) -> None:
            await self._kept.closes(driver, box)

        await self._call(closing)

    async def check(self, config: Mapping[str, Any]) -> Check:
        """Says whether a runtime is usable."""

        async def checking(driver: EnvDriver[Any]) -> Check:
            said = cast("object", await driver.check(await _read(driver, config)))
            if not isinstance(said, Check):
                raise EnvError(f"check answered {type(said).__name__}, not a Check")
            return said

        return await self._call(checking)

    async def sweep(self, config: Mapping[str, Any]) -> None:
        """Takes down what runs that died left on a runtime, where the driver can."""

        async def sweeping(driver: EnvDriver[Any]) -> None:
            read = await _read(driver, config)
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
            return [one.model_dump(mode="json", by_alias=True) for one in found]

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
            return said.model_dump(mode="json", by_alias=True)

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


async def _read(driver: EnvDriver[Any], given: Mapping[str, Any]) -> Config:
    """:func:`_config`, on a thread: a validator is the driver's own code, and may never end."""
    return await asyncio.to_thread(_config, driver, given)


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
