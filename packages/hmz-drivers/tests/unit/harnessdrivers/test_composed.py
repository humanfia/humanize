"""What the engine has coganchor start each CLI with is what the daemon is held to.

The daemon's own test reads the files `tests/support/composed.py` writes, which has no engine to
ask. One that is not what the engine does now is written again by `python -m tests.support.composed`
in `packages/hmz-drivers`, and what the daemon composes goes with it.
"""

from __future__ import annotations

import sys

import pytest

from hmz.coganchor import harnessed

from ...support import composed


@pytest.mark.skipif(sys.platform != "linux", reason="recorded as Linux fences a CLI")
@pytest.mark.parametrize("driver", composed.DRIVERS)
def test_what_the_engine_starts_is_what_is_recorded(driver: str) -> None:
    """REQ-HRNDRV-050, REQ-DAEMON-099."""
    recorded = composed.spelled(composed.recorded(driver))

    held = composed.FIXTURES / f"{driver}.json"
    assert held.read_text(encoding="utf-8") == recorded, (
        f"{held.name} is not what the engine does: write it again"
    )


def test_every_driver_that_starts_a_program_is_recorded() -> None:
    """REQ-HRNDRV-050: litellm alone starts none, a turn of it being a call of its own."""
    held = harnessed.described()

    assert {one for one in held if held[one].environment} == set(composed.DRIVERS)
