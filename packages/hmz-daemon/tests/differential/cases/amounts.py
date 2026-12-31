"""What a flow reads of the machine of an environment: its CPUs, memory and GPUs."""

from __future__ import annotations

import json
import sys
import time
from typing import TYPE_CHECKING, Any

from sides import PATIENCE

from . import case
from .chat import AGENT, standin
from .epic import attached, rests, saves
from .held import another_machine

if TYPE_CHECKING:
    from sides import Side

    from . import Meant

#: What it finds is held to what the flow measures itself, so that it is the same wherever this is
#: run. The GPUs are those a stand-in of `nvidia-smi` says, and so are the CPUs of another machine,
#: which `nproc` says there.
READS = '''
import asyncio
import json
import os
from pathlib import Path

from hmz.flows import (
    Agent,
    AgentCollection,
    CPUEnvMixin,
    CPUEnvPoolMixin,
    Env,
    EnvCollection,
    EnvPool,
    EnvPoolCollection,
    FlowParams,
    GPUEnvMixin,
    LocalEnv,
    MemoryEnvMixin,
    ShellEnvMixin,
    SubdirEnvMixin,
    flow,
)


class Least(Env, CPUEnvMixin, MemoryEnvMixin, GPUEnvMixin, SubdirEnvMixin):
    cpu_count = 1
    memory = 5
    gpu_count = 1
    gpu_memory = 7


class Box(Env, ShellEnvMixin, CPUEnvMixin):
    cpu_count = 1


class Boxes(EnvPool[Box], CPUEnvPoolMixin):
    max_cpu_count = 1
    total_cpu_count = 1


class Agents(AgentCollection):
    worker: Agent


class Envs(EnvCollection):
    least: Least
    plain: LocalEnv


class Pools(EnvPoolCollection):
    boxes: Boxes


class One(EnvCollection):
    plain: LocalEnv


def found(env):
    cpus, memory = env.cpu_count, env.memory
    # Which a Mac has not.
    may = getattr(os, "sched_getaffinity", None)
    here = len(may(0)) if may else os.cpu_count()
    whole = os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")
    return {
        "CPUs": "every one" if cpus == here else cpus,
        "memory": "all" if memory == whole else memory,
        "GPUs": [env.gpu_count, env.gpu_memory],
        "types": sorted({type(one).__name__ for one in (cpus, memory)}),
    }


@flow(envs=One)
async def measures(task, *, envs, ctx):
    """Reads them of what it is handed."""
    return found(envs.plain)


@flow(agents=Agents, envs=Envs, pools=Pools, resumable=True)
async def reads(task, *, agents, envs, pools, ctx):
    """Reads them of every environment it can have."""
    has = {"plain": envs.plain}
    if "kept" not in ctx.state:
        ctx.state["kept"] = found(envs.plain)
    said = {
        "kept": ctx.state["kept"],
        "called": await measures(task, agents={}, envs=has, params=FlowParams()),
        "least": found(envs.least),
        "plain": found(envs.plain),
        "of the class": [Least.cpu_count, Least.memory, Least.gpu_count, Least.gpu_memory],
        "derived": found(await envs.least.derive_subdir(subdir="within")),
    }
    async with pools.boxes.acquire() as box:
        said["acquired"] = found(box)
    Path("found.json").write_text(json.dumps(said))
    while not Path("go").exists():
        await asyncio.sleep(0.05)
    return said
'''

MANIFEST = """\
format = "0"
type = "flow"
id = "amounts"
name = "amounts"

[entries.reads]
function = "__init__:reads"
description = "Reads them of every environment it can have."

[entries.measures]
function = "__init__:measures"
description = "Reads them of what it is handed."
"""


def kept_apart(stamp: int) -> dict[str, Meant]:
    """That an epic's `host.log` has where the copy of the other machine's directory is kept.

    That machine is this one, so the directory at that path here is the very one: a copy there, as
    Python makes it, would take the place of its files. On Linux alone is any made.
    """
    line = (
        "hmz-daemon: ssh:ssh://box: <root>/there/home/work/within may be this machine's own "
        "directory: what agents here work in is kept apart from it\n"
    )

    def made(said: Any) -> object:
        return {"mode": "0o600", "text": line} if said == "<absent>" else None

    at = rf"/files/data/hmz/epics/<root>-project/<stamp {stamp}>/host\.log"
    why = "a copy kept at the path of the project itself would replace its files"
    return {at: (why, made)} if sys.platform == "linux" else {}


def gpus(on: Side, *mib: int) -> None:
    """Has the machine have these GPUs, of so much memory each."""
    said = "".join(f"{n}, GPU-{n}, {one}\n" for n, one in enumerate(mib))
    on.program("nvidia-smi", f"print({said!r}, end='')\n")


@case(differs=kept_apart(1) | kept_apart(2))
def of_a_machine(on: Side) -> None:
    """Of environments here and on another machine, and of those of a run picked up.

    The machine has other GPUs by then. What the flow kept of them before is as it was.
    """
    on.program("claude", standin())
    where, at = str(on.project), on.project / "amounts"
    at.mkdir()
    (at / "__init__.py").write_text(READS)
    (at / "hmz.toml").write_text(MANIFEST)
    good: dict[str, Any] = {
        "flow": "./amounts:reads", "agents": {"worker": AGENT}, "budget": {"duration": 600},
        "envs": {"least": f"ssh@[box]{another_machine(on)}", "boxes": f"local{where}"},
    }  # fmt: skip

    def tells() -> None:
        written, until = on.project / "found.json", time.monotonic() + PATIENCE
        while not written.exists() or not written.read_text():
            assert time.monotonic() < until, "the flow read nothing"
            time.sleep(0.02)
        on.says("what it read", json.loads(written.read_text()))
        written.unlink()
        # A host looks at them twice a second, and never at those of a run that is over.
        client.until(
            lambda one: (
                one["type"] == "envs"
                and any(env["chain"].endswith("#subdir(within)") for env in one["envs"])
            )
        )

    on.program("nproc", "print(1234)\n")
    gpus(on, 24576, 16384)
    client = on.start()
    sub = attached(client, where)
    client.call("epic.start", sub=sub, task="one", **good)
    tells()
    saves(on)
    client.call("epic.stop", sub=sub)
    client.until(lambda one: one["type"] == "ended")
    rests(client, sub)
    # With whatever measured the machine as it was.
    on.crashes()

    gpus(on, 8192, 8192, 8192)
    client = on.start()
    sub = attached(client, where)
    client.call("epic.start", sub=sub, task="one", resume=True, **good)
    tells()
    (on.project / "go").touch()
    ended = client.until(lambda one: one["type"] == "ended")
    on.says("how it ended", ended["how"])
    rests(client, sub)
