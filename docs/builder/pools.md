---
title: Pools
description: Acquire environments as the flow goes, each a machine of its own, under caps on what one acquire and all of them together may ask for.
---

# Pools

An environment role is one machine, picked before the flow starts. A pool is where the flow gets machines while it runs: it acquires an environment when it needs one, with the resources that job needs, and releases it when the job is done. On a Slurm cluster each acquire is a job of its own; on Docker, a container of its own.

## Declare a pool

A pool role is typed as `EnvPool[E]`, where `E` is an `Env` subclass. `E`'s mixins say what every environment from the pool can do, and its resource attributes the least each one has. The pool's own mixins cap what one acquire, and every acquire held at once, may ask for.

::: code-group

```python [.hmz/flows/tune/__init__.py]
import asyncio

from hmz.flows import (
    BashEnvMixin,
    Env,
    EnvPool,
    FilesEnvMixin,
    GPUEnvMixin,
    GPUEnvPoolMixin,
    ImageEnvMixin,
    LocalEnv,
    ShellEnvMixin,
    flow,
)


class Bench(Env, BashEnvMixin, FilesEnvMixin, GPUEnvMixin, ImageEnvMixin):
    """A machine to benchmark a kernel on."""

    gpu_count = 1
    image = "nvcr.io/nvidia/pytorch:26.10-py3"


class Benches(EnvPool[Bench], GPUEnvPoolMixin):
    max_gpu_count = 8  # one acquire asks for at most 8 GPUs
    total_gpu_count = 16  # every bench held at once, at most 16 together


class Repo(LocalEnv, ShellEnvMixin, FilesEnvMixin): ...


@flow
async def tune(task: str, repo: Repo, benches: Benches) -> list[str]:
    """Benchmark the kernel on four machines at once."""
    source = await repo.read("kernel.cu")

    async def bench(gpus: int) -> str:
        async with benches.acquire(gpu_count=gpus) as box:
            await box.write("kernel.cu", source)
            _, out, _ = await box.exec("nvcc -O3 kernel.cu -o k && ./k")
            return out

    return await asyncio.gather(*(bench(gpus) for gpus in (2, 4, 4, 8)))
```

```toml [.hmz/flows/tune/hmz.toml]
format = "0"
type = "flow"
id = "tune"
name = "Tune"

[entries.tune]
function = "__init__:tune"
```

:::

`benches: Benches` declares a pool role named `benches`. Pools can also be grouped in an `EnvPoolCollection` subclass, taken as one parameter or given to `@flow` as `pools=`.

| Mixin | Attributes | Caps |
| --- | --- | --- |
| `CPUEnvPoolMixin` | `max_cpu_count`, `total_cpu_count` | CPUs. |
| `MemoryEnvPoolMixin` | `max_memory`, `total_memory` | Memory, in bytes. |
| `GPUEnvPoolMixin` | `max_gpu_count`, `total_gpu_count`, `max_gpu_memory` | GPUs, and memory per GPU (which has no total). |

Every cap is `None` by default, which is no cap. `E` cannot be a `LocalEnv`: that is the workspace the run started in, and there is only one.

`ComputeEnvPoolMixin` bundles the CPU and memory caps, and `AcceleratedEnvPoolMixin` adds the GPU caps. To bind a pool to one driver, type it as that driver's pool type, such as `class Jobs(SlurmEnvPool[Job])`: it includes the caps, and `-e jobs=` then takes `slurm` only. See [Environments](../reference/environments.md#driver-typed-roles).

## Acquire and release

`acquire()` asks for `E`'s own amounts; pass `cpu_count`, `memory`, `gpu_count` or `gpu_memory` to ask for more. Each acquire is a fresh environment with an empty workdir of its own.

- **`async with benches.acquire(...) as env:`** releases the environment when the block is left, however it is left.
- **`env = await benches.acquire(...)`** hands it to you; call `await env.release()` when you are done. Releasing twice does nothing.
- An environment you never release is released when the flow call that acquired it ends.

An acquire that would take the pool over a `total_` cap waits until enough is released, and the wait counts against the flow's duration budget. An acquire that asks for less than `E` declares, more than a `max_` cap, or more than a `total_` cap on its own raises `ValueError` straight away.

`release()` works on what the flow made: an environment it acquired, or one it derived (a temporary copy or scratch directory is removed, a subdirectory or worktree is left where it is). Calling it on an environment the flow was handed raises `CapabilityNotGranted`.

## Give a pool where to bring machines up

A pool role is filled the way an environment role is, with `-e`. Environment roles and pool roles share one set of names.

```bash
hmz run -f @local/tune -a writer=claude/sonnet -e benches=slurm@cluster -p budget.duration=2h "make it faster"
```

Every acquire is brought up on that runtime with the amounts it asks for, and moves down the runtime's fallback list where it cannot be held, as an environment role does. A machine with less than the acquire asked for raises `ResourceUnmet`.

## Pass a pool to another flow

A flow that calls another can pass it a pool it was handed, under the callee's own pool role. The callee's `max_` caps hold for its own acquires, and everything either flow holds counts against the caller's `total_` caps.

```python
result = await sweep(task, agents={}, envs={}, params=SweepParams(), pools={"boxes": benches})
```

## Test a flow with pools

Move what the flow does with its machines into a function that takes the pool:

```python
async def measured(source: bytes, benches: Benches) -> list[str]:
    async def bench(gpus: int) -> str:
        async with benches.acquire(gpu_count=gpus) as box:
            await box.write("kernel.cu", source)
            _, out, _ = await box.exec("nvcc -O3 kernel.cu -o k && ./k")
            return out

    return await asyncio.gather(*(bench(gpus) for gpus in (2, 4, 4, 8)))
```

The flow is then `return await measured(await repo.read("kernel.cu"), benches)`. Test the function with a pool of your own, whose `acquire` gives a stand-in for a machine:

```python
# tests/test_tune.py
import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from tune import measured


class Bench:
    """Stands in for a machine, and says how many GPUs it was acquired with."""

    def __init__(self, gpus: int) -> None:
        self.gpus = gpus
        self.files: dict[str, bytes] = {}

    async def write(self, path: str, data: bytes) -> None:
        self.files[path] = data

    async def exec(self, command: str) -> tuple[int, str, str]:
        assert "kernel.cu" in self.files
        return 0, f"{self.gpus} GPUs", ""


class Benches:
    """Stands in for the pool, and counts what is held."""

    def __init__(self) -> None:
        self.held = 0

    @asynccontextmanager
    async def acquire(self, *, gpu_count: int) -> AsyncIterator[Bench]:
        self.held += gpu_count
        yield Bench(gpu_count)
        self.held -= gpu_count


def test_every_bench_is_measured_and_released() -> None:
    benches = Benches()

    assert asyncio.run(measured(b"kernel", benches)) == ["2 GPUs", "4 GPUs", "4 GPUs", "8 GPUs"]
    assert benches.held == 0
```

A stand-in holds the flow to no cap. To test the caps, run the flow on the runtime you mean to use. See [Test a flow](testing.md).
