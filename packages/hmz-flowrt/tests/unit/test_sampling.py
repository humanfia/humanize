"""Where a flow spends its time, as it is sampled for its profile."""

from __future__ import annotations

import asyncio
import itertools
import time
from typing import Any

from hmz.flows._internal.sampling import Sampler


def _spinning(seconds: float) -> None:
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        pass


async def _flow() -> None:
    _spinning(0.2)
    await asyncio.sleep(0.2)
    _spinning(0.2)


def test_a_stay_in_one_place_is_one_stretch() -> None:
    async def sampled() -> list[dict[str, Any]]:
        task = asyncio.ensure_future(_flow())
        sampler = Sampler(task)
        sampler.start()
        await task
        return sampler.stop()

    held = asyncio.run(sampled())

    for one, after in itertools.pairwise(held):
        between = after["t"] - (one["t"] + one["dt"])
        # The same place twice is two stretches only where the flow was seen nowhere between.
        assert one["stack"] != after["stack"] or between > 1e-6
    code = _spinning.__code__
    here = f"_spinning {code.co_filename}:{code.co_firstlineno}"
    assert sum(one["dt"] for one in held if one["stack"][-1] == here) > 0.2
