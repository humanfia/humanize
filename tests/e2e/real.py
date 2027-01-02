"""What the system tests share besides fixtures."""

from __future__ import annotations

from pathlib import Path

import pytest

from hmz.harnessdrivers._engine.backends import program

#: A tiny project whose tests fail until `median` and `mode` are written.
SAMPLE = Path(__file__).parent / "sample"


def needs(cli: str) -> str:
    """The path to `cli`, or skips the test where it is not installed."""
    found = program(cli)
    if found is None:
        pytest.skip(f"{cli} is not installed here")
    return found


#: The repository the loops the tests run are published in, each in a directory of its own.
PUBLISHED = "github.com/humanfia/basic-flows"


def published(name: str) -> str:
    """The id of one published loop, as `-f` takes it: `goal`, `ralph_loop`, `rlar`..."""
    return f"{PUBLISHED}/{name}"
