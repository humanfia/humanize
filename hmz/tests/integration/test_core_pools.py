"""A flow's pools, run as `hmz exec` on this machine: an environment per acquire, under caps.

Each run here is a real `python -m hmz exec` whose pool role `-e` puts on the `local` backend:
every acquire opens that runtime's environment, hands out an empty scratch directory beside its
workdir, and removes it again on release.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.integration.doubles_core import hmz_exec, write_flow

#: Every epic here is held by a daemon of the test's own, in this process.
pytestmark = pytest.mark.usefixtures("daemon", "loops")

#: Four acquires of one CPU each from a pool that holds two at once, each writing down what its
#: workdir holds and where it is.
POOLED = """
import asyncio
import json
import pathlib

from hmz.flows import (
    AgentCollection, CPUEnvMixin, CPUEnvPoolMixin, Env, EnvCollection, EnvPool,
    EnvPoolCollection, FilesEnvMixin, FlowParams, ShellEnvMixin, flow,
)


class Box(Env, ShellEnvMixin, FilesEnvMixin, CPUEnvMixin):
    _cpu_count = 1


class Boxes(EnvPool[Box], CPUEnvPoolMixin):
    max_cpu_count = 1
    total_cpu_count = 2


class Pools(EnvPoolCollection):
    boxes: Boxes


class Params(FlowParams):
    out: str


@flow(agents=AgentCollection, envs=EnvCollection, params=Params, pools=Pools)
async def pooled(task, *, agents, envs, params, pools, ctx):
    held = peak = 0

    async def one(i):
        nonlocal held, peak
        async with pools["boxes"].acquire() as box:
            held += 1
            peak = max(peak, held)
            await box.write("mine", str(i).encode())
            _, out, _ = await box.exec(["sh", "-c", "pwd; ls"])
            await asyncio.sleep(0.2)
            held -= 1
            return out.split()

    got = await asyncio.gather(*(one(i) for i in range(4)))
    pathlib.Path(params.out).write_text(json.dumps({"got": got, "peak": peak}))
"""


def test_each_acquire_is_an_empty_directory_of_its_own_held_to_the_total(
    tmp_path: Path,
) -> None:
    flow = write_flow(tmp_path / "flows", "pooled", POOLED)
    boxes = tmp_path / "boxes"
    boxes.mkdir()
    out = tmp_path / "out.json"

    ran = hmz_exec(
        "-f",
        flow,
        "-e",
        f"boxes=local/{boxes}",
        "-p",
        f"out={out},budget.duration=60",
        "acquire",
    )

    assert ran.returncode == 0, ran.stderr
    said = json.loads(out.read_text())
    places = [one[0] for one in said["got"]]
    assert len(set(places)) == 4
    assert all(one[1:] == ["mine"] for one in said["got"])
    assert said["peak"] == 2
    # Released: the directory each acquire worked in is gone.
    assert not [place for place in places if Path(place).exists()]


def test_a_pool_given_no_place_is_refused_before_the_flow_starts(
    tmp_path: Path,
) -> None:
    flow = write_flow(tmp_path / "flows", "pooled", POOLED)

    ran = hmz_exec(
        "-f", flow, "-p", f"out={tmp_path / 'out.json'},budget.duration=60", "acquire"
    )

    assert ran.returncode != 0
    assert "'boxes'" in ran.stderr
    assert not (tmp_path / "out.json").exists()
