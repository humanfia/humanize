"""Pools: environments a flow acquires as it goes, under caps on what each and all ask for."""

from __future__ import annotations

import asyncio
import collections.abc
from typing import TYPE_CHECKING, Any, NotRequired, cast

import pytest

from hmz.flows import (
    AgentCollection,
    CapabilityMissing,
    CapabilityNotGranted,
    CPUEnvMixin,
    CPUEnvPoolMixin,
    Env,
    EnvCollection,
    EnvPool,
    EnvPoolCollection,
    FilesEnvMixin,
    FlowDefinitionError,
    FlowParams,
    GPUEnvMixin,
    GPUEnvPoolMixin,
    LocalEnv,
    MissingRole,
    RequirementError,
    ResourceUnmet,
    ScratchDirEnvMixin,
    ShellEnvMixin,
    flow,
)
from hmz.runtime.flowing.fakes import FakeEnvDriver, run_fake
from hmz.runtime.flowing.spi import ENV_CAPABILITIES

if TYPE_CHECKING:
    from hmz.runtime.flowing.declaring import EnvRole
    from hmz.runtime.flowing.engine import FlowImpl


class Bench(Env, ShellEnvMixin, FilesEnvMixin, GPUEnvMixin):
    _gpu_count = 1


class Benches(EnvPool[Bench], GPUEnvPoolMixin):
    max_gpu_count = 4
    total_gpu_count = 4


class Pools(EnvPoolCollection):
    benches: Benches


class Agents(AgentCollection):
    pass


class Envs(EnvCollection):
    pass


class Here(LocalEnv, ScratchDirEnvMixin):
    pass


class HereEnvs(EnvCollection):
    here: Here


class Opened:
    """A pool source that remembers every fake it opened and what it was asked for."""

    def __init__(self, *, gpus: int | None = None) -> None:
        self.opened: list[FakeEnvDriver] = []
        self.asked: list[EnvRole] = []
        self.gpus = gpus

    async def __call__(self, role: EnvRole) -> FakeEnvDriver:
        self.asked.append(role)
        driver = FakeEnvDriver(
            workdir="/pool",
            gpu_count=role.gpu_count if self.gpus is None else self.gpus,
        )
        self.opened.append(driver)
        return driver


def _pooled(fn: Any) -> Any:
    return flow(agents=Agents, envs=Envs, params=FlowParams, pools=Pools)(fn)


async def test_an_acquire_is_a_fresh_empty_environment_of_the_pools_type() -> None:
    source = Opened()

    @_pooled
    async def tune(
        task: str, *, agents: Any, envs: Any, params: Any, pools: Any, ctx: Any
    ) -> Any:
        first = await pools["benches"].acquire()
        second = await pools["benches"].acquire(gpu_count=2)
        await first.write("x", b"1")
        with pytest.raises(FileNotFoundError):
            await second.read("x")
        with pytest.raises(CapabilityNotGranted):
            await first.derive_scratch("no")
        return first.workdir != second.workdir, first.role

    assert await run_fake(tune, pools={"benches": source}) == (True, "benches")
    assert [one.gpu_count for one in source.asked] == [1, 2]
    # Each released as the call ended: its scratch directory removed, its machine stopped.
    assert [one.closed for one in source.opened] == [1, 1]
    assert [one.scratches for one in source.opened] == [[], []]


@pytest.mark.parametrize(
    ("asked", "error"),
    [
        ({"gpu_count": 0}, ValueError),
        ({"gpu_count": 5}, ValueError),
        ({"gpu_count": True}, TypeError),
        ({"gpu_count": "2"}, TypeError),
    ],
)
async def test_an_acquire_out_of_bounds_is_refused_holding_nothing(
    asked: dict[str, Any], error: type[Exception]
) -> None:
    source = Opened()

    @_pooled
    async def tune(
        task: str, *, agents: Any, envs: Any, params: Any, pools: Any, ctx: Any
    ) -> Any:
        with pytest.raises(error):
            pools["benches"].acquire(**asked)
        # Nothing held: the whole total is still there for one acquire after the other.
        for _ in range(2):
            async with pools["benches"].acquire(gpu_count=4):
                pass

    await run_fake(tune, pools={"benches": source})
    assert len(source.opened) == 2


async def test_acquires_wait_for_room_under_the_total_cap() -> None:
    held = 0
    peak = 0

    @_pooled
    async def tune(
        task: str, *, agents: Any, envs: Any, params: Any, pools: Any, ctx: Any
    ) -> Any:
        async def one() -> None:
            nonlocal held, peak
            async with pools["benches"].acquire(gpu_count=2):
                held += 2
                peak = max(peak, held)
                await asyncio.sleep(0.01)
                held -= 2

        await asyncio.gather(*(one() for _ in range(6)))

    await run_fake(tune, pools={"benches": Opened()})
    assert peak == 4


async def test_leaving_the_block_releases_however_it_is_left() -> None:
    source = Opened()

    @_pooled
    async def tune(
        task: str, *, agents: Any, envs: Any, params: Any, pools: Any, ctx: Any
    ) -> Any:
        with pytest.raises(KeyError):
            async with pools["benches"].acquire(gpu_count=4):
                raise KeyError
        assert source.opened[0].closed == 1
        # Its share is back: the whole total can be acquired again.
        async with pools["benches"].acquire(gpu_count=4):
            pass

    await run_fake(tune, pools={"benches": source})


async def test_a_cancelled_wait_holds_nothing() -> None:
    source = Opened()

    @_pooled
    async def tune(
        task: str, *, agents: Any, envs: Any, params: Any, pools: Any, ctx: Any
    ) -> Any:
        full = await pools["benches"].acquire(gpu_count=4)
        waiting = asyncio.ensure_future(pools["benches"].acquire(gpu_count=1))
        await asyncio.sleep(0.01)
        waiting.cancel()
        with pytest.raises(asyncio.CancelledError):
            await waiting
        await full.release()
        async with pools["benches"].acquire(gpu_count=4):
            pass

    await run_fake(tune, pools={"benches": source})
    assert len(source.opened) == 2


async def test_a_machine_short_of_the_request_is_refused_and_gives_its_share_back() -> (
    None
):
    source = Opened(gpus=0)

    @_pooled
    async def tune(
        task: str, *, agents: Any, envs: Any, params: Any, pools: Any, ctx: Any
    ) -> Any:
        with pytest.raises(ResourceUnmet):
            await pools["benches"].acquire(gpu_count=4)
        source.gpus = None
        async with pools["benches"].acquire(gpu_count=4):
            pass

    await run_fake(tune, pools={"benches": source})
    assert source.opened[0].closed == 1


async def test_a_machine_without_the_types_mixins_is_refused() -> None:
    async def bare(role: EnvRole) -> FakeEnvDriver:
        return FakeEnvDriver(
            capabilities=ENV_CAPABILITIES - {FilesEnvMixin}, gpu_count=role.gpu_count
        )

    @_pooled
    async def tune(
        task: str, *, agents: Any, envs: Any, params: Any, pools: Any, ctx: Any
    ) -> Any:
        with pytest.raises(CapabilityMissing):
            await pools["benches"].acquire()

    await run_fake(tune, pools={"benches": bare})


async def test_an_acquire_is_a_whole_coroutine_and_starts_only_when_driven() -> None:
    source = Opened()

    @_pooled
    async def tune(
        task: str, *, agents: Any, envs: Any, params: Any, pools: Any, ctx: Any
    ) -> Any:
        acquiring = pools["benches"].acquire()
        assert isinstance(acquiring, collections.abc.Coroutine)
        acquiring.close()
        assert source.opened == []
        thrown = pools["benches"].acquire()
        with pytest.raises(LookupError):
            thrown.throw(LookupError)
        assert source.opened == []
        env = await pools["benches"].acquire()
        await env.release()

    await run_fake(tune, pools={"benches": source})
    assert len(source.opened) == 1


async def test_release_lets_go_of_what_the_flow_made_and_refuses_what_it_was_handed() -> (
    None
):
    @flow(agents=Agents, envs=HereEnvs, params=FlowParams)
    async def made(task: str, *, agents: Any, envs: Any, params: Any, ctx: Any) -> Any:
        here = envs["here"]
        with pytest.raises(CapabilityNotGranted):
            await here.release()
        scratch = await here.derive_scratch("s")
        sub = await here.derive_subdir(subdir="d")
        await scratch.release()
        await scratch.release()
        await sub.release()
        return here.driver.scratches

    assert await run_fake(made) == []


async def test_a_pool_passed_to_a_callee_shares_what_is_held() -> None:
    held = 0
    peak = 0

    class Small(EnvPool[Bench], GPUEnvPoolMixin):
        max_gpu_count = 1

    class SmallPools(EnvPoolCollection):
        mine: Small

    @flow(agents=Agents, envs=Envs, params=FlowParams, pools=SmallPools)
    async def inner(
        task: str, *, agents: Any, envs: Any, params: Any, pools: Any, ctx: Any
    ) -> Any:
        nonlocal held, peak
        with pytest.raises(ValueError, match="1 at most"):
            pools["mine"].acquire(gpu_count=2)
        async with pools["mine"].acquire() as env:
            held += 1
            peak = max(peak, held)
            await asyncio.sleep(0.01)
            held -= 1
            return env.role

    @_pooled
    async def outer(
        task: str, *, agents: Any, envs: Any, params: Any, pools: Any, ctx: Any
    ) -> Any:
        async with pools["benches"].acquire(gpu_count=2):
            return await asyncio.gather(
                *(
                    inner(
                        task,
                        agents={},
                        envs={},
                        params=FlowParams(),
                        pools={"mine": pools["benches"]},
                    )
                    for _ in range(4)
                )
            )

    assert await run_fake(outer, pools={"benches": Opened()}) == ["mine"] * 4
    # Two of the four GPUs held by the caller leave two for the callees at once.
    assert peak == 2


async def test_a_callee_given_no_pool_or_another_thing_is_refused() -> None:
    @flow(agents=Agents, envs=Envs, params=FlowParams, pools=Pools)
    async def inner(
        task: str, *, agents: Any, envs: Any, params: Any, pools: Any, ctx: Any
    ) -> Any:
        return None

    @_pooled
    async def outer(
        task: str, *, agents: Any, envs: Any, params: Any, pools: Any, ctx: Any
    ) -> Any:
        with pytest.raises(MissingRole):
            await inner(task, agents={}, envs={}, params=FlowParams())
        with pytest.raises(RequirementError):
            await inner(
                task,
                agents={},
                envs={},
                params=FlowParams(),
                pools=cast("Any", {"benches": 1}),
            )

    await run_fake(outer, pools={"benches": Opened()})


async def test_a_run_needs_every_required_pool_and_no_other() -> None:
    class Optional(EnvPoolCollection):
        benches: NotRequired[Benches]

    @_pooled
    async def tune(
        task: str, *, agents: Any, envs: Any, params: Any, pools: Any, ctx: Any
    ) -> Any:
        return None

    @flow(agents=Agents, envs=Envs, params=FlowParams, pools=Optional)
    async def maybe(
        task: str, *, agents: Any, envs: Any, params: Any, pools: Any, ctx: Any
    ) -> Any:
        return dict(pools)

    with pytest.raises(RequirementError, match="no pool role 'other'"):
        await run_fake(tune, pools={"other": Opened()})
    assert await run_fake(maybe) == {}


def test_a_pool_declaration_is_checked() -> None:
    class Pooled(EnvPoolCollection):
        benches: Benches

    async def fine(
        task: str, *, agents: Any, envs: Any, params: Any, pools: Any, ctx: Any
    ) -> Any:
        return None

    async def unpooled(
        task: str, *, agents: Any, envs: Any, params: Any, ctx: Any
    ) -> Any:
        return None

    with pytest.raises(FlowDefinitionError, match="`pools` as a keyword"):
        flow(agents=Agents, envs=Envs, params=FlowParams, pools=Pooled)(
            cast("Any", unpooled)
        )
    with pytest.raises(FlowDefinitionError, match="not an EnvPoolCollection"):
        flow(
            agents=Agents,
            envs=Envs,
            params=FlowParams,
            pools=cast("Any", dict),
        )(fine)


@pytest.mark.parametrize(
    ("annotation", "message"),
    [
        ("EnvPool[Here]", "LocalEnv"),
        ("Bench", "not an EnvPool"),
        ("Undercut", "under the 1"),
        ("Badcap", "whole number"),
    ],
)
async def test_a_pool_role_is_checked_when_resolved(
    annotation: str, message: str
) -> None:
    class Undercut(EnvPool[Bench], GPUEnvPoolMixin):
        total_gpu_count = 0

    class Badcap(EnvPool[Bench], CPUEnvPoolMixin):
        max_cpu_count = cast("int", 1.5)

    # Resolved against the namespace the decorator is written in: these two among it.
    _ = (Undercut, Badcap)
    collection = cast(
        "type[EnvPoolCollection]",
        type("Bad", (EnvPoolCollection,), {"__annotations__": {"p": annotation}}),
    )

    async def fn(
        task: str, *, agents: Any, envs: Any, params: Any, pools: Any, ctx: Any
    ) -> Any:
        return None

    made = flow(agents=Agents, envs=Envs, params=FlowParams, pools=collection)(fn)
    with pytest.raises(FlowDefinitionError, match=message):
        await run_fake(made)


async def test_an_environment_and_a_pool_role_share_names() -> None:
    class Clash(EnvCollection):
        benches: Bench

    @flow(agents=Agents, envs=Clash, params=FlowParams, pools=Pools)
    async def clash(
        task: str, *, agents: Any, envs: Any, params: Any, pools: Any, ctx: Any
    ) -> Any:
        return None

    with pytest.raises(FlowDefinitionError, match="both an environment and a pool"):
        cast("FlowImpl", clash).describe()


def test_described_pools_carry_the_type_and_caps() -> None:
    class Sized(Env, CPUEnvMixin, GPUEnvMixin):
        _cpu_count = 2
        _gpu_count = 1

    class SizedPools(EnvPoolCollection):
        sized: EnvPool[Sized]

    @flow(agents=Agents, envs=Envs, params=FlowParams, pools=SizedPools)
    async def sized(
        task: str, *, agents: Any, envs: Any, params: Any, pools: Any, ctx: Any
    ) -> Any:
        return None

    (role,) = cast("FlowImpl", sized).describe().pools
    assert (role.name, role.env.declared, role.env.cpu_count, role.max_gpu_count) == (
        "sized",
        Sized,
        2,
        None,
    )
    assert sized.expected_pools is SizedPools
