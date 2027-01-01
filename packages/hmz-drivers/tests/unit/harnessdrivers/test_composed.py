"""The daemon is held to what each driver says now as it composes the start of its CLI.

Its own test reads the files of `tests/support/composed.py`, which has no driver to ask.
"""

from __future__ import annotations

import pytest

from hmz.harnessdrivers._engine import harnessed

from ...support import composed


@pytest.mark.parametrize("driver", composed.drivers())
def test_what_a_driver_says_is_what_is_recorded_of_it(driver: str) -> None:
    """REQ-HRNDRV-050."""
    assert composed.recorded(driver) == composed.said(driver), (
        f"{driver} says something else now: run `python -m tests.support.composed`"
    )


def test_every_driver_that_starts_a_program_is_recorded() -> None:
    """REQ-HRNDRV-050: litellm alone starts none, a turn of it being a call of its own."""
    held = harnessed.described()

    assert {one for one in held if held[one].environment} == set(composed.drivers())
