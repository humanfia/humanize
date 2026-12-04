"""Pools: where a flow acquires environments as it goes, under caps on what each asks for.

A pool role is filled not with an environment but with a way to open one -- an
:data:`EnvSource`, which a run's way in makes from the `-e` naming the role, or a test from
a fake -- and the run keeps one :class:`Pool` per role it was started with: what is held from
it at once, which every call handed the pool shares, and the caps on that. What a flow is
handed is a :class:`PoolView`, which checks what one acquire asks against its own role, waits
for room under the pool's caps, opens an environment, and hands back a view of a scratch
directory beside the environment's workdir: empty, and the acquire's own.

An environment acquired is held by the call that acquired it, as a temporary copy is: let go
of by `release`, or else when that call ends.
"""

from __future__ import annotations

import asyncio
import collections.abc
import dataclasses
import itertools
from typing import TYPE_CHECKING, Any, cast

from hmz.flows import RequirementError

from .viewing import EnvView, HeldEnv

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Coroutine, Generator
    from types import TracebackType

    from .declaring import EnvRole, PoolRole
    from .engine import Call, FlowImpl
    from .spi import EnvDriver

__all__ = ["Acquire", "Ask", "EnvSource", "Lease", "Pool", "PoolView", "pool_of"]

#: What opens an environment for one acquire: given the pool's environment role with the
#: amounts this acquire asks for, the environment, probed and holding them.
type EnvSource = Callable[[EnvRole], Awaitable[EnvDriver]]


@dataclasses.dataclass(frozen=True, slots=True)
class Ask:
    """What one acquire asks for."""

    cpu_count: int
    memory: int
    gpu_count: int
    gpu_memory: int


class Pool:
    """One pool role of the flow a run was started with: its source, and what is held.

    Every call handed the pool shares it, and so what is held from it at once and the caps
    on that: the role's at the top of the run.
    """

    __slots__ = ("_cond", "_cpus", "_gpus", "_memory", "_numbers", "role", "source")

    def __init__(self, role: PoolRole, source: EnvSource) -> None:
        self.role = role
        self.source = source
        self._cond = asyncio.Condition()
        self._cpus = 0
        self._memory = 0
        self._gpus = 0
        self._numbers = itertools.count(1)

    def number(self) -> int:
        """The next acquire's number, which tells its scratch directory from the others."""
        return next(self._numbers)

    def _room(self, ask: Ask) -> bool:
        role = self.role
        return all(
            cap is None or held + asked <= cap
            for held, asked, cap in (
                (self._cpus, ask.cpu_count, role.total_cpu_count),
                (self._memory, ask.memory, role.total_memory),
                (self._gpus, ask.gpu_count, role.total_gpu_count),
            )
        )

    async def take(self, ask: Ask) -> None:
        """Counts an acquire as held, once there is room under the caps for it."""
        async with self._cond:
            await self._cond.wait_for(lambda: self._room(ask))
            self._cpus += ask.cpu_count
            self._memory += ask.memory
            self._gpus += ask.gpu_count

    async def give(self, ask: Ask) -> None:
        """Counts an acquire as held no more, which may make room for one waiting."""
        async with self._cond:
            self._cpus -= ask.cpu_count
            self._memory -= ask.memory
            self._gpus -= ask.gpu_count
            self._cond.notify_all()


class Lease:
    """One environment acquired: what is let go of when it is released.

    Its scratch directory, then the machine opened for it, then its share of the pool. Kept
    by the call that acquired it, which releases it as it ends where the flow has not.
    """

    __slots__ = ("_ask", "_driver", "_id", "_node", "_pool", "_released", "_root")

    def __init__(
        self,
        pool: Pool,
        ask: Ask,
        root: EnvDriver,
        driver: EnvDriver,
        scratch: str,
        node: Call,
    ) -> None:
        self._pool = pool
        self._ask = ask
        self._root = root
        self._driver = driver
        self._id = scratch
        self._node = node
        self._released = False

    def __repr__(self) -> str:
        return f"<lease {self._pool.role.name}: {self._id}>"

    async def release(self) -> None:
        """Lets the environment go: its directory, its machine, its share. Once."""
        if self._released:
            return
        self._released = True
        run = self._node.run
        run.dropped_env(self._driver)
        node = self._node
        if node.res is not None:
            node.res.pop(id(self), None)
        try:
            try:
                await self._root.destroy_scratch(self._id)
            finally:
                await self._root.close()
        finally:
            await self._pool.give(self._ask)


class PoolView:
    """A pool, as one flow is handed it: the run's pool, and what the role declared.

    Answers to :class:`hmz.flows.EnvPool`.
    """

    __slots__ = ("_flow", "_node", "_pool", "_role")

    def __init__(self, pool: Pool, role: PoolRole, node: Call, flow: FlowImpl) -> None:
        self._pool = pool
        self._role = role
        self._node = node
        self._flow = flow

    def __repr__(self) -> str:
        return f"<pool {self._role.name}>"

    @property
    def pool(self) -> Pool:
        """The run's pool underneath, for the runtime's own use."""
        return self._pool

    def acquire(
        self,
        *,
        cpu_count: int | None = None,
        memory: int | None = None,
        gpu_count: int | None = None,
        gpu_memory: int | None = None,
    ) -> Acquire:
        role = self._role
        env = role.env
        top = self._pool.role
        said: list[int] = []
        for asked, floor, cap, total, what in (
            (cpu_count, env.cpu_count, role.max_cpu_count, top.total_cpu_count, "CPUs"),
            (memory, env.memory, role.max_memory, top.total_memory, "bytes of memory"),
            (gpu_count, env.gpu_count, role.max_gpu_count, top.total_gpu_count, "GPUs"),
            (
                gpu_memory,
                env.gpu_memory,
                role.max_gpu_memory,
                None,
                "bytes of memory per GPU",
            ),
        ):
            amount = cast("object", floor if asked is None else asked)
            if isinstance(amount, bool) or not isinstance(amount, int):
                raise TypeError(f"{role.name}: {amount!r} {what} is not a whole number")
            if amount < floor:
                raise ValueError(
                    f"{role.name}: {amount} {what} asked for, and each of its "
                    f"environments needs {floor}"
                )
            if cap is not None and amount > cap:
                raise ValueError(
                    f"{role.name}: {amount} {what} asked for, and one acquire may ask "
                    f"for {cap} at most"
                )
            if total is not None and amount > total:
                raise ValueError(
                    f"{role.name}: {amount} {what} asked for, and every environment held "
                    f"at once may ask for {total} together"
                )
            said.append(amount)
        return Acquire(self, Ask(*said))

    async def acquired(self, ask: Ask) -> EnvView:
        """An environment acquired for an ask already checked: what an `Acquire` awaits."""
        node = self._node
        node.check()
        pool = self._pool
        role = self._role
        await pool.take(ask)
        try:
            asked = dataclasses.replace(
                role.env,
                cpu_count=ask.cpu_count,
                memory=ask.memory,
                gpu_count=ask.gpu_count,
                gpu_memory=ask.gpu_memory,
                resources=True,
            )
            root = await pool.source(asked)
            number = pool.number()
            scratch = f"hmz-pool-{role.name}-{number}"
            try:
                _held_to(self._flow, asked, root)
                driver = await root.derive_scratch(scratch)
            except BaseException:
                await asyncio.shield(root.close())
                raise
        except BaseException:
            await asyncio.shield(pool.give(ask))
            raise
        run = node.run
        lease = Lease(pool, ask, root, driver, scratch, node)
        chain = f"{root.backend}@{root.provider}{driver.workdir}"
        view = EnvView(driver, role.env.grant, node, role.name, chain)
        run.holds(HeldEnv(role.name, chain, None, driver, role.env.grant.capabilities))
        run.releases[id(driver)] = lease.release
        node.hold(lease)
        return view


def _held_to(flow: FlowImpl, role: EnvRole, driver: EnvDriver) -> None:
    """Refuses an environment opened for an acquire that cannot be what the pool hands out.

    Raises:
      CapabilityMissing: If the machine cannot do what the pool's environment type declares.
      ResourceUnmet: If it has less than was asked for.
    """
    from .engine import _serves_env, meets  # pyright: ignore[reportPrivateUsage]

    _serves_env(flow, role, driver)
    meets(role, driver, flow)


class Acquire(collections.abc.Coroutine[Any, Any, EnvView]):
    """An acquire under way: a coroutine to await, or entered and released as it is left.

    The whole of `collections.abc.Coroutine`, so whatever drives coroutines by hand --
    `send`, `throw`, `close` -- drives it too. Nothing is acquired until it is first driven.
    """

    __slots__ = ("_ask", "_coro", "_env", "_view")

    def __init__(self, view: PoolView, ask: Ask) -> None:
        self._view = view
        self._ask = ask
        self._coro: Coroutine[Any, Any, EnvView] | None = None
        self._env: EnvView | None = None

    def __repr__(self) -> str:
        return f"<acquiring {self._view!r}>"

    def _inner(self) -> Coroutine[Any, Any, EnvView]:
        coro = self._coro
        if coro is None:
            coro = self._coro = self._view.acquired(self._ask)
        return coro

    def __await__(self) -> Generator[Any, None, EnvView]:
        return self._inner().__await__()

    def send(self, value: Any, /) -> Any:
        return self._inner().send(value)

    def throw(
        self,
        typ: type[BaseException] | BaseException,
        val: object = None,
        tb: TracebackType | None = None,
        /,
    ) -> Any:
        coro = self._inner()
        if val is None and tb is None:
            return coro.throw(typ)
        return coro.throw(typ, val, tb)  # pyright: ignore[reportCallIssue, reportArgumentType, reportUnknownVariableType]

    def close(self) -> None:
        if self._coro is not None:
            self._coro.close()

    async def __aenter__(self) -> EnvView:
        if self._env is not None or self._coro is not None:
            raise RuntimeError("an acquire is awaited or entered once")
        self._env = await self._inner()
        return self._env

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        env = self._env
        if env is not None:
            await asyncio.shield(env.release())


def pool_of(role: PoolRole, given: object, node: Call, flow: FlowImpl) -> PoolView:
    """The view of what a caller passed for a pool role.

    Raises:
      RequirementError: If it is not a pool the run handed out.
    """
    if type(given) is not PoolView:
        raise RequirementError(
            f"{flow.ref}: {role.name!r} was given {given!r}, which is not a pool the run "
            "handed out"
        )
    return PoolView(given.pool, role, node, flow)
